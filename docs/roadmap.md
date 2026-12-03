# Roadmap

The build order, the scope of each phase and the acceptance scenarios that close it. This is the only document that changes with progress: each phase's status changes in the same commit as the work that justifies it.

Statuses: `not started`, `in progress`, `done`, `blocked` (with the reason and what unblocks it). A phase is `done` only when every scenario passes and the evidence (test command and commit) is filled in.

| Phase | Delivers | Depends on | Status |
|---|---|---|---|
| 1a | Core CLI | — | done · `uv run pytest`; roteiro §0–5 in live mode with Codex · a326ed7 |
| 1b | Agency and learning | 1a | done · `uv run pytest`; roteiro §0–5 in live mode with Codex · a326ed7 |
| 1c | Conversational harness in the CLI | 1b | done · `uv run pytest`; roteiro §7–12 in live mode with Codex · 501681b |
| 1d | Conversational evolution | 1c | done · `uv run pytest`, live acceptance and replay for deliveries 1 to 5 · fd084d2 |
| 2 | Domains | 1d | in progress · S2-01 through S2-04 pass in controlled acceptance |
| 3 | HTML cockpit | 2 | in progress · guided boleta from admission to replay |
| 4 | Platform | 3 | not started · outside the current local acceptance plan |

Phase 1a proves that AOPs are authored, compiled, published, executed, supervised and audited end to end. Phase 1b adds agency and learning, demonstrated by the flagship. Phase 1c brings the same AOPs to a dialogue. Phase 1d adds interruptible text and voice, compound turns and progress during longer tasks. Phase 2 builds on the domain ownership and sharing metadata stored since phase 1a. It defines how users act within and across domains before the cockpit exposes those actions. The distributed platform comes last.

Acceptance scenarios for completed phases run in controlled mode in the test suite and in live mode in the demo script ([demos/roteiro.md](demos/roteiro.md)). At the end of each such scenario, each recorded execution is replayed and must match.

The [simplification plan](simplification-plan.md) records the order and regression checks for architecture and implementation work that preserves the full functional scope, including commands outside the demo.

## Phase 1a · Core CLI

**Objective.** A station where AOPs written in Structured Portuguese are compiled, published, executed under supervision, intervened on, audited and replayed, entirely through the CLI, against the simulated bank and CNPJota.

**Scope.**
- `core`, `trail`, `replay`, `executor` with every non-agentic construct: actions, conditions, choices, bounded loops, parallel foreach, interrupts to roles and to the requester, confirmations, checkpoints, calls (pinned and compatible), returns, ends; value metadata; pre/postconditions and invariants; guardrail verifiers; limits; resume; conduction.
- `catalog` with vocabulary (types, data classes, validity), integrations, resources, guardrails, functions, model resources, domains and roles; per-domain folders and the common folder.
- `language` and `compiler`: names, FNF-1 to FNF-4 (exact copies), +B, +O, +C, +T, data classes, shared-mark check, compatibility check, signature with λ 0 and 1.
- `registry` and `studio`: drafts (direct, staged, from instructions), compile, compare, test runs, publication with commits, dependents, homologation of compatible callers, catalog publication, local adjustments, proposals from interventions and their decision (LRN-02).
- `adapters`, `gateway`, `browser`, `skills` runner: gateway integrations, browser layers with scripts and secrets, model access (the Codex command-line agent, deterministic), local functions, published skills in the sandbox.
- `harness.process` implements four supervision presets, gates, follow mode, batch runs and typed input parsing.
- `users`, `station`, `cli`: users and sessions, role checks, station init, state, check, backup, restore, custody.
- `simbanco` and `cnpjota` with the synthetic complement.

**Acceptance scenarios.**

