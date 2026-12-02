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

from .proposals import OWNER, Proposals, applied_extension_gap

CheckAop = Callable[[str, Any], str]  # (AOP text, catalog) → rendered compile errors ('' when it compiles); given by the interface


def _spec_view(spec: Any) -> dict[str, Any] | None:
    if spec is None:
        return None
    return {"nome": spec.name, "dominio": spec.domain, "via": spec.via, "efeito": spec.efeito, "skill": spec.skill,
            "entradas": {k: str(v) for k, v in spec.entradas.items()}, "saidas": {k: str(v) for k, v in spec.saidas.items()}}


REQUIRED = {"skill": ("arquivos",), "teste": ("arquivos",), "aop": ("substituir",),
            "vocabulario": ("arquivo", "substituir"), "integracao": ("arquivo", "substituir"),
            "resposta": ("arquivos",), "politica_conversa": ()}
FILE_KINDS = ("teste", "resposta", "politica_conversa")  # changes that add whole files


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
        if kind == "politica_conversa" and not m.get("arquivos") and not (m.get("base") and m.get("substituir")):
            missing.append("arquivos, ou base e substituir")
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
    def __init__(self, station: Any, *, fit_recovery_time: Callable[[str, Any], str | None] | None = None) -> None:
        self.st = station
        self.fit_recovery_time = fit_recovery_time
        self.failures: list[str] = []  # candidates the agent could not draft, with the last problems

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
        return await self._draft_live(context, check_aop)

    async def _draft_live(self, context: dict[str, Any], check_aop: CheckAop | None) -> dict[str, Any]:
        from aopkb.agency.agency import GRAMMAR
        from aopkb.agency.models import LiveAgencyModel

        model = LiveAgencyModel(self.st.model_port(), self.st.catalog())
        context = dict(context, gramatica=GRAMMAR)
        errors = ""
        for attempt in range(3):  # a draft and at most two corrections, as for plans
            out = await model("candidato", dict(context, erros_anteriores=errors or None, tentativa=attempt + 1))
            if not out.get("mudancas"):
                if out.get("erro"):
                    raise AopkbError(f"o agente não propôs mudanças: {out['erro']}")
                errors = "nenhuma mudança proposta: a proposta precisa de ao menos uma mudança que se aplique e compile"
                context["proposta_anterior"] = out
                continue
            try:
                out["mudancas"] = _checked_changes(out["mudancas"])
                errors = self._preflight(out["mudancas"], check_aop, recovery_aop=context.get("aop")
                                         if context.get("tipo") == "recuperacao" else None)
                if context.get("tipo") == "recuperacao" and not any(
                        m["tipo"] == "aop" and m["artefato"] == f"aop:{context['aop']}" for m in out["mudancas"]):
                    errors = (errors + "\n\n" if errors else "") + f"a proposta muda a AOP recusada (aop:{context['aop']}): é nela que o caminho fica"
            except AopkbError as exc:
                errors = str(exc)
            if not errors:
                return out
            context["proposta_anterior"] = out
        raise AopkbError(f"o agente não chegou a mudanças que se aplicam e compilam:\n{errors}")

    def _preflight(self, changes: list[dict[str, Any]], check_aop: CheckAop | None, *, recovery_aop: str | None = None) -> str:
        """Problems that would stop a change before any owner sees it: a passage that is not in the current text,
        an AOP text that does not compile."""
        problems = []
        catalog = self._catalog_with(changes)
        if isinstance(catalog, str):
            problems.append(catalog)
            catalog = None
        for m in changes:
            try:
                if m["tipo"] in ("resposta", "politica_conversa") and m.get("arquivos"):
                    problems += [f"{m['artefato']}: {x}" for x in self._file_problems(m)]
                elif m["tipo"] == "skill":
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
                    draft = apply_replacements(row["text"], m["substituir"], aop)
                    new = draft.replace(f"versao: {v}", f"versao: {v + 1}", 1)
                    errs = check_aop(new, catalog) if check_aop else ""
                    if check_aop and self.fit_recovery_time and aop == recovery_aop and "C502" in errs:
                        fitted = self.fit_recovery_time(new, catalog)
                        if fitted and not check_aop(fitted, catalog):
                            m["substituir"] = [{"de": row["text"], "para": fitted}]
                            errs = ""
                    if errs:
                        problems.append(f"{m['artefato']} não compila:\n{errs}")
            except (AopkbError, OSError) as exc:
                problems.append(f"{m['artefato']}: {exc}")
        return "\n\n".join(problems)

    def _file_problems(self, m: dict[str, Any]) -> list[str]:
        """An approved answer or a policy file in the format of the existing ones."""
        need = ANSWER_KEYS if m["tipo"] == "resposta" else ("politica", "versao", "dono")
        out = []
        for rel, content in m["arquivos"].items():
            data = _mapping(content)
            if data is None:
                out.append(f"{rel} não é um YAML com as chaves do formato ({', '.join(need)})")
                continue
            missing = [k for k in need if k not in data]
            if missing:
                out.append(f"{rel}: faltam as chaves {', '.join(missing)}")
            domains = set(self.st.catalog().domains)
            owner = str(data.get("dono") or "")
            if owner.split("/", 1)[0] not in domains:
                out.append(f"{rel}: dono {owner!r} fora dos domínios ({', '.join(sorted(domains))}); o dono é <dominio>/"
                           + ("politica" if m["tipo"] == "resposta" else "canal"))
            if m["tipo"] == "politica_conversa":
                from aopkb.harness.conversation.policy import SECTIONS

                parts = rel.split("/")
                name = str(data.get("politica") or "")
                if len(parts) != 3 or parts[0] != "politicas_conversa" or not parts[2].endswith(f".v{data.get('versao')}.yaml"):
                    out.append(f"{rel}: o arquivo é politicas_conversa/<canal>/<nome>.v<versão>.yaml")
                elif name != f"{parts[1]}.{parts[2].rsplit('.v', 1)[0]}":
                    out.append(f"{rel}: politica deve ser {parts[1]}.{parts[2].rsplit('.v', 1)[0]}")
                extra = [k for k in data if k not in (*SECTIONS, "politica", "versao", "dono", "descricao")]
                if extra:
                    out.append(f"{rel}: chaves fora do formato das políticas: {', '.join(extra)}; seções: {', '.join(SECTIONS)}")
            if m["tipo"] == "resposta":
                rid = str(data.get("resposta") or "")
                if rid.split(".", 1)[0] != owner.split("/", 1)[0] or rel != f"respostas/{rid.split('.', 1)[0]}/{rid.split('.', 1)[-1]}.v{data.get('versao')}.yaml":
                    out.append(f"{rel}: a resposta {rid} fica em respostas/<dominio>/<id>.v<versão>.yaml, com o domínio do dono")
                text = " ".join(str(data.get("texto") or "").split())
                for t in data.get("trechos_literais") or []:
                    if " ".join(str(t).split()) not in text:
                        out.append(f"{rel}: o trecho obrigatório não está no texto, palavra por palavra: {str(t)[:60]}")
                sources = self.st.catalog().sources
                out += [f"{rel}: fonte desconhecida {f}; fontes: {', '.join(sorted(sources))}" for f in data.get("fontes") or []
                        if f not in sources]
                if data.get("parafrase") not in ("permitida", "proibida"):
                    out.append(f"{rel}: parafrase é permitida ou proibida")
        return out

    def _catalog_with(self, changes: list[dict[str, Any]]) -> Any:
        """The catalog with the draft's catalog changes applied, for compiling its AOPs; None when it has none or
        they do not apply (that problem is reported by the change itself)."""
        edits = [m for m in changes if m["tipo"] in ("vocabulario", "integracao") and m.get("arquivo")]
        if not edits:
            return None
        import shutil
        import tempfile

        from aopkb.catalog.loader import load

        with tempfile.TemporaryDirectory(prefix="aopkb-candidato-") as tmp:
            root = Path(tmp) / "catalogos"
            shutil.copytree(self.st.base / "catalogos", root)
            try:
                for m in edits:
                    target = Path(tmp) / m["arquivo"]
                    target.write_text(apply_replacements(target.read_text(encoding="utf-8"), m["substituir"], m["arquivo"]),
                                      encoding="utf-8")
                return load(root)
            except AopkbError as exc:
                return f"o catálogo com as mudanças não carrega: {exc}"
            except Exception:  # noqa: BLE001 - a replacement that does not apply is reported by its own change
                return None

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

    async def _changes(self, pid: str, draft: dict[str, Any], actor: Actor) -> tuple[list[dict[str, Any]], dict[str, Any]]:
        """The draft's change set, each with its diff, its owner and the registry's impact; a skill change opens
        its change request and runs its tests in the sandbox."""
        draft["mudancas"] = _checked_changes(draft.get("mudancas") or [])
        from aopkb.skills.changes import ChangeRequests

        crs = ChangeRequests(self.st.trail, self.st.skills, self.st.sandbox)
        changes: list[dict[str, Any]] = []
        impact: dict[str, Any] = {}
        for m in draft["mudancas"]:
            kind = m["tipo"]
            entry: dict[str, Any] = {"artefato": m["artefato"], "tipo": kind, "dono": OWNER[kind],  # by type, never the agent's say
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
            elif kind in FILE_KINDS:
                if kind == "politica_conversa" and m.get("base"):
                    # the policy's next version: the published file with the replacements, at the next version's path
                    old_text = (self.st.base / m["base"]).read_text(encoding="utf-8")
                    v = int((yaml.safe_load(old_text) or {}).get("versao", 1))
                    new_text = apply_replacements(old_text, m["substituir"], m["base"]).replace(f"versao: {v}", f"versao: {v + 1}", 1)
                    m = {**m, "arquivos": {m["base"].replace(f".v{v}.yaml", f".v{v + 1}.yaml"): new_text}}
                files = {}
                diffs = []
                for rel, content in m["arquivos"].items():
                    prev = m.get("base") if kind == "politica_conversa" else None
                    old = (self.st.base / (prev or rel)).read_text(encoding="utf-8") if (self.st.base / (prev or rel)).exists() else ""
                    files[rel] = content
                    diffs.append(unified(old, content, rel))
                entry.update({"arquivos": files, "diff": "".join(diffs)})
                if kind != "teste":
                    owner = next((d.get("dono") for d in (_mapping(c) for c in files.values()) if d), None)
                    entry["domain"] = str(owner).split("/", 1)[0] if owner else _domain(m["artefato"])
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
        return changes, impact

    # -- from conversations (learning §3: goal recoveries and attendant answers) -----------------------------------
    async def generate_from_conversation(self, cv: str, actor: Actor, check_aop: CheckAop | None = None) -> list[str]:
        """One candidate per goal recovery the customer resolved by choosing an alternative (procedural: the
        refused AOP's next version) and per attendant answer (an approved answer). Origins already served by a
        proposal are skipped."""
        if actor.role != "operador":
            raise Refused("gerar um candidato pede o papel operador", "papel")
        trail = self.st.trail
        if trail.conversation_row(cv) is None:
            raise AopkbError(f"conversa não encontrada: {cv}")
        events = trail.conversation_events(cv)
        started = next(e for e in events if e.type == "conversation_started")
        mode = started.data.get("modo", "ao_vivo")
        served = {(o.get("conversa"), o.get("evento")) for p in Proposals(self.st).list() if p["estado"] != "rejeitada"
                  for o in p["origens"]}
        pids: list[str] = []
        for off in [e for e in events if e.type == "goal_recovery_offered" and e.data.get("opcoes")]:
            chosen = next((e for e in events if e.type == "goal_recovery_chosen"
                           and e.data.get("execucao") == off.data.get("execucao")), None)
            if (cv, off.event_id) in served or chosen is None:
                continue
            aop = off.data["aop"]
            v = self.st.registry.latest(aop)
            row = self.st.registry.row(aop, v) if v else None
            alternatives = {c["aop"] for o in off.data["opcoes"] for c in o["chamadas"]} - {aop}
            contracts = {}
            for name in sorted(alternatives):
                version = self.st.registry.latest(name)
                if version is not None and (alternative := self.st.registry.row(name, version)) is not None:
                    contracts[name] = alternative["text"]
            context = {"tipo": "recuperacao", "aop": aop, "desfecho": off.data["desfecho"], "escolhida": chosen.data.get("opcao"),
                       "opcoes": [{"n": o["n"], "rotulo": o["rotulo"], "justificativa": o.get("justificativa"),
                                   "chamadas": [{"aop": c["aop"], "entradas": sorted(c["entradas"])} for c in o["chamadas"]]}
                                  for o in off.data["opcoes"]],
                       "textos": self._texts_for(aop, row["text"] if row else ""), "aops_alternativas": contracts}
            try:
                draft = await self._draft_conversation(context, mode, check_aop)
            except AopkbError as exc:
                self.failures.append(f"recuperação de {aop} ({off.data['desfecho']}): {exc}")
                continue
            pids.append(await self._open(draft, actor, mode, aop=aop, version=v, origins=[
                {"tipo": "recuperacao", "conversa": cv, "evento": off.event_id, "execucao": off.data["execucao"],
                 "aop": aop, "versao": v, "escolha": chosen.event_id}], conversation=cv))
        for msg in [e for e in events if e.type == "attendant_message" and e.data.get("execucao")]:
            if (cv, msg.event_id) in served:
                continue
            run_id = msg.data["execucao"]
            values = self._run_values(run_id)
            rascunho = values.get("rascunho") or {}
            run = trail.run_row(run_id)
            domain = run["aop"].split(".", 1)[0] if run else None
            context = {"tipo": "resposta_atendente", "pergunta": str(values.get("pergunta") or ""),
                       "texto_atendente": msg.data.get("texto", ""), "uso_do_rascunho": msg.data.get("uso_do_rascunho") or "",
                       "rascunho": rascunho.get("texto"), "fontes": ", ".join(rascunho.get("fontes") or []),
                       "formato": self._answer_example(), "dominio": domain}
            try:
                draft = await self._draft_conversation(context, mode, check_aop)
            except AopkbError as exc:
                self.failures.append(f"resposta do atendente ({context['pergunta'][:60]}): {exc}")
                continue
            pids.append(await self._open(draft, actor, mode, aop=None, version=None, origins=[
                {"tipo": "atendimento", "conversa": cv, "evento": msg.event_id, "execucao": msg.data["execucao"]}],
                conversation=cv))
        return pids

    async def generate_from_analysis(self, since: str | None, actor: Actor) -> list[str]:
        """Periodic analysis of conversations (learning §3, §12): a choice the customer answered by describing it
        instead of naming an option's number or position (`escolha_descrita`) is a clarification; for each field with clarifications, a conversational
        candidate shows more distinguishing details in the channel policy. A field already served is skipped."""
        if actor.role != "operador":
            raise Refused("gerar um candidato pede o papel operador", "papel")
        from aopkb.harness.conversation.policy import Policies

        found: dict[tuple[str, str], list[dict[str, Any]]] = {}
        modes: dict[str, str] = {}
        for row in self.st.trail.conversations():
            if since and row["at"] < since:
                continue
            cv = row["conversation_id"]
            for e in self.st.trail.conversation_events(cv):
                if e.type == "conversation_started":
                    modes[cv] = e.data.get("modo", "ao_vivo")
                pend = e.data.get("pendencia") or {}
                answers = [c for c in e.data.get("comandos") or [] if c.get("ato") == "resposta_pendente"] \
                    if e.type == "dialogue_routed" and (e.data.get("validacao") or {}).get("aceita") else []
                if pend.get("tipo") == "escolha" and answers and e.data.get("escolha_descrita"):
                    found.setdefault((row["channel"], str(pend.get("campo"))), []).append(
                        {"conversa": cv, "evento": e.event_id, "aop": pend.get("aop")})
        served = {(o.get("canal"), o.get("campo")) for p in Proposals(self.st).list() for o in p["origens"]
                  if o.get("tipo") == "esclarecimentos" and p["estado"] != "rejeitada"}
        pids = []
        for (channel, f), hits in sorted(found.items()):
            if (channel, f) in served:
                continue
            pol = Policies(self.st.base, channel)
            name = next((n for n in pol.all if f in (pol.all[n][-1][2].get("desambiguacao") or {})), None)
            if name is None:
                continue
            version, path, data = pol.all[name][-1]
            context = {"tipo": "esclarecimento", "canal": channel, "campo": f, "politica": name, "ocorrencias": len(hits),
                       "conversas": sorted({h["conversa"] for h in hits}), "mostrar_atual": (data["desambiguacao"][f] or {}).get("mostrar"),
                       "arquivo": str(path.relative_to(self.st.base)), "texto_politica": path.read_text(encoding="utf-8")}
            mode = modes.get(hits[0]["conversa"], "ao_vivo")
            draft = await self._draft_conversation(context, mode, None)
            pid = await self._open(draft, actor, mode, aop=None, version=None, origins=[
                {"tipo": "esclarecimentos", "canal": channel, "campo": f, "politica": f"{name}.v{version}", "ocorrencias": len(hits),
                 "conversas": context["conversas"], "eventos": [h["evento"] for h in hits]}], learning="conversacional")
            pids.append(pid)
        return pids

    def _texts_for(self, aop: str, text: str) -> dict[str, Any]:
        domain = aop.split(".", 1)[0]
        catalogs = {}
        for fname in ("campos.yaml", "integracoes.yaml"):
            rel = f"catalogos/{domain}/{fname}"
            if (self.st.base / rel).exists():
                catalogs[rel] = (self.st.base / rel).read_text(encoding="utf-8")
        return {"aops": {aop: text}, "catalogos": catalogs}

    def _answer_example(self) -> str:
        found = sorted((self.st.base / "respostas").glob("**/*.yaml"))
        return found[0].read_text(encoding="utf-8") if found else ANSWER_FORMAT

    def _run_values(self, run_id: str) -> dict[str, Any]:
        events = self.st.trail.events(run_id)
        root = next(e for e in events if e.type == "call_started" and not e.data.get("parent_call"))
        values = {k: v["v"] for k, v in root.data["inputs"].items()}
        for e in events:
            if e.type == "step_finished" and e.call_id == root.call_id:
                values.update({k: v["v"] for k, v in (e.data.get("writes") or {}).items()})
        return values

    async def _draft_conversation(self, context: dict[str, Any], mode: str, check_aop: CheckAop | None) -> dict[str, Any]:
        if mode == "controlado":
            path = self.st.home / "controlado" / "aprendizado.yaml"
            data = yaml.safe_load(path.read_text(encoding="utf-8")) if path.exists() else {}
            for c in data.get("candidatos_conversa", []):
                if all(context.get(k) == v for k, v in (c.get("quando") or {}).items()):
                    from aopkb.agency.models import _fill

                    env = {k: str(v) for k, v in context.items() if isinstance(v, str | int)}
                    return _fill(dict(c), env)
            raise AopkbError(f"sem roteiro de candidato para {context.get('tipo')} no modo controlado")
        return await self._draft_live(context, check_aop)

    async def _open(self, draft: dict[str, Any], actor: Actor, mode: str, *, aop: str | None, version: int | None,
                    origins: list[dict[str, Any]], conversation: str | None = None, learning: str = "procedimental") -> str:
        seq = self.st.trail.next_seq("propostas")
        pid = f"P-{seq:04d}"
        changes, impact = await self._changes(pid, draft, actor)
        agent = {"kind": "agente", "gerado_por": actor.to_obj(), "modelo": "deterministico" if mode == "controlado" else "agente"}
        data = {"dominio_de_aprendizado": learning, "aop": aop, "versao": version, "passo": None, "linha": None,
                "origens": origins, "ocorrido": str(draft.get("ocorrido", "")).strip(),
                "solucao": str(draft.get("solucao", "")).strip(), "aplicabilidade": str(draft.get("aplicabilidade", "")).strip(),
                "riscos": str(draft.get("riscos", "")).strip(), "mudancas": changes,
                "testes": [rel for c in changes if c["tipo"] == "teste" for rel in c["arquivos"]], "impacto": impact,
                "autor": agent, "evidencias": []}
        self.st.trail.insert("propostas", {"proposta_id": pid, "seq": seq, "at": utcnow(), "data": jsonutil.dumps(data)})
        Proposals(self.st)._event(pid, "estado", Actor("agente"), {"para": "aberta"})
        self.st.trail.append(Event("learning_event_captured", run_id=None, conversation_id=conversation, actor=actor.to_obj(),
                                   data={"proposta": pid, "origem": origins[0]["tipo"]}))
        return pid

    async def generate_from_run(self, run_id: str, call_id: str, actor: Actor, check_aop: CheckAop | None = None) -> str:
        if actor.role != "operador":
            raise Refused("gerar um candidato pede o papel operador", "papel")
        from aopkb.harness.process import ProcessHarness

        harness = ProcessHarness(self.st)
        actor = harness.execution_actor(run_id, actor, "gerar proposta", call_id)
        calls = harness.subtree(run_id, call_id)
        events = self.st.trail.events(run_id)
        ext = next((e for e in events if (address := applied_extension_gap(e)) and (e.call_id in calls or address[0] in calls)), None)
        if ext is None:
            raise AopkbError(f"não há extensão autorizada em {call_id}")
        gap_addr = tuple(ext.data["gap"])
        gap = next(e for e in events if e.type in ("gap_detected", "gap_diagnosis_requested") and e.address == gap_addr)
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
        gap_domain = gap_call.data["aop"].split(".", 1)[0]
        borrowed = actor.domain is not None and actor.domain != gap_domain
        target = gap_call if borrowed else splice_call
        context = {"lacuna": gap.data, "diagnostico": diag.data["diagnostico"], "plano": plan.text if plan else None,
                   "desfecho": next((e.data.get("outcome") for e in events if e.type == "call_finished"
                                     and e.call_id == ext.call_id), None),
                   "artefatos": {"integracao": _spec_view(spec), "skill": skill_src},
                   "aop": target.data["aop"],
                   "textos": self._current_texts(spec, [str(gap_call.data.get("aop")), str(splice_call.data.get("aop"))])}
        draft = await self._draft(context, self.st.trail.run_row(run_id)["data_mode"], check_aop)
        agent = {"kind": "agente", "gerado_por": actor.to_obj(), "modelo": "deterministico" if
                 self.st.trail.run_row(run_id)["data_mode"] == "controlado" else "agente"}
        seq = self.st.trail.next_seq("propostas")
        pid = f"P-{seq:04d}"
        changes, impact = await self._changes(pid, draft, actor)
        data = {
            "dominio_de_aprendizado": "procedimental", "aop": target.data["aop"],
            "versao": target.data.get("version"), "passo": gap.step_id if borrowed else ext.step_id,
            "linha": gap.line if borrowed else ext.line,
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
        if borrowed:
            data.update(dominio_origem=actor.domain, dominio_curadoria=gap_domain)
        self.st.trail.insert("propostas", {"proposta_id": pid, "seq": seq, "at": utcnow(), "data": jsonutil.dumps(data)})
        props = Proposals(self.st)
        props._event(pid, "estado", Actor("agente"), {"para": "aberta"})
        self.st.trail.append(Event("learning_event_captured", run_id=run_id, call_id=ext.call_id, step_id=ext.step_id,
                                   actor=actor.to_obj(), data={"proposta": pid, "origem": "extensao"}))
        return pid


ANSWER_KEYS = ("resposta", "versao", "pergunta_canonica", "texto", "fontes", "classe", "canais", "parafrase", "dono")
ANSWER_FORMAT = """# arquivo respostas/<dominio>/<id>.v1.yaml; artefato resposta:<dominio>.<id>
resposta: <dominio>.<id>
versao: 1
pergunta_canonica: <a pergunta, como o cliente a faria>
variacoes:
  - <outra forma de perguntar>
texto: <o texto aprovado da resposta, em uma linha ou em bloco com |>
fontes: [<nomes de fontes do catálogo>]
classe: publico
canais: [conversa, processo]
vigencia: {de: <AAAA-MM-DD>}
parafrase: permitida
trechos_literais:
  - <frase do texto que nunca muda, copiada palavra por palavra>
dono: <dominio>/politica
"""


def _mapping(content: str) -> dict[str, Any] | None:
    try:
        data = yaml.safe_load(content)
    except yaml.YAMLError:
        return None
    return data if isinstance(data, dict) else None


def _domain(artifact: str) -> str:
    kind, _, name = artifact.partition(":")
    if kind == "skill":
        return name.split("/", 1)[0]
    if kind in ("aop", "teste", "resposta"):
        return name.split(".", 1)[0]
    return "cadastros" if kind in ("vocabulario", "integracao") else ""


def load_case_files(base: Path, files: dict[str, str]) -> None:
    for rel, content in files.items():
        path = base / rel
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(content, encoding="utf-8")
