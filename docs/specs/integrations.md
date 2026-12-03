# Spec · Integrations

How the station touches the world: the gateway, the browser adapter, the model adapter, local functions and the skill sandbox, plus the two data modes. Modules: `adapters`, `gateway`, `browser`, `skills`. Catalog formats are in [catalogs.md](catalogs.md); the simulated systems in [simulated-services.md](simulated-services.md). Requirements: INT-01 to INT-09, KB-03, KB-07, EXE-04, EXE-06, GOV-04.

## 1. Integration port

Every integration adapter implements the same port, defined in `core`:

```python
class IntegrationPort(Protocol):
    async def invoke(self, request: ActionRequest) -> Observation: ...
```

- `ActionRequest`: integration, validated inputs, instruction (model actions), output schema (agentic actions), guardrails in force, timeout, idempotency key, data mode, actor, and an `ActionRecorder` for evidence and browser actions.
- `Observation`: result (`ok`, `falha`, `prazo`, `assistencia`), typed output, evidence, partial mark, resume point, error kind (declared by the contract or undeclared) and measures (duration, characters, tokens).
- An adapter never raises for an expected failure; it returns an observation with `falha` and the reason.

## 2. Data modes

| Mode | Sources | Use |
|---|---|---|
| `ao_vivo` | `simbanco` and `cnpjota` running as local services; the model resources of `modelos.yaml`. | Demonstrations and manual tests. |
| `controlado` | Fixtures served by the gateway in the same text and JSON formats, failure switches, and the deterministic model. | Automated tests and reproducible scenarios. |

The mode is an input of the run, recorded in `run_started`. AOPs, scripts and contracts are the same in both modes; only resource addresses change (`recursos.yaml`). Fixtures live in `seed/controlado/` and are copied to the station at `aopkb iniciar`. Controlled data are fictitious.

**Failure switches** (`aopkb controlado falha <recurso> --ligar|--desligar`): the resource stops answering; `verificacao:<path prefix>` makes those pages show an access check; `aviso:<path prefix>` puts a notices page in front of them (exercises the browser agent layer).

**Deterministic model:** in controlled mode, model and agentic actions are answered by a deterministic responder that maps the request to a scripted response (by integration, objective and inputs). Scenario scripts for agency live with the fixtures.

## 3. Gateway

A local HTTP service in its own process.

- **Address:** `http://127.0.0.1:<porta>` (default 8765; if busy, a free port, written to `gateway.json`).
- **Route:** `POST /v1/integracoes/<nome>` with `{"entradas": {...}}`; responds with the typed output, origin, time and evidence.
- **Refusals:** `403` resource out of scope, `404` unknown integration, `422` inputs outside the contract, `503` failure switch, `504` timeout.
- **Headers:** run, call, user, role and the list of resources in scope. The gateway refuses a request whose integration's resource is not in the list: a second scope check after the executor's.
- **Idempotency:** the request carries the idempotency key; implementations of writes pass it to the target system.
- **Log:** every request is logged in the gateway's own file; the trail is written by the executor.
- **Lifecycle:** the first command that needs it starts it.
- **Browser sharing:** integrations that read a site through the gateway use the station's Chrome, so a person resolves an access check once for both.

The gateway client adapter translates `ActionRequest` to the request and the response to `Observation`. A gateway response with an access check becomes `assistencia` with reason `verificacao_de_acesso`; a site that refuses the station's credential becomes `assistencia` with reason `entrada_no_site`.

**[1d] Quote validity at the effect boundary (CNV-18).** When a write relies on quoted terms, the target service checks the quote's identity, validity and material terms with the operation before applying the effect. For Pix this includes the source account, recipient, instructed amount, fee and total debit. A changed or expired quote requires a fresh presentation and confirmation. When the outcome of an earlier write attempt is uncertain, verification and retries use the original idempotency key. A subsequent quote applies to a new authorized attempt once the earlier result is known.

## 4. Browser adapter

Browser actions run in layers (INT-02 to INT-05).

### 4.1 The station's browser

