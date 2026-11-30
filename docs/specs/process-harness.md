# Spec · Process harness

The process harness conducts back-office executions for operators. It resolves inputs, applies the supervision policy, shows state and evidence, and routes every human act to the executor. The entry point is `aopkb.harness.process.ProcessHarness`. Commands are in [cli.md](cli.md). Requirements: HUM-01 to HUM-06, AOP-08, AOP-09, EXE-02.

## 1. Responsibilities

- Start runs from CLI inputs, files and batches, with the data mode and supervision mode.
- Resolve missing, invalid, ambiguous or stale inputs before and during a run.
- Apply the supervision policy through gates.
- Show the run: version in use, calls, current step with its line, results, partial marks, pending items with who must act and until when.
- Carry the operator's acts: answers, confirmations, gate releases, window releases, retries, local adjustments, plan reviews and authorizations, proposals.
- Offer read-only follow mode over a run or a replay.

The harness never changes an AOP. It is a different interaction over the same semantics as the conversational harness.

## 2. Inputs

- `--entrada campo=valor` is parsed by the field's catalog type: text, CNPJ-like formats, dates, durations and enumeration values are kept exactly as written; numbers, logicals, records and lists are read as YAML; `campo=@arquivo` reads the value from a file.
- `--entradas arquivo.json|yaml` provides several inputs at once.
- **Missing input:** if the field declares a resolution source, the harness lists the candidates; with one candidate and `unica: usar`, it uses it and records the choice; otherwise it asks (interactive terminal) or exits with code `1` listing what is missing and the candidates.
- **Invalid input:** refused before the run starts, with field, value and reason.
- **Stale input** (a value whose validity expired before use): treated as missing.

## 3. Batch runs

`aopkb executar <aop> --lote arquivo.csv|jsonl` starts one independent run per row, in order, with the same data and supervision modes. Columns map to inputs by name. The command prints a summary per row: run, state, outcome, pending items. Each run is a normal run.

## 4. Supervision

### 4.1 Policy

Supervision is a per-step **gate policy** evaluated by the executor through `GatePolicy` before each step. The policy reads: the step class and effect, whether the effect writes or is irreversible, whether it is agentic, whether it calls another domain's AOP, the AOP's AI level and maturity, and the actor. A gate is a recorded stop that an authorized person releases; it never changes the step's result. Supervision is an interaction policy, not a business permission: mandatory interrupts, confirmations and authorizations apply in every mode.

### 4.2 Presets

| Preset | Gates open before |
|---|---|
| `passo_a_passo` | Every step except control steps (`devolver`, `encerrar`, `checkpoint`). |
| `supervisionado` | Writes, irreversible effects, model and agentic nodes, and calls to other domains' AOPs. |
| `excecao` | No step. People are involved only by interrupts, confirmations, assistance, authorizations and classified failures. |
| `autonomo` | No step. As `excecao`, with routine notifications reduced to failures and pending items. |

### 4.3 Policy file and progression

Each domain declares its defaults in `catalogos/<dominio>/supervisao.yaml`:

```yaml
padrao: supervisionado
por_aop:
  cadastros.pj/cadastrar_cliente_pj: passo_a_passo
progressao:
  autonomo:
    exige: {execucoes_sem_lacuna: 50, regressoes: 0, aprovacao: politica}
  excecao:
    exige: {execucoes_sem_lacuna: 10}
quem_pode_relaxar: [gerente]
```

- An operator may always choose a stricter preset for a run. A looser preset than the AOP's default requires the progression criteria to hold for that AOP version and a role in `quem_pode_relaxar`.
- Changing mode during a run (`aopkb supervisao <run> --modo`) follows the same rule and is recorded.
- Progression metrics are computed per AOP version from the trail (runs, unknown gaps, interventions, regressions) and shown in the maturity card.

### 4.4 Releasing gates

- In an interactive terminal, the conducting command shows the gate (call, AOP, step, line, what it reads, what it will do) and waits: `Enter` releases one step; `ate <linha|passo|classe>` releases until that point; `modo <preset>` switches mode (if allowed); `parar` leaves the run waiting.
- From another terminal, `aopkb avancar <run> [<call>] [--ate ...]` releases the same way; the conductor picks it up.
- Each release records actor, role and range.

## 5. Follow mode

