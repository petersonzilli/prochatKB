# Spec · Compiler

The compiler turns Structured Portuguese into a verified blueprint. Module: `compiler`. Syntax is in [aop-language.md](aop-language.md); the output format in [blueprint.md](blueprint.md). The same compiler checks drafts, candidates in learning and plans generated at run time. Requirements: CMP-01 to CMP-14, AOP-01 to AOP-08, AGT-05.

## 1. Principle

The compiler **checks what was declared**. It does not split steps, factor fragments, fix names or infer intent. When something does not hold, it explains the problem and stops. The only transformation it performs alone is marking a loop parallel when parallelism was requested and independence is proven.

## 2. Inputs and output

| Input | Source |
|---|---|
| Syntax tree | `language` |
| Catalogs (vocabulary, integrations, resources, guardrails, functions, sources, models, domains, roles) | `catalog` |
| Blueprints of called AOPs | `BlueprintSource` |
| Published blueprints and declared distinct pairs (FNF-3) | registry, provided by `studio` |
| Compilation mode | `rascunho` (draft or candidate) or `plano` (a plan generated at run time, with its scope ceiling, its replaced step and its limits) |

The output is a candidate blueprint or a list of errors. There is no partial blueprint.

## 3. Stages

Stages run in this order; a stage runs only if the previous passed.

### 3.1 Name resolution

- Every field, type, integration, function, guardrail, resource, source, role, authority level and enumeration value exists in the catalogs.
- Every called AOP exists in the requested version; a compatible call (`.vN+`) resolves at compile time to the latest version homologated for this AOP, or to `vN` for a new AOP.
- Arguments match the parameters of integrations, functions and calls; an optional parameter (`T?`) may be missing.
- The number of targets matches the contract outputs, in order.
- The verb matches the integration's effect: `buscar` for `retrieve`, agentic verbs for the agentic integrations, `executar` for the others.
- A reference to another domain's AOP version or catalog item requires it to be marked shared (CMP-14).

### 3.2 FNF-1 · Decomposed

- Each leaf has exactly one effect from the effect signature: the integration's effect, `none` for `calcular` and assignments, or the agentic effect of its verb.
- An action never invokes two integrations.
- `instrucao` is mandatory in actions with effect `model` and refused elsewhere; `ajustavel` only in model actions and agentic nodes.
- A browser action requires `pos_condicao`.
- Agentic nodes carry their mandatory options.

The compiler checks declarations. Guaranteeing that an integration makes a single contact with the world is engineering's responsibility in the catalog.

### 3.3 FNF-2 · Typed

The compiler walks the body carrying the set of **available and resolved** fields, starting with the inputs.

| Construct | Available after |
|---|---|
| Action, agentic node, interrupt, call | The previous set plus the fields the step writes. |
| `planejar` | The previous set plus the `devolve` fields; if `ao_recusar`/`ao_expirar` use `seguir com`, only the fields cited there on that path. |
| Confirmation | The previous set. |
| Sequence | The result of each step in order. |
| `se` with `senao`, `escolher` | Only fields available at the end of **every** branch. |
| `se` without `senao` | The previous set. |
| `repetir` | The previous set plus the block's writes (the block runs at least once). |
| `para cada` | The previous set plus the collected list. |

Checks:

- Every step, condition, precondition, postcondition and invariant reads only available fields with the expected type.
- Every argument's type is compatible with its parameter (rules below).
- After an interrupt with `ao_expirar: seguir com ...`, only the fields cited there count as available on that path.
- `escolher_de` has one return field whose type is the list's element type.
- Every outcome used in `encerrar como`, in a handling, or rising from a called AOP outside a `para cada`, is declared in `desfechos`.
- Every `devolver` has the mandatory outputs available; every path ends in `devolver` or `encerrar`.
- Inside `para cada`, the block writes no outer field.
- An agentic node's output type exists; `avaliar` decisions are values of its decision type.

**Type compatibility.** `T?` and `T` are compatible; a missing value where it cannot be is refused at run time. `Inteiro` fits `Decimal` and `Dinheiro`. `Qualquer` accepts anything. An enumeration fits another whose values contain its own. A literal enumeration value must belong to the enumeration on the other side. A quoted text fits `Texto`, a `texto` type whose format it matches, `Data`, `DataHora`, `Duracao`, or an enumeration that contains it. A `Texto` field fits a `texto` type only through a function or integration that validates the format. `Lista[A]` fits `Lista[B]` when `A` fits `B`.

### 3.4 FNF-3 · Factored

- **Cycles.** The call graph, including the AOP being compiled, has no cycles.
- **Exact copies.** Each step is numbered by what it does: kind, effect, integration or function, fields read and written, condition, caps and inner steps; names and comments do not count. A sequence of two or more consecutive steps that appears in more than one place, in this AOP or in published AOPs, is an exact copy. The error carries a fragment code used to declare the pair distinct.
- **Near copies [1b].** The compiler compares the full definition of the AOP (name, description, contract, canonical body) with every registered AOP by TF-IDF cosine similarity; a pair at or above the threshold θ (default 0.85, set in the station) is a near copy.
- **Decision.** For each copy, the architect factors the fragment into its own AOP or declares the pair distinct with a justification, recorded in the registry. While a copy has no decision, no blueprint is emitted.

