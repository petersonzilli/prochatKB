# Especificação · Catálogos e integrações

Este documento define os catálogos e as quatro vias de contato com o mundo: gateway, navegador (CUA), modelo de linguagem e cálculo local. Os módulos são `catalog`, `adapters` e `gateway`. O executor está em [executor.md](executor.md).

Regras atendidas: INT-01 a INT-06, INT-36 a INT-42, INT-53.

## Catálogos

Os catálogos são arquivos YAML em `base/catalogos/`, versionados no mesmo repositório Git dos blueprints (INT-06). Os catálogos iniciais do MVP ficam em `seed/catalogos/` no repositório de código.

### Campos (`campos.yaml`)

```yaml
tipos:
  Rota:
    enum: [bombeiros, perfil_basico, registro_profissional, manual]
  Empresa:
    registro:
      cnpj: Cnpj
      razao_social: Texto
      data_abertura: Data
      municipio: Texto
      uf: Uf
      cnae_principal: Texto?        # "?" indica que pode faltar
      cnae_descricao: Texto?
campos:
  empresa:
    tipo: Empresa
    significado: Uma empresa do recorte, com os dados coletados na listagem.
    origem: cadastro.listar_empresas
  rota:
    tipo: Rota
    significado: Encaminhamento de análise escolhido para a empresa.
    origem: escolha pelo CNAE principal ou decisão do operador
```

- Tipos básicos: `Texto`, `Inteiro`, `Decimal`, `Data`, `DataHora`, `Duracao`, `Logico`, `Cnpj`, `Uf`.
- Tipos compostos: `enum`, `registro`, `Lista[T]`. `T?` indica valor que pode faltar.
- Todo campo tem `tipo`, `significado` e `origem` (INT-02).

### Integrações (`integracoes.yaml`)

```yaml
cadastro.consultar_cnpj:
  via: gateway
  efeito: api
  acesso: leitura
  recurso: cnpjota
  entradas: {cnpj: Cnpj}
  saidas: {ficha: Ficha}
  tentativas: 3
  prazo: 30s
  concorrencia: 1
  resultado_incerto: repetir       # leitura: repetir é seguro
```

| Chave | Conteúdo |
| --- | --- |
| `via` | `gateway`, `cua`, `modelo` ou `local`. |
| `efeito` | `api`, `browser`, `model`, `file` ou `none`. |
| `acesso` | `leitura` ou `escrita`. Usado pela verificação de paralelismo. |
| `escrita_independente` | Só em `acesso: escrita`. Declara que cada chamada grava um registro próprio, sem afetar as outras. Permite a integração em um laço paralelo (D-47). |
| `recurso` | O recurso externo que a integração usa. É o que entra no escopo das AOPs. |
| `entradas`, `saidas` | Contrato tipado. |
| `tentativas`, `prazo` | Padrões, que uma AOP pode reduzir. |
| `concorrencia` | Máximo de chamadas simultâneas. |
| `resultado_incerto` | `repetir`, `conferir`, `repetir_com_chave` ou `pedir_conferencia` (INT-32). |
| `roteiro` | Só em `via: cua`. Nome do roteiro de navegação. |

### Agentes

O catálogo `agentes.yaml` está descrito em "Modelo de linguagem".

### Recursos (`recursos.yaml`)

```yaml
cnpjota:
  descricao: CNPJota, site de consulta de CNPJ.
  ao_vivo: http://cnpjota.localhost:8790
  controlado: "{controlado}/cnpjota"
  entrada:
    segredo: cnpjota             # nome do segredo da estação
    pagina: Entre na sua conta   # texto que identifica a página de entrada
    usuario: E-mail              # rótulo do campo do usuário
    senha: Senha                 # rótulo do campo da senha
    enviar: Entrar               # nome do botão
```

Cada recurso tem o endereço de cada modo de dados. `{controlado}` é o endereço do conjunto controlado no gateway. Um recurso sem endereço, como `modelo`, é acessado por um adaptador próprio.

