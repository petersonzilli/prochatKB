# Spec · Learning, authoring and publication of changes

How execution experience becomes published knowledge: capture, generalization, proposals with change sets, curation, validation, per-owner approval, publication, propagation and effectiveness tracking; plus authoring and local adjustments. Modules: `learning` (capture, drafting, proposals, indicators; never changes the base), `studio` (authoring, validation, publication), `skills` (change requests). Requirements: LRN-01 to LRN-14, AUT-01, AUT-05, HUM-04, KB-07, KB-09, GOV-05.

## 1. The cycle

```text
 execution ─▶ intervention · extension · conversation event · trace pattern
                                   │
                                   ▼
            capture ─▶ candidate (change set, applicability, tests, evidence)
                                   │
              curation (group, dedupe, conflicts) ─▶ review by each artifact's owner
                                   │                         │
                    returned to investigation        approved · individual · rejected
                                                             │
         validation (compile, catalog, sandbox tests, regression, counterfactual replay)
                                                             │
              publication by each owner ─▶ homologation of dependents ─▶ new executions
                                                             │
                                          effectiveness tracking ─▶ new candidates
```

Guarantees: an execution never changes an artifact; `learning` writes only proposals; only `studio` publishes, by an owner's explicit act; the agent drafts and proposes, never approves.

## 2. Knowledge levels and learning types

| Level | What it is |
|---|---|
| Instance knowledge | The extension, context, evidence, decisions and result of one execution. Has no normative force beyond that instance. |
| Evolution candidate | A generalized proposal for owners. No normative force. |
| Published knowledge | Reviewed, tested, approved and available to eligible consumers. |

Learning types: **expansion** (new treatments and investigation strategies), **optimization** (order, redundancy, cost, time, quality), **consolidation** (shared sub-AOPs and skills), **component adaptation** (code, APIs, contracts, integrations), **verification evolution** (tests, criteria, regression detection).

## 3. Capture

