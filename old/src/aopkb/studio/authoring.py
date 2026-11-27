"""Autoria e publicacao, para o arquiteto (docs/specs/aprendizado.md).

Compilar regrava o rascunho na forma canonica e guarda o blueprint candidato
ao lado dele. Publicar e um ato explicito do arquiteto (INT-17, INT-56).
"""

from __future__ import annotations

import difflib
import json
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path

from aopkb.catalog.loader import Catalog
from aopkb.compiler import compile_doc
from aopkb.core import blueprint_yaml
from aopkb.core.blueprint import ActionStep, Blueprint, SwitchStep, walk
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import AopRef
from aopkb.core.ports import IntegrationPort, TrailPort
from aopkb.core.records import Actor, DataMode, Event, Revision
from aopkb.language import parse, render, text_of
from aopkb.learning import ProposalStore
from aopkb.registry import publication
from aopkb.registry.git import GitRegistry

from . import adjustment, drafting


class NotAllowed(AopkbError):
    """O papel nao pode praticar o ato."""


@dataclass(frozen=True)
class Compiled:
    blueprint: Blueprint
    text: str
    draft: Path
    candidate: Path

    def revision(self, at: datetime) -> Revision:
        """O candidato como revisao `candidata`, para rodar como execucao de teste sem publicar (A-11)."""
        return Revision.build(
            blueprint_yaml=self.candidate.read_text(encoding="utf-8"), aop_text=self.text, origin="candidata", created_at=at
        )


@dataclass(frozen=True)
class Published:
    ref: AopRef
    commit: str
    path: Path
    dependents: tuple[tuple[AopRef, bool], ...]  # quem chama a versao anterior


