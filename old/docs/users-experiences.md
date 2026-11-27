# Usuários e experiências

Este documento descreve quem usa a plataforma, em cada departamento, as jornadas de cada um e as telas do painel web local que atendem essas jornadas. Ele também cobre a linha de comando com login.

Por que o produto existe e o que cada papel faz no negócio está em [vision.md](vision.md). As regras que o produto garante estão em [intent.md](intent.md), e os comandos em [specs/cli.md](specs/cli.md). Aqui fica só a experiência.

**Situação:** as seções 1 a 13 descrevem o painel e a linha de comando como foram entregues, numa estação de um departamento só. Foram aprovadas em 17/11/2026, com os pontos da seção 13 (D-85, D-86, D-87; fase U do [roadmap.md](roadmap.md)). A seção 2 descreve os usuários de todos os departamentos, e a seção 14 o que a fase Departamentos muda na experiência (D-102 a D-109).

## 1. Princípios da experiência

1. **Uma máquina, uma pessoa por vez.** O painel roda na própria estação, em `127.0.0.1`, e é aberto pelo comando `aopkb painel`, que sobe o servidor e abre o navegador. Não há acesso por outra máquina.
2. **Tudo o que a linha de comando faz, o painel faz.** As duas usam as mesmas rotinas, as mesmas regras de papel e alçada e a mesma trava de condução. Ficam só na linha de comando `demonstracao`, que monta uma estação noutra pasta, e `usuario recuperar`, que é para quando ninguém consegue entrar (D-86). Numa estação arquivada, as evidências também (D-94).
3. **Quem age é um usuário autenticado, com um papel ativo.** A trilha grava o usuário e o papel ativo de cada ato. Um ato fora do papel ou da alçada é recusado e fica na trilha, como hoje.
4. **A linha da AOP está sempre à vista.** Toda tela que cita um passo mostra a linha do português estruturado que o originou (INT-62).
5. **Horário do computador, com o fuso.** Toda tela mostra `17/11/2026 13:55 (UTC-03:00)` (INT-63).
6. **Nada é publicado sozinho.** Publicar uma AOP, publicar catálogos e decidir uma proposta pedem confirmação, com o que vai mudar (INT-17, INT-56).
7. **Cada tela tem estados previstos:** vazio, em andamento, aguardando, com erro e recusado. A seção 11 descreve cada um.
8. **Termos do glossário.** As telas usam os nomes de [glossario.md](glossario.md): execução, chamada, passo, interrupção, alçada, proposta, revisão efetiva.

## 2. Usuários

### 2.1 Usuários e papéis

Um **usuário** é uma pessoa cadastrada na estação, com nome de usuário e senha próprios da ferramenta. O cadastro não tem ligação com o usuário do sistema operacional nem com outro serviço. Cada usuário tem um ou mais **papéis**. Numa sessão, um deles é o **papel ativo**, escolhido num seletor.

| Papel | Quem é | O que faz no painel |
| --- | --- | --- |
| **Operador** | Quem conduz os casos do dia a dia. | Executa AOPs, acompanha, responde interrupções, age na janela do navegador, retoma, ajusta um passo pendente, abre e encaminha propostas, vê indicadores. |
| **Arquiteto** | O dono das AOPs de um domínio. | Cria e edita rascunhos, compila, testa, publica, faz a curadoria das propostas e mantém campos, guardrails e domínios. |
| **Engenharia** | Quem mantém integrações e a estação. | Administra usuários, mantém integrações, recursos, agentes e roteiros, testa integrações e agentes, guarda segredos, controla o gateway e o modo controlado. |
| **Auditoria** | Quem verifica o que foi feito. | Abre execuções, a trilha, as revisões efetivas e as evidências, e faz o replay. |

Qualquer papel pode auditar, porque os atos de auditoria só leem (`cli.md`, conferência de papel). O papel de auditoria existe para quem só audita.

Exemplos de acúmulo:

- Ana é operadora e arquiteta. Ela atende os casos com o papel de operador. Quando abre uma proposta e quer decidi-la, troca o papel ativo para arquiteto. A trilha mostra os dois atos com o papel de cada um.
- Bruno é de engenharia e auditoria.
- O primeiro usuário, criado no `aopkb iniciar`, tem o papel de engenharia. Ele cria os outros.

Com a fase Departamentos, os papéis passam a valer **por departamento** (D-103). A mesma pessoa pode ser operadora nas Operações e arquiteta no Comercial, e cada ato registra o usuário, o departamento ativo e o papel ativo. A seção 14 descreve como isso aparece no painel.

### 2.2 Quem trabalha em cada departamento

Os perfis abaixo são genéricos: cada empresa tem os seus nomes de cargo. O que importa é o que cada pessoa faz com a plataforma e o que espera dela. Os departamentos e os objetivos estão em [vision.md](vision.md), "Os departamentos".

| Departamento | Perfil | Papel na plataforma | O que espera |
| --- | --- | --- | --- |
| **Cadastro** | Analista de cadastro | Operador | Que a consulta e a conferência de uma empresa saiam prontas, com a evidência de cada fonte, e que só as dúvidas cheguem até ele. |
| | Coordenador de cadastro | Arquiteto | Manter as AOPs de cadastro que todo o resto da empresa usa, decidir o que compartilhar e cuidar para que mudanças não quebrem quem chama. |
| **Operações** | Analista de operações | Operador | Menos trabalho repetido em conferências, conciliações e lançamentos. Ver o que está parado à espera dele, venha de onde vier. |
| | Coordenador de operações | Arquiteto | Automatizar o meio dos processos e encaixá-los nas pontas que continuam manuais. Ver onde o tempo é gasto. |
| | Desenvolvedor de sistemas internos | Engenharia do departamento | Trazer o sistema próprio da empresa e as rotinas do Office para dentro da plataforma, com roteiros que não quebrem a cada tela nova. |
| **Comercial** | Vendedor, gerente de contas | Operador | Chegar à visita sabendo o cenário do cliente, o que ele precisa e o que oferecer, e sair dela com o próximo passo registrado, para atender mais clientes sem perder proximidade. |
| | Gestor comercial | Arquiteto | Transformar o jeito de preparar e acompanhar uma visita em procedimento, e ver o que funciona entre os vendedores. |
| | Analista de CRM | Engenharia do departamento | Trazer o CRM web, o e-mail e as planilhas do time para a plataforma. |
| **Marketing** | Analista de marketing | Operador | Gerar peças personalizadas em escala, revisar e aprovar o que vai para cada público. |
| | Coordenador de marketing | Arquiteto | Manter o processo do briefing ao texto e à peça, e as regras de marca como guardrails. |
| **Data Science e IA** | Cientista de dados | Operador e arquiteto | Rodar extrações, treinos e validações recorrentes sem acompanhá-los à mão, e transformar o seu jeito de trabalhar em procedimento. O primeiro é o ciclo de experimentos do autoresearch. |
| | Engenheiro de ML | Engenharia do departamento | Ligar a plataforma ao data lake e ao serviço de treino do provedor de nuvem, e acompanhar os trabalhos longos. |
| **RH** | Analista de RH | Operador | Admissões, conferências de documentos e atualizações de cadastro de colaboradores com menos erro, com os dados pessoais protegidos. |
| | Coordenador de RH | Arquiteto | Manter os procedimentos de RH e garantir que dado pessoal só vá aos modelos dentro do domínio da empresa. |