| ID | Scenario | Requirements |
|---|---|---|
| S1A-01 | A draft is created from natural-language instructions; the assistant asks before writing when a condition is missing; one correction round against compiler errors. | AUT-01 |
| S1A-02 | Each compiler error family is reported in Portuguese with code, line, excerpt and suggestion. | AOP-10, CMP-01 |
| S1A-03 | Every seed AOP publishes as a commit; regenerating and recompiling each yields the same blueprint. | AUT-02, AUT-03 |
| S1A-04 | Publishing a compatible version of a callee homologates it for a caller that passes its tests; a caller that fails keeps resolving the previous version; a pinned caller is untouched. | AOP-04, CMP-13 |
| S1A-05 | Flagship act 1: a queue of onboarding requests with numeric CNPJs runs in parallel and deterministically; no model is invoked outside declared model nodes. | EXE-01, EXE-08 |
| S1A-06 | A restrictive-list match pauses only that item's call; the other items complete; the output keeps the queue order; the operator's answer resumes the item. | EXE-08, HUM-03 |
| S1A-07 | A legal nature without a checklist route asks the operator; the decision becomes a proposal; the architect approves and publishes v2; the next run routes without asking. | AOP-07, LRN-02 |
| S1A-08 | The Receita proof is captured by the browser script; an access check calls the operator to the window; the agent layer recovers from the notices page without leaving the allowed domain. | INT-02 to INT-05 |
| S1A-09 | A write without answer exhausts its attempts and pauses; after a restart, retry on the same run completes it with the same idempotency key and no duplicated record. | EXE-05 to EXE-07 |
| S1A-10 | Manual handoff: one run resumes with a typed return; another ends `encaminhado_ao_manual` after confirmed delivery. | HUM-05 |
| S1A-11 | Supervision: step-by-step opens a gate before every step; supervised only before writes and model nodes; exception-driven and autonomous open none, and mandatory interrupts still apply. | HUM-01, HUM-02 |
| S1A-12 | A local adjustment of an adjustable model instruction applies only to that call; the auditor sees both revisions and the steps that used each. | HUM-04, AUD-03 |
| S1A-13 | Audit shows summary, trail with lines, revisions and evidence; replay matches with the network off and without `base/`. | AUD-01 to AUD-09 |
| S1A-14 | Login and sessions; an act outside the user's roles or the step's authority is refused with exit code 3 and recorded. | USR-01 to USR-04, GOV-01 |
| S1A-15 | Backup and restore into an empty station; checks pass; replay still matches; custody shows both acts. | AUD-10 |
| S1A-16 | The compiler rejects an AOP that sends a `pessoal` field to a model resource that does not accept it. | CMP-11 |

## Phase 1b · Agency and learning

**Objective.** The flagship end to end: the platform detects a gap it was never told about, investigates, proposes an authorized one-off path, turns the experience into a multi-artifact change and propagates it to another domain's procedure.

**Scope.**
- `agency`: Interpret, Assess, Plan, Diagnose; failure classification integrated in the executor; emergent agency; investigation loop; plan generation, compilation and revision; one-off authorization with four-eyes levels; instance extensions; λ 2, 3L and 3E.
- `knowledge`: knowledge sources and tiers, simbanco's corporate knowledge base, public source snapshots, read-only SQL views, catalog and past-case search.
- `learning`: capture, generalization by the agent, change sets across artifacts, curation, per-owner approvals, counterfactual replay, skill change requests and sandbox tests, publication across artifacts, propagation, effectiveness indicators.
- `compiler`: +R and FNF-3 near copies.

**Acceptance scenarios.**

| ID | Scenario | Requirements |
|---|---|---|
| S1B-01 | Each failure class gets its handling: missing input asks, transient retries, control violation blocks, insufficient permission escalates, unexpected result and gap reach Diagnose. | AGT-03 |
| S1B-02 | Flagship act 2: an alphanumeric CNPJ makes the legacy skill fail; the gap is diagnosed with recorded read-only investigation across tiers A to C; a compiled plan is proposed; operator and manager authorize; the extension verifies the identifier at the authoritative source and delivers the case to manual registration with the evidence, while the other items of the queue complete; official version, plan revisions, authorization, extension and path stay separate. | AGT-01 to AGT-07, KNW-01 to KNW-08 |
| S1B-03 | A plan that uses a capability outside the scope ceiling, or violates an invariant, is blocked and cannot be authorized. | AGT-05, AGT-06, GOV-03 |
| S1B-04 | The operator asks for a change to the plan in natural language; the revised plan is compiled again and both revisions are recorded. | AGT-08 |
| S1B-05 | Flagship act 3: a candidate bundles a skill change request with patch and tests run in the sandbox, the vocabulary type change with its impact list, and the shared sub-AOP v2; counterfactual replay of the act-2 case passes; technical owner and architect approve; publication. | LRN-03 to LRN-10, AGT-09 |
| S1B-06 | Flagship act 4: a Transacional ticket for a client with an alphanumeric CNPJ validates through the shared sub-AOP v2 without rediscovery; an invalid alphanumeric CNPJ is rejected. | AOP-04, LRN-10 |
| S1B-07 | Notes beat: a request in the notes field is interpreted, assessed and planned; the operator authorizes it; an injected instruction is understood, not obeyed, blocked and recorded. | AGT-01, AGT-02, KNW-06 |
| S1B-08 | A candidate is returned to investigation, another is rejected with justification; nobody approves their own proposal. | LRN-07, LRN-09 |
| S1B-09 | Replay of the act-2 execution matches without contacting models or systems. | AUD-04, AUD-08 |
| S1B-10 | Publishing an AOP that nearly copies a registered one reports the pair; the architect factors or declares it distinct. | CMP-04 |
| S1B-11 | +R reports an unused computed value and an unreachable branch arm. | CMP-10 |