class Studio:
    def __init__(self, registry: GitRegistry, catalog: Catalog, drafts: Path, proposals: ProposalStore | None = None) -> None:
        self.registry = registry
        self.catalog = catalog
        self.drafts = Path(drafts)
        self.proposals = proposals

    def draft_path(self, name: str) -> Path:
        """Aceita um caminho ou o nome de um rascunho em `rascunhos/`."""
        direct = Path(name)
        if direct.exists():
            return direct
        for candidate in (self.drafts / name, self.drafts / f"{name}.aop"):
            if candidate.exists():
                return candidate
        raise NotFoundError(f"rascunho nao encontrado: {name} (procurado em {self.drafts})")

    def compile(self, draft: Path) -> Compiled:
        """Le, regrava na forma canonica e compila. Levanta `AopSyntaxError` ou `CompileError`."""
        doc = parse(draft.read_text(encoding="utf-8"))
        text, _ = render(doc)
        draft.write_text(text, encoding="utf-8")  # as linhas dos erros sao as da forma canonica
        blueprint = compile_doc(
            doc,
            self.catalog,
            self.registry,
            published=[item for item in self.registry.blueprints() if item.aop != doc["aop"]],
            distinct=self.registry.distinct(),
        )
        candidate = draft.with_name(draft.stem + ".candidato.blueprint.yaml")
        candidate.write_text(blueprint_yaml.dumps(blueprint), encoding="utf-8")
        return Compiled(blueprint, text, draft, candidate)

    async def draft(
        self,
        port: IntegrationPort,
        *,
        instructions: str,
        domain: str,
        name: str,
        actor: Actor,
        answers: list[str] | None = None,
        data_mode: DataMode = "ao_vivo",
    ) -> drafting.Drafted:
        """Cria um rascunho a partir de instrucoes em linguagem natural (INT-13). So o arquiteto pede, e nada e publicado."""
        if actor.papel != "arquiteto":
            raise NotAllowed(f"so o arquiteto cria rascunhos por instrucoes (papel informado: {actor.papel})")
        aop = f"{domain}/{name}"
        if any(ref.aop == aop for ref in self.registry.refs()):
            raise drafting.DraftingError(f"{aop} ja esta publicada. Para mudar, abra a versao com `aop abrir --nova-versao`.")
        latest = {ref.aop: ref for ref in self.registry.refs() if ref.aop.startswith(domain + "/")}  # a ultima de cada AOP
        examples = [text_of(self.registry.get(ref).blueprint()) for ref in latest.values()]
        return await drafting.draft_from_instructions(
            port,
            self.catalog,
            self.drafts,
            self.compile,
            instructions=instructions,
            domain=domain,
            name=name,
            answers=answers or [],
            examples=examples,
            actor=actor,
            data_mode=data_mode,
        )

    def adjust(
        self, trail: TrailPort, *, run_id: str, call_id: str, line: int, instruction: str, justificativa: str, actor: Actor, now: datetime
    ) -> Event:
        """Valida e registra um ajuste local em um passo pendente (INT-48). Nao publica nada."""
        current = adjustment.effective_revision(trail, trail.events(run_id), call_id)
        others = [item for item in self.registry.blueprints() if current is None or item.aop != current.aop]
        return adjustment.adjust(
            trail,
            self.catalog,
            self.registry,
            others,
            self.registry.distinct(),
            run_id=run_id,
            call_id=call_id,
            line=line,
            instruction=instruction,
            justificativa=justificativa,
            actor=actor,
            now=now,
        )

    def open(self, ref: AopRef, *, new_version: bool = False) -> Path:
        """Gera o portugues estruturado de uma versao publicada, em `rascunhos/`."""
        text = text_of(self.registry.get(ref).blueprint())
        if new_version:
            text = text.replace(f"versao: {ref.version}\n", f"versao: {self.registry.latest(ref.aop).version + 1}\n", 1)
        self.drafts.mkdir(parents=True, exist_ok=True)
        path = self.drafts / f"{ref.name}.aop"
        path.write_text(text, encoding="utf-8")
        return path

    def compare(self, draft: Path) -> tuple[str, list[str]]:
        """A diferenca para a versao publicada de origem: o texto e um resumo estrutural."""
        compiled = self.compile(draft)
        versions = [version for version in self.registry.versions(compiled.blueprint.aop) if version < compiled.blueprint.version]
        if not versions:
            return "", [f"{compiled.blueprint.ref} e a primeira versao desta AOP."]
        origin = self.registry.get(AopRef(compiled.blueprint.aop, versions[-1])).blueprint()
        before, after = text_of(origin), compiled.text
        diff = "".join(
            difflib.unified_diff(
                before.splitlines(keepends=True),
                after.splitlines(keepends=True),
                f"{origin.ref} (publicada)",
                f"{compiled.blueprint.ref} (rascunho)",
            )
        )
        return diff, _summary(origin, compiled.blueprint)

    def publish(self, draft: Path, actor: Actor, *, summary: str | None = None, proposals: tuple[str, ...] = ()) -> Published:
        if actor.papel != "arquiteto":
            raise NotAllowed(f"so o arquiteto publica. O papel `{actor.papel}` nao pode publicar.")
        if proposals:
            if self.proposals is None:
                raise NotAllowed("esta estacao nao tem propostas: a publicacao nao pode citar uma.")
            self.proposals.check_publishable(proposals)  # antes do commit: so proposta aprovada e atendida
        compiled = self.compile(draft)
        ref = compiled.blueprint.ref
        previous = [version for version in self.registry.versions(ref.aop) if version < ref.version]
        if summary is None:
            summary = (
                "\n".join(_summary(self.registry.get(AopRef(ref.aop, previous[-1])).blueprint(), compiled.blueprint))
                if previous
                else "Primeira versao."
            )
        commit = publication.publish(self.registry, compiled.blueprint, summary=summary, author=actor.usuario, proposals=proposals)
        compiled.candidate.unlink(missing_ok=True)
        if proposals and self.proposals is not None:
            # INT-55: a versao publicada fica ligada a proposta e, por ela, aos casos e evidencias de origem.
            self.proposals.mark_published(proposals, aop=ref.aop, versao=ref.version, commit=commit, actor=actor)
        dependents = tuple(self.registry.dependents(AopRef(ref.aop, previous[-1]))) if previous else ()
        return Published(ref, commit, self.registry.path(ref), dependents)

    def open_dependents(self, published: Published) -> list[Path]:
        """Abre um rascunho de cada AOP que chama diretamente a versao anterior, ja com a chamada atualizada.

        So a versao mais recente de cada dependente ganha rascunho. Nada e publicado: o arquiteto revisa e publica (INT-56).
        """
        old = AopRef(published.ref.aop, published.ref.version - 1)
        opened: list[Path] = []
        for dependent, direct in published.dependents:
            if not direct or dependent != self.registry.latest(dependent.aop):
                continue
            path = self.open(dependent, new_version=True)
            text = path.read_text(encoding="utf-8")
            path.write_text(text.replace(f"chamar {old}", f"chamar {published.ref}"), encoding="utf-8")
            opened.append(path)
        return opened

    def declare_distinct(self, digest: str, justificativa: str, actor: Actor) -> None:
        if actor.papel != "arquiteto":
            raise NotAllowed("so o arquiteto declara trechos distintos.")
        publication.declare_distinct(self.registry, digest, justificativa, actor.usuario)