### 2.3 Quem cuida da plataforma

| Perfil | Papel | O que faz |
| --- | --- | --- |
| **Time de plataforma** | Engenharia da plataforma | Mantém a plataforma, o catálogo comum, os agentes e os modelos, e administra os usuários e os papéis de cada um em cada departamento (D-109). |
| **Auditoria interna, compliance** | Auditoria | Vê as execuções de todos os departamentos e as refaz pelo replay (D-107). |
| **Dono do conhecimento** | Arquiteto do departamento dono | Não é um papel novo: é o arquiteto do departamento dono de uma AOP, quando outro departamento a usa. As propostas sobre ela chegam a ele (D-105). |

Há ainda quem precisa responder a uma pergunta da plataforma sem usar a plataforma: uma pessoa de outro departamento, que recebe o pedido por formulário ou por e-mail. Como ela responde, e como a trilha a identifica, está em aberto ([plataforma.md](plataforma.md), "Pessoas e outros departamentos").

## 3. Estrutura do painel

### 3.1 Moldura comum

Toda tela, depois da entrada, tem a mesma moldura: a barra do topo e o menu do papel ativo.

```text
+------------------------------------------------------------------------------------------+
| procedural-kb  ·  estação ~/.aopkb        Papel: [ operador   v ]   ana  ·  Sair          |
|                                            17/11/2026 13:55 (UTC-03:00) · sessão até 14:25|
+------------------+-----------------------------------------------------------------------+
| Início           |                                                                       |
| Executar         |   (conteúdo da tela)                                                  |
| Execuções        |                                                                       |
| Propostas        |                                                                       |
| Indicadores      |                                                                       |
| ---------------- |                                                                       |
| Auditoria        |                                                                       |
| Estação          |                                                                       |
| Minha senha      |                                                                       |
+------------------+-----------------------------------------------------------------------+
```

- O seletor de papel mostra só os papéis do usuário. Trocar o papel recarrega a tela no menu do novo papel.
- "Sessão até 14:25" avança a cada uso. Faltando 2 minutos, um aviso pede um clique para continuar.
- Um aviso no topo aparece quando algo aguarda o papel ativo, em qualquer tela: "2 interrupções aguardam operador".

### 3.2 Menu por papel

| Item | Operador | Arquiteto | Engenharia | Auditoria |
| --- | --- | --- | --- | --- |
| Início | sim | sim | sim | sim |
| Executar, Execuções | sim | só ver | só ver | só ver |
| Propostas | abrir e encaminhar | curadoria e decisão | ver | ver |
| Indicadores | sim | sim | — | sim |
| AOPs e rascunhos | ver | sim | ver | ver |
| Catálogos | ver | campos, guardrails, domínios | integrações, recursos, agentes, roteiros | ver |
| Integrações e agentes (testar) | — | — | sim | — |
| Segredos | — | — | sim | — |
| Usuários | — | — | sim | — |
| Auditoria e replay | sim | sim | sim | sim |
| Estação: estado e conferência | sim | sim | sim | sim |
| Estação: backup e restauração | sim | — | sim | — |
| Estação: gateway e modo controlado | — | — | sim | — |
| Minha senha | sim | sim | sim | sim |

Uma tela fora do papel ativo não aparece no menu. Um endereço digitado direto mostra o estado recusado, com o papel que a tela pede.

### 3.3 Endereços

Cada objeto tem um endereço estável, para voltar a ele e para citar numa conversa: `/execucoes/E-0007`, `/execucoes/E-0007/chamadas/C-0003`, `/propostas/P-0004`, `/aops/cadastro.empresas/triagem/v2`, `/rascunhos/triagem.aop`, `/auditoria/E-0007/trilha`, `/replay/E-0007`.

## 4. Entrada, sessão e papel ativo

Vale para todos os usuários.

### J-00 · Primeiro uso da estação

- **Objetivo:** ter uma estação pronta e o primeiro usuário.
- **Passos:**
  1. A pessoa roda `aopkb painel` numa máquina sem estação.
  2. O painel abre na tela "Estação não iniciada", sem login, porque ainda não há usuários.
  3. Ela escolhe "Iniciar estação" ou "Restaurar de um backup".
  4. Em "Iniciar", informa o nome de usuário e a senha (duas vezes). A estação é criada como no `aopkb iniciar`, e esse usuário recebe o papel de engenharia.
  5. Em "Restaurar", informa o arquivo e a senha dos segredos. Os usuários vêm do backup.
  6. O painel vai para a tela de entrada.
- **Também na linha de comando:** `aopkb iniciar` pede o usuário e a senha. `aopkb estacao restaurar` traz os usuários do backup.

```text
+------------------------------------------------------------------+
|  Estação não iniciada em ~/.aopkb                                |
|                                                                  |
|  ( ) Iniciar uma estação nova                                    |
|      Usuário de engenharia: [__________]                         |
|      Senha:                 [__________]   Repita: [__________]  |
|                                                                  |
|  ( ) Restaurar de um backup                                      |
|      Arquivo: [/Volumes/backup/aopkb-backup-2026-11-17.tar.gz ]  |
|      Senha dos segredos: [__________]   [ ] sem os segredos      |
|                                                                  |
|                                              [ Continuar ]       |
+------------------------------------------------------------------+
```

Estados: com erro (a pasta não está vazia, o arquivo não confere, a senha dos segredos não abre). A restauração mostra o mesmo relatório de conferência do `estacao restaurar`.

### J-01 · Entrar

- **Objetivo:** abrir uma sessão.
- **Passos:** informar usuário e senha. Se o usuário tem um papel só, ele já é o ativo. Com vários, o seletor abre no último papel usado por ele.
- **Regras:** um usuário desativado não entra. A mensagem de erro não diz se o usuário existe: "usuário ou senha não conferem".

