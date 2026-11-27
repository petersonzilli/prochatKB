# Especificação · Painel web local

O painel é a interface web local da estação (D-85, D-87). As jornadas e as telas estão em [users-experiences.md](../users-experiences.md); aqui ficam o contrato técnico e o que cada etapa entregou. O código fica em `painel/`: o painel é uma interface, irmã da linha de comando, e usa os mesmos serviços da `station` (D-100). `nucleo` tem a sessão, o papel ativo, o formulário conferido e as páginas; `base`, `operador`, `auditoria`, `arquiteto` e `engenharia` têm as telas de cada etapa; `conducao`, a condução das execuções em segundo plano.

Regras atendidas: INT-27, INT-31, INT-33, INT-35, INT-40, INT-45 a INT-49, INT-51 a INT-53, INT-57 a INT-67.

## Como abre

| Comando | O que faz |
| --- | --- |
| `aopkb painel [--porta <porta>] [--sem-navegador]` | Sobe o servidor só em `127.0.0.1`, na porta 8795 por padrão, e abre o navegador da máquina. Não pede a sessão da linha de comando: o painel tem a própria entrada. Recusa se a porta já está em uso, dizendo que o painel pode estar aberto. Ctrl+C encerra. |

## Segurança

| Item | Como |
| --- | --- |
| Endereço | O servidor escuta só em `127.0.0.1`. |
| Cabeçalho `Host` | Só `127.0.0.1` ou `localhost`. Outro nome recebe `400`: uma página de fora que aponte um nome para `127.0.0.1` não é atendida. |
| Sessão | Cookie `aopkb_sessao`, `HttpOnly` e `SameSite=Strict`, com o token da sessão do canal `painel` do cadastro (D-86). O cadastro guarda só o hash do token. |
| Formulário forjado | Todo `POST` leva o campo `csrf`, igual ao cookie `aopkb_csrf` (`HttpOnly`, `SameSite=Strict`). Sem ele, o formulário é recusado e nada é gravado. |
| Cabeçalhos | `Content-Security-Policy` só com recursos do próprio painel, sem moldura de outro site (`frame-ancestors 'none'`), `X-Frame-Options: DENY`, `Referrer-Policy: no-referrer` e `Cache-Control: no-store`. |
| Endereço de volta | Depois da entrada, o painel só volta a um caminho dele: nunca a outro site nem a `//host`. |
| Senha | Nunca volta para a tela. O erro de entrada não diz se o usuário existe. Cada erro espera 1 segundo (D-86). |

Os formulários são `application/x-www-form-urlencoded`, lidos pelo próprio painel. A única dependência nova do painel é o `jinja2`.

## Sessão e papel ativo

- Entrar abre a sessão do canal `painel` e encerra a anterior desse canal: uma sessão do painel por vez (D-86). A sessão da linha de comando é outra.
- Cada página renova a sessão. Com 30 minutos sem uso, a próxima ação leva à entrada, que depois devolve a pessoa ao endereço em que estava. Um formulário enviado com a sessão encerrada não é gravado, e a entrada avisa isso.
- Faltando 2 minutos, um aviso no topo pede para continuar.
- Com a senha inicial, só a troca de senha e a saída funcionam até a troca.
- O papel ativo fica no cookie `aopkb_papel` e é conferido a cada requisição com os papéis do usuário. Um papel que ele não tem é recusado. Sem cookie válido, vale o primeiro papel do usuário. A troca de papel não vai para a trilha, porque não altera nada.
- Os atos gravam na trilha o usuário da sessão com o papel ativo, como na linha de comando.

## Situação da pasta

| Situação | O painel mostra |
| --- | --- |
| Sem estação | "Estação não iniciada": iniciar, criando o primeiro usuário de engenharia, ou restaurar de um backup. Sem entrada. |
| Estação sem `usuarios.sqlite` | "Estação sem usuários": criar o primeiro usuário de engenharia. O resto da estação fica como está. |
| Estação arquivada (`arquivo.yaml`) | As execuções dela, auditadas com o código da época, sem entrada: a estação só se audita (D-94). |
| Estação pronta | A entrada. |

A restauração pelo painel faz as mesmas conferências de `estacao restaurar` e pede um usuário do próprio backup, com o papel `operador` ou `engenharia`.