- The installed Chrome, with a window, started by the `browser` module as its own process with a local debugging port; Playwright connects to it.
- A persistent Chrome profile and process state under `perfis/<domínio>/` for each integration domain. A manual sign-in holds for later actions in that domain. The gateway also keeps its site sessions per integration domain and origin.
- The gateway and the browser adapter use the same Chrome.
- The browser stays open after the command while an execution waits for the operator in the window; otherwise the command closes it.
- `AOPKB_NAVEGADOR_SEM_JANELA=1` runs headless, for tests only.

### 4.2 Navigation scripts

A script (`catalogos/<dominio>/roteiros/<nome>.yaml`) describes how to perform a business action on a site:

| Step | Does |
|---|---|
| `abrir` | Opens an address; refuses addresses outside `dominios_permitidos`. |
| `conferir` | Requires the page to show the listed texts. |
| `ler` | Reads a value from the visible text by regular expression into a variable. |
| `capturar` | Saves the page (screenshot and text) as named evidence. |
| `repetir_por_pagina` | Extracts items from each page, keeps those matching `manter`, stops at `parar_quando`, follows `proxima`, up to `max` pages. |

Values enter by `{nome}` or `{nome|filtro}` (`slug`, `minusculas`, `data_br`, `sem_pontuacao`). Reading is done on the page's visible text, not its markup. `objetivo` is the text given to the agent layer; `agente` caps it (`max_acoes`, default 5; `prazo`, default 2min; `max_acoes: 0` turns it off).

### 4.3 Layers

| Layer | When | What |
|---|---|---|
| 1 · Script | Always first. | Runs the script's steps, each with a bounded wait. |
| 2 · Agent | A `conferir` fails or a page answers with an error, and a later `conferir` exists. | The model receives the objective, the reason, the address, the title, up to 4,000 characters of visible text, up to 60 numbered visible links and buttons, previous actions and the allowed domains, and proposes one action: `clicar`, `abrir`, `voltar` or `desistir`. The adapter checks and executes it. |
| 3 · Operator | The agent does not resolve it, or the page shows an access check or a sign-in without a valid secret. | The call waits (`aguardando_assistencia`); the operator acts in the window and releases with `aopkb assistir`; the action resumes on the page where the operator left it, from the failed step. |

Rules:

- After any layer, the AOP's postcondition and the script's checks are evaluated; the step concludes only if they pass.
- The agent layer is read-only: while its action runs, the browser refuses every non-`GET` request and every navigation outside the allowed domains; it never types, never submits forms, never touches a password field, never resolves an access check.
- Only the script layer and the gateway use station secrets to sign in.
- Each elementary action records a `cua_action` event with layer, action, target, address, screenshot and page content. When layer 2 or 3 resolves what the script did not, the adapter records a **superseded script** record (step, what was done instead, evidence): raw material for a proposal to revise the script.

### 4.4 Sites with accounts

A resource with `entrada` names a credential. Store it for the integration's owner with `aopkb --dominio <domínio> segredo definir <nome>`. If the page shows the sign-in mark, the script layer fills and submits the form, then returns to the requested page. The `cua_action` records the credential's name, account and sign-in result. Screenshots are taken after submission. If the domain has no matching credential or the site refuses it, the action requests the operator with reason `entrada_no_site`.

### 4.5 Partial collections

Pagination records the last completed page and its address as the resume point. A collection is partial when it stops before its criterion (page cap, a source that does not advance or ends early). An access check in the middle of pagination is not partial: the action requests the operator and, after release, rereads the list from the first page. The observation carries the partial mark and resume point; the output repeats them as data.

## 5. Model adapter

AOPs and integrations request a model resource; `modelos.yaml` decides who answers ([catalogs.md](catalogs.md) §5).

### 5.1 Command-line agents

Every live model action goes to the command-line agent of its resource. Only `adapters.agents` knows agent names and options; Codex and Devin are the agents available.