```text
+--------------------------------------------+
|  procedural-kb · estação ~/.aopkb          |
|                                            |
|  Usuário: [______________]                 |
|  Senha:   [______________]                 |
|                                            |
|                          [ Entrar ]        |
|                                            |
|  usuário ou senha não conferem             |   <- estado com erro
+--------------------------------------------+
```

### J-02 · Trocar o papel ativo

- **Passos:** escolher outro papel no seletor do topo.
- **Efeito:** o menu muda. Os atos seguintes vão para a trilha com o novo papel. A troca em si não é um ato da trilha, porque não altera nada.

### J-03 · Sessão encerrada

- **Quando:** depois de 30 minutos sem uso, ou com "Sair".
- **Efeito:** a próxima ação leva à tela de entrada. Depois de entrar, a pessoa volta ao endereço em que estava. Um formulário não enviado se perde, e a tela avisa isso.
- **Execuções em andamento continuam.** Uma execução não depende da sessão de quem a iniciou. Ela segue em segundo plano até concluir ou parar numa interrupção.

### J-04 · Trocar a própria senha

- **Passos:** "Minha senha": a senha atual e a nova, duas vezes.
- **Efeito:** grava no histórico de usuários quem trocou e quando, nunca a senha.

## 5. Operador

### J-O1 · Iniciar uma execução

- **Objetivo:** rodar uma AOP publicada sobre um caso.
- **Passos:**
  1. "Executar" lista as AOPs publicadas, com a versão mais recente e a descrição.
  2. A pessoa escolhe uma. O formulário de entradas é montado pelos campos declarados na AOP e pelos tipos do catálogo de campos: texto, data, CNPJ, número, lista, registro. Uma entrada de registro ou lista aceita JSON, ou um arquivo.
  3. Escolhe o modo, `controlado` ou `ao_vivo`, e se quer passo a passo.
  4. "Executar" inicia e leva à tela da execução.
- **Regras e cenários:** INT-27, INT-28, MVP-B1 a MVP-B3. A validação das entradas acontece antes de iniciar, com o erro ao lado do campo.

```text
+-- Executar ----------------------------------------------------------------------------+
| AOP:    [ cadastro.empresas/empresas_abertas_no_periodo   v ]  versão [ v1 (mais recente) v ]
|         Lista as empresas abertas no período de uma referência e analisa cada uma.     |
|                                                                                        |
| Entradas                                                                               |
|   cnpj_referencia (CNPJ)     [ 12.345.678/0001-90 ]                                    |
|   data (data)                [ 2026-11-16 ]                                            |
|                                                                                        |
| Modo:  (o) controlado   ( ) ao vivo          [ ] passo a passo                          |
|                                                                                        |
|                                                       [ Executar ]                     |
+----------------------------------------------------------------------------------------+
```

Estados: vazio ("nenhuma AOP publicada; peça ao arquiteto"), com erro (entrada inválida, com o campo e o motivo), recusado (papel ativo sem permissão de executar).

### J-O2 · Acompanhar uma execução

- **Objetivo:** saber onde a execução está, o que já produziu e o que aguarda.
- **Passos:** a tela da execução se atualiza sozinha enquanto a execução anda. Mostra:
  - o cabeçalho: AOP, versão, modo, quem iniciou, quando e o estado;
  - as chamadas em árvore, cada uma com o estado e o passo atual, com a linha da AOP. A chamada de um item de `para cada` roda o corpo do laço na AOP que o contém e diz qual item é e de que passo;
  - as pendências, cada uma com o botão do que fazer;
  - os resultados e, se houver, as coletas parciais com o ponto de retomada.
- **Regras e cenários:** INT-31, INT-34, INT-35, INT-58, INT-62; MVP-B5, MVP-C1 a MVP-C4, MVP-F6.

```text
+-- Execução E-0007 · cadastro.empresas/empresas_abertas_no_periodo.v1 · aguardando --------+
| Modo: ao vivo · Iniciada por: ana (operador) · 17/11/2026 13:40 (UTC-03:00) · 15 chamadas |
|                                                                                           |
| Chamadas                                                                                  |
|  C-0001 empresas_abertas_no_periodo.v1    em andamento   linha 18: para cada empresa ...   |
|   ├ C-0002 analisar_empresa.v1           concluida      perfil_basico                     |
|   ├ C-0003 analisar_empresa.v1           aguardando     linha 9: perguntar ao operador... |
|   │                                      resposta de operador · até 17/11 15:40 (UTC-03:00)
|   │                                      [ Responder ]                                    |
|   ├ C-0004 analisar_empresa.v1           aguardando     o navegador aguarda você          |
|   │                                      [ Abrir pendência ]                              |
|   └ ... 11 outras, 9 concluídas                                                           |
|                                                                                           |
| Resultados até agora: 9 empresas analisadas · parcial: nenhuma                            |
| [ Auditar ]  [ Abrir proposta ]                                                           |
+-------------------------------------------------------------------------------------------+
```

Estados: em andamento (a árvore anda, com um indicador discreto), aguardando, concluída (com as saídas e o desfecho), falhou (com o erro e a linha), conduzida por outro comando ("esta execução segue em outro comando; o que você fizer é gravado e ela continua de lá", como na linha de comando).

"Execuções" lista as execuções com filtros por estado, AOP e "aguardando o meu papel".

### J-O3 · Responder a uma interrupção

- **Objetivo:** dar ao executor o que ele não pode inferir.
- **Passos:**
  1. A pendência mostra a pergunta, os dados que a AOP mandou mostrar, a linha da AOP, quem pode responder (a alçada) e o prazo.
  2. A pessoa preenche os campos de retorno e, quando a AOP pede, a justificativa e as evidências.
  3. "Responder" confere a alçada, valida os campos e retoma a chamada.
- **Regras e cenários:** INT-45, INT-47, INT-35; MVP-F1, MVP-F2. Uma resposta pode conter qualquer texto, inclusive `:` (D-77).

```text
+-- E-0007 · C-0003 · analisar_empresa.v1 · aguardando resposta ---------------------------+
| linha 9: perguntar ao operador "Qual a rota para o CNAE 6911-7/01?"                      |
| Alçada: operador · prazo: até 17/11/2026 15:40 (UTC-03:00)                               |
|                                                                                          |
| Dados do caso                                                                            |
|   empresa.cnpj           12.345.678/0001-90                                              |
|   empresa.cnae           6911-7/01                                                       |
|                                                                                          |
| Resposta                                                                                 |
|   rota (enumeração)      [ perfil_basico            v ]                                  |
|   justificativa          [_____________________________________________]                 |
|                                                                                          |
|                         [ Responder e retomar ]                                          |
+------------------------------------------------------------------------------------------+
```