Cada requisição usa uma estação só, montada na primeira vez que a tela precisa dela e fechada no fim da requisição (A-02). As conduções e os trabalhos em segundo plano montam a própria, na thread deles, e a fecham ao terminar: o SQLite não divide uma conexão entre threads.

## Condução em segundo plano

Os atos que movem uma execução (executar, responder, retomar, assistir) viram uma condução (D-89): uma thread do painel, com a própria estação e o próprio laço, que chama a mesma rotina do executor que a linha de comando chama. A tela leva a pessoa para a execução assim que ela tem número, e a tela da execução se atualiza sozinha enquanto a condução anda.

- A trava de condução da trilha vale igual. Se outro comando conduz a execução, o ato fica gravado e a tela avisa que ela segue no outro comando.
- Um ato recusado (fora da alçada, valor fora do tipo) volta logo, com o motivo, e a recusa fica na trilha.
- As conduções ficam só na memória do painel. Se o painel for reiniciado no meio de uma condução, a execução fica como a trilha a deixou e continua com "Retomar a execução", como depois de um reinício pela linha de comando (INT-31).
- O navegador automatizado é solto ao fim de cada condução, como na linha de comando.

### Registro de operação

O `aopkb painel` liga o registro de operação em `aopkb.log`, na pasta da estação, com até três arquivos de 1 MB (A-10). Ele não é a trilha: guarda o que as tarefas em segundo plano fizeram e o que falhou nelas, para a engenharia entender uma falha que aconteceu sem ninguém olhando. Não entra no backup.

### Backup automático

Ligado em `backup_automatico.yaml`, na pasta da estação, o painel confere a cada 10 minutos se o último backup, manual ou automático, passou do intervalo, e então faz um, sem os segredos, numa tarefa do próprio painel (D-99). Com um comando conduzindo uma execução, a tentativa é adiada para a volta seguinte. O resultado da última tentativa fica em `backup_automatico.json`: feito, adiado ou falhou, com o arquivo e o motivo. Um backup que não confere, com replay divergente ou evidência com problema, conta como falha. Uma falha aparece no alto de todas as telas, para todos os papéis, até a próxima tentativa feita. Os dois arquivos são da máquina e não entram no backup.

### Passo a passo

Com "passo a passo", a condução para antes de cada passo mostrado em detalhe e espera o comando que a pessoa manda pela tela (D-78): o próximo passo, `resumir <tipo>`, `detalhar <tipo>`, `ate <linha|passo|tipo>`, `fim` e `sair`. Os botões cobrem os mais usados, e um campo aceita qualquer comando. A tela mostra o que cada passo fez, como a linha de comando. Só quem iniciou a condução manda os comandos.

## Campos tipados

Os formulários de entrada e de resposta são montados pelos campos da AOP e pelo catálogo de campos. Uma enumeração vira uma lista de opções. Um registro ou uma lista vira um texto longo, lido como YAML ou JSON. Texto, CNPJ, UF, data e duração ficam exatamente como foram escritos. A leitura é a mesma da linha de comando (`comum.read_value`, D-77). Um valor que não se lê volta ao lado do campo, sem iniciar nada.

## Auditoria

As telas da auditoria leem só a trilha e as evidências, sem o repositório `base/`, pela mesma leitura do `aopkb auditar` (`station/leitura.py`). Qualquer papel audita.

- **Evidências.** Uma imagem, como a captura de tela de uma ação de navegador, aparece na tela. Texto e JSON aparecem como texto, sem nunca serem abertos como página: o HTML capturado de um site é mostrado escapado. Outro formato mostra o caminho do arquivo e o hash. Só imagens saem por um endereço próprio, com `X-Content-Type-Options: nosniff` (D-90).
- **Replay.** O resultado vem primeiro: se todos os passos conferem, ou as divergências. A navegação de D-78 vira links: o próximo passo em detalhe, até o próximo de um tipo, até a linha ou o passo, até o fim, e quais tipos passam em uma linha. Os passos pulados aparecem em uma linha cada, com o resultado. O replay de uma execução fica guardado na memória do painel e é refeito quando a trilha dela cresce. Ele roda fora do laço do servidor e não contata nada (INT-60).
- **Formato anterior.** Uma execução gravada num formato que esta versão não lê abre na trilha e nas evidências. O resumo avisa e leva a "Auditar com o código da época": o painel prepara o código do commit que gravou a execução, como o `aopkb auditar` (D-83), e roda nele `auditar`, `auditar --revisoes` e `replay`, num processo filho, em segundo plano. A tela se atualiza até terminar e mostra o texto de cada comando. O resultado fica na memória do painel, porque a trilha de uma execução assim não cresce (D-94).
- **Estação arquivada.** O painel aberto numa estação arquivada não tem entrada, porque ela não tem cadastro de usuários e só se audita. A tela "Estação arquivada" lista as execuções pelo `execucao listar` do código de `arquivo.yaml`, e cada execução mostra o resumo, a trilha, as revisões e o replay com esse código. As evidências abrem pela linha de comando (D-94).