## Phase 1c · Conversational harness in the CLI

**Objective.** The same AOPs in a dialogue, with learning from conversations.

**Scope.** `harness.conversation` module; router AOP; dialogue acts; agenda and focus; context store; derivations; rendering with conversation policies and bounded rewording; confirmations; goal recovery; attendant handoff; approved answers; conversational learning domain; channel publication; customer identities in `simbanco`.

**Acceptance scenarios.**

| ID | Scenario | Requirements |
|---|---|---|
| S1C-01 | Pix base: greeting and intent; Tiago/Thiago disambiguation; missing amount; balance check suspends the Pix; account disambiguation; Pix resumes; "half" computed deterministically; critical parameters confirmed; balance revalidated before the transfer. | CNV-01 to CNV-08 |
| S1C-02 | The balance AOP gives the same result and controls in the process harness. | AOP-09 |
| S1C-03 | Night limit: Pix v1 refuses; the harness explains and offers channel-published alternatives; the customer completes one; a circumvention request is refused. | CNV-11 |
| S1C-04 | Pix v2 publishes the limit path; another customer's conversation follows it without Plan; the process harness uses the same path. | LRN-04, LRN-10 |
| S1C-05 | A question without an approved answer gets a sourced draft for the attendant, who answers; the Pix resumes. | CNV-12 |
| S1C-06 | The policy owner publishes the reviewed answer; another customer's paraphrase receives it reworded, with every exact fact and the mandatory passage kept; the attendant sees it too. | KB-09, CNV-12, CNV-13 |
| S1C-07 | A social message is never taken as confirmation; correction and cancellation are handled. | CNV-07 |
| S1C-08 | The channel owner publishes a disambiguation policy change; the Pix AOP is unchanged. | LRN-13, LRN-14 |
| S1C-09 | Replay of the conversation's instances matches. | AUD-08 |
| S1C-10 | A rewording that changes an amount, drops the mandatory passage or adds a promise fails its checks and the source goes out verbatim; an answer marked `proibida` and every confirmation are never reworded; a result is reworded as a template and its values are filled by the platform. | CNV-06, CNV-13 |

## Phase 1d · Conversational evolution

