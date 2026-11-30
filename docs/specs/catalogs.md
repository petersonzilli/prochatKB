# Spec · Catalogs

The catalogs are the controlled vocabulary and capability registry that AOPs reference. Module: `catalog`. They are YAML files in the `base/` Git repository; each change is a commit by its owner. Requirements: KB-01 to KB-10, CMP-11, DEP-01, DEP-09.

## 1. Layout and ownership

```text
base/
  catalogos/
    comum/                      owned by the platform
      campos.yaml               platform types and fields (Avaliacao, Diagnostico, Roteamento, ...)
      recursos.yaml             platform resources (modelo, sandbox, conhecimento)
      integracoes.yaml          agentic integrations (agente.*) and platform retrievals
      funcoes.yaml              platform functions
      modelos.yaml              model resources and access paths
      dominios.yaml             business domains and subdomains
      papeis.yaml               roles
    <dominio>/                  owned by the domain
      campos.yaml  integracoes.yaml  recursos.yaml  guardrails.yaml  funcoes.yaml  fontes.yaml
      supervisao.yaml           supervision defaults and progression (process-harness.md)
      roteiros/<nome>.yaml      navigation scripts
  respostas/<dominio>/<id>.v<N>.yaml
  politicas_conversa/<canal>/<nome>.v<N>.yaml
  fontes/<fonte>/...            snapshots of authorized public sources
```

- Each folder identifies the domain that owns its items. An item's identifier is unique across folders for its kind.
- An item may be used by another domain only if marked `compartilhado: sim`. Its data remains subject to the applicable contract, access policy and data-class checks.
- Ownership by kind: vocabulary, sources and functions of a domain are maintained by its **architect**; integrations, resources, scripts and skills by its **engineering** (technical owner); guardrails, supervision defaults, approved answers and the criteria sources used by `avaliar` by its **policy owner**; conversation policies by the **channel owner**; every file in `comum/`, including `modelos.yaml` and `papeis.yaml`, by platform engineering.
- `aopkb catalogo publicar` commits only the files the active role owns, after validation.

## 2. Vocabulary (`campos.yaml`)

```yaml
tipos:
  Cnpj:
    texto:
      formato: '^[0-9]{14}$'          # 14 posições depois de retirar a pontuação
      normalizar: sem_pontuacao
    compartilhado: sim
  NaturezaJuridica:
    registro:
      codigo: Texto
      descricao: Texto
  Checklist:
    enum: [ltda, empresario_individual, sociedade_anonima, manual]
  Instrumento:
    enum: [todos, cartao_credito, conta]
    rotulos: {todos: cartão de crédito e conta, cartao_credito: cartão de crédito, conta: conta}
  Socio:
    registro:
      nome: Texto
      qualificacao: Texto
      documento: Texto?
  ClientePJ:
    registro:
      cnpj: Cnpj
      razao_social: Texto
      natureza_juridica: Texto
      natureza_descricao: Texto
      situacao: Texto
      data_abertura: Data
      quadro_societario: Lista[Socio]
    compartilhado: sim

campos:
  cnpj_informado:
    tipo: Texto
    significado: CNPJ como chegou na solicitação, antes de qualquer normalização.
    origem: solicitação do gerente comercial
    classe: interno
  cliente:
    tipo: ClientePJ
    significado: Empresa validada e conferida na Receita.
    origem: cadastros.comum/validar_cliente_pj
    classe: pessoal                   # traz nomes de sócios
    compartilhado: sim
  saldo:
    tipo: Saldo
    significado: Saldo disponível de uma conta, com o instante da consulta.
    origem: contas.consultar_saldo
    classe: sigilo_bancario
    validade: 1min
  conta:
    tipo: Conta
    significado: Conta do cliente escolhida para a operação.
    origem: entrada da execução
    classe: sigilo_bancario
    resolucao:
      candidatos: contas.listar_contas   # integração que lista as opções do cliente
      unica: usar                        # com uma só opção, usa sem perguntar
  instrumento:
    tipo: Instrumento
    significado: Por onde os gastos foram pagos; sem filtro, todos.
    origem: entrada da execução
    classe: interno
    padrao: todos                        # uma execução iniciada sem esta entrada usa este valor
```