Estados: recusado ("a alçada desta interrupção é arquiteto; o seu papel ativo é operador" e, se o usuário tem o papel, um botão para trocar), expirado (o tratamento ao expirar já foi aplicado, e a tela diz qual).

### J-O4 · Agir na janela do navegador

- **Objetivo:** resolver o que o navegador automatizado não pode, como uma verificação de acesso.
- **Passos:**
  1. A pendência diz o motivo, o endereço e que a janela do Chrome está aberta à espera.
  2. A pessoa age na janela do Chrome, fora do painel.
  3. "Concluí na janela" libera a chamada. Sem escolher a chamada, libera todas as que aguardam a janela.
- **Regras e cenários:** INT-40, INT-41, INT-53; MVP-B6. O painel nunca mostra nem preenche credenciais.

```text
+-- E-0007 · C-0004 · o navegador aguarda você ---------------------------------------------+
| Motivo: verificação de acesso                                                             |
| Endereço: http://cnpjota.localhost:8790/entrar                                            |
| A janela do Chrome está aberta. Resolva nela e volte aqui.                                |
|                                                                                           |
| Outras chamadas que aguardam a mesma janela: C-0005, C-0006                               |
|                                [ Concluí na janela: liberar esta ]  [ Liberar todas ]     |
+-------------------------------------------------------------------------------------------+
```

### J-O5 · Retomar depois de uma pausa ou de um reinício

- **Objetivo:** continuar sem perder o que já foi feito.
- **Passos:** a execução aparece como aguardando retomada, com o motivo (tentativas esgotadas, reinício do aplicativo). "Tentar de novo" retoma o passo, ou todas as chamadas paradas da execução.
- **Regras e cenários:** INT-31, INT-33; MVP-D1 a MVP-D3, MVP-C3. O histórico de tentativas fica visível na própria pendência.

### J-O6 · Encaminhar ao processo manual e registrar o retorno

- **Objetivo:** tirar o caso do fluxo automático quando a AOP manda.
- **Passos:** a pendência mostra o pacote entregue ao manual e o protocolo. No retorno, a pessoa preenche os campos tipados de retorno, e a execução segue. Quando a AOP encerra no manual, a execução termina como `encaminhado_ao_manual`.
- **Regras e cenários:** INT-46; MVP-E1, MVP-E2.

### J-O7 · Ajustar um passo pendente

- **Objetivo:** corrigir só este caso, sem mudar a AOP.
- **Passos:**
  1. Na pendência, "Ajustar este passo" mostra o texto da AOP com a linha do passo destacada.
  2. A pessoa escreve a instrução nova e a justificativa.
  3. "Compilar e gravar o ajuste" compila e registra, e a chamada passa a usar a revisão ajustada. Em seguida, o painel mostra a diferença. Um ajuste que não compila é recusado com o motivo, e nada é gravado.
- **Regras e cenários:** INT-48, INT-49; MVP-F5. Só em passo pendente e dentro da alçada do passo. O ajuste só registra: retomar continua sendo um ato à parte.

```text
+-- Ajuste local · E-0007 · C-0003 · alçada: operador ---------------------------------------+
|   8 | escolher conforme rota                                                              |
| > 9 |   quando registro_profissional:                                                     |
|  10 |     chamar conferir_registro_profissional.v1 com conselho "CRMV-RS"                 |
|                                                                                           |
| Passo: [ linha 9 · alçada operador · Escreva o resultado em até três frases.        v ] |
| Nova instrução: [ Escreva o resultado em uma frase curta.                                ] |
| Justificativa:  [ O resumo desta empresa precisa caber em uma linha.                     ] |
|                                                   [ Compilar e gravar o ajuste ]          |
+-------------------------------------------------------------------------------------------+
```

Só a instrução de um passo marcado como ajustável aceita ajuste local (INT-48). Estados: com erro (o ajuste não compila), recusado (passo não pendente, ou fora da alçada).

### J-O8 · Abrir e encaminhar uma proposta

- **Objetivo:** transformar a solução de um caso em pedido de melhoria.
- **Passos:**
  1. Da execução, "Abrir proposta" escolhe a chamada. O formulário já vem preenchido pela última intervenção: o que aconteceu, a solução, a quem se aplica, o alvo e a mudança sugerida. Quando a chamada teve intervenções em mais de um passo, como um ajuste local e uma resposta, a tela oferece uma origem para cada passo (D-96).
  2. A pessoa revisa e grava. A proposta fica `aberta`, ligada à execução, à chamada e às evidências.
  3. Para um caso concluído no manual, a proposta é aberta da execução com os três textos escritos à mão.
  4. "Encaminhar" passa a proposta para `em_curadoria`, podendo agrupar outras parecidas.
- **Regras e cenários:** INT-51, INT-52, INT-53; MVP-F2.

### J-O9 · Executar passo a passo

- **Objetivo:** ver o que cada passo leu, fez e gravou, para demonstração e adoção.
- **Passos:** com "passo a passo", a execução para antes de cada passo. A tela mostra a linha, os valores lidos e o que o passo vai fazer. Os botões são os da navegação de D-78: "Próximo", "Resumir passos de API", "Até o navegador", "Até o fim".
- **Regras:** D-78, INT-62.

### J-O10 · Ver indicadores

- **Passos:** "Indicadores" mostra os números do piloto, por AOP, e permite baixar o relatório em Markdown.
- **Regras:** os mesmos de `aopkb indicadores`.

### Início do operador

```text
+-- Início · operador ----------------------------------------------------------------------+
| Aguardam você (operador)                                                                  |
|   E-0007 C-0003  resposta · até 17/11 15:40 (UTC-03:00) · Qual a rota para o CNAE ...     |
|   E-0007 C-0004  janela do navegador · verificação de acesso                              |
|                                                                                           |
| Em andamento                                                                              |
|   E-0008  triagem.v2 · iniciada 13:52 (UTC-03:00) · 3 de 5 chamadas                       |
|                                                                                           |
| Recentes                                                                                  |
|   E-0006  empresas_abertas_no_periodo.v1 · concluida · 16/11 18:10 (UTC-03:00)             |
|                                                         [ Executar uma AOP ]              |
+-------------------------------------------------------------------------------------------+
```

Estado vazio: "Nada aguarda você. [Executar uma AOP]".

## 6. Arquiteto

### J-A1 · Criar um rascunho por instruções