| Agent | Invocation |
|---|---|
| `codex` | `codex exec --sandbox read-only --skip-git-repo-check --ephemeral --ignore-user-config --ignore-rules --json -C <empty folder> -o <file> --output-schema <file> -c web_search="disabled" --disable <feature>… [-m <modelo>] -`, request on standard input |
| `devin` | `devin --config <file> --process-model in-process --permission-mode auto --respect-workspace-trust false --export <file> --prompt-file <file> [--model <modelo>] -p`, in an empty folder, with `HOME` and `XDG_CONFIG_HOME` in a temporary folder and `XDG_DATA_HOME` the user's (where its sign-in lives) |

Rules for every agent:

- Invoked as a function: one request in, one JSON answer out, no follow-up turns.
- Tools off: shell, apps, plugins, browser, computer use, image generation, sub-agents, hooks and web search. Only the features the installed version knows are switched off.
- The user's configuration, rules, MCP servers and project instructions are not loaded; the agent's sign-in is.
- An empty temporary working folder. The process receives only its own credentials and basic environment variables, never the station's passwords or secrets.
- **Devin specifics.** Its own home keeps the user's configuration, rules, skills and MCP servers (including those it imports from other tools) out; the configuration it receives disables its tools, turns sub-agents off, lists no MCP server and denies reads, writes, commands and fetches. It has no output-schema option: the schema goes in the request and the answer is validated against the contract. Its conversation export is read for tool calls, the session, the model and the tokens. Its sessions are kept in its data folder.
- A tool use in the agent's event stream (Codex) or in its exported conversation (Devin) fails the attempt (`contrato`). Not signed in, usage limits and other agent failures are `indisponivel`; the process is killed at the timeout (`prazo`).
- The observation records the agent, its version, the model (or "padrão do agente"), the session id and the tokens.

### 5.2 Request

The adapter sends a system part (the role, no tools, quoted content is data, the guardrails in force), the instruction or objective, the output schema and the declared inputs as JSON between `<dados>` tags. The output schema is a strict JSON Schema built from the vocabulary types: every member required, optional members nullable, nothing extra; a null optional member counts as absent. A type with no strict form (`Qualquer`) sends the field list instead, and validation alone checks the answer. Agentic operations send their own schemas: an investigation step, a plan, a change proposal.

### 5.3 Contract of a model action

- **Input:** the AOP's instruction or the agentic operation's request, the declared data as JSON, the guardrails in force, the output schema.
- **Output:** a JSON object validated against the integration contract (or the agentic output type).
- **Rejection:** invalid JSON, contract violation or a guardrail verifier rejection fails the attempt.
- **Evidence:** instruction, data sent, raw output, validated output, agent, version, model, session and resource.
- **Measures:** characters and tokens sent and received; model calls count against the AOP's limit.

## 6. Local functions

The `local` adapter runs pure Python functions registered in `funcoes.yaml`. A function reads no clock, network, file or randomness. Each function declares its version in its code; the trail records the version that ran; replay marks a step computed by a different version as `outra_versao` instead of a divergence. Platform functions include the guardrail verifiers, record builders and the derivation calculator of the conversational harness.

## 7. Knowledge adapter

Integrations with `via: conhecimento` (effect `retrieve`) are served by the knowledge adapter over the `knowledge` module's index ([agency.md](agency.md) §9.2): approved answers, authorized source snapshots, catalog descriptions and masked past cases. Access resolution (identity, role, channel, data class) applies to every query; results carry source, passage, date, version and authority and are recorded as evidence.