- **Basic types:** `Texto`, `Inteiro`, `Decimal`, `Dinheiro`, `Data`, `DataHora`, `Duracao`, `Logico`, `Qualquer`.
- **Composites:** `enum`, `registro`, `Lista[T]`; `T?` marks a value that may be missing. A `texto` type adds a `formato` (regular expression after normalization) and a `normalizar` rule (`sem_pontuacao`, `maiusculas`, `aparar`).
- **Field keys:** `tipo`, `significado`, `origem` and `classe` are mandatory; `validade`, `resolucao`, `padrao` and `compartilhado` are optional.
- **Labels:** an `enum` or `registro` type may declare `rotulos`, how the customer reads each value or member (`cartao_credito: cartão de crédito`, `nome_exibicao: nome`). Dialogues, result templates and the router's view of a pending question use them; a value or member without a label is written as its name in words. Validation refuses a label for a value or member the type does not have.
- **Default:** `padrao` is the value a run takes when it starts without that input, in either harness; the run records the input with origin `padrao`. Validation refuses a default outside the field's type. A field with a default is never asked.
- **Data classes:** `publico`, `interno`, `confidencial`, `pessoal`, `sigilo_bancario`, from least to most restrictive. Every field declares its class. A type may declare `classe` too (`Cnpj: publico`, `Socio: pessoal`): a member path whose type declares a class carries that class; otherwise it carries its field's class ([compiler.md](compiler.md) §3.6).
- **Validity:** how long a value stays current after it was observed. A read after the validity is a stale read (see [executor.md](executor.md)).
- **Resolution:** how a harness finds candidates for a missing input: an integration that lists options, and what to do with a single candidate (`usar` or `confirmar`). The listing integration receives the run's `cliente_id` input when present, otherwise the requester's customer identity.

Domains use distinct catalog entries when their business models give a concept different meanings or rules. A shared contract specifies the types and field meanings it exposes. For cross-domain data, record how a field is obtained in `origem` and document the authoritative source where applicable, for example in the contract for the integration named by `origem`. A consumer uses the declared fields subject to their data class and validity.

In the Pix demo, Pagamentos consumes the `saldo` field defined by Contas. The field's `origem` is `contas.consultar_saldo`, and that integration names the simulated bank's Accounts service, `simbanco.contas`, as its resource.

**[1d] Meanings for routing (CNV-14).** Write `significado` in terms of the business role of the field. For example, the account to debit for a Pix and the account whose balance was observed may have the same type and different roles. The router receives these meanings and types for the inputs of eligible AOPs alongside their `nome` and `descricao`. A reference to an earlier result resolves to a particular entry and preserves its origin and validity (CNV-15).

### Platform types (`comum/campos.yaml`)

