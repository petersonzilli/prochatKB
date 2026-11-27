# Módulos

Este documento define os módulos do aplicativo, a responsabilidade de cada um e o que cada um pode importar. As regras do produto estão em [intent.md](intent.md). Os contratos detalhados estão em [specs/](specs/). Os termos estão em [glossario.md](glossario.md).

## Visão geral

```text
                         cli (terminal)          painel (web local)
                               └──────────┬──────────┘
                    ┌──────────────── station ───────────────────────────────┐
                    │                                                         │
   DESIGN TIME      ▼                 RUN TIME        ▼          LEARNING     ▼
 ┌──────────┐   ┌──────────┐      ┌──────────┐   ┌─────────┐   ┌──────────┐
 │  studio  │──▶│ compiler │      │ executor │──▶│  trail  │◀──│ learning │
 └──────────┘   └──────────┘      └──────────┘   └─────────┘   └──────────┘
      │           │      │          │      │          ▲
      │           ▼      ▼          │      ▼          │
      │      ┌────────┐ ┌───────┐   │  ┌──────────┐ ┌────────┐
      └─────▶│language│ │catalog│   │  │ adapters │ │ replay │
      │      └────────┘ └───────┘   │  └──────────┘ └────────┘
      ▼                             │       │
 ┌──────────┐   blueprint (YAML)    │       ▼
 │ registry │───────────────────────┘  ┌─────────┐
 └──────────┘                          │ gateway │  (processo separado)
                                       └─────────┘
              todos importam  ──▶  core
```

A fronteira central é o **blueprint**. Tudo o que está à esquerda produz blueprints. O executor só consome blueprints. Nenhum código de autoria ou de compilação roda durante uma execução.

## Estrutura do repositório

```text
src/aopkb/
  core/        language/    catalog/     compiler/    registry/
  executor/    adapters/    gateway/     trail/       replay/
  learning/    studio/      browser/     users/
  station/     a montagem das portas e os servicos que as duas interfaces usam
  cli/         painel/      as interfaces: terminal e web local
src/cnpjota/            o serviço CNPJota, separado: não importa aopkb nem é importado por ele
tests/
  unit/<módulo>/        testes de cada módulo, sem rede
  aceitacao/            um arquivo por cenário MVP-A a MVP-F
  support/              fontes, portas e estação de teste
seed/
  catalogos/            catálogos iniciais do domínio cadastro.empresas
  rascunhos/            as AOPs iniciais, em português estruturado (publicadas pelo arquiteto)
  controlado/           dados fictícios do modo controlado
docs/
data/                   retratos da base de CNPJ da Receita Federal. Fora do Git.
```

A base de conhecimento em uso fica fora do repositório de código, na pasta da estação (`AOPKB_HOME`, por padrão `~/.aopkb`):

```text
~/.aopkb/
  base/                 repositório Git da base de conhecimento
    aops/<domínio>/<subdomínio>/<nome>.v<N>.blueprint.yaml
    catalogos/{campos,integracoes,recursos,agentes,guardrails,dominios}.yaml, roteiros/
  trilha.sqlite         trilha, intervenções, propostas e índice do registro
  evidencias/           arquivos de evidência, nomeados pelo hash do conteúdo
  rascunhos/            AOPs em português estruturado em edição
  perfis/cua/           perfil dedicado do navegador
  cache/                arquivos baixados por integrações, com hash
  controlado/           conjunto controlado em uso, copiado de seed/controlado
  manual/               pacotes entregues ao processo manual simulado
  segredos.yaml         segredos da estação, com leitura só para o usuário
  usuarios.sqlite       usuários, histórico de usuários e sessões, com leitura só para o usuário (D-86)
  sessao.json           a sessão aberta da linha de comando
  gateway.json          processo e porta do gateway, e gateway.log com as requisições
  arquivo.yaml          só numa estação arquivada: o commit do código que a lê (D-83)
```

## Módulos

### core

- **Responsabilidade:** os modelos de dados compartilhados e as portas (interfaces) que os outros módulos implementam.
- **Contém:** `Blueprint`, `Step` e suas variantes, `Contract`, `Scope`, `Signature`, `Effect`, tipos de campo, `Observation`, `Evidencia`, `Event`, `Revision`, identificadores, erros. Conversão de blueprint entre YAML e modelo. Leituras calculadas dos eventos, como os estados de execução e de chamada (`history`). Tipos de campo e contratos de integração como dados puros, com a validação de valores (`contracts`). Sintaxe das expressões (`expressions`), usada pelo leitor, pelo compilador e pelo executor. Portas: `IntegrationPort`, `ActionRecorder`, `TrailPort`, `BlueprintSource`, `Clock`.
- **Não faz:** entrada e saída. Não lê arquivo, rede, banco nem relógio.
- **Importa:** nada do projeto.

