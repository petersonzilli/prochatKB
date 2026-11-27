# Glossário

Este é o vocabulário único do projeto. Documentos, código, testes e mensagens do aplicativo usam estes termos com estes significados. Se um termo novo for necessário, ele entra aqui antes de aparecer em outro lugar.

**Regra de nomes no código:** conceitos técnicos de implementação ficam em inglês (`blueprint`, `executor`, `registry`, `checkpoint`). Termos de domínio ficam em português, sem acentos nos identificadores (`alcada`, `proposta`, `evidencia`). A coluna "No código" fixa cada caso.

## Procedimentos

| Termo | Definição | No código |
| --- | --- | --- |
| **SOP** | Procedimento escrito para orientar o trabalho de uma pessoa. | — |
| **AOP** | Procedimento escrito para execução por agente. Tem identidade, versão, contrato, passos, escopo e limites. | `Aop` |
| **FAOP** | O formalismo que trata cada AOP como função tipada sobre um estado com escopo. É a base das verificações do compilador (arXiv 2610.22061v2). | — |
| **Identificador** | Nome único de uma AOP no formato `dominio.subdominio/nome.vN`. | `aop_id` |
| **Versão** | Um estado publicado e imutável de uma AOP. Mudar o comportamento exige nova versão. | `version` |
| **Contrato** | O que a AOP lê do chamador (entradas), o que sempre devolve (saídas obrigatórias) e o que devolve só em alguns caminhos (saídas condicionais). | `Contract` |
| **Passo** | Uma unidade do corpo da AOP: ação, sequência, condição, laço, interrupção, checkpoint ou chamada. | `Step` |
| **Ação** | Passo que faz um trabalho único. Tem no máximo um efeito externo. | `Action` |
| **Efeito** | O tipo de contato de uma ação com o mundo: API, navegador (CUA), modelo de linguagem, arquivo ou cálculo local (sem efeito externo). | `Effect` |
| **Chamada** | Uma invocação de uma AOP dentro de uma execução. Tem estado próprio. Vê só as entradas declaradas e devolve só as saídas do contrato. A AOP inicial também é uma chamada. | `Call` |
| **Passo a passo** | Acompanhar uma execução ou um replay parando a cada passo, com a navegação por linha, passo ou tipo de passo. Só lê: não muda a trilha. | `StepObserver`, `Navigator` |
| **Tipo de passo** | O que um passo faz, em uma palavra: `api`, `navegador`, `modelo`, `arquivo`, `calculo`, `pergunta`, `chamada`, `decisao`, `laco` ou `controle`. | `step_kind` |
| **Escolha** | Instrução que segue um caminho conforme o valor de uma expressão (`escolher conforme`). Cada caso lista valores, e o caso `outro` trata o que ainda não tem regra. No MVP, leva o CNAE principal a uma rota. | `SwitchStep` |
| **Rota** | O encaminhamento escolhido para um item: uma análise especializada, o perfil básico ou a análise manual. | `rota` |
| **Conferência de registro profissional** | Análise especializada de uma empresa cuja atividade depende de registro em um conselho profissional. Indica o conselho, conta os sócios-administradores e deixa o resultado marcado para conferência. Não consulta o conselho. | `registro_profissional` |

## Base de conhecimento

