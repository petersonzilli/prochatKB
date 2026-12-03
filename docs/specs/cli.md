# Spec · Command line

The command line is the interface of phases 1a to 2 and covers every action of the system. Module: `cli`. It parses arguments, checks the session, role and, from phase 2, the active domain. It delegates business rules to `station` services, which the [cockpit](cockpit.md) also calls, and formats their output. Requirements: all requirements with a user-facing act; USR-01 to USR-04; AUD-06; AUD-07; DEP-02.

## 1. Conventions

- The command is `aopkb`. Commands and options are Portuguese without accents.
- Whoever acts is the user of the session opened with `aopkb entrar`. Every command requires a session, including read-only ones, except `iniciar`, `estacao nova`, `estacao demo` (without `--copiar-segredos`), `entrar`, `sair`, `estacao restaurar` and `usuario recuperar`.
- `--papel` chooses the active role from the user's grants. With a single eligible role it is optional. A role the user lacks is refused with exit `3`.
- Use `aopkb --dominio <d> <comando>` to select the active domain for a command, for example `aopkb --dominio transacional execucao listar`. Roles are selected from the grants available in that domain. A command about one execution can infer its domain from the execution, subject to the selected role's grant. For execution lists, a scoped role with several domain grants must select one. A station-wide grant can list across domains when `--dominio` is omitted.
- In `aop publicar`, `--dominio` may also follow the subcommand and defaults to the draft's owner. In `aop rascunhar`, `--dominio` names the domain that will own the draft.
- Passwords are read without echo or from the `AOPKB_*` variables; no password ever appears in output.
- `--json` switches to JSON output for automation.
- Values in `--entrada campo=valor` and `--campo nome=valor` are parsed by the field's type; `campo=@arquivo` reads a file.
- Every output that cites a step shows its Structured Portuguese line. Times are shown in the computer's zone with the zone indicated.
- Exit codes: `0` success; `1` usage error or something missing; `2` compilation error; `3` act refused by role, authority level or separation of duties; `4` run or conversation waiting; `5` run failed.
- A refused act is recorded in the trail with user, role and reason.
- Commands that act on a waiting call (`responder`, `confirmar`, `avancar`, `retomar`, `assistir`, `ajustar`) accept any call of the run, for example a queue item's call: they act on the open item in that call or in the calls it started.

## 2. Station

| Command | Does |
|---|---|
| `aopkb iniciar [--primeiro-usuario <u>]` | Creates the station from the seed ([station.md](station.md) §3). |
| `aopkb estacao nova <pasta> [--primeiro-usuario <u>]` | Creates a clean minimal station ([station.md](station.md) §3). |
| `aopkb estacao demo <pasta> [--publicar] [--copiar-segredos]` | Creates a clean station ready for the demonstrations, with the roteiro's users and, with `--publicar`, every seed AOP published. |
| `aopkb estado` | Station summary: published AOPs, pending items by role, open proposals and change requests, conversations with an attendant, backups. |
| `aopkb estacao conferir` | Checks what the station needs. |
| `aopkb estacao backup --destino <pasta> [--sem-segredos]` | Backup. `operador` or `engenharia`. |
| `aopkb estacao restaurar <arquivo> [--sem-segredos]` | Restore into an empty station. |
| `aopkb gateway iniciar \| parar \| estado` | Gateway service. |
| `aopkb cockpit [--porta] [--sem-navegador]` [3] | Opens the HTML cockpit. |

## 3. Users and session

| Command | Does |
|---|---|
| `aopkb entrar [<usuario>]` | Opens the CLI session; with an initial password, asks for a new one first. |
| `aopkb sair` / `aopkb quem` / `aopkb senha` | Ends the session / shows user, roles, expiry / changes own password. |
| `aopkb usuario listar \| ver <u>` | Users and their history (never passwords). |
| `aopkb usuario criar <u> --com-papel <p> ... [--nome "<nome>"]` | Creates a user with an initial password. Example grants are `arquiteto@cadastros`, `operador@transacional` and `gerente@transacional`. `engenharia`. |
| `aopkb usuario papeis <u> --com-papel <p> ...` | Replaces the user's grants. Repeat `--com-papel` for each grant to keep. `engenharia`. |
| `aopkb usuario redefinir-senha <u>` / `desativar <u>` / `reativar <u>` | `engenharia`. |
| `aopkb usuario recuperar <u>` | Without a session, by the owner of the station folder. |

## 4. Authoring and publication