- **Objetivo:** sair de instruções em linguagem natural para um rascunho em português estruturado.
- **Passos:**
  1. "Novo rascunho": domínio, nome e as instruções, coladas ou de um arquivo.
  2. O assistente trabalha em segundo plano. Se precisar de esclarecimento, a tela mostra as perguntas, e a pessoa responde ali mesmo. Cada resposta reenvia ao assistente.
  3. O rascunho abre no editor (J-A2).
- **Regras e cenários:** INT-13; MVP-A1. O rascunho não é publicado.

### J-A2 · Editar e compilar

- **Objetivo:** chegar a um rascunho que compila.
- **Passos:**
  1. "Rascunhos" lista os arquivos de `rascunhos/`, com a versão de origem e se compila.
  2. O editor mostra o texto com o número de cada linha.
  3. "Compilar" mostra os erros ao lado das linhas, com motivo e sugestão, ou a assinatura (formas normais, extensões, nível de IA) e os limites calculados. Ao compilar, o texto é regravado na forma canônica.
  4. O erro `C302`, de cópia exata, oferece "Declarar distintos", com a justificativa.
- **Regras e cenários:** INT-14, INT-26; MVP-A2.

```text
+-- Rascunho · analisar_empresa.aop · origem: analisar_empresa.v1 --------------------------+
|  1 | aop cadastro.empresas/analisar_empresa versão 2                                       |
|  2 | descrição: Analisa uma empresa e escolhe a rota pelo CNAE.                           |
| .. | ...                                                                                  |
| 14 |   se empresa.cnea = "75.00-1-00":                                                    |
|    |   ^ C101 linha 14: o campo `empresa.cnea` não existe no catálogo.                    |
|    |     Você quis dizer `empresa.cnae`?                                                  |
| .. | ...                                                                                  |
|                                                                                           |
| [ Salvar ]  [ Compilar ]  [ Comparar com a v1 ]  [ Testar ]  [ Publicar ]                 |
|                                                                                           |
| Última compilação: 1 erro · 17/11/2026 13:58 (UTC-03:00)                                  |
+-------------------------------------------------------------------------------------------+
```

Depois de compilar sem erro, o rodapé mostra: "Compila · FNF-2 +O · IA 1 · limites: 400 passos, 30 chamadas de modelo".

### J-A3 · Comparar e testar

- **Comparar:** mostra a diferença para a versão publicada de origem, linha a linha.
- **Testar:** executa o candidato como execução de teste, de um de dois jeitos. Com um caso gravado: a pessoa escolhe uma chamada gravada desta AOP, da mais recente, com as propostas aprovadas que nasceram dela à vista, e o candidato recebe as entradas dela e roda no modo em que ela rodou. Um caso ao vivo consulta os sites e o modelo de novo. Ou com entradas novas: o formulário de entradas da AOP, como em J-O1, no modo controlado. O resultado abre na tela da execução, marcada como teste. Nada é publicado, e a execução de teste não vira caso nem entra nos indicadores (PL-03).

### J-A4 · Publicar

- **Objetivo:** tornar uma versão disponível para execução.
- **Passos:**
  1. "Publicar" compila de novo e abre a confirmação. Ela mostra a versão nova, a assinatura, a diferença para a anterior, as AOPs que dependem da anterior e as propostas aprovadas que podem ser ligadas.
  2. A pessoa liga a proposta, se houver, e escolhe se quer abrir rascunhos dos dependentes.
  3. "Publicar v2" faz o commit e mostra o commit e a versão.
- **Regras e cenários:** INT-11, INT-15, INT-17, INT-18, INT-55, INT-56; MVP-A3, MVP-F3.

```text
+-- Publicar cadastro.empresas/analisar_empresa.v2 -----------------------------------------+
| Assinatura: FNF-2 +O · IA 1          Versão anterior: v1 (commit 37ab167)                 |
| Diferença: 3 linhas mudadas  [ ver ]                                                      |
|                                                                                           |
| Dependem da v1:  empresas_abertas_no_periodo.v1                                            |
|   [x] abrir um rascunho de cada dependente, apontando para a v2                           |
|                                                                                           |
| Ligar à proposta aprovada: [ P-0013 · CNAE 6911-7/01 vai para perfil_basico  v ]          |
|                                                                                           |
| A versão publicada não muda depois. Mudar o comportamento exige outra versão.             |
|                                              [ Cancelar ]  [ Publicar v2 ]                |
+-------------------------------------------------------------------------------------------+
```

Estados: com erro (não compila, a versão já existe), recusado (papel ativo não é arquiteto).

### J-A5 · Abrir uma versão publicada

- **Passos:** "AOPs" lista AOPs e versões, com assinatura, commit e data. Cada versão mostra o português estruturado, o blueprint e os dependentes. "Abrir como rascunho" gera o texto em `rascunhos/`, e "Abrir nova versão" já traz o cabeçalho com a próxima versão.
- **Regras e cenários:** INT-16, INT-18; MVP-A4.

### J-A6 · Curadoria de propostas

- **Objetivo:** decidir se a solução de um caso vira regra.
- **Passos:**
  1. "Propostas" lista por estado: `aberta`, `em_curadoria`, `agrupada`, as decisões e `publicada`.
  2. A proposta mostra o ocorrido, a solução, a quem se aplica, a mudança sugerida, as origens (execução, chamada, evento) e as evidências, com link para a auditoria.
  3. "Decidir": `aprovada`, `mantida_individual` ou `rejeitada`, com justificativa.
  4. Uma proposta aprovada oferece "Abrir nova versão da AOP", que leva ao editor com a proposta à vista. Na publicação (J-A4), ela fica ligada à versão.
- **Regras e cenários:** INT-51 a INT-56; MVP-F2, MVP-F3.

```text
+-- P-0013 · em_curadoria · alvo: escolha · analisar_empresa.v1 passo 7 (linha 14) --------+
| Ocorrido:   CNAE 6911-7/01 sem rota.                                                      |
| Solução:    o operador escolheu perfil_basico.                                            |
| Aplica-se a: empresas com CNAE 6911-7/01.                                                 |
| Mudança sugerida: quando "6911-7/01": rota perfil_basico                                  |
| Origens: E-0007 C-0003 evento 412 · evidências 3f2a91c0d4e1  [ auditar ]                  |
| Autor: ana (operador), em 17/11/2026 14:02 (UTC-03:00)                                    |
|                                                                                           |
| Decisão: ( ) aprovada  ( ) mantida individual  ( ) rejeitada                              |
| Justificativa: [______________________________________________]                           |
|                                                      [ Registrar decisão ]                |
+-------------------------------------------------------------------------------------------+
```

### J-A7 · Manter campos, guardrails e domínios

