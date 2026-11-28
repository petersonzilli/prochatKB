# Intent

This document states what the system is for and what it guarantees. Every requirement has a stable identifier that specifications, code, tests and the demo script cite. The narrative, the users and the product cycle are in [vision.md](vision.md). The terms are in [glossary.md](glossary.md). The build order is in [roadmap.md](roadmap.md).

Each requirement carries the phase in which it becomes mandatory: **[1a]** core CLI, **[1b]** agency and learning, **[1c]** conversational harness, **[2]** domains, **[3]** HTML cockpit, **[4]** platform. A requirement holds in its phase and in every later one. **[conversation]** marks the planned [conversational evolution](roadmap.md#conversational-evolution) after phase 1c. Its first delivery is open for selection.

> The fundamental unit of the system is executable operational knowledge. Every execution can produce new knowledge; every approved improvement can benefit every execution and every procedure that depends on it.

## 1. Purpose

Banks run on documented procedures (SOPs), systems, integrations, rules, expert knowledge and automation. Real executions meet situations the procedure did not foresee: exceptions, system changes, complementary requests, ambiguity and chances to simplify. Today an experienced operator interprets the situation, investigates, agrees an exceptional treatment with the responsible manager and forwards the improvement to process architects. The knowledge stays local until the next review cycle.

The system makes that cycle native. It runs **Agentic Operational Procedures (AOPs)**: executable, composable, versioned, auditable and controlled procedures. It runs predominantly deterministically, uses AI only where it is needed, and turns execution experience into reusable operational knowledge.

Every execution produces two results:

1. **Operational result:** the procedure's deliverable, with the applicable controls, evidence and authorizations.
2. **Operational knowledge:** new ways to handle situations, improvements to existing paths and updates to the artifacts that other executions and procedures reuse.

The system is not a more flexible RPA, a chatbot or a generic autonomous agent. It learns from operation and distributes the learning institutionally, without giving a language model authority to change rules, permissions or policies.

The differentiator to demonstrate is **the ability to discover paths that were not specified, resolve them with authorization, capture the experience and turn the discovery into governed evolution of executable knowledge**.

## 2. Formal basis

AOPs follow the FAOP formalism (Functional Agent Operating Procedures, arXiv 2610.22061v2): every AOP is a typed function over scoped state; a library of AOPs is normalized by four normal forms and checked by a compiler; an equational algebra justifies refactoring and parallelization; a signature `(k, E, λ)` summarizes what each AOP has been shown to satisfy. The system extends the formalism where the bank needs more: value states, pre/postconditions, irreversible effects, run-time agency and a learning loop. The specifications state each extension.

## 3. Principles and limits of autonomy

- **Deterministic by default.** Rules, objective checks, calculations, authorized transitions, tool execution and validations are deterministic whenever possible. A model serves semantic and exploratory needs; it never replaces a known control.
- **Real agency.** The system recognizes when it does not know how to continue, forms hypotheses, gathers evidence and proposes a plan that was not written before. AOPs do not enumerate every exception to simulate agency.
- **Controlled official graph.** The published AOP's paths are the authorized paths. A new path may be proposed, never executed unilaterally. A one-off authorization is an extension of that instance and does not change the official AOP.
- **Explicit objective and limits.** An AOP defines the result, the mandatory conditions, the permitted capabilities and the limits. It does not have to list unknown situations or their future solutions.
- **Human authority.** The agent recommends. The operator and the responsible manager authorize exceptional treatment within their authority levels (alçadas). Owners approve or reject generalized changes. Approving a sequence never grants unrestricted access to new tools, data or side effects.
- **Learning is first-class.** Execution records, opportunity detection, change proposals, tests and publication are core product capabilities.
- **Composition.** An AOP calls other AOPs, including on demand when permitted, and reuses skills, integrations, APIs and contracts.
- **Semantic portability.** A procedure's definition does not depend on the interface that runs it. The process and conversational harnesses share the same semantics.
- **Progressive adoption.** Step-by-step execution, supervision and progressive autonomy are product capabilities, not debugging modes.
- **Security by construction.** Authorization, segregation of duties, confidentiality, idempotency, traceability, effect validation and applicable restrictions cannot be removed by an agent's suggestion.
- **Incomplete is acceptable, silent is not.** Facing what it cannot handle, an AOP asks, diagnoses or hands off. It never infers missing data.
- **Each datum goes only where it may go.** Data sensitivity is checked before execution, not trusted to whoever writes the AOP.
- **Readable by its owner.** The architect reads and maintains an AOP without engineering help, and every execution points back to the lines the architect wrote.

## 4. Requirements

### 4.1 Procedural knowledge base and catalogs (KB)

- **KB-01 [1a]** The base holds the published AOPs and the catalogs they use. An AOP uses only names that exist in the catalogs.
- **KB-02 [1a]** The vocabulary defines each field's name, type, meaning, origin and data class, and optionally its validity window. Field identifiers are unique across the base, as are type identifiers. Domains can define distinct fields and types when their business meanings or rules differ. Shared contracts define the meanings that callers can rely on.
- **KB-03 [1a]** The integration catalog declares, for each integration: channel (gateway, browser, model, local function, skill, knowledge index), effect, access (read or write), resource, typed input and output contract, default attempts and timeout, concurrency, handling of uncertain results, idempotency and irreversibility for writes, and its technical owner.
- **KB-04 [1a]** Guardrails are named constraints that AOPs reference in their scope, each with an optional verifier and a policy owner.
- **KB-05 [1a]** A domain represents a business capability with accountable owners. Subdomains group related work within it. An AOP identifier `dominio.subdominio/nome.vN` shows the owning domain, the subdomain, the procedure and the version.
- **KB-06 [1a]** Catalogs and blueprints are versioned files in Git. Every change has author, role, date and history. Each owner publishes only what it owns.
- **KB-07 [1b]** Skills (domain code with a contract) are versioned in the skills repository, owned by the domain's engineering, tested in isolation and changed only through change requests.
- **KB-08 [1b]** Knowledge sources declare classification, authority, access mode, allowed channels and owner.
- **KB-09 [1c]** Approved answers are versioned knowledge artifacts with text, sources, owner, validity, channels, whether they may be reworded, and their mandatory passages.
- **KB-10 [1c]** Conversation policies (question templates, disambiguation strategies, confirmations, small talk, error messages) are versioned artifacts owned by the conversational channel owner.

### 4.2 AOP specification (AOP)

- **AOP-01 [1a]** An AOP declares identifier, version, name, description, inputs, mandatory outputs, optional outputs, outcomes with their class, resources, guardrails, authority levels, limits and its emergent-agency policy.
- **AOP-02 [1a]** The body combines: action, sequence, condition, choice, bounded loop, bounded foreach, interrupt, confirmation, checkpoint, call, return and end. **[1b]** It also combines the agentic nodes interpretar, avaliar, planejar and diagnosticar, and retrieval (buscar).
- **AOP-03 [1a]** Every step has an identity, a kind, an effect, typed inputs and outputs, and may declare preconditions, postconditions, controls, retries and error handling. The procedure states the objective of each non-trivial step in a comment that the agent and the human supervisor read.
- **AOP-04 [1a]** An AOP calls another by identifier and version. A pinned call (`.vN`) always uses that version. A compatible call (`.vN+`) uses the latest version homologated as compatible for the caller, resolved when the instance starts and recorded. The callee sees only its declared inputs and returns only its contract outputs.
- **AOP-05 [1a]** A called AOP declares which data and checks it accepts as input, with origin and freshness requirements. When the inputs meet the contract, it reuses the previous work; otherwise it follows its declared handling. The trail records what was reused and from which call.
- **AOP-06 [1a]** A published version is immutable. Changing behavior requires a new version.
- **AOP-07 [1a]** Routing rules that grow with use live in a choice instruction with a mandatory case for what has no rule yet. Adding a learned rule is adding a value to a case, or a new case, and publishing a new version.
- **AOP-08 [1a]** The contract distinguishes missing, invalid, ambiguous and stale values. Every value passed between steps, sub-AOPs and people keeps its origin, observation time and validity.
- **AOP-09 [1c]** The same AOP runs unchanged in the process and conversational harnesses. A question addressed to the requester (`solicitante`) reaches whoever started the instance, in that instance's channel.
- **AOP-10 [1a]** AOPs are written in Structured Portuguese: a small fixed grammar with one canonical form for each construct. Free Portuguese appears only inside quotes (questions, instructions to models, objectives) and comments. Errors are written in Portuguese and cite the line and the reason.

### 4.3 Compilation (CMP)

- **CMP-01 [1a]** The compiler checks what the architect declared against the catalogs and the called blueprints. It does not infer intent, split steps, factor code or fix names. The only transformation it applies alone is marking a loop parallel when parallelism was requested and independence is proven.
- **CMP-02 [1a] FNF-1 Decomposed.** Every leaf has at most one external effect, declared from a finite effect signature.
- **CMP-03 [1a] FNF-2 Typed.** Every step and condition reads only fields that are available and resolved at that point, with the expected type; every completion path produces the mandatory outputs.
- **CMP-04 [1a] FNF-3 Factored.** A shared sub-workflow has a single definition, called by version. The compiler points out exact copies; **[1b]** it also points out near copies among registered AOPs. The architect factors or declares the pair distinct. Call cycles are rejected.
- **CMP-05 [1a] FNF-4 Scoped.** Each AOP's resources equal the resources used by its actions and its callees. On each call route, the guardrails of the AOP and of its callers on that route apply, each with its declaring AOP.
- **CMP-06 [1a] +B Bounded.** Every loop has an iteration cap; every action, wait and failure handling has time and cost limits; the worst case per path fits the declared limits.
- **CMP-07 [1a] +O Optimized.** Steps are marked parallel only when independent: neither reads what the other writes and neither writes the same field or resource.
- **CMP-08 [1a] +C Contracted.** Preconditions, postconditions and invariants are typed boolean expressions over the state; the compiler checks them and proves them where a bounded check suffices.
- **CMP-09 [1a] +T Transactional.** Every write uses an idempotency key; an irreversible effect is the last external write of its path and is preceded by a confirmation and a revalidation of its preconditions.
- **CMP-10 [1b] +R Reachable.** Every computed value is used, and every branch arm is shown reachable under the declared contracts.
- **CMP-11 [1a]** A field is sent only to model resources and integrations that accept its data class.
- **CMP-12 [1a]** The compiler computes each blueprint's signature: highest normal form, certified extensions and AI level λ (0 no model, 1 model as tool, 2 selection of published AOPs, 3L generated read-only body, 3E generated body with effects).
- **CMP-13 [1a]** Publishing a new version of a callee recompiles and regression-tests every caller that uses it through a compatible call; a caller that fails keeps resolving the previous version until it migrates explicitly.
- **CMP-14 [1a]** A call to an AOP of another domain requires that version to be marked shared.

### 4.4 Authoring and publication (AUT)

- **AUT-01 [1a]** The architect creates a draft from natural-language instructions, from staged instructions or by direct editing. The three ways work on the same draft. A model-generated draft goes through the same compiler and has no authority over the result.
- **AUT-02 [1a]** The approved blueprint is the only AOP artifact in Git. The Structured Portuguese text is generated from it; regenerating and recompiling without changes preserves behavior, contracts, call versions, scopes and comments.
- **AUT-03 [1a]** Only the architect of the owning domain publishes an AOP. Publication creates a commit; the registry links identifier and version to the commit, to the dependencies and to the proposals the version serves.
- **AUT-04 [1a]** The registry answers which AOPs depend on a version, directly or transitively, and which artifacts a vocabulary or integration change affects.
- **AUT-05 [1a]** The architect runs a candidate before publishing, with new inputs or with the inputs of a recorded call, as a test run that never counts as a case.
- **AUT-06 [4]** A Word SOP can be imported as the starting point of a draft.

### 4.5 Execution (EXE)

- **EXE-01 [1a]** A known path uses the declared rules and capabilities, without exploratory model calls. A step without a model effect never invokes a model.
- **EXE-02 [1a]** The executor follows the published blueprint. **[1b]** A deviation exists only as an instance extension that was compiled, authorized and recorded.
- **EXE-03 [1a]** The executor validates the inputs and outputs of every step against the contracts and the field types, and checks the freshness of values whose field declares a validity window.
- **EXE-04 [1a]** The executor invokes an integration only if its resource is in the scope of the current call.
- **EXE-05 [1a]** The executor saves position and state at every step. After a restart, the execution resumes from the saved point with completed steps and attempt history preserved, and never repeats an effect.
- **EXE-06 [1a]** Every external call records its start and its result. When the result of a write is uncertain, the integration contract defines the handling: check the previous effect, repeat with the same idempotency key, or ask for human verification.
- **EXE-07 [1a]** Every attempt has a timeout. When attempts are exhausted, the AOP follows its declared handling. There is never an unbounded retry.
- **EXE-08 [1a]** In a parallel loop, each item has its own call, state and evidence. A pause in one item does not stop the others. The output follows the declared order, whatever the completion order.
- **EXE-09 [1a]** The executor never infers missing data. An interrupted collection is marked partial with a resume point, and the mark follows every derived result.
- **EXE-10 [1a]** The executor enforces machine time, human wait, model calls and cost. Reaching a limit pauses the call and notifies the operator.
- **EXE-11 [1a]** Preconditions, postconditions and invariants are checked at run time.
- **EXE-12 [1a]** The guardrails in force on a call route reach every model action; verifiers check model outputs, and a rejection counts as a failed attempt.

### 4.6 Integrations (INT)

- **INT-01 [1a]** The gateway mediates API and file integrations. For the AOP, a gateway integration is a typed contract, whatever implementation is behind it. The gateway checks scope a second time.
- **INT-02 [1a]** Browser actions go through a dedicated adapter, outside the gateway, with the station's browser profile. The AOP declares them at business level with a postcondition; the navigation script lives in the catalog.
- **INT-03 [1a]** The browser adapter works in layers: deterministic script, agent recovery restricted to the step objective and the allowed domains, and the operator in the same window. The executor accepts the step only when the postcondition holds.
- **INT-04 [1a]** No adapter bypasses access checks such as captchas. It pauses and calls the operator.
- **INT-05 [1a]** Each browser action records address, time, screenshot and page content.
- **INT-06 [1a]** A model node receives only the data declared in its contract and returns an output validated against the contract. The trail records what was sent and what came back.
- **INT-07 [1a]** Models are reached through a command-line agent installed on the station (Codex), chosen in the model catalog; the agent answers one request at a time with its tools off. AOPs and integrations never name a model; they request a model resource.
- **INT-08 [1a]** Local functions are pure, versioned in their code, and the trail records the version that ran.
- **INT-09 [1a]** Two data modes exist: live (the simulated bank services and CNPJota) and controlled (fixtures served by the gateway, failure switches and a deterministic model) for tests.
- **INT-10 [4]** Desktop applications follow the same layers as the browser.
- **INT-11 [4]** A long job (hours) is submitted by a step; the execution waits without holding a worker and resumes with the result and evidence.
- **INT-12 [4]** External systems, including virtual-agent systems, start a published AOP through an API, always by the AOP's contract.

### 4.7 Agency (AGT)

- **AGT-01 [1b]** Four agentic operations exist: **Interpret** (structured information, ambiguities and references from free text or evidence), **Assess** (evaluation, justification, evidence and alternatives under authorized criteria), **Plan** (a candidate plan composed of authorized capabilities) and **Diagnose** (hypotheses, evidence and the identified gap). Each produces structured, validated output.
- **AGT-02 [1b]** Agency is triggered two ways: **declared**, by an agentic node in the AOP because the work needs interpretation or contextual reasoning; and **emergent**, by the executor when the AOP does not know how to proceed, even without a node at that point.
- **AGT-03 [1b]** Before any agency, the executor classifies a failure deterministically as missing input, transient failure, control violation, insufficient permission, unexpected result or genuine gap. Only unexpected results and genuine gaps reach Diagnose. A failed postcondition is an unexpected result.
- **AGT-04 [1b]** Diagnose is a bounded, read-only investigation inside the knowledge boundary (§4.8). Every action it takes is recorded and replayable.
- **AGT-05 [1b]** Plan composes only capabilities authorized for that instance. The plan is compiled and checked against invariants, scope, limits and authority levels before anyone sees it. A plan outside the restrictions stays blocked, whatever the model wrote.
- **AGT-06 [1b]** A one-off authorization records scope, identity, evidence of the operator–manager agreement and validity. An ordinary approval never makes a plan that violates an invariant executable.
- **AGT-07 [1b]** The system keeps separate: the official version used at the start, the candidate plan and its revisions, the authorization, the instance extension and the path actually taken, including failures, inputs, outputs and effects.
- **AGT-08 [1b]** The operator steers the resolution in natural language: asks for changes to the plan, clarifies conditions and guides the investigation.
- **AGT-09 [1b]** A path that needs a code, integration or permission change cannot be authorized inside an instance; it is blocked or escalated. A code patch may be prepared and tested in a sandbox; its production use follows the change controls.
- **AGT-10 [1b]** A model may decide which calculation to run; the calculation itself is deterministic.
- **AGT-11 [1b]** A model's response is information or a proposal to validate, never an authorization.

### 4.8 Knowledge boundary (KNW)

- **KNW-01 [1b]** Investigation escalates in tiers: the instance context first; then authorized corporate search (AOP and capability catalogs, procedures, documentation, past cases); then controlled active investigation (read-only queries, contract inspection, sandbox tests). Open or unrestricted access is never granted.
- **KNW-02 [1b]** Discovering a capability does not authorize invoking it. Access is resolved from the execution context and the effective identity.
- **KNW-03 [1b]** Read and write, production and sandbox, public and restricted data are distinguished. Read tools may also require authorization and limits.
- **KNW-04 [1b]** Queries, sources, dates, versions, hypotheses and evidence are recorded. Trust follows authority and verifiability, not a model score.
- **KNW-05 [1b]** Investigation has limits of time, cost, steps, depth and data volume. Without enough evidence or capability, the system asks for help or escalates.
- **KNW-06 [1b]** Documents, forms, messages and tool results are untrusted data. Instructions found in them never raise permissions, bypass guardrails or override policies.
- **KNW-07 [1b]** Investigative SQL is parameterized or verified, least-privilege, read-only and bounded in time and rows.
- **KNW-08 [1b]** Official or pre-authorized public sources are consulted without sending confidential customer or bank data.

### 4.9 Human operation and supervision (HUM)

- **HUM-01 [1a]** Supervision has four presets of one per-step policy: step-by-step, supervised, exception-driven and autonomous. They are interaction policies, not business permissions; no mode removes a mandatory control.
- **HUM-02 [1a]** Step-by-step execution is available from the first runs. The operator inspects before relevant effects, pauses, resumes, consults evidence and changes mode when allowed. The same AOP runs in any mode without copies.
- **HUM-03 [1a]** An interrupt declares its return fields, who may answer (authority level), the deadline and the handling at expiry. The executor validates the answer, records who gave it and continues from the saved point.
- **HUM-04 [1a]** A local adjustment changes, only for that call, the instruction of a pending model step marked adjustable, within the declared authority level and with a justification. It remains on record even if never published.
- **HUM-05 [1a]** An AOP hands a case to the manual process in two ways: resume, waiting for typed return fields; or transfer, where confirmed delivery ends the execution with outcome `encaminhado_ao_manual`.
- **HUM-06 [1a]** When the AOP lets the operator choose the outcome, it defines who has that authority and the choice is recorded.

### 4.10 Conversational harness (CNV)

- **CNV-01 [1c]** The harness recognizes whether the user starts, continues, interrupts, corrects or cancels a procedure, or only asks for information.
- **CNV-02 [1c]** It extracts structured inputs from the dialogue, detects missing, invalid, ambiguous or stale data and asks naturally. The user never needs to know an AOP's name or fill a rigid form.
- **CNV-03 [1c]** It resolves references such as "the first account", "Thiago with an H" and "half", keeping the origin and scope of the information.
- **CNV-04 [1c]** It suspends a procedure, runs another and resumes the first with its state intact.
- **CNV-05 [1c]** It keeps operational state, conversation context, identity and authentication, and instance history separate.
- **CNV-06 [1c]** It renders questions, results, errors and confirmations as understandable dialogue. Critical confirmations are always rendered from templates with typed slots. Approved answers, results, errors and social messages may be reworded to fit the conversation within the bounds of CNV-13.
- **CNV-07 [1c]** It confirms critical parameters, authenticates when applicable, handles correction and cancellation, and never takes a social message as authorization.
- **CNV-08 [1c]** It resolves multiple candidates and uncertain references before any irreversible action.
- **CNV-09 [1c]** Small talk, presentation and navigation belong to the harness; anything with an operational obligation (disclosure, consent, formal identification, a business deliverable) belongs to an AOP.
- **CNV-10 [1c]** Publication of AOPs per channel, identity, purpose and permission is controlled. The harness cannot change an AOP's eligibility, authorization or access criteria. The end customer has no operator authority to authorize exceptional paths.
- **CNV-11 [1c]** When an AOP ends without achieving the customer's goal, the harness may explain the reason and offer alternatives composed only of AOPs published for the channel, each with its own controls and confirmation. It never helps to circumvent a control.
- **CNV-12 [1c]** For a question without an approved answer, the system never invents one. It drafts a candidate with sources for a human attendant, who uses, corrects or discards it; the reviewed answer becomes a learning candidate and, once approved, serves every channel.
- **CNV-13 [1c]** A reworded text keeps its source's meaning and adds nothing: exact facts (numbers, amounts, dates, deadlines, keys, links, names, legal terms) are copied, mandatory passages appear verbatim, and nothing promises, advises, sets conditions, claims an action the record does not show or asks for credentials. Values reach the text through typed slots the platform fills, never through the model. Every rewording passes deterministic checks and a faithfulness check by a second model action; if any check fails, the source is delivered as written. The policy owner decides which answers may be reworded and their mandatory passages; the channel owner sets style, length and forbidden terms.

- **CNV-14 [conversation]** The router interprets a turn as a bounded, ordered sequence of typed commands. The harness validates the sequence, targets, eligibility and permissions before advancing a business execution. It persists the association between a planned command and an execution before conduction and recovers after interruption without duplicating the execution or an effect. The process harness retains its combined start-and-conduct operation.
- **CNV-15 [conversation]** The conversational agenda reconstructs focus and pending items from recorded events. Commands address specific instances or pending items. Reuse resolves an identified context entry with type, origin, observation time and validity, subject to applicable access and data rules. The harness clarifies ambiguous targets and values before use.
- **CNV-16 [conversation]** Text and voice use the same conversational semantics and the published AOPs eligible in each channel. Channel adapters perform speech-to-text and text-to-speech. The executor receives textual or typed inputs and returns textual or typed outputs. Either channel can stop presenting a response before interpreting new input. The harness records the presentation boundary and uses the portion presented when interpreting the next turn.
- **CNV-17 [conversation]** Once the harness understands the goal, it can acknowledge a longer task promptly and conduct it while the conversation remains available. Progress reflects recorded milestones or an actual wait. Repeated requests for status address the open task. A request to cancel is evaluated against the task's operational state.
- **CNV-18 [conversation]** Consent refers to a complete, current presentation of the critical parameters and, when required, its authentication challenge. A question about the fee combined with an affirmative reply leaves the operation pending. The channel answers, presents the current operation including the applicable fee and total, and asks for fresh consent. Changed or expired material terms require a new presentation and consent before commitment. The AOP and integration enforce the terms at effect time in both harnesses.
- **CNV-19 [conversation]** AOPs may explicitly retrieve information under scoped source, channel, identity and classification rules. The trail preserves the evidence used and its source version or observation time. Operational facts come from the authoritative integration. Documentary evidence, hypotheses and customer reports retain their distinct origins. The AOP handles missing evidence and applies the approved-answer and attendant rules when it answers a customer.

### 4.11 Learning engine (LRN)

- **LRN-01 [1a]** An execution never changes an AOP, catalog, script, skill or the registry. The system never publishes a version or changes a rule by itself.
- **LRN-02 [1a]** An operator opens a proposal from a case (case decision, assistance, retry, local adjustment) or from a manually completed case. The proposal identifies version, step, line, what happened, the solution, the cases it applies to and the evidence. The architect decides whether it becomes a rule or the case stays individual. A version published from a proposal stays linked to it and to its origin cases.
- **LRN-03 [1b]** Learning covers expansion (new treatments and investigation strategies), optimization (order, redundancy, cost, time, quality), consolidation (shared sub-AOPs and skills), component adaptation (code, APIs, contracts, integrations) and verification evolution (tests, criteria, regression detection).
- **LRN-04 [1b]** Knowledge exists at three levels: instance knowledge (the authorized extension, context, evidence, decisions and result of one execution), evolution candidate (a generalized proposal without normative force) and published knowledge (reviewed, tested, approved and available to eligible consumers).
- **LRN-05 [1b]** A candidate states where the treatment applies and where it does not, the actions, the constraints, the changes to each artifact as a structured diff, verifiable success criteria, tests and the evidence. It captures the treatment and its conditions, never sensitive data, clicks or the one-off decision.
- **LRN-06 [1b]** Candidates are captured right after an authorized exception and by periodic analysis of traces. The engine checks the catalog for an equivalent solution, groups similar candidates and detects duplicates and conflicts.
- **LRN-07 [1b]** Reviewers can review, edit, combine, reject or return a candidate to investigation. A candidate is presented in natural language and as a structured diff of the artifacts.
- **LRN-08 [1b]** Validation covers contracts, invariants, authorization, quality, positive and negative cases, regression tests, impact on consumers and replay of recorded cases.
- **LRN-09 [1b]** Each changed artifact is approved by its owner: AOPs and vocabulary by the domain architect, integrations and skills by the technical owner, rules, guardrails, limits and approved answers by the policy owner, conversation policies by the channel owner. Nobody approves their own proposal, and the agent never approves.
- **LRN-10 [1b]** Publication follows formal change control. Distribution follows compatibility and adoption policy. Artifacts can be rolled back; financial or external effects already performed are not reversed automatically.
- **LRN-11 [1b]** Effectiveness after publication is tracked: recurrence, quality, cost, coverage and regressions. Results may generate new candidates.
- **LRN-12 [1b]** A change to business, risk, accounting, compliance or regulatory criteria is not an optimization: it requires the policy owner. The agent detects the need and proposes; it never defines the policy.
- **LRN-13 [1c]** Procedural learning and conversational learning are separate domains with shared capture and routing. A purely linguistic or interaction improvement never changes the business graph; a business gap found in a conversation is routed to the procedural domain.
- **LRN-14 [1c]** Conversational learning starts with versioned policies, templates and approved examples. Raw conversation history never becomes shared memory, examples or training data automatically.

### 4.12 Governance and security (GOV)

- **GOV-01 [1a]** Roles are conceptual and checked on every act. A person accumulates roles only where segregation of duties allows. The AI agent interprets, assesses, investigates, plans and proposes; it never grants permissions or approves its own proposal.
- **GOV-02 [1a]** Every act is authorized by identity, active role, least privilege, capability scope and data scope. Authorizations have a validity.
- **GOV-03 [1b]** Every plan is validated for schemas, dependencies, preconditions, postconditions, limits, effects, invariants and authority levels before it can run.
- **GOV-04 [1b]** Generated code runs only in isolation, without network egress or secrets. Secrets never reach a model, the trail or evidence. Instructions in documents are never executed. Partially executed operations are handled explicitly.
- **GOV-05 [1a]** Published versions are immutable; changes carry regression and acceptance tests, impact analysis, approval, a change trail and controlled rollback.
- **GOV-06 [1a]** Data access and retention are bound to purpose, minimized and segregated between areas and customers. Personal data and banking secrecy are protected. Sharing a procedure never shares the data that originated an improvement.
- **GOV-07 [1a]** Without enough evidence, an authorized capability or a valid execution condition, the system stops, waits or escalates. It never presents a hypothesis as a confirmed result.

### 4.13 Trail, audit and replay (AUD)

- **AUD-01 [1a]** The trail is append-only. No event is changed or deleted.
- **AUD-02 [1a]** Each executed step records the AOP, the published version, the effective revision, the source line, inputs, outputs, attempts, times, authorizations applied and human decisions.
- **AUD-03 [1a]** The auditor opens the exact text and blueprint used at each step, including local adjustments and instance extensions.
- **AUD-04 [1a]** Replay reapplies the logic with the recorded inputs, observations and human acts, step by step, and compares with what was recorded. It contacts no system, site or model.
- **AUD-05 [1a]** Execution history is stored locally, apart from the blueprint repository.
- **AUD-06 [1a]** Every blueprint step keeps the Structured Portuguese line it came from; the trail records it, and every follow-up, error message and replay shows it.
- **AUD-07 [1a]** Every output shows time in the computer's time zone with the zone indicated; the trail stores UTC.
- **AUD-08 [1b]** Agency is fully recorded: classification, investigation actions and sources, hypotheses, plans and their revisions, authorizations and extensions. **[1c]** Conversations record turns, routing decisions, context entries and the instances they started, suspended and resumed, with personal data minimized.
- **AUD-09 [1a]** Every execution allows verifying five commitments: **traceability** (which steps ran, in what order, under which version, on which data, from which line), **auditability** (which evidence supports the result, which rules applied, who intervened or approved), **reproducibility** (how the published plan reaches the result from the recorded inputs and observations), **access control** (which integrations and resources were authorized, under which identity and role) and **limits** (which limits applied, what was consumed, how exhaustion was handled).
- **AUD-10 [1a]** The station's backups and restorations form a chain of custody recorded in the trail.

### 4.14 Users and access (USR)

- **USR-01 [1a]** Whoever acts on the station is a registered user authenticated by a tool-specific password. Registration does not depend on the operating system user or another service.
- **USR-02 [1a]** A user may hold several roles. Every act uses one active role among them; the trail records user and active role.
- **USR-03 [1a]** Only engineering administers users. Users are never deleted, only deactivated; the station always has an active engineering user; every registration change goes to an append-only history.
- **USR-04 [1a]** A session ends after 30 minutes without use. A password never appears on screen, output, trail, history or log.
- **USR-05 [1c]** A customer in the conversational channel is a channel identity authenticated by the channel, not a station user. Customer acts are recorded with that identity.

### 4.15 Domains (DEP)

- **DEP-01 [1a]** Every AOP, skill, secret and execution belongs to a domain. The domain owns its catalog items, and the platform owns the common catalog. Ownership and the shared mark are stored from the first phase.
- **DEP-02 [2]** Roles are granted to users per domain. A user may hold roles in multiple domains. Each domain-scoped act uses an active domain and a role granted in that domain, and the trail records both.
- **DEP-03 [2]** An operator may start an AOP only with the operator role in its owning domain. That domain owns the execution, including calls to AOPs owned by other domains.
- **DEP-04 [2]** An AOP or catalog item of another domain is used only if marked shared in the version used. Unsharing applies to later versions. Data exchanged through a shared contract remains subject to its access and data-class controls.
- **DEP-05 [2]** The domain responsible for the execution handles questions, local adjustments and instance extensions inside a borrowed AOP.
- **DEP-06 [2]** A proposal originating in an AOP goes to the domain that owns that AOP for review. The proposer is notified of the decision and of the version that implements it.
- **DEP-07 [2]** Only the architect of the owning domain publishes an AOP and decides whether it is shared.
- **DEP-08 [2]** Domain-scoped access to executions, trail and evidence is limited to the active domain and role. Audit sees all domains. In a proposal, the AOP owner sees only the evidence linked to that proposal.
- **DEP-09 [2]** Vocabulary is stored in one folder per domain plus a common folder. Each folder states its owner and publisher. For data shared across domains, the contract identifies the authoritative source where applicable and defines the data the consumer receives. The source retains authority over the data it publishes.
- **DEP-10 [2]** Secrets and browser profiles belong to a domain. Platform engineering manages the common catalog, models, users and platform. Domain engineering manages its integrations, scripts, skills and secrets.
- **DEP-11 [2]** Indicators are per domain. A shared AOP shows its use by each calling domain.

### 4.16 Platform (PLT)

- **PLT-01 [4]** One installation per company, on the company's server or cloud account, with the applications the AOPs use. Data, models and secrets stay in an environment the company controls.
- **PLT-02 [4]** A control center keeps the state (base, trail, proposals, users, domains), serves the cockpit and the API, receives triggers, keeps the work queue, the access policy and the secrets. Execution stations pull work and run the executor and adapters close to the systems they contact.
- **PLT-03 [4]** An AOP can start from an external entry (API, form, e-mail) and deliver its result to another process, person or team according to its contract and with receipt confirmation.
- **PLT-04 [4]** A station receives a secret for one attempt, only if the AOP has a mandate for the resource; the request is recorded.
- **PLT-05 [4]** Models are also reached through further command-line agents (Claude Code, Devin CLI) and the company's cloud providers, with the same data-class checks.
- **PLT-06 [4]** Login uses the company's identity provider.

## 5. Governance roles

| Role | Responsibility |
|---|---|
| Operator | Conducts executions, analyzes evidence, guides the agent and authorizes one-off treatments within their authority, with the manager when required. |
| Manager | Authorizes or guides exceptions and ensures adherence to the process and policies. |
| Process architect | Owns the domain's AOPs and vocabulary; reviews proposals, generalizes treatments, identifies sub-AOPs, evaluates dependencies and publishes. |
| Engineering (technical owner) | Owns integrations, skills, scripts and secrets of the domain; reviews and approves code, API, integration and contract changes, including tests and deployment. Platform engineering owns the common catalog, models, users and the platform. |
| Policy owner | Approves changes to business, risk, accounting, compliance and other control criteria, to limits and guardrails, and to approved answers. |
| Conversational channel owner | Validates interaction strategies, conversation policies, metrics and channel controls. |
| Attendant | Answers customers in the conversational channel when the harness hands off, within the channel's authority. |
| Audit | Reads every execution, its trail, revisions and evidence, and replays it. |
| AI agent | Interprets, assesses, investigates, plans and proposes changes; produces evidence and test candidates. Never grants permissions or approves anything. |

Roles are conceptual, not an org chart. The precise authorizations are in [specs/governance.md](specs/governance.md).

## 6. Value and evaluation

The impact is observed in each execution's result and in the accumulated effect of learning. The system compares AOPs with manual operation and existing automation under equivalent conditions and never confuses a hypothesis of gain with a realized benefit.

| Metric | Meaning |
|---|---|
| Published-procedure coverage | Share of eligible executions that follow known, authorized paths without an exceptional extension. |
| Unknown-gap frequency | Occurrences without a published treatment per execution volume. |
| Recurrence of investigated gaps | How well the platform avoids rediscovering problems after an improvement is published. |
| Exception handling time | From detection to resolution or escalation, including human time and waits. |
| Learning incorporation time | From occurrence to proposal, and from proposal to homologated publication. |
| Reach of an improvement | Consuming AOPs, eligible executions and areas benefited by a shared artifact. |
| Reuse | Use of shared sub-AOPs and skills versus duplicated procedures or components. |
| Operational quality | Success, check precision, rework, control violations, errors and regressions. |
| Proposal acceptance | Approved, rejected or reworked proposals, by type. |
| Human interventions | Count, reason and duration, separating mandatory approvals from gap interventions. |
| Cost per execution | Manual work, model calls, queries, computation and maintenance. |
| Adoption | Executions per supervision mode, progression of supervision, cockpit use. |
| Conversational quality | Task success, turns, abandonment, ambiguity resolution, reference errors, improper confirmations, unanswered-question rate and time to an approved answer. |
| Conversational responsiveness [conversation] | Time to stop an interrupted presentation, time to the first useful acknowledgement, and the longest gap without an update during a long task. Measure by channel. |

As paths consolidate, published coverage grows and the need for new investigation falls. Some steps stay semantic by nature; not every AOP becomes fully deterministic and not every execution produces a useful improvement.

### 6.1 Demonstration protocol

- Freeze the initial version and reference artifacts; show that the unexpected scenario is not already solved. Never remove existing controls to manufacture an exception.
- Provide generic capabilities and authorized sources without giving the agent the specific solution. Document what was accessible before the execution.
- Compare with the reference RPA or procedure under the same inputs and rules, including its OCR, integration, error-handling and reuse capabilities.
- Use synthetic, masked or expressly authorized data in isolated environments; never execute real transactions in a demo.
- Record hypothesis, proposal, approvals, results and changed artifacts; test the published version in a new instance with positive, negative and regression cases.
- Measure the first resolution and the recurrence; verify reuse in another consumer, not just promise it.
- Show a rejected proposal or a blocked action, proving that autonomy limits hold.

## 7. Demonstrations

The learning demonstrations show what the initial version knows, how the agent investigates a gap, how a human authorizes a resolution, and how a later execution uses the published improvement. The initial AOP and instructions leave the demonstrated gap open. The conversational evolution scenarios exercise interaction and execution contracts, with negative cases for invalid targets, interrupted consent, insufficient evidence and recovery.

| Scenario | Proves | Status |
|---|---|---|
| **Business-customer onboarding with an alphanumeric CNPJ** (Cadastros → Transacional) | A gap found in one area is solved once in a shared skill and sub-AOP, and another area reuses the fix. | Flagship, scripted |
| Request hidden in the free-text notes of an onboarding request | Interpret, Assess and Plan on an unanticipated request, with an injection attempt refused. | Optional beat of the flagship, scripted |
| **Pix with a balance check, the night limit and an unanswered question** | Conversational harness: portability, composition, contextual dialogue, state control; learning from the conversation in two moments. | Scripted |
| **Composed dialogue in text and voice** | Task disambiguation, correction and return to focus, interrupted confirmation, fee disclosure and progress during a long expense query. | Planned [conversation] |
| **Recurring-charge investigation** | A customer and the bank reconstruct what happened using transaction history, authorized sources and the customer's recollection. | Planned [conversation] |
| Divergence in a working-capital trade ticket | Hypothesis formation and dynamic composition of skills; investigation without financial change. | Described |
| HR reconciliation alternatives | Learning a reconciliation method. | Described |
| Agentic AutoResearch | Learning applied to the research method of model development. | Described; needs long jobs [4] |

The scenarios, their AOPs and the executable script are in [demos/](demos/demos.md). The narrative for executives has three acts: **the map was incomplete → the organization resolved it and updated its knowledge → another operator or process already knows the way.** The presentation never hides where humans took part; the value is accelerating and institutionalizing learning, not pretending to unrestricted autonomy.

> **Summary:** AOPs are the executable, evolving map of procedures; the harnesses are the navigation and interaction mechanisms; agency discovers paths the map does not know yet; governance authorizes their use and publication; learning turns local discoveries into reusable institutional capability.
