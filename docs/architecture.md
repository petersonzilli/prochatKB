# Architecture

How the system is built: context, processes, modules, dependency rules, ports, storage, stack and engineering practices. Requirements are in [intent.md](intent.md); contracts per module are in [specs/](specs/).

## 1. Context

```text
   people on the station                         outside the station process
 ┌──────────────────────────┐        ┌──────────────────────────────────────────────┐
 │ operator · manager        │        │ simbanco  (simulated bank services, HTTP)     │
 │ architect · engineering   │        │ cnpjota   (Receita CNPJ site, HTTP + browser) │
 │ policy · channel owner    │──CLI──▶│ model agent (Codex CLI and its service)       │
 │ attendant · audit         │        │ public sources (allow-listed, read-only)      │
 │ customer (chat channel)   │        └──────────────────────────────────────────────┘
 └──────────────────────────┘                         ▲
              │                                        │ gateway · browser · model · sandbox
              ▼                                        │
 ┌─────────────────────────────────────── station (AOPKB_HOME) ───────────────────────┐
 │ base (Git: AOPs, catalogs) · skills (Git) · trail · evidence · users · drafts       │
 └─────────────────────────────────────────────────────────────────────────────────────┘
```

A **station** runs on one machine and keeps its state in one folder. People use `aopkb` for procedural operations and for conversations in text or voice. The [roadmap](roadmap.md#phase-3--html-cockpit) covers the local HTML cockpit. The station uses the gateway for APIs and files, the browser adapter for sites, the model adapter for command-line agents, and the skill sandbox for domain code. The simulation runs the bank's systems in `simbanco` and the Receita Federal CNPJ site in `cnpjota`. Each simulator runs as a separate package and process.

Business domains on a station own their AOPs and catalog entries. AOP identifiers name the owning domain, and catalog folders identify the owner of each contract. Domains reuse capabilities through shared AOP versions and catalog contracts. These contracts specify the data exchanged and its provenance, including when the authoritative source is outside the station.

## 2. Processes

| Process | Started by | Role |
|---|---|---|
| `aopkb <command>` | A person | Runs one act and exits. A command that conducts an execution runs until the execution concludes, waits or fails. There is no resident executor. |
| `aopkb conversa` | An operator or a test script | Conducts one conversation while it is open. Input can come from the terminal, a turn file or the Mac voice adapter. |
| Gateway | The first command that needs it | Local HTTP service (`127.0.0.1`) that runs API and file integrations, checks scope and timeouts, and logs requests. |
| Chrome | The browser module | One process, persistent profile and local debugging port per integration domain. The gateway keeps its HTTP sessions separately. |
| Skill sandbox | The skills runner, per invocation | An isolated subprocess, without network or secrets, that runs one skill version with time and memory limits. |
| `simbanco servir` | The demo operator | Simulated bank services. |
| `cnpjota servir` | The demo operator | Receita CNPJ site. |
| `aopkb cockpit` [3] | A person | Local web server for the HTML cockpit. |

Only one command conducts an execution at a time, through a file lock that the operating system releases if the process dies. A second command on the same execution records its act (answer, authorization, gate release, window release) and the conducting command picks it up.

## 3. Modules

```text
                           cli (terminal)            cockpit (web, phase 3)
                                 └───────────┬───────────┘
            ┌──────────────────────────── station ─────────────────────────────────┐
   DESIGN   ▼                     RUN                                  LEARNING     ▼
 ┌────────┐  ┌──────────┐   ┌─────────┐  ┌──────────────┐  ┌────────┐   ┌──────────┐
 │ studio │─▶│ compiler │   │ harness │  │ conversation │  │ agency │   │ learning │
 └────────┘  └──────────┘   └────┬────┘  └──────┬───────┘  └───┬────┘   └────┬─────┘
     │         │      │          ▼               ▼              │             │
     │   ┌────────┐ ┌───────┐ ┌──────────┐ ┌─────────┐ ┌───────────┐  ┌────────┐
     ├──▶│language│ │catalog│ │ executor │▶│  trail  │◀│ knowledge │  │ replay │
     │   └────────┘ └───────┘ └────┬─────┘ └─────────┘ └───────────┘  └────────┘
     ▼                             ▼
 ┌──────────┐               ┌──────────┐──▶ gateway (process) ──▶ simbanco, cnpjota
 │ registry │               │ adapters │──▶ browser ──▶ Chrome
 └──────────┘               └──────────┘──▶ model access · skills sandbox
                       every module imports ──▶ core
```

The central boundary is the **blueprint**. Authoring and compilation produce blueprints; the executor consumes blueprints. The executor never compiles: run-time plans are compiled by `agency` and reach the executor as recorded revisions, the same way a local adjustment does.

### Conversational channels [1d]

```text
text channel  ── text and presentation events ──┐
voice adapter ── text and presentation events ──┴── conversational harness ──┐
operator CLI  ── operator acts ───────────────────── process harness ─────────┴── execution services → executor → trail
```

The voice adapter transcribes incoming audio and synthesizes outgoing text. Both channel adapters report the progress and interruption of a presentation. The conversational harness interprets text, resolves its agenda and presents the next message. The executor uses the blueprint, textual or typed inputs and human acts, and returns typed state and outcomes. Audio capture, playback and speech processing stay in the channel adapter.

The conversational agenda links independent executions and their pending items. The executor's call stack represents `chamar` within one execution. The conversation can suspend a transfer, run a separate balance procedure and resume the transfer using a selected result with its provenance. The process harness conducts an operator's selected executions with its own supervision and interaction policies. Both harnesses share registration, conduction and human-act services. A conversational execution can be registered and linked to its agenda before advancing. The process entry point continues to register and conduct together. See the [conversational harness spec](specs/conversational-harness.md) and the [executor spec](specs/executor.md#3-runs-calls-and-state).

Input, business conduction and presentation can progress independently while the conversation is open. The harness serializes turn decisions and reads recorded execution milestones to publish progress. The executor retains per-execution conduction and effect controls. Channel interruption stops delivery and supplies new input. The execution changes when a validated command or an authorized human act applies. The [trail spec](specs/trail.md) defines what can be reconstructed.

### Module responsibilities

| Module | Responsibility | Spec |
|---|---|---|
| `core` | Shared data models and ports: blueprint and steps, contracts, scope, signature, effects, field types and value metadata, observations, evidence, events, revisions, identifiers, expressions, failure classes, history (states computed from events). No I/O. | [blueprint](specs/blueprint.md) |
| `language` | Structured Portuguese: reader with line numbers, canonical printer, syntax errors. | [aop-language](specs/aop-language.md) |
| `catalog` | Loads, validates and queries the catalogs; builds the pure contracts given to the executor. | [catalogs](specs/catalogs.md) |
| `compiler` | Turns a syntax tree into a verified blueprint: names, FNF-1 to FNF-4, extensions, data classes, compatibility, signature, line mapping. | [compiler](specs/compiler.md) |
| `registry` | Published blueprints in Git; version, commit, dependency graph, compatibility resolutions, impact queries. Publication lives in `registry.publication`. | [registry](specs/registry.md) |
| `executor` | Follows a blueprint to an outcome: constructs, call frames, contracts, value metadata, scope, attempts, limits, conditions, parallel loops, interrupts, confirmations, gates, failure classification, application of effective revisions, resume. | [executor](specs/executor.md) |
| `agency` | Interpret, Assess, Plan and Diagnose; emergent-agency handling of classified gaps; investigation loop; plan generation and compilation; instance extensions. Never publishes. | [agency](specs/agency.md) |
| `knowledge` | Search and read over knowledge sources, catalogs, past cases and approved answers, with classification and access filters. | [agency](specs/agency.md) |
| `harness.process` | `ProcessHarness`: supervision policy and gates, batch runs, input resolution from the command line and files, follow mode. | [process-harness](specs/process-harness.md) |
| `harness.conversation` | `ConversationalHarness`: dialogue acts, router, agenda and focus, context store, derivations, rendering with policies, confirmations, goal recovery, attendant handoff. | [conversational-harness](specs/conversational-harness.md) |
| `adapters` | `IntegrationPort` implementations: gateway client, browser (layers), model (command-line agents, deterministic model), local functions, knowledge index, skills runner. | [integrations](specs/integrations.md) |
| `gateway` | HTTP service for API and file integrations; controlled-mode fixtures and failure switches. | [integrations](specs/integrations.md) |
| `browser` | The station's Chrome as its own process; access-check detection; secrets and site sign-in. | [integrations](specs/integrations.md) |
| `skills` | The skills repository, skill versions, change requests and the sandbox runner. | [integrations](specs/integrations.md) |
| `trail` | Append-only trail, evidence store, revisions, conversations, proposals tables, custody. Implements `TrailPort`. | [trail](specs/trail.md) |
| `replay` | Reapplies an execution's logic over recorded observations and human acts; counterfactual replay of candidates. | [trail](specs/trail.md) |
| `learning` | Captures learning events, drafts and generalizes candidates, stores proposals and their states, indicators. Never changes the base. | [learning](specs/learning.md) |
| `studio` | Authoring, compile, compare, test, validation of candidates, publication of AOPs and catalogs, local adjustments. The only module that publishes. | [learning](specs/learning.md), [registry](specs/registry.md) |
| `users` | Users, roles, sessions and user history. | [governance](specs/governance.md) |
| `station` | Wiring of concrete ports and the services both interfaces call: station lifecycle, backup, restore, reading, follow, time display, typed value parsing. | [station](specs/station.md) |
| `cli` | The command-line interface: parses arguments, checks session and role, calls station services, formats output. No business rules. | [cli](specs/cli.md) |
| `cockpit` [3] | The HTML interface: same services, same checks. | [cockpit](specs/cockpit.md) |
| `cnpjota` (separate package) | Receita CNPJ site over the open-data snapshot plus a synthetic complement. | [simulated-services](specs/simulated-services.md) |
| `simbanco` (separate package) | Simulated bank systems. | [simulated-services](specs/simulated-services.md) |

## 4. Dependency rules

An automated test reads every module's imports; a violation breaks the suite.

| Rule | Reason |
|---|---|
| **R1** `core` imports nothing from the project. | It is the common base. |
| **R2** `executor` imports only `core`. | The executor knows only blueprints and ports; it is testable with fake integrations. |
| **R3** `executor` never imports `language`, `compiler`, `registry`, `studio`, `learning`, `agency` or `harness`. | No authoring or compilation runs inside the executor; deviations arrive as recorded revisions. |
| **R4** `learning` never imports `registry.publication`, `compiler` or `studio`. | A proposal never changes the base. |
| **R5** `replay` never imports `adapters`, `gateway` or `agency`. | Replay contacts no system, site or model. |
| **R6** Only `studio` imports `registry.publication`. | Only the architect publishes, through the studio. |
| **R7** `compiler` never imports `registry`; it receives called blueprints through `BlueprintSource`. | The compiler is testable without Git. |
| **R8** `gateway` never imports `executor`, `trail` or `adapters`. | The gateway is replaceable by a corporate gateway. |
| **R9** `language` imports only `core`. | Syntax does not depend on catalogs. |
| **R10** Only `station` builds concrete dependencies. | Both interfaces use the same wiring. |
| **R11** `browser` imports nothing from the project. | It is infrastructure shared by `adapters` and `gateway`. |
| **R12** `aopkb`, `cnpjota` and `simbanco` never import each other. | Simulated systems are third parties; the only link is a resource address in the catalog. |
| **R13** `users` imports only `core`; only `station`, `cli` and `cockpit` import `users`. | Only what talks to people checks sessions and roles. |
| **R14** Interfaces never import interfaces; `station` imports neither. | Each interface only translates. |
| **R15** `agency` imports `core`, `language`, `compiler` and `knowledge`; never `executor`, `registry.publication`, `learning` or `studio`. | Agency proposes and compiles plans; it never runs, publishes or decides. |
| **R16** The `harness` package depends on `core`, `executor` and `knowledge`. It never imports `compiler`, `registry.publication`, `studio` or `learning`. | Harnesses conduct executions and record events; they never change artifacts. |
| **R17** Skill code is never imported into an `aopkb` process; it runs only in the sandbox. | Domain code is isolated from the platform. |
| **R18** `knowledge` imports only `core`. | Search is a pure service over sources reached through ports. |

## 5. Ports

Runtime ports live in `core`. The compiler declares its own blueprint lookup port. These interfaces let each module be tested in isolation.

| Port | Offers | Implementations |
|---|---|---|
| `IntegrationPort` | Runs one action of an integration and returns an observation. | gateway client, browser, model, local functions, knowledge index, skills runner, replay (recorded observations), test fakes |
| `ActionRecorder` | Lets an adapter record evidence and browser actions during an action. | the executor over `TrailPort` |
| `TrailPort` | Appends events and evidence, reads an execution's history, takes and releases conduction. | SQLite trail, in-memory trail |
| Compiler `BlueprintSource` | Looks up called blueprints and resolves compatible versions for compilation. | Registry and Studio candidate source |
| `RuntimeSource` | Delivers the revision with its blueprint and canonical text by version or revision ID, including ephemeral `inst/...` revisions. | registry + trail revisions, Studio candidate source, in-memory source, replay source |
| `Clock` | Time and waits. | real clock, test clock |
| `StepObserver` | Read-only hook before each step (follow mode). | CLI follower, cockpit follower |
| `GatePolicy` | Decides whether a gate opens before a step. | supervision policy of `harness.process` |
| `AgencyPort` | Diagnoses a situation and proposes a compiled plan, for declared `diagnosticar`/`planejar` nodes and for classified gaps; returns recorded results. | `agency` |
| `KnowledgePort` | Searches and reads knowledge sources with access filters. | `knowledge` over local stores and simbanco |

## 6. Storage

All state of a station lives in `AOPKB_HOME` (default `~/.aopkb`).

```text
~/.aopkb/
  base/                    Git repository of the knowledge base
    aops/<dominio>/<subdominio>/<nome>.v<N>.blueprint.yaml
    catalogos/<dominio>/{campos,integracoes,recursos,guardrails,funcoes,fontes,supervisao}.yaml
    catalogos/comum/{campos,recursos,integracoes,funcoes,modelos,dominios,papeis}.yaml
    catalogos/<dominio>/roteiros/<nome>.yaml
    respostas/<dominio>/<id>.v<N>.yaml
    politicas_conversa/<canal>/<nome>.v<N>.yaml
    fontes/<fonte>/...      snapshots of authorized public sources
    testes/<dominio>/<subdominio>/<nome>/<caso>.yaml   regression cases
  skills/                  Git repository of domain skills (one folder per domain)
  trilha.sqlite            trail, revisions, conversations, proposals, registry index, custody (WAL)
  usuarios.sqlite          users, roles, user history, sessions
  evidencias/<aa>/<sha256> evidence files, named by content hash
  rascunhos/               drafts (.aop), candidates, assistant questions
  sandbox/                 per-invocation sandbox folders, removed after use
  perfis/<domínio>/        the domain's Chrome profile and process state
  cache/                   files downloaded by integrations, with hash
  controlado/              controlled-mode fixtures copied from the seed
  manual/                  packages delivered to the simulated manual process
  conducao/<run>.lock      conduction locks
  segredos.yaml            credentials grouped by domain, readable only by the station owner
  sessao.json              the CLI session
  gateway.json             gateway process and port
  aopkb.log                operation log (rotated)
```

The Git repositories are the source of truth for published artifacts; the registry index in the trail database is rebuildable from them. The trail and evidence are sufficient to resume and replay any execution without `base/`.

## 7. Model access

AOPs and integrations never name a model. A model action requests a **model resource**; the catalog `modelos.yaml` decides who answers:

- **Command-line agent.** Every live model action goes to an agent installed on the station, chosen per model resource: Codex (`codex exec`) or Devin (`devin -p`), each signed in with the station owner's account. The agent is a function: one request in, one JSON answer out, in a read-only sandbox and an empty folder, without the user's configuration, rules, MCP servers, web search or tools, with the output schema enforced (by the agent where it supports one, and always by the platform's validation). The station holds no model key; the agent keeps its own sign-in. Claude Code joins as a further agent in phase 4, with the cloud providers of the company.
- **Deterministic model.** In controlled mode, a deterministic responder answers model actions without network, for tests.

In every path, the model receives only the data declared in the action's contract, has no tools, and returns JSON validated against the contract. Loops that need several model turns (browser agent layer, Diagnose investigation, plan revision) are driven by the adapter or by `agency`, which checks and executes each proposed action. Each model resource declares the data classes it may receive; the compiler rejects an AOP that would send a field to a resource that may not receive it. What the agent receives leaves the station for the agent's model service, so the Codex resource accepts public and internal data only.

## 8. Security architecture

- **Local by construction.** Every service listens on `127.0.0.1`. The cockpit checks `Host`, uses `HttpOnly` and `SameSite=Strict` cookies and form tokens.
- **Two scope checks.** The executor checks scope before each external action; the gateway checks it again from the request headers.
- **Secrets.** The browser's script layer and gateway resolve the catalog reference in the integration's domain. `segredos.yaml` is owner-only and included in backups only when encrypted. On first use, a legacy credential named by resources from a single domain goes to that domain. Legacy names without a catalog reference go to the common catalog's scope. Ambiguous legacy entries stay stored for manual reassignment. The old shared Chrome profile stays on disk. New domain profiles start with fresh sessions. When updating a station with a gateway already running, restart it after active work ends with `aopkb gateway parar` and `aopkb gateway iniciar`.
- **Untrusted content.** Page text, documents, form fields, messages and tool results are wrapped as data in every model prompt; model outputs are proposals validated by contract, compiler and policy. No instruction found in content is executed.
- **Read-only investigation.** Diagnose uses only integrations with `acesso: leitura`; investigative SQL runs on read-only views of `simbanco` with parameters, row and time limits.
- **Sandbox.** Skills and generated patches run in a subprocess with a temporary folder, no network, no secrets, no access to the station folder, and time and memory limits.
- **Separation of duties.** Role checks on every act; nobody approves their own proposal; four-eyes authority levels require distinct users.
- **Data classes.** Checked at compile time for models and integrations; personal data minimized in conversation records.

## 9. Stack

| Concern | Choice |
|---|---|
| Language and environment | Python 3.13, managed by `uv` |
| Data models and validation | `pydantic` |
| CLI | `typer` |
| Persistence | SQLite in WAL mode for trail and users; Git (command line) for base and skills; files for evidence |
| Search | SQLite FTS5 (BM25) for knowledge search; TF-IDF cosine for near-copy detection |
| HTTP | `httpx` client; Starlette for gateway, simbanco, cnpjota and the cockpit; Jinja2 for HTML |
| Browser | System Chrome over the DevTools protocol, driven by Playwright |
| Models | Codex CLI (`codex exec`) and Devin CLI (`devin -p`) as subprocesses; no provider SDK |
| Sandbox | Subprocess with an OS sandbox profile (no network), temporary folder, resource limits |
| Quality | `ruff` (format and lint), `mypy`, `pytest` with size markers, GitHub CI |

## 10. Engineering practices

- **Hexagonal core, functional center.** `core`, `language`, `compiler`, `executor` and `replay` have no direct I/O; effects pass through ports. This is what makes resume and replay exact.
- **One format per artifact.** Code reads only the current format of each artifact (language, blueprint, catalogs, trail). When a format changes, artifacts are regenerated and a station with an earlier format is replaced by a new one; no code path reads an earlier format.
- **Determinism where replay depends on it.** Local functions are pure; time and randomness enter as recorded inputs; model outputs are recorded as observations.
- **Tests by size.** Small (memory only), medium (SQLite, Git, local HTTP), large (Chrome, subprocesses, end-to-end). The default suite runs small and medium without external network. Acceptance tests run in controlled mode; at the end of each acceptance test every recorded execution is replayed and must match.
- **Fitness functions.** Dependency rules, append-only triggers, one conduction at a time and the round trip of every seed AOP are tests.
- **Operation log.** Background tasks (cockpit conductions, automatic backup, assistant drafting) log to `aopkb.log`; the log is not the trail.
- **Resource lifecycle.** A station object opens its connections once and closes them; each cockpit request uses one station.
- **CI.** Lint, types and the default suite on every push.