- **Objetivo:** manter o vocabulário que as AOPs usam.
- **Passos:** "Catálogos" abre o arquivo do catálogo como texto YAML, com validação ao salvar. "Validar" confere todos os catálogos. "Publicar catálogos" mostra a diferença, pede a mensagem e as propostas ligadas, e faz o commit.
- **Regras:** INT-01, INT-02, INT-04 a INT-06. Cada papel publica só os catálogos que mantém.

## 7. Auditoria

O auditor trabalha sobre uma execução. Todas as telas desta seção só leem e funcionam sem o repositório `base/`.

### J-U1 · Encontrar uma execução

- **Passos:** "Auditoria" lista as execuções, com filtros por AOP, estado, período, quem iniciou e "com intervenção humana". Cada linha leva ao resumo.

### J-U2 · Ler o resumo

- **Mostra:** AOP, versão, estado e desfecho, modo, quem iniciou e quando, a versão do código que gravou a execução, as revisões efetivas com commit, as intervenções com usuário e papel, os limites declarados, o consumo e a cadeia de custódia. O consumo separa os caracteres trocados com o modelo, que são o custo, dos trocados com as outras integrações, como as páginas dos sites.
- **Regras e cenários:** INT-58, INT-59; D-79, D-82.

```text
+-- Auditoria · E-0007 · empresas_abertas_no_periodo.v1 · concluida · concluido -------------+
| Modo: ao vivo · Iniciada por: ana (operador) · 17/11/2026 13:40 (UTC-03:00) · 40 chamadas |
| Código: versão 0.1.0 · commit de3b583 · formatos blueprint 2, trilha 2                    |
|                                                                                           |
| [ Resumo ]  [ Trilha ]  [ Revisões ]  [ Evidências ]  [ Replay ]                          |
|                                                                                           |
| Revisões efetivas                                                                         |
|   empresas_abertas_no_periodo.v1 · publicada · commit 925f9b8 · 24 passos                  |
|   analisar_empresa.v1 · ajuste local · revisão 9c1e2b... · 6 passos   [ ver diferença ]   |
| Intervenções                                                                              |
|   resposta · C-0003 passo 7 (linha 9) · ana (operador) · 17/11 13:52 (UTC-03:00)          |
|   ajuste local · C-0003 · ana (operador) · justificativa: CNAE de perito ...              |
| Limites declarados: passos=400, chamadas_de_modelo=30                                     |
| Consumo: 61 tentativas, 14 chamadas de modelo, 44,2 s de máquina                          |
| Custódia: nenhuma restauração desde a gravação                                            |
+-------------------------------------------------------------------------------------------+
```

### J-U3 · Percorrer a trilha

- **Mostra:** os eventos em ordem, com horário, chamada, tipo, a linha da AOP e quem agiu. Filtro por chamada e por tipo. As ações de navegador mostram a camada, a ação, o alvo, o endereço e a captura de tela.
- **Regras e cenários:** INT-41, INT-57, INT-62; MVP-B4, MVP-B6.

### J-U4 · Ver as revisões efetivas

- **Mostra:** cada revisão usada, os passos que a usaram e, para um ajuste local, o texto, o blueprint, o autor, a alçada, a justificativa e a diferença para a revisão anterior.
- **Regras e cenários:** INT-49, INT-59; MVP-F5.

### J-U5 · Abrir uma evidência

- **Mostra:** texto e JSON formatados na tela. Imagens (capturas de tela) na própria tela. Outros tipos com o caminho do arquivo e o hash.

### J-U6 · Fazer o replay

- **Objetivo:** conferir que a lógica, com as entradas e respostas gravadas, chega ao mesmo resultado.
- **Passos:**
  1. "Replay" com "Só o resultado" mostra se confere e as divergências.
  2. "Passo a passo" mostra cada passo com a linha, os valores lidos e gravados, a decisão, as tentativas e as evidências, e se confere. A navegação é a de D-78: "Próximo", "Resumir passos de API", "Até o navegador", "Voltar ao detalhe".
- **Regras e cenários:** INT-60, INT-62; MVP-F4, MVP-F6. O replay não contata sistemas, sites nem modelos.

```text
+-- Replay · E-0007 · passo 37 de 156 ------------------------------------------------------+
| C-0003 · analisar_empresa · passo 7 · escolha · confere                                   |
| linha 9: escolher conforme rota                                                           |
|   leu:     rota = "registro_profissional"                                                 |
|   decisão: quando registro_profissional                                                   |
|   revisão: ajuste local 9c1e2b... (ana, operador)                                         |
|                                                                                           |
| [ Próximo ]  [ Resumir passos de API ]  [ Até o navegador ]  [ Até o fim ]                 |
+-------------------------------------------------------------------------------------------+
```

### J-U7 · Execução de formato anterior

- **Quando:** a execução foi gravada num formato que o código atual não lê.
- **Mostra:** o que a trilha permite e o botão "Auditar com o código da época". O painel prepara o código do commit que gravou a execução e mostra o resumo, as revisões e o replay feitos por ele (D-83, D-94). Numa estação arquivada, a tela "Estação arquivada" lista as execuções e audita cada uma do mesmo modo.

## 8. Engenharia

### J-E1 · Administrar usuários

- **Objetivo:** dar acesso às pessoas certas, com os papéis certos.
- **Passos:**
  1. "Usuários" lista os usuários, com papéis, situação (ativo ou desativado) e a última entrada.
  2. "Novo usuário": nome de usuário, nome para exibição, papéis e uma senha inicial. A pessoa troca a senha no primeiro acesso.
  3. Na ficha do usuário: dar e tirar papéis, redefinir a senha (a engenharia digita uma senha inicial nova, sem eco) e desativar ou reativar.
  4. Cada mudança vai para o histórico de usuários, com quem fez e quando.
- **Regras:** um usuário nunca é apagado, porque a trilha cita o nome dele: ele é desativado. A estação nunca fica sem um usuário ativo com o papel de engenharia. As senhas nunca aparecem, nem no histórico.

```text
+-- Usuários ------------------------------------------------------------------------------+
| Usuário   Nome            Papéis                     Situação     Última entrada          |
| eng       Engenharia      engenharia                 ativo        17/11 13:30 (UTC-03:00) |
| ana       Ana Souza       operador, arquiteto        ativo        17/11 13:38 (UTC-03:00) |
| bruno     Bruno Lima      engenharia, auditoria      ativo        16/11 18:02 (UTC-03:00) |
| carla     Carla Dias      operador                   desativado   10/11 09:15 (UTC-03:00) |
|                                                              [ Novo usuário ]             |
+-------------------------------------------------------------------------------------------+

+-- Usuário ana ----------------------------------------------------------------------------+
| Nome: Ana Souza                                                                           |
| Papéis: [x] operador  [x] arquiteto  [ ] engenharia  [ ] auditoria                        |
| [ Salvar papéis ]   [ Redefinir senha ]   [ Desativar ]                                   |
|                                                                                           |
| Histórico                                                                                 |
|   17/11 13:36 (UTC-03:00) · eng · papel arquiteto dado                                    |
|   15/11 10:02 (UTC-03:00) · eng · usuário criado com o papel operador                     |
+-------------------------------------------------------------------------------------------+
```

