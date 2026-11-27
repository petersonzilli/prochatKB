# Intenção do produto

Este documento lista o que o produto garante. Cada regra tem um identificador (`INT-nn`) que código, testes e especificações citam. O porquê e a experiência de uso estão em [vision.md](vision.md). O recorte do primeiro MVP está em [mvp.md](mvp.md). Os termos estão em [glossario.md](glossario.md).

Uma regra marcada com **(pós-MVP)** faz parte do produto, mas fica fora do primeiro MVP. Uma regra marcada com **(fase Departamentos)** passa a valer ao fim dessa fase do [roadmap.md](roadmap.md). Até lá, valem as regras que ela refina. Uma regra marcada com **(alvo)** descreve a plataforma de [plataforma.md](plataforma.md) e ainda não tem fase.

## 1. Base de conhecimento

- **INT-01.** A base reúne quatro catálogos: AOPs, campos e dados, integrações e guardrails. Toda AOP só usa nomes que existem nos catálogos.
- **INT-02.** O catálogo de campos define nome, tipo, significado e origem de cada dado. Um conceito tem um único nome em um domínio.
- **INT-03.** O catálogo de integrações declara, para cada integração, o efeito, as entradas, as saídas, os recursos e o tratamento de resultado incerto. Engenharia cadastra e mantém.
- **INT-04.** O catálogo de guardrails define restrições nomeadas que as AOPs referenciam em seu escopo.
- **INT-05.** Domínios e subdomínios organizam as AOPs. O identificador `dominio.subdominio/nome.vN` mostra o domínio responsável, o procedimento e a versão.
- **INT-06.** Os catálogos são arquivos versionados. Uma mudança de catálogo tem autor, data e histórico.

## 2. AOP e contratos

- **INT-07.** Uma AOP declara nome, descrição, domínio, identificador, versão, entradas, saídas obrigatórias, saídas condicionais, passos, recursos, guardrails, alçadas e limites.
- **INT-08.** O corpo de uma AOP combina sete construções: ação, sequência, condição, laço, interrupção, checkpoint e chamada a outra AOP.
- **INT-09.** Uma AOP chama outra por identificador e versão. A chamada vê só as entradas declaradas e devolve só as saídas do contrato.
- **INT-10.** Uma AOP chamada declara quais dados e verificações aceita como entrada, com requisitos de origem e de atualidade. Quando as entradas atendem ao contrato, ela reaproveita o trabalho anterior. Quando não atendem, segue o tratamento que declarou. A trilha registra o que foi reaproveitado e de qual chamada veio.
- **INT-11.** Uma versão publicada é imutável. Mudar o comportamento exige nova versão.
- **INT-12.** Regras de encaminhamento que crescem com o uso ficam em uma instrução de escolha, entre os passos da AOP, com um caso obrigatório para o que ainda não tem regra. Acrescentar uma regra é acrescentar um valor a um caso, ou um caso novo, e publicar nova versão.

## 3. Autoria e publicação

- **INT-13.** O arquiteto pode criar um rascunho por conversa em linguagem natural, por instruções em etapas ou por edição direta. As três formas trabalham sobre o mesmo rascunho.
- **INT-14.** O português estruturado é desenhado para leitura e manutenção pelo arquiteto. Ele tem um conjunto pequeno e fixo de instruções e não aceita português livre como instrução. Os erros de compilação são escritos em português e apontam a linha e o motivo.
- **INT-15.** O blueprint aprovado é o único artefato da AOP versionado no Git. Ele aceita comentários.
- **INT-16.** O aplicativo gera o português estruturado a partir do blueprint. Gerar o texto e recompilá-lo sem mudanças preserva o comportamento, os contratos, as versões das chamadas e os escopos.
- **INT-17.** Só o arquiteto publica. A publicação cria um commit. O registro liga identificador e versão ao commit e às versões das dependências.
- **INT-18.** O registro responde quais AOPs dependem de uma versão, direta ou indiretamente.
- **INT-19.** Importar um SOP em Word como ponto de partida. **(pós-MVP)**

