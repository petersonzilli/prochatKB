"""Studio: authoring, compile, compare, test, publication, local adjustments.
The only module that publishes (R6)."""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass, field, replace
from pathlib import Path
from typing import Any

import yaml

from aopkb.catalog.loader import validate as validate_catalog
from aopkb.compiler.compiler import CompileResult, compatibility, compile_text
from aopkb.core import jsonutil
from aopkb.core.blueprint import Blueprint, from_yaml, revision_id, to_yaml, walk
from aopkb.core.contracts import IntegrationSpec
from aopkb.core.durations import to_seconds
from aopkb.core.errors import AopkbError, Refused
from aopkb.core.events import Actor, Event
from aopkb.core.ids import domain_of, parse_ref, short_name
from aopkb.core.ports import ActionRequest, Revision
from aopkb.core.types import parse_type
from aopkb.language.errors import AopSyntaxError
from aopkb.language.parser import read
from aopkb.language.printer import print_text
from aopkb.registry.index import compatible_resolutions
from aopkb.registry.publication import Publisher
from aopkb.station.access import Access


class CandidateSource:
    """Registry plus candidate revisions: the compiler's BlueprintSource and the executor's RuntimeSource."""

    def __init__(self, registry: Any, trail: Any, candidates: list[Blueprint] | None = None,
                 resolve_override: dict[str, int] | None = None) -> None:
        self.reg = registry
        self.trail = trail
        self.cands: dict[tuple[str, int], Revision] = {}
        self.override = resolve_override or {}
        for bp in candidates or []:
            y = to_yaml(bp)
            # a candidate is recorded apart from the published revision with the same content
            self.cands[(bp.aop, bp.version)] = Revision(revision_id(y + "# candidata\n"), bp, print_text(bp)[0],
                                                        origin="candidata")

    def get(self, aop: str, version: int) -> Blueprint | None:
        if (aop, version) in self.cands:
            return self.cands[(aop, version)].blueprint
        return self.reg.get(aop, version)

    def resolve_compatible(self, caller: str, callee: str, min_version: int, caller_version: int | None = None) -> int:
        if callee in self.override:
            return self.override[callee]
        return self.reg.resolve_compatible(caller, callee, min_version, caller_version)

    def revision_for(self, aop: str, version: int) -> Revision:
        if (aop, version) in self.cands:
            return self.cands[(aop, version)]
        return self.reg.revision_for(aop, version)

    def revision(self, rid: str) -> Revision:
        for rev in self.cands.values():
            if rev.revision_id == rid:
                return rev
        return self.reg.revision(rid)

    def resolutions(self, bp: Blueprint) -> dict[str, int]:
        return compatible_resolutions(bp, self.get, self.resolve_compatible)


@dataclass
class CaseResult:
    case: str
    ok: bool
    detail: str
    run_id: str | None = None


@dataclass
class PublishResult:
    blueprint: Blueprint
    commit: str
    compatible: bool | None
    incompatibility: list[str] = field(default_factory=list)
    cases: list[CaseResult] = field(default_factory=list)
    homologations: list[dict[str, Any]] = field(default_factory=list)
    dependents_opened: list[str] = field(default_factory=list)


@dataclass
class CatalogPublication:
    commit: str
    files: list[str]
    other_files: list[str]


