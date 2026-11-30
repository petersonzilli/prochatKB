# Glossary

The single vocabulary of the project. Documents, code, tests and application messages use these terms with these meanings. A new term enters here before it appears anywhere else.

**Naming rule.** Documentation is in English. AOPs are written in Structured Portuguese, catalogs use Portuguese keys, CLI commands and options are Portuguese without accents, and messages to users are Portuguese. In code, technical concepts are English (`blueprint`, `executor`, `registry`, `checkpoint`) and domain terms are Portuguese without accents (`alcada`, `proposta`, `evidencia`). The last column fixes the name used in AOPs, catalogs, CLI or code.

## Procedures and formalism

| Term | Definition | Name |
|---|---|---|
| **SOP** | A procedure written to guide a person's work. | — |
| **AOP** | Agentic Operational Procedure: a procedure written for execution by the system, with identity, version, contract, body, scope and limits. | `Aop`, `.aop` |
| **FAOP** | The formalism that treats each AOP as a typed function over scoped state, with normal forms, an algebra and a signature (arXiv 2610.22061v2). | — |
| **Identifier** | Unique name of an AOP: `dominio.subdominio/nome.vN`. | `aop_id` |
| **Version** | A published, immutable state of an AOP. | `version`, `versao` |
| **Pinned call** | A call to an exact version: `chamar x/y.v2`. | `.vN` |
| **Compatible call** | A call that resolves, at instance start, to the latest version homologated as compatible for the caller: `chamar x/y.v2+`. | `.vN+` |
| **Effective version** | The version a compatible call resolved to in one instance, recorded in the trail. | `resolved_version` |
| **Contract** | What an AOP reads from its caller (inputs), always returns (outputs), returns on some paths (optional outputs) and how it can end (outcomes). | `entradas`, `saidas`, `saidas_condicionais`, `desfechos` |
| **Outcome** | The final state of a call. `concluido` is success and implicit; other outcomes are declared with a class: `recusa` (business refusal) or `encaminhado` (handed off). | `desfecho` |
| **Step** | A unit of the body: action, condition, choice, loop, foreach, interrupt, confirmation, checkpoint, call, return, end, or an agentic node. | `Step` |
| **Leaf** | A step with no inner steps. Each leaf has at most one effect (FNF-1). | — |
| **Action** | A leaf that does one unit of work: an integration, a function, a retrieval or an assignment. | `executar`, `calcular`, `buscar` |
| **Agentic node** | A leaf that uses a model for interpretation, assessment, planning or diagnosis. | `interpretar`, `avaliar`, `planejar`, `diagnosticar` |
| **Effect** | The kind of contact a leaf has with the world, from a finite signature: `none`, `api`, `browser`, `desktop`, `file`, `model`, `retrieve`, `interpret`, `assess`, `plan`, `diagnose`. | `effect` |
| **Step class** | One word for what a step does, used to navigate and filter: `api`, `navegador`, `arquivo`, `modelo`, `busca`, `agente`, `calculo`, `pergunta`, `confirmacao`, `chamada`, `decisao`, `laco`, `controle`. | `step_class` |
| **Choice** | Instruction that follows a path by the value of an expression, with a mandatory `outro` case for what has no rule yet. | `escolher conforme` |
| **Interrupt** | A step that pauses the call and asks a role or the requester for typed fields. | `solicitar a` |
| **Requester** | Whoever started the instance, in its channel: the operator in the process harness, the customer in a conversation. | `solicitante` |
| **Confirmation** | A step that shows critical parameters to the requester and waits for an explicit typed confirmation before an irreversible effect. | `confirmar com solicitante` |
| **Quote** | A typed offer tied to a specific operation, with its price and expiry from the service that will perform the operation. | `CotacaoPix`, `valida_ate` |
| **Material terms** | The values that define the effect the requester authorizes. A Pix confirmation includes the amount, destination, source account and any applicable fee and total debit. | `mostrar` |
| **Scope** | The resources an AOP may use and the guardrails that apply to it. | `Scope` |
| **Signature** | Compiler summary `(k, E, λ)`: highest normal form, certified extensions, AI level. | `Signature` |
| **Normal form (FNF-1 to FNF-4)** | Decomposed, typed, factored, scoped. | `fnf` |
| **Extension** | Additional certified guarantee: `+O` optimized, `+B` bounded, `+C` contracted, `+T` transactional, `+R` reachable. | `extensions` |
| **AI level (λ)** | 0 no model; 1 model as tool; 2 selection of published AOPs; 3L generated read-only body; 3E generated body with effects. | `ai_level` |
| **Maturity card** | Registry view of the signatures of all AOPs. | `cartao de maturidade` |