### language

- **Responsabilidade:** o português estruturado. Converte texto em árvore sintática e blueprint em texto canônico.
- **Contém:** leitor do texto, que produz um documento com a linha de cada instrução, gerador de texto canônico, que serve tanto ao documento lido quanto a um blueprint publicado, e mensagens de erro de sintaxe em português.
- **Não faz:** consulta a catálogos nem verificação de formas normais.
- **Importa:** `core`.
- **Especificação:** [specs/linguagem-aop.md](specs/linguagem-aop.md).

### catalog

- **Responsabilidade:** carregar, validar e consultar os catálogos de campos, integrações, guardrails e domínios.
- **Contém:** leitura dos arquivos YAML, que monta o `Contracts` de `core`, validação de consistência entre catálogos, consulta por nome, roteiros de navegação.
- **Não faz:** executa integrações.
- **Importa:** `core`.
- **Especificação:** [specs/integracoes.md](specs/integracoes.md), seção de catálogo.

### compiler

- **Responsabilidade:** transformar uma árvore sintática em um blueprint verificado.
- **Contém:** resolução de nomes nos catálogos, verificações FNF-1 a FNF-4, +B e +O, cálculo da assinatura, mapeamento de linhas, emissão do blueprint.
- **Não faz:** publica, executa, nem chama modelo de linguagem.
- **Importa:** `core`, `language`, `catalog`. Recebe os blueprints das AOPs chamadas pela porta `BlueprintSource`.
- **Especificação:** [specs/compilador.md](specs/compilador.md) e [specs/blueprint.md](specs/blueprint.md).

### registry

- **Responsabilidade:** guardar os blueprints publicados no Git e responder perguntas sobre versões e dependências.
- **Contém:** leitura do repositório `base/`, índice de versão para commit, grafo de dependências, consulta de impacto. Implementa `BlueprintSource`. A gravação e o commit de publicação ficam em `registry.publication`.
- **Não faz:** compila nem decide se algo pode ser publicado.
- **Importa:** `core`.
- **Especificação:** [specs/aprendizado.md](specs/aprendizado.md), seção de publicação.

### executor

- **Responsabilidade:** seguir um blueprint do início a um desfecho.
- **Contém:** interpretador das sete construções, estado por chamada, validação de contratos, conferência de escopo, tentativas e prazos, laço paralelo, pausas, retomada, aplicação de ajuste local já validado.
- **Não faz:** compila, publica, cria propostas, nem conhece nenhuma integração concreta.
- **Importa:** `core`. Recebe por injeção um `BlueprintSource`, um `TrailPort`, um conjunto de `IntegrationPort`, um `Clock` e os contratos do catálogo (`core.contracts.Contracts`).
- **Especificação:** [specs/executor.md](specs/executor.md).

### adapters

- **Responsabilidade:** implementar `IntegrationPort` para cada via de contato com o mundo.
- **Contém:** `gateway_client` (cliente HTTP do gateway), `cua` (navegador em camadas; o modelo da camada de agente chega como porta), `llm` (nós de LLM: a instrução, a escolha do agente e o modelo determinístico do modo controlado), `agents` (como acionar cada agente de linha de comando), `local` (cálculos locais registrados).
- **Não faz:** decide fluxo. Cada adaptador executa uma ação e devolve uma observação.
- **Importa:** `core`, `catalog`, `browser`.
- **Especificação:** [specs/integracoes.md](specs/integracoes.md).

### gateway

- **Responsabilidade:** expor as integrações de API como um serviço HTTP local, com contrato tipado.
- **Contém:** serviço HTTP, uma implementação por integração (consulta de CNPJ, busca no documento dos Bombeiros, entrega ao manual), conferência de escopo recebido, prazo, registro de chamadas, e o site fictício do modo controlado com o interruptor de falha.
- **Não faz:** conhece AOPs, execuções ou trilha. Roda em processo separado do executor.
- **Importa:** `core`, `catalog`, `browser`.
- **Especificação:** [specs/integracoes.md](specs/integracoes.md), seção de gateway.

### browser

- **Responsabilidade:** o navegador da estação: o Chrome instalado, com perfil dedicado, como processo próprio.
- **Contém:** início e encerramento do Chrome com porta de depuração local, o reconhecimento de uma página de verificação de acesso, os segredos da estação e o preenchimento de uma página de entrada com um segredo.
- **Não faz:** navega, lê páginas ou contorna verificações.
- **Importa:** nada do projeto. É usado por `adapters` e por `gateway`, que assim compartilham o mesmo navegador (D-42).

