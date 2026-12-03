"""Station lifecycle (station §3): iniciar, nova, demo, estado, conferir."""

from __future__ import annotations

import asyncio
import shutil
from pathlib import Path
from typing import Any

import httpx
import yaml

from aopkb.catalog.loader import validate
from aopkb.core import history
from aopkb.core.errors import AopkbError
from aopkb.core.events import Actor
from aopkb.registry.git import Git
from aopkb.users.store import ROLES

from .access import Access
from .station import SEED, Station

FOLDERS = ("base", "skills", "evidencias", "rascunhos", "sandbox", "perfis", "cache", "controlado", "manual",
           "conducao")


def iniciar(st: Station, first_user: str | None = None, password: str | None = None, seed: Path = SEED,
            roles: list[str] | None = None, minimal: bool = False) -> dict[str, Any]:
    """Completes the station from the seed, keeping what exists. A minimal station gets the catalogs, sources,
    answers, conversation policies and skills, but no drafts, regression cases or controlled-mode fixtures."""
    home = st.home
    home.mkdir(parents=True, exist_ok=True)
    for f in FOLDERS:
        (home / f).mkdir(parents=True, exist_ok=True)
    st.trail.schema_version()
    out: dict[str, Any] = {"estacao": str(home), "criado": []}
    git = Git(st.base)
    if not git.exists():
        git.init()
        for sub in ("catalogos", "fontes", "respostas", "politicas_conversa", *(() if minimal else ("testes",))):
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
    for draft in [] if minimal else sorted((seed / "rascunhos").glob("*.aop")):
        target = st.drafts / draft.name
        if not target.exists():
            shutil.copy2(draft, target)
            out["criado"].append(f"rascunhos/{draft.name}")
    for fixture in [] if minimal else sorted((seed / "controlado").glob("*")):
        target = home / "controlado" / fixture.name
        if not target.exists():
            shutil.copy2(fixture, target)
    if st.users.count() == 0:
        if not first_user or not password:
            raise AopkbError("a estação não tem usuários: informe --primeiro-usuario e a senha (AOPKB_SENHA_NOVA)")
        given = list(roles or ["engenharia"])
        st.users.create(first_user, given, password, by="estacao", must_change=False)
        out["primeiro_usuario"] = {"usuario": first_user, "papeis": given}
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


def _fresh(folder: Path) -> None:
    if folder.exists() and any(folder.iterdir()):
        raise AopkbError(f"a pasta precisa ser nova ou vazia: {folder}")


def nova(folder: Path, first_user: str, password: str, *, seed: Path = SEED) -> dict[str, Any]:
    """A clean minimal station in a new or empty folder: the seed's catalogs and skills and one engineering user."""
    _fresh(folder)
    st = Station(folder)
    try:
        return iniciar(st, first_user, password, seed=seed, minimal=True)
    finally:
        st.close()


def demo(folder: Path, password: str, *, publish: bool = False, secrets_from: Station | None = None, seed: Path = SEED,
         gateway_transport: Any = None) -> dict[str, Any]:
    """A clean station ready for the demonstrations: everything `iniciar` copies, the demo users of
    seed/demo/usuarios.yaml with the given password, and, on request, every seed AOP published in call order."""
    _fresh(folder)
    users = yaml.safe_load((seed / "demo" / "usuarios.yaml").read_text(encoding="utf-8"))
    unknown = sorted({r.partition("@")[0] for u in users for r in u["papeis"]} - set(ROLES))
    if unknown:
        raise AopkbError(f"papéis desconhecidos em demo/usuarios.yaml: {', '.join(unknown)}")
    st = Station(folder, gateway_transport=gateway_transport)
    try:
        out = iniciar(st, users[0]["usuario"], password, seed=seed, roles=users[0]["papeis"])
        out["usuarios"] = [out.pop("primeiro_usuario")]
        for u in users[1:]:
            st.users.create(u["usuario"], list(u["papeis"]), password, by="estacao", must_change=False)
            out["usuarios"].append({"usuario": u["usuario"], "papeis": list(u["papeis"])})
        if secrets_from is not None and secrets_from.secrets_file.exists():
            shutil.copy2(secrets_from.secrets_file, st.secrets_file)
            out["criado"].append("segredos copiados")
        out["publicadas"] = []
        if publish:
            from aopkb.language.parser import read
            from aopkb.studio.studio import Studio

            studio = Studio(st)
            for stem in seed_order(st):
                bp = read(studio.draft_path(stem).read_text(encoding="utf-8"))
                grant = f"arquiteto@{bp.domain}"
                architect = next((u["usuario"] for u in users if grant in u["papeis"]), None)
                if architect is None:
                    raise AopkbError(f"demo/usuarios.yaml não tem arquiteto para publicar {bp.ref}")
                arq = Actor("usuario", user=architect, role="arquiteto", domain=bp.domain)
                res = asyncio.run(studio.publish(stem, arq))
                out["publicadas"].append(f"{res.blueprint.ref} {res.commit[:10]}")
        st.log("demo " + ", ".join(u["usuario"] for u in out["usuarios"]))
        return out
    finally:
        st.close()


def estado(st: Station, *, access: Access | None = None) -> dict[str, Any]:
    reg = st.registry
    runs = access.runs() if access else st.trail.runs()
    waiting = []
    for run in runs:
        events = st.trail.events(run["run_id"])
        if history.run_state(events) == "aguardando":
            for p in history.pending(events):
                waiting.append({"execucao": run["run_id"], "chamada": p.call_id, "quem": p.who, "motivo": p.reason,
                                "ate": p.until})
    from aopkb.learning.proposals import Proposals
    props = [p for p in Proposals(st).list() if p["estado"] not in ("publicada", "rejeitada", "mantida_individual")
             and (access is None or access.sees_proposal(p))]
    return {
        "estacao": str(st.home),
        "aops_publicadas": [f"{r['aop']}.v{r['version']}" for r in reg.rows()],
        "execucoes": len([r for r in runs if not r["test"]]),
        "aguardando": waiting,
        "propostas_abertas": [{"proposta": p["proposta_id"], "estado": p["estado"], "aop": p["aop"]} for p in props],
        "custodia": st.trail.custody() if access is None or access.station_wide else [],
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
    credentials = st.credentials()
    from aopkb.adapters import agents

    for name, m in cat.models.items():
        ok, detail = agents.check(m.agente)
        add(f"modelo {name}", ok, f"agente {m.agente} · {detail}")
    for name, r in cat.resources.items():
        if r.entrada:
            add(f"segredo de {name}", r.entrada.get("segredo", "") in credentials.list(r.domain), r.entrada.get("segredo", ""))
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