## Knowledge base and catalogs

| Term | Definition | Name |
|---|---|---|
| **Procedural knowledge base** | The published AOPs and the catalogs they use. | `base` |
| **Catalog** | A controlled, versioned list of definitions that AOPs reference. | `catalogos/` |
| **Vocabulary** | The catalog of types and fields. | `campos.yaml` |
| **Field** | A datum with name, type, meaning, origin, data class and optional validity. | `Field`, `campo` |
| **Data class** | Sensitivity of a field (`publico`, `interno`, `confidencial`, `pessoal`, `sigilo_bancario`). It decides which models and integrations may receive it. | `classe` |
| **Validity** | How long an observed value stays current for reading. | `validade` |
| **Integration** | A capability registered by engineering that an action invokes, with contract, channel, effect, access and resource. | `Integration`, `integracoes.yaml` |
| **Channel (of an integration)** | How an integration is reached: `gateway`, `navegador`, `modelo`, `local`, `skill`, `conhecimento`. | `via` |
| **Resource** | An external dependency an integration uses: a system, a site, a model, a file, a knowledge source. | `Resource`, `recursos.yaml` |
| **Function** | A pure local calculation of the platform, versioned in its code. | `funcao`, `calcular` |
| **Skill** | Domain code with a contract, owned by the domain's engineering, versioned in the skills repository and run in isolation. | `skill` |
| **Change request** | A proposed change to a skill: patch, tests and evidence, approved by the technical owner. | `pedido de mudanca` |
| **Guardrail** | A named restriction declared in an AOP's scope, with an optional verifier. | `Guardrail`, `guardrails.yaml` |
| **Knowledge source** | A searchable or readable source with classification, authority and allowed channels. | `fontes.yaml` |
| **Approved answer** | A versioned, owner-approved text that answers a customer question, with sources, validity, channels, whether it may be reworded and its mandatory passages. | `respostas/` |
| **Conversation policy** | Versioned templates and strategies for asking, disambiguating, confirming and rendering in a channel. | `politicas_conversa/` |
| **Model resource** | A model the platform may call: the command-line agent that answers, an optional model and the accepted data classes. | `modelos.yaml` |
| **Navigation script** | The part of a browser integration that says how to perform a business action on a site. | `roteiros/` |
| **Secret** | The credential the station uses to enter a site. Never in Git, trail or evidence; catalogs cite it by name. | `segredos.yaml` |
| **Domain** | A business capability with accountable owners for its procedures and rules. Users receive roles in the domains where they are authorized to act. | `dominio`, `dominios.yaml` |
| **Subdomain** | A group of related work within a domain, such as Pix within Payments. | `subdominio` |
| **Data domain** | A grouping of related enterprise data with accountable stewardship and authoritative sources. An AOP can use data from several data domains through their contracts. | — |
| **Bounded context** | The boundary within which a particular business model and its vocabulary apply. Shared contracts define the meanings exchanged across such boundaries. | — |
| **Shared** | Mark that lets other domains call an AOP version or use a catalog item under its contract and applicable data controls. | `compartilhada` |
| **Common catalog** | The catalog part owned by the platform. | `comum` |

## Authoring and publication

