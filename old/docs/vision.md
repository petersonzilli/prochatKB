# Visão do produto

Este documento diz por que o produto existe, para quem e como será a experiência de uso. As regras que o produto garante estão em [intent.md](intent.md). A arquitetura alvo e o caminho até ela estão em [plataforma.md](plataforma.md). Quem usa e as jornadas estão em [users-experiences.md](users-experiences.md). O primeiro recorte entregue, uma estação local com um domínio só, está em [mvp.md](mvp.md). Os termos estão em [glossario.md](glossario.md).

## O problema

Numa empresa, muitos procedimentos vivem em documentos Word ou só na cabeça de quem os executa. O roteiro descreve a operação, e as pessoas usam o próprio conhecimento para resolver ambiguidades, completar informações e lidar com exceções. Esse conhecimento não volta para o documento. Cada exceção é resolvida de novo, por quem estiver de plantão.

O problema se repete em cada departamento, com outra cara. Operações confere documentos e lança dados em sistemas que não conversam entre si. O comercial junta, à mão, o que sabe de cada cliente antes de uma visita. O marketing reescreve a mesma peça para cada público. Data Science repete extrações, treinos e validações. E os departamentos dependem uns dos outros: o trabalho chega de um, passa por outro e volta, muitas vezes por e-mail ou planilha.

## O que vamos construir

Uma plataforma que coloca em uso a **base de conhecimento procedural** de uma empresa: os procedimentos aprovados de cada departamento, os dados que eles usam, as integrações que podem acionar e as regras que devem seguir.

- **Uma instalação por empresa,** num servidor da própria empresa, que pode ser uma máquina na nuvem dela, com os aplicativos que os procedimentos usam. Vender a outra empresa é instalar outra vez, para ela (D-101).
- **Organizada por departamentos.** Cada departamento é um domínio da base, com as suas áreas, as suas AOPs, o seu vocabulário próprio, as suas integrações e as suas pessoas (D-102).
- **Reaproveitando o que já foi escrito.** Uma AOP de um departamento pode ser chamada pelos processos de outro, quando o dono a compartilha. Cada procedimento comum é escrito e mantido uma vez (D-104).
- **Executando com vários subsistemas.** APIs e arquivos pelo gateway, sites pelo navegador, aplicativos do computador por acessibilidade e por visão, modelos de linguagem pela API do provedor ou por agente de linha de comando, e trabalhos longos num serviço do provedor. Cada subsistema segue as mesmas garantias de trilha e de evidência ([plataforma.md](plataforma.md)).
- **Aprendendo com quem opera.** O time que executa propõe melhorias a partir do que resolveu. O arquiteto do departamento dono decide o que incorporar e publica a próxima versão, ligada às evidências que motivaram a mudança.

Um **SOP** descreve como uma pessoa trabalha. Uma **AOP** descreve esse trabalho para execução por um agente. O mesmo executor atende qualquer departamento. O que muda de um departamento para outro são os procedimentos, o vocabulário e as integrações.

## A ideia central: começar incompleto e melhorar com o uso

Imagine o Waze no início, com regiões em que o mapa ainda estava incompleto. À medida que as pessoas dirigiam, os trajetos revelavam vias e conexões que faltavam. Os motoristas também avisavam sobre acidentes e bloqueios, e quem vinha atrás já recebia a rota corrigida.

Na base de conhecimento procedural, os operadores têm esse papel. Uma AOP pode ser publicada sabendo tratar só parte dos casos. Quando encontra uma situação que não cobre, ela pausa e pergunta. O operador resolve e registra os dados e as evidências que permitiram seguir. Essa solução pode virar uma proposta de revisão. Se o arquiteto aprovar, a próxima execução já trata aquela situação sozinha.

Um exemplo: a busca por CNPJ mostra fichas da matriz e de uma filial com a mesma razão social. O operador resolve conferindo o CNPJ completo e registra a evidência. A operação propõe essa conferência como etapa da AOP. Depois da publicação, as próximas execuções usam o CNPJ completo e só pedem intervenção quando a conferência for inconclusiva.

Duas coisas nunca acontecem sozinhas: uma execução não altera uma AOP, e o sistema não publica versões.

## A AOP é um trecho do processo

Um processo da empresa raramente é automatizado de uma vez. O mais comum é pegar o meio, o trecho mais repetitivo, e deixar o começo e o fim como estão: manuais, em outro departamento, num e-mail ou num formulário. Muitos departamentos nem vão ter os seus processos automatizados tão cedo, e o trabalho continua chegando deles e voltando para eles.

Por isso, a plataforma trata uma AOP como um trecho de um processo maior, com duas pontas bem definidas:

- **Entrada.** O que inicia o trecho e o que ele recebe, sempre pelo contrato da AOP. Hoje é uma pessoa no painel ou na linha de comando. Depois, uma chamada de API, um formulário preenchido por alguém de fora ou um e-mail que chega.
- **Entrega.** O que o trecho devolve e a quem: a outro processo, a uma pessoa, a outro departamento, com confirmação de recebimento. A entrega ao processo manual que já existe (INT-46) é o primeiro caso.

No meio do trecho, as pessoas continuam presentes: respondem perguntas, agem numa janela, decidem uma exceção. Algumas respondem em minutos, outras em horas ou dias, e algumas são de outro departamento e nem usam a plataforma. A forma de falar com quem está fora ainda está em aberto ([plataforma.md](plataforma.md), "Pessoas e outros departamentos").

## Os departamentos

Cada departamento é um domínio da base. As áreas dentro dele são os subdomínios. A estrutura organizacional da empresa nem sempre segue esse desenho, e não precisa: a base se organiza pelo conhecimento, por domínio e subdomínio, e as pessoas recebem papéis nos departamentos em que trabalham (D-102, D-103).

| Departamento | Objetivo | Processos típicos | O que eles usam |
| --- | --- | --- | --- |
| **Cadastro** | Cadastros corretos e conferidos, com evidência de cada fonte consultada. | Consultar e conferir empresas pelo CNPJ, buscar os sócios, conferir situação em órgãos públicos. É o domínio do primeiro MVP (`cadastro.empresas`). | Sites públicos e de terceiros, documentos, modelo para extrair dados de texto livre. |
| **Operações** | Eficiência nos processos manuais de retaguarda. | Conferências, conciliações, lançamentos, conferência de documentos, atendimento a pedidos de outros departamentos. | Office, o sistema próprio da empresa no servidor, e-mail, arquivos. |
| **Comercial** | Que cada pessoa do comercial atenda muito mais clientes e, ainda assim, fique mais perto de cada um. | Preparar a visão do cliente antes da visita, apoiar durante a visita e organizar o depois: o cenário do cliente, o que ele precisa, o que oferecer. | CRM web, e-mail, planilhas, AOPs compartilhadas do Cadastro. |
| **Marketing** | Marketing muito personalizado. | Do briefing ao texto e à peça, num processo de várias AOPs, para cada público ou cliente. | Modelos de texto e de imagem, guardrails de marca, aprovação humana das peças. |
| **Data Science e IA** | Automatizar processos recorrentes de dados, modelagem e validação. | Extrações, scripts e notebooks Python sobre o data lake, treino e validação de modelos. O primeiro processo é uma cópia do autoresearch do Karpathy: um ciclo que treina, mede e fica com o que melhora. | Serviço de execução de código e de treino no provedor de nuvem, com trabalhos longos de horas. |
| **RH** | Processos de pessoas mais rápidos e com menos erro, com cuidado redobrado com dados pessoais. | Admissão, conferência de documentos, atualização de cadastros de colaboradores, respostas a pedidos internos. | Office, sistemas de RH, e-mail. Os dados pessoais só vão a modelos dentro do domínio da empresa. |

### Reúso entre departamentos

O ganho de uma base por empresa está no reúso. Consultar uma empresa pelo CNPJ é trabalho do Cadastro, mas o Comercial precisa disso para preparar uma visita, e Operações, para conferir um pedido. Em vez de cada um escrever a sua versão, o Cadastro marca a AOP como **compartilhada**, e os outros a chamam.

- **Uma AOP só é chamada de fora do seu departamento se o dono a marcar como compartilhada.** Compartilhar é assumir um contrato público: entradas, saídas e comportamento estáveis. As outras AOPs ficam livres para mudar como o departamento precisar (D-104).
- **Quem chama fica preso à versão que escolheu.** Uma versão nova do dono não muda nada para quem já chama. Para usar a nova, quem chama publica uma versão sua (INT-09, INT-18).
- **Quem responde a uma pergunta dentro de uma AOP emprestada é quem está executando,** que é o responsável pela execução inteira e tem o contexto do caso. Se a resposta mostrar que a AOP deveria mudar, a proposta vai para o **dono do conhecimento**, o departamento dono da AOP, que é quem decide (D-105).
- **Quem publica uma AOP, compartilhada ou não, é o arquiteto do departamento dono** (D-106).
- **O vocabulário é um só na empresa.** Uma `Empresa` é a mesma em todos os departamentos, ou uma AOP compartilhada não conversaria com quem a chama sem tradução. Cada departamento guarda e mantém os seus itens, e o que é de todos fica num catálogo comum (D-108).

### O mandato

O mandato diz quem pode o quê sobre cada AOP. Ele vale por departamento: a mesma pessoa pode ser operadora em Operações e arquiteta no Comercial (D-103). Em resumo:

| Quem | Pode |
| --- | --- |
| **Operador do departamento** | Executar as AOPs do departamento, responder às perguntas das execuções do departamento, inclusive dentro de AOPs emprestadas, fazer ajustes locais e abrir propostas. |
| **Arquiteto do departamento** | Escrever, testar e publicar as AOPs do departamento, decidir se uma delas é compartilhada, fazer a curadoria das propostas que chegam a elas, venham de onde vierem, e manter o vocabulário do departamento. |
| **Engenharia do departamento** | Trazer as APIs e os sistemas do departamento para o gateway, manter as integrações, os roteiros e os segredos dele. |
| **Engenharia da plataforma** | Manter a plataforma, o catálogo comum, os agentes, os modelos e os usuários. |
| **Auditoria** | Ver todas as execuções, de todos os departamentos, e refazê-las pelo replay. |

Cada pessoa vê as execuções do próprio departamento. A auditoria vê todas (D-107). As regras completas estão em [intent.md](intent.md), seção 12, e as jornadas em [users-experiences.md](users-experiences.md).

## O ciclo do produto

```text
┌─────── DESIGN TIME ────────────────────────────────────────────────────────────────────────────────────────┐
│                                                                                                            │
│   ┌───▶[ AOP Studio ] ───────▶ [ AOP ] ─────────▶ [ Compilador ] ─────────▶ [ Blueprint ]                  │
│   │                                                ▲    ▲                       │                          │
│   │                                                │    │                       │                          │
│   │                        [ Catálogos ]───────────┘    └────[ Integrações ]    │                          │
├───┼─── RUN TIME ────────────────────────────────────────────────────────────────┼──────────────────────────┤
│   │                                                                             │                          │
│   │                                                                             ▼                          │
│   │    [ Intervenção ] ◀── [ Painel de operações ] ◀── [ Trilha ] ◀──────── [ Executor ] ◀──── [ Gatilho ] │
│   │              │                                                                                         │
├───┼─── LEARNING ─┼─────────────────────────────────────────────────────────────────────────────────────────┤
│   │              │                                                                                         │
│   │              ▼                                                                                         │
│   └────[ Aprendizado ] ── Intervenções e exceções voltam ao AOP Studio como propostas de revisão           │
└────────────────────────────────────────────────────────────────────────────────────────────────────────────┘
```

1. **Design Time.** O arquiteto do departamento escreve e revisa a AOP. O compilador usa os catálogos e as integrações para validar o procedimento e gerar o blueprint. Ele também confere que a AOP só chama, de outros departamentos, o que eles compartilham.
2. **Run Time.** Um gatilho inicia a execução da versão publicada. O executor segue as regras determinísticas e aciona IA só nas etapas previstas. A operação do departamento esclarece dúvidas, resolve exceções e registra como chegou à solução.
3. **Learning.** Intervenções e exceções originam propostas ligadas às evidências. A proposta vai ao departamento dono do passo em que ocorreu. O arquiteto dele decide, testa e publica. Cada execução anterior continua ligada ao plano que seguiu.

## Quem usa e como

As pessoas de cada departamento e o que esperam do produto estão em [users-experiences.md](users-experiences.md). Os papéis, em cada departamento, são estes:

| Papel | Como trabalhará |
| --- | --- |
| **Operadores e especialistas** | Executam e acompanham os casos do departamento, inclusive as execuções em andamento e os casos aguardando julgamento. Esclarecem as dúvidas do executor, completam informações e resolvem exceções dentro das alçadas da AOP. Registram a solução, a justificativa e as evidências, e propõem melhorias. |
| **Arquiteto de AOP** | É dono das AOPs do departamento e das regras, condições, exceções e alçadas que elas definem. Decide o que o departamento compartilha. Mantém o vocabulário do departamento, faz a curadoria final das propostas, verifica o blueprint e aprova a publicação. |
| **Engenharia** | Em dois níveis. A do departamento cadastra as integrações dele, com contratos verificáveis, mantém os roteiros e guarda os segredos. A da plataforma mantém o que é de todos: o catálogo comum, os agentes e os modelos, os usuários e a própria plataforma (D-109). |
| **Auditoria** | Abre qualquer execução, de qualquer departamento, recupera a versão publicada e verifica entradas, decisões, autorizações e resultados, passo a passo. |

### Autoria e publicação

O arquiteto começa por uma conversa em linguagem natural, por instruções dadas em etapas ou por um SOP existente. O assistente consulta os catálogos e pede esclarecimentos quando faltam condições, dados ou caminhos de exceção. O resultado é um rascunho que o arquiteto lê, edita e compara com revisões anteriores.

A mesma AOP tem duas formas:

- **Português estruturado.** É o texto que o arquiteto mantém. Não é português livre: tem um conjunto pequeno e fixo de instruções e uma forma única de escrever cada coisa, para que o compilador o leia sem interpretação. O critério de desenho é a facilidade de leitura e de manutenção: cabeçalhos e listas simples, passos indentados e instruções como `se`, `repetir`, `solicitar` e `chamar`.
- **Blueprint.** É o plano que o executor segue, com fluxo normalizado, contratos, dependências, escopos e limites resolvidos.

O aplicativo gera o português estruturado a partir do blueprint sempre que o arquiteto abre uma AOP publicada. O Git guarda somente o blueprint aprovado, com comentários.

Cada passo do blueprint guarda a linha do português estruturado que o originou. Durante a execução, a trilha registra essa linha junto com o passo. Assim, o operador que acompanha um caso, o arquiteto que investiga uma falha e o auditor que faz o replay veem sempre em que linha da AOP a execução está ou esteve. Esse mapeamento é o que torna a depuração e a auditoria práticas para quem lê a AOP e não o blueprint.

### Execução, intervenção e curadoria

O operador escolhe um procedimento do seu departamento e informa as entradas. Ele vê a versão em uso, o passo atual, os resultados já obtidos e as pendências. Quando uma decisão exige intervenção, ele vê o contexto do caso e os campos esperados na resposta, mesmo que a pergunta venha de uma AOP de outro departamento.

Ao resolver uma exceção, o operador pode abrir uma proposta de melhoria a partir do próprio caso. A proposta identifica a versão, o passo, o que aconteceu, a solução e os casos aos quais ela se aplica, e vai ao departamento dono daquele passo.

### Auditoria

O auditor abre uma execução e avança passo a passo, acompanhando a linha correspondente da AOP em português estruturado. Ele vê o plano seguido, os dados usados, as decisões humanas e as evidências. O replay usa o que ficou registrado e não consulta nenhum sistema de novo.

## Princípios

1. **O procedimento é o produto.** O valor está na base de AOPs publicadas e nos catálogos, mais do que no executor.
2. **Determinístico por padrão, IA onde for preciso.** Cada ação declara seu efeito. Só as ações de modelo de linguagem acionam um modelo.
3. **Incompleto é aceitável, silencioso não é.** Diante do que não sabe tratar, a AOP pergunta ou encaminha. Ela não infere dados ausentes.
4. **O humano decide o que vira regra.** A operação propõe. O arquiteto do departamento dono publica.
5. **Tudo deixa evidência.** O que não está na trilha não pode ser auditado nem aprendido.
6. **Legível por quem é dono.** O arquiteto precisa conseguir ler e manter a AOP sem ajuda de Engenharia. Toda execução aponta de volta para as linhas que ele escreveu.
7. **Escrito uma vez, usado por todos.** Um procedimento comum tem um dono e uma definição. Quem o usa chama a versão que escolheu, e o dono decide o que muda.
8. **Automatizar por partes.** Uma AOP pode cobrir só um trecho do processo, com o começo e o fim ainda manuais. O trecho tem pontas bem definidas, para encaixar no que continua manual.
9. **Cada dado vai só aonde pode ir.** Um dado sensível só vai ao modelo e ao sistema que podem recebê-lo, e isso é conferido antes de executar, não confiado à boa vontade de quem escreve ([plataforma.md](plataforma.md), "Modelos e classes de dados").

## O mesmo desenho em outras empresas

O primeiro MVP consulta dados de empresas. O mesmo desenho deve servir a outros setores, cada um instalado na própria empresa:

| Setor e caso | Como a AOP seria usada |
| --- | --- |
| **Banco · Validação de boletas** | Valida cada grupo econômico pelo total das suas boletas no lote e só então aplica as regras do produto a cada boleta dos grupos aptos. |
| **Banco · Abertura de contas** | Confere documentação e identificação, consulta os sistemas autorizados, encaminha pendências e registra a abertura. |
| **Jurídico · Revisão de contratos** | Localiza cláusulas, compara com as regras aprovadas e apresenta divergências e evidências. |
| **Seguros · Investigação de sinistros** | Reúne registros e evidências autorizadas, aplica as verificações previstas e encaminha os achados. |
| **Atendimento · Chatbot bancário** | Identifica os dados necessários, consulta os sistemas autorizados e apresenta a resposta prevista. Encaminha a um operador o que estiver fora do fluxo. |
| **Saúde · Autorização prévia** | Confere a documentação, consulta a situação do pedido e encaminha pendências à equipe responsável. |

## Onde estamos

O produto já funciona como uma estação local: um domínio, o Cadastro, com o ciclo completo de autoria, execução, intervenção, aprendizado e auditoria, pela linha de comando e por um painel web local ([mvp.md](mvp.md)). O caminho até a plataforma, em etapas, está em [plataforma.md](plataforma.md), e a fase em andamento no [roadmap.md](roadmap.md). A primeira etapa é a organização por departamentos, ainda numa máquina só (D-113).
