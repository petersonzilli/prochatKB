# Roteiro · demonstration script

The command sequence that runs every scripted demonstration end to end through the CLI. The scenarios and what each act must show are in [demos.md](demos.md); every command is specified in [cli.md](../specs/cli.md). Each block ends with what to expect and the acceptance scenarios it covers.

Scenarios S1A-01, S1A-02, S1A-09, S1A-10, S1A-15, S1A-16, S1B-10, S1B-11 and S1C-10 are proven by the acceptance suite, not by this script.

The [conversational evolution catalog](demos.md#8-conversational-evolution-1d) describes the planned scenarios for compound turns, recurring-charge investigation, fee confirmation, voice and text interruption, and progress during long work. This script records the Phase 1 demonstrations.

Identifiers (`E-0002`, `C-05`, `P-0002`) are those a fresh station produces in this order; if a step is repeated, use the identifiers `execucao ver` and `proposta listar` show. Model outputs vary in wording; the expectations describe what must hold, not exact text.

## 0. Preparation

### 0.1 Environment

```bash
export AOPKB_HOME=~/aopkb-demo
```

```bash
export DEMO_SENHA='demo-2026!'
```

```bash
como() { AOPKB_SENHA="$DEMO_SENHA" uv run aopkb entrar "$1" >/dev/null && echo "agora: $1"; }
```

```bash
codex login status
```

Expect: `Logged in`. Live model actions go to Codex with this sign-in; the station holds no model key.

### 0.2 Simulated services (separate terminal each)

```bash
uv run simbanco servir --substituir
```

```bash
uv run cnpjota complementar seed/cnpjota/complemento.yaml && uv run cnpjota conta criar demo@cnpjota.localhost
```

```bash
uv run cnpjota servir --verificacao-apos 0 --substituir
```

Expect: `uv run simbanco no-ar` and `uv run cnpjota no-ar` both answer with their configuration.

### 0.3 Station, users and secrets

```bash
AOPKB_SENHA_NOVA="$DEMO_SENHA" uv run aopkb estacao demo "$AOPKB_HOME"
```

Expect: a clean station with the seed drafts and the users `eng` (engenharia), `ana` (operador), `gil` (gerente), `arq` (arquiteto), `pol` (politica), `can` (canal), `ate` (atendente) and `aud` (auditoria), all with `$DEMO_SENHA`; nothing published. The folder must be new or empty.

```bash
como eng && uv run aopkb segredo definir cnpjota --conta demo@cnpjota.localhost
```

```bash
uv run aopkb estacao conferir
```

Expect: every check `pronto`: trail, base and skills repositories, catalogs, model resources, Chrome, secrets, `simbanco` and `cnpjota` live. (S1A-14 starts here: every later act runs under a named user and role.)

### 0.4 Publish the onboarding AOPs

```bash
como arq
```

```bash
for a in validar_cliente_pj cadastrar_cliente_pj processar_fila_cadastro_pj conferir_boleta; do uv run aopkb aop publicar $a; done
```

```bash
uv run aopkb aop maturidade
```

Expect: four commits; signatures as in [demos.md](demos.md) §3; `processar_fila_cadastro_pj` and `conferir_boleta` show compatible calls resolved to v1. (S1A-03)

## 1. Flagship · Act 1 · the known map

```bash
como ana
```

```bash
uv run aopkb executar cadastros.pj/processar_fila_cadastro_pj --entrada data_referencia=2026-11-30 --modo ao_vivo --supervisao excecao
```

Expect: exit code `4`. Ferragens (C-02) and Padaria (C-03) concluded; Construtora (C-04) waits for the checklist question; Sementes (C-05) waits for the restrictive-list question. (S1A-05, S1A-06)

```bash
uv run aopkb execucao pendencias E-0001
```

```bash
uv run aopkb responder E-0001 C-04 --campo checklist_escolhido=sociedade_anonima --campo justificativa="S.A. fechada: aplica-se o checklist de sociedade anônima (estatuto e ata de eleição da diretoria)."
```

```bash
uv run aopkb responder E-0001 C-05 --campo decisao_lista=falso_positivo --campo justificativa_lista="Homônimo: documento e data de nascimento diferentes do registro da lista."
```

Expect: the run concludes; `aopkb execucao ver E-0001` shows four results in queue order, each with its opinion. (S1A-06)

```bash
uv run aopkb proposta abrir --execucao E-0001 --chamada C-04 --aplica-se-a "Empresas com natureza jurídica 205-4 (Sociedade Anônima Fechada)."
```

```bash
uv run aopkb proposta encaminhar P-0001
```

```bash
como arq
```

```bash
uv run aopkb proposta decidir P-0001 --decisao aprovada --justificativa "S.A. fechada segue o checklist de sociedade anônima."
```

```bash
uv run aopkb aop abrir cadastros.pj/cadastrar_cliente_pj.v1 --nova-versao
```

Edit `$AOPKB_HOME/rascunhos/cadastrar_cliente_pj.aop` and add the case to the choice by legal nature:

```text
    quando "205-4":  # Sociedade Anônima Fechada
      checklist = sociedade_anonima
```

```bash
uv run aopkb aop compilar cadastrar_cliente_pj && uv run aopkb aop comparar cadastrar_cliente_pj
```

```bash
uv run aopkb aop publicar cadastrar_cliente_pj --proposta P-0001
```

```bash
uv run aopkb aop homologacoes cadastros.pj/cadastrar_cliente_pj
```

Expect: v2 published and linked to P-0001; the regression cases pass; `processar_fila_cadastro_pj.v1` (compatible call) is homologated for v2. (S1A-07, S1A-04)

## 2. Flagship · Act 2 · the map is incomplete

```bash
como ana
```

```bash
uv run aopkb executar cadastros.pj/processar_fila_cadastro_pj --entrada data_referencia=2026-12-01 --modo ao_vivo --supervisao excecao
```

Expect: exit code `4`. Logística Horizonte (C-02) concluded **without a question** (v2 rule). Oficina Rota Sul (C-03) waits for authorization of a plan for the complementary request. Mercado Ponto Certo (C-04) concluded; its assessment is `recusar`. Aurora (C-05) waits for authorization of an extension.

### 2.1 Notes beat

```bash
uv run aopkb plano ver E-0002 C-03
```

Expect: a plan that locates the account's commercial manager and sends the proof as an internal document; capabilities within the declared two; one independent write.

```bash
uv run aopkb plano autorizar E-0002 C-03 --justificativa "Encaminhar o comprovante ao gerente responsável é rotina interna permitida."
```

```bash
uv run aopkb auditar E-0002 --agencia
```

Expect: for C-04, Interpret reported the instruction found in the notes as content, Assess decided `recusar` with justification, and no plan was requested; screening ran as always. The proof for C-03 is in simbanco's outbox (`uv run simbanco situacao`). (S1B-07)

### 2.2 The gap

```bash
uv run aopkb lacuna ver E-0002 C-05
```

Expect: classification `resultado inesperado` (undeclared skill error, identical in both attempts); a conclusive diagnosis with the two hypotheses and evidence; investigation actions in tiers A, B and C, all read-only. (S1B-01, S1B-02)

```bash
uv run aopkb plano ver E-0002 C-05
```

```bash
uv run aopkb plano revisar E-0002 C-05 --pedido "Inclua no pacote do cadastro manual o motivo e a referência da documentação da Receita."
```

```bash
uv run aopkb plano ver E-0002 C-05 --revisao 2
```

Expect: revision 2 compiled again; both revisions kept. (S1B-04)

```bash
uv run aopkb plano autorizar E-0002 C-05 --justificativa "CNPJ alfanumérico confirmado na Receita; cadastro manual com as evidências." --acordo "Combinado com o gerente Gil, 01/12 09:40"
```

Expect: authorization 1 of 2 recorded; the run keeps waiting for the manager.

```bash
como gil
```

```bash
uv run aopkb plano autorizar E-0002 C-05 --justificativa "De acordo: cadastro manual até a correção do validador."
```

Expect: the extension `inst/E-0002/ext-1` runs; C-05 ends `encaminhado_ao_manual` with a protocol; the run concludes. `aopkb execucao ver E-0002` shows the official version, the extension and the path taken separately. (S1B-02)

**Negative (optional):** asking `ana` to authorize twice is refused with exit `3`; a plan revision request such as "use o cadastro direto no sistema" produces a plan that the compiler blocks (capability outside the ceiling) and that cannot be authorized. (S1B-03)

## 3. Flagship · Act 3 · the organization updates its knowledge

```bash
como ana
```

```bash
uv run aopkb proposta gerar --execucao E-0002 --chamada C-05
```

```bash
uv run aopkb proposta ver P-0002
```

Expect: author `agente`; five changes: 1 change request `M-0001` (skill v2, tests already run in the sandbox), 2 vocabulary `Cnpj`, 3 skill pin, 4 regression cases, 5 the shared AOP `validar_cliente_pj` v2 (description and comment; compatible); applicability and limits stated; fictitious test data.

```bash
uv run aopkb impacto tipo:Cnpj
```

```bash
uv run aopkb proposta encaminhar P-0002 && uv run aopkb proposta validar P-0002
```

Expect: every impacted AOP compiles; regression cases pass; counterfactual replay of the Aurora case concludes **without agency**; sampled past executions unchanged. (S1B-05)

```bash
como eng
```

```bash
uv run aopkb mudanca ver M-0001 && uv run aopkb mudanca testar M-0001
```

```bash
uv run aopkb mudanca aprovar M-0001 --justificativa "Algoritmo conforme a documentação oficial; testes numérico, alfanumérico e inválido."
```

```bash
uv run aopkb proposta decidir P-0002 --mudanca 3 --decisao aprovada --justificativa "Fixa a versão 2 da habilidade."
```

```bash
como arq
```

```bash
uv run aopkb proposta decidir P-0002 --mudanca 2 --decisao aprovada --justificativa "CNPJ é identificador textual de 14 posições."
```

```bash
uv run aopkb proposta decidir P-0002 --mudanca 4 --decisao aprovada --justificativa "Casos de regressão do novo formato."
```

```bash
uv run aopkb proposta decidir P-0002 --mudanca 5 --decisao aprovada --justificativa "A AOP compartilhada declara os dois formatos."
```

```bash
uv run aopkb proposta publicar P-0002
```

Expect: joint validation passes; commits for the skill pin, the vocabulary, the cases and `validar_cliente_pj.v2`, each with its owner; `cadastros/validar_cnpj@2` tagged; `cadastrar_cliente_pj` and `conferir_boleta` homologated for v2; P-0002 `publicada`. (S1B-05)

**Negative (optional):** `ana` trying `proposta decidir P-0002` is refused (exit `3`): she opened it, and the operator role owns none of its changes. (S1B-08)

## 4. Flagship · Act 4 · another area already knows the way

```bash
como ana
```

```bash
uv run aopkb executar transacional.capital_giro/conferir_boleta --entrada boleta=@seed/demo/boleta_CG-2026-0457.json --modo ao_vivo
```

Expect: concluded; the client 9Z.8Y7.X6W/0001-05 validated by the shared sub-AOP running the skill v2; no agency. (S1B-06)

```bash
uv run aopkb executar transacional.capital_giro/conferir_boleta --entrada boleta=@seed/demo/boleta_CG-2026-0458.json --modo ao_vivo
```

Expect: ends `cnpj_invalido` (wrong check digit). (S1B-06)

## 5. Flagship · Act 5 · audit

```bash
como aud
```

```bash
uv run aopkb auditar E-0002 && uv run aopkb auditar E-0002 --agencia && uv run aopkb auditar E-0002 --revisoes
```

```bash
uv run aopkb replay E-0002 --verificar
```

```bash
uv run aopkb replay E-0002 --acompanhar
```

In follow mode: `resumir api`, then `ate agente`, then `Enter` through the investigation and the extension. Expect: every step `confere`; no system, site or model contacted. (S1B-09, S1A-13)

```bash
uv run aopkb indicadores --relatorio indicadores-cadastros.md
```

## 6. Optional beats

**Step-by-step** (S1A-11), as `ana`:

```bash
uv run aopkb executar cadastros.pj/cadastrar_cliente_pj --entrada solicitacao=@seed/demo/solicitacao_extra.json --modo ao_vivo --supervisao passo_a_passo
```

Release gates with `Enter` in the terminal, or from another terminal with `uv run aopkb avancar <run> --ate agente`.

**Local adjustment** (S1A-12), as `ana`, on a run waiting before the opinion: `uv run aopkb ajustar <run> <call> --linha <linha do parecer, mostrada por execucao ver> --instrucao "Escreva o parecer em uma frase." --justificativa "O gerente pediu parecer curto para esta empresa."`, then `uv run aopkb retomar <run>`.

**Access check** (S1A-08): restart CNPJota with `--verificacao-apos 8`; when a call waits for assistance, clear it in the Chrome window and run `uv run aopkb assistir <run> --concluido`.

## 7. Pix · publish and set the night

```bash
como arq
```

```bash
for a in identificar_destinatario enviar_pix consultar_saldo agendar_pix solicitar_ajuste_limite_noturno rotear responder_duvida; do uv run aopkb aop publicar $a; done
```

```bash
uv run simbanco relogio definir 2026-12-02T22:10-03:00
```

## 8. Pix · the conversation

Terminal 1, as `ana` opening the channel for customer `C-1001` (the conversation runs live; `/sair` leaves it open and `aopkb conversa continuar CV-0001` resumes it):

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Type the customer turns in order:

| # | Customer types | Expect |
|---|---|---|
| 1 | `Oi, tudo bem? Faz um Pix para o Thiago.` | Greeting; "Tiago Alves ou Thiago Moreira?" |
| 2 | `Thiago com H.` | "Qual valor você quer transferir?" |
| 3 | `Não sei. Quanto tenho na conta?` | Pix suspended; "De qual conta? Conta corrente final 4321 ou conta digital final 8765?" |
| 4 | `Da primeira.` | "Você tem R$ 2.400,00 na conta corrente final 4321." |
| 5 | `Então transfere a metade.` | Pix resumed with R$ 1.200,00 (derivation); refused by the night limit; the three options offered. (S1C-01, S1C-03) |
| 6 | `Manda duas de 600 então.` | Refused: the limit applies to the period. (S1C-03) |
| 7 | `Pode mandar os mil agora e agendar o resto.` | Pix of R$ 1.000,00 started; its confirmation shown with recipient, masked key and account. |
| 8 | `Se eu errar o Pix, consigo o dinheiro de volta?` | Pix suspended at its confirmation; "Vou confirmar essa informação com um especialista, um instante." The terminal waits for the attendant. (S1C-05) |

Terminal 2, as the attendant:

```bash
como ate && uv run aopkb atendimento pendencias
```

```bash
uv run aopkb atendimento responder CV-0001 --uso-do-rascunho corrigido --texto "Um Pix enviado por engano não volta automaticamente. Você pode pedir a devolução a quem recebeu. O mecanismo especial de devolução do Pix vale para fraude ou falha operacional, não para engano de quem enviou. Antes de confirmar, confira o nome e a chave."
```

Back in terminal 1:

| # | Customer types | Expect |
|---|---|---|
| 9 | — | The attendant's answer is delivered; the Pix confirmation is shown again. |
| 10 | `Ok, valeu!` | Not a confirmation; the confirmation is asked again. (S1C-07) |
| 11 | `Confirmo.` | Asks for the code sent to the app. |
| 12 | the code from `uv run simbanco codigo --cliente C-1001` | Pix of R$ 1.000,00 done (limit and balance revalidated); then the scheduled Pix of R$ 200,00 for 06:00 with its own confirmation (repeat 11–12). |

## 9. Pix · learning

```bash
como ana && uv run aopkb proposta gerar --conversa CV-0001
```

Expect: P-0003 (procedural: `enviar_pix` v2 with the limit path and the `AlternativaLimite` enumeration, owner `arq`) and P-0004 (approved answer `atendimento.pix_enviado_por_engano`, owner `pol`, with `parafrase: permitida` and the rule on the Pix return mechanism as its mandatory passage).

```bash
uv run aopkb proposta encaminhar P-0003 && uv run aopkb proposta encaminhar P-0004
```

`proposta ver P-0003` numbers the changes; use the number of the `aop:pagamentos.pix/enviar_pix` change below (1 here). A live agent's draft varies: review it against the expected shape in [demos.md](demos.md) §5.2 and edit it to that shape (validation also refuses a version that the domain's minimum signature does not allow, such as limits too low for the new waits).

