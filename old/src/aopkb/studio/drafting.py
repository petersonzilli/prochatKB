"""Rascunho de AOP a partir de instrucoes em linguagem natural (docs/specs/aprendizado.md, INT-13).

O modelo so propoe um texto. O rascunho passa pelo mesmo compilador que qualquer
outro, e nada e publicado: o arquiteto revisa, edita e publica (INT-17, INT-56).
"""

from __future__ import annotations

import asyncio
import re
from collections.abc import Callable
from dataclasses import dataclass
from pathlib import Path
from typing import Any

import yaml

from aopkb.catalog.loader import Catalog
from aopkb.core.durations import to_seconds
from aopkb.core.errors import AopkbError
from aopkb.core.ports import IntegrationPort
from aopkb.core.records import ActionRequest, Actor, DataMode

INTEGRATION = "llm.rascunhar_aop"
NAME_RE = re.compile(r"^[a-z][a-z0-9_]*$")
MAX_ROUNDS = 2  # o rascunho e uma rodada de correcao com os erros do compilador

GUIDE = """Escreva um rascunho de AOP em português estruturado, a partir das instruções do arquiteto.

Regras:
- Use só campos, tipos, integrações, cálculos, guardrails, recursos e papéis que estão em `catalogos`. Não invente nomes.
- Siga a forma dos `exemplos`: são AOPs publicadas do mesmo domínio.
- Se as instruções não disserem uma condição, um dado ou o que fazer em um caminho de exceção (por exemplo, quando uma \
integração esgota as tentativas), não adivinhe: devolva `rascunho` nulo e as dúvidas em `perguntas`, uma por item.
- Quando `respostas` trouxer as respostas do arquiteto, use-as e não repita as perguntas.
- Quando `erros_de_compilacao` vier preenchido, corrija `rascunho_anterior` e devolva o texto inteiro corrigido.
- Com o rascunho pronto, devolva `perguntas` vazia.

Forma do texto (indentação de dois espaços, sem tabulações):
- Cabeçalho, nesta ordem: `aop: <dominio>/<nome>`, `versao: 1`, `nome:`, `descricao:` (uma frase), `entradas:` (campos ou \
`nenhuma`), `saidas:`, e, se houver, `saidas_condicionais:`, `desfechos:`; depois `recursos:` (nomes ou `nenhum`), e, se \
houver, `guardrails:` e `alcadas:` (uma por linha, `nome: papel`); por fim `limites:` com `tempo_maquina`, `espera_humana` \
e `chamadas_de_modelo`.
- `passos:` e as instruções:
  - `campo = executar <integração>:` com as opções, nesta ordem: `com:` (parametro = expressão), `instrucao:` (só para \
integração de modelo), `pos_condicao:` (obrigatória em navegador), `ajustavel:`, `tentativas:`, `prazo:`, `ao_esgotar:` \
(`pausar` ou `encerrar como <desfecho>`).
  - `campo = calcular <função> com parametro = expressão, ...`
  - `campo = chamar <dominio>/<nome>.v<N> com parametro = expressão, ...`
  - `solicitar a <papel>:` com `pergunta:`, `mostrar:`, `campos:`, `alcada:`, `prazo:`, `ao_expirar:`.
  - `se <condição>:`, `senao se <condição>:`, `senao:`.
  - `escolher conforme <expressão>:` com casos `quando <valor>, <valor>:` e, por último e obrigatório, `outro:`.
  - `repetir ate <condição>, no maximo <N> vezes:`
  - `<lista> = para cada <item> em <lista>, no maximo <N> itens:` com `coletar <campo>` no fim do bloco.
  - `devolver <campo>, <campo>` ou `encerrar como <desfecho>`.
- Uma integração com mais de uma saída usa `a, b = executar ...`, na ordem das saídas do catálogo.
- Os recursos de toda integração usada entram em `recursos`. Os limites cobrem o pior caso.
- Não há aritmética nas expressões: contas ficam em `calcular`."""


class DraftingError(AopkbError):
    """O rascunho por instrucoes nao pode ser pedido ou a resposta do modelo nao serve."""


@dataclass(frozen=True)
class Drafted:
    aop: str
    path: Path | None  # o rascunho gravado, se o modelo o escreveu
    questions: tuple[str, ...]  # duvidas do assistente, para o arquiteto responder
    errors: tuple[str, ...]  # erros de compilacao que restaram depois da rodada de correcao
    rounds: int  # quantas vezes o modelo foi acionado
    questions_file: Path | None = None