| Termo | Definição | No código |
| --- | --- | --- |
| **Base de conhecimento procedural** | O conjunto das AOPs publicadas e dos catálogos que elas usam. | — |
| **Catálogo** | Lista controlada e versionada de definições que as AOPs referenciam. São quatro: AOPs, campos e dados, integrações, guardrails. | `catalog` |
| **Campo** | Um dado com nome, tipo, significado e origem definidos no catálogo. | `Field` |
| **Integração** | Uma capacidade cadastrada por Engenharia que uma ação pode acionar. Tem contrato de entradas e saídas, efeito e recursos. | `Integration` |
| **Recurso** | Dependência externa que uma integração usa: um sistema, um site, um modelo, um arquivo. | `Resource` |
| **Guardrail** | Restrição nomeada que uma AOP declara em seu escopo, como omitir dados sensíveis de um resumo. | `Guardrail` |
| **Escopo** | Os recursos que uma AOP pode usar e os guardrails que valem para ela. | `Scope` |
| **Domínio** | Área responsável por um conjunto de AOPs e pelo vocabulário delas. Pode ter subdomínios. Na empresa, cada domínio é um departamento (D-102). | `domain` |
| **Segredo** | A credencial com que a estação entra em um site que exige conta. Fica só na estação, fora do Git, da trilha e das evidências. O catálogo o cita pelo nome. Com a fase Departamentos, pertence a um departamento (INT-77). | `Secrets`, `segredo` |
| **CNPJota** | O site local de consulta de CNPJ, sobre a base aberta da Receita Federal. É um serviço separado, tratado como site de terceiros. | pacote `cnpjota`, recurso `cnpjota` |
| **Retrato** | Uma publicação mensal completa da base de CNPJ da Receita Federal. O CNPJota ingere um retrato. | `retrato` |
| **Roteiro de navegação** | A parte de uma integração de navegador que diz como executar uma ação de negócio em um site: localizadores, ordem e esperas. Fica no catálogo, mantido por Engenharia. | `NavigationScript` |

## Departamentos e plataforma

| Termo | Definição | No código |
| --- | --- | --- |
| **Departamento** | Um domínio da base visto como parte da empresa: o Cadastro, as Operações, o Comercial, o Marketing, o Data Science e IA, o RH. Tem AOPs, itens de catálogo, segredos, pessoas e execuções próprios. A estrutura organizacional da empresa pode não seguir os departamentos da base. | `domain` |
| **Área** | Um subdomínio, dentro de um departamento. | `subdomain` |
| **Departamento ativo** | O departamento, entre os do usuário, em que ele age num ato. Vai para a trilha com o usuário e o papel ativo. | `departamento` do `Actor` |
| **Mandato** | O que cada papel pode fazer sobre as AOPs, os catálogos e os segredos de um departamento: ver, executar, responder, ajustar, propor, decidir, publicar, compartilhar, manter. | — |
| **Compartilhada** | Marca de uma AOP ou de um item de catálogo que outros departamentos podem usar. Uma AOP compartilhada assume um contrato público, estável entre versões. | `compartilhada` |
| **Dono do conhecimento** | O departamento dono de uma AOP, quando outro departamento a usa. As propostas sobre ela vão à curadoria dele. | — |
| **Catálogo comum** | A parte do catálogo que é de todos os departamentos, mantida pela engenharia da plataforma. | `comum` |
| **Engenharia da plataforma** | O time que mantém a plataforma, o catálogo comum, os agentes, os modelos e os usuários. | — |
| **Engenharia do departamento** | Quem traz as APIs e os sistemas de um departamento para a plataforma e mantém as integrações, os roteiros e os segredos dele. | — |
| **Plataforma** | O produto instalado numa empresa: o centro de controle, as estações de execução e os subsistemas. Hoje é uma estação local. | — |
| **Centro de controle** | A parte da plataforma que guarda o estado (base, trilha, propostas, usuários), serve o painel e a API, recebe os gatilhos, mantém a fila de trabalho e guarda a política e os segredos. Alvo. | — |
| **Estação de execução** | Um processo que pega trabalho da fila do centro e roda o executor e os adaptadores, perto dos sistemas que eles contatam. Alvo. Não confundir com o **executor**, o componente que segue o blueprint. | — |
| **Subsistema** | Um jeito de a AOP tocar o mundo: gateway, navegador, desktop, modelos, trabalhos longos. | — |
| **Classe de dado** | A sensibilidade de um campo, como público, interno ou pessoal e sigiloso. Diz a que modelos e sistemas ele pode ir. Alvo. | — |
| **Recurso de modelo** | Um modelo que a plataforma pode acionar, com o provedor, a forma de acesso (API ou agente de linha de comando) e as classes de dado que pode receber. Alvo. | — |
| **Trabalho longo** | Um trabalho de horas, como um treino ou uma extração, que roda num serviço do provedor de nuvem. A execução aguarda o fim sem prender quem a executa. Alvo. | — |
| **Entrada** | A ponta em que uma AOP começa: um comando, uma chamada de API, um formulário, um e-mail. Sempre pelo contrato da AOP. | — |
| **Entrega** | A ponta em que uma AOP termina, a outro processo, pessoa ou departamento, com confirmação de recebimento. A transferência ao processo manual é o primeiro caso. | — |

