# Spec · Blueprint

The blueprint is the compiled plan the executor follows and the only AOP artifact stored in Git. Models live in `core`; the compiler emits it; the executor, registry, replay and the text printer read it. Requirements: AOP-01 to AOP-07, AUT-02, CMP-12, AUD-06.

## 1. Properties

1. **Complete.** The executor needs nothing beyond the blueprint, the blueprints of its callees and the catalog contracts.
2. **Immutable.** A published file never changes; a change is a new file with a new version.
3. **Reversible.** The Structured Portuguese text is generated from the blueprint without loss of behavior, contracts, calls, scopes or comments: `compilar(gerar_texto(B)) == B`, ignoring only `source.compiler`.
4. **Diff-friendly.** YAML with keys in a fixed order, one per line.
5. **Single format.** Code reads only the current format version.

## 2. Files

- Published: `base/aops/<dominio>/<subdominio>/<nome>.v<N>.blueprint.yaml`. Every version stays in the repository because callers may pin it.
- Ephemeral (plans, investigations, extensions): stored in the trail's revisions table, never in Git, with identifiers `inst/<run>/<kind>-<n>`.
- Candidates: `rascunhos/<nome>.candidato.blueprint.yaml` beside the draft.
- UTF-8, `\n` line endings.

## 3. Format

```yaml
blueprint: 1
aop: cadastros.comum/validar_cliente_pj
version: 1
name: Validar cliente PJ
description: Valida o CNPJ informado, consulta a situação cadastral na Receita e devolve o cliente conferido.
shared: true
channels: [processo]

contract:
  inputs: [cnpj_informado]
  outputs: [cliente]
  optional_outputs: []
  outcomes: {concluido: sucesso, cnpj_invalido: recusa, empresa_inapta: recusa}

scope:
  resources:
    - {name: skills.cadastros, from: cadastros.comum/validar_cliente_pj.v1}
    - {name: receita.cnpjota, from: cadastros.comum/validar_cliente_pj.v1}
  guardrails: []

alcadas: {}
invariants: []
agency: {emergent: false}

limits:
  declared: {machine_time: 3min, human_wait: 0s, model_calls: 0}
  computed: {machine_time: 2min25s, human_wait: 0s, model_calls: 0}

calls: []

signature:
  fnf: 4
  fnf3_search: exact_and_near
  extensions: [B, C]
  ai_level: 0
  emergent_ai_level: null
  proven_conditions: []

source:
  text_sha256: 3f1c…
  compiler: 1.0.0

body:
  - id: p1
    line: 18
    kind: action
    comment: Normalizar o CNPJ informado e conferir os dígitos verificadores.
    effect: none
    op: invoke
    integration: cadastros.validar_cnpj
    reads: [cnpj_informado]
    args: {cnpj_informado: cnpj_informado}
    attempts: 2
    timeout: 10s
    on_exhausted: pause
    writes: [cnpj, validacao]

  - id: p2
    line: 23
    kind: if
    branches:
      - when: nao validacao.valido
        reads: [validacao]
        body:
          - {id: p2.1.1, line: 24, kind: end, outcome: cnpj_invalido}
```

## 4. Header keys

| Key | Content |
|---|---|
| `blueprint` | Format version. |
| `aop`, `version`, `name`, `description` | Identity and discovery. |
| `shared`, `channels` | Cross-domain sharing; harnesses that may start it, as written (an empty list means `processo`). |
| `contract` | Inputs, outputs, optional outputs, and outcomes with their class (`sucesso`, `recusa`, `encaminhado`). |
| `scope.resources` | Resources used by the AOP and its callees, each with its origin AOP. |
| `scope.guardrails` | Guardrails the AOP declares, with origin. Callers' guardrails are added per route by the executor. |
| `alcadas` | Each level: `{roles: [...], mode: any | all}`. |
| `invariants` | `{name, expr, reads}` items. |
| `agency` | `{emergent, capabilities, authorization, investigation}`. |
| `limits.declared`, `limits.computed` | Ceilings written by the architect; worst case computed by the compiler. |
| `calls` | Direct calls: `{aop, version, compatible}`; `compatible: true` for `.vN+`. |
| `signature` | `fnf`, `fnf3_search`, `extensions`, `ai_level`, `emergent_ai_level`, `proven_conditions`. |
| `source` | Hash of the canonical text and compiler version. |
| `instance` | Only in ephemeral blueprints: `{run, kind: investigation | plan | extension, splice: {call, step}, replaces: step | call, diagnosis}`. |

