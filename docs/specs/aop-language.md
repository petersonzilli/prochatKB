# Spec · Structured Portuguese (AOP language)

Structured Portuguese is the form in which architects read and maintain AOPs, in which the agent writes plans, and in which operators read the plans they authorize. This document defines its syntax. Module: `language`. Meaning checks are in [compiler.md](compiler.md); the compiled form is in [blueprint.md](blueprint.md); names come from [catalogs.md](catalogs.md).

Requirements: AOP-01 to AOP-10, AGT-01, AGT-02, HUM-03 to HUM-06, CNV-07.

## 1. Design principles

1. **One form for each thing.** The text has a canonical form. The application rewrites every draft in that form when it compiles, like a code formatter. This guarantees a lossless round trip and stable line numbers.
2. **Few instructions, one shape.** An instruction is `target = verb object`, optionally followed by `:` and an indented block of options.
3. **Names come from the catalogs.** Fields, types, integrations, functions, guardrails, sources, roles and authority levels are never defined in an AOP; an AOP only uses them. Field types are never repeated in the AOP.
4. **No free Portuguese as an instruction.** Free text appears only inside quotes (questions, objectives, instructions to models) and in comments.
5. **Comments carry objectives.** The comment above a non-trivial step states what the step must achieve. The agent and the human supervisor read it.

## 2. File structure

A file has a header and a body, in this order, separated by one blank line. Indentation is two spaces; tabs are an error. A draft has the extension `.aop`.

```text
aop: cadastros.comum/validar_cliente_pj
versao: 1
nome: Validar cliente PJ
descricao: Valida o CNPJ informado, consulta a situação cadastral na Receita e devolve o cliente conferido.
compartilhada: sim
canais: processo
entradas: cnpj_informado
saidas: cliente
desfechos: cnpj_invalido (recusa), empresa_inapta (recusa)
recursos: skills.cadastros, receita.cnpjota
limites:
  tempo_maquina: 3min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  # Normalizar o CNPJ informado e conferir os dígitos verificadores.
  cnpj, validacao = executar cadastros.validar_cnpj:
    com: cnpj_informado = cnpj_informado
    tentativas: 2
    prazo: 10s

  se nao validacao.valido:
    encerrar como cnpj_invalido

  # Confirmar na Receita que a empresa existe e está ativa.
  ficha = executar receita.consultar_cnpj:
    com: cnpj = cnpj
    pos_condicao: nao ficha.encontrado ou ficha.cnpj == cnpj
    tentativas: 3
    prazo: 45s

  se nao ficha.encontrado:
    encerrar como cnpj_invalido

  se ficha.situacao != "ATIVA":
    encerrar como empresa_inapta

  cliente = calcular montar_cliente_pj com cnpj = cnpj, ficha = ficha
  devolver cliente
```

## 3. Header

Keys appear in this order. Keys marked * are mandatory.

| Key | Content |
|---|---|
| `aop` * | Identifier without version: `dominio.subdominio/nome`. |
| `versao` * | Integer. |
| `nome` * | Readable name. |
| `descricao` * | One sentence, used for discovery and routing. |
| `compartilhada` | `sim` lets other domains call this version. Default `nao`. |
| `canais` | Harnesses that may start this AOP: `processo`, `conversa`. Default `processo`. A sub-AOP that is only called needs no channel. |
| `entradas` * | Fields read from the caller, or `nenhuma`. |
| `saidas` * | Fields returned on every completion path, or `nenhuma` when every path ends with `encerrar como`. |
| `saidas_condicionais` | Fields returned only on some paths. |
| `desfechos` | Outcomes besides the implicit `concluido`, each with its class in parentheses: `recusa` (business refusal) or `encaminhado` (handed off). Outcomes that can rise from called AOPs are declared too. |
| `recursos` * | Resources used by the AOP and by the AOPs it calls, or `nenhum`. |
| `guardrails` | Guardrails the AOP declares. |
| `invariantes` | Named boolean expressions that must hold after every step whose reads are resolved. |
| `alcadas` | Each authority level and the roles that hold it. `operador, gerente` means any of them; `operador + gerente` means both, by distinct users. |
| `agencia` | Emergent-agency policy (section 9). |
| `limites` * | `tempo_maquina`, `espera_humana` and `chamadas_de_modelo`; optionally `tokens_de_modelo`. Ceilings the compiler checks. |