## 4. Compilação

O compilador aplica o formalismo FAOP e consulta os catálogos antes de gerar o blueprint. Ele confere o que o arquiteto declarou e não infere intenção.

- **INT-20 · FNF-1 Decomposição.** Cada ação tem no máximo um efeito externo, declarado. O compilador rejeita ações com mais de um efeito.
- **INT-21 · FNF-2 Tipagem.** Cada passo e cada condição lê só campos já disponíveis, com o tipo esperado. Todo caminho de conclusão produz as saídas obrigatórias.
- **INT-22 · FNF-3 Fatoração.** Um trecho compartilhado tem uma definição única, chamada por versão. O compilador aponta cópias exatas e o arquiteto decide entre fatorar e declarar os trechos distintos. O compilador rejeita ciclos de chamada. A busca por cópias aproximadas fica **(pós-MVP)**, e a assinatura registra essa limitação.
- **INT-23 · FNF-4 Escopo.** Cada AOP declara os recursos usados por ela e pelas AOPs que chama. Em cada rota de chamada valem os guardrails da própria AOP e os das AOPs que a chamaram naquela rota, com a origem de cada declaração preservada.
- **INT-24 · +B Limites.** Para certificar +B, todo laço tem teto de iterações e toda ação, espera e tratamento de falha tem limite de tempo e de custo. O compilador soma os limites por caminho. O executor e as integrações aplicam os limites.
- **INT-25 · +O Otimização.** O compilador só marca passos para execução paralela quando eles são independentes: nenhum lê o que o outro escreve e nenhum grava no mesmo campo ou recurso.
- **INT-26.** O compilador calcula a assinatura de cada blueprint: formas normais atendidas, extensões e nível de uso de IA (nenhum modelo, modelo como ferramenta, planejador).

## 5. Execução

- **INT-27.** O executor segue o blueprint publicado. Ele não recebe o português estruturado e não decide fora do plano.
- **INT-28.** O executor valida as entradas e as saídas de cada passo contra o contrato.
- **INT-29.** O executor só aciona uma integração que esteja no escopo da chamada em curso.
- **INT-30.** Ações sem modelo de linguagem são executadas sem acionar um modelo.
- **INT-31.** O executor salva a posição e o estado do fluxo a cada passo. Depois de um reinício, a execução retoma do ponto salvo, com os passos concluídos e o histórico de tentativas preservados.
- **INT-32.** Toda chamada externa tem registro de início e de resultado. Quando o resultado de uma gravação for incerto, o contrato da integração define o tratamento: conferir o efeito anterior, repetir com o mesmo identificador ou pedir conferência humana.
- **INT-33.** Cada tentativa tem prazo. Esgotadas as tentativas, a AOP segue o tratamento que declarou. Nunca há repetição sem teto.
- **INT-34.** Em um laço paralelo, cada item tem chamada, estado e evidências próprios. Uma pausa em um item não detém os outros. A saída segue a ordem declarada pelo procedimento, seja qual for a ordem de término.
- **INT-35.** O executor não infere dados ausentes. Uma coleta interrompida fica marcada como parcial, com ponto de retomada, e a marca acompanha os resultados derivados.

## 6. Integrações