`entrada` é opcional. Ela declara que o site exige conta e como entrar nele (ver "Entrada em site com conta"). O catálogo cita o segredo só pelo nome.

O recurso `cnpjota` é o site do serviço local descrito em [cnpjota.md](cnpjota.md). O recurso `cnpj_biz` e o roteiro `cnpj_biz.listar_empresas` continuam no catálogo como opção, sem integração que os use e sem endereço no modo controlado (D-54).

### Guardrails (`guardrails.yaml`)

```yaml
sem_dados_pessoais_no_resumo:
  descricao: O texto gerado não traz e-mail, telefone, CPF nem o nome de uma pessoa que veio nos dados enviados ao modelo.
  aplica_a: model
  verificador: local.sem_dados_pessoais     # opcional
```

Um verificador é uma função local que recebe `saida`, o que o modelo devolveu, e `entrada`, o que foi enviado a ele, e devolve `aprovado` e `motivo`.

### Domínios (`dominios.yaml`)

Lista os domínios e subdomínios, o arquiteto responsável e os papéis reconhecidos.

### Validação

`catalog` confere (`aopkb catalogo validar`, e toda vez que a estação é montada): tipos referenciados existem, todo campo tem significado e origem, toda integração aponta para tipos e recursos existentes, todo roteiro citado existe e tem o mesmo contrato da integração, todo cálculo local tem versão e todo verificador citado existe.

## Porta de integração

Toda via implementa a mesma porta, definida em `core`:

```python
class IntegrationPort(Protocol):
    async def invoke(self, request: ActionRequest) -> Observation: ...
```

- `ActionRequest` traz: integração, entradas validadas, instrução (se houver), guardrails em vigor, prazo, chave de idempotência, modo de dados e um canal para registrar eventos de `cua_action`.
- `Observation` traz: resultado (`ok`, `falha`, `prazo` ou `assistencia`, quando a ação precisa do operador na janela), saída tipada, evidências, marca de parcial, ponto de retomada e medidas (duração, caracteres).
- Um adaptador nunca lança exceção para falha esperada. Ele devolve uma observação com `falha` e o motivo.

## Modos de dados

| Modo | Fonte | Uso |
| --- | --- | --- |
| `ao_vivo` | O CNPJota, com a base da Receita Federal, e o documento real dos Bombeiros. | Demonstração ao vivo. |
| `controlado` | Um site e um documento fictícios, gerados de `controlado/dados.yaml` no mesmo formato de texto dos reais e servidos pelo gateway. | Testes, demonstração de aprendizado e cenários de falha. |

O modo é uma entrada da execução e fica gravado em `run_started`. Os roteiros, os contratos e as AOPs são os mesmos nos dois modos. Só o endereço base de cada recurso muda, e ele vem do catálogo `recursos.yaml`.

- O conjunto controlado fica em `seed/controlado/` no repositório de código. O comando `iniciar` o copia para `~/.aopkb/controlado/` (D-40).
- O gateway serve o conjunto em `/controlado/<recurso>/...`.
- O modo controlado tem um **interruptor de falha**: `aopkb controlado falha <recurso> --ligar` faz o recurso ficar sem resposta. É assim que o cenário MVP-D é comprovado. A chave `verificacao:<início do caminho>` faz as páginas daquele caminho pedirem verificação de acesso. A chave `aviso:<início do caminho>` põe uma página de aviso no lugar delas, até o visitante seguir pelo link do aviso: é o que exercita a camada de agente.
- Os nós de LLM do modo controlado são respondidos por um **modelo determinístico**, sem rede: a mesma entrada dá a mesma saída (D-44). `AOPKB_LLM=agente` usa o agente da estação também no modo controlado, e `AOPKB_LLM=controlado` nunca o usa.

Os dados gravados do modo controlado usam empresas e nomes fictícios. Dados pessoais reais não entram no repositório.

## Gateway

O gateway é um serviço HTTP local, em processo separado do executor (D-22).