Estados: recusado ("a estação precisa de ao menos um usuário ativo de engenharia").

### J-E2 · Manter integrações, recursos, agentes e roteiros

- **Passos:** como em J-A7, nos catálogos que a engenharia mantém. Os roteiros de navegação abrem como texto YAML.
- **Regras:** INT-03, INT-06, INT-36 a INT-39, INT-52.

### J-E3 · Testar uma integração

- **Passos:** escolher a integração. O formulário é montado pelo contrato dela. Escolher o modo e, para o navegador, uma instrução. "Testar" mostra a observação: resultado, saídas e evidências. Nada vai para a trilha.

### J-E4 · Agentes

- **Passos:** "Agentes" mostra o agente de cada integração de modelo e quais estão instalados. "Testar agente" envia a pergunta fixa e mostra a resposta. Nada vai para a trilha.

### J-E5 · Segredos

- **Passos:** "Segredos" lista nome e conta. "Definir" pede a conta e a senha num campo sem eco.
- **Regras:** a senha nunca volta para a tela, para a trilha nem para o log.

### J-E6 · Gateway e modo controlado

- **Passos:** "Estação" mostra o gateway (no ar ou parado, porta), com "Iniciar" e "Parar". No modo controlado, a lista de interruptores de falha por recurso, com "ligar" e "desligar".

## 9. Tarefas da estação

### J-S1 · Ver o estado da estação

- **Para:** todos os papéis.
- **Mostra:** a pasta da estação, as AOPs publicadas, as execuções aguardando, as propostas abertas, o último backup e as restaurações.

### J-S2 · Conferir a estação

- **Para:** todos os papéis.
- **Passos:** "Conferir" roda as mesmas conferências de `estacao conferir`, uma linha por item, com "pronto" ou o que falta.

### J-S3 · Fazer backup

- **Para:** operador e engenharia.
- **Passos:** escolher a pasta de destino, fora da estação, e se leva os segredos (com a senha do pacote). "Fazer backup" mostra o arquivo gerado e o resumo do manifesto.
- **Regras:** recusa enquanto um comando conduz uma execução (D-79). O backup leva o cadastro de usuários.
- **Backup automático:** na mesma tela, a pessoa liga o backup automático com a pasta de destino e o intervalo em horas, muda ou desliga. A tela mostra quem ligou e a última tentativa. Uma falha aparece no alto de todas as telas (PL-07, D-99).

### J-S4 · Restaurar

- **Para:** operador e engenharia, numa máquina sem estação: é a tela de J-00. Numa estação em uso, a restauração não é oferecida, porque exige a pasta vazia.

## 10. Linha de comando com login

A linha de comando mantém todos os comandos e passa a pedir uma sessão.

| Comando | O que faz |
| --- | --- |
| `aopkb entrar` | Pede usuário e senha, sem eco, e abre a sessão da linha de comando. A senha também pode vir de `AOPKB_SENHA`, para testes e automação. |
| `aopkb sair` | Encerra a sessão. |
| `aopkb quem` | Mostra o usuário, os papéis e quando a sessão expira. |
| `aopkb usuario criar \| papeis \| redefinir-senha \| desativar \| reativar \| listar` | Administra usuários. Papel `engenharia`. |
| `aopkb senha` | Troca a própria senha. |

- A sessão encerra depois de 30 minutos sem comando.
- `--papel` escolhe entre os papéis do usuário. Um papel que ele não tem é recusado, com o código de saída `3`. Com um papel só, `--papel` é opcional.
- `--usuario` deixa de existir: o usuário vem da sessão.
- Sem sessão, um comando que altera algo sai com erro de uso e diz "entre com `aopkb entrar`". Os comandos que só leem também pedem sessão.

## 11. Estados comuns

| Estado | Quando | O que a tela mostra |
| --- | --- | --- |
| Vazio | Não há o que listar. | Uma frase do que falta e o botão do próximo passo, quando o papel ativo pode dá-lo. |
| Em andamento | Uma execução, um teste, um replay ou um backup roda. | O que está rodando, desde quando e o progresso. A tela se atualiza sozinha. |
| Aguardando | Algo depende de uma pessoa. | Quem precisa agir (o papel), até quando e o botão para agir. |
| Com erro | Uma entrada inválida ou uma falha. | O erro ao lado do campo, ou no topo, em português, com a linha da AOP quando houver. Nada fica pela metade. |
| Recusado | O papel ativo não pode, ou a alçada não confere. | O que foi recusado, o papel ou a alçada exigida e, se o usuário tem esse papel, o botão para trocar. O ato recusado vai para a trilha. |
| Sessão encerrada | 30 minutos sem uso. | A tela de entrada, com a volta ao endereço anterior. |
| Conduzida em outro lugar | Outro comando conduz a execução. | Que o ato foi gravado e que a execução segue no outro comando. O aviso some quando a execução termina. |
| Formato anterior | A execução foi gravada num formato que o código não lê. | O que a trilha permite e a auditoria com o código da época. |

## 12. Etapas de entrega

| Etapa | Entrega | Jornadas |
| --- | --- | --- |
| 1 | Usuários e sessão na linha de comando, primeiro usuário no `iniciar`, administração de usuários pela linha de comando. | J-00 (linha de comando), seção 10 |
| 2 | Painel: servidor local, entrada, sessão, papel ativo, moldura, Início, estado da estação. | J-00, J-01 a J-04, J-S1 |
| 3 | Painel do operador. | J-O1 a J-O10 |
| 4 | Painel da auditoria. | J-U1 a J-U7 |
| 5 | Painel do arquiteto. | J-A1 a J-A7 |
| 6 | Painel da engenharia e tarefas da estação. | J-E1 a J-E6, J-S2 a J-S4 |

Cada etapa fecha com os testes padrão, sem rede, e com a demonstração ([demonstracao.md](demonstracao.md)) refeita com login.

## 13. Pontos aprovados

As escolhas abaixo não estavam nas respostas de 17/11/2026 e foram aprovadas com o documento.