**Objective.** Extend the phase 1c CLI baseline before phase 2 (Domains), in deliveries taken from the [scenario catalog](demos/demos.md#8-conversational-evolution-1d). Progress while an open conversation conducts an AOP is part of phase 1d; separately submitted jobs that an AOP awaits belong to stage 4.4 (Long jobs).

**Scope.** Typed commands within a turn and recoverable execution registration (CNV-14). Persistent focus and provenance-aware results (CNV-15). Text and voice adapters with interruptible presentations (CNV-16). Acknowledgement and progress during an open conversation (CNV-17). Current terms and fresh consent for operations such as Pix (CNV-18). Scoped retrieval in AOPs for questions and investigations (CNV-19).

**Deliveries.** Each delivery names its acceptance scenarios here and records controlled execution evidence, including procedural parity. The phase 1c acceptance suite and demo remain the baseline regression. A delivery that changes the trail format replaces earlier stations with new ones ([station.md](specs/station.md#5-formats)). The phase is `done` when every CNV-14 to CNV-19 scenario passes.

| Delivery | Requirements | Scenarios | Status |
|---|---|---|---|
| 1 · Command pipeline | CNV-14, CNV-15 | S1D-01 to S1D-06 (from SCV-01 to SCV-04 and SCV-10) | done: S1D-01 to S1D-06 pass in controlled mode (`uv run pytest`); roteiro §7 to §12 pass live with Codex |
| 2 · Acknowledgement and progress | CNV-17 | S1D-07 to S1D-11 (from SCV-06 and SCV-09) | done: S1D-07 to S1D-11 pass in controlled mode (`uv run pytest`); roteiro §13 passes live with Codex |
| 3 · Current terms and fresh consent | CNV-18 | S1D-12 to S1D-15 (from SCV-05 and SCV-10) | done: S1D-12 to S1D-15 pass in controlled mode (`uv run pytest`); roteiro §7 to §14 pass live with Codex and replay |
| 4 · Scoped retrieval in AOPs | CNV-19 | S1D-16 to S1D-19 (from SCV-07 and SCV-10) | done: controlled acceptance and replay (`uv run pytest`); roteiro §15 recognized-charge path passes live with Codex |
| 5 · Text and voice with interruptible presentation | CNV-16 | S1D-20 to S1D-23 (from SCV-08 and SCV-10) | done: controlled acceptance and replay (`uv run pytest`); [live voice walkthrough](demos/validacao-entrega-5-voz.md) passes with headphones and with the Mac speakers and echo cancellation · 5633d2f |

**Delivery 5 live evidence (2026-12-02).** The headphones walkthrough replayed all 10 linked executions. The final speaker walkthrough interrupted the R$ 100 confirmation at 3.125 s, delivered the R$ 200 confirmation and receipt, and recorded one R$ 200 transfer. The audio stopped in 2 ms after detection. The code was accepted after two repeats, and silence after the receipt produced no turns. `uv run aopkb replay --conversa CV-0001 --verificar` matched all seven linked executions. The replay regression also matches the original speaker conversation with the final router attempt still in progress. The standard suite passed 207 tests.

The [conversational harness specification](specs/conversational-harness.md) describes the delivered contracts. The voice acceptance also covers the replay of an interrupted attempt (`3e00e17`) and local microphone checks for confirmation codes spoken in pairs and triples, including a leading zero (`fd084d2`).

**Delivery 1 · Command pipeline.** A turn becomes a validated, ordered sequence of typed commands; a conversational run is admitted, linked to the agenda and then conducted, recoverably; focus and context entries keep their identity and provenance. The router chooses among the candidate AOPs retrieved for each message and sees the values and labels the customer sees ([conversational-harness.md](specs/conversational-harness.md) §3.1). Text CLI only.

| ID | Scenario | Requirements |
|---|---|---|
| S1D-01 | “Faz um Pix de R$ 55 para o João.” starts one Pix with the amount and recipient from a single turn; with two matching recipients the harness asks which one and keeps the amount; supplied values are validated against the contract before the run advances; the transfer still requires its confirmation. | CNV-02, CNV-07, CNV-14 |
| S1D-02 | “Quero fazer um Pix.” where sending now and scheduling are both eligible: the harness asks which task, keeps the alternatives pending, and “Agenda para amanhã às nove.” starts the scheduling AOP, asking for a precise date or time when the channel policy requires it. Choosing between two recipients still answers a field of the active task, not a new intent. | CNV-08, CNV-10, CNV-14 |
| S1D-03 | With a Pix pending, “Na verdade, são R$ 150. Quanto tenho na conta?” applies the correction to the Pix and starts the balance lookup in the same turn; the Pix resumes with R$ 150; if R$ 100 had been presented for confirmation, R$ 150 is presented again and confirmed anew. | CNV-07, CNV-14, CNV-15 |
| S1D-04 | Balances of two accounts consulted during a Pix, then “manda metade”: the harness tells the entries apart by account and origin, asks when ambiguous, derives from the chosen current entry and refreshes or asks when it has expired. In another branch, “cancela só a consulta” while the lookup is pending cancels that side task at a safe point and restores the Pix with its pending question. | CNV-03, CNV-04, CNV-14, CNV-15 |
| S1D-05 | The station is stopped between admission and agenda linkage, and between a side task's completion and the return to the original task; agenda, pending items and context are rebuilt from the trail; redelivering the same turn admits no second run and repeats no effect; an uncertain write is reconciled by its original attempt; replay of the turn decisions and of every linked run matches. | AUD-08, CNV-14, CNV-15 |
| S1D-06 | Procedural parity: CLI starts, batches, supervision and Studio test runs keep returning the first wait or outcome; an operator act that names a call with several pending items asks which one; with equivalent typed inputs both harnesses reach the same outcome under the same controls; S1C-01 to S1C-10 still pass. | AOP-09, CNV-14 |

**Delivery 2 · Acknowledgement and progress.** A task the channel policy names as long is acknowledged at once, conducted in the background while the conversation stays open, and reports milestones only from recorded checkpoints; status, repeated requests and revisions address the open task, and a revision stops it at a safe point ([conversational-harness.md](specs/conversational-harness.md) §15.4). Catalog fields gain defaults and types gain labels. Text CLI only.

| ID | Scenario | Requirements |
|---|---|---|
| S1D-07 | “Quanto gastei com Uber nos últimos 12 meses?” is acknowledged with the understood goal before any month loads; the period resolves against the bank's clock; the lookup runs in the background; “E aí?” and the same request again report the open task's progress without a second run; each reported milestone names its checkpoint event; the total matches the fixture's postings. | CNV-14, CNV-17 |
| S1D-08 | “Só no cartão de crédito” while the query runs revises it: the running run is abandoned at its next safe point, the revised query is acknowledged, and only its total is presented; replay stops the abandoned run at the same point. | CNV-15, CNV-17 |
| S1D-09 | A month whose statement does not load is named in the answer and left out of the total. | CNV-17 |
| S1D-10 | With a Pix confirmation pending, “Repete os dados”, “Um momento” and “E aí?” present the same confirmation under its existing deadline; none of them confirms. | CNV-07, CNV-17 |
| S1D-11 | Procedural parity: the process harness runs the expense query with the same period and total, taking the instrument's default. | AOP-09, CNV-17 |

**Delivery 3 · Current terms and fresh consent.** Every immediate Pix is quoted before its confirmation, which presents the fee and total when there is a fee. A question about the terms keeps the operation pending and asks for fresh consent, and a changed or expired quote never authorizes a write. Text CLI only.

| ID | Scenario | Requirements |
|---|---|---|
| S1D-12 | A Pix of R$ 100 from the digital account is quoted with a fee of R$ 10 and presented with a total debit of R$ 110; from the current account it has no fee and the confirmation does not mention one. | CNV-18 |
| S1D-13 | “Sim, mas tem tarifa?” during the confirmation leaves the Pix pending and issues no code; the answer gives the fee and total from a refreshed quote and the confirmation is presented again; a fresh confirmation and its code allow one transfer on the quoted terms; “Então não quero” leaves zero transfers. | CNV-07, CNV-18 |
| S1D-14 | A quote that changes or expires before the write invalidates the confirmation: the operation is presented again and needs a new act and a new code; the earlier act and code are rejected; the bank also refuses a stale quote at the write. | CNV-18 |
| S1D-15 | The operator in the process harness sees the same terms and the same invalidation; a restart between quote and confirmation presents the current terms; replay matches. | AOP-09, AUD-08, CNV-18 |

**Delivery 4 · Scoped retrieval in AOPs.** An investigation AOP explains a charge the customer does not recognize from operational lookups, a retrieved versioned source and the customer's own account, kept apart by origin. Recognized, it gives guidance from an approved answer; not recognized or without enough evidence, it hands off to the attendant with the authorized evidence. Text CLI only.

| ID | Scenario | Requirements |
|---|---|---|
| S1D-16 | “O que é essa cobrança do Spotify? Nunca assinei.” in November: the initial window finds three charges from September to November, a broader authorized search finds the first on 10/05; each is presented as a separate finding with the period inspected. | CNV-09, CNV-15, CNV-19 |
| S1D-17 | A versioned source about the offer supports a 30-day trial hypothesis; the customer is asked about an event near 10/04 and their recollection is recorded as testimony, not as a fact. | CNV-03, CNV-19 |
| S1D-18 | Recognized: guidance on cancelling with the merchant from an approved answer. Not recognized: attendant handoff for a dispute with the authorized evidence. Insufficient history or sources: the limits are stated and the attendant takes over. | CNV-12, CNV-19 |
| S1D-19 | Transactions, passages and testimony stay distinct in the trail and in replay; the operator collects the customer's account as a separate input with its origin; an ineligible source is never returned. | AOP-09, AUD-08, CNV-19 |

**Delivery 5 · Text and voice with interruptible presentation.** Every output is a presentation with an identity and a delivery state; a new message stops it, the delivered portion is recorded, and an interrupted confirmation never authorizes. Voice runs on the same semantics through a simulated adapter in tests and a local adapter on the Mac.

| ID | Scenario | Requirements |
|---|---|---|
| S1D-20 | In text, “Pera, são R$ 200” during the R$ 100 confirmation stops sending, records the delivered portion and drops later fragments; the correction applies and the complete R$ 200 confirmation is presented; an act citing the interrupted presentation is rejected. | CNV-14, CNV-16, CNV-18 |
| S1D-21 | In voice, speech onset stops playback, discards queued audio and records the played position; interim transcription changes nothing; the final transcript is interpreted. | CNV-16 |
| S1D-22 | The same dialogue in text and voice reaches the same outcomes under the same controls; an unknown delivery boundary re-presents the material information. | CNV-16 |
| S1D-23 | Time to stop superseded output, time to the first useful response and gaps between updates are recorded in both channels; recovery and replay of presentation events match. | AUD-08, CNV-16, CNV-17 |

**Product decisions.** Work does not continue after the conversation closes in phase 1d. In the recurring-charge scenario the bank gives guidance and offers a dispute through the attendant, with no new write. Channel latency is measured and recorded per channel; targets are set after phase 1d.

## Phase 2 · Domains

**Objective.** Several business domains operate on one station, each with its mandate, and reuse AOPs and catalog items shared by other domains.

**Scope.** Role grants and mandate checks in the active domain, cross-domain sharing rules for AOPs and catalog items, catalog and data contracts, skills and secrets by domain, proposal routing to the owning domain, visibility, domain indicators and CLI domain selection.

| ID | Scenario | Requirements |
|---|---|---|
| S2-01 | Cadastros owns and shares the client-validation sub-AOP; Transacional calls it; an unshared AOP cannot be called. | DEP-04, DEP-07 |
| S2-02 | Transacional authorizes a contingency path when the borrowed validator encounters a gap. The first and second boletas have separate authorizations and auditable revisions. The first case goes to Cadastros' curation while Transacional continues. The proposal history records Cadastros' decision and the published version. | DEP-05, DEP-06 |
| S2-03 | A user with grants in multiple domains acts with the role granted in the active domain and sees only the executions their domain and role allow. Audit sees all domains. An AOP owner sees only the evidence linked to a proposal from another domain. | DEP-02, DEP-08 |
| S2-04 | Secrets and browser profiles are scoped to domains. Domain and platform engineering manage their respective items. | DEP-10 |
| S2-05 | Indicators are per domain and track each calling domain's use of shared AOPs. | DEP-11 |

**S2-01 evidence.** The [controlled acceptance scenario](../tests/acceptance/test_fase_2.py) verifies ownership on the CLI, rejection of a private version at compile time and during execution, continued use of the earlier shared version, adoption of a new shared version, and replay. The coordinated-publication scenario also verifies that an approver whose Cadastros grant was revoked cannot publish its AOP. The [demonstration guide](demos/roteiro.md#caso-dominios) shows how to repeat the test. A separate CLI run in a fresh station verified grant assignment, publication, the compiler refusal, the subsequent shared call and replay.

The controlled regression suite passed 231 tests, including the CLI inventory. All 33 executions in the archived voice acceptance conversations replayed successfully.

**S2-02 evidence.** The [controlled acceptance scenario](../tests/acceptance/test_fase_2.py) uses a simulated contingency query. It verifies that an operator granted only in Cadastros cannot authorize a plan for Transacional, that each boleta requires a fresh act, and that the extension, evidence and authorization are replayable. It also verifies owner-domain curation and the decision and version recorded in the proposal history. [Demonstration guide](demos/roteiro.md#caso-contingencia-por-boleta)

The controlled regression suite passed 232 tests, including the CLI inventory.

**S2-03 evidence.** The [controlled acceptance scenario](../tests/acceptance/test_fase_2.py) verifies active-domain role selection, scoped lists, refusal by execution ID and evidence hash, and unrestricted audit access. The contingency scenario also verifies that the architect of the borrowed AOP can open a linked proposal evidence item while the originating execution stays restricted. [Demonstration guide](demos/roteiro.md#caso-acesso-por-dominio)

The controlled regression suite passed 233 tests, including the CLI inventory.

**S2-04 evidence.** The [controlled acceptance scenario](../tests/acceptance/test_fase_2.py) verifies credential ownership, migration of a legacy credential, domain-specific catalog publication, and Chrome profile selection for a shared integration. The [gateway tests](../tests/test_browser_signin.py) verify separate credentials and sessions on the same portal and require a restart of an older gateway. A local check with two Chrome processes confirmed cookie isolation between Cadastros and Transacional. [Demonstration guide](demos/roteiro.md#caso-engenharia-por-dominio)

The controlled regression suite passed 235 tests, including the CLI inventory. The gateway upgrade test passed in the final focused run.

**S2-05 evidence.** The [controlled acceptance scenario](../tests/acceptance/test_fase_2.py) verifies per-domain indicators (`por_dominio`), immediate calling-domain attribution for chained shared AOP calls (`uso_compartilhado`), exclusion of test runs and direct root runs, `--aop` and `--relatorio --json` output, resolution of calls inside loops and extensions to the enclosing AOP's domain, and domain-scoped visibility (active domain only in `por_dominio`, while still showing calling-domain totals for shared AOPs owned by that domain). [Demonstration guide](demos/roteiro.md#caso-indicadores-por-dominio)

The controlled regression suite passed 239 tests, including the CLI inventory and all 6 Phase 2 acceptance scenarios.

## Phase 3 · HTML cockpit

**Objective.** Validate the selected AOPs and demonstrations in a local web cockpit, with the same services, role checks and conduction lock as the CLI. Add the remaining screens as the guided scenarios require them.

**Scope.** Cockpit shell, sessions and active domain and role; screens per role ([specs/cockpit.md](specs/cockpit.md)); background conduction; live follow of executions and conversations; step-by-step through the screen; audit and replay screens; automatic backup.

| ID | Scenario | Requirements |
|---|---|---|
| S3-01 | The demo script runs end to end in the cockpit. | — |
| S3-02 | Security checks: local host only, cookies, form tokens, headers, no credential ever shown. | GOV-02 |

**First slice.** The [guided boleta](demos/roteiro.md#caso-cockpit-boleta) opens a controlled Transacional execution, shows the pending contingency and its exact revision, records the decision and verifies replay. The [acceptance test](../tests/acceptance/test_cockpit.py) also checks the domain grant, a stale form and the evidence scope. Voice demonstrations keep capture and playback on the Mac.

The controlled regression suite passed 240 tests. A separate HTTP run in a fresh station completed the same flow using the local Cockpit and gateway processes.

**Instruction inspection.** The Cockpit follows each instruction in the same boleta, showing the recorded Portuguese source, available inputs, observed processing and outputs. The [guided cases](demos/roteiro.md#caso-cockpit-boleta) cover the primary consultation and local contingency. The [acceptance tests](../tests/acceptance/test_cockpit.py) check one gate release per instruction, sub-AOP returns, a checkpoint and the first item of a parallel loop.

The controlled regression suite passed 243 tests. A separate Chrome run completed both guided boletas and verified each replay.

## Phase 4 · Platform

**Objective.** From a station to the bank's platform, in stages that each become entries here when they start.

| Stage | Delivers | Requirements |
|---|---|---|
| 4.1 Process endpoints | Entries by API, form and e-mail; deliveries with receipt; long waits; responders outside the platform. | PLT-03, INT-12 |
| 4.2 Control center and stations | One installation per company; control center with API, queue, policy, secrets and conduction leases; execution stations that pull work. | PLT-01, PLT-02, PLT-04 |
| 4.3 Enterprise models | Further model agents (Claude Code) and the company's cloud model providers, with data classes enforced. | PLT-05 |
| 4.4 Long jobs | Steps that submit and await long jobs; the AutoResearch demonstration. | INT-11 |
| 4.5 Windows and desktop | Control center and stations on Windows; desktop adapter with the browser's layers. | INT-10 |
| 4.6 Corporate identity | Login through the bank's identity provider. | PLT-06 |
| 4.7 SOP import | Word SOP as the starting point of a draft. | AUT-06 |