- **Endereço:** `http://127.0.0.1:<porta>`, só na interface local. A porta padrão é 8765. Se estiver ocupada, o gateway usa uma porta livre e a grava em `~/.aopkb/gateway.json`.
- **Rota:** `POST /v1/integracoes/<nome>` com `{"entradas": {...}}`. Responde com a saída tipada, a origem, o horário e as evidências. Recusa com `403` (recurso fora do escopo), `404` (integração desconhecida), `422` (entradas fora do contrato), `503` (interruptor de falha) e `504` (prazo).
- **Cabeçalhos da requisição:** execução, chamada, usuário, papel e a lista de recursos em escopo. O gateway recusa a requisição se o recurso da integração não estiver na lista. É uma segunda conferência, além da do executor.
- **Prazo:** o gateway aplica o prazo recebido e responde `504` ao estourar.
- **Registro:** o gateway registra cada requisição em um arquivo próprio. A trilha da execução é escrita pelo executor, não pelo gateway.
- **Ciclo de vida:** o comando de execução inicia o gateway se ele não estiver no ar.

O adaptador `gateway_client` é um cliente HTTP que traduz `ActionRequest` na requisição e a resposta em `Observation`.

### `cadastro.consultar_cnpj`

- **Contrato:** recebe `cnpj`, devolve `ficha` com CNPJ, razão social, data de abertura, município, UF, tipo, situação, CNAE principal, descrição do CNAE e quadro societário (lista de nome e qualificação).
- **Implementação:** abre `<endereço do recurso>/<cnpj sem pontuação>` no Chrome da estação e lê os campos da ficha (V-01). Se o site pedir a conta, entra com o segredo da estação.
- **Inconclusivo:** se a página não for uma ficha ou o CNPJ lido for diferente do pedido, responde `encontrado: falso` com o motivo. A AOP decide o tratamento.
- **Leitura:** a ficha é lida do texto visível da página, pelos rótulos (`CNPJ:`, `Razão Social:`, `Principal:`). Quando o quadro societário não está no formato `nome - qualificação`, o texto vai para `quadro_societario_texto`.
- **Verificação de acesso:** se o site apresentar uma verificação, a integração responde `assistencia`, com o motivo `verificacao_de_acesso`, e deixa a página aberta na janela. A chamada fica `aguardando_assistencia`, como em uma ação de navegador. Não há tentativa de contornar nem de repetir (INT-40, D-43).
- **Entrada recusada:** sem o segredo, ou se o site recusar a credencial, a integração responde `assistencia` com um motivo que começa por `entrada_no_site`, e deixa a página aberta para o operador entrar.

### `bombeiros_rs.buscar_nome`

- **Contrato:** recebe `nome`, devolve `correspondencias`: lista de `situacao`, `pagina` e `linha`. Lista vazia significa ausência de correspondência.
- **Implementação:** baixa o documento uma vez para `~/.aopkb/cache/`, registra o hash e lê o texto por página (V-04). Uma linha válida começa pelo número, tem o nome até a coluna CCB e termina na situação, depois da data de validade. Compara o nome sem diferenciar maiúsculas e acentos, pelo nome completo. No documento real, 1.634 linhas são lidas. Linhas quebradas pelo PDF em duas não são reconhecidas.
- **Dados pessoais:** o documento traz e-mail e telefone de terceiros. A integração devolve só situação, página e linha. O campo Validade não é devolvido.
- **Evidência:** hash do documento, página, linha e o trecho da linha limitado às colunas de nome e situação.

### `manual.entregar_caso`

- **Contrato:** recebe o caso e as referências às evidências, devolve um protocolo de entrega.
- **Implementação no MVP:** grava um pacote em `~/.aopkb/manual/` e devolve o protocolo. Simula o sistema do processo legado. O protocolo deriva da chave de idempotência: a mesma chave devolve o mesmo protocolo e não grava outro pacote.
- **Acesso:** escrita, com `resultado_incerto: repetir_com_chave`.