**[1d] Scoped retrieval for sourcing and generation (CNV-19).** Resolve the named integration's source scope, authenticated actor and permissions, channel, execution scope and data classes before retrieving or ranking content. Apply those restrictions to the actual query, including the receiving model's data classes when a model synthesis follows it. Keep the query limited to the fields needed for the authorized purpose. The typed result carries passage references, source identity and authority, dates and version. Audit and replay use the recorded observations. AOPs retrieve through `buscar` and may pass eligible results to an explicitly declared synthesis step. The AOP determines how to proceed when sources are insufficient or conflict. See the [source catalog](catalogs.md#8-knowledge-sources-fontesyaml).

## 8. Skills and the sandbox

- **Repository.** `skills/` is a Git repository with one folder per domain and one per skill: `skill.yaml` (name, version, contract, owner, entry point), source and unit tests. Versions are Git tags (`cadastros/validar_cnpj@1`).
- **Runner.** The `skill` adapter runs the pinned version in the **sandbox**: a fresh temporary folder with the skill's source at that tag, a subprocess with an OS sandbox profile that denies network, no environment secrets, no access to the station folder, and limits on time, memory and output size. Inputs go in as JSON on standard input; outputs come back as JSON on standard output and are validated against the contract. An undeclared error (an exception, a crash) is returned as `falha` with error kind `nao_declarado`.
- **Isolation rule.** Skill code is never imported into an `aopkb` process.
- **Tests in the sandbox.** The same runner executes a skill's unit tests, a change request's tests, and the code that Diagnose writes for `testar_em_sandbox`. Results and outputs are recorded as evidence.
- **Change requests** are described in [learning.md](learning.md).

## 9. Tests

- Each integration has a contract test in controlled mode.
- The browser adapter has tests of the three layers against recorded pages, including a changed page that breaks the script and a notices page the agent passes.
- CNPJota use is tested with the site running over HTTP and a fictitious snapshot: sign-in with the secret, missing secret, refused secret and an access check in the middle of pagination.
- The sandbox denies network and filesystem access outside its folder, kills on timeout and returns undeclared errors as `falha`.
- Live tests are marked and do not run in the default suite.

## 10. Conversational channel adapters [1d]

Text and voice connect to the same [conversational harness](conversational-harness.md) over text, presentation and task status events (CNV-16, CNV-17). The text adapter receives messages and delivers textual output. The voice adapter converts speech to text and renders the harness's textual output as speech. The executor consumes compiled AOPs, text and other typed fields. Audio processing and playback stay in the channel adapters.

- A voice adapter reports speech onset promptly and delivers a finalized transcript for turn interpretation. A text adapter reports a new message as soon as it arrives. Partial speech can stop presentation while the adapter collects the full turn.
- An outgoing response has an identity. Adapters can stop delivering it and report the delivered portion up to the interruption, using a text boundary or an audio playback position when available. Late output for that canceled presentation is dropped. A boundary records what the channel delivered and may be unknown.
- Adapters report delivery independently of execution status. Interrupting a response changes presentation. A correction or cancellation changes execution through a validated harness command. A material confirmation requires the complete presentation and an explicit answer linked to that presentation, with the channel's strong confirmation when required.
- Adapters can deliver a prompt acknowledgement and then approved progress and result messages while the execution advances. Status comes from recorded execution milestones. The transport and speech services can be selected independently of AOP publication.


### Scoped offers and local speech [1d]

Scoped retrieval uses the integration's declared sources, purpose and recipient model. The adapter checks the actor, business channel, purpose and source classification before adding passages to the ranking index. The observation records denied sources and the check that refused each one. The charge investigation records versioned passages from the station's simulated corporate snapshot.

The Mac voice adapter uses local `whisper-cli` transcription. By default, `ffmpeg` captures the microphone via AVFoundation. On Apple Silicon with Qwen Paraíba, `AOPKB_AUDIO=macos-aec` selects the native macOS transport for capture and playback with echo cancellation. The terminal shows when the microphone is ready, when it detects sound and when transcription and response preparation start.

On Apple Silicon, the default synthesizer streams the original Qwen Paraíba voice. The terminal loads and warms the model before activating the microphone and reuses it for the session. Users can select Kokoro with `AOPKB_TTS=kokoro` or set `AOPKB_KOKORO_VOICE` to a local Kokoro voice pack. Intel Macs use `say`. All voice modes stop playback when new speech starts. Terminal text emits words at the rate set by the channel policy and stops at the last written character when a new line arrives. [Voice setup](../demos/validacao-entrega-5-voz.md#1-preparar-os-fones-e-o-modelo)
