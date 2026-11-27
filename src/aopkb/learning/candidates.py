"""Agent-drafted candidates (learning §4.2): from an authorized extension, a change set
across artifacts with applicability, tests, evidence and impact. Learning writes only
proposals and change requests; it never changes the base (R4)."""

from __future__ import annotations

import difflib
from collections.abc import Callable
from pathlib import Path
from typing import Any

import yaml

from aopkb.core import jsonutil
from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor, Event
from aopkb.trail.store import utcnow

from .proposals import OWNER, Proposals

CheckAop = Callable[[str], str]  # AOP text → rendered compile errors ('' when it compiles); given by the interface


def _spec_view(spec: Any) -> dict[str, Any] | None:
    if spec is None:
        return None
    return {"nome": spec.name, "dominio": spec.domain, "via": spec.via, "efeito": spec.efeito, "skill": spec.skill,
            "entradas": {k: str(v) for k, v in spec.entradas.items()}, "saidas": {k: str(v) for k, v in spec.saidas.items()}}


REQUIRED = {"skill": ("arquivos",), "teste": ("arquivos",), "aop": ("substituir",),
            "vocabulario": ("arquivo", "substituir"), "integracao": ("arquivo", "substituir")}


def _checked_changes(changes: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """An agent's change list in the canonical shape: `tipo:nome` artifacts and the fields each type needs."""
    problems, out = [], []
    for i, m in enumerate(changes, 1):
        kind = str(m.get("tipo") or "")
        art = str(m.get("artefato") or "")
        if kind not in REQUIRED:
            problems.append(f"mudança {i}: tipo desconhecido {kind!r}")
            continue
        if not art.startswith(f"{kind}:"):
            art = f"{kind}:{art.split(':', 1)[-1]}"
        missing = [f for f in REQUIRED[kind] if not m.get(f)]
        if missing or art == f"{kind}:":
            problems.append(f"mudança {i} ({art}): faltam {', '.join(missing) or 'o nome do artefato'}")
            continue
        out.append({**m, "artefato": art})
    if problems:
        raise AopkbError("a proposta do agente está incompleta:\n" + "\n".join(f"- {p}" for p in problems))
    return out


def unified(old: str, new: str, name: str) -> str:
    return "".join(difflib.unified_diff(old.splitlines(True), new.splitlines(True), f"a/{name}", f"b/{name}"))


def apply_replacements(text: str, subs: list[dict[str, str]], what: str) -> str:
    for sub in subs:
        if sub["de"] not in text:
            raise AopkbError(f"a mudança não se aplica a {what}: trecho não encontrado: {sub['de'][:60]!r}")
        text = text.replace(sub["de"], sub["para"], 1)
    return text


class Candidates:
    def __init__(self, station: Any) -> None:
        self.st = station

    def _script(self, integration: str | None) -> dict[str, Any] | None:
        path = self.st.home / "controlado" / "aprendizado.yaml"
        data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
        for c in data.get("candidatos", []):
            if (c.get("quando") or {}).get("integracao") == integration:
                return c
        return None

    async def _draft(self, context: dict[str, Any], mode: str, check_aop: CheckAop | None = None) -> dict[str, Any]:
        if mode == "controlado":
            c = self._script(context["lacuna"].get("integration"))
            if c is None:
                raise AopkbError("sem roteiro de candidato para esta extensão no modo controlado")
            return c
        from aopkb.agency.agency import GRAMMAR
        from aopkb.agency.models import LiveAgencyModel

        model = LiveAgencyModel(self.st.model_port(), self.st.catalog())
        context = dict(context, gramatica=GRAMMAR)
        errors = ""
        for attempt in range(3):  # a draft and at most two corrections, as for plans
            out = await model("candidato", dict(context, erros_anteriores=errors or None, tentativa=attempt + 1))
            if not out.get("mudancas"):
                raise AopkbError(f"o agente não propôs mudanças{': ' + str(out['erro']) if out.get('erro') else ''}")
            try:
                out["mudancas"] = _checked_changes(out["mudancas"])
                errors = self._preflight(out["mudancas"], check_aop)
            except AopkbError as exc:
                errors = str(exc)
            if not errors:
                return out
            context["proposta_anterior"] = out
        raise AopkbError(f"o agente não chegou a mudanças que se aplicam e compilam:\n{errors}")

    def _preflight(self, changes: list[dict[str, Any]], check_aop: CheckAop | None) -> str:
        """Problems that would stop a change before any owner sees it: a passage that is not in the current text,
        an AOP text that does not compile."""
        problems = []
        for m in changes:
            try:
                if m["tipo"] == "skill":
                    from aopkb.skills.changes import ChangeRequests

                    skill = m["artefato"].split(":", 1)[1]
                    crs = ChangeRequests(self.st.trail, self.st.skills, self.st.sandbox)
                    problems += [f"{m['artefato']}: {p}" for p in crs.check(skill, m["arquivos"])]
                elif m["tipo"] == "teste":
                    kept = [rel for rel in m["arquivos"] if (self.st.base / rel).exists()]
                    if kept:
                        problems.append(f"{m['artefato']}: um caso existente não é alterado nem substituído; crie arquivos "
                                        f"novos em vez de {', '.join(kept)}")
                elif m["tipo"] in ("vocabulario", "integracao"):
                    apply_replacements((self.st.base / m["arquivo"]).read_text(encoding="utf-8"), m["substituir"], m["arquivo"])
                elif m["tipo"] == "aop":
                    aop = m["artefato"].split(":", 1)[1]
                    v = self.st.registry.latest(aop)
                    row = self.st.registry.row(aop, v) if v else None
                    if row is None:
                        problems.append(f"{m['artefato']}: AOP não publicada")
                        continue
                    new = apply_replacements(row["text"], m["substituir"], aop).replace(f"versao: {v}", f"versao: {v + 1}", 1)
                    errs = check_aop(new) if check_aop else ""
                    if errs:
                        problems.append(f"{m['artefato']} não compila:\n{errs}")
            except (AopkbError, OSError) as exc:
                problems.append(f"{m['artefato']}: {exc}")
        return "\n\n".join(problems)

    def _current_texts(self, spec: Any, aops: list[str]) -> dict[str, dict[str, str]]:
        """Texts a change must quote exactly: the integration domain's catalog files, the published
        AOPs involved and their test cases."""
        catalogs: dict[str, str] = {}
        if spec is not None:
            for fname in ("campos.yaml", "integracoes.yaml"):
                rel = f"catalogos/{spec.domain}/{fname}"
                if (self.st.base / rel).exists():
                    catalogs[rel] = (self.st.base / rel).read_text(encoding="utf-8")
        texts, tests = {}, {}
        for aop in dict.fromkeys(a.split(".v")[0] for a in aops if a and a != "None"):
            v = self.st.registry.latest(aop)
            row = self.st.registry.row(aop, v) if v else None
            if row is not None:
                texts[aop] = row["text"]
            folder = self.st.base / "testes" / Path(*aop.replace("/", ".").split("."))
            for f in sorted(folder.glob("*.yaml")) if folder.is_dir() else []:
                tests[str(f.relative_to(self.st.base))] = f.read_text(encoding="utf-8")
        return {"catalogos": catalogs, "aops": texts, "testes": tests}

    async def generate_from_run(self, run_id: str, call_id: str, actor: Actor, check_aop: CheckAop | None = None) -> str:
        if actor.role != "operador":
            raise Refused("gerar um candidato pede o papel operador", "papel")
        from aopkb.harness.process import Harness

        calls = Harness(self.st).subtree(run_id, call_id)
        events = self.st.trail.events(run_id)
        ext = next((e for e in events if e.type == "extension_applied" and e.call_id in calls and e.data.get("kind") == "extensao"), None)
        if ext is None:
            raise AopkbError(f"não há extensão autorizada em {call_id}")
        gap_addr = tuple(ext.data["gap"])
        gap = next(e for e in events if e.type == "gap_detected" and (e.call_id, e.step_id, e.iteration) == gap_addr)
        diag = next(e for e in events if e.type == "diagnosis_finished" and (e.call_id, e.step_id, e.iteration) == gap_addr)
        plan = self.st.trail.get_revision(ext.data["revision_id"])
        splice_call = next(e for e in events if e.type == "call_started" and e.call_id == ext.call_id)
        spec = self.st.catalog().integrations.get(gap.data.get("integration", ""))
        skill_src = None
        if spec is not None and spec.skill:
            name, _ = spec.skill.split("@", 1)
            skill_src = {f: self.st.skills.source(spec.skill, f) for f in self.st.skills.files(spec.skill)
                         if f.endswith(".py") or f == "skill.yaml"}
            del name
        gap_call = next(e for e in events if e.type == "call_started" and e.call_id == gap.call_id)
        context = {"lacuna": gap.data, "diagnostico": diag.data["diagnostico"], "plano": plan.text if plan else None,
                   "desfecho": next((e.data.get("outcome") for e in events if e.type == "call_finished"
                                     and e.call_id == ext.call_id), None),
                   "artefatos": {"integracao": _spec_view(spec), "skill": skill_src},
                   "aop": splice_call.data.get("aop"),
                   "textos": self._current_texts(spec, [str(gap_call.data.get("aop")), str(splice_call.data.get("aop"))])}
        draft = await self._draft(context, self.st.trail.run_row(run_id)["data_mode"], check_aop)
        agent = {"kind": "agente", "gerado_por": actor.to_obj(), "modelo": "deterministico" if
                 self.st.trail.run_row(run_id)["data_mode"] == "controlado" else "agente"}
        changes, impact = [], {}
        from aopkb.skills.changes import ChangeRequests

        crs = ChangeRequests(self.st.trail, self.st.skills, self.st.sandbox)
        seq = self.st.trail.next_seq("propostas")
        pid = f"P-{seq:04d}"
        draft["mudancas"] = _checked_changes(draft.get("mudancas") or [])
        for m in draft["mudancas"]:
            kind = m["tipo"]
            entry: dict[str, Any] = {"artefato": m["artefato"], "tipo": kind, "dono": m.get("dono") or OWNER[kind],
                                     "domain": _domain(m["artefato"]), "justificativa": m.get("justificativa", "")}
            if kind == "skill":
                skill = m["artefato"].split(":", 1)[1]
                cid = crs.create(skill, m["arquivos"], Actor("agente", name="agente"), pid, m.get("justificativa", ""))
                test = await crs.test(cid, actor)
                entry.update({"mudanca_id": cid, "diff": crs.diff(cid), "testes_sandbox": test})
            elif kind in ("vocabulario", "integracao", "fonte", "guardrail", "supervisao", "roteiro"):
                path = self.st.base / m["arquivo"]
                old = path.read_text(encoding="utf-8")
                new = apply_replacements(old, m["substituir"], m["arquivo"])
                entry.update({"arquivo": m["arquivo"], "novo": new, "diff": unified(old, new, m["arquivo"]),
                              "domain": m["arquivo"].split("/")[1]})
                if kind == "vocabulario":
                    t = m["artefato"].split(":", 1)[1]
                    impact[m["artefato"]] = self.st.registry.impact("tipo", t, self.st.catalog())
                if kind == "integracao":
                    i = m["artefato"].split(":", 1)[1]
                    impact[m["artefato"]] = self.st.registry.impact("integracao", i, self.st.catalog())
            elif kind == "teste":
                files = {}
                diffs = []
                for rel, content in m["arquivos"].items():
                    old = (self.st.base / rel).read_text(encoding="utf-8") if (self.st.base / rel).exists() else ""
                    files[rel] = content
                    diffs.append(unified(old, content, rel))
                entry.update({"arquivos": files, "diff": "".join(diffs)})
            elif kind == "aop":
                aop = m["artefato"].split(":", 1)[1]
                v = self.st.registry.latest(aop)
                row = self.st.registry.row(aop, v)
                if row is None:
                    raise AopkbError(f"AOP não publicada: {aop}")
                old = row["text"]
                new = apply_replacements(old, m["substituir"], aop).replace(f"versao: {v}", f"versao: {v + 1}", 1)
                entry.update({"aop": aop, "versao": v + 1, "texto": new, "diff": unified(old, new, f"{aop}.v{v + 1}")})
                impact[m["artefato"]] = {"aops": [f"{d['aop']}.v{d['version']}" for d in self.st.registry.dependents(aop, v)]}
            else:
                raise AopkbError(f"tipo de mudança desconhecido: {kind}")
            changes.append(entry)
        data = {
            "dominio_de_aprendizado": "procedimental", "aop": gap.data.get("integration") and splice_call.data["aop"],
            "versao": splice_call.data.get("version"), "passo": ext.step_id, "linha": ext.line,
            "origens": [{"execucao": run_id, "chamada": ext.call_id, "evento": ext.event_id, "tipo": "extensao",
                         "aop": splice_call.data["aop"], "versao": splice_call.data.get("version")},
                        {"execucao": run_id, "chamada": gap.call_id, "evento": gap.event_id, "tipo": "lacuna",
                         "integracao": gap.data.get("integration")}],
            "ocorrido": str(draft.get("ocorrido", "")).strip(), "solucao": str(draft.get("solucao", "")).strip(),
            "aplicabilidade": str(draft.get("aplicabilidade", "")).strip(), "riscos": str(draft.get("riscos", "")).strip(),
            "mudancas": changes, "testes": [rel for c in changes if c["tipo"] == "teste" for rel in c["arquivos"]],
            "impacto": impact, "autor": agent,
            "evidencias": [e["sha256"] for e in diag.data["diagnostico"].get("evidencias", [])],
        }
        self.st.trail.insert("propostas", {"proposta_id": pid, "seq": seq, "at": utcnow(), "data": jsonutil.dumps(data)})
        props = Proposals(self.st)
        props._event(pid, "estado", Actor("agente"), {"para": "aberta"})
        self.st.trail.append(Event("learning_event_captured", run_id=run_id, call_id=ext.call_id, step_id=ext.step_id,
                                   actor=actor.to_obj(), data={"proposta": pid, "origem": "extensao"}))
        return pid


def _domain(artifact: str) -> str:
    kind, _, name = artifact.partition(":")
    if kind == "skill":
        return name.split("/", 1)[0]
    if kind in ("aop", "teste"):
        return name.split(".", 1)[0]
    return "cadastros" if kind in ("vocabulario", "integracao") else ""


def load_case_files(base: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