### 3.5 FNF-4 · Scoped

- **Resources.** The resources used by the AOP's actions, by its callees' blueprints, and by the capabilities listed in `agencia.capacidades` and in every `planejar` must equal the declared `recursos`. Missing or extra resources are errors.
- **Guardrails.** Every declared guardrail exists; the blueprint keeps each one's origin. The union per call route is computed by the executor.
- **Authority levels.** Every level used in `solicitar`, `ajustavel`, `planejar` and `agencia` is declared, and its roles exist.
- **Plans.** In `plano` mode, every resource the plan uses is within the scope ceiling it was given.

### 3.6 Data classes

For every action, agentic node and call, the data class of each field sent must be accepted by the receiving resource: the integration's resource, or the model resource mapped to the agentic integration. The class of a field is the one it declares; a member path (`cliente.cnpj`) carries the class of its parent field, unless the member's type declares a class of its own in the vocabulary (`Cnpj` is `publico`, so `cliente.cnpj` may go where `cliente` may not). In a call, each argument's class may not exceed the class declared for the callee's input field: a value never loses its class by crossing a call. Violations are errors (CMP-11).

### 3.7 +B · Bounded

The compiler sums the worst case per path, bottom-up over the call graph.

| Construct | Machine time | Model calls |
|---|---|---|
| Action, agentic node (non-plan) | `tentativas × prazo` | `tentativas` if the effect uses a model |
| `planejar` | Its `limites` plus generation attempts | Its `limites` plus generation attempts |
| `diagnosticar` | Its `orcamento` | Its `orcamento` |
| Sequence | Sum | Sum |
| `se`, `escolher` | Largest branch | Largest branch |
| `repetir` | `máximo × bloco` | `máximo × bloco` |
| `para cada` sequential | `itens × bloco` | `itens × bloco` |
| `para cada` parallel up to K | `teto(itens ÷ K) × bloco` | `itens × bloco` |
| Call | The callee's computed bounds | Same |

Human wait is summed apart from interrupt, confirmation and authorization deadlines, with one exception: in a `para cada`, only one item's wait counts, because waiting items run concurrently.

Checks: every loop has a cap; every action has attempts and timeout, own or inherited; every interrupt, confirmation and `planejar` has a deadline and expiry handling; every exhaustion and expiry handling is bounded; the computed worst case fits `limites`; when `agencia.emergente` is `permitida`, `agencia.investigacao` is declared. If all pass, the signature gets `B`.

### 3.8 +O · Optimized

For each `para cada` with `em paralelo`:

- the block writes no outer field (already guaranteed by FNF-2);
- no integration in the block, or in AOPs it calls, has write access to a resource unless declared `escrita_independente`;
- `planejar` inside the block lists only read-only capabilities or independent writes;
- K does not exceed the concurrency limit of any integration in the block or its callees.

If all hold, the loop is marked parallel and the signature gets `O`. Otherwise it is an error.

### 3.9 +C · Contracted

- Preconditions, postconditions and invariants are typed boolean expressions over available fields.
- Every write action has a postcondition or a typed output whose validation is its postcondition; every irreversible action has a precondition.
- Where the conditions range over enumerations, booleans and emptiness, the compiler proves them by bounded checking and lists the proven ones in the blueprint; the others are enforced at run time.

If all hold, the signature gets `C`.

### 3.10 +T · Transactional

- Every write integration declares idempotency (catalog validation guarantees it).
- Every irreversible action is preceded, on every path that reaches it, by a `confirmar com solicitante` or by an interrupt whose authority level is declared for that effect, with no other external write between the confirmation and the action.
- Every irreversible action has a precondition, which the executor reevaluates with fresh values immediately before the action.
- After an irreversible action, its path contains no other write.

If all hold, the signature gets `T`.