### trail

- **Responsabilidade:** guardar a trilha, as evidências e as revisões efetivas. Implementa `TrailPort`.
- **Contém:** banco SQLite só de acréscimo, armazenamento de evidências por hash, consultas de execução, chamada e passo.
- **Não faz:** interpreta eventos nem altera registros.
- **Importa:** `core`.
- **Especificação:** [specs/trilha.md](specs/trilha.md).

### replay

- **Responsabilidade:** reaplicar a lógica de uma execução sobre as observações gravadas.
- **Contém:** um `IntegrationPort` que devolve observações da trilha, comparação entre o recalculado e o registrado, e o relato passo a passo que a `cli` mostra. As funções de cálculo local chegam por injeção.
- **Não faz:** contata o mundo.
- **Importa:** `core`, `executor`, `trail`. Nunca importa `adapters` nem `gateway`.
- **Especificação:** [specs/trilha.md](specs/trilha.md), seção de replay.

### learning

- **Responsabilidade:** transformar intervenções em propostas de revisão e acompanhar a curadoria.
- **Contém:** rascunho de proposta a partir da trilha (`drafting`), conteúdo, estados e armazenamento das propostas (`proposals`), vínculos com execuções, evidências e publicações, indicadores do piloto (`indicators`).
- **Não faz:** altera AOPs, catálogos, roteiros ou o registro.
- **Importa:** `core`, `trail`. Lê a trilha pela porta `TrailPort` e grava só nas tabelas de propostas.
- **Especificação:** [specs/aprendizado.md](specs/aprendizado.md).

### studio

- **Responsabilidade:** apoiar o arquiteto na autoria, na revisão e na publicação.
- **Contém:** criação de rascunho por instruções (via nó de LLM), abertura de AOP publicada em português estruturado, comparação entre revisões, compilação de rascunho, publicação, validação e registro de ajuste local.
- **Não faz:** executa AOPs.
- **Importa:** `core`, `language`, `catalog`, `compiler`, `registry`, `learning`, `trail`. O nó de LLM do rascunho chega como porta, montada pela `station`.
- **Especificação:** [specs/aprendizado.md](specs/aprendizado.md) e [specs/cli.md](specs/cli.md).

### users

- **Responsabilidade:** o cadastro de usuários e as sessões (D-86, INT-64 a INT-67).
- **Contém:** usuários com papéis, situação e senha (scrypt), o histórico só de acréscimo das mudanças, a regra de que sempre há um usuário ativo de Engenharia, e as sessões por canal, com o fim por 30 minutos sem uso.
- **Não faz:** confere o papel de um ato nem fala com o usuário. Isso é da `cli`.
- **Importa:** `core`.

### station

- **Responsabilidade:** a montagem das portas concretas (`Station`) e os serviços da estação que a linha de comando e o painel chamam igual.
- **Contém:** a montagem (`station`), o backup, a restauração, a conferência e o backup automático (`backup`), o que as interfaces mostram da estação (`resumo`), o que a auditoria lê da trilha (`leitura`), a navegação passo a passo (`passo`), o código que gravou uma execução de formato anterior (`arquivo`), o horário no fuso do computador (`horario`), a leitura de um valor pelo tipo do campo (`valores`) e os serviços de catálogo, teste de integração e de agente e relatório do piloto (`servicos`).
- **Não faz:** falar com a pessoa. Não importa `typer` nem `starlette`.
- **Importa:** todos os módulos de domínio, menos as interfaces.

### painel

- **Responsabilidade:** a interface web local. Confere a sessão, o papel ativo e o formulário, e chama os serviços da `station`.
- **Não faz:** regra de negócio.
- **Importa:** `station` e os módulos de domínio. Não importa `cli`.
- **Especificação:** [specs/painel.md](specs/painel.md).

### cli

- **Responsabilidade:** a interface de linha de comando. Lê os argumentos, confere o papel de quem age e chama os serviços da `station`.
- **Contém:** um arquivo por papel (`operacao`, `autoria`, `propostas`, `estacao`, `auditoria`), a sessão e o papel ativo de cada ato (`sessao`), os comandos de entrada e de usuários (`usuarios`), o que todos os comandos usam (`comum`: grupos, saídas de erro, formatação) e o ponto de entrada (`app`).
- **Não faz:** regra de negócio.
- **Importa:** todos. Importa o `painel` só para subir o servidor no comando `aopkb painel`.
- **Especificação:** [specs/cli.md](specs/cli.md).

### cnpjota (pacote separado)