## CUA

O adaptador `cua` executa ações de navegador em camadas (INT-39, D-09).

### Navegador

- Chrome instalado na estação, com janela (V-01). O módulo `browser` o inicia como processo próprio, com porta de depuração local, e o Playwright se conecta a ele.
- Perfil dedicado e persistente em `~/.aopkb/perfis/cua/`. O que o operador liberar na janela vale para as consultas seguintes.
- O gateway e o adaptador `cua` usam o **mesmo** Chrome (D-42). O operador resolve uma verificação de acesso uma vez.
- O navegador continua aberto depois que o comando termina enquanto alguma execução aguarda o operador na janela. Fora isso, o comando o fecha.
- `AOPKB_CUA_HEADLESS=1` roda sem janela. Serve para os testes. Sem janela, o operador não tem onde agir.

### Roteiro de navegação

O roteiro fica no catálogo, em `base/catalogos/roteiros/<nome>.yaml`. Ele descreve como executar uma ação de negócio em um site (INT-38). O roteiro em uso é `cnpjota.listar_empresas`, em `seed/catalogos/roteiros/`.

O roteiro lê a contagem na página de filtros, abre o diretório do município a partir do fim do período (`abertura_ate`) e percorre as páginas até passar do início dele (D-56). As páginas estão descritas em [cnpjota.md](cnpjota.md). O diretório não informa o CNAE: ele vem da ficha de cada empresa, na AOP de análise. Quando a fonte não alcança a data inicial do recorte, a coleta sai como parcial (D-41).

O que o cnpj.biz real oferece sem cadastro está em V-05, em `decisoes.md`. O roteiro dele, `cnpj_biz.listar_empresas`, não usa `abertura_ate`.

Etapas que um roteiro pode ter:

| Etapa | O que faz |
| --- | --- |
| `abrir` | Abre um endereço. Recusa endereço fora de `dominios_permitidos`. |
| `conferir` | Exige que a página mostre os textos listados. É a conferência intermediária do roteiro. |
| `ler` | Lê um valor do texto da página por expressão regular e o guarda em uma variável. Se não achar, a variável fica ausente. |
| `repetir_por_pagina` | Extrai itens do texto de cada página (`extrair`), guarda os que atendem a `manter`, para em `parar_quando` e segue o link de `proxima`, até `max` páginas. |

- Os valores entram por `{nome}` ou `{nome|filtro}`. Os filtros são `slug`, `minusculas` e `data_br`.
- A leitura é feita sobre o **texto visível** da página, não sobre a marcação HTML. Assim uma mudança de estilo não quebra o roteiro.
- `objetivo` é o texto entregue à camada de agente.
- `agente` traz o teto da camada de agente no roteiro: `max_acoes` (padrão 5) e `prazo` (padrão `2min`). `max_acoes: 0` desliga a camada.

### Camadas

| Camada | Quando age | O que faz |
| --- | --- | --- |
| **1. Roteiro** | Sempre primeiro. | Executa as etapas do roteiro. Cada etapa tem espera com prazo. |
| **2. Agente** | Quando uma conferência do roteiro não passa, ou a página responde com erro. | Um modelo recebe o objetivo, o estado atual da página e os domínios permitidos, e propõe uma ação por vez. O adaptador confere cada proposta e é ele quem age no navegador. Tem teto de ações e de tempo. |
| **3. Operador** | Quando o agente não resolve, ou diante de verificação de acesso ou de entrada no site sem segredo válido. | A chamada fica `aguardando_assistencia`. O operador age na janela aberta e libera pelo comando de assistência. A ação continua na página em que ele deixou a janela, a partir da etapa que tinha falhado. |

Regras:

- Depois de qualquer camada, a **pós-condição** declarada na AOP e as conferências do roteiro são avaliadas. O passo só conclui se passarem.
- A camada de agente só navega em `dominios_permitidos`. Uma ação fora deles é recusada.
- A camada de agente nunca digita credenciais nem resolve verificações de acesso (INT-40). Só a camada de roteiro usa o segredo da estação.
- Cada ação elementar gera um evento `cua_action` com a camada, a ação, o alvo, o endereço, a captura de tela e o conteúdo da página (INT-41).
- Quando a camada 2 ou 3 resolve o que o roteiro não resolveu, o adaptador grava um registro de **roteiro superado**: a etapa que falhou, o que foi feito no lugar e as evidências. Esse registro é matéria-prima de proposta de revisão do roteiro (INT-53).

### Entrada em site com conta

Um recurso com `entrada` exige conta. A credencial é um **segredo** da estação (D-55).

- **Onde fica:** em `~/.aopkb/segredos.yaml`, com leitura só para o usuário. Engenharia o grava com `aopkb segredo definir`. O segredo não entra no Git, na trilha nem nas evidências.
- **Quando é usado:** depois de abrir uma página, ou de seguir para a próxima, se o texto dela trouxer a marca de `entrada.pagina`. O adaptador preenche os campos pelos rótulos, envia e segue na página a que o site o devolver. O mesmo vale para a consulta pelo gateway.
- **Registro:** o roteiro grava um evento `cua_action` com a ação `entrar`, o nome do segredo, a conta e se o site aceitou. A captura de tela e o conteúdo da página são tirados depois do envio, sem a senha.
- **Sem segredo, ou segredo recusado:** a ação pede o operador, com o motivo `entrada_no_site`. O operador entra na janela e libera pelo comando de assistência.
- A sessão fica no perfil do navegador. Enquanto ela valer, a página de entrada não aparece.

### Camada de agente

O adaptador conduz o laço, e o modelo não tem ferramentas (D-69). A integração é `llm.proxima_acao_navegador`. Sem ela no catálogo da estação, a camada não age.

**Quando entra.** Uma etapa `conferir` não passou, ou uma etapa `abrir` recebeu uma página com erro. O agente só entra se houver, dali em diante, uma etapa `conferir` no roteiro: é ela que diz se a página voltou ao caminho.

**Cada volta do laço:**

1. Se a página pede verificação de acesso, o laço para e a ação vai ao operador. Se pede a conta, a camada de roteiro entra com o segredo. O modelo não é consultado em nenhum dos dois casos.
2. Se a conferência do roteiro já passa, o laço termina e o roteiro continua daquela etapa.
3. O adaptador envia ao modelo o objetivo do roteiro, o motivo da parada, o endereço, o título, até 4 mil caracteres do texto visível, até 60 links e botões visíveis, numerados, as ações anteriores com o resultado de cada uma e os domínios permitidos.
4. O modelo propõe uma ação: `clicar` em um elemento da lista, `abrir` um endereço, `voltar` ou `desistir`.
5. O adaptador confere a proposta. Aprovada, ele a executa. Recusada, ela não é executada, e a recusa volta ao modelo na volta seguinte.

**O que o adaptador recusa:**

- ação fora das quatro previstas, ou elemento que não está na lista;
- endereço ou link fora de `dominios_permitidos`, ou que não seja uma página;
- botão que envia um formulário, e qualquer elemento de um formulário com campo de senha.

**Só leitura.** Enquanto uma ação do agente está em curso, o navegador recusa toda requisição que não seja `GET` e toda navegação da página para fora dos domínios permitidos. Se um redirecionamento ainda assim levar para fora, a página volta ao endereço anterior e a ação fica como recusada. O agente não digita em nenhum campo.

**Teto.** O laço para em `max_acoes` propostas ou no `prazo` do roteiro, o que vier primeiro. Proposta recusada conta. O teto vale para a ação inteira, mesmo que o agente entre mais de uma vez.

**Fim.** Se a conferência passa, o adaptador grava o registro de roteiro superado, com as ações aprovadas, e o roteiro continua. Se não passa, a ação vai ao operador com o motivo original do roteiro.