def reference(catalog: Catalog) -> dict[str, Any]:
    """O que o modelo pode usar: os nomes e os contratos dos catalogos, sem enderecos nem segredos."""
    contracts = catalog.contracts
    return {
        "tipos": {name: item.model_dump(exclude_none=True) for name, item in contracts.types.items()},
        "campos": {name: {"tipo": item.tipo, "significado": item.significado} for name, item in contracts.fields.items()},
        "integracoes": {
            name: {"efeito": spec.effect, "recurso": spec.resource, "entradas": spec.inputs, "saidas": spec.outputs}
            for name, spec in contracts.integrations.items()
            if spec.via != "local" and name != INTEGRATION
        },
        "calculos": {
            name: {"entradas": spec.inputs, "saidas": spec.outputs}
            for name, spec in contracts.integrations.items()
            if spec.via == "local" and not name.startswith("local.")
        },
        "guardrails": {name: spec.description for name, spec in contracts.guardrails.items()},
        "recursos": {name: spec.descricao for name, spec in catalog.resources.items()},
        "papeis": list(catalog.domains.get("papeis", [])),
    }


async def draft_from_instructions(
    port: IntegrationPort,
    catalog: Catalog,
    drafts: Path,
    compile_draft: Callable[[Path], Any],
    *,
    instructions: str,
    domain: str,
    name: str,
    answers: list[str],
    examples: list[str],
    actor: Actor,
    data_mode: DataMode,
) -> Drafted:
    if not instructions.strip():
        raise DraftingError("as instrucoes estao vazias")
    if not NAME_RE.match(name):
        raise DraftingError(f"nome invalido: {name}. Use letras minusculas, numeros e `_`.")
    area, _, sub = domain.partition(".")
    known = catalog.domains.get(area, {}).get("subdominios", {}) if isinstance(catalog.domains.get(area), dict) else {}
    if sub not in known:
        raise DraftingError(f"dominio fora do catalogo: {domain}")
    try:
        spec = catalog.contracts.integration(INTEGRATION)
    except KeyError as error:
        raise DraftingError(str(error.args[0])) from None

    aop = f"{domain}/{name}"
    path = drafts / f"{name}.aop"
    questions_file = drafts / f"{name}.perguntas.yaml"
    asked: list[str] = []
    if questions_file.exists():
        asked = list((yaml.safe_load(questions_file.read_text(encoding="utf-8")) or {}).get("perguntas", []))
    if answers and len(answers) != len(asked):
        raise DraftingError(f"ha {len(asked)} perguntas em aberto e {len(answers)} respostas. Responda cada pergunta, na ordem.")
    inputs: dict[str, Any] = {
        "instrucoes": instructions.strip(),
        "aop": aop,
        "catalogos": reference(catalog),
        "exemplos": examples,
        "respostas": [{"pergunta": question, "resposta": answer} for question, answer in zip(asked, answers, strict=True)],
        "rascunho_anterior": None,
        "erros_de_compilacao": [],
    }

    errors: list[str] = []
    for round_ in range(1, MAX_ROUNDS + 1):
        request = ActionRequest(
            integration=INTEGRATION,
            inputs=inputs,
            run_id="autoria",
            call_id=name,
            actor=actor,
            data_mode=data_mode,
            timeout_seconds=to_seconds(spec.timeout),
            idempotency_key=f"autoria/{name}/{round_}",
            resources_in_scope=frozenset({spec.resource or ""}),
            instruction=GUIDE,
        )
        try:
            observation = await asyncio.wait_for(port.invoke(request), to_seconds(spec.timeout))
        except TimeoutError:
            raise DraftingError(f"o modelo nao respondeu em {spec.timeout}") from None
        if observation.result != "ok":
            raise DraftingError(f"o modelo nao devolveu um rascunho: {observation.reason}")
        problems = catalog.contracts.check_record(observation.output, spec.outputs, INTEGRATION)
        if problems:
            raise DraftingError("a resposta do modelo esta fora do contrato: " + "; ".join(problems))
        text, questions = observation.output.get("rascunho"), [str(item) for item in observation.output.get("perguntas") or []]
        if not text:
            if not questions:
                raise DraftingError("o modelo nao devolveu rascunho nem perguntas")
            drafts.mkdir(parents=True, exist_ok=True)
            questions_file.write_text(
                yaml.safe_dump({"aop": aop, "perguntas": questions}, allow_unicode=True, sort_keys=False), encoding="utf-8"
            )
            return Drafted(aop, None, tuple(questions), (), round_, questions_file)
        drafts.mkdir(parents=True, exist_ok=True)
        path.write_text(text.rstrip("\n") + "\n", encoding="utf-8")
        questions_file.unlink(missing_ok=True)
        try:
            compile_draft(path)
            return Drafted(aop, path, (), (), round_)
        except AopkbError as error:
            errors = [str(problem) for problem in getattr(error, "problems", None) or [error]]
        inputs = {**inputs, "rascunho_anterior": path.read_text(encoding="utf-8"), "erros_de_compilacao": errors}
    return Drafted(aop, path, (), tuple(errors), MAX_ROUNDS)