**[1d] Discoverability (CNV-14).** Describe the business goal and what the AOP delivers in terms a requester would use. Distinguish nearby tasks when the difference matters, such as sending a Pix now and scheduling one for later. The router receives `nome`, `descricao` and the declared inputs with their catalog types and meanings for eligible AOP versions. The publication and authorization rules govern eligibility.

**[1d] Channel boundary (CNV-16).** Publish a procedure under `conversa` for the conversational harness. The channel's policy governs its availability in text and voice. The harness supplies text or typed inputs and reads typed results from the same published procedure. The channel adapters handle the audio and how a response is presented.

## 4. Body instructions

### 4.1 Actions

| Instruction | Effect | Use |
|---|---|---|
| `campo = executar <integração>` | The integration's effect | Invokes an integration (API, browser, file, model generation, skill). |
| `campo = buscar <integração>` | `retrieve` | Invokes a retrieval integration: returns items from a source without calling a model. |
| `campo = calcular <função> com <argumentos>` | `none` | Invokes a registered pure function. |
| `campo = <expressão>` | `none` | Copies or compares values. |

Several outputs use `campo_a, campo_b = executar ...`; targets match the contract outputs in order.

Options of `executar` and `buscar`, in this order:

| Option | Meaning |
|---|---|
| `com` | Arguments, `parametro = expressão`. In the short form it may sit on the instruction line. |
| `instrucao` | Quoted text sent to the model. Only for integrations with effect `model`. |
| `pre_condicao` | Expression that must hold before the action runs. |
| `pos_condicao` | Expression that must hold after the action. Mandatory for browser actions. |
| `ajustavel` | Authority level that allows a local adjustment of `instrucao`. Only for model actions. |
| `tentativas` | Maximum attempts. Default from the integration. |
| `prazo` | Timeout of each attempt. Default from the integration. |
| `ao_esgotar` | What to do when attempts are exhausted: `pausar` or `encerrar como <desfecho>`. Default `pausar`. |

**[1d] Retrieval-augmented generation (CNV-19).** Use `buscar` to retrieve authorized passages under a catalog contract. Follow it with an explicit model action when the task requires a synthesis. The AOP controls which passages the model receives and how to handle insufficient evidence. Return source references and limitations with generated findings. A business fact such as the balance observed now or the fee quoted for a particular Pix comes from the AOP's authorized operational integration. A document can explain the rule that applies to it. See [knowledge sources](catalogs.md#8-knowledge-sources-fontesyaml) and the [knowledge adapter](integrations.md#7-knowledge-adapter).

### 4.2 Agentic nodes

Agentic nodes use a model through the platform's agentic integrations (`agente.interpretar`, `agente.avaliar`, `agente.planejar`, `agente.diagnosticar`), so the AOP declares the model resource in `recursos`. Each produces structured output validated against a vocabulary type. A model's output is information or a proposal; it never authorizes anything.

**Interpret.** Extracts structured information, ambiguities and references from free text or evidence.

```text
pedidos = interpretar solicitacao.observacoes:
  objetivo: "Identificar pedidos do solicitante além do cadastro, sem executar nenhum deles."
  como: PedidosComplementares
  tentativas: 2
  prazo: 1min
```

Options: `objetivo` *, `como` * (output type), `com` (extra context fields), `pos_condicao`, `ajustavel`, `tentativas`, `prazo`, `ao_esgotar`.

**Assess.** Evaluates a situation under authorized criteria and returns one of the allowed decisions with justification, evidence and alternatives. Output type `Avaliacao`: `decisao`, `justificativa`, `evidencias`, `alternativas`.

