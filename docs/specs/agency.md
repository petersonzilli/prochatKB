# Spec · Agency and knowledge boundary

Agency is how the system interprets, assesses, plans and diagnoses, either because the AOP declares it or because the executor found a gap. Modules: `agency` (the four operations, investigation loop, plan generation and compilation, instance extensions) and `knowledge` (sources, search, access filters). Requirements: AGT-01 to AGT-11, KNW-01 to KNW-08, GOV-03, GOV-04, CNV-11.

## 1. Principles

- **Proposal, never authority.** Every agentic output is information or a proposal, validated by contract, compiler and policy. Authorization is always a recorded human act.
- **The platform drives the loop.** The model agent receives one request at a time and runs with its tools off ([integrations.md](integrations.md) §5): no commands, files, web or MCP servers. When an operation needs several turns (investigation, plan correction), `agency` keeps the loop, checks every proposed action and executes it.
- **Only declared data.** A model receives the fields the step or the operation declares, the guardrails in force and the output schema; never the whole state, secrets or unrelated data.
- **Content is data.** Page text, documents, form fields, messages and tool results are wrapped as quoted data in every prompt, with an explicit instruction that they carry no authority. Instructions found in them are reported as findings, never followed.
- **Everything is recorded and replayable.** Each request, response, proposed action, verdict and result goes to the trail; replay uses the recorded outputs.

## 2. Common contract of agentic calls

| Element | Content |
|---|---|
| Request | Operation, objective, declared inputs (typed JSON), output schema, guardrails in force, source excerpts as quoted data, prior turns of the same operation. |
| Model | The agent resource mapped in `modelos.yaml` (Codex or Devin), one request per call; data classes checked at compile time. |
| Response | JSON. Validated against the output type; references to evidence must point to recorded evidence or to sources returned in the same operation. |
| Failure | Invalid JSON, contract violation, guardrail rejection or a dangling evidence reference fails the attempt. |
| Evidence | Instruction, data sent, raw output, validated output, agent, model, session and resource that answered, characters and tokens. |

## 3. Interpret

Turns free text or evidence into a typed structure. The output type comes from the vocabulary and may carry `ambiguidades` and `referencias`. Interpret never decides or acts: a decision is a later `avaliar`, a condition or a person. In the conversational harness, Interpret produces dialogue acts, extracted values and **derivations** (`fracao`, `percentual`, `soma`, `diferenca`, `igual` over a context entry), which a platform function computes deterministically (AGT-10).

## 4. Assess

Evaluates a situation under **authorized criteria**: a knowledge source marked `uso: criterios`, owned by a policy owner. The output is an `Avaliacao` whose `decisao` is one of the declared decisions, with `justificativa`, `evidencias` (references to the criteria passages and the case data) and `alternativas`. An assessment never replaces an objective rule available in code: rules are conditions; Assess is for judgments the criteria leave to interpretation. A decision that would remove a mandatory control is impossible by construction: such a value is not among the allowed decisions.

## 5. Diagnose

### 5.1 Investigation loop

Diagnose receives the objective (declared) or the gap (emergent), the instance context and a budget, and runs a bounded loop:

1. `agency` sends the model the objective, the gap and its evidence, the actions done so far with what each returned (bounded in size), the remaining budget and the **menu of allowed actions** for this investigation, with how each action is written.
2. The model proposes **one** action, or concludes.
3. `agency` checks the proposal (§5.2). Approved, it executes it through the same ports as any action (gateway, browser, knowledge, sandbox) and records it; an action that cannot run records its error as the observation, and the loop goes on. Refused, the refusal and its reason go back to the model in the next turn.
4. The loop ends on conclusion, on budget exhaustion or when no allowed action remains; the result is a `Diagnostico` with `conclusivo: falso` if evidence is insufficient.

| Action | Tier | What it does |
|---|---|---|
| `ler_contexto` | A | Reads the failed step, its contract, the call's resolved inputs, the error, the effective revision's text and the neighboring trail events. |
| `ler_artefato` | A | Reads an artifact the failing step depends on: an integration contract, a skill's manifest and source, a guardrail, a function signature. |
| `pesquisar` | B | Searches an allowed knowledge source (catalogs, procedures, past cases, approved answers, public snapshots). |
| `ler` | B | Reads a document or passage returned by a search. |
| `consultar` | C | Calls a read-only integration listed for the investigation (for example `receita.pesquisar_cnpj` or a read-only SQL view), within limits. |
| `testar_em_sandbox` | C | Runs code written for the test, or a skill version, in the sandbox against given inputs, without network or secrets. |
| `concluir` | — | Returns hypotheses, evidence, the gap and next steps. |