- **INT-36.** O gateway media as chamadas de API e MCP. Para a AOP, uma integração de gateway é uma chamada com contrato tipado, seja qual for a implementação por trás.
- **INT-37.** As ações de CUA passam por um adaptador dedicado, fora do gateway, com o perfil autorizado do operador.
- **INT-38.** A AOP declara as ações de CUA no nível do negócio, cada uma com uma pós-condição. O roteiro de navegação que executa cada ação fica no catálogo de integrações.
- **INT-39.** O adaptador de CUA trabalha em camadas, nesta ordem: caminho determinístico pelo roteiro, recuperação por agente restrita ao objetivo do passo e ao domínio autorizado, e operador na mesma janela. O executor só aceita o passo quando a pós-condição passa.
- **INT-40.** O adaptador de CUA não contorna verificações de acesso do site, como captcha. Nesses casos, pausa e chama o operador.
- **INT-41.** Cada ação de CUA registra endereço, horário, captura de tela e conteúdo da página.
- **INT-42.** Um nó de LLM recebe só os dados declarados em seu contrato e devolve uma saída validada contra o contrato. A trilha registra o que foi enviado e o que voltou.
- **INT-43.** Recuperação e geração são ações distintas, cada uma com contrato e evidência. **(pós-MVP, para agentes virtuais)**
- **INT-44.** Um sistema de agentes virtuais pode chamar uma AOP publicada. **(pós-MVP)**

## 7. Intervenção humana

Quatro mecanismos são distintos e não se substituem:

| Mecanismo | O que é | Vale para | Quem decide | Vira regra? |
| --- | --- | --- | --- | --- |
| **Decisão do caso** | Resposta a uma interrupção prevista pela AOP. | Aquele caso. | Operador, dentro da alçada. | Não. |
| **Ajuste local** | Mudança em um passo pendente, com justificativa. | Aquela chamada. | Operador autorizado pela AOP. | Não. Fica auditável. |
| **Alerta temporário** | Aviso de condição passageira, com origem e validade. **(pós-MVP)** | Uma janela de tempo. | Operador. | Não. |
| **Proposta de revisão** | Pedido de mudança em AOP, catálogo ou roteiro. | Execuções futuras. | Arquiteto. | Só depois da publicação. |

- **INT-45.** Uma interrupção declara os campos de retorno, quem pode responder, o prazo e o tratamento ao expirar. O executor valida a resposta, registra quem a forneceu e continua do ponto salvo.
- **INT-46.** Uma AOP pode encaminhar o caso ao processo manual de duas formas. Na retomada, ela aguarda os campos de retorno e continua. Na transferência, ela entrega o caso e as evidências, e a confirmação de recebimento encerra a execução com o estado `encaminhado_ao_manual`.
- **INT-47.** Quando a AOP permite ao operador escolher o desfecho, ela define quem tem essa alçada e a escolha fica na trilha.
- **INT-48.** Um ajuste local só é aceito em passo pendente, dentro da alçada declarada, com justificativa. Antes da retomada, o executor valida a revisão e preserva cópias imutáveis do texto e do blueprint anteriores e aplicados, o autor, o horário, a alçada e o ponto a partir do qual a mudança vale.
- **INT-49.** Um ajuste local vale só para a chamada e o caso autorizados. O registro permanece disponível mesmo que o arquiteto nunca publique a mudança.

## 8. Aprendizado

- **INT-50.** Uma execução nunca altera uma AOP, um catálogo ou um roteiro.
- **INT-51.** Uma proposta de revisão identifica a versão, o passo, o que aconteceu, a solução adotada, os casos a que se aplica e as evidências. Ela nasce de um caso em andamento ou de um caso concluído manualmente.
- **INT-52.** Uma proposta pode pedir mudança em uma etapa, em uma escolha, em um contrato de integração, em um roteiro de navegação, em um termo do vocabulário ou em um guardrail.
- **INT-53.** Quando a recuperação por agente ou o operador resolve uma ação de CUA que o roteiro não resolveu, o sistema registra o ocorrido de forma que possa originar uma proposta de revisão do roteiro.
- **INT-54.** O arquiteto decide se a solução vira regra para casos futuros ou se o caso continua sendo avaliado individualmente. A decisão fica registrada com a proposta.
- **INT-55.** Uma versão publicada a partir de uma proposta fica ligada a ela e, por ela, aos casos e evidências de origem.
- **INT-56.** O sistema nunca muda regras nem publica versões por conta própria.

