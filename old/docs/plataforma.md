# Plataforma

Este documento descreve a arquitetura alvo da plataforma e o caminho até ela, em etapas. O porquê e para quem estão em [vision.md](vision.md). O que o código faz hoje, módulo a módulo, está em [modules.md](modules.md) e nas especificações em [specs/](specs/). A fase em andamento está no [roadmap.md](roadmap.md), e as decisões citadas aqui em [decisoes.md](decisoes.md).

Nada aqui é contrato de código. Cada etapa, quando começar, vira entregas no roadmap, e os contratos mudam nas especificações junto com o código (D-114).

## Onde roda

**Uma instalação por empresa** (D-101). A plataforma roda num servidor da empresa, que pode ser uma máquina na nuvem dela. Os aplicativos que as AOPs usam, como o Office e o sistema próprio da empresa, ficam nessa máquina ou ao alcance dela. O servidor alvo é Windows, porque é onde esses aplicativos rodam.

Hoje, tudo roda na máquina de quem opera: a estação local, em macOS, com a pasta `~/.aopkb`. A primeira etapa, a de departamentos, continua assim (D-113). O ambiente Windows para desenvolver e testar ainda não existe, e a etapa que depende dele espera por ele.

## As peças

```text
                               ┌──────────────── centro de controle ─────────────────┐
  pessoas ──▶ painel ─────────▶│ base: AOPs, catálogos, registro (Git)               │
  sistemas ─▶ API, gatilhos ──▶│ trilha, propostas, usuários, departamentos          │
                               │ política de acesso, segredos, fila de trabalho      │
                               └───────────────┬────────────────────▲────────────────┘
                                   trabalho    │                    │  eventos da trilha,
                                               ▼                    │  pedidos de segredo
                               ┌──────────── estação de execução ─────────────────────┐
                               │ executor  ·  adaptadores                             │
                               │ gateway (APIs, arquivos)  ·  navegador  ·  desktop   │
                               │ modelos (API e linha de comando)  ·  trabalhos longos│
                               └──────────────────────────────────────────────────────┘
```

### Centro de controle

O dono do estado da plataforma. Guarda a base de conhecimento (AOPs publicadas, catálogos e registro, no Git), a trilha, as propostas, os usuários e os departamentos. Serve o painel e a API, recebe os gatilhos e mantém uma fila de trabalho. Decide quem pode o quê: o mandato de cada pessoa em cada departamento e o que cada AOP pode usar. Guarda os segredos e os entrega, um a um, a quem tem mandato para usá-los.

### Estação de execução

Um processo que pega trabalho da fila do centro: iniciar uma execução, responder, retomar, liberar a janela. Ele roda o executor e os adaptadores, e grava os eventos na trilha do centro. A trava de quem conduz uma execução vira um aluguel no centro, renovado enquanto a estação trabalha. A estação pega o trabalho, e não o recebe: assim ela funciona atrás de um firewall e como serviço do Windows. Pode haver uma ou várias.

O executor não muda. Ele já fala com a trilha, o registro e as integrações por portas (`core.ports`), e só a implementação dessas portas muda de lugar. As garantias de hoje continuam: a trilha só de acréscimo, o replay sem contatar nada, o executor que não infere dados ausentes.

Na primeira etapa, centro e estação de execução continuam sendo um processo só, na máquina de quem opera. A separação é uma etapa própria (veja "O caminho").

## Subsistemas de execução

Cada subsistema é um jeito de a AOP tocar o mundo. Todos seguem as mesmas regras: a ação declara o efeito, o contrato é tipado, cada tentativa tem prazo, tudo o que foi feito vira evidência na trilha, e, diante do que não sabe tratar, o subsistema pausa e chama uma pessoa.

| Subsistema | Para quê | Situação |
| --- | --- | --- |
| **Gateway** | APIs e arquivos, inclusive as APIs que a engenharia de cada departamento traz. | Existe, como processo próprio na estação. |
| **Navegador (CUA)** | Sites, pelo Chrome, com roteiro determinístico e camada de agente. | Existe. |
| **Desktop** | Aplicativos do computador: Office, o sistema próprio da empresa. | Alvo. |
| **Modelos** | Texto, extração, decisão assistida, imagem. | Existe por agente de linha de comando. A API dos provedores é alvo. |
| **Trabalhos longos** | Execução de código, extrações, treino e validação de modelos, de horas. | Alvo. |