`--acompanhar` on `executar`, `retomar`, `responder`, `avancar`, `assistir`, `plano autorizar` and `replay` shows each step before it runs (or is replayed), without recording anything: `Enter` next step in detail; `ate <linha|passo|classe>`; `resumir <classe>` (one line per step of that class); `detalhar <classe>`; `fim`; `sair` (the run continues later with `retomar`). Step classes: `api`, `navegador`, `arquivo`, `modelo`, `busca`, `agente`, `calculo`, `pergunta`, `confirmacao`, `chamada`, `decisao`, `laco`, `controle`. Follow mode is for demonstration, adoption and debugging; gates are for control.

## 6. Showing a run

`aopkb execucao ver <run>`:

```text
Execução E-0002 · cadastros.pj/processar_fila_cadastro_pj.v1 · aguardando
Modo: ao_vivo · Supervisão: excecao · Iniciada por: ana (operador) · 28/11/2026 09:02 (UTC-03:00)

Chamada C-01 · processar_fila_cadastro_pj.v1 · aguardando
  linha 24 · resultados = para cada solicitacao em solicitacoes, no maximo 50 itens, em paralelo ate 4:
  itens: 3 concluídos · 1 aguardando autorização · 0 em andamento

  Chamada C-05 · cadastrar_cliente_pj.v1 · aguardando autorização
    lacuna em C-06 validar_cliente_pj.v1 · linha 18 · cnpj, validacao = executar cadastros.validar_cnpj
    classificação: resultado inesperado (erro não declarado pela habilidade, repetido)
    plano P1 (revisão 1) · substitui a linha 29 de cadastrar_cliente_pj · alçada: operador + gerente
    autorizações: 0 de 2

Para ver o diagnóstico e o plano:
  aopkb plano ver E-0002 C-05
```

The same view lists, for every waiting call, who must act (role or requester), the deadline and the command to act.

## 7. Operator acts during agency

- `aopkb lacuna ver` shows the classification and the diagnosis with hypotheses and evidence.
- `aopkb lacuna diagnosticar --orientacao "<texto>"` asks the agent for a path on a paused or waiting call (a genuine gap), steering the investigation in natural language.
- `aopkb plano ver` shows the plan as described in [agency.md](agency.md) §6.6.
- `aopkb plano revisar --pedido "<texto>"` asks for a revised plan in natural language.
- `aopkb plano autorizar --justificativa "<texto>" [--acordo "<referência>"]` authorizes within the actor's authority; a four-eyes level waits for the second role.
- `aopkb plano recusar --justificativa "<texto>"` refuses.

## 8. Test runs

A test run (`aopkb aop testar`) runs a candidate with new inputs or with the inputs of a recorded call, in the mode that call used, marked as test. It never counts as a case or in indicators and never publishes.

## 9. Tests

Each preset opens exactly its gates; a looser mode without progression or role is refused; mode changes are recorded; follow mode records nothing; batch rows run independently; input resolution uses single candidates and asks with several.

**Conversational evolution [1d].** Test that the composed start returns the expected wait or result for procedural, batch and Studio runs. Test exact operator responses with multiple pending items, preservation of gates and authorization, and quote confirmation for a shared AOP in both harnesses.

## 10. Shared execution contract [1d]

Procedural and Studio starts compose [run admission and conduction](executor.md#31-run-admission-and-conduction-1d) in one operation. CLI input resolution and per-row batch behavior retain their contracts. The operator workflow continues to apply supervision, gates, authority levels, recorded interventions and the usual wait, retry and outcome handling. When a command names a call, resolve the requested pending item in that call and record its exact identity. When several items qualify, ask the operator to choose before applying the act.

The [conversational harness](conversational-harness.md#15-conversational-evolution-1d) owns customer turns, focus and presentation. The process harness exposes the same AOP obligations through the operator interface. For example, an operator running a version of Pix that requires a fee quote sees the same material amount, fee and total and confirms under the operator's applicable authorization. When an operator takes over a conversational run, record who can conduct it and how it returns to the conversation. The run lock and the authorization for the pending act still apply.

Check version selection when rolling out an AOP to either channel. A procedural start by AOP ID resolves the latest version before checking channel eligibility. A quote-based Pix version can therefore change the default procedural path when published to both harnesses. Record which versions each channel adopts and verify the procedural entry point, version-pinned starts and compatible calls.