1. **Sessões separadas.** O painel e a linha de comando têm sessões próprias, com os mesmos usuários. Entrar num não entra no outro.
2. **Uma sessão do painel por vez.** Entrar no painel com outro usuário encerra a sessão anterior do painel.
3. **Estação sem usuários.** Sem estação, o painel oferece iniciar ou restaurar sem login, porque ainda não há quem autenticar. É o mesmo acesso que a linha de comando já dá a quem está na máquina.
4. **Senha.** No mínimo 8 caracteres. Sem bloqueio por tentativas no MVP, com uma espera de 1 segundo depois de cada erro.
5. **Senha inicial.** A engenharia define a senha inicial de um usuário novo ou redefinido, e o usuário a troca no primeiro acesso.
6. **Recuperação.** Se o único usuário de engenharia esquece a senha, `aopkb usuario recuperar`, rodado na máquina pelo dono da pasta da estação, redefine a senha e fica no histórico. Quem tem a pasta da estação já tem acesso a tudo dela.
7. **Catálogos como texto.** Os catálogos e os roteiros são editados como YAML, com validação, e não por formulários.
8. **Editor simples.** O editor de rascunhos é uma área de texto com números de linha e os erros ao lado, sem destaque de sintaxe.
9. **Leitura também pede sessão.** Os comandos e as telas que só leem também pedem login.
10. **Nome do arquivo de usuários.** `usuarios.sqlite`, na estação, fora da trilha, com o histórico só de acréscimo.

## 14. Departamentos no painel (fase Departamentos)

Esta seção descreve o que a fase Departamentos muda na experiência. As regras estão em [intent.md](intent.md), seção 12, e as decisões em [decisoes.md](decisoes.md) (D-102 a D-109). Até a fase terminar, valem as seções 1 a 13.

### 14.1 Departamento ativo

A moldura ganha o departamento ativo ao lado do papel ativo:

```text
+------------------------------------------------------------------------------------------------+
| procedural-kb   Departamento: [ Comercial      v ]  Papel: [ operador   v ]   ana  ·  Sair      |
|                                                   18/11/2026 13:55 (UTC-03:00) · sessão até 14:25|
+------------------+-----------------------------------------------------------------------------+
```

- O seletor de departamento mostra só os departamentos em que a pessoa tem algum papel. O seletor de papel mostra só os papéis dela naquele departamento.
- Trocar o departamento recarrega a tela: o menu, as pendências, as execuções e as AOPs passam a ser as do novo departamento.
- O aviso de pendências do topo conta o que aguarda o papel ativo no departamento ativo.
- A auditoria vê um item a mais no seletor, "Todos os departamentos".

### 14.2 Jornadas

#### J-D1 · Trocar o departamento ativo

- **Para:** quem tem papéis em mais de um departamento.
- **Passos:** escolher o departamento no seletor. O papel ativo passa ao primeiro papel da pessoa naquele departamento, se ela não tiver o mesmo papel lá.
- **Regras:** INT-69.

#### J-D2 · Executar uma AOP que chama outra, de outro departamento

- **Para:** operador.
- **Passos:** como J-O1. A tela da execução mostra, em cada chamada, o departamento dono da AOP chamada: "consultar_empresa.v3 · do Cadastro".
- **Regras:** a execução é do departamento da AOP inicial (INT-70).

#### J-D3 · Responder a uma pergunta de uma AOP emprestada

- **Para:** operador do departamento da execução.
- **Passos:** como J-O3. A pendência diz de que departamento é a AOP que pergunta. Quem responde é o operador do departamento da execução, que tem o contexto do caso.
- **Regras:** INT-72.

#### J-D4 · Propor uma mudança numa AOP de outro departamento

- **Para:** operador.
- **Passos:** como J-O8. Quando o passo é de uma AOP de outro departamento, a tela avisa: "Esta proposta vai à curadoria do Cadastro, dono desta AOP." Quem propôs acompanha a proposta e é avisado quando ela for decidida e quando uma versão nova for publicada.
- **Regras:** INT-73.

#### J-D5 · Curadoria de uma proposta vinda de outro departamento

- **Para:** arquiteto do departamento dono.
- **Passos:** como J-A6. A proposta mostra de que departamento veio, o caso e as evidências ligadas a ela. O arquiteto vê essas evidências, mas não o resto da execução do outro departamento.
- **Regras:** INT-73, INT-75.

#### J-D6 · Compartilhar uma AOP

- **Para:** arquiteto do departamento dono.
- **Passos:** marcar a AOP como compartilhada no cabeçalho, compilar e publicar. A confirmação de publicação mostra os departamentos que já chamam alguma versão dela. Deixar de compartilhar só vale para as versões seguintes: quem chama uma versão compartilhada continua chamando-a.
- **Regras:** INT-71, INT-74.

#### J-D7 · Usar uma AOP compartilhada de outro departamento

- **Para:** arquiteto.
- **Passos:** a lista de AOPs mostra três grupos: as do departamento, as compartilhadas pelos outros e quem chama as do departamento. O arquiteto escreve `chamar` com a versão escolhida, como hoje. O compilador recusa a chamada a uma AOP não compartilhada, com a linha e o motivo.
- **Regras:** INT-71.

#### J-D8 · Manter o catálogo e os segredos do departamento

- **Para:** arquiteto e engenharia do departamento.
- **Passos:** como J-A7 e J-E2, na pasta do departamento. O catálogo comum aparece para leitura, e só a engenharia da plataforma o publica. Os segredos do departamento só aparecem para a engenharia dele.
- **Regras:** INT-76, INT-77, INT-78.

#### J-D9 · Administrar papéis por departamento

- **Para:** engenharia da plataforma.
- **Passos:** como J-E1, com os papéis dados por departamento: "ana · Comercial: operador · Operações: arquiteto".
- **Regras:** INT-69, INT-78.

#### J-D10 · Auditar em todos os departamentos

- **Para:** auditoria.
- **Passos:** como J-U1, com o filtro de departamento e a opção "Todos os departamentos". Numa execução, as chamadas a AOPs de outros departamentos aparecem como as outras, com o departamento dono.
- **Regras:** INT-75.

#### J-D11 · Indicadores por departamento

- **Para:** operador e arquiteto.
- **Passos:** como J-O10, para o departamento ativo. Uma AOP compartilhada mostra também o uso dela por departamento que a chama.
- **Regras:** INT-79.

### 14.3 O que fica de fora da fase

- **Login corporativo:** os usuários continuam sendo da ferramenta ([plataforma.md](plataforma.md), "Identidade e acesso").
- **Quem responde sem usar a plataforma:** em aberto (pendência P-08 no roadmap).
- **Várias máquinas:** a fase roda numa máquina só, com todos os departamentos.