```text
avaliacao = avaliar pedidos:
  objetivo: "Decidir se os pedidos podem ser atendidos pela agência dentro das regras."
  criterios: politica_pedidos_complementares
  decisoes: atender, recusar, encaminhar
  com: cliente = cliente
```

Options: `objetivo` *, `criterios` * (a knowledge source of the catalog), `decisoes` * (the allowed values of `decisao`), `com`, `tentativas`, `prazo`, `ao_esgotar`.

**Plan.** Generates a body in Structured Portuguese that achieves the objective using only the listed capabilities; the body is compiled, shown to the authority level, and, once authorized, runs as an ephemeral AOP whose outputs are written to the targets.

```text
atendimento_pedidos = planejar:
  objetivo: "Atender os pedidos complementares aprovados na avaliação."
  com: pedidos = pedidos, cliente = cliente, comprovante = comprovante
  devolve: atendimento_pedidos
  capacidades: cadastros.localizar_gerente_responsavel, comunicacao.enviar_documento_interno
  autorizacao: autorizar_pedido_complementar
  limites: tempo_maquina 5min, chamadas_de_modelo 4
  prazo: 24h
  ao_recusar: seguir com atendimento_pedidos = nao_atendido
```

Options: `objetivo` *, `com` * (the plan's inputs), `devolve` * (the plan's outputs), `capacidades` * (integrations, functions and AOPs the plan may use: the scope ceiling), `autorizacao` * (authority level), `limites` (bounds of the plan), `prazo` (authorization wait), `ao_recusar` and `ao_expirar` (handling when not authorized).

**Diagnose.** Runs a bounded read-only investigation and returns a `Diagnostico`: `hipoteses`, `evidencias`, `lacuna`, `proximos_passos`, `conclusivo`.

```text
diagnostico = diagnosticar divergencia:
  objetivo: "Explicar a divergência de valor entre a boleta e o registro da operação."
  com: boleta = boleta, operacao = operacao
  fontes: transacional.historico_operacoes, transacional.boletas_recebidas, conhecimento.procedimentos
  orcamento: tempo_maquina 10min, chamadas_de_modelo 15, acoes 25
```

Options: `objetivo` *, `com` *, `fontes` * (knowledge sources and read-only integrations allowed), `orcamento` *.

### 4.3 Calls

```text
campo = chamar <dominio.subdominio/nome>.v<N> com parametro = expressão, ...
campo = chamar <dominio.subdominio/nome>.v<N>+ com parametro = expressão, ...
```

`.vN` pins the version. `.vN+` follows the latest version homologated as compatible for this caller, starting at N; the version is resolved when the instance starts and recorded. Parameters are the callee's inputs; targets are its outputs, in contract order.

**[1d] Tasks and calls (CNV-15).** Use `chamar` for a dependency defined by the procedure. It creates a child call in the same execution. If the customer asks for a separate task while the procedure is waiting, the conversational harness starts an independent execution on its agenda. The harness can resolve a reference to one of that task's declared results and supply it to the resumed execution through a declared input or interrupt field.

### 4.4 Interrupts

```text
solicitar a <papel | solicitante | atendente>:
  pergunta: "<texto>"
  mostrar: <campo>, <campo>
  campos: <campo>, <campo>
  escolher_de: <lista>
  alcada: <nível>
  prazo: <duração>
  ao_expirar: <tratamento>
```

- `campos` are the return fields, validated against their catalog types, and written to the call's state.
- `escolher_de` restricts the single return field to one element of a list (disambiguation).
- `solicitante` is whoever started the instance, in its channel: an operator in the process harness, the customer in a conversation. It needs no `alcada`.
- `ao_expirar` accepts `pausar`, `encerrar como <desfecho>` or `seguir com <campo> = <literal>, ...`.

### 4.5 Confirmation

```text
confirmar com solicitante:
  mostrar: valor, destinatario.nome_exibicao, destinatario.chave_mascarada, conta_origem.apelido, cotacao_pix.tarifa, cotacao_pix.total
  autenticar: sim
  prazo: 5min
  ao_expirar: encerrar como nao_confirmado
  ao_recusar: encerrar como cancelado
```