class Studio:
    def __init__(self, station: Any) -> None:
        self.st = station

    # -- drafts ------------------------------------------------------------------------------------
    def draft_path(self, name: str) -> Path:
        p = Path(name)
        if p.suffix == ".aop" and p.exists():
            return p
        n = name.rsplit("/", 1)[-1].removesuffix(".aop")
        return self.st.drafts / f"{n}.aop"

    def check_text(self, text: str, catalog: Any = None) -> str:
        """Compile errors of an AOP text against the published base (or the given catalog, such as one with a
        draft's vocabulary applied), rendered for a person or an agent; '' when it compiles."""
        res = self.compile_candidate(text, catalog)
        if res.blueprint is None:
            return "\n\n".join(p.render() for p in res.errors)
        return self.policy_problems(res)

    def compile_candidate(self, text: str, catalog: Any = None) -> CompileResult:
        reg = self.st.registry
        return compile_text(text, catalog or self.st.catalog(), CandidateSource(reg, self.st.trail),
                            published=reg.all_latest(), distinct=reg.distinct_codes())

    def recompile_published(self, bp: Blueprint, source: CandidateSource, published: list[Blueprint]) -> CompileResult:
        """Check a published caller against candidate artifacts or version overrides."""
        return compile_text(print_text(bp)[0], self.st.catalog(), source, published=[b for b in published if b.aop != bp.aop],
                            distinct=self.st.registry.distinct_codes())

    def fit_recovery_time(self, text: str, catalog: Any) -> str | None:
        """Set the draft's declared time to its computed bound for the owner's review."""
        result = self.compile_candidate(text, catalog)
        bp = result.blueprint
        if bp is None:
            return None
        for key in ("machine_time", "human_wait"):
            declared = bp.limits_declared.get(key)
            computed = bp.limits_computed.get(key)
            if declared and computed and to_seconds(computed) > to_seconds(declared):
                bp.limits_declared[key] = computed
        return print_text(bp)[0]

    def policy_problems(self, res: CompileResult) -> str:
        """What stops a compiled AOP from being published under its domain's minimum signature, with the compiler's
        findings that denied each missing extension; '' when it can be published."""
        try:
            self.check_signature_policy(res.blueprint, "publicar")  # type: ignore[arg-type]
        except Refused as exc:
            return "\n\n".join([str(exc)] + [p.render() for p in res.findings])
        return ""

    def compile(self, name: str, *, write: bool = True) -> CompileResult:
        path = self.draft_path(name)
        if not path.exists():
            raise AopkbError(f"rascunho não encontrado: {path}")
        text = path.read_text(encoding="utf-8")
        res = self.compile_candidate(text)
        if write and res.text is not None and res.text != text:
            path.write_text(res.text, encoding="utf-8")
        cand = path.with_suffix(".candidato.blueprint.yaml")
        if write and res.blueprint is not None:
            cand.write_text(to_yaml(res.blueprint), encoding="utf-8")
        elif write and cand.exists():
            cand.unlink()
        return res

    def compare(self, name: str) -> dict[str, Any]:
        res = self.compile(name)
        if res.blueprint is None:
            raise AopkbError("o rascunho não compila:\n" + res.render())
        bp = res.blueprint
        reg = self.st.registry
        versions = [r["version"] for r in reg.rows(bp.aop) if r["version"] < bp.version] or [r["version"] for r in reg.rows(bp.aop)]
        if not versions:
            return {"origem": None, "diff": "", "resumo": ["AOP nova: sem versão de origem"]}
        old = reg.get(bp.aop, max(versions))
        assert old is not None
        old_text, new_text = print_text(old)[0], res.text or ""
        diff = "".join(difflib.unified_diff(old_text.splitlines(True), new_text.splitlines(True),
                                            f"{old.ref}", f"rascunho {bp.ref}"))
        old_steps = {self._fp(s): s for s in walk(old.body)}
        new_steps = {self._fp(s): s for s in walk(bp.body)}
        added = [s for k, s in new_steps.items() if k not in old_steps]
        removed = [s for k, s in old_steps.items() if k not in new_steps]
        summary = [f"passos novos: {len(added)}", f"passos retirados: {len(removed)}"]
        for label, a, b in (("contrato", (old.inputs, old.outputs, old.optional_outputs, old.outcomes),
                             (bp.inputs, bp.outputs, bp.optional_outputs, bp.outcomes)),
                            ("escopo", old.resource_names, bp.resource_names),
                            ("limites", old.limits_computed, bp.limits_computed),
                            ("assinatura", old.signature, bp.signature)):
            summary.append(f"{label}: {'igual' if a == b else 'mudou'}")
        ok, why = compatibility(bp, old, self.st.catalog().vocab)
        summary.append("compatível com a versão anterior" if ok else "incompatível: " + "; ".join(why))
        return {"origem": old.ref, "diff": diff, "resumo": summary}

    @staticmethod
    def _fp(s: Any) -> str:
        d = {k: v for k, v in s.__dict__.items() if k not in ("id", "line", "comment", "branches", "body", "reads")}
        return json.dumps(d, sort_keys=True, default=str)

    def open_version(self, ref: str, new_version: bool = False) -> Path:
        r = parse_ref(ref)
        bp = self.st.registry.get(r.aop, r.version)
        if bp is None:
            raise AopkbError(f"versão não publicada: {ref}")
        if new_version:
            bp.version = (self.st.registry.latest(r.aop) or r.version) + 1
        path = self.draft_path(short_name(r.aop))
        path.parent.mkdir(parents=True, exist_ok=True)
        path.write_text(print_text(bp)[0], encoding="utf-8")
        meta = path.with_suffix(".origem.yaml")
        meta.write_text(yaml.safe_dump({"origem": ref}), encoding="utf-8")
        return path

    # -- regression cases and test runs ---------------------------------------------------------------
    def cases(self, aop: str) -> list[tuple[Path, dict[str, Any]]]:
        dom, rest = aop.split(".", 1)
        sub, name = rest.split("/", 1)
        folder = self.st.base / "testes" / dom / sub / name
        return [(p, yaml.safe_load(p.read_text(encoding="utf-8"))) for p in sorted(folder.glob("*.yaml"))]

    async def run_case(self, case: dict[str, Any], source: CandidateSource, bp: Blueprint, actor: Actor) -> CaseResult:
        from aopkb.harness.process import ProcessHarness

        h = ProcessHarness(self.st, poll_interval=0.05)
        try:
            rep = await h.start(bp.aop, bp.version, dict(case.get("entradas") or {}), actor, mode=case.get("modo", "controlado"),
                                supervision="excecao", test=True, source=source, resolutions=source.resolutions(bp))
        except AopkbError as exc:
            return CaseResult(case.get("caso", "?"), False, f"não iniciou: {exc}")
        expect = case.get("espera") or {}
        if rep.state != "concluida":
            from aopkb.core import history

            why = "; ".join(f"{p.call_id} linha {p.line}: {p.reason}" for p in history.pending(self.st.trail.events(rep.run_id)))
            return CaseResult(case.get("caso", "?"), False, f"a execução ficou {rep.state}" + (f" ({why})" if why else ""),
                              rep.run_id)
        if expect.get("desfecho") and rep.outcome != expect["desfecho"]:
            return CaseResult(case.get("caso", "?"), False, f"desfecho {rep.outcome}, esperado {expect['desfecho']}", rep.run_id)
        for path, want in (expect.get("saidas") or {}).items():
            got = _path(rep.outputs, path)
            if jsonutil.normalized(got) != jsonutil.normalized(want):
                return CaseResult(case.get("caso", "?"), False, f"{path} = {got!r}, esperado {want!r}", rep.run_id)
        return CaseResult(case.get("caso", "?"), True, "confere", rep.run_id)

    async def run_cases(self, bp: Blueprint, source: CandidateSource, actor: Actor) -> list[CaseResult]:
        return [await self.run_case(c, source, bp, actor) for _, c in self.cases(bp.aop)]

    async def test(self, name: str, inputs: dict[str, Any] | None, actor: Actor, case: str | None = None, *,
                   access: Access | None = None) -> Any:
        from aopkb.harness.process import ProcessHarness

        res = self.compile(name)
        if res.blueprint is None:
            raise AopkbError("o rascunho não compila:\n" + res.render())
        bp = res.blueprint
        if access:
            actor = access.acting_in(bp.domain, "testar AOP")
        src = CandidateSource(self.st.registry, self.st.trail, [bp])
        mode = "controlado"
        if case:
            run_id, call_id = case.split("/", 1)
            if access:
                access.run(run_id, "testar com caso gravado")
            started = [e for e in self.st.trail.events(run_id) if e.type == "call_started" and e.call_id == call_id]
            if not started:
                raise AopkbError(f"chamada não encontrada: {case}")
            inputs = {k: v["v"] for k, v in started[0].data["inputs"].items()}
            mode = self.st.trail.run_row(run_id)["data_mode"]
        h = ProcessHarness(self.st, poll_interval=0.1)
        return await h.start(bp.aop, bp.version, inputs or {}, actor, mode=mode, supervision="excecao", test=True,
                             source=src, resolutions=src.resolutions(bp))

    # -- publication ------------------------------------------------------------------------------------
    def _require(self, actor: Actor, role: str, what: str) -> None:
        if actor.role != role:
            raise Refused(f"{what} pede o papel {role}; o papel ativo é {actor.role}", "papel")

    def require_aop_publisher(self, aop: str, actor: Actor) -> Actor:
        domain = domain_of(aop)
        scoped = replace(actor, domain=actor.domain or domain)
        user = self.st.users.get(actor.user or "")
        if scoped.domain != domain:
            reason = f"{aop} pertence a {domain}; o domínio ativo é {scoped.domain}"
        elif (actor.kind != "usuario" or actor.role != "arquiteto" or user is None or not user.active
              or domain not in self.st.catalog().domains or not user.has_domain_role("arquiteto", domain)):
            reason = f"publicar {aop} pede o papel arquiteto no domínio {domain}"
        else:
            return scoped
        self.st.trail.append(Event("act_refused", actor=scoped.to_obj(), data={"act": "publicar AOP", "aop": aop, "reason": reason}))
        raise Refused(reason, "dominio")

    async def publish_catalog(self, message: str, actor: Actor, *, proposals: list[str] | None = None) -> CatalogPublication:
        reg = self.st.registry
        publisher = Publisher(reg)
        user, role = actor.user or "", actor.role or ""
        summary = f"catalogo: {message}"
        if role == "engenharia":
            account = self.st.users.get(user)
            if account is None:
                raise Refused("publicar catálogo exige um usuário de engenharia")
            actor = Access(self.st, account, actor).engineering("publicar catálogo")
        with publisher.locked():
            cat = self.st.catalog()
            problems = validate_catalog(cat, functions_in_code=self.st.functions.names(), skill_exists=self.st.skills.exists)
            if problems:
                raise AopkbError("catálogo inconsistente:\n" + "\n".join(f"- {p}" for p in problems))
            owned = {f"catalogos/{path}" for path in cat.files_owned_by(role)
                     if actor.domain is None or path.partition("/")[0] == actor.domain}
            changed = reg.git.run("diff", "--name-only", "HEAD", "--", "catalogos").splitlines()
            added = reg.git.run("ls-files", "--others", "--exclude-standard", "--", "catalogos").splitlines()
            paths = sorted(set(changed + added))
            files = [path for path in paths if path in owned]
            others = [path for path in paths if path not in owned]
            commit = None
            if files:
                source = CandidateSource(reg, self.st.trail)
                for bp in reg.all_latest():
                    for result in await self.run_cases(bp, source, actor):
                        if not result.ok:
                            raise AopkbError(f"regressão falhou em {bp.ref} · {result.case}: {result.detail}")
            else:
                pending = publisher.pending_catalog_commit(summary, user=user, role=role, proposals=proposals or [])
                if pending is None or not set(pending[1]) <= owned:
                    detail = f"; alterados: {', '.join(others)}" if others else ""
                    raise AopkbError(f"nenhum arquivo alterado pertence ao papel {actor.role}{detail}")
                commit, files = pending
            commit = publisher.commit_files(files, summary, user=user, role=role, kind="catalogo", ref=", ".join(files),
                                            proposals=proposals, commit=commit)
        return CatalogPublication(commit, files, others)

    async def publish(self, name: str, actor: Actor, *, proposals: list[str] | None = None,
                      open_dependents: bool = False) -> PublishResult:
        pub = Publisher(self.st.registry)
        with pub.locked():
            return await self._publish(name, actor, pub, proposals=proposals, open_dependents=open_dependents)

    async def _publish(self, name: str, actor: Actor, pub: Publisher, *, proposals: list[str] | None = None,
                       open_dependents: bool = False, via_proposal: bool = False) -> PublishResult:
        self._require(actor, "arquiteto", "publicar uma AOP")
        res = self.compile(name)
        if res.blueprint is None:
            raise AopkbError("o rascunho não compila:\n" + res.render())
        bp = res.blueprint
        actor = self.require_aop_publisher(bp.aop, actor)
        reg = self.st.registry
        props = list(proposals or [])
        user, role = actor.user or "", actor.role or ""
        latest = reg.latest(bp.aop)
        existing = reg.row(bp.aop, bp.version)
        if existing is not None and not (
            existing["text"] == res.text and existing["publisher"] == user and existing["role"] == role
            and json.loads(existing["proposals"]) == props
            and ((via_proposal and props) or (bp.version == latest and not pub.publication_recorded(
                "aop", bp.ref, existing["commit_ref"])))
        ):
            existing = None
        expected = (latest or 0) + 1
        if existing is None and bp.version != expected:
            raise AopkbError(f"a próxima versão de {bp.aop} é {expected}; o rascunho declara {bp.version}")
        if existing is not None:
            bp = from_yaml(existing["blueprint"])
            latest = bp.version - 1
        self.check_signature_policy(bp, "publicar")
        if props:
            from aopkb.learning.proposals import Proposals
            Proposals(self.st).check_publishable(props, bp)
        compatible: bool | None = None
        why: list[str] = []
        if latest:
            old = reg.get(bp.aop, latest)
            assert old is not None
            compatible, why = compatibility(bp, old, self.st.catalog().vocab)
        src = CandidateSource(reg, self.st.trail, [bp])
        cases = await self.run_cases(bp, src, actor)
        failed = [c for c in cases if not c.ok]
        if failed:
            raise AopkbError("casos de regressão falharam:\n" + "\n".join(f"- {c.case}: {c.detail}" for c in failed))
        self.require_aop_publisher(bp.aop, actor)
        commit = existing["commit_ref"] if existing else pub.publish_aop(
            bp, user=user, role=role, proposals=props, summary=f"{bp.name} — versão {bp.version}")
        result = PublishResult(bp, commit, compatible, why, cases)
        # the publisher's own compatible calls resolve as the compiler resolved them
        for c in bp.calls:
            if c["compatible"]:
                recorded = next((h for h in reg.homologations(c["aop"])
                                 if h["commit_ref"] == commit and h["caller"] == bp.aop
                                 and h["caller_version"] == bp.version and h["resolved"] >= c["version"]), None) if existing else None
                v = recorded["resolved"] if recorded else reg.resolve_compatible(bp.aop, c["aop"], c["version"])
                if recorded is None:
                    pub.record_homologation(bp, c["aop"], v, True, [x.case for x in cases], "publicação do chamador", commit=commit)
                result.homologations.append({"chamador": bp.ref, "chamada": c["aop"], "resolvida": v, "ok": True})
        if compatible:
            result.homologations += await self.homologate(bp, actor, pub, commit=commit)
        if props and not via_proposal:
            from aopkb.learning.proposals import Proposals
            Proposals(self.st).mark_published(props, bp.ref, commit, actor)
        if open_dependents:
            for d in reg.callers(bp.aop):
                if d["mode"] == "fixa" and d["version"] == reg.latest(d["aop"]):
                    path = self.open_version(f"{d['aop']}.v{d['version']}", new_version=True)
                    text = path.read_text(encoding="utf-8").replace(f"{bp.aop}.v{latest}", f"{bp.aop}.v{bp.version}")
                    path.write_text(text, encoding="utf-8")
                    result.dependents_opened.append(str(path))
        message = reg.git.run("show", "-s", "--format=%B", commit)
        pub.record_publication("aop", bp.ref, commit, user, role, props, message)
        return result

    async def homologate(self, callee: Blueprint, actor: Actor, pub: Publisher, *, commit: str | None = None) -> list[dict[str, Any]]:
        """Homologates a compatible new version for every caller with a compatible call (registry §3)."""
        reg = self.st.registry
        out = []
        recorded = {(h["caller"], h["caller_version"]): h for h in reg.homologations(callee.aop)
                    if h["resolved"] == callee.version and h["commit_ref"] == commit}
        latest_callers: dict[str, int] = {}
        for c in reg.callers(callee.aop):
            if c["mode"] == "compativel":
                latest_callers[c["aop"]] = max(latest_callers.get(c["aop"], 0), c["version"])
        for caller_aop, caller_v in latest_callers.items():
            caller = reg.get(caller_aop, caller_v)
            assert caller is not None
            if previous := recorded.get((caller_aop, caller_v)):
                item = {"chamador": caller.ref, "chamada": callee.aop, "resolvida": callee.version,
                        "ok": bool(previous["ok"]), "detalhe": previous["detail"]}
                if previous["detail"] != "o chamador não compila com a nova versão":
                    item["casos"] = json.loads(previous["cases"])
                out.append(item)
                continue
            src = CandidateSource(reg, self.st.trail, [], resolve_override={callee.aop: callee.version})
            comp = self.recompile_published(caller, src, reg.all_latest())
            if comp.blueprint is None:
                detail = "o chamador não compila com a nova versão"
                pub.record_homologation(caller, callee.aop, callee.version, False, [], detail, commit=commit)
                out.append({"chamador": caller.ref, "chamada": callee.aop, "resolvida": callee.version, "ok": False,
                            "detalhe": detail})
                continue
            cases = await self.run_cases(caller, src, actor)
            ok = all(c.ok for c in cases)
            detail = "; ".join(f"{c.case}: {c.detail}" for c in cases if not c.ok) or "casos conferem"
            pub.record_homologation(caller, callee.aop, callee.version, ok, [c.case for c in cases], detail, commit=commit)
            out.append({"chamador": caller.ref, "chamada": callee.aop, "resolvida": callee.version, "ok": ok, "detalhe": detail,
                        "casos": [c.case for c in cases]})
        return out

    def check_signature_policy(self, bp: Blueprint, purpose: str) -> None:
        sup = self.st.catalog().supervision.get(bp.domain, {})
        minimum = (sup.get("assinatura_minima") or {}).get(purpose)
        if not minimum:
            return
        sig = bp.signature
        if int(sig.get("fnf", 0)) < int(minimum.get("fnf", 4)):
            raise Refused(f"a assinatura de {bp.ref} tem FNF-{sig.get('fnf')}; o mínimo para {purpose} é FNF-{minimum.get('fnf')}",
                          "assinatura")
        missing = set(minimum.get("extensoes") or []) - set(sig.get("extensions") or [])
        if missing:
            raise Refused(f"a assinatura de {bp.ref} não certifica {', '.join(sorted(missing))}, exigidas para {purpose}",
                          "assinatura")

    def distinct(self, code: str, justification: str, actor: Actor) -> None:
        self._require(actor, "arquiteto", "declarar um par distinto")
        if not justification.strip():
            raise AopkbError("a justificativa é obrigatória")
        Publisher(self.st.registry).declare_distinct(code, justification, actor.user or "", actor.role or "")

    # -- local adjustment (HUM-04) --------------------------------------------------------------------------
    def adjust(self, run_id: str, call_id: str, line: int, instruction: str, justification: str, actor: Actor) -> Event:
        trail = self.st.trail
        events = trail.events(run_id)
        if any(e.type in ("run_finished", "run_failed") for e in events):
            raise Refused("a execução já terminou", "estado")
        from aopkb.harness.process import ProcessHarness

        harness = ProcessHarness(self.st)
        actor = harness.execution_actor(run_id, actor, "ajustar", call_id)
        calls = harness.subtree(run_id, call_id)
        target_call, step = None, None
        for cid in sorted(calls):
            started = [e for e in events if e.type == "call_started" and e.call_id == cid]
            if not started:
                continue
            rev = self.revision_in_force(events, cid, started[0].revision_id or "")
            s = rev.blueprint.find_line(line)
            if s is not None and not any(e.type == "step_started" and e.call_id == cid and e.step_id == s.id for e in events) \
                    and not any(e.type == "call_finished" and e.call_id == cid for e in events):
                target_call, step, base_rev = cid, s, rev
                break
        if step is None or target_call is None:
            raise Refused(f"não há passo pendente na linha {line} em {call_id}", "estado")
        if not step.adjustable_by or (step.instruction is None and step.objective is None):
            raise Refused(f"o passo da linha {line} não é ajustável", "ajuste")
        level = base_rev.blueprint.alcadas.get(step.adjustable_by, {})
        if actor.role not in level.get("roles", []):
            raise Refused(f"a alçada {step.adjustable_by} pede {', '.join(level.get('roles', []))}; o papel ativo é {actor.role}",
                          "alcada")
        if "\n" in instruction or not instruction.strip():
            raise AopkbError("a nova instrução é uma linha de texto")
        if not justification.strip():
            raise AopkbError("a justificativa é obrigatória")
        old_instruction = step.instruction if step.instruction is not None else step.objective
        if instruction == old_instruction:
            raise AopkbError("a nova instrução é igual à atual")
        new_bp = from_yaml(to_yaml(base_rev.blueprint))
        ns = new_bp.step(step.id)
        if ns.instruction is not None:
            ns.instruction = instruction
        else:
            ns.objective = instruction
        text, lines = print_text(new_bp)
        for s in walk(new_bp.body):
            s.line = lines.get(s.id, s.line)
        comp = compile_text(text, self.st.catalog(), CandidateSource(self.st.registry, trail),
                            published=[b for b in self.st.registry.all_latest() if b.aop != new_bp.aop],
                            distinct=self.st.registry.distinct_codes())
        if comp.blueprint is None:
            raise AopkbError("a revisão ajustada não compila:\n" + comp.render())
        adjusted = comp.blueprint
        a_obj, b_obj = json.loads(json.dumps(_strip(to_yaml(adjusted)))), json.loads(json.dumps(_strip(to_yaml(base_rev.blueprint))))
        if _diff_paths(a_obj, b_obj) - {f"step:{step.id}:instruction", f"step:{step.id}:objective"}:
            raise AopkbError("o ajuste mudaria mais que a instrução do passo")
        y = to_yaml(adjusted)
        rev = Revision(revision_id(y), adjusted, comp.text or text, origin="ajuste_local", base=base_rev.revision_id)
        trail.put_revision(rev)
        return trail.append(Event("local_adjustment", run_id=run_id, call_id=target_call, step_id=step.id, line=step.line,
                                  revision_id=rev.revision_id, actor=actor.to_obj(), data={
                                      "revision_id": rev.revision_id, "previous_revision": base_rev.revision_id,
                                      "from_step": step.id, "level": step.adjustable_by, "justification": justification,
                                      "before": old_instruction, "after": instruction}))

    def revision_in_force(self, events: list[Event], call_id: str, rid: str) -> Revision:
        adj = [e for e in events if e.type == "local_adjustment" and e.call_id == call_id]
        rid = adj[-1].data["revision_id"] if adj else rid
        rev = self.st.trail.get_revision(rid)
        if rev is None:
            raise AopkbError(f"revisão não encontrada: {rid}")
        return rev

    # -- draft from instructions (AUT-01) -----------------------------------------------------------------------
    async def draft_from_instructions(self, instructions: str, domain: str, name: str, answers: list[str], actor: Actor,
                                      mode: str = "ao_vivo") -> dict[str, Any]:
        self._require(actor, "arquiteto", "rascunhar a partir de instruções")
        cat = self.st.catalog()
        if domain.split(".", 1)[0] not in cat.domains:
            raise AopkbError(f"domínio desconhecido: {domain}")
        if "." not in domain:
            raise AopkbError("informe o domínio com o subdomínio: --dominio dominio.subdominio")
        aop = f"{domain}/{name}"
        if any(r["aop"] == aop for r in self.st.registry.rows()):
            raise AopkbError(f"{aop} já está publicada; uma nova versão começa por aop abrir")
        path = self.draft_path(name)
        qfile = path.with_suffix(".perguntas.yaml")
        questions = yaml.safe_load(qfile.read_text(encoding="utf-8")) if qfile.exists() else []
        context = {
            "aop": aop, "instrucoes": instructions,
            "perguntas_e_respostas": [{"pergunta": q, "resposta": a} for q, a in zip(questions or [], answers, strict=False)],
            "gramatica": GRAMMAR_SUMMARY,
            "tipos": {n: t.kind for n, t in cat.vocab.types.items()},
            "campos": {n: str(f.tipo) for n, f in cat.vocab.fields.items()},
            "integracoes": {n: {"efeito": s.efeito, "recurso": s.recurso, "entradas": {k: str(v) for k, v in s.entradas.items()},
                                "saidas": {k: str(v) for k, v in s.saidas.items()}} for n, s in cat.integrations.items()},
            "recursos": list(cat.resources), "guardrails": list(cat.contracts.guardrails),
            "exemplos": [r["text"] for r in self.st.registry.rows() if r["domain"] == domain.split(".", 1)[0]][-2:],
        }
        model = self.st.model_port()
        spec = IntegrationSpec(name="modelo.redigir_rascunho_aop", via="modelo", efeito="model", acesso="leitura", recurso="modelo",
                               saidas={"perguntas": parse_type("Lista[Texto]"), "rascunho": parse_type("Texto?")})
        objective = ("Escreva o rascunho da AOP em Português Estruturado. Se faltar uma condição, um dado ou um caminho "
                     "de exceção nas instruções, devolva só perguntas e nenhum rascunho.")
        req = ActionRequest(integration=spec, inputs=context, timeout=180, idempotency_key=f"rascunho:{aop}", data_mode=mode,
                            actor=actor, instruction=objective, output_schema={"perguntas": "Lista[Texto]", "rascunho": "Texto?"})
        obs = await model.invoke(req)
        if obs.result != "ok" or not obs.output:
            raise AopkbError(f"o modelo não respondeu: {obs.reason}")
        out = obs.output
        if out.get("perguntas") and not out.get("rascunho"):
            qfile.write_text(yaml.safe_dump(list(questions or []) + list(out["perguntas"]), allow_unicode=True), encoding="utf-8")
            return {"perguntas": out["perguntas"], "rascunho": None}
        draft = str(out.get("rascunho") or "")
        path.write_text(draft, encoding="utf-8")
        res = self.compile(name)
        if res.blueprint is None:
            req.inputs = dict(context, rascunho_anterior=draft, erros=res.render())
            obs = await model.invoke(req)
            if obs.result == "ok" and obs.output and obs.output.get("rascunho"):
                path.write_text(str(obs.output["rascunho"]), encoding="utf-8")
                res = self.compile(name)
        if res.blueprint is None:
            path.with_suffix(".erros.txt").write_text(res.render(), encoding="utf-8")
        return {"perguntas": [], "rascunho": str(path), "compila": res.blueprint is not None, "erros": res.render()}


