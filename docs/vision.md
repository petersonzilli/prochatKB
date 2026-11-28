# Vision

Why the system exists, for whom, and how it is used. The guarantees are in [intent.md](intent.md); the terms in [glossary.md](glossary.md); the build order in [roadmap.md](roadmap.md).

## The problem

In a bank, procedures live in SOP documents, in systems and in the heads of the people who run them. The SOP describes the operation; people use their own knowledge to resolve ambiguity, complete information and handle exceptions. That knowledge rarely returns to the procedure. Each exception is solved again by whoever is on duty, and a shared sub-procedure (validate a customer, validate a CNPJ, reconcile a classification) is described again in every SOP that needs it.

Automation helps on the known path. RPA runs programmed paths well, can read documents and call models, and can share components. When reality leaves the known path, the automation stops or does the wrong thing, and its evolution depends on a maintenance cycle that the operation does not feed directly.

## What we build

A platform that puts the bank's **procedural knowledge base** to work: the approved procedures of each business domain, the data they use, the integrations they may call, the rules they follow, and the answers they may give.

- **Executable procedures.** A procedure is an AOP: a typed, versioned, composable and auditable program written in Structured Portuguese that the procedure's owner can read and maintain.
- **Deterministic by default, agentic when needed.** The executor follows the published plan. Models interpret, assess, plan and diagnose only where the work needs it, and never hold authority.
- **Learning from operation.** When a procedure meets a situation it does not know, the agent investigates and proposes a path; people authorize it for that case; the experience becomes a proposal; owners review, test and publish; every procedure that shares the improved piece benefits.
- **Two ways to run the same procedure.** The process harness runs back-office work for operators. The conversational harness runs the same AOPs in a dialogue with customers.
- **Organized by business domain.** Each domain has accountable owners for its AOPs, vocabulary, integrations and skills. Teams can work across domains, and users receive roles in each domain where they are authorized to act.

An **SOP** describes how a person works. An **AOP** describes that work for execution by the system. Every domain uses the same executor with the procedures, vocabulary and integrations it needs.

## The central idea: an incomplete map that improves with use

Think of a navigation app in a region where the map is still incomplete. The published AOP is the map with its known roads. The harness is the navigator. Each operator drives the map and may find a missing road, a change or an inefficient route. The agent helps investigate and draws a candidate route; the operator and the manager authorize it for that trip when allowed. The route actually taken is recorded. The procedure's owners decide whether the discovery updates the official map.

When the new version is published, other operators and other procedures that share that road already know it. Unlike a collaborative map, publication in a bank depends on formal governance, evidence and tests.

Two things never happen by themselves: an execution never changes an AOP, and the system never publishes.

## How it differs from traditional automation

| Dimension | RPA / traditional automation | AOP platform |
|---|---|---|
| Known execution | Runs programmed paths | Runs formalized paths, predominantly deterministic |
| Interpretation | May use OCR, ML, LLMs and rules | Semantic interpretation bound to contracts and operational objectives |
| Unforeseen situation | Generic exception or intervention; evolution depends on how the automation was built | Gap detection, investigation and a proposed new path as native capabilities |
| Exceptional resolution | The operator resolves, or the automation is modified | The operator conducts and authorizes, within authority, an auditable candidate plan |
| Evolution | A maintenance process, possibly well structured | Capture, generalization, review, test and publication fed by the executions themselves |
| Reuse | Libraries, modules, reusable flows | Shared sub-AOPs and skills with impact analysis and governed propagation of learning |
| Interaction | Channel-specific interfaces | The same operational semantics serve process and conversational harnesses |

The comparison is with the RPA the bank actually has, not a caricature. The differentiator is the capability to discover paths that were not specified, resolve them with authorization, capture the experience and turn the discovery into governed evolution of executable knowledge.

## An AOP is a segment of a process

A bank process is rarely automated at once. The usual case is automating the repetitive middle while the beginning and end may involve manual work, another team, an e-mail or a form. The platform treats an AOP as a segment of a larger process with two well-defined ends:

- **Entry.** What starts the segment and what it receives, always through the AOP's contract: an operator on the command line or the cockpit, a customer in a conversation, and later an API call, a form or an incoming e-mail.
- **Delivery.** The segment declares what it returns to another process, person or team, with receipt confirmation. Handing a case to the existing manual process is the first delivery.

In the middle, people remain present: they answer questions, act in a browser window, authorize an exception. Some answer in minutes, others in hours or days.