def _summary(before: Blueprint, after: Blueprint) -> list[str]:
    """Resumo estrutural: passos, escolhas, contrato, escopo e limites."""
    lines: list[str] = []

    def shape(blueprint: Blueprint) -> dict[str, str]:
        """Cada passo sem linha, comentario e passos internos: estes sao comparados um a um."""
        found = {}
        for step in walk(blueprint.body):
            data = step.model_dump(mode="json", exclude={"line", "comment", "body"})
            if "branches" in data:
                data["branches"] = [branch["when"] for branch in data["branches"]]
            found[step.id] = json.dumps(data, sort_keys=True)
        return found

    def names(blueprint: Blueprint) -> tuple[list[str], list[str]]:
        return [entry.name for entry in blueprint.scope.resources], [entry.name for entry in blueprint.scope.guardrails]

    old, new = shape(before), shape(after)
    added, removed = sorted(set(new) - set(old)), sorted(set(old) - set(new))
    changed = sorted(step for step in set(old) & set(new) if old[step] != new[step])
    if added:
        lines.append(f"Passos acrescentados: {', '.join(added)}.")
    if removed:
        lines.append(f"Passos removidos: {', '.join(removed)}.")
    if changed:
        lines.append(f"Passos alterados: {', '.join(changed)}.")

    def cases(blueprint: Blueprint) -> dict[str, dict[str, str]]:
        """Por escolha, cada valor e o que o caso dele da: o valor atribuido de inicio, ou a posicao do caso."""
        found: dict[str, dict[str, str]] = {}
        for step in walk(blueprint.body):
            if isinstance(step, SwitchStep):
                for position, case in enumerate(step.branches[:-1], start=1):
                    for value in case.when:
                        found.setdefault(step.by, {})[value] = step.result_of(case) or f"caso {position}"
        return found

    was_cases, now_cases = cases(before), cases(after)
    for on in sorted(set(was_cases) & set(now_cases)):
        rows_before, rows_after = was_cases[on], now_cases[on]
        for value in sorted(set(rows_after) - set(rows_before)):
            lines.append(f'Escolha conforme {on}: novo valor "{value}" -> {rows_after[value]}.')
        for value in sorted(set(rows_before) - set(rows_after)):
            lines.append(f'Escolha conforme {on}: valor removido "{value}".')
        for value in sorted(set(rows_before) & set(rows_after)):
            if rows_before[value] != rows_after[value]:
                lines.append(f'Escolha conforme {on}: "{value}" passa de {rows_before[value]} para {rows_after[value]}.')
    instructions_before = {step.id: step.instruction for step in walk(before.body) if isinstance(step, ActionStep) and step.instruction}
    for step in walk(after.body):
        if (
            isinstance(step, ActionStep)
            and step.instruction
            and step.id in instructions_before
            and instructions_before[step.id] != step.instruction
        ):
            lines.append(f'Instrucao do passo {step.id} (linha {step.line}): "{step.instruction}".')
    for label, was_value, now_value in (
        ("Contrato", before.contract, after.contract),
        ("Escopo", names(before), names(after)),
        ("Limites declarados", before.limits.declared, after.limits.declared),
        ("Chamadas", before.calls, after.calls),
        ("Alcadas", before.alcadas, after.alcadas),
    ):
        if was_value != now_value:
            lines.append(f"{label}: alterado.")
    return lines or ["Sem mudanca de comportamento: so comentarios ou descricao."]