GRAMMAR_SUMMARY = (
    "Cabeçalho: aop, versao, nome, descricao, [compartilhada, canais], entradas, saidas, [saidas_condicionais, desfechos "
    "(nome (recusa|encaminhado))], recursos, [guardrails, invariantes, alcadas, agencia], limites (tempo_maquina, "
    "espera_humana, chamadas_de_modelo). Corpo após 'passos:' com recuo de dois espaços. Instruções: campo = executar "
    "<integração>: com/instrucao/pre_condicao/pos_condicao/ajustavel/tentativas/prazo/ao_esgotar; campo = buscar; "
    "campo = calcular <função> com a = x; campo = chamar dominio.sub/nome.vN[+] com a = x; solicitar a <papel|"
    "solicitante|atendente>: pergunta/mostrar/campos/escolher_de/alcada/prazo/ao_expirar; confirmar com solicitante:; "
    "se/senao se/senao; escolher conforme x: quando v: ... outro:; repetir ate c, no maximo N vezes:; lista = para cada i "
    "em l, no maximo N itens[, em paralelo ate K]: ... coletar x; checkpoint \"n\"; devolver a; encerrar como d. "
    "Expressões: ==, !=, <, <=, >, >=, em, e, ou, nao, vazio(x), tamanho(x); sem aritmética.")