## Autoria e catálogos

As telas do arquiteto chamam as rotinas de `aopkb aop` e `aopkb catalogo` (`studio`, `registry`, `learning`). Todos os papéis veem AOPs, rascunhos e catálogos; só o arquiteto edita, compila, testa, publica, decide propostas e salva os catálogos que mantém (users-experiences 3.2).

- **Rascunhos.** Só arquivos `<nome>.aop` de `rascunhos/`, com nome em minúsculas: o endereço não alcança outro arquivo. A lista diz se cada rascunho compila sem regravá-lo: a conferência roda numa cópia. Compilar regrava o texto na forma canônica, e o editor mostra cada erro sob a linha dele. O resultado da última compilação fica na memória do painel. O erro `C302` oferece declarar os trechos distintos, com a justificativa.
- **Rascunho por instruções.** O assistente roda em segundo plano, com a própria estação, porque o modelo real pode levar minutos. A tela se atualiza até ele terminar. Se ele perguntar, as respostas reenviam as instruções de antes. O trabalho fica na memória do painel (D-91).
- **Testar.** O candidato roda pela condução em segundo plano, como execução de teste no modo controlado, e a tela da execução o acompanha. O executor do candidato também recebe o observador da condução, o que permite o passo a passo.
- **Publicar.** A confirmação compila de novo e mostra a assinatura, a versão anterior com o commit, o resumo e a diferença, quem depende da anterior e as propostas aprovadas. Uma proposta aprovada abre a nova versão da AOP com a proposta à vista e já marcada na publicação. A publicação é a mesma de `aop publicar`.
- **Catálogos.** O arquivo abre como YAML. Salvar confere o texto numa cópia da pasta de catálogos: o YAML precisa ler, e os catálogos, continuar consistentes. Senão nada é gravado, e o texto volta com os problemas. A publicação é a mesma de `catalogo publicar` (`estacao.publish_catalogs`), com a diferença, a mensagem e as propostas ligadas. Cada papel edita e publica só os catálogos que mantém. A engenharia edita também os roteiros, em `catalogos/roteiros/` (J-E2).

## Engenharia e estação

As telas da engenharia chamam as rotinas de `aopkb usuario`, `integracao testar`, `agente`, `segredo`, `gateway` e `controlado` (`users`, `estacao.test_integration`, `estacao.test_agent`, `browser.Secrets`, `gateway.server`). Usuários, integrações, agentes, segredos, gateway e interruptores de falha são só da engenharia. Conferir a estação é de todos os papéis, e o backup, do operador e da engenharia (users-experiences 3.2).

- **Usuários.** Criar, dar e tirar papéis, redefinir a senha, desativar e reativar. A senha inicial é digitada pela engenharia, num campo sem eco, como na linha de comando, e nunca volta para a tela. Uma recusa do cadastro, como deixar a estação sem um usuário ativo de engenharia, mostra o estado recusado com o motivo.
- **Testes de integração e de agente.** Rodam fora do laço do servidor, e a tela espera o resultado, porque o teste de agente leva até 2 minutos e o de navegador, até 5 (D-92). Nada vai para a trilha. O formulário de uma integração vem do contrato dela, lido como em D-77.
- **Segredos.** A lista mostra nome e conta. A senha entra num campo sem eco e só vai para `segredos.yaml`.
- **Estação.** Para a engenharia, a tela da estação mostra também o gateway, com iniciar e parar, e os interruptores de falha do modo controlado, por recurso do catálogo. "Conferir" roda as conferências de `estacao conferir`. "Fazer backup" pede a pasta de destino e, se a estação tem segredos, a frase-senha duas vezes. O backup roda fora do laço do servidor, e a recusa de D-79 aparece na tela. A restauração continua só na tela de primeiro uso (U-2), porque exige a pasta vazia.