## 5. Steps

Every step has `id` (positional and stable: `p1`, `p2.1.1`; the second number is the branch or case in `if`/`switch`, always `1` in loops), `line` (canonical source line), `kind`, an optional `comment`, and `reads`/`writes` computed by the compiler. A sequence is a list of steps. Argument values, conditions and pre/postconditions are expressions as text; `continue_with` values are literals.

| `kind` | Own keys |
|---|---|
| `action` | `effect`, `op` (`invoke`, `retrieve`, `compute`, `assign`), `integration` or `function`, `expr` (assignments), `args`, `instruction`, `precondition`, `postcondition`, `adjustable_by`, `attempts`, `timeout`, `on_exhausted`. |
| `interpret` | `subject` (what is interpreted), `objective`, `output_type`, `args`, `postcondition`, `adjustable_by`, `attempts`, `timeout`, `on_exhausted`. |
| `assess` | `subject`, `objective`, `criteria`, `decisions`, `args`, `attempts`, `timeout`, `on_exhausted`. |
| `plan` | `objective`, `args`, `returns`, `capabilities`, `authorization`, `plan_limits`, `timeout`, `on_rejected`, `on_timeout`. |
| `diagnose` | `subject`, `objective`, `args`, `sources`, `budget`. |
| `if` | `branches`: `{when, reads, body}`; the last may be `when: otherwise`. |
| `switch` | `by`, `branches`: `{when: [values], comment, body}`; last `when: otherwise`, mandatory. |
| `loop` | `until`, `max_iterations`, `on_exhausted`, `body`. |
| `foreach` | `item`, `source`, `max_items`, `requested_parallel` (K as written, when parallelism was not proven), `parallel` (absent or K, when proven), `collect`, `body`. |
| `interrupt` | `to` (`role:<papel>`, `requester`, `attendant`), `question`, `show`, `fields`, `choose_from`, `alcada`, `timeout`, `on_timeout`. |
| `confirm` | `show`, `authenticate`, `timeout`, `on_timeout`, `on_rejected`. |
| `checkpoint` | `name`. |
| `call` | `aop`, `version`, `compatible`, `args`. |
| `return` | `fields`. |
| `end` | `outcome`. |

Handlings: `pause`, `end: <outcome>`, `continue_with: {field: literal}`.

## 6. Validation on read

`core` models refuse a file with: unknown format version or key; repeated or malformed step ids; an action whose target does not match its `op`; an external effect outside `invoke`/`retrieve`; a switch without a final `otherwise` or with a value in two cases; an authority level, call or outcome used and not declared; a duration out of format (`30s`, `5min`, `24h`, `3min10s`). These checks guarantee internal coherence only; normal forms are the compiler's.

## 7. Writing

Writing is deterministic: the same blueprint always yields the same text. Absent or empty keys are not written. Lists of simple values, `args`, handlings, limits, case values and scope items stay on one line; `calls` has one item per line. Durations are kept as the architect wrote them.

## 8. Line mapping and comments

The compiler generates the canonical text and records in each step the line where it starts; `source.text_sha256` is the hash of that text, checked before a line is shown. The trail stores the canonical text of every effective revision, so audit never regenerates text. Comments live in `comment` keys of steps, cases and header keys (`comments: {<key>: "<text>"}`) so that they survive programmatic reading and writing.
