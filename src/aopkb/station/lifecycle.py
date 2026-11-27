"""Station lifecycle (station §3): iniciar, demonstracao, estado, conferir."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import httpx

from aopkb.catalog.loader import validate
from aopkb.core import history
from aopkb.core.errors import AopkbError
from aopkb.core.events import Actor
from aopkb.registry.git import Git
from aopkb.users.store import ROLES

from .station import SEED, Station

FOLDERS = ("base", "skills", "evidencias", "rascunhos", "sandbox", "perfis/navegador", "cache", "controlado", "manual",
           "conducao")


def iniciar(st: Station, first_user: str | None = None, password: str | None = None, seed: Path = SEED,
            all_roles: bool = False) -> dict[str, Any]:
    home = st.home
    home.mkdir(parents=True, exist_ok=True)
    for f in FOLDERS:
        (home / f).mkdir(parents=True, exist_ok=True)
    st.trail.schema_version()
    out: dict[str, Any] = {"estacao": str(home), "criado": []}
    git = Git(st.base)
    if not git.exists():
        git.init()
        for sub in ("catalogos", "fontes", "testes", "respostas", "politicas_conversa"):
            if (seed / sub).is_dir():
                shutil.copytree(seed / sub, st.base / sub, dirs_exist_ok=True)
        (st.base / "aops").mkdir(exist_ok=True)
        (st.base / "aops" / ".gitkeep").write_text("")
        (st.base / "README.md").write_text("Base de conhecimento procedimental da estação: AOPs publicadas, catálogos,"
                                           " fontes, respostas, políticas de conversa e casos de regressão.\n")
        git.commit([], "base: semente da estação", ("aopkb", "aopkb@estacao.local"))
        out["criado"].append("base")
    tags = st.skills.init_from_seed(seed / "skills")
    if tags:
        out["criado"].append("skills: " + ", ".join(tags))
    for draft in sorted((seed / "rascunhos").glob("*.aop")):
        target = st.drafts / draft.name
        if not target.exists():
            shutil.copy2(draft, target)
            out["criado"].append(f"rascunhos/{draft.name}")
    for fixture in sorted((seed / "controlado").glob("*")):
        target = home / "controlado" / fixture.name
        if not target.exists():
            shutil.copy2(fixture, target)
    if st.users.count() == 0:
        if not first_user or not password:
            raise AopkbError("a estação não tem usuários: informe --primeiro-usuario e a senha (AOPKB_SENHA_NOVA)")
        roles = list(ROLES) if all_roles else ["engenharia"]
        st.users.create(first_user, roles, password, by="estacao", must_change=False)
        out["primeiro_usuario"] = {"usuario": first_user, "papeis": roles}
    st.log("iniciar " + ", ".join(out["criado"]))
    return out


def seed_order(st: Station) -> list[str]:
    """Seed drafts in call order: callees first."""
    from aopkb.language.parser import read

    drafts = {}
    for p in sorted(st.drafts.glob("*.aop")):
        try:
            bp = read(p.read_text(encoding="utf-8"))
        except AopkbError:
            continue
        from aopkb.core.blueprint import walk
        drafts[bp.aop] = (p.stem, {s.aop for s in walk(bp.body) if s.kind == "call"})
    order: list[str] = []
    while len(order) < len(drafts):
        progressed = False
        for aop, (stem, deps) in drafts.items():
            if stem in order:
                continue
            if all(d not in drafts or drafts[d][0] in order for d in deps):
                order.append(stem)
                progressed = True
        if not progressed:
            raise AopkbError("ciclo entre os rascunhos da semente")
    return order


def demonstracao(folder: Path, first_user: str, password: str, *, secrets_from: Station | None = None,
                 gateway_transport: Any = None) -> dict[str, Any]:
    if folder.exists() and any(folder.iterdir()):
        raise AopkbError(f"a pasta precisa ser nova ou vazia: {folder}")
    st = Station(folder, gateway_transport=gateway_transport)
    out = iniciar(st, first_user, password, all_roles=True)
    if secrets_from is not None and secrets_from.secrets_file.exists():
        shutil.copy2(secrets_from.secrets_file, st.secrets_file)
    from aopkb.studio.studio import Studio

    studio = Studio(st)
    arq = Actor("usuario", user=first_user, role="arquiteto")
    out["publicadas"] = []
    for stem in seed_order(st):
        res = asyncio.run(studio.publish(stem, arq))
        out["publicadas"].append(f"{res.blueprint.ref} {res.commit[:10]}")
    st.close()
    return out


def estado(st: Station) -> dict[str, Any]:
    reg = st.registry
    runs = st.trail.runs()
    waiting = []
    for run in runs:
        events = st.trail.events(run["run_id"])
        if history.run_state(events) == "aguardando":
            for p in history.pending(events):
                waiting.append({"execucao": run["run_id"], "chamada": p.call_id, "quem": p.who, "motivo": p.reason,
                                "ate": p.until})
    from aopkb.learning.proposals import Proposals
    props = [p for p in Proposals(st).list() if p["estado"] not in ("publicada", "rejeitada", "mantida_individual")]
    return {
        "estacao": str(st.home),
        "aops_publicadas": [f"{r['aop']}.v{r['version']}" for r in reg.rows()],
        "execucoes": len([r for r in runs if not r["test"]]),
        "aguardando": waiting,
        "propostas_abertas": [{"proposta": p["proposta_id"], "estado": p["estado"], "aop": p["aop"]} for p in props],
        "custodia": st.trail.custody(),
    }


def conferir(st: Station) -> list[dict[str, str]]:
    checks: list[dict[str, str]] = []

    def add(item: str, ok: bool, detail: str = "") -> None:
        checks.append({"item": item, "estado": "pronto" if ok else "falta", "detalhe": detail})

    add("trilha", (st.home / "trilha.sqlite").exists(), str(st.home / "trilha.sqlite"))
    add("evidências", (st.home / "evidencias").is_dir())
    add("repositório base", Git(st.base).exists() and Git(st.base).fsck())
    add("repositório de habilidades", st.skills.git.exists() and st.skills.git.fsck(), ", ".join(st.skills.versions()))
    try:
        problems = validate(st.catalog(), functions_in_code=st.functions.names(), skill_exists=st.skills.exists)
        add("catálogos", not problems, "; ".join(problems[:3]))
    except AopkbError as exc:
        add("catálogos", False, str(exc)[:200])
        problems = []
    cat = st.catalog()
    secrets = st.secrets()
    from aopkb.adapters import agents

    for name, m in cat.models.items():
        ok, detail = agents.check(m.agente)
        add(f"modelo {name}", ok, f"agente {m.agente} · {detail}")
    for name, r in cat.resources.items():
        if r.entrada:
            add(f"segredo de {name}", bool(secrets.get(r.entrada.get("segredo", ""))), r.entrada.get("segredo", ""))
    from aopkb.browser import CHROME
    add("Chrome", Path(CHROME).exists(), CHROME)
    from urllib.parse import urlsplit

    # Each local live service the resources point to, by its /saude (never an external site).
    origins: dict[str, list[str]] = {}
    for name, r in sorted(cat.resources.items()):
        parts = urlsplit(r.ao_vivo or "")
        if parts.scheme in ("http", "https") and (parts.hostname in ("127.0.0.1", "localhost")
                                                   or (parts.hostname or "").endswith(".localhost")):
            origins.setdefault(f"{parts.scheme}://{parts.netloc}", []).append(name)
    for origin, names in origins.items():
        url = f"{origin}/saude"
        svc = names[0].split(".", 1)[0]
        try:
            r = httpx.get(url, timeout=1.5)
            add(f"{svc} no ar", r.status_code == 200, url)
        except httpx.HTTPError:
            add(f"{svc} no ar", False, f"{url} não respondeu")
    return checks