def _path(outputs: dict[str, Any], path: str) -> Any:
    parts = path.split(".")
    root = outputs.get(parts[0])
    value = root.get("v") if isinstance(root, dict) and "v" in root else root
    for p in parts[1:]:
        if isinstance(value, list) and p.isdigit():
            value = value[int(p)] if int(p) < len(value) else None
        elif isinstance(value, dict):
            value = value.get(p)
        else:
            return None
    return value


def _strip(y: str) -> dict[str, Any]:
    d = yaml.safe_load(y)
    d.pop("source", None)
    return d


def _diff_paths(a: Any, b: Any, prefix: str = "") -> set[str]:
    """Keys that differ, named by step id when inside a step."""
    out: set[str] = set()
    if isinstance(a, dict) and isinstance(b, dict):
        sid = a.get("id") if "kind" in a else None
        for k in set(a) | set(b):
            if k == "line":
                continue
            if sid and a.get(k) != b.get(k) and not isinstance(a.get(k), list | dict):
                out.add(f"step:{sid}:{k}")
            else:
                out |= _diff_paths(a.get(k), b.get(k), f"{prefix}.{k}")
    elif isinstance(a, list) and isinstance(b, list) and len(a) == len(b):
        for x, y in zip(a, b, strict=True):
            out |= _diff_paths(x, y, prefix)
    elif a != b:
        out.add(prefix)
    return out


__all__ = ["AopSyntaxError", "CandidateSource", "Studio", "read"]