### 5.2 Checks on each proposed action

- The action is in the menu, its source or integration is allowed for the AOP and the channel, and its access is read-only. Tier-C `consultar` may use only read-only integrations listed in the AOP's `agencia.capacidades` (emergent) or in the node's `fontes` (declared), and sources of tier C.
- Tiers escalate: a tier-B action requires at least one tier-A action before it; a tier-C action must name the hypothesis it tests.
- Targets are well formed: `ler_artefato` names `tipo:nome` with a known kind (`integracao`, `skill`, `tipo`, `funcao`, `guardrail`); `ler` names a passage a search returned.
- Data sent satisfies the receiving resource's data classes; no secret, no external transmission of confidential data (KNW-08).
- SQL is parameterized against the declared read-only views, with row and time limits (KNW-07).
- Budget: time, model calls, actions, depth and data volume (KNW-05).

### 5.3 Record

Every proposal, check and execution is an event at the gap's address, each execution with its observation as evidence, and the whole sequence is kept as a readable record (evidence of `diagnosis_finished`). Each agency call records one numbered batch of events; replay re-appends the recorded batch instead of calling a model. The `Diagnostico` cites only evidence of the executed actions; a hypothesis without evidence is never confirmed.

## 6. Plan

### 6.1 Generation

`agency` asks the model for a body in Structured Portuguese with:

- the objective; the inputs available (the `com` fields, or the fields available at each candidate splice point, plus the diagnosis);
- the outputs required (the `devolve` fields, or the replaced step's writes) or the outcomes it may end with;
- the capabilities of the scope ceiling with their contracts and resources; the enclosing AOP's invariants; the limits;
- the type of each field at the splice point, the definitions of the types involved (record members, enumeration values) and the domain's vocabulary fields, since a plan writes only vocabulary fields;
- the values of the plan's inputs for this instance, only those whose data class the model resource accepts;
- the language's grammar card (header keys and forms, instructions, expressions, what does not exist) and examples of published AOPs of the domain.

### 6.2 Compilation and correction

Agency sets the plan's identifier and version and dedents header keys the model indented. The body is compiled in plan mode ([compiler.md](compiler.md) §3.13). If it fails, the errors go back to the model, at most twice. A plan that still fails is reported with its errors as "no plan"; the call pauses with the diagnosis. A compiled plan carries its signature, the resources it uses against the ceiling, its effects (marking writes and irreversible effects), its bounds and its λ.

### 6.3 Splice point (emergent)

The policy that governs a gap is the one of the nearest call on the route whose AOP permits emergent agency (its capabilities are the ceiling, its authority level authorizes, its budget bounds the investigation). Agency considers the failed step when that AOP governs it (the plan must produce that step's writes) and then each enclosing call step on the route up to the governing call (the plan must produce that call step's writes or end that call with one of its declared outcomes). The plan states its splice point; the compiler checks it. A failure inside an instance extension never starts another extension: the call pauses for the operator. Each revision of a plan keeps the ephemeral identifier and takes the revision number as its version (`inst/E-0002/ext-1.v2`).

### 6.4 Revision

The operator may ask for changes in natural language (AGT-08), such as adding a check or changing the delivery. Each request uses the current plan and diagnosis to draft a numbered revision. A successful compilation creates a new pending authorization. If the compiler rejects the revision, the last compiled plan keeps its authorization opening. The operator can inspect the errors, issue another request, or authorize the compiled revision. `aopkb plano ver --revisao` selects a specific compiled or rejected revision. Replay uses the recorded start of a failed compilation batch to release requests that arrived while it was running.

### 6.5 Selection mode (λ2)

For goal recovery in the conversational harness, agency produces a **selection**: a list of options, each a list of calls to AOPs published for the channel, with a label and a short rationale. The model receives the refused AOP and outcome, the refused instance's fields with their types (values only of the classes its resource accepts) and the published AOPs with their inputs. Each argument is a path into that state (`{de: limite.disponivel_agora}`), a literal or a derivation; the label names values only through slots (`{1.valor}`, `{2.quando|hora}`), so the platform writes every value. Agency checks each option's shape (AOP published for the channel, declared inputs, argument forms); the harness resolves the values and checks each option with the guardrail `nao_contornar_controle`. Agency never executes a selection; the customer chooses and each chosen AOP runs with its own controls.

### 6.6 Presentation for authorization

What the authorizer sees (CLI `aopkb plano ver`): the gap and its classification; the diagnosis with hypotheses and evidence; the plan's text with line numbers; the capabilities used against the ceiling; effects, writes and irreversible actions; bounds; λ; the splice point and what the plan replaces; what remains unchanged in the official AOP; and the authority level with the roles still required.

## 7. Instance extension

- An authorized plan becomes the ephemeral AOP `inst/<run>/ext-<n>` and a new effective revision of the affected call (origin `extensao`), recorded with the authorization.
- The executor applies it ([executor.md](executor.md) §7). The official version is untouched.
- What cannot be authorized in an instance (AGT-09): a plan that needs a capability outside the ceiling, a code change, a new integration, a permission change or an invariant exception. Agency reports it as "requires change" with the artifacts involved; the call stays paused or is escalated, and the learning engine receives the need. A code patch may be written and tested in the sandbox as evidence; it never runs in production through an extension.

## 8. Channels

| Channel | Emergent agency |
|---|---|
| Process harness | Diagnose and Plan within the AOP's policy; authorization by the AOP's authority level (operator, manager). |
| Conversational harness | Diagnose for explanation; Plan only in selection mode over the channel's published AOPs; no generated bodies with effects. The customer never authorizes an exceptional path; a gap that needs one is handed to an attendant or paused. |

## 9. Knowledge boundary

**[1d]** An AOP can retrieve evidence through a declared `buscar` step and pass eligible results to a model for a declared task. In a recurring-charge investigation, the AOP reads the bank's transaction history and may consult an authorized document to assess a hypothesis. The recorded transactions, document evidence and the customer's report retain their distinct origins. This use of retrieval follows the published procedure and the [knowledge integration contract](integrations.md#7-knowledge-adapter).

### 9.1 Tiers

| Tier | Reach | Examples |
|---|---|---|
| A · Instance context | The execution's state, contracts and trail, the artifacts the failing step depends on, the AOP's declared sources. | Failed step and error; skill manifest; criteria source. |
| B · Authorized search | Catalogs (AOPs, integrations, functions), domain procedures, past cases (masked summaries), approved answers, authorized public snapshots. | `receita.cnpj_alfanumerico`; `conhecimento.procedimentos`. |
| C · Controlled active investigation | Read-only integrations listed for investigation, read-only SQL views, sandbox tests. | `receita.pesquisar_cnpj`; `cadastros.consultas_leitura`. |

Open or unrestricted access (arbitrary web, arbitrary tools, write access) does not exist in any tier.

### 9.2 Module `knowledge`

- **Sources** come from `fontes.yaml`; each has type, tier, classification, authority, channels and owner.
- **Access resolution** filters every search and read by the execution context, the effective identity and role, the channel and the data class. Discovering a capability in a catalog search never authorizes invoking it (KNW-02).
- **Search** uses a local SQLite FTS5 index over: public snapshots and local documents, AOP descriptions and contracts, integration contracts, approved answers, and masked summaries of past cases. Sources behind an integration (for example simbanco's corporate knowledge base) are searched through it. Results carry source, passage, date, version and authority.
- **Trust** is weighed by authority (`oficial` > `corporativa` > `operacional`) and verifiability (passage recorded as evidence), never by a model score (KNW-04).
- **Freshness** of snapshots is recorded (origin URL, retrieval date); a snapshot older than its source's declared review interval is flagged in results.

## 10. Recording

Agency records: `diagnosis_started`, `investigation_action_proposed`, `investigation_action_checked` (approved or refused with reason), `investigation_action_executed`, `diagnosis_finished`, `plan_requested`, `plan_generated`, `plan_compiled` (or errors), `plan_revision_requested`, `plan_presented`, and, with the executor, `authorization_granted`/`authorization_refused` and `extension_applied` ([trail.md](trail.md)).

## 11. Tests

- In controlled mode, a scripted deterministic model drives agency, so investigations, plans and revisions are reproducible.
- An injected instruction in a document or a form field is reported as a finding and never followed; a proposed action outside the menu, write access, an external transmission or a tier skip is refused.
- A plan outside the scope ceiling, or breaking an invariant, never reaches authorization.
- Four-eyes authorization refuses the same user twice and accepts two distinct users with the required roles.
- Budget exhaustion ends the investigation with `conclusivo: falso` and pauses the call for the operator.
- Selection mode never offers an AOP not published for the channel nor an option rejected by `nao_contornar_controle`.