## 9. Trilha, auditoria e replay

- **INT-57.** A trilha é só de acréscimo. Nenhum evento é alterado ou apagado.
- **INT-58.** Cada passo executado registra a identidade da AOP, a versão publicada de origem, a revisão efetiva, as entradas, as saídas, as tentativas, os tempos, as permissões aplicadas e as decisões humanas.
- **INT-59.** O auditor pode abrir o texto e o blueprint exatos usados em cada passo, inclusive um ajuste local.
- **INT-60.** O replay reaplica a lógica com as entradas e respostas registradas, passo a passo, e mostra as decisões e os resultados de cada revisão efetiva. Ele não contata sistemas, sites nem modelos.
- **INT-61.** O histórico das execuções fica em armazenamento local, separado do repositório de blueprints.
- **INT-62.** Cada passo do blueprint guarda a linha do português estruturado que o originou. A trilha registra essa linha em cada passo executado. O acompanhamento da execução, as mensagens de erro e o replay mostram a linha correspondente da AOP. Um ajuste local mostra as linhas da revisão efetiva.
- **INT-63.** Toda saída mostra o horário no fuso do computador e indica o fuso, inclusive a saída em JSON, com o deslocamento. O que é gravado não muda: a trilha grava em UTC.

## 10. Usuários e acesso

- **INT-64.** Quem age na estação é um usuário cadastrado nela, autenticado por uma senha própria da ferramenta. O cadastro não depende do usuário do sistema operacional nem de outro serviço.
- **INT-65.** Um usuário pode ter vários papéis. Cada ato usa um papel ativo, que precisa ser um dos papéis do usuário. A trilha grava o usuário e o papel ativo.
- **INT-66.** Só Engenharia administra usuários. Um usuário nunca é apagado, só desativado, e a estação sempre tem um usuário ativo de Engenharia. Cada mudança no cadastro fica num histórico só de acréscimo.
- **INT-67.** Uma sessão termina depois de 30 minutos sem uso. A senha nunca aparece em tela, saída, trilha, histórico ou log.

## 11. Compromissos verificáveis

Cada execução deve permitir verificar cinco propriedades:

| Compromisso | O que é verificável | Regras |
| --- | --- | --- |
| **Rastreabilidade** | Quais passos rodaram, em que ordem, sob qual versão, sobre quais dados e a partir de qual linha da AOP. | INT-58, INT-62 |
| **Auditabilidade** | Quais evidências sustentam o resultado, quais regras foram aplicadas e quem interveio ou aprovou. | INT-45, INT-48, INT-59 |
| **Reprodutibilidade** | Como o plano publicado chega ao resultado com as entradas e observações registradas. | INT-60 |
| **Controle de acesso** | Quais integrações e recursos foram autorizados, sob qual identidade e papel. | INT-23, INT-29, INT-65 |
| **Limites de tempo e custo** | Quais limites se aplicaram, quanto foi consumido e como o esgotamento foi tratado. | INT-24, INT-33 |

## 12. Departamentos

Um departamento é um domínio da base (INT-05). As regras abaixo dão a cada departamento as suas AOPs, o seu vocabulário, as suas integrações, os seus segredos e as suas pessoas, e dizem como um departamento usa o que o outro compartilha. O porquê está em [vision.md](vision.md), "Os departamentos", e as decisões em [decisoes.md](decisoes.md) (D-102 a D-109).