**[conversation]** The executor and the target write service enforce the validity of the terms presented for consent, including an operation quote when applicable. The `T` signature still describes the structural checks above. The confirmation event and service contract supply the run-time evidence that the effect uses the accepted terms. See [executor confirmations](executor.md#82-confirmations) and the [gateway contract](integrations.md#3-gateway).

### 3.11 +R · Reachable [1b]

- **Liveness.** Every value written by a pure step (`calcular`, assignment) is read by a later step or condition, or returned. Unused values are reported.
- **Reachability.** Every branch arm is reachable from the declared inputs under the contracts: the compiler explores a finite abstraction of the state (enumerations, booleans, emptiness, outcomes of actions within their contracts) up to a bound; an arm with a witness is reachable; an arm without a witness within the bound is reported as unreachable, and one whose search hit the bound is "not proved".

If no value is unused and every arm is reachable, the signature gets `R`.

### 3.12 Compatibility

When a new version V′ of an AOP is compiled for publication, the compiler compares it with the previous version V:

- **Compatible** when V′ has the same inputs (or a subset), the same mandatory outputs with compatible types (or a superset), optional outputs that are a superset, outcomes that are a subset, the same resources, and computed bounds not above V's.
- Otherwise **incompatible**: callers must migrate by publishing their own version.

The result feeds homologation in the registry ([registry.md](registry.md)).

### 3.13 Plan mode

A plan generated at run time compiles with the same stages plus:

- its inputs are the `com` fields (or, for an emergent extension, the fields available at the splice point plus the instance's `diagnostico`); its outputs are the `devolve` fields or the writes of the replaced step;
- it may end only with outcomes declared by the call it ends;
- its resources are within the scope ceiling; its bounds within its limits;
- the invariants of the enclosing AOP must hold at the splice point and at the plan's end.

### 3.14 Signature and emission

- **k**: the highest normal form satisfied. Only `k = 4` is published.
- **E**: the certified extensions among `O`, `B`, `C`, `T`, `R`.
- **λ**: 0 if no step uses a model; 1 if a step uses a model as a tool (model, interpret, assess); 2 if a `planejar` lists only published AOPs (the plan is a sequence of calls); `3L` if a `planejar` or `diagnosticar` uses only read-only capabilities; `3E` if a `planejar` may use writes. The maximum over the body and callees is recorded. The emergent-agency policy is recorded separately with its own ceiling level.
- The compiler generates the canonical text, annotates each step's line, records the text hash and emits the blueprint with keys in fixed order.

## 4. Errors

Every error states code, canonical line, excerpt and suggestion, in Portuguese:

```text
C203 · linha 31 · campo lido antes de existir: "parecer"
  resultado_cadastro = calcular montar_resultado_cadastro com cliente = cliente, parecer = parecer
                                                                                  ^^^^^^^
Campos disponíveis neste ponto: solicitacao, cliente, comprovante, checklist, registro.
"parecer" é gravado na linha 52, que vem depois. Mova este passo para depois dela.
```

| Code | Stage | Error |
|---|---|---|
| C101 | Names | Field or type not in the catalogs. |
| C102 | Names | Integration, function, guardrail, source or role not in the catalogs. |
| C103 | Names | Called AOP or version does not exist. |
| C104 | Names | Argument does not match a parameter. |
| C105 | Names | Verb does not match the integration's effect. |
| C106 | Names | Item of another domain is not shared. |
| C151 | FNF-1 | `instrucao` missing in a model action or present elsewhere. |
| C152 | FNF-1 | `pos_condicao` missing in a browser action. |
| C153 | FNF-1 | Agentic node without its mandatory options. |
| C201 | FNF-2 | Argument type differs from parameter type. |
| C202 | FNF-2 | Condition is not logical or reads outside the state. |
| C203 | FNF-2 | Field read before it exists. |
| C204 | FNF-2 | Mandatory output missing on a completion path. |
| C205 | FNF-2 | Path that does not end in `devolver` or `encerrar`. |
| C206 | FNF-2 | `para cada` block writes an outer field. |
| C207 | FNF-2 | Undeclared outcome. |
| C208 | FNF-2 | Agentic output type or decision value invalid. |
| C301 | FNF-3 | Call cycle. |
| C302 | FNF-3 | Exact copy without the architect's decision. |
| C303 | FNF-3 | Near copy without the architect's decision. |
| C401 | FNF-4 | Resource used and not declared. |
| C402 | FNF-4 | Resource declared and not used. |
| C403 | FNF-4 | Authority level used and not declared. |
| C404 | FNF-4 | Plan uses a resource outside its scope ceiling. |
| C451 | Data classes | Field sent to a resource that does not accept its class. |
| C501 | +B | Action, interrupt, confirmation or plan without a limit. |
| C502 | +B | Worst case above the declared ceiling. |
| C503 | +B | Emergent agency permitted without an investigation budget. |
| C601 | +O | Parallel loop with a dependent write. |
| C602 | +O | Concurrency above an integration's limit. |
| C701 | +C | Condition not typed or reads unavailable fields. |
| C702 | +C | Write without postcondition, or irreversible action without precondition. |
| C801 | +T | Write integration without idempotency. |
| C802 | +T | Irreversible action without a preceding confirmation on some path. |
| C803 | +T | Write after an irreversible action on the same path. |
| C901 | +R | Computed value never used. |
| C902 | +R | Unreachable branch arm (or not proved). |
| C951 | Plan | Plan ends with an outcome its call does not declare, or breaks an invariant. |

Name, FNF-1 to FNF-4 and data-class errors (C1xx to C4xx, C451, C951) are blocking: no blueprint is emitted. Extension checks (C5xx to C9xx) are findings: the blueprint is emitted without that extension in its signature, and the domain's signature policy ([governance.md](governance.md)) decides whether that signature may be published or run in a supervision preset. `O` is certified only for an AOP with a parallel loop, and `T` only for an AOP whose body or callees write; for an AOP without either, the extension does not apply and is not listed. When a message has no specific suggestion, the code's standard suggestion is shown.

## 5. Tests

Every error code has at least one test with a minimal draft that triggers it. Every seed AOP compiles without errors and passes the round trip. Plan mode has tests for scope ceiling, outcomes and invariants.