### Gateway: a política no centro, a execução na estação

O gateway é quem de fato contata as APIs e os arquivos. Ele fica na estação de execução, perto do que contata. A governança fica no centro (D-110).

**Na estação de execução, a execução:**
- O gateway divide o Chrome com o navegador (D-42). Quando um site pede uma verificação de acesso, a janela está na máquina da estação, e é lá que a pessoa age.
- Os aplicativos de desktop e os arquivos da empresa estão na máquina da estação. O centro não os alcança.
- Páginas inteiras e arquivos não fazem a volta pelo centro.

**No centro, a governança:**
- **Política:** que integração cada AOP pode usar. É declarada no escopo da AOP (INT-23) e conferida pelo compilador e pelo executor antes de executar.
- **Segredos:** guardados no centro e entregues à estação para uma tentativa, só se a AOP tem mandato para aquele recurso. O pedido fica registrado.
- **Registro de acesso:** é a trilha. Cada tentativa grava a integração, as entradas, a saída, as evidências, o horário e quem pediu.

### Desktop

Para os aplicativos do computador, com foco em robustez, o subsistema segue as mesmas duas camadas do navegador (INT-39):

1. **Roteiro determinístico, pela acessibilidade do sistema** (UI Automation, no Windows): o roteiro encontra cada controle pelo nome e pelo papel, como os roteiros do navegador encontram um botão pelo rótulo. É o caminho rápido e previsível.
2. **Camada de agente, por visão:** quando o roteiro não encontra o que espera, um modelo vê a tela e propõe a próxima ação. O adaptador confere a proposta e a executa, restrita ao objetivo do passo.
3. **A pessoa, na mesma tela,** quando nenhuma das duas resolve.

Cada ação registra a janela, o horário, a captura de tela e o que foi lido. Uma recuperação pela camada de agente pode originar uma proposta de revisão do roteiro (INT-53). O subsistema não contorna nenhuma verificação de acesso.

### Modelos e classes de dados

Há duas formas de chegar a um modelo, e as duas continuam (D-111):

- **Pela API do provedor de nuvem da empresa:** Azure OpenAI e Bedrock hoje, e Vertex em breve. Um recurso de modelo no domínio da empresa pode receber dados que não podem sair dela.
- **Por um agente de linha de comando:** Devin, Claude Code, Codex ou Pi, como hoje.

A AOP controla que tipo de modelo recebe cada dado:

- Cada campo do catálogo ganha uma **classe de dado**, como público, interno ou pessoal e sigiloso.
- Cada **recurso de modelo** declara o provedor, o modelo, a forma de acesso e as classes que pode receber.
- A AOP declara, no escopo, os recursos de modelo que usa. O compilador recusa a AOP que mande um campo a um modelo que não pode recebê-lo.

O controle fica na AOP e no compilador, e não na escolha de quem roda, porque é a única forma de a garantia valer antes de o dado sair (princípio 9 da visão).

### Trabalhos longos

Um treino, uma extração grande ou uma validação pode levar horas. Esses trabalhos rodam num serviço do provedor de nuvem da empresa, e a plataforma os aciona e acompanha (D-112):

1. O passo submete o trabalho e recebe um identificador.
2. A execução fica **aguardando trabalho**, como fica aguardando uma resposta, sem prender a estação de execução.
3. Quando o trabalho termina, a execução retoma do mesmo ponto, com o resultado e as evidências.

O primeiro caso é o autoresearch do Data Science e IA: um `repetir até`, com teto, sobre treinar, medir e decidir se o resultado fica. A linguagem já tem o laço com teto. O que falta é o passo que submete e espera, e o subsistema de execução de código.

## Pessoas e outros departamentos

A AOP é um trecho do processo ([vision.md](vision.md), "A AOP é um trecho do processo"). As pontas e as esperas no meio dele pedem estas peças:

- **Entradas,** com o contrato da AOP: uma pessoa no painel ou na linha de comando, como hoje; uma chamada de API; um formulário; um e-mail que chega.
- **Entregas,** a outro processo, a uma pessoa ou a outro departamento, com confirmação de recebimento. A entrega ao processo manual (INT-46) é o primeiro caso.
- **Esperas longas:** uma pergunta pode esperar horas ou dias. A interrupção já tem prazo e tratamento ao vencer, e sobrevive a reinícios (INT-31, INT-45).
- **Gatilhos:** uma pessoa, uma chamada de API, uma agenda, a chegada de um e-mail ou de um arquivo.

**Em aberto: o canal de quem está fora e quem responde de fora.** Algumas pessoas que precisam responder são de outro departamento e não usam a plataforma. As alternativas, ainda sem escolha (pendência P-08 no roadmap):

| Alternativa | Como funciona | O que pesa |
| --- | --- | --- |
| **Formulário por link** | A plataforma envia um link de uso único, e a pessoa responde numa página servida pela própria plataforma. | Simples. A trilha identifica quem respondeu pelo endereço a que o link foi enviado, e não por um usuário autenticado. |
| **E-mail** | A pergunta vai por e-mail, e a resposta é lida de volta. | Natural para quem está fora. Pede uma caixa de e-mail ligada à plataforma e uma leitura confiável da resposta. |
| **Só usuários da plataforma** | Quem responde precisa ter usuário, mesmo que só para isso. | A identidade fica forte. Cada departamento que só responde vira usuário da plataforma. |

## Identidade e acesso

Hoje cada pessoa tem um usuário e uma senha próprios da ferramenta (INT-64). Numa empresa, o alvo é o login corporativo, pelo provedor de identidade da empresa. Essa etapa fica para depois, porque o jeito certo depende de cada empresa e precisa ser entendido nela (D-113). O mandato por departamento não depende dela: ele vale para os usuários de hoje e continua valendo com o login corporativo.

## O caminho

A ordem pode mudar com o que cada etapa ensinar. Cada uma vira uma fase do roadmap quando começar.

| Etapa | O que entrega | Por que nesta ordem |
| --- | --- | --- |
| **1. Departamentos** | Departamentos como domínios, papéis e mandato por departamento, AOPs e itens compartilhados, catálogo por departamento com vocabulário único, visibilidade e painel por departamento. Numa máquina só. | Muda o produto mais do que qualquer infraestrutura, e não precisa de servidor, Windows nem login corporativo (D-113). |
| **2. Pontas do processo** | Entradas por API, entregas generalizadas, esperas longas e o canal de quem está fora, depois de decidida a pendência P-08. | Permite automatizar só um trecho de um processo e encaixá-lo no que continua manual. |
| **3. Centro e estação de execução** | O centro como processo próprio, com API, fila e aluguel da condução, e a estação de execução separada, ainda na mesma máquina. | Prepara o servidor e as várias estações de execução. |
| **4. Modelos e classes de dados** | Acesso pela API dos provedores, recursos de modelo, classes de dados e a verificação no compilador. | Os dados sensíveis do RH e dos clientes precisam dela antes de entrar em produção. |
| **5. Trabalhos longos** | O passo que submete e espera, e a execução de código no provedor. O autoresearch como primeiro processo. | É o que o Data Science e IA precisa para começar. |
| **6. Windows e desktop** | Centro e estação de execução no servidor Windows, e o subsistema de desktop. | Depende do ambiente Windows, que ainda não existe. |
| **7. Identidade corporativa** | Login pelo provedor de identidade da empresa. | Depende de entender cada empresa. |

## O que não muda

Em todas as etapas, valem as regras do produto que o código nunca viola ([intent.md](intent.md)):

- Uma execução não altera AOP, catálogo, roteiro nem registro.
- Só o arquiteto, do departamento dono, publica. Nada é publicado automaticamente.
- A trilha é só de acréscimo.
- O executor não infere dados ausentes.
- O replay não contata sistemas, sites nem modelos.
- Nenhum subsistema contorna verificações de acesso: ele pausa e chama uma pessoa.
- Dados pessoais reais não entram no repositório.