## Autoria e publicação

| Termo | Definição | No código |
| --- | --- | --- |
| **Português estruturado** | A forma editável de uma AOP, gerada a partir do blueprint. É o que o arquiteto lê e mantém. Não é português livre: tem instruções fixas e uma forma única de escrever cada coisa. | `aop_text` |
| **Mapeamento de linhas** | A ligação entre cada passo do blueprint e a linha do português estruturado que o originou. A trilha registra a linha de cada passo executado. | `source_line` |
| **Blueprint** | O plano compilado que o executor segue. É o único artefato da AOP versionado no Git. Aceita comentários. | `Blueprint` |
| **Rascunho** | AOP em português estruturado ainda não publicada. | `draft` |
| **Compilação** | Transformar o português estruturado em um blueprint candidato, com todas as verificações. | `compile` |
| **Forma normal (FNF-1 a FNF-4)** | Cada uma das quatro verificações estruturais do FAOP: decomposição, tipagem, fatoração e escopo. | `fnf` |
| **Extensão (+B, +O)** | Garantia adicional: limites de tempo e custo (+B), otimizações que preservam o comportamento (+O). | `extensions` |
| **Assinatura** | Resumo calculado pelo compilador: formas normais atendidas, extensões e nível de uso de IA. | `Signature` |
| **Publicação** | Ato do arquiteto que torna um blueprint candidato a versão em vigor, com um commit no Git. | `publish` |
| **Registro** | Índice que liga identificador e versão ao commit do blueprint e às dependências. | `registry` |

## Execução

| Termo | Definição | No código |
| --- | --- | --- |
| **Gatilho** | O que inicia uma execução. Hoje, um comando do operador. No alvo, também uma chamada de API, uma agenda ou a chegada de um e-mail ou arquivo. | `trigger` |
| **Execução** | Uma rodada de uma AOP publicada, do gatilho até um desfecho. | `Run` |
| **Caso** | A unidade de trabalho que uma pessoa reconhece e acompanha. Cada execução trata um caso. | `caso` |
| **Item** | Um elemento de uma lista que a execução processa com uma chamada própria. No MVP, uma empresa. | `item` |
| **Executor** | O componente que segue o blueprint, valida contratos, aplica escopo e limites e registra a trilha. | `executor` |
| **Gateway** | O componente que media as chamadas de API e MCP. Aplica escopo, prazo e registro. | `gateway` |
| **Camada de agente** | A segunda camada de uma ação de navegador. Quando o roteiro para, um modelo propõe a próxima ação, e o adaptador a confere e executa. | `agente` |
| **CUA** | Ação em aplicativo da estação, como o navegador. Passa por um adaptador próprio, fora do gateway. | `cua` |
| **Pós-condição** | O que precisa ser verdade depois de uma ação para o executor aceitá-la. | `postcondition` |
| **Nó de LLM** | Ação que aciona um modelo de linguagem, pelo agente que a estação escolheu. | `llm` |
| **Agente** | Programa de linha de comando que atende os nós de LLM: Devin, Claude Code, Codex ou Pi. A estação escolhe qual, e as AOPs não o citam. | `agent` |
| **Checkpoint** | Ponto em que o executor salva o estado para poder retomar. | `checkpoint` |
| **Interrupção** | Passo que pausa a chamada e pede uma resposta com campos tipados. No português estruturado é a instrução `solicitar`. | `Interrupt` |
| **Tentativa** | Uma execução de uma ação. Uma ação pode ter várias, cada uma com prazo. | `attempt` |
| **Coleta parcial** | Resultado de uma busca interrompida antes do fim. Fica marcado e tem ponto de retomada. | `parcial` |
| **Retomada** | Continuar a mesma execução do ponto salvo, depois de uma pausa ou de um reinício. | `resume` |
| **Condução** | O direito de fazer uma execução avançar. Só um comando conduz uma execução de cada vez. | `hold_run`, `driven_elsewhere` |
| **Transferência** | Entregar o caso e as evidências ao processo manual. Termina a execução com o estado `encaminhado_ao_manual`. | `transfer` |
| **Desfecho** | O estado final de uma chamada ou execução, entre os previstos pela AOP. | `outcome` |