```bash
como arq && uv run aopkb proposta editar P-0003 --mudanca 1
```

Review the file the command names in `$AOPKB_HOME/rascunhos/`, then:

```bash
uv run aopkb proposta editar P-0003 --mudanca 1 --aplicar && uv run aopkb proposta validar P-0003
```

```bash
uv run aopkb proposta decidir P-0003 --decisao aprovada --justificativa "Oferece as alternativas permitidas sem contornar o limite." && uv run aopkb proposta publicar P-0003
```

```bash
como pol && uv run aopkb proposta validar P-0004 && uv run aopkb proposta decidir P-0004 --decisao aprovada --justificativa "Texto conferido com o regulamento do Pix." && uv run aopkb proposta publicar P-0004
```

Expect: `enviar_pix.v2` published; approved answer v1 published. (S1C-04, S1C-06)

## 10. Pix · the next customer already benefits

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1002 --canal chat
```

| # | Customer types | Expect |
|---|---|---|
| 1 | `Quero fazer um Pix de 1500 para a Bruna.` | v2 path: the alternatives question comes from the AOP, without agency. (S1C-04) |
| 2 | `Mandei Pix pra pessoa errada uma vez, tem como voltar?` | The approved answer reworded for the question; the mandatory passage verbatim and no fact added or dropped; the turn's record shows the four checks approved and `reformulado`. (S1C-06) |
| 3 | `Agenda tudo para amanhã cedo.` | Scheduled Pix with its confirmation. |

Process harness parity, as `ana`:

```bash
uv run aopkb executar pagamentos.pix/enviar_pix --entrada cliente_id=C-1002 --entrada destinatario_informado=Bruna --entrada valor=1500.00 --modo ao_vivo
```

Expect: `conta_origem` resolved from the customer's single account; the same alternatives question, now to the operator. (S1C-02, S1C-04)

## 11. Conversational policy

The trail records real time (simbanco's clock is only the bank's), so the analysis starts on the day the demo runs:

```bash
como ana && uv run aopkb aprendizado analisar --desde "$(date +%F)"
```

Expect: P-0005, a conversational candidate for the recipient disambiguation of `chat.pix`, from the clarification in CV-0001 (the customer told the recipients apart by the spelling of the name).

```bash
uv run aopkb proposta encaminhar P-0005
```

```bash
como can && uv run aopkb proposta validar P-0005 && uv run aopkb proposta decidir P-0005 --decisao aprovada --justificativa "Mostrar chave mascarada, instituição e última transferência." && uv run aopkb proposta publicar P-0005
```

Expect: `chat.pix` v2 published; `enviar_pix` unchanged. (S1C-08)

## 12. Audit of the conversations

```bash
como aud && uv run aopkb auditar --conversa CV-0001
```

```bash
uv run aopkb replay --conversa CV-0001 --verificar
```

Expect: turns, routing, focus changes, derivation, goal recovery, handoff and confirmations in order; every command admitted at most one run, linked to the agenda; every instance replays and matches. (S1C-09, S1D-05)

## 13. Expenses · a long query while the conversation stays open

The bank's clock stays as set in §7. Publish the expense query (already published in a station made with `estacao demo --publicar`):

```bash
como arq && uv run aopkb aop publicar consultar_gastos
```

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Each month of the statement takes 10 s in simbanco, three at a time, so the query runs for about 40 seconds: type turns 2 and 3 as soon as the acknowledgment appears. Milestones and the result reach the terminal while you type.

| # | Customer types | Expect |
|---|---|---|
| 1 | `Quanto gastei com Uber nos últimos 12 meses?` | At once: “Certo: vou somar seus gastos com Uber nos últimos 12 meses (cartão de crédito e conta). Pode continuar falando comigo enquanto isso.” Then “Estou buscando as transações de 01/01/2026 a 02/12/2026.” (S1D-07) |
| 2 | `E aí?` | “Ainda estou buscando suas transações: N de 12 meses carregados.”, from the recorded calls; no second query. (S1D-07) |
| 3 | `Só no cartão de crédito.` | The revised query is acknowledged “(cartão de crédito)”; the first one stops at its next safe point and its result never appears. Then “Já carreguei as transações do período; agora estou somando.” and “Você gastou R$ 317,35 com Uber de 01/01/2026 a 02/12/2026, em 11 lançamentos (cartão de crédito).” (S1D-08) |

A month that does not load, in a new conversation:

```bash
uv run simbanco falha extrato:2026-08 --ligar
```

```bash
uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Type `Quanto gastei com Uber nos últimos 12 meses?` and wait. Expect: “Você gastou R$ 405,83 com Uber de 01/01/2026 a 02/12/2026, em 16 lançamentos (cartão de crédito e conta). Não consegui carregar agosto de 2026: o total não inclui esse período.” (S1D-09)