## The two harnesses

**Process harness.** Runs back-office procedures from operator commands, files, spreadsheets and, later, APIs and messages. It shows state, steps done, evidence, next steps, exceptions, proposed treatments and pending authorizations. It offers four supervision presets: step-by-step, supervised, exception-driven and autonomous. Step-by-step is available from the first execution so that operators understand and trust what the system does.

**Conversational harness.** Runs the same AOPs in a dialogue. The customer never needs to know an AOP's name or fill a rigid form. The harness understands the intent, picks the eligible procedure, reuses inputs already given, asks naturally for what is missing, suspends one procedure to run another and resumes it, resolves references such as "half" or "the first account", and confirms critical parameters before acting. When a procedure ends without achieving the customer's goal, the harness explains and offers published alternatives. When the customer asks something the bank has no approved answer for, the system does not invent one: an attendant answers with a sourced draft, and the reviewed answer becomes knowledge for every channel.

A procedure's definition and controls do not change between harnesses. A balance AOP returns the same result with the same controls whether its account identifier comes from an API, an operator or a conversation.

In the planned [conversational evolution](roadmap.md#phase-1d--conversational-evolution), a customer can interrupt a spoken or written response, correct a detail and continue from the part already presented. Voice adapters transcribe speech and synthesize the harness's text. The customer can also ask for status while a longer procedure runs. The harness acknowledges the understood request promptly and reports meaningful progress from the execution.

A dialogue can help the customer discover what they need. For a recurring charge, an AOP can retrieve the transaction history, consult authorized documents and ask about an evidence-backed possibility. The conversation preserves the transaction facts, documentary evidence and the customer's recollection so the customer can decide how to proceed.

## Business domains

A domain represents a business capability with accountable owners for its procedures and rules. Subdomains group related work within that capability. A domain can span teams, and a team can work in several domains. The bank grants people roles in each domain where they are authorized to act.

| Domain | Goal | Typical processes |
|---|---|---|
| **Cadastros** | Correct, verified customer records with evidence from every consulted source. | Onboarding and maintenance of business customers, CNPJ validation, partner and beneficial-owner checks, restrictive-list screening. |
| **Transacional** | Correct, controlled operations. | Checking trade tickets against operation records, client validation, divergence investigation. |
| **Pagamentos** | Reliable payment execution in every channel. | Sending and scheduling Pix transfers. |
| **Contas** | Reliable account information and controls. | Balance inquiries and account limit adjustments. |
| **Atendimento** | Customers served in their channel, with correct and approved information. | Conversational journeys, answering questions, handing off to attendants. |
| **Gestão e Controle, RH, Data & AI** | Reconciliations, people processes and model development as procedures. | Reconciliations, HR consistency checks, agentic research loops. |

### Reuse and data ownership across domains

The value of one base per bank lies in reuse. Validating a business customer is Cadastros' work, but Transacional needs it to check a trade ticket. Instead of each writing its own version, Cadastros marks the sub-AOP as **shared** and others call it.

- Sharing gives other domains a stable contract for inputs, outputs and behavior. The data exchanged is subject to its own access and data-class controls.
- A caller chooses how it adopts new versions: pinned to a version, or following compatible versions that the owner homologates against the caller's own tests.
- The domain running the execution answers questions inside a borrowed AOP. The domain that owns the borrowed AOP reviews proposed changes to it.
- Shared contracts give fields and types an agreed meaning at the boundary. Domains can model concepts separately when their business rules differ. Cadastros can verify a company record, for example, while Transacional applies the rules specific to a credit operation.

The bank's data domains help identify authoritative sources and stewards. A procedure can consume data from several data domains, and a data domain can serve several business capabilities. In the Pix demo, Pagamentos owns the transfer procedure, Contas supplies the available balance through an integration, and Atendimento routes the conversation. Contas remains responsible for the balance data it supplies, including when Pagamentos uses it. See the [catalog contract](specs/catalogs.md#2-vocabulary-camposyaml) for field provenance and classification.

## Who uses it and how

| Role | How they work |
|---|---|
| **Operator** | Runs and follows cases in the active domain; answers questions; acts in the browser window when a site needs a person; reviews the agent's diagnosis and plan, steers it in natural language and authorizes one-off treatments within authority; opens proposals. |
| **Manager** | Agrees and co-authorizes exceptional treatments that the AOP reserves for two people. |
| **Process architect** | Owns the domain's AOPs and vocabulary; writes, tests and publishes versions; curates proposals; decides what is shared. |
| **Engineering** | Brings systems into the platform as integrations; owns scripts, skills and secrets; approves code and contract changes. |
| **Policy owner** | Approves changes to rules, limits, guardrails and approved answers. |
| **Conversational channel owner** | Owns conversation policies and channel metrics. |
| **Attendant** | Takes over conversations the harness hands off, such as questions without an approved answer. |
| **Audit** | Opens any execution, follows it step by step on the Structured Portuguese lines, and replays it without contacting any system. |

### Authoring and publication

The architect starts from a natural-language description, staged instructions or an existing SOP. An assistant consults the catalogs and asks when conditions, data or exception paths are missing. The result is a draft in Structured Portuguese that the architect reads, edits, compiles, compares, tests and publishes. Structured Portuguese is not free Portuguese: it has a small fixed set of instructions and one way to write each thing, so that the compiler reads it without interpretation. The compiled **blueprint** is what the executor follows and what Git stores; the text is regenerated from it, and every executed step points back to its line.

### Execution, exception and curation

The operator picks a procedure and gives the inputs, or lets a batch or a conversation provide them. They see the version in use, the current step and its line, results and pending items. When the procedure does not know how to continue, the system classifies the problem. Missing data becomes a question; a transient failure is retried within limits; a control violation is blocked; a genuine gap goes to the agent, which investigates with read-only means and proposes a plan already checked by the compiler. The operator reviews it, asks for changes, agrees with the manager and authorizes it for that case. The extension runs and is recorded apart from the official version. From that case, a proposal is generated with the treatment, its conditions, tests and evidence; owners review and publish.

### Audit

The auditor opens an execution and moves step by step along the Structured Portuguese lines. They see the plan followed, the data used, the human decisions, the agent's investigation and plans, the authorizations and the evidence. Replay uses only what was recorded.

## The product cycle

```text
┌──────── DESIGN TIME ───────────────────────────────────────────────────────────────────┐
│  [Studio] ──▶ [Structured Portuguese] ──▶ [Compiler] ──▶ [Blueprint] ──▶ [Registry]       │
│                                              ▲   ▲                                      │
│                              [Catalogs] ─────┘   └───── [Integrations, skills]          │
├──────── RUN TIME ──────────────────────────────────────────────────────────────────────┤
│  [Process harness] ─┐                                                                   │
│                     ├──▶ [Executor] ──▶ [Trail] ──▶ follow-up, audit, replay             │
│  [Conversational  ] ┘        │  ▲                                                       │
│   harness           gap ──▶ [Agency: Diagnose ▸ Plan ▸ compile ▸ authorize ▸ extension] │
├──────── LEARNING ──────────────────────────────────────────────────────────────────────┤
│  [Learning engine] ── candidates with diffs, tests, evidence ──▶ owners' review ──▶     │
│                       publication ──▶ every compatible consumer                         │
└────────────────────────────────────────────────────────────────────────────────────────┘
```

1. **Design time.** The architect writes and reviews the AOP; the compiler checks it against the catalogs, the integrations and the called blueprints, and emits the blueprint.
2. **Run time.** A trigger starts the published version. The executor follows deterministic rules and uses models only in declared nodes or when agency is triggered by a classified gap. People answer, authorize and act where the AOP or the policy requires.
3. **Learning.** Interventions, extensions and patterns found in traces become candidates linked to evidence. Each artifact's owner decides, tests and publishes. Earlier executions stay linked to the plan they followed.

## The same design in other settings

| Setting | How AOPs would be used |
|---|---|
| Bank · trade-ticket validation | Validates each economic group by its tickets in the batch, then applies product rules to each eligible ticket. |
| Bank · account opening | Checks documentation and identification, consults authorized systems, routes pending items and records the opening. |
| Legal · contract review | Locates clauses, compares with approved rules and presents divergences with evidence. |
| Insurance · claims investigation | Gathers authorized records, applies the planned checks and routes findings. |
| Health · prior authorization | Checks documentation, consults the request status and routes pending items. |

## Where the system starts

The first build is a station on one machine with a command-line interface for authoring, compilation, publication, both harnesses, agency, learning, audit and station operations. A script drives the initial demonstrations with those commands. Conversational evolution comes next, followed by domain governance, the HTML cockpit, process endpoints and the distributed platform. See the [roadmap](roadmap.md) for the build order.