- **Responsabilidade:** o site local de consulta de CNPJ, tratado pelo projeto como site de terceiros.
- **Contém:** ingestão dos arquivos da Receita Federal, consultas, contas e sessões, páginas e linha de comando própria.
- **Importa:** nada de `aopkb`. Nenhum módulo de `aopkb` o importa (R12).
- **Especificação:** [specs/cnpjota.md](specs/cnpjota.md).

## Regras de dependência

Estas regras são verificadas por um teste automatizado que lê as importações de cada módulo (`tests/unit/test_dependencias.py`). Uma violação quebra a suíte.

| Regra | Motivo |
| --- | --- |
| **R1.** `core` não importa nenhum módulo do projeto. | É a base comum. |
| **R2.** `executor` importa só `core`. | O executor só conhece o blueprint e as portas. Dá para testá-lo com integrações falsas e trocar integrações sem tocar nele. |
| **R3.** `executor` nunca importa `language`, `compiler`, `registry`, `studio` nem `learning`. | Nenhuma autoria ou compilação roda durante a execução (INT-27). |
| **R4.** `learning` nunca importa `registry`, `compiler` nem `studio`. | Uma proposta não altera a base (INT-50, INT-56). |
| **R5.** `replay` nunca importa `adapters` nem `gateway`. | O replay não contata o mundo (INT-60). |
| **R6.** Só `studio` chama a função de publicação do `registry`. Ela fica em `registry.publication`, e só `studio` importa esse submódulo. | Só o arquiteto publica (INT-17). |
| **R7.** `compiler` não importa `registry`. Recebe blueprints pela porta `BlueprintSource`. | O compilador é testável sem Git. |
| **R11.** `browser` não importa nenhum módulo do projeto. | É infraestrutura comum a `adapters` e `gateway`. |
| **R8.** `gateway` não importa `executor`, `trail` nem `adapters`. | O gateway é um serviço independente, substituível por um gateway corporativo. |
| **R9.** `language` importa só `core`. | A sintaxe não depende de catálogos. |
| **R10.** Só `station` monta dependências concretas. | Os outros módulos recebem portas, e as duas interfaces usam a mesma montagem. |
| **R12.** `aopkb` e `cnpjota` não se importam. | O CNPJota é um serviço de terceiros para o projeto. O vínculo é o endereço no catálogo (D-54). |
| **R13.** `users` importa só `core`, e só `station`, `cli` e `painel` importam `users`. | O cadastro não depende do resto, e só quem fala com o usuário confere a sessão e o papel (D-86). |
| **R14.** Interface não importa interface: o `painel` não importa `cli`, e a `cli` só importa o `painel` para subir o servidor. A `station` não importa nenhuma das duas. | Cada interface só traduz. O que as duas usam fica na `station`, e uma mudança de tela não mexe no terminal (A-03, D-100). |

## Portas

As portas ficam em `core` e são o que permite testar cada módulo isolado.

| Porta | O que oferece | Implementações |
| --- | --- | --- |
| `IntegrationPort` | Executa uma ação de uma integração e devolve uma observação. | `adapters.gateway_client`, `adapters.cua`, `adapters.llm`, `adapters.local`, `replay` (observações gravadas), integrações falsas de teste. |
| `TrailPort` | Acrescenta eventos e evidências, lê o histórico de uma execução e controla a condução dela. | `trail`, trilha em memória para testes. |
| `ActionRecorder` | Canal que um adaptador usa durante uma ação para guardar evidências e registrar ações de navegador. | O executor, sobre a `TrailPort`. |
| `BlueprintSource` | Entrega a revisão de um identificador e versão: blueprint e texto canônico (D-31). | `registry`, fonte em memória para testes, revisões efetivas da trilha no replay. |
| `Clock` | Informa a hora e controla esperas. | Relógio real, relógio de teste. |

## Como os módulos colaboram

**Publicar uma AOP.** `cli` confere o papel de arquiteto e chama `studio`. `studio` usa `language` para ler o rascunho, `compiler` para verificar e gerar o blueprint e `registry` para gravar e fazer o commit.

**Executar uma AOP.** `cli` monta o `executor` com o `registry` como fonte de blueprints, a `trail` como trilha e os `adapters` como integrações. O `executor` percorre o blueprint. Cada ação vai a um adaptador. Cada passo vira eventos na `trail`.

**Intervir.** `cli` confere a alçada e grava a resposta na `trail`. O `executor` lê a resposta e continua a chamada.

**Propor e publicar uma melhoria.** `learning` cria a proposta a partir dos eventos da `trail`. O arquiteto usa `studio` para editar, compilar e publicar. `studio` informa a `learning` qual versão e qual commit atenderam a proposta.

**Auditar.** `cli` monta o `replay` com a `trail` como fonte de observações e de revisões efetivas. O `replay` usa o mesmo interpretador do `executor`.