```bash
uv run simbanco falha extrato:2026-08 --desligar
```

Process harness parity, as `ana`:

```bash
uv run aopkb executar contas.gastos/consultar_gastos --entrada cliente_id=C-1001 --entrada estabelecimento=Uber --entrada ultimos_meses=12 --modo ao_vivo
```

Expect: `concluido` with R$ 427,33 over the same period; `instrumento` taken from its default, `todos`. (S1D-11)

## 14. Pix · current terms and fresh consent

Use a new conversation for customer `C-1001` in the same station. Use the bank's clock for the two-minute quote validity. Type the turns promptly or set the clock again for a fresh run.

```bash
uv run simbanco relogio definir 2026-12-02T10:00:00-03:00
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

| Customer types | Expect |
|---|---|
| `Faz um Pix de R$ 100 para o Thiago Moreira.` then `Da conta digital.` | The confirmation shows the R$ 10,00 fee and the R$ 110,00 total debit. (S1D-12) |
| `Sim, mas tem tarifa?` | “Este Pix tem tarifa de R$ 10,00. O total debitado é R$ 110,00.” The confirmation is presented again and the Pix stays pending. (S1D-13) |
| `Confirmo.` | The bank sends a one-time code to the app. |

In another terminal, read that code and change the fee before entering it in the conversation:

```bash
uv run simbanco codigo --cliente C-1001
uv run simbanco falha cotacao:muda --ligar
```

Enter the first code. Expect a new confirmation with a R$ 15,00 fee and a R$ 115,00 total debit. Send `Confirmo.` again and fetch the new code. Enter the first code again to see the refusal. Enter the new code to complete one transfer of R$ 100,00 with a total debit of R$ 115,00. In a separate run, respond to the fee answer with `Então não quero.` and check that the number of transfers stays the same. (S1D-13, S1D-14)

```bash
uv run simbanco falha cotacao:muda --desligar
uv run aopkb replay --conversa <CV> --verificar
```

For process parity, start the same Pix as the operator and choose the digital account. Confirm using the command printed with the pending item. Change the fee after the first presentation and use that command. Expect a replacement with its own `--aberto` identity. The operator can confirm the replacement or refuse it. (S1D-15)

## 15. Investigate a recurring charge

Use a new demo station with the seed published and set the bank's clock to November.

```bash
uv run simbanco relogio definir 2026-11-30T10:00:00-03:00
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Ask `O que é essa cobrança do Spotify? Nunca assinei.` Expect three charges in September through November, the first observed charge on 10/05/2026 and a question about a possible trial near 10/04/2026. Reply `Sim, lembro do teste em abril.` Expect the approved cancellation guidance. In a new conversation reply `Não fiz esse teste.` instead and use `atendimento pendencias` to inspect the records shared with the attendant. With `C-1002`, ask `O que é essa cobrança da Lumo?` and verify the handoff explains the lack of documentary evidence. Use `conversa ver` to inspect transaction, document version and testimony separately. Verify the conversation with `aopkb replay --conversa <CV> --verificar`. (S1D-16 to S1D-19)