| Term | Definition | Name |
|---|---|---|
| **Structured Portuguese** | The editable form of an AOP: a fixed grammar with one canonical form. | `aop_text` |
| **Canonical form** | The single formatting the application writes; line numbers in errors, trail and replay refer to it. | — |
| **Draft** | An unpublished AOP in Structured Portuguese. | `rascunho` |
| **Blueprint** | The compiled plan the executor follows; the only AOP artifact in Git. | `Blueprint` |
| **Candidate** | A compiled, unpublished blueprint. | `candidato` |
| **Source line** | The canonical line a blueprint step came from. | `line` |
| **Publication** | The architect's act that makes a candidate the version in force, with a commit. | `publicar` |
| **Registry** | Index of versions, commits, dependencies, compatibility resolutions and proposals. | `registry` |
| **Homologation** | The check that a new callee version compiles and passes the regression tests of a compatible caller. | `homologacao` |
| **Distinct pair** | A pair of copies the architect declared intentionally different (FNF-3). | `distinto` |

## Execution

| Term | Definition | Name |
|---|---|---|
| **Execution (run)** | One run of a published AOP from trigger to outcome. | `Run`, `E-0001` |
| **Call** | An AOP invocation inside an execution, with its own state. The initial AOP is the root call. | `Call`, `C-01` |
| **Case** | The unit of work a person recognizes and follows; each execution handles one case. | `caso` |
| **Item** | An element of a list processed by its own call in a foreach. | `item` |
| **Executor** | The component that follows the blueprint, validates contracts, applies scope and limits and records the trail. | `executor` |
| **Gateway** | The local HTTP service that mediates API and file integrations. | `gateway` |
| **Browser adapter** | The adapter that runs browser actions in layers: script, agent, operator. | `cua` |
| **Attempt** | One try of an external action, with a timeout. | `attempt` |
| **Observation** | The recorded result of a contact with the world. | `observation` |
| **Evidence** | Preserved data that supports a result or decision. | `Evidencia` |
| **Value metadata** | Origin, observation time, validity and partial mark carried by every value in a call's state. | `ValueMeta` |
| **Value state** | Resolved, missing, invalid, ambiguous or stale. Only resolved values are read by steps. | `estado do valor` |
| **Partial** | Mark on a value derived from an interrupted collection. | `parcial` |
| **Checkpoint** | A point where the full call state is recorded; a channel may report it as a milestone. | `checkpoint` |
| **Resume** | Continue the same execution from the saved point after a pause or a restart. | `retomar` |
| **Conduction** | The exclusive right to advance an execution; one command at a time. | `conducao` |
| **Data mode** | `ao_vivo` (simulated bank services and CNPJota) or `controlado` (fixtures, failure switches, deterministic model). | `modo` |
| **Supervision mode** | Preset of the per-step gate policy: `passo_a_passo`, `supervisionado`, `excecao`, `autonomo`. | `supervisao` |
| **Gate** | A recorded stop before a step, opened by the supervision policy, released by an authorized person. | `avancar` |
| **Follow mode** | Read-only step navigation over a run or replay; records nothing. | `--acompanhar` |

## Agency

| Term | Definition | Name |
|---|---|---|
| **Declared agency** | An agentic node written in the AOP because the work needs it. | — |
| **Emergent agency** | The executor's mechanism that calls the agent when the AOP does not know how to proceed. | — |
| **Failure classification** | Deterministic sorting of a failure into missing input, transient, control violation, insufficient permission, unexpected result or genuine gap. | `classificacao` |
| **Gap** | An unexpected result or a genuine gap: the published procedure has no treatment. | `lacuna` |
| **Diagnosis** | Hypotheses, evidence and the identified gap produced by Diagnose. | `diagnostico` |
| **Investigation** | Diagnose's bounded read-only loop; recorded as an ephemeral AOP. | `investigacao`, `inst/E-0007/diag-1` |
| **Knowledge boundary** | The perimeter of sources and tools the agent may discover and use, in tiers A (instance context), B (authorized corporate search), C (controlled active investigation). | `fronteira` |
| **Investigation budget** | Limits of time, cost, steps, depth and data volume for Diagnose. | `orcamento` |
| **Plan** | A generated AOP body composed of authorized capabilities, compiled before authorization. | `plano` |
| **Scope ceiling** | The maximum set of capabilities a plan may use in an instance. | `teto de escopo` |
| **One-off authorization** | Recorded approval by authority level for one plan in one instance, with scope, identity, agreement evidence and validity. | `autorizacao pontual` |
| **Instance extension** | An authorized plan registered as an ephemeral AOP and spliced into one call at the gap. | `extensao`, `inst/E-0007/ext-1` |
| **Ephemeral AOP** | An AOP that exists only in one instance's namespace; it can be promoted to the library by learning. | `inst/<run>/...` |