- **INT-68.** Cada AOP, item de catálogo, segredo e execução pertence a um departamento. O catálogo comum pertence à plataforma. **(fase Departamentos)**
- **INT-69.** Um usuário tem papéis em cada departamento em que trabalha. Cada ato usa um departamento ativo e um papel ativo, que precisa ser um dos papéis do usuário naquele departamento. A trilha grava o usuário, o departamento e o papel. Refina INT-65. **(fase Departamentos)**
- **INT-70.** Só o operador do departamento dono da AOP inicial a executa. A execução pertence a esse departamento, inclusive as chamadas a AOPs de outros departamentos. **(fase Departamentos)**
- **INT-71.** Uma AOP só chama a AOP de outro departamento se ela estiver marcada como compartilhada na versão chamada. Um item de catálogo de outro departamento só é usado se estiver marcado como compartilhado. O compilador recusa o resto, com a linha e o motivo. Deixar de compartilhar vale para as versões seguintes. **(fase Departamentos)**
- **INT-72.** Uma interrupção numa AOP de outro departamento é respondida pelos papéis da alçada no departamento da execução, que é o responsável pela execução inteira. O mesmo vale para o ajuste local. Refina INT-45 e INT-48. **(fase Departamentos)**
- **INT-73.** Uma proposta nascida num passo de uma AOP vai à curadoria do departamento dono dessa AOP, venha de onde vier. Quem propôs é avisado da decisão e da versão que a atender. Refina INT-51 e INT-54. **(fase Departamentos)**
- **INT-74.** Só o arquiteto do departamento dono publica uma AOP, inclusive uma compartilhada, e decide se ela é compartilhada. Refina INT-17. **(fase Departamentos)**
- **INT-75.** Cada usuário vê as execuções, a trilha e as evidências do próprio departamento. A auditoria vê as de todos. O dono de uma AOP vê, numa proposta, as evidências ligadas a ela, e não o resto da execução de outro departamento. **(fase Departamentos)**
- **INT-76.** O vocabulário é único na empresa: um nome de campo, tipo, integração ou guardrail tem um só significado em todos os departamentos. Cada departamento guarda os seus itens na sua pasta do catálogo, e a pasta diz quem é dono e quem publica. Refina INT-02 e INT-06. **(fase Departamentos)**
- **INT-77.** Os segredos e o perfil do navegador pertencem a um departamento. Uma AOP só usa os segredos do próprio departamento ou os do catálogo comum. **(fase Departamentos)**
- **INT-78.** A Engenharia tem dois níveis. A da plataforma mantém o catálogo comum, os agentes, os modelos e os usuários, e dá os papéis de cada usuário em cada departamento. A de cada departamento mantém as integrações, os roteiros e os segredos dele. Refina INT-03 e INT-66. **(fase Departamentos)**
- **INT-79.** Os indicadores são por departamento. Uma AOP compartilhada mostra também o uso por departamento que a chama. **(fase Departamentos)**

## 13. Plataforma

Regras da plataforma alvo de [plataforma.md](plataforma.md), ainda sem fase.

- **INT-80.** Cada campo tem uma classe de dado, e cada recurso de modelo declara as classes que pode receber. O compilador recusa uma AOP que mande um campo a um modelo que não pode recebê-lo. **(alvo)**
- **INT-81.** Um trabalho longo é submetido por um passo, e a execução aguarda o fim sem prender quem a executa. Quando o trabalho termina, a execução retoma do mesmo ponto, com o resultado e as evidências. **(alvo)**
- **INT-82.** Uma AOP pode começar por uma entrada de fora (API, formulário, e-mail) e terminar numa entrega a outro processo, pessoa ou departamento, sempre pelo contrato dela e com confirmação de recebimento. Generaliza INT-46. **(alvo)**
- **INT-83.** As ações em aplicativos do computador seguem as mesmas camadas e regras do navegador: roteiro determinístico, camada de agente restrita ao objetivo do passo, e a pessoa na mesma tela. Nenhuma contorna uma verificação de acesso. Estende INT-39 a INT-41. **(alvo)**
- **INT-84.** A política de acesso e os segredos ficam no centro de controle. A estação de execução recebe um segredo para uma tentativa, só se a AOP tem mandato para o recurso, e o pedido fica registrado. **(alvo)**