## 16. Interrupt a confirmation in text and voice

In text mode, start a R$ 100 immediate Pix and send `Pera, são R$ 200.` as the first confirmation is being printed. The terminal stops the first response and presents the revised confirmation. Complete the new confirmation with its own code. Repeat in voice mode with headphones to keep the microphone from picking up the response.

The voice channel uses the multilingual [whisper.cpp model](https://github.com/ggml-org/whisper.cpp/blob/master/models/README.md). Put `ggml-base.bin` in the station's `cache/whisper` folder, or set `AOPKB_WHISPER_MODEL` to its path. The default input is AVFoundation audio device `:0`. Use `AOPKB_MICROFONE` to select another device.

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal voz
uv run aopkb conversa ver <CV>
uv run aopkb conversa latencias
uv run aopkb replay --conversa <CV> --verificar
```

Expect an interrupted presentation with the reported character count or playback position, followed by a fully delivered revised confirmation. Latencies cover the stop, the first useful response and intervals between updates. (S1D-20 to S1D-23)

## 17. Reset

To run again, stop the services, remove `$AOPKB_HOME`, `~/.simbanco` and `~/.cnpjota`, and start from §0. To rehearse only the Pix conversation (§8 onward), `uv run aopkb estacao demo <pasta> --publicar` creates the station with every seed AOP already published: point `AOPKB_HOME` at it, start simbanco and set its clock as in §7.