## Interventions

| Term | Definition | Name |
|---|---|---|
| **Intervention** | Any recorded human act in an execution. | `Intervention` |
| **Case decision** | An answer to an interrupt foreseen by the AOP; valid for that case. | `decisao` |
| **Local adjustment** | A change to the instruction of a pending adjustable model step, for that call only. | `ajuste_local` |
| **Effective revision** | The text and blueprint actually used at a step: `publicada`, `ajuste_local`, `extensao` or `candidata`. | `Revision` |
| **Assistance** | The browser adapter's request for a person in the browser window. | `assistencia` |
| **Authority level (alçada)** | What a role may decide or change in an AOP. `a, b` means any of; `a + b` means all, by distinct users. | `alcada` |

## Conversation

| Term | Definition | Name |
|---|---|---|
| **Conversation** | A dialogue between a customer identity and the conversational harness, with its instances. | `CV-0001` |
| **Turn** | One message of the customer or of the harness. | `turno` |
| **Dialogue act** | The classification of a turn: answer to the pending question, new intent, correction, cancellation, confirmation, information request, status request, repetition request, small talk. | `ato` |
| **Candidate AOPs** | The published AOPs most likely for a customer message, retrieved by the harness from their names and descriptions and sent to the router. | `aops_candidatas` |
| **Router** | The AOP that maps a turn to an ordered sequence of typed commands, choosing among the candidate AOPs retrieved for the message. | `atendimento.roteamento/rotear` |
| **Agenda and focus** | The conversation's set of instances; the focus stack decides which one resumes (last in, first out by default). | `agenda` |
| **Context store** | Typed outputs of completed instances, with origin, time and validity, that later turns may reference. | `contexto` |
| **Derivation** | Typed operation over a context entry (fraction, percentage, sum, difference) produced by Interpret and computed deterministically. | `derivacao` |
| **Bounded rewording** | Rephrasing an approved answer, a result, an error or a social message to fit the conversation, keeping the meaning, exact facts, slots and mandatory passages; checked before delivery, or the source goes out as written. | `parafrase` |
| **Long task** | A task the channel policy names in `progresso`: acknowledged at once, conducted in the background while the conversation stays open, with its milestones reported from recorded checkpoints. | `progresso` |
| **Milestone** | A checkpoint a channel policy reports to the customer, recorded with the event that supports it. | `marcos`, `progress_reported` |
| **Safe point** | The moment before a running run's next step, where an abandonment stops it. | `ponto_seguro` |
| **Goal recovery** | The harness offering published alternatives when an AOP ends without achieving the customer's goal. | `recuperacao de objetivo` |
| **Attendant handoff** | Passing a question or a conversation to a human attendant. | `atendimento humano` |
| **Channel publication** | The set of AOPs and answers a channel may use. | `canais` |
| **Dialogue command [1d]** | A typed operation proposed for a turn and validated by the harness against an execution, pending item or eligible AOP. A turn can propose several ordered commands. | — |
| **Task clarification [1d]** | The harness asking which task the customer means when several eligible AOPs fit a new intent, keeping the values given until the choice. | `esclarecimento` |
| **Channel adapter [1d]** | Converts channel input into text and reports what the channel presented. A voice adapter transcribes speech and synthesizes responses. | — |
| **Presentation [1d]** | One delivery of a response to the customer, tracked separately from its generation. A confirmation refers to a complete presentation of its material terms. | — |
| **Admission [1d]** | Recording a run with its contract, actor, versions and inputs before any step is conducted. Recoverable by conversation, turn and command, so a repeated command never admits a second run. | `admitida` |
| **Delivery receipt [1d]** | A channel's record of a completed presentation or its last known boundary when interrupted. | `presentation_delivered`, `presentation_interrupted` |
| **Finding [1d]** | An observed transaction, a versioned document passage or a customer's testimony with its own origin and reference. | `Achado` |
| **Pending item [1d]** | An open interrupt, confirmation or input request, identified by run, call, step, iteration and the event that opened it. Acts target it exactly. | — |
| **Material terms [1d]** | The values that determine what a requester authorizes (amount, recipient, source account, fee, total). Consent refers to their complete, current presentation. | `mostrar` |
| **Quote [1d]** | An operation-specific statement of material terms from the authoritative integration, with a validity; the write checks it before the effect. | — |
| **Retrieval-augmented generation (RAG) [1d]** | An AOP retrieves authorized evidence and makes it available to a model for a declared task, such as drafting an answer or assessing a hypothesis. | `buscar` and a separate model step |