| Source | Captured as |
|---|---|
| Case decision at a choice's `outro` | A proposal to add the value to the case that gives the decided result. |
| Other interrupts, assistance, retries | A proposal with the event as origin; the change is written by the proposer. |
| Local adjustment | A proposal whose suggested change is the new instruction at that line. |
| Superseded browser script | A proposal to revise the script, with the agent's or operator's actions as evidence. |
| Manually completed case | A proposal with the three texts written by the operator. |
| Authorized instance extension | A candidate drafted by the agent from the diagnosis, the plan and the outcome (§4.2). |
| Conversation events | Unmatched intents, unanswered questions (with the attendant's answer), goal recoveries, repeated clarifications: candidates routed to the procedural or conversational domain. |
| Trace analysis | Periodic analysis (`aopkb aprendizado analisar`) groups recurring gaps, recurring interventions, slow or costly paths, and near-duplicate fragments into candidates. |

Capture happens right after the authorized exception, while context is available, and again in periodic analysis, which refines, groups and prioritizes.

## 4. Drafting and generalization

### 4.1 From interventions

The application starts from the last intervention of the call (or the chosen step) and fills: AOP, version, step, line, origins, a first suggested change and first texts for what happened, the solution and where it applies. The operator edits any text before opening.

### 4.2 From extensions and patterns (agent-drafted)

The agent receives the diagnosis, the authorized plan, the extension's outcome, the affected artifacts and their contracts, similar past cases (masked) and the catalog, and returns a structured candidate:

- **Applicability:** where the treatment applies and where it does not, as a typed condition over fields whenever possible (so the published path stays deterministic), or as an `avaliar` criterion when the condition is inherently semantic.
- **Change set:** one change per artifact (§5), each with its diff.
- **Tests:** regression cases derived from the origin case and its negatives, with personal data masked or replaced by fictitious values.
- **Evidence:** links to the trail events and evidence that justify each change.
- **Risks and limits:** what the treatment does not cover; whether the success could be specific to a customer, period, product, market condition or authority level.

The candidate captures the treatment and its conditions, never sensitive data, clicks or the one-off decision. A code change in a candidate is a change request with a patch and tests already run in the sandbox.

The agent also receives the current texts it must quote exactly (the integration domain's catalog files, the published AOPs involved and their regression cases, the skill's manifest and code) and the language's grammar card. Before a proposal opens, a preflight checks the draft; its problems go back to the agent at most twice, as for plans, and a draft that still fails is reported with them:

- every artifact is named `tipo:nome` and carries the fields its type needs;
- every replaced passage occurs in the current text;
- every changed AOP compiles (the interface gives the compile check, so `learning` never imports the compiler);
- a new skill version follows the skill format: the same keys as the published version, the next version number, the same contract, an entry `modulo:funcao` defined in its code, and its tests listed;
- regression cases are added in new files; an existing case is never changed or replaced by a draft;
- a changed AOP compiles against the catalog with the draft's own catalog changes applied, and its signature meets the domain's minimum for publication;
- an approved answer or a conversation policy follows its format: path, name, sections, an owner in an existing domain, mandatory passages inside the text, known sources;
- a candidate from a goal recovery changes the refused AOP itself: the path lives in its steps.

A change's owner follows from its type; the agent never chooses it. An edit voids the decision of the change edited, and the proposal goes back to review. Publication is idempotent: an artifact already in the base with the same content is not committed again, so a publication interrupted halfway can be repeated.

### 4.2.1 From conversations

`aopkb proposta gerar --conversa <CV>` drafts one candidate per origin not yet served by a proposal:

| Origin | Candidate |
|---|---|
| A goal recovery the customer resolved by choosing an alternative | The refused AOP's next version, which offers that published path (with any vocabulary it needs), owner the architect. |
| An attendant's answer to a question without an approved answer | A new approved answer with the attendant's text, the draft's sources, `parafrase` and its mandatory passages, owner the policy owner. |

Drafting a recovery path uses the published contracts of its alternatives. Preflight compiles the proposed AOP with the proposal's vocabulary. When the compiler computes a larger machine or human wait for the recovery AOP, preflight can raise the corresponding declared time to that bound in the draft. The owner reviews the resulting change and the proposal follows the usual validation and publication path. An approved-answer draft uses the domain of the run that produced the attendant's answer.

`aopkb aprendizado analisar` also reads conversations: a choice the customer answered by describing it instead of naming an option's number or position is a **clarification** (`escolha_descrita` on the routing record, even when the router mapped the description to an option); for each field with clarifications, the agent drafts the next version of the channel policy that shows what distinguishes the options (a conversational candidate, owner the channel owner). Answer and policy changes are new files; validation checks that an answer contains its mandatory passages and cites existing sources, and that a policy renders confirmations only with `modelo_fixo`. The counterfactual replay runs only for extension origins.

### 4.3 Curation helpers

- **Equivalent solution:** before opening, the engine searches the catalog (FNF-3 near copies, existing answers, existing cases of a choice) and links the candidate to an equivalent if found.
- **Grouping:** candidates with the same target and change are grouped; the group keeps every origin.
- **Conflicts:** two open candidates that change the same artifact incompatibly are flagged.

## 5. Proposal

| Field | Content |
|---|---|
| `proposta_id` | `P-0001`. |
| `origens` | Executions, calls, events, extensions, conversations and evidence. |
| `dominio_de_aprendizado` | `procedimental` or `conversacional`. |
| `ocorrido`, `solucao` | What happened and what was done, in natural language. |
| `aplicabilidade` | Where it applies and where it does not. |
| `mudancas` | The change set: `{artefato, tipo, dono, diff, justificativa, estado}` per artifact. |
| `testes` | Regression cases to add or change. |
| `impacto` | The registry's impact list for every changed shared artifact. |
| `autor` | A person (user and role) or the agent (with the model resource and the source events). |
| `estado`, `decisoes` | Proposal state and each change's decision with justification. |
| `publicacoes` | Versions and commits that served it. |

Artifact types and their owner:

| Type | Owner (role in the owning domain) |
|---|---|
| `aop` (new, changed, or a promoted ephemeral AOP), `vocabulario`, `fonte`, `teste` | `arquiteto` |
| `integracao`, `roteiro`, `skill` (change request) | `engenharia` (technical owner) |
| `guardrail`, `regra` (criteria source), `supervisao`, `resposta` | `politica` (policy owner) |
| `politica_conversa` | `canal` (channel owner) |

Proposals live in append-only tables of `trilha.sqlite` (`propostas`, `proposta_mudancas`, `proposta_origens`, `proposta_eventos`); a proposal's state is the last record of its history.

## 6. States

| State | Meaning | Who moves it |
|---|---|---|
| `aberta` | Registered. | Operator, attendant or the agent |
| `em_curadoria` | Reviewed by operations, grouped, forwarded. | Operator |
| `agrupada` | Joined to another proposal; follows the group. | Operator |
| `em_revisao` | Each change awaits its owner. | Automatic when forwarded |
| `devolvida` | Returned to investigation with questions. | Any owner reviewing it |
| `aprovada` | Every change approved by its owner. | Owners |
| `mantida_individual` | The case stays decided one by one (no rule). | Architect |
| `rejeitada` | Refused with justification. | An owner |
| `publicada` | Every approved change was published. | `studio` on publication |

Rules: an owner decides only the changes they own; nobody decides a proposal they authored or opened; the agent never decides; approving never publishes; only an approved change can be cited in a publication.

## 7. Validation

`aopkb proposta validar <id>` runs, and stores as evidence:

1. Compilation of every changed AOP and of every AOP in the impact list, with the changed catalogs.
2. Catalog validation with the changes applied.
3. Skill change requests: the skill's unit tests and the request's tests in the sandbox.
4. Regression cases of every impacted AOP, in controlled mode.
5. **Counterfactual replay:** each origin case runs again with the candidate, from the inputs its call recorded, in controlled mode. The report states, per execution, whether the outcome is the same, improved (for example: resolved without agency) or different, and why.

Validation runs in a temporary copy of the station with the whole change set applied (catalog files, cases, the change request's branch tagged in the copy, candidate AOPs), so nothing reaches the base until publication.

A failed validation blocks approval of the affected changes.

## 8. Skill change requests

- A change request lives on a branch of the skills repository (`mudanca/<id>`) with the patch, new or changed tests and the sandbox results. A request whose manifest does not follow the skill format is refused when opened, and a test run that runs no test fails.
- The technical owner reviews it (`aopkb mudanca ver`, `testar`, `aprovar`, `recusar`). Approval merges and tags the new version (`cadastros/validar_cnpj@2`) and records the decision of the corresponding change in the proposal.
- The catalog change that pins the new version is part of the same proposal and is published by the technical owner after homologation of the dependents (regression cases of every AOP that uses the integration).
- No skill version runs in production before this flow ends. Patches written during an investigation stay sandbox evidence.

## 9. Publication and propagation

- Once every change is approved, the proposal is published as one **coordinated publication** (`aopkb proposta publicar`, by any of its approvers): `studio` validates the whole change set together, then commits each artifact in dependency order (skill version pin, catalogs, regression cases, AOPs, answers, policies), each commit carrying the owner who approved it. A change without its owner's approval is never published. If the joint validation fails, nothing is committed.
- An owner may also publish an approved change alone (`aop publicar`, `catalogo publicar`) when it does not depend on the others.
- Publication of a shared artifact runs the impact list's regression cases first; for AOPs, compatible callers are homologated ([registry.md](registry.md) §3).
- The proposal records every publication (versions and commits); it becomes `publicada` when all its approved changes are published.
- When an intervention in a borrowed AOP originates a proposal, the proposal records the execution's domain and the owning domain. An extension proposal links both the gap in the borrowed AOP and the revision applied to the execution. The owning architect reviews the change. `aopkb proposta ver` shows the decision and the published version, and `--json` includes the proposal history.
- If coordinated publication is interrupted, an approver can repeat `aopkb proposta publicar <id>`. The Studio revalidates the approved set, reuses the identified commits and recorded homologations, and finishes recording the proposal's publications.
- Rollback publishes the previous version again (or reverts a catalog pin) through the same flow; effects already performed are never reversed automatically.

## 10. Authoring

### 10.1 Drafts

A draft (`rascunhos/<nome>.aop`) is born from natural-language instructions, from a published version (`aop abrir`) or by direct editing. All three work on the same draft.

**Draft from instructions** (architect only; a name already published is refused — a new version starts from `aop abrir`):
- The model receives the instructions, the AOP identifier, a grammar summary, the catalog's types, fields, integrations, resources and guardrails, and the published AOPs of the domain as examples. Nothing else.
- If the instructions omit a condition, a datum or an exception path, the model returns questions and no draft; the questions are saved beside the draft, and the architect answers them in order on the next call.
- `studio` compiles the returned draft; if it fails, the draft and errors go back to the model once; a second failing draft is saved as is, with the errors.
- Outside an execution, the drafting call is not recorded in the trail; the draft is a working file and publication is the recorded act.

### 10.2 Compile, compare, test

- **Compile:** syntax, then the compiler stages; a syntactically valid draft is rewritten in canonical form even if compilation fails; a successful candidate is saved beside it with its signature and bounds.
- **Compare:** text diff against the version of origin and a structural summary (steps added, removed and changed; contract, scope, limit and signature changes).
- **Test:** a test run with new inputs (controlled mode) or with the inputs of a recorded call, in the mode it used.

## 11. Local adjustment

A local adjustment changes a pending step of one running call (HUM-04).

- Only steps marked `ajustavel`, by a role with that authority level, with a justification.
- Only the `instrucao` of a model action or agentic node; contract, flow, scope and limits never change.
- Validation by `studio`: the run and call are active and the step has not started in that call; the role holds the level; the new instruction is one line and differs from the current; the revision in force with the change compiles; the resulting blueprint differs only in that step's permitted keys.
- Record: the new revision (text and blueprint, linked to the published version and commit) and the `local_adjustment` event (previous and new revision, step from which it applies, user, role, level, time, justification, both instructions). A refused adjustment records nothing.
- The adjustment only records; the run continues with the next act or the conducting command. It may originate a proposal.

## 12. Conversational domain

- Changes to conversation policies (question templates, disambiguation strategies, confirmations, error messages, small talk) are proposed from conversation events and approved by the channel owner.
- Approved examples of interactions are versioned with the policy; raw conversations never become examples automatically.
- A conversational proposal never changes an AOP's graph; when a conversation reveals a business gap, the engine routes it to the procedural domain.
- **[1d]** The analysis reads the records of validated commands. A turn can contain several commands, so clarification and correction evidence is attributed to the command and its target. A duplicate message or a superseded presentation is not a new business case. Indicators distinguish conversation tasks from their underlying executions, including runs replaced before an effect, so that dialogue retries do not count as additional successful cases for supervision progression. See [trail and replay](trail.md).
- The channel has its own evaluation: task success, turns, abandonment, ambiguity resolution, reference errors, improper confirmations, unanswered-question rate, time to an approved answer and the share of rewordings delivered verbatim after a failed check. Safety regressions and rule preservation are checked on every policy change.

## 13. Indicators

Computed from the trail, without test executions, per AOP and version, grouped by domain (`por_dominio`), and with shared AOP usage (`uso_compartilhado`) counting calls and distinct executions by each immediate calling domain (excluding direct root runs; calls inside loops or instance extensions attribute to the enclosing AOP's domain):

| Indicator | Computation |
|---|---|
| Published coverage | Executions without extension or gap ÷ eligible executions. |
| Unknown-gap frequency | Gaps classified as unexpected or genuine ÷ executions. |
| Recurrence | Gaps or questions whose signature matches one already served by a publication. |
| Where people intervene | Interventions by AOP, version, step and line. |
| Manual work per case | Time from interrupt or authorization request to the accepted act, summed per execution. |
| Exception handling time | From gap detection to resolution or escalation. |
| Learning time | From the first occurrence to the proposal, and from the proposal to publication. |
| Reach | Executions and AOPs served by a published shared change. |
| Shared AOP usage | Calls and executions per shared AOP version and immediate calling domain. |
| Proposal outcomes | Approved, rejected, individual, returned, by type. |
| Corrections | Case decisions that contradict the latest published rule. |
| Conversational quality | As in §12. |

`aopkb indicadores [--aop <aop>] [--relatorio <arquivo.md>] [--json]` prints or writes the report. Domain-scoped access restricts `por_dominio` to the active domain while still showing aggregate calling-domain counts for shared AOPs owned by that domain.

## 14. Tests

The full flagship cycle from extension to publication and propagation; a returned proposal; a rejected proposal; self-approval refused; agent approval impossible; counterfactual replay showing the origin case resolved without agency; skill change request merged and pinned only after homologation; local adjustment accepted and refused; the registry index linked to proposals.