| Command | Does |
|---|---|
| `aopkb aop rascunhar --instrucoes <arquivo> --dominio <d> --nome <n> [--resposta "<texto>" ...]` | Draft from natural-language instructions. Exits `4` with the assistant's questions; each `--resposta` answers one, in order. Exits `2` if the saved draft does not compile. `arquiteto`. |
| `aopkb aop abrir <aop>.v<N> [--nova-versao]` | Generates the Structured Portuguese of a published version in `rascunhos/`. |
| `aopkb aop compilar <rascunho>` | Compiles; shows errors with line and suggestion, or the signature and bounds; rewrites the draft canonically. |
| `aopkb aop comparar <rascunho>` | Diff against the version of origin, with a structural summary. |
| `aopkb aop testar <rascunho> --entrada c=v ...` | Test run in controlled mode. |
| `aopkb aop testar <rascunho> --caso <run>/<call>` | Test run with a recorded call's inputs, in its mode. |
| `aopkb aop publicar <rascunho> [--dominio <d>] [--proposta <id> ...] [--abrir-dependentes]` | Publishes, runs regression cases and homologation of compatible callers, and links proposals. `arquiteto` of the owning domain. |
| `aopkb aop distinto <codigo> --justificativa "<texto>"` | Declares a copy pair distinct (FNF-3). `arquiteto`. |
| `aopkb aop listar` / `ver <aop>.v<N> [--blueprint]` | Versions with signature and commit / text or blueprint. |
| `aopkb aop dependentes <aop>.v<N>` | Callers, direct and transitive, pinned or compatible. |
| `aopkb aop homologacoes <aop>` | Compatible-call resolutions per caller. |
| `aopkb aop maturidade` | Maturity card. |
| `aopkb impacto <tipo>:<nome>` | Impact of a field, type, integration, skill, guardrail, source or answer. |
| `aopkb teste listar \| ver \| rodar <aop>` | Regression cases of an AOP. |

## 5. Catalogs, integrations, models, skills