Shows critical parameters and waits for an explicit, typed confirmation from the requester. `autenticar: sim` requires the channel's strong confirmation. A social message, a vague reply or silence is never a confirmation. Writes nothing; on refusal or expiry it applies the handling.

**[1d] Material terms (CNV-18).** Declare in `mostrar` the values that determine what the requester authorizes. A priced transfer includes the amount, recipient, source account, applicable fee and total debit. The AOP obtains those values from its operational contract and the write uses the same valid quote. Consent applies to the complete presentation of those terms. If the quote expires or its material terms change, the operation needs a fresh presentation and confirmation before the write. The AOP and integration contracts enforce the authorized terms for either harness. The [conversational harness](conversational-harness.md) additionally handles interruptions and questions during delivery.

### 4.6 Control flow

```text
se <condição>:
  ...
senao se <condição>:
  ...
senao:
  ...

escolher conforme <expressão>:
  quando <valor>, <valor>:  # comentário do caso
    ...
  outro:
    ...

repetir ate <condição>, no maximo <N> vezes:
  ...
ao_esgotar: <tratamento>

<lista> = para cada <item> em <lista de origem>, no maximo <N> itens, em paralelo ate <K>:
  ...
  coletar <campo>
```

- `escolher conforme` follows the case listing the expression's value. A case lists literals or enumeration values; a value appears in one case only. `outro` is mandatory and last: it states what to do with what the cases do not cover yet. Adding a learned rule is adding a value to a case, or a new case.
- `se` is for logical conditions; `escolher` is for following a path by value.
- `repetir` runs the block at least once and stops when the condition holds or at the cap; `ao_esgotar` follows at the same level, default `pausar`.
- `para cada` runs the block once per item, each iteration with its own state that reads outer fields but never writes them. `coletar` forms the output list in the source order. `em paralelo ate K` is optional; the compiler proves independence first. `no maximo` is mandatory in both loops.

### 4.7 Checkpoint, return and end

```text
checkpoint "<nome>"
devolver <campo>, <campo>
encerrar como <desfecho>
```

`checkpoint` records the call's state under a name. `devolver` ends the call with `concluido`. `encerrar como` ends it with another declared outcome, which rises to the caller. Inside `para cada`, it ends only that iteration and the list records the outcome in the item's place.

**[1d] Milestones (CNV-17).** A checkpoint is also a business milestone: a channel policy that names it in `progresso` reports it to the customer when the run records it ([catalogs.md](catalogs.md) §10). Name checkpoints for what the customer would recognize as done (`periodo_definido`, `transacoes_carregadas`), and place them where that is true.

**[1d] Reusable results (CNV-15).** Declare the fields another task or requester needs. Returned values keep their types and provenance, including the observation time and validity where applicable. The conversational harness records an authorized result as a reference to a particular execution and result field. For example, a balance carries the identity of the account and the time of observation.

## 5. Expressions

| Element | Form |
|---|---|
| Field | `cliente`, `cliente.natureza_juridica` |
| Text | `"ATIVA"` |
| Number, date, duration | `3`, `1200.00`, `2026-11-27`, `30s`, `5min`, `24h` |
| Logical | `verdadeiro`, `falso` |
| Enumeration value | `ltda` |
| Comparison | `==`, `!=`, `<`, `<=`, `>`, `>=` |
| Membership | `x em lista` |
| Logic | `e`, `ou`, `nao` |
| Functions | `vazio(x)`, `tamanho(x)` |

There is no arithmetic in expressions: calculations go to `calcular` with a catalog function. A condition reads only fields of the state; a decision that depends on a model is first produced by an agentic node and then read. In `seguir com`, values are literals.

## 6. Comments

- A comment starts with `#`. Comment lines directly above an instruction or a header key belong to it.
- A comment at the end of a `quando` line belongs to that case. It is the only end-of-line comment.
- A comment that precedes nothing is an error.
- Comments are kept in the blueprint and return to the same place in the text.

## 7. Canonical form