| Type | Fields | Produced by |
|---|---|---|
| `Avaliacao` | `decisao`, `justificativa`, `evidencias`, `alternativas` | `avaliar` |
| `Diagnostico` | `hipoteses`, `evidencias`, `lacuna`, `proximos_passos`, `conclusivo` | `diagnosticar`, emergent Diagnose |
| `EvidenciaRef` | `sha256`, `tipo`, `fonte`, `trecho` | every agentic node |
| `Roteamento` | `social` (`saudacao`, `agradecimento`, `despedida`), `comandos` (one to four `Comando`, in the customer's order) | the router |
| `Comando` | `ato`, `aop` or `candidatos` (two or more eligible AOPs when the customer did not say which), `alvo` (a task of the agenda that is not in focus), `valores` (a list of `ValorExtraido`), `referencias` | the router |
| `ValorExtraido` | `campo` and one of `texto`, `numero`, `opcao`, `referencia` (a context entry path), `derivacao` | the router |
| `Derivacao` | `operacao` (`fracao`, `percentual`, `soma`, `diferenca`, `igual`), `referencia`, `parametro` or `parametro_referencia` | Interpret in the conversational harness |
| `RascunhoResposta` | `texto`, `fontes`, `limitacoes` | answer drafting |

## 3. Integrations (`integracoes.yaml`)

```yaml
cadastros.validar_cnpj:
  via: skill
  skill: cadastros/validar_cnpj@1
  efeito: none
  acesso: leitura
  recurso: skills.cadastros
  entradas: {cnpj_informado: Texto}
  saidas: {cnpj: Cnpj, validacao: ValidacaoCnpj}
  tentativas: 1
  prazo: 10s
  concorrencia: 8
  resultado_incerto: repetir

cadastros.registrar_cliente_pj:
  via: gateway
  efeito: api
  acesso: escrita
  recurso: simbanco.cadastro
  entradas: {cliente: ClientePJ, checklist: Checklist, solicitacao: SolicitacaoCadastroPJ}
  saidas: {registro: RegistroCliente}
  tentativas: 3
  prazo: 30s
  concorrencia: 4
  resultado_incerto: repetir_com_chave
  idempotencia: chave
  escrita_independente: sim

pix.efetivar:
  via: gateway
  efeito: api
  acesso: escrita
  recurso: simbanco.pix
  entradas: {conta: Conta, chave: ChavePix, valor: Dinheiro}
  saidas: {comprovante_pix: ComprovantePix}
  tentativas: 1
  prazo: 20s
  concorrencia: 1
  resultado_incerto: conferir
  idempotencia: chave
  irreversivel: sim
```

| Key | Content |
|---|---|
| `via` | `gateway`, `navegador`, `modelo`, `local`, `skill`, `conhecimento` (the platform's knowledge index). |
| `efeito` | `none`, `api`, `browser`, `desktop`, `file`, `model`, `retrieve`, `interpret`, `assess`, `plan`, `diagnose`. |
| `acesso` | `leitura` or `escrita`. Diagnose may use only `leitura`. |
| `recurso` | The resource that enters the AOP's scope. |
| `entradas`, `saidas` | Typed contract. |
| `tentativas`, `prazo` | Defaults, which an AOP may reduce. |
| `concorrencia` | Maximum simultaneous calls in the station. |
| `resultado_incerto` | `repetir`, `repetir_com_chave`, `conferir` (check the effect first) or `pedir_conferencia` (ask a person). |
| `idempotencia` | `chave`: the executor sends a deterministic idempotency key. Mandatory for every write. |
| `irreversivel` | `sim` marks an effect that cannot be undone (money movement, external communication). +T rules apply. |
| `escrita_independente` | Each call writes its own record; allows the integration in a parallel loop. |
| `compensacao` | Optional AOP that undoes the effect, when one exists. |
| `roteiro` | For `via: navegador`, the navigation script. |
| `skill` | For `via: skill`, the skill and its version in the skills repository. |

**[1d] Priced operations (CNV-18).** A quote contract identifies the operation and its inputs, returns typed material terms including fee and total, and specifies its validity. The write contract uses the authorized quote and checks it for the same operation and terms before producing the effect. The result distinguishes an expired or changed quote from a successful write. Uncertain writes use the integration's recorded idempotency key and verification route.

`pix.cotar` returns `CotacaoPix` and `pix.efetivar` takes it as `cotacao`. The receipt carries the amount transferred, fee and total debit.

### Agentic integrations (`comum/integracoes.yaml`)

`agente.interpretar`, `agente.avaliar`, `agente.planejar` and `agente.diagnosticar` have `via: modelo`, effects `interpret`, `assess`, `plan`, `diagnose`, resource `modelo`, read access, and contracts filled per step by the compiler (`como`, `decisoes`, `devolve`). Generation integrations of domains (for example `modelo.redigir_parecer_cadastral`) have effect `model` and declare their typed output.

### Skills

A skill is domain code in the skills repository (`skills/<dominio>/<nome>/`) with a manifest (`skill.yaml`: contract, version, owner, entry point, tests), source and unit tests. The integration entry pins the version that runs (`skill: cadastros/validar_cnpj@1`). Changing the version is a catalog change by the technical owner, published only after the change request is approved and the dependents' regression tests pass ([learning.md](learning.md)). Skills run only in the sandbox ([integrations.md](integrations.md)).

## 4. Resources (`recursos.yaml`)

```yaml
receita.cnpjota:
  tipo: site
  descricao: Site da Receita para consulta de CNPJ (CNPJota).
  ao_vivo: http://cnpjota.localhost:8790
  controlado: "{controlado}/cnpjota"
  entrada: {segredo: cnpjota, pagina: Entre na sua conta, usuario: E-mail, senha: Senha, enviar: Entrar}
  classes: [publico, interno]
simbanco.cadastro:
  tipo: sistema
  descricao: Sistema cadastral do banco (simulado).
  ao_vivo: http://127.0.0.1:8791/cadastro
  controlado: "{controlado}/simbanco/cadastro"
  classes: [publico, interno, confidencial, pessoal]
skills.cadastros:
  tipo: skills
  descricao: Habilidades de código de Cadastros, executadas no sandbox.
  classes: [publico, interno, confidencial, pessoal]
```

- `tipo`: `sistema`, `site`, `arquivo`, `modelo`, `skills`, `fonte`, `processo`.
- Addresses per data mode; `{controlado}` is the gateway's fixture address.
- `entrada` declares site sign-in by a named secret.
- `classes`: data classes the resource may receive. The compiler checks every field sent.

## 5. Model resources (`comum/modelos.yaml`)

```yaml
recursos:
  modelo:
    agente: codex
    classes: [publico, interno, confidencial, pessoal, sigilo_bancario]
por_integracao:
  agente.interpretar: modelo
  modelo.redigir_rascunho_resposta: modelo
controlado: deterministico
```

- `agente`: the command-line agent that answers (`codex` or `devin`). `modelo` (optional) pins the agent's model; without it, the agent's default model answers.
- `classes` limits what may be sent to the resource; the compiler checks every field sent. The seed resource accepts every class: the agents run in an environment protected against data leakage and the model providers' contracts cover the data, so the router and the planner see the values and labels the customer sees. A station whose agent may not receive a class narrows the list, and every AOP that sends such a field is then refused at compile time (CMP-11). Secrets never reach a model, whatever the classes.
- `por_integracao` maps an integration to a resource; the default is `modelo`.
- In controlled mode the deterministic responder answers every model action.

## 6. Guardrails (`guardrails.yaml`)

```yaml
sem_dados_pessoais_em_texto_gerado:
  descricao: O texto gerado não traz e-mail, telefone, CPF nem nomes de pessoas recebidos nos dados enviados ao modelo.
  aplica_a: [model, interpret, assess, plan, diagnose]
  verificador: verificar_sem_dados_pessoais
nao_contornar_controle:
  descricao: Uma alternativa oferecida ao cliente nunca divide, adia ou disfarça uma operação para escapar de um limite ou controle.
  aplica_a: [plan]
  verificador: verificar_alternativas_sem_contorno
```

A verifier is a function that receives the output and the input of an attempt and returns `aprovado` and `motivo`. A guardrail without a verifier is recorded as declared and not verified.

## 7. Functions (`funcoes.yaml`)

```yaml
montar_cliente_pj:
  entradas: {cnpj: Cnpj, ficha: FichaReceita}
  saidas: {cliente: ClientePJ}
conferir_documentos:
  entradas: {solicitacao: SolicitacaoCadastroPJ, checklist: Checklist, quadro: "Lista[Socio]"}
  saidas: {pendencias_documentais: "Lista[Texto]"}
```

Functions are pure Python in the platform (`adapters.local`), versioned in their code. They read no clock, network, file or randomness.

## 8. Knowledge sources (`fontes.yaml`)

```yaml
conhecimento.procedimentos:
  descricao: POPs e normas internas de Cadastros.
  tipo: documentos
  integracao: conhecimento.pesquisar_documentos
  classificacao: interno
  autoridade: corporativa
  camada: B
  canais: [processo]
receita.cnpj_alfanumerico:
  descricao: Documentação oficial da Receita Federal sobre o CNPJ alfanumérico e o cálculo do dígito verificador.
  tipo: publico_oficial
  local: fontes/receita.cnpj_alfanumerico/
  origem: https://www.gov.br/receitafederal/pt-br/acesso-a-informacao/acoes-e-programas/programas-e-atividades/cnpj-alfanumerico
  classificacao: publico
  autoridade: oficial
  camada: B
  canais: [processo, conversa]
cadastros.consultas_leitura:
  descricao: Visões somente leitura do sistema cadastral.
  tipo: sql_leitura
  integracao: cadastros.consultar_sql_leitura
  classificacao: confidencial
  autoridade: operacional
  camada: C
  limites: {linhas: 200, tempo: 10s}
politica_pedidos_complementares:
  descricao: Regras para atender pedidos complementares em solicitações de cadastro.
  tipo: documentos
  local: fontes/politica_pedidos_complementares/
  classificacao: interno
  autoridade: corporativa
  camada: A
  uso: criterios
```

- `tipo`: `documentos`, `catalogo`, `casos` (past executions), `respostas`, `sql_leitura`, `publico_oficial`.
- `camada`: the investigation tier (A instance context, B authorized search, C active investigation).
- `autoridade`: `oficial`, `corporativa`, `operacional`; used to weigh evidence.
- `uso: criterios` marks a source that `avaliar` may use as criteria; it is owned by the policy owner.
- Public sources are snapshots in `base/fontes/`, with origin and retrieval date; the catalog may allow a read-only live fetch restricted to the source's domain.

**[1d] Retrieval scope (CNV-19).** A retrieval integration declares which sources it may query and for what purpose. Resolve the eligible sources from that contract, the actor's identity and permissions, the channel, the execution scope and the applicable data classes before ranking or returning passages. Each result retains its classification and must be eligible for its intended recipient, including a downstream model. A result carries a reference to the source and passage, source version, date, authority and provenance. Where applicable, the query and source contract distinguish effective dates and populations from the date the document was fetched. See [knowledge adapter](integrations.md#7-knowledge-adapter).

## 9. Approved answers (`respostas/`)

```yaml
resposta: atendimento.pix_enviado_por_engano
versao: 1
pergunta_canonica: Se eu fizer um Pix errado, consigo o dinheiro de volta?
variacoes:
  - Mandei Pix para a pessoa errada, como recupero?
  - Pix errado tem devolução?
texto: >
  Um Pix enviado por engano não é devolvido automaticamente. Você pode pedir a devolução
  ao destinatário. O mecanismo de devolução do Pix vale para casos de fraude ou falha
  operacional, não para engano de quem enviou. Antes de confirmar, confira o nome e a
  chave do destinatário.
fontes: [bcb.regulamento_pix, conhecimento.atendimento_pix]
classe: publico
canais: [conversa, processo]
vigencia: {de: 2026-12-01}
parafrase: permitida              # proibida: sempre literal
trechos_literais:
  - O mecanismo de devolução do Pix vale para casos de fraude ou falha operacional, não para engano de quem enviou.
dono: atendimento/politica
```

`parafrase` and `trechos_literais` are the policy owner's: whether the harness may reword the answer within bounds ([conversational-harness.md](conversational-harness.md) §7.1), and the passages any rewording keeps verbatim. Without `parafrase: permitida`, when the channel's policy does not allow it, or when a check fails, the answer is delivered verbatim. A new version replaces the old one for new conversations. (Example text is illustrative; real answers follow the bank's approved content.)

**[1d] Sourced answers and findings (CNV-19).** The source, scope, authority and effective version determine whether a passage supports the proposed finding. A public knowledge answer uses an eligible approved response. When that answer is unavailable, retrieved passages can ground a draft for the attendant to review. A procedural investigation may return sourced observations, hypotheses and limits as typed results. Actual customer transactions, balances and quotes come from their operational integrations.

## 10. Conversation policies (`politicas_conversa/`)

```yaml
politica: chat.pix
versao: 1
dono: atendimento/canal
perguntas:
  destinatario: "Encontrei {opcoes}. Qual deles?"
  valor: "Qual valor você quer transferir?"
  conta_origem: "De qual conta? {opcoes}?"
desambiguacao:
  destinatario: {mostrar: [nome_exibicao]}
confirmacoes:
  pagamentos.pix/enviar_pix: "Confirma um Pix de {valor} da {conta_origem.apelido} para {destinatario.nome_exibicao} ({destinatario.chave_mascarada})?"
resultados:
  pagamentos.pix/enviar_pix:
    concluido: "Pix de {comprovante_pix.valor} enviado para {destinatario.nome_exibicao}. Comprovante {comprovante_pix.id}."
    limite_excedido: "Esse valor passa do seu limite para este horário: até {limite.disponivel_agora} agora; o próximo período começa às {limite.proximo_periodo_inicio|hora}."
recuperacao:
  pagamentos.pix/enviar_pix:
    limite_excedido:
      oferta: "Posso: {opcoes}."
      contorno: "Não consigo dividir para passar do limite: o limite vale para o período. Posso seguir com uma das opções."
renderizacao:
  perguntas: modelo          # pode reescrever com naturalidade, sob guardrails
  confirmacoes: modelo_fixo  # sempre o modelo de texto acima, com os campos tipados
  respostas: parafrase       # reformula dentro dos limites; literal se a resposta proibir
  resultados: parafrase      # reformula o modelo de texto com as lacunas; a plataforma preenche os valores
  social: literal
parafrase:
  estilo: Tom cordial e direto, na segunda pessoa, sem gírias.
  maximo_caracteres: 600
  termos_proibidos: [garantimos, sem risco, com certeza, prometo]
conversa_social: {saudacao: "Oi! Tudo bem por aqui."}
```

Sections: `perguntas` (one per field, in the order the harness asks; `{opcoes}` lists the candidates), `desambiguacao` (the attributes each option shows), `confirmacoes` (per AOP), `resultados` (per AOP and outcome; slots read the instance's final values, with filters `hora`, `data`, `data_hora`, `moeda` and `mes`, which writes `2026-08` as `agosto de 2026`; a segment in brackets, `[ Não consegui carregar {resumo_gastos.meses_sem_dados|mes}.]`, appears only when each of its slots has a value), `recuperacao` (per AOP and outcome: the offer and the circumvention answer), `progresso` (per AOP, below), `renderizacao`, `parafrase`, and the channel's own texts in `conversa_social`, `atendimento` and `confirmacao_forte`. A channel's policies merge, `<canal>.geral` first; each policy is versioned, and a new version replaces the old one for new turns.

`renderizacao` takes `literal`, `modelo` (questions), `parafrase` (answers, results and errors, social messages) and `modelo_fixo`, the only value confirmations accept. `parafrase` bounds every rewording of the channel. Policies are rendering and strategy only. They never change an AOP's contract, controls or confirmation requirements.

**[1d] Presentation and progress (CNV-16, CNV-17, CNV-18).** Channel policies govern how the harness acknowledges a long task, which recorded business milestones it can report, and how it presents interrupted output and fresh confirmations. Text and voice may use different presentation strategies. A fixed confirmation for a priced operation includes the fee and total from the AOP's current presentation. Both channels present all required terms before accepting confirmation.

`termos.<aop>` gives the field holding the quote and fixed answers for a quote with and without a fee. An optional segment in a confirmation can use `|se_positivo` to include the fee and total only when the fee is positive.

```yaml
progresso:
  contas.gastos/consultar_gastos:
    confirmacao: "Certo: vou somar seus gastos com {estabelecimento} nos últimos {ultimos_meses} meses ({instrumento}). Pode continuar falando comigo enquanto isso."
    marcos:
      periodo_definido: "Estou buscando as transações de {periodo_extrato.de|data} a {periodo_extrato.ate|data}."
      transacoes_carregadas: "Já carreguei as transações do período; agora estou somando."
    andamento: "Ainda estou buscando suas transações: {feitos} de {total} meses carregados."
```

An AOP named in `progresso` is a long task for the channel ([conversational-harness.md](conversational-harness.md) §15.4). `confirmacao` acknowledges it once, from its inputs, before its first step runs. `marcos` maps the AOP's checkpoint names to the text reported when the run records that checkpoint; slots read the inputs and the state recorded with the checkpoint. `andamento` answers a status request while the run is in a loop, with `{feitos}` and `{total}` counted from the loop's recorded calls; otherwise the status is `conversa_social.em_andamento`. A checkpoint the policy does not name is never reported.

## 11. Domains and roles

`comum/dominios.yaml` lists business domains and their subdomains. `comum/papeis.yaml` defines the role names: `operador`, `gerente`, `arquiteto`, `engenharia`, `politica`, `canal`, `atendente`, `auditoria`. From phase 2, user role assignments are scoped to domains by the [governance rules](governance.md#7-domains-2).

## 12. Navigation scripts (`roteiros/`)

A script describes how to perform a business action on a site: the steps `abrir`, `conferir`, `ler`, `repetir_por_pagina`, with values substituted by `{nome}` or `{nome|filtro}`; reading is done over the page's visible text; `objetivo` is given to the agent layer; `agente` caps the agent layer (`max_acoes`, `prazo`); `dominios_permitidos` bounds navigation. The full contract is in [integrations.md](integrations.md).

## 13. Validation

`aopkb catalogo validar` (and every station start) checks: referenced types exist; every field has type, meaning, origin and class; every integration points to existing types, resources, scripts and skill versions; every write declares idempotency; every function and verifier exists in code; every source has an integration or a local snapshot; every answer cites existing sources and contains each of its mandatory passages; confirmations render only as `modelo_fixo`; every cross-domain reference targets a shared item; identifiers are unique per kind across folders. An inconsistent catalog is never published.


For scoped retrieval, the integration declares `fontes`, `finalidade` and `modelo_destino`. The source declares its permitted `canais`, `papeis`, `finalidades` and `classificacao`. The voice policy inherits the published chat policies and overrides the short prompts it needs. `apresentacao.segundos_por_palavra` sets the terminal pace.