## Intervenção e aprendizado

| Termo | Definição | No código |
| --- | --- | --- |
| **Intervenção** | Qualquer atuação humana registrada em uma execução. | `Intervention` |
| **Decisão do caso** | Resposta humana a uma interrupção prevista pela AOP. Vale só para aquele caso. | `decisao` |
| **Ajuste local** | Mudança que um operador autorizado faz em um passo pendente, com justificativa. Vale só para aquela chamada. | `ajuste_local` |
| **Revisão efetiva** | O texto e o blueprint realmente usados em um passo. É a versão publicada ou ela com um ajuste local. | `Revision` |
| **Alerta temporário** | Aviso de uma condição passageira, com origem e validade. Fica fora do MVP. | `alerta` |
| **Proposta de revisão** | Pedido de mudança em uma AOP, catálogo ou roteiro, ligado às evidências que o motivaram. | `Proposta` |
| **Curadoria** | Trabalho de registrar, organizar e avaliar propostas. A operação do departamento faz a primeira curadoria, e o arquiteto do departamento dono faz a final. | `curadoria` |
| **Alçada** | O que um papel pode decidir ou alterar em uma AOP. A própria AOP declara. | `alcada` |
| **Papel** | Operador ou especialista, arquiteto de AOP, Engenharia ou auditoria. Um usuário pode ter vários. Com a fase Departamentos, os papéis valem por departamento. | `papel` |
| **Usuário** | Uma pessoa cadastrada na estação, com nome de usuário, senha própria da ferramenta e um ou mais papéis. Nunca é apagado, só desativado. | `User`, `usuario` |
| **Papel ativo** | O papel, entre os do usuário, com que ele age num ato. Vai para a trilha com o usuário. | `papel` do `Actor` |
| **Sessão** | O período em que um usuário autenticado age, na linha de comando ou no painel. Termina com `sair` ou depois de 30 minutos sem uso. | `Session` |
| **Histórico de usuários** | O registro só de acréscimo das mudanças no cadastro: criação, papéis, senha redefinida, desativação. Nunca guarda a senha. | `user_history` |
| **Senha inicial** | A senha que Engenharia define ao criar ou redefinir um usuário. Ele a troca no primeiro acesso. | `trocar_senha` |
| **Painel** | A interface web local da estação, aberta pelo `aopkb painel` no navegador da própria máquina. | `panel` |

## Trilha e auditoria

| Termo | Definição | No código |
| --- | --- | --- |
| **Trilha** | Registro permanente, só de acréscimo, de tudo o que ocorreu em uma execução. | `trail` |
| **Evento** | Uma entrada da trilha. | `Event` |
| **Evidência** | Dado preservado que sustenta um resultado ou uma decisão: resposta de sistema, captura de tela, trecho de documento, justificativa. | `Evidencia` |
| **Observação** | O resultado gravado de um contato com o mundo: resposta de API, conteúdo de página, saída de modelo. | `observation` |
| **Backup da estação** | Arquivo com a trilha, as evidências, a base e os rascunhos da estação, com um manifesto que dá o hash de cada arquivo. Os segredos vão cifrados com uma frase-senha. | `backup` |
| **Restauração** | Pôr um backup no lugar de uma estação vazia, depois de conferir os hashes, as evidências, a base e o replay. | `restore` |
| **Cadeia de custódia** | Os backups e as restaurações por que a estação passou, registrados na trilha. O auditor vê se uma execução foi gravada em outra máquina. | `custody` |
| **Versão do código** | O pacote, o commit e os formatos do código que gravou uma execução, registrados no início dela. Diz com que código auditar uma execução de formato anterior. | `code` |
| **Estação arquivada** | Uma estação tirada de uso porque seus artefatos estão num formato anterior. Fica numa pasta própria, com o código que a lê marcado por uma tag Git. O `arquivo.yaml` da pasta guarda o commit desse código, que o `auditar` e o `replay` usam sozinhos. | `arquivo.yaml` |
| **Replay** | Reaplicar a lógica de uma execução sobre as observações gravadas, passo a passo, sem contatar o mundo. | `replay` |