## Telas por etapa

| Etapa | Telas | Endereços |
| --- | --- | --- |
| U-2 | Entrada, moldura com seletor de papel, Início, estado da estação, minha senha, primeiro uso, recusado, erro. | `/entrar`, `/sair`, `/papel`, `/`, `/estacao`, `/senha`, `/estacao-nova` |
| U-3 | Executar, execuções, execução (com o passo a passo), pendência (responder, liberar a janela, tentar de novo), ajuste local, propostas (abrir, ver, encaminhar), indicadores e o relatório em Markdown. | `/executar`, `/execucoes`, `/execucoes/<execução>`, `/execucoes/<execução>/retomar`, `/execucoes/<execução>/chamadas/<chamada>` com `/responder`, `/assistir`, `/retomar` e `/ajustar`, `/conducoes/<condução>`, `/propostas`, `/propostas/nova`, `/propostas/<proposta>` com `/encaminhar`, `/indicadores`, `/indicadores/relatorio.md` |
| U-4 | Auditoria: encontrar execuções, resumo, trilha com filtros, revisões efetivas com a diferença do ajuste local, evidências, replay com navegação. | `/auditoria`, `/auditoria/<execução>` com `/trilha`, `/revisoes`, `/evidencias`, `/evidencias/<hash>`, `/evidencias/<hash>/conteudo` e `/replay` |
| U-5 | Arquiteto: AOPs e versões, abrir como rascunho ou nova versão, rascunhos, rascunho por instruções, editor com compilação, comparar, testar, publicar, decidir proposta, catálogos (ver, editar, validar, publicar). | `/aops`, `/aops/<domínio>/<nome>`, `/aops/<domínio>/<nome>/v<versão>`, `/aops/abrir`, `/rascunhos`, `/rascunhos/novo`, `/rascunhos/novo/<trabalho>` com `/responder`, `/rascunhos/<arquivo>` com `/salvar`, `/distinto`, `/comparar`, `/testar` e `/publicar`, `/propostas/<proposta>/decidir`, `/catalogos`, `/catalogos/<arquivo>`, `/catalogos/publicar` |
| U-6 | Engenharia e estação: usuários (lista, novo, ficha com papéis, senha e situação), catálogos da engenharia, testar integração, agentes e teste de agente, segredos, gateway e interruptores de falha na tela da estação, conferir, backup. | `/usuarios`, `/usuarios/novo`, `/usuarios/<usuário>` com `/papeis`, `/senha`, `/desativar` e `/reativar`, `/integracoes`, `/integracoes/<integração>`, `/agentes`, `/agentes/<agente>/testar`, `/segredos`, `/estacao/gateway/iniciar`, `/estacao/gateway/parar`, `/estacao/controlado/falha`, `/estacao/conferir`, `/estacao/backup` |
| Depois da U-6 | Auditoria com o código da época: execução de formato anterior e estação arquivada (D-94). | `/auditoria/<execução>/codigo-da-epoca`, `/arquivada`, `/arquivada/<execução>` |

O menu mostra só as telas já entregues e só para os papéis que podem usá-las. O Início lista o que aguarda o papel ativo, as execuções em andamento, as recentes e um resumo da estação, com links para as pendências.

O ajuste local é um ato só: a pessoa escolhe o passo ajustável, escreve a instrução e a justificativa, e o painel compila e grava, ou recusa com o motivo. A diferença aparece em seguida. A decisão de uma proposta é do arquiteto, na tela da proposta.

## Testes

Os testes do painel usam o cliente de teste do Starlette, sem rede e sem navegador: `tests/unit/cli/test_painel.py` (U-2) e `tests/unit/cli/test_painel_operador.py` (U-3), `tests/unit/cli/test_painel_auditoria.py` (U-4 e o código da época), `tests/unit/cli/test_painel_arquiteto.py` (U-5) e `tests/unit/cli/test_painel_engenharia.py` (U-6). O apoio `tests/support/painel.py` abre o painel com a sessão de teste.