## Learning

| Term | Definition | Name |
|---|---|---|
| **Proposal** | A change request to one or more artifacts, linked to the evidence that motivated it. | `Proposta`, `P-0001` |
| **Evolution candidate** | A generalized proposal without normative force. | `candidato de evolucao` |
| **Change set** | The structured diffs a proposal applies, one per artifact, each with its owner. | `mudancas` |
| **Applicability** | The typed condition stating where a treatment applies and where it does not. | `aplicabilidade` |
| **Curation** | Registering, grouping and evaluating proposals. | `curadoria` |
| **Learning domain** | Procedural (AOPs, rules, contracts, code, integrations, tests, answers) or conversational (policies of interaction). | `dominio de aprendizado` |
| **Counterfactual replay** | Running a candidate over the recorded observations of past executions. | `replay contrafactual` |

## Governance and users

| Term | Definition | Name |
|---|---|---|
| **Role** | `operador`, `gerente`, `arquiteto`, `engenharia`, `politica`, `canal`, `atendente`, `auditoria`. | `papel` |
| **Active role** | The role, among the user's, used in one act; recorded with the user. | `papel ativo` |
| **User** | A person registered on the station with a tool password and roles; deactivated, never deleted. | `User` |
| **Session** | The period in which a user acts; ends after 30 minutes without use. | `Session` |
| **Technical owner** | The engineering role of the domain that owns an integration, skill or script. | — |
| **Policy owner** | The `politica` role of the domain that owns a rule, limit, guardrail or approved answer. | — |
| **Customer identity** | A customer authenticated by the channel; not a station user. | `cliente` |

## Trail, audit and station

| Term | Definition | Name |
|---|---|---|
| **Trail** | The append-only record of everything that happened. | `trail`, `trilha.sqlite` |
| **Event** | One trail entry. | `Event` |
| **Replay** | Reapplying an execution's logic over recorded observations and human acts, step by step, without contacting the world. | `replay` |
| **Divergence** | A replayed step whose recomputed result differs from the recorded one. | `diverge` |
| **Station** | The installation on one machine: base, trail, evidence, drafts, users, browser profile, secrets. | `estacao`, `AOPKB_HOME` |
| **Chain of custody** | Backups and restorations of the station, recorded in the trail. | `custody` |
| **Simulated bank** | The separate package that simulates the bank systems used by demos and tests. | `simbanco` |
| **CNPJota** | The separate local site that serves Receita Federal's open CNPJ data plus a synthetic complement. | `cnpjota` |
| **Snapshot** | A monthly publication of Receita Federal's CNPJ open data. | `retrato` |
| **Control center** | Platform part that keeps state, policy, secrets and the work queue. | `[4]` |
| **Execution station** | Platform process that pulls work and runs executor and adapters. | `[4]` |