| Command | Does |
|---|---|
| `aopkb catalogo validar` | Validates catalogs, scripts, sources, answers and policies. |
| `aopkb catalogo publicar --mensagem "<texto>" [--proposta <id> ...]` | Commits the catalog files the active role owns, after impact regression. Engineering selects a domain with the global `--dominio` flag. The platform grant defaults to the common catalog. |
| `aopkb integracao testar <integracao> --entrada c=v ... [--modo ...] [--instrucao "<texto>"]` | Runs an integration outside any run. Requires the engineering grant of the integration's owner. |
| `aopkb modelo listar` / `testar <recurso>` | Model resources (agent, model, data classes); `testar` sends a fixed request to the resource's agent. `engenharia`. |
| `aopkb --dominio <d> segredo definir <nome> [--conta <c>]` / `segredo listar` | Manages credentials for the domain. Listing shows names and accounts. Domain engineering. |
| `aopkb --dominio <d> navegador perfil` / `navegador parar` | Shows the profile's path and status or stops its Chrome process. Domain engineering. |
| `aopkb controlado falha <recurso> --ligar \| --desligar` | Controlled-mode failure switches. `engenharia`. |
| `aopkb controlado relogio [--definir <instante>]` / `codigo --cliente <id>` | Controlled clock (without `--definir`, back to the data's time); the last strong-confirmation code sent to a customer's simulated app. |
| `aopkb skill listar` / `ver <skill>[@versao]` / `testar <skill>[@versao] [--entrada c=v ...]` | Skills, versions, and sandbox runs (tests or inputs). |
| `aopkb mudanca listar` / `ver <id>` / `testar <id>` | Skill change requests and their sandbox tests. |
| `aopkb mudanca aprovar <id> --justificativa "<texto>"` / `recusar <id> --justificativa "<texto>"` | Technical owner's decision; approval merges and tags the new version. `engenharia`. |

## 6. Operation (process harness)

| Command | Does |
|---|---|
| `aopkb executar <aop>[.v<N>] [--entrada c=v ...] [--entradas <arquivo>] [--lote <csv\|jsonl>] [--modo ao_vivo\|controlado] [--supervisao <preset>] [--acompanhar]` | Starts a run (or one per batch row) of the latest or given version and conducts it until it ends or waits. `operador`. |
| `aopkb execucao listar [--aguardando] [--meu-papel]` | Runs. |
| `aopkb execucao ver <run>` | State, version, calls, current steps with lines, results, partial marks, pending items with who and until when. |
| `aopkb execucao pendencias <run>` | What waits, for whom, until when, and the command to act. |
| `aopkb responder <run> <call> --campo n=v ...` | Answers an interrupt; checks the level; resumes. |
| `aopkb confirmar <run> <call> [--aberto <item>] [--recusar]` | The operator's explicit confirmation as requester in the process harness. The displayed command for a priced operation includes the identity of its current terms. |
| `aopkb avancar <run> [<call>] [--ate <linha\|passo\|classe>]` | Releases supervision gates. |
| `aopkb supervisao <run> --modo <preset>` | Changes the run's supervision mode, within policy. |
| `aopkb retomar <run> [<call>]` | Retries a paused step, or continues after a restart. |
| `aopkb assistir <run> [<call>] --concluido` | The operator finished acting in the browser window; without a call, releases every call waiting for the window. |
| `aopkb ajustar <run> <call> --linha <N> --instrucao "<texto>" --justificativa "<texto>"` | Local adjustment of a pending adjustable step; only records. |
| `aopkb lacuna ver <run> <call>` | Failure classification, diagnosis, hypotheses and evidence, investigation actions. |
| `aopkb lacuna diagnosticar <run> <call> [--orientacao "<texto>"]` | Asks the agent for a diagnosis and a plan on a call paused by its handling or waiting at an interrupt (genuine gap), within the AOP's agency policy; the guidance steers the investigation. `operador`. |
| `aopkb plano ver <run> <call> [--revisao <n>]` | The plan presented for authorization ([agency.md](agency.md) §6.6): an extension's, with its gap and diagnosis, or a declared plan node's. |
| `aopkb plano revisar <run> <call> --pedido "<texto>"` | Asks the agent for a revised plan. |
| `aopkb plano autorizar <run> <call> --justificativa "<texto>" [--acordo "<referencia>"]` | Authorizes within the actor's level; a four-eyes level waits for the other role. |
| `aopkb plano recusar <run> <call> --justificativa "<texto>"` | Refuses the plan. |

When another command conducts the run, `responder`, `confirmar`, `avancar`, `retomar`, `assistir` and `plano autorizar` record the act, repeat no action and report that the run continues in the other command.

## 7. Conversations

The commands below describe the phase 1c terminal interface. The [conversational evolution](conversational-harness.md#15-conversational-evolution-1d) defines the shared interaction contract for text and voice adapters.

| Command | Does |
|---|---|
| `aopkb conversa iniciar --cliente <id> [--canal chat\|voz] [--modo ao_vivo\|controlado] [--turnos <arquivo>]` | Opens a conversation for the customer. The defaults are `chat` and `ao_vivo`. The Mac voice adapter handles `voz`. With `--turnos`, the dialogue reads one turn per line from a file, with `—` waiting for an attendant or a task in progress. A long task runs in the background and sends its acknowledgment, milestones and result to the active conversation (conversational-harness §15.4). |
| `aopkb conversa latencias [--json]` | Summarizes stop, first-response and update intervals by channel. |
| `aopkb conversa continuar <CV> [--turnos <arquivo>]` | Resumes an open conversation in the terminal: delivers what arrived meanwhile (an attendant's answer) and goes on. |
| `aopkb conversa listar [--com-atendente]` / `ver <CV>` | Conversations; one conversation with turns, acts, instances and context (masked by role). |
| `aopkb conversa encerrar <CV>` | Ends a conversation. |
| `aopkb atendimento pendencias` | Questions and conversations waiting for an attendant. `atendente`. |
| `aopkb atendimento responder <CV> [<call>] --texto "<texto>" [--uso-do-rascunho usado\|corrigido\|descartado]` | Answers the customer (and, for an attendant interrupt, the AOP's fields). `atendente`. |
| `aopkb atendimento devolver <CV>` | Returns the conversation to the harness. |
| `aopkb resposta listar` / `ver <id>[.v<N>]` | Approved answers. |
| `aopkb politica-conversa listar` / `ver <canal>/<nome>` | Conversation policies. |

## 8. Learning

| Command | Does |
|---|---|
| `aopkb proposta abrir --execucao <run> --chamada <call> [--passo <id>] [--ocorrido ...] [--solucao ...] [--aplica-se-a ...] [--mudanca ...]` | Opens a proposal from the last intervention of the call or step. `operador`. |
| `aopkb proposta abrir --execucao <run> --manual --ocorrido ... --solucao ... --aplica-se-a ...` | From a manually completed case. |
| `aopkb proposta gerar --execucao <run> --chamada <call>` / `--conversa <CV>` | The agent drafts a candidate from an extension, a goal recovery or an attendant answer ([learning.md](learning.md) §4.2). |
| `aopkb proposta listar [--estado <e>] [--minhas]` / `ver <id>` | Proposals with change sets, origins, impact and evidence. |
| `aopkb proposta ver <id> --evidencia <hash>` | Opens an explicitly linked item for the proposal's authorized participants. The hashes appear in `proposta ver <id> --json`. |
| `aopkb proposta encaminhar <id> [--agrupar <id> ...]` | To curation and review. `operador`. |
| `aopkb proposta editar <id> --mudanca <n> [--aplicar]` | Exports a change to `rascunhos/` for editing; with `--aplicar`, imports the edited file as a new revision of that change (compiled). Owners of the change. |
| `aopkb proposta validar <id>` | Compilation, catalogs, sandbox tests, regression, counterfactual replay. |
| `aopkb proposta decidir <id> [--mudanca <n>] --decisao aprovada\|mantida_individual\|rejeitada --justificativa "<texto>"` | Owner's decision on the changes they own. |
| `aopkb proposta devolver <id> --pergunta "<texto>"` | Returns to investigation. |
| `aopkb proposta publicar <id>` | Coordinated publication of an approved proposal: joint validation, then one commit per artifact in dependency order, each with its approving owner. Any approver of the proposal. |
| `aopkb aprendizado analisar [--desde <data>]` | Periodic trace analysis; opens grouped candidates. |
| `aopkb indicadores [--aop <aop>] [--relatorio <arquivo.md>]` | Indicators per domain and shared-AOP usage by calling domain. Scoped to `--dominio` (or all domains for a station-wide grant); `--json` writes valid JSON even with `--relatorio`. |

## 9. Audit

| Command | Does |
|---|---|
| `aopkb auditar <run>` | Summary: AOP, versions and commits, compatible resolutions, code version, effective revisions, interventions, agency, limits, consumption, custody. |
| `aopkb auditar <run> --trilha [--chamada <call>] [--classe <classe>]` | Events with lines. |
| `aopkb auditar <run> --revisoes` | Effective revisions and their steps; diffs of adjustments and extensions with authors and levels. |
| `aopkb auditar <run> --agencia` | Classifications, investigations, plans and revisions, authorizations, extensions. |
| `aopkb auditar <run> --evidencia <hash>` | Opens evidence linked to an accessible execution. Text is shown directly and other types by path. |
| `aopkb auditar --conversa <CV>` | A conversation's events and instances. |
| `aopkb replay <run> [--acompanhar]` | Replays and compares step by step. |
| `aopkb replay <run> --verificar` | Replays everything; exits with an error on divergence. |
| `aopkb replay --conversa <CV> [--verificar]` [1d] | Reconstructs a conversation (trail §9.6): turn order, accepted commands, admissions linked to the agenda, one run per command, and the replay of every linked run. |

Audit commands read only the trail and evidence and work without `base/`. A run in an earlier format is audited with the code of its time ([station.md](station.md) §5).

## 10. Output examples

`aopkb plano ver E-0002 C-05`:

```text
Lacuna · E-0002 · C-06 validar_cliente_pj.v1 · linha 18
  cnpj, validacao = executar cadastros.validar_cnpj
  classificação: resultado inesperado · erro não declarado pela habilidade, igual nas 2 tentativas

Diagnóstico (conclusivo)
  H1 · O CNPJ informado está no formato alfanumérico, válido pelo algoritmo oficial.   evidências: 3
  H2 · A habilidade validar_cnpj@1 converte o CNPJ para número e falha com letras.      evidências: 2
  Investigação: 7 ações (A: 3 · B: 2 · C: 2) · 1min42s · 9 chamadas de modelo

Plano · revisão 1 · substitui C-05 linha 29 (cliente = chamar cadastros.comum/validar_cliente_pj.v1+)
   1 | fichas = executar receita.pesquisar_cnpj:
   ...
  12 | encerrar como encaminhado_ao_manual
  capacidades usadas: receita.pesquisar_cnpj, manual.entregar_caso (teto: 3)
  efeitos: 1 escrita (manual.entregar_caso, idempotente) · nenhum efeito irreversível
  assinatura: FNF-4 +B +C +T · IA 0 · limites: 3min de máquina
  a AOP oficial não muda; vale só para C-05 nesta execução

Alçada autorizar_extensao: operador + gerente · faltam: operador, gerente
  aopkb plano autorizar E-0002 C-05 --papel operador --justificativa "..."
```

## 11. Tests

Every state-changing command has a role-refusal test; exit codes are tested per path; JSON outputs are stable; acts recorded while another command conducts are picked up.