The printer always produces: header keys in the table's order; two-space indentation; one blank line between header and body; one blank line before and after every multi-line instruction (`se`, `escolher`, `repetir`, `para cada`, `solicitar`, `confirmar`, agentic nodes and actions with an options block), except at the start or end of a block; a step's comment right above it; options in the order of this document; `com` on the instruction line when the whole instruction fits in 100 columns and has no other option. Line numbers cited in errors, the trail and replay always refer to the canonical form.

## 8. Plans and ephemeral AOPs

A plan generated by Plan, an investigation recorded by Diagnose and an instance extension are written in the same language, with identifiers in the instance namespace:

```text
aop: inst/E-0002/ext-1
versao: 1
nome: Verificar CNPJ na Receita e encaminhar ao cadastro manual
descricao: Confirma a existência do CNPJ informado pela pesquisa da Receita e entrega o caso ao cadastro manual com as evidências.
entradas: solicitacao, diagnostico
saidas: nenhuma
saidas_condicionais: protocolo
desfechos: encaminhado_ao_manual (encaminhado), cnpj_invalido (recusa)
recursos: receita.cnpjota, processo_manual
limites:
  tempo_maquina: 3min
  espera_humana: 0s
  chamadas_de_modelo: 0

passos:
  fichas = executar receita.pesquisar_cnpj:
    com: termo = solicitacao.cnpj_informado
    tentativas: 2
    prazo: 45s

  se tamanho(fichas) != 1:
    encerrar como cnpj_invalido

  protocolo = executar manual.entregar_caso:
    com: caso = solicitacao, evidencias = diagnostico.evidencias, motivo = "CNPJ alfanumérico confirmado na Receita; validador legado não suporta o formato."
    tentativas: 3
    prazo: 30s

  encerrar como encaminhado_ao_manual
```

An ephemeral AOP is never published; it lives in the trail. Learning may promote it to the library, where it receives a regular identifier after review.

## 9. Emergent-agency policy

```text
agencia:
  emergente: permitida
  capacidades: receita.pesquisar_cnpj, receita.consultar_cnpj, manual.entregar_caso
  autorizacao: autorizar_extensao
  investigacao: tempo_maquina 10min, chamadas_de_modelo 20, acoes 30
```

- `emergente`: `permitida` or `desligada` (default `desligada`). When off, an unexpected result or gap pauses the call for the operator.
- `capacidades`: the scope ceiling of any plan proposed for this AOP's calls. Plans may also call published AOPs listed here.
- `autorizacao`: the authority level that authorizes an extension. In the conversational channel, emergent plans are limited to selecting AOPs published for the channel.
- `investigacao`: the Diagnose budget.

## 10. Syntax errors

Every error states code, line, excerpt and suggestion, in Portuguese:

```text
L007 · linha 24 · instrução desconhecida "consulte"
  consulte receita.consultar_cnpj com cnpj = cnpj
  ^^^^^^^^
As instruções são: executar, buscar, calcular, interpretar, avaliar, planejar, diagnosticar,
chamar, solicitar, confirmar, se, escolher, repetir, para cada, checkpoint, devolver, encerrar.
Você quis dizer "executar"?
```

| Code | Error |
|---|---|
| L001 | Mandatory header key missing. |
| L002 | Unknown or repeated header key. |
| L003 | Invalid indentation or tab. |
| L004 | AOP identifier out of format. |
| L005 | Choice without `outro`, `outro` not last, or malformed case. |
| L006 | Value repeated in a choice. |
| L007 | Unknown instruction. |
| L008 | Unknown or repeated option in an instruction. |
| L009 | Loop without `no maximo`. |
| L010 | `para cada` without `coletar`, or `coletar` outside `para cada`. |
| L011 | Call without version. |
| L012 | Comment that precedes nothing. |
| L013 | Invalid expression. |
| L014 | Instruction after `devolver` or `encerrar` in the same block. |
| L015 | Agentic node without its mandatory options. |
| L016 | Outcome without class, or unknown class. |
| L017 | `escolher_de` with more than one return field. |
| L018 | Malformed `agencia` or `alcadas` block. |