**Registro.** Cada proposta gera um evento `cua_action` com a camada `agente`, a proposta, se foi aprovada e o motivo da recusa. As evidências são a captura de tela, o conteúdo da página, o que foi enviado ao modelo e o que ele devolveu (INT-41, INT-42). A observação da ação traz em `meta.agente` as chamadas, as ações executadas, as recusadas e se resolveu, e soma os caracteres trocados com o modelo.

**Limites:**

- As chamadas de modelo da camada de agente não entram no limite `chamadas_de_modelo` da AOP. O teto delas é o do roteiro.
- O texto da página vai ao modelo. A instrução manda tratá-lo como dado, e a proteção de fato é a conferência do adaptador: o modelo só consegue propor leitura dentro do site.
- Falha de navegador fora das conferências, como uma página que não carrega, não passa pelo agente.

### Coleta parcial

- A paginação grava a última página concluída e seu endereço como ponto de retomada.
- A coleta é parcial quando para antes de passar da data inicial do recorte: teto de páginas, fonte que não avança ou fonte que termina antes.
- Uma verificação de acesso que chega no meio da paginação não vira coleta parcial: a ação pede o operador e, depois da liberação, a lista é lida de novo desde a primeira página.
- A observação vem com a marca de parcial e o ponto de retomada (INT-35). A saída `coleta` repete a situação como dado (`parcial`, `motivo`, `ponto_de_retomada`), para que a consolidação e o resumo possam citá-la (MVP-B5).

## Modelo de linguagem

As AOPs e as integrações não citam agente. Elas pedem o recurso `modelo`, e a estação escolhe quem responde (D-70).

### Agentes (`agentes.yaml`)

Um agente é um programa de linha de comando que atende os nós de modelo. O catálogo `agentes.yaml`, mantido por Engenharia, diz qual deles a estação usa:

```yaml
padrao: devin
por_integracao:
  llm.resumir: claude        # só esta integração usa outro agente
modelos:
  claude: sonnet             # quando não for o modelo padrão do agente
```

Sem o arquivo, o agente é o `devin`. `AOPKB_AGENTE=<nome>` troca o agente de todas as integrações, para um teste. `aopkb agente listar` mostra a escolha em vigor, e `aopkb agente testar <nome>` confere se o agente responde.

| Agente | Como é acionado | Situação |
| --- | --- | --- |
| `devin` | `devin -p --prompt-file <arquivo> --permission-mode auto` | Verificado (V-02, V-06). |
| `claude` | `claude -p --tools "" --no-session-persistence --setting-sources "" --strict-mcp-config`, com a instrução pela entrada padrão. | Verificado (V-12). |
| `codex` | `codex exec --sandbox read-only --skip-git-repo-check --ephemeral -o <arquivo> -`, com a instrução pela entrada padrão. Vale a resposta final, gravada no arquivo. | Verificado (V-12). |
| `pi` | `pi -p --no-tools --no-session --no-extensions --no-skills --no-context-files --no-prompt-templates --model <provedor/modelo> -- "<instrução>"` | Verificado (V-13). O `pi` não tem modelo padrão: `modelos` precisa trazer um. |

Regras, iguais para todos:

- O agente é acionado como uma função: a instrução entra, um texto sai. Nenhum recebe ferramentas nem servidor MCP.
- Ele roda em uma pasta de trabalho temporária, vazia ou só com a instrução. Não vê o projeto nem a estação.
- Nenhum modo que aprove tudo é usado.
- Se o prazo da ação estoura, o processo é encerrado.
- A observação guarda em `meta` o agente e o modelo que responderam. É assim que a trilha diz quem atendeu cada chamada.
- Só o módulo `adapters.agents` conhece o nome e as opções de cada agente. Um agente novo entra ali e na lista de agentes conhecidos do catálogo.

### Contrato do nó de LLM

- **Consumo medido** (V-06, com o Devin): uma execução com 5 empresas fez 7 chamadas, em 52 segundos, com 8,8 mil caracteres enviados e 2,3 mil recebidos. Os agentes não informam tokens de forma comum a todos.
- **Entrada:** a instrução da AOP, os dados declarados no contrato em JSON, os guardrails em vigor e o esquema da saída esperada.
- **Saída:** um objeto JSON. O adaptador valida contra o contrato da integração.
- **Reprovação:** saída que não é JSON válido, que não atende ao contrato ou que reprova em um verificador de guardrail conta como tentativa reprovada.
- **Evidência:** instrução, dados enviados, saída bruta e saída validada (INT-42).
- **Só os dados do contrato são enviados.** O adaptador não envia o estado inteiro da chamada.

Integrações de modelo do MVP:

| Integração | Entradas | Saída |
| --- | --- | --- |
| `llm.extrair_socio` | Texto do quadro societário. | Nome, função e o trecho que sustenta a extração. |
| `llm.redigir_resultado` | Empresa, rota e resultado. | Texto de apresentação do resultado da empresa. |
| `llm.resumir` | Recorte, totais e análises. | Resumo consolidado. |
| `llm.proxima_acao_navegador` | Objetivo, motivo da parada, estado da página, ações anteriores e domínios permitidos. | Uma ação proposta e o motivo. Usada só pelo adaptador `cua`, na camada de agente. |
| `llm.rascunhar_aop` | Instruções do arquiteto, identificador da AOP, catálogos, exemplos, respostas e, na rodada de correção, o rascunho anterior e os erros de compilação. | Rascunho em português estruturado, ou perguntas. Usada só pelo `studio` ([aprendizado.md](aprendizado.md)). |

## Cálculos locais

O adaptador `local` executa funções Python puras registradas no catálogo com `via: local` e `efeito: none`.

| Função | O que faz |
| --- | --- |
| `periodo_de_abertura` | Recebe uma data e um número de dias e devolve o período que começa na data e dura esses dias, com as duas datas-limite (D-95). |
| `deduplicar_empresas` | Remove duplicatas pelo CNPJ completo e exclui o CNPJ de referência. |
| `montar_recorte` | Reúne filtros, páginas consultadas e a lista em um registro. |
| `resultado_manual` | Monta o resultado de uma empresa encaminhada à análise manual. |
| `resultado_registro_profissional` | Monta o resultado da conferência de registro profissional: o conselho, a contagem de sócios-administradores e a marca de conferência. Não leva nomes. |
| `montar_analise` | Reúne empresa, rota, resultado e apresentação. |
| `consolidar` | Calcula totais e monta a lista final, na ordem do recorte. Cada item leva o resultado e a apresentação redigida pelo modelo. |
| `local.sem_dados_pessoais` | Verificador de guardrail. Recusa e-mail, telefone e CPF na saída, e os nomes de pessoas que vieram na entrada: os campos `nome`, `nome_administrador` e `nome_consultado`, e o titular de um microempreendedor individual, cuja razão social é o número-base do CNPJ seguido do nome. Um nome conta como citado quando aparece inteiro, com dois nomes seguidos ou com o primeiro e o último juntos, sem acento nem caixa. Um nome isolado não conta, e o motivo não repete o nome (PL-02). |

Regras:

- Uma função local não lê relógio, rede, arquivo nem valores aleatórios.
- Cada função tem versão, declarada no código que a implementa, em `adapters.local`, e não no catálogo: é o código que muda e o que o replay roda (D-98). Quem muda o que uma função calcula sobe a versão dela. A trilha registra a versão que rodou.

## Testes

- Cada integração tem teste de contrato no modo controlado.
- O adaptador `cua` tem testes das três camadas contra páginas gravadas, incluindo uma página alterada que faz o roteiro falhar.
- O uso do CNPJota tem testes com o site no ar, HTTP real e um retrato fictício: entrada com o segredo, falta de segredo, segredo recusado e verificação de acesso no meio da paginação (`tests/aceitacao/test_cnpjota.py`).
- Os testes ao vivo ficam separados, marcados, e não rodam na suíte padrão.
