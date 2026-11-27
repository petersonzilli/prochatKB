# Especificação · Linha de comando

A linha de comando é a interface do MVP. O módulo é `cli`. Ele monta as dependências, confere o papel de quem age e formata a saída. Não contém regra de negócio.

Regras atendidas: INT-17, INT-45 a INT-48, INT-59, INT-60, INT-62 a INT-67.

## Convenções

- O comando é `aopkb`.
- Os nomes de comandos e de opções são em português, sem acentos.
- Quem age é o usuário da sessão aberta com `aopkb entrar` (D-85, D-86). Todo comando pede sessão, mesmo os que só leem, salvo `iniciar`, `entrar`, `sair`, `painel`, `estacao restaurar` e `usuario recuperar`. Sem sessão, o comando sai com `1` e diz para entrar.
- `--papel` escolhe o papel ativo do ato, entre os papéis do usuário: `operador`, `arquiteto`, `engenharia` ou `auditoria`. Com um papel só, ele é o ativo e `--papel` é opcional. Um papel que o usuário não tem é recusado com `3` (INT-65). Todo ato fica na trilha com o usuário e o papel ativo.
- As senhas são pedidas sem eco. Para testes e automação, vêm de `AOPKB_SENHA` (a atual) e `AOPKB_SENHA_NOVA` (a nova, ou a inicial). Nenhuma senha aparece na saída (INT-67).
- `--json` troca a saída legível por JSON, para testes e automação.
- Em `--entrada campo=valor` e `--campo nome=valor`, o valor é lido pelo tipo do campo no catálogo, ou pelo contrato da integração em `integracao testar` (D-77). Texto, CNPJ, UF, data, duração e valor de enumeração ficam exatamente como foram escritos, com `:`, `{` ou qualquer outro caractere. Número, lógico, registro e lista são lidos como YAML: `3`, `verdadeiro`, `{cnpj: ...}`, `[1, 2]`. Um campo sem tipo conhecido também é lido como YAML. `campo=@arquivo` lê o valor de um arquivo.
- Código de saída: `0` sucesso, `1` erro de uso, `2` erro de compilação, `3` ato recusado por papel ou alçada, `4` execução aguardando, `5` execução falhou.
- Toda saída que cita um passo mostra a linha da AOP em português estruturado (INT-62).
- Os horários saem no fuso do computador, com o fuso indicado: `17/11/2026 13:55 (UTC-03:00)` no texto e ISO 8601 com o deslocamento no JSON, como `2026-11-17T13:55:02-03:00` (INT-63, D-84).

## Instalação da estação

| Comando | O que faz |
| --- | --- |
| `aopkb iniciar [--primeiro-usuario <usuário>]` | Cria `~/.aopkb`, inicia o repositório `base/`, copia os catálogos de `seed/catalogos/` e faz o primeiro commit. Copia os rascunhos de `seed/rascunhos/` para `rascunhos/` e o conjunto controlado para `controlado/`. Se a estação ainda não tem usuários, cria o primeiro, com o papel `engenharia`, e pede a senha dele. Não publica nenhuma AOP. Numa estação que já existe, mantém o que há. |
| `aopkb demonstracao <pasta> [--primeiro-usuario <usuário>] [--copiar-segredos]` | Cria uma estação limpa em uma pasta nova ou vazia, com um primeiro usuário que tem os quatro papéis, e publica as AOPs iniciais com ele, como arquiteto, na ordem das chamadas. Não toca a estação em uso. `--copiar-segredos` copia o arquivo de segredos da estação em uso, sem mostrá-lo, para a parte ao vivo (D-74), e pede uma sessão de `engenharia` na estação em uso. |
| `aopkb painel [--porta <porta>] [--sem-navegador]` | Abre o painel web local, só em `127.0.0.1`, no navegador da máquina. O painel tem a própria entrada ([painel.md](painel.md)). |
| `aopkb estado` | Mostra a pasta da estação, as AOPs publicadas, as execuções aguardando, as propostas abertas, o último backup e as restaurações. |
| `aopkb gateway iniciar` / `parar` / `estado` | Controla o serviço do gateway. |

## Usuários e sessão

Os usuários e as sessões ficam em `usuarios.sqlite`, na estação (D-86). A sessão da linha de comando fica em `sessao.json`, legível só pelo usuário do sistema, e termina com 30 minutos sem comando (INT-67).

| Comando | O que faz |
| --- | --- |
| `aopkb entrar [<usuário>]` | Pede o usuário, se faltar, e a senha, e abre a sessão. Encerra a sessão anterior da linha de comando. Com a senha inicial, pede a nova antes de abrir. |
| `aopkb sair` | Encerra a sessão. |
| `aopkb quem` | Mostra o usuário, os papéis e quando a sessão expira. |
| `aopkb senha` | Troca a própria senha. |
| `aopkb usuario listar` / `ver <usuário>` | Lista os usuários, ou mostra um com o histórico das mudanças. Nunca a senha. |
| `aopkb usuario criar <usuário> --com-papel <papel> ... [--nome "<nome>"]` | Cria um usuário com uma senha inicial, que ele troca no primeiro acesso. Papel `engenharia`. |
| `aopkb usuario papeis <usuário> --com-papel <papel> ...` | Define os papéis do usuário: os informados, e só eles. Papel `engenharia`. |
| `aopkb usuario redefinir-senha <usuário>` | Define uma senha inicial nova e encerra as sessões dele. Papel `engenharia`. |
| `aopkb usuario desativar <usuário>` / `reativar <usuário>` | Desativa, encerrando as sessões, ou reativa. Ninguém é apagado. Papel `engenharia`. |
| `aopkb usuario recuperar <usuário>` | Sem sessão: define uma senha inicial nova quando ninguém de engenharia consegue entrar. Só o dono da pasta da estação no sistema roda. |

A estação sempre tem um usuário ativo de engenharia: o cadastro recusa desativá-lo ou tirar dele o papel (INT-66). Cada mudança vai para o histórico, com quem fez e quando.

Uma estação anterior ao cadastro de usuários, com trilha ou base mas sem `usuarios.sqlite`, pede o `iniciar`, que cria o primeiro usuário e mantém o resto. Uma estação arquivada, com `arquivo.yaml`, é auditada sem sessão, pelo código da época (D-83).

## Backup e restauração

Para trocar a estação de máquina e para a continuidade (D-79). Os comandos aceitam o papel `operador` ou `engenharia`.

| Comando | O que faz |
| --- | --- |
| `aopkb estacao backup --destino <pasta> [--sem-segredos]` | Grava `aopkb-backup-<data>-<hora>.tar.gz` na pasta, fora da estação. Recusa enquanto um comando conduz uma execução. Os segredos vão cifrados com uma frase-senha, pedida duas vezes sem eco ou lida de `AOPKB_FRASE_SENHA`. Grava o ato na cadeia de custódia. |
| `aopkb estacao backup-automatico [--destino <pasta> --intervalo-horas <n> \| --desligar]` | Liga, muda ou desliga o backup automático, que o painel faz enquanto está aberto, sem os segredos. Sem opções, mostra como está e a última tentativa: feito, adiado ou falhou. Ligar e desligar são do operador e da engenharia (PL-07, D-99). |
| `aopkb estacao restaurar <arquivo> [--sem-segredos]` | Restaura em `AOPKB_HOME`, que precisa estar vazia ou não existir. Não pede sessão: quem restaura entra com um usuário do próprio backup, de `operador` ou `engenharia`, depois das conferências e antes de a pasta tomar o lugar da estação. O usuário vem de `AOPKB_USUARIO` ou é pedido. Mostra as execuções que aguardam algo. |
| `aopkb estacao conferir` | Confere se a máquina tem o que a estação precisa: trilha e evidências, base, catálogos, os agentes do catálogo, o Chrome, os segredos que os recursos citam e os recursos ao vivo da própria máquina (endereço `localhost`). Nunca contata site de fora. Sai com `1` se algo falta. |

O pacote tem:

| Leva | Fica fora |
| --- | --- |
| `trilha.sqlite`, copiada pela API de backup do SQLite: execuções, revisões, evidências registradas, propostas, índice do registro e custódia. `usuarios.sqlite`, da mesma forma, sem as sessões. | O perfil do Chrome (`perfis/`): os cookies são cifrados pelo Keychain da máquina. O operador entra de novo nos sites. |
| `evidencias/`. | Os logins dos agentes (Devin, Claude Code, Codex, Pi), que são de cada máquina. |
| `base/` inteira, com o `.git` e os catálogos editados e ainda não publicados. | `cache/`, `conducao/`, `controlado/` (vem da semente), `sessao.json`, o estado do gateway e os arquivos soltos na pasta. |
| `rascunhos/`. | O CNPJota, que tem `cnpjota backup` ([cnpjota.md](cnpjota.md)). |
| `segredos.cifrados`, se houver segredos e não for `--sem-segredos`. | |
| `manifesto.json`: formato do pacote, versão do `aopkb`, esquema da trilha, data, máquina, quem fez, commit da base, contagens, o hash de cada arquivo e o resultado do replay de cada execução. | |

A restauração confere, numa pasta ao lado, antes de pôr a estação no lugar:

1. O formato do pacote e o esquema da trilha são os desta versão: o formato 2 leva o cadastro de usuários (D-86). Sem retrocompatibilidade: um pacote de outro formato é recusado, com o que fazer.
2. Cada arquivo tem o hash do manifesto, sem arquivo a mais nem a menos.
3. Os segredos abrem com a frase-senha. Uma frase errada recusa a restauração inteira.
4. O `git fsck` da base passa, e cada evidência registrada existe e tem o hash do nome.
5. O replay de cada execução que conferia no backup ainda confere.
6. Quem restaura entra com um usuário do backup, com o papel `operador` ou `engenharia`.

Se algo falha, nada fica na pasta da estação. Se tudo passa, a pasta toma o lugar da estação, o conjunto controlado vem da semente, e a restauração entra na cadeia de custódia. `auditar` mostra a custódia de cada execução gravada antes da restauração, e `estado` mostra o último backup e as restaurações.

Uma execução que aguardava a janela do navegador volta aguardando. Como a janela não vem junto, o operador age de novo nela antes de `assistir`.

## Arquiteto

| Comando | O que faz |
| --- | --- |
| `aopkb aop rascunhar --instrucoes <arquivo> --dominio <domínio> --nome <nome> [--resposta "<texto>" ...] [--modo ...]` | Cria um rascunho a partir de instruções em linguagem natural. Se o assistente tem perguntas, mostra-as e sai com o código `4`; cada `--resposta` responde uma, na ordem. Sai com `2` se o rascunho gravado não compila. |
| `aopkb aop abrir <aop>.v<N> [--nova-versao]` | Gera o português estruturado de uma versão publicada em `rascunhos/`. Com `--nova-versao`, o cabeçalho já vem com a próxima versão. |
| `aopkb aop compilar <rascunho>` | Compila. Mostra erros com linha e sugestão, ou a assinatura e os limites calculados. Regrava o rascunho na forma canônica. |
| `aopkb aop comparar <rascunho>` | Mostra a diferença para a versão publicada de origem. |
| `aopkb aop testar <rascunho> --entrada campo=valor` | Executa o candidato no modo controlado, como execução de teste. |
| `aopkb aop testar <rascunho> --caso <execução>/<chamada>` | Executa o candidato com as entradas de uma chamada gravada da mesma AOP, no modo em que ela rodou, como execução de teste. Um caso ao vivo consulta os sites e o modelo de novo. Não aceita `--entrada` junto (PL-03). |
| `aopkb aop publicar <rascunho> [--proposta <id>] [--abrir-dependentes]` | Publica. Lista os dependentes da versão anterior. `--proposta` liga a versão a uma proposta aprovada. `--abrir-dependentes` abre um rascunho de quem chama diretamente a versão anterior, com a chamada atualizada, sem publicar. |
| `aopkb aop distinto <código do trecho> --justificativa "<texto>"` | Declara distintos os trechos apontados como cópia exata. O código vem na mensagem do erro `C302`. |
| `aopkb aop listar` | Lista AOPs e versões, com assinatura e commit. |
| `aopkb aop ver <aop>.v<N> [--blueprint]` | Mostra o português estruturado ou o blueprint. |
| `aopkb aop dependentes <aop>.v<N>` | Lista quem chama a versão, direta e indiretamente. |
| `aopkb proposta decidir <id> --decisao aprovada\|mantida_individual\|rejeitada --justificativa "<texto>"` | Registra a decisão do arquiteto. |

## Operador

| Comando | O que faz |
| --- | --- |
| `aopkb executar <aop>[.v<N>] --entrada campo=valor [--modo ao_vivo\|controlado] [--passo-a-passo]` | Inicia uma execução da versão publicada mais recente, ou da indicada. Roda até concluir ou aguardar. |
| `aopkb execucao listar [--aguardando]` | Lista execuções. |
| `aopkb execucao ver <execução>` | Mostra o estado, a versão em uso, as chamadas, o passo atual de cada uma com a linha da AOP, os resultados e as pendências. |
| `aopkb execucao pendencias <execução>` | Lista o que aguarda, de quem e até quando. |
| `aopkb responder <execução> <chamada> --campo nome=valor ...` | Responde a uma interrupção. Confere a alçada, valida os campos e retoma. |
| `aopkb retomar <execução> [<chamada>]` | Tenta de novo um passo pausado, ou continua uma execução depois de um reinício. |

Quando outro comando já conduz a execução, `responder`, `retomar` e `assistir` gravam o ato, não repetem nenhuma ação e informam que a execução segue no outro comando.

| Comando | O que faz |
| --- | --- |
| `aopkb assistir <execução> [<chamada>] --concluido` | Informa que o operador terminou de agir na janela do navegador. Sem a chamada, libera todas as que aguardam a janela: uma verificação resolvida na janela costuma valer para várias chamadas de uma vez. |
| `aopkb ajustar <execução> <chamada> --linha <N> --instrucao "<texto>" --justificativa "<texto>"` | Faz um ajuste local em um passo pendente. Só registra: não conduz a execução. |
| `aopkb proposta abrir --execucao <execução> --chamada <chamada> [--passo <id>]` | Abre uma proposta a partir da última intervenção da chamada. `--ocorrido`, `--solucao`, `--aplica-se-a` e `--alvo` trocam o texto e o alvo iniciais. `--mudanca` troca a mudança sugerida inicial por um texto. |
| `aopkb proposta abrir --execucao <execução> --manual --ocorrido ... --solucao ... --aplica-se-a ...` | Abre uma proposta a partir de um caso concluído manualmente. Os três textos são obrigatórios. |
| `aopkb proposta listar [--estado <estado>]` | Lista propostas. |
| `aopkb proposta ver <id>` | Mostra a proposta, com origens e evidências. |
| `aopkb proposta encaminhar <id> [--agrupar <id> ...]` | Passa a proposta a `em_curadoria`. |
| `aopkb indicadores [--aop <aop>] [--relatorio <arquivo.md>]` | Mostra os indicadores do piloto. Com `--relatorio`, grava o relatório em Markdown. |

## Engenharia

`catalogo publicar` também serve ao arquiteto, para campos, guardrails e domínios.

| Comando | O que faz |
| --- | --- |
| `aopkb catalogo validar` | Confere a consistência dos catálogos e dos roteiros. |
| `aopkb catalogo publicar --mensagem "<texto>" [--proposta <id> ...]` | Valida e faz o commit das mudanças de catálogo no repositório `base/`. Cada papel publica só os catálogos que mantém. `--proposta` liga uma proposta aprovada, como a revisão de um roteiro, aos arquivos e ao commit. |
| `aopkb integracao testar <integração> --entrada campo=valor [--modo ...] [--instrucao "<texto>"]` | Aciona uma integração fora de uma execução e mostra a observação. Nada vai para a trilha. Para uma integração de navegador, executa o roteiro dela. |
| `aopkb agente listar` | Mostra o agente de cada integração de modelo e quais agentes estão instalados. |
| `aopkb agente testar <agente>` | Envia uma pergunta fixa ao agente, ao vivo, e confere a resposta. Nada vai para a trilha. |
| `aopkb segredo definir <nome> --conta <conta>` | Guarda a credencial com que a estação entra em um site. A senha é pedida sem eco, ou vem de `AOPKB_SEGREDO_SENHA`. |
| `aopkb segredo listar` | Mostra o nome e a conta de cada segredo. Nunca a senha. |
| `aopkb controlado falha <recurso> --ligar\|--desligar` | Liga ou desliga o interruptor de falha do modo controlado. O recurso `verificacao:<início do caminho>` faz as páginas daquele caminho pedirem verificação de acesso, e `aviso:<início do caminho>` põe uma página de aviso no lugar delas. |

## Auditoria

| Comando | O que faz |
| --- | --- |
| `aopkb auditar <execução>` | Resumo: AOP, versões, commits, a versão do código que gravou a execução, revisões efetivas, intervenções, limites aplicados, consumo e a cadeia de custódia. |
| `aopkb auditar <execução> --trilha [--chamada <chamada>]` | Lista os eventos, com a linha da AOP. |
| `aopkb auditar <execução> --revisoes` | Lista as revisões efetivas e os passos que usaram cada uma. Mostra a diferença de um ajuste local, com autor, alçada e justificativa. |
| `aopkb auditar <execução> --evidencia <hash>` | Abre uma evidência da execução, pelo hash ou pelo início dele. Mostra o conteúdo de texto, ou o caminho do arquivo. |
| `aopkb replay <execução> [--passo-a-passo]` | Reaplica a lógica sobre as observações gravadas. Em cada passo mostra a linha, os valores, as evidências e se confere. Com `--passo-a-passo`, para a cada passo, com a navegação descrita em "Passo a passo". |
| `aopkb replay <execução> --verificar` | Roda o replay inteiro, mostra só o resultado e sai com erro se houver divergência. |

Os comandos de auditoria leem só a trilha e as evidências. Eles funcionam sem o repositório `base/`.

Uma execução gravada num formato que esta versão não lê é auditada pelo código que a gravou (D-83). O `auditar` e o `replay` descobrem o commit, preparam esse código em `~/.cache/aopkb/codigo/<commit>` e rodam o mesmo comando com ele, na mesma estação, avisando o commit usado. O commit vem do início da execução (D-82) ou, quando a trilha inteira está num esquema anterior, do `arquivo.yaml` da estação arquivada:

```yaml
arquivada_em: 2026-11-17
codigo: b9bb1248a720f021f9c3afdc03b932b9e499e3a0   # commit do código que lê a estação
tag: estacao-2026-11-16
```

A primeira preparação de um commit roda `git worktree add` e `uv sync --frozen`, que pode precisar de rede para baixar dependências fora do cache do `uv`.

Com `--codigo-atual`, ou quando o código não pode ser preparado, a execução não é lida (regra 9). O `replay` sai com erro, e o resumo do `auditar` mostra o que a trilha permite, com a linha `Formato:`. Os dois dizem com que código auditá-la: o commit gravado, o do `arquivo.yaml` ou, se não houver nenhum, a data de início.

## Saída de acompanhamento

Exemplo de `aopkb execucao ver`:

```text
Execução E-0007 · cadastro.empresas/empresas_abertas_no_periodo.v1 · aguardando
Modo: controlado · Iniciada por: ana (operador) · 15/11/2026 10:02

Chamada C-01 · empresas_abertas_no_periodo.v1 · aguardando
  linha 41 · analises = para cada empresa em empresas, no maximo 50 itens, em paralelo ate 4:
  itens: 6 concluídos · 1 aguardando resposta · 0 em andamento

  Chamada C-05 · analisar_empresa.v1 · aguardando resposta de operador
    linha 26 · solicitar a operador:
    pergunta: Este CNAE ainda não tem rota aprovada. Qual encaminhamento seguir?
    empresa: Ferragens Aurora LTDA · 12.345.678/0001-90 · CNAE 47.44-0-01
    campos: rota_escolhida, justificativa · prazo: até 16/11/2026 10:03

Para responder:
  aopkb responder E-0007 C-05 --papel operador --campo rota_escolhida=perfil_basico --campo justificativa="..."
```

A empresa do exemplo é fictícia.

## Passo a passo

`--passo-a-passo` vale em `executar`, `retomar`, `responder`, `assistir` e `replay` (D-78). Antes de cada passo, o comando mostra o que o passo anterior fez e o próximo passo: chamada, AOP, tipo, a linha do português estruturado e o que ele vai ler. Então espera um comando:

| Comando | O que faz |
| --- | --- |
| `Enter` | O próximo passo, em detalhe. |
| `ate <linha>`, `ate <passo>`, `ate <tipo>` | Avança sem parar até a linha (`61`), o passo (`p2.3.1`) ou o próximo passo do tipo. |
| `resumir <tipo>` | Passos desse tipo passam em uma linha, sem parar. |
| `detalhar <tipo>` | Passos desse tipo voltam a parar em detalhe. |
| `fim` | Segue até o fim, um passo por linha. |
| `sair` | Para ali. Na execução, ela fica em andamento e continua com `retomar`. |

Os tipos de passo são `api`, `navegador`, `modelo`, `arquivo`, `calculo`, `pergunta`, `chamada`, `decisao`, `laco` e `controle`. Sem entrada (fim do arquivo), o comando segue tudo em detalhe, sem perguntar. Comandos vindos de um arquivo são ecoados na saída.

Um exemplo de jornada de auditoria: alguns passos em detalhe; `resumir api`, depois de conferir as primeiras consultas; `ate navegador`, para chegar direto à busca; de volta ao detalhe nas ações de navegador.

A navegação só lê. Ela não grava nada na trilha e não muda o que cada passo faz. Num laço paralelo, os passos dos itens aparecem um de cada vez, e as tentativas já em curso seguem.

## Conferência de papel e alçada

| Ato | Conferência |
| --- | --- |
| Publicar AOP, decidir proposta, declarar trechos distintos | Papel `arquiteto`. |
| Publicar integrações, recursos, agentes e roteiros | Papel `engenharia`. |
| Publicar campos, guardrails e domínios | Papel `arquiteto`. |
| Criar rascunho por instruções | Papel `arquiteto`. |
| Executar, retomar, assistir, abrir e encaminhar proposta | Papel `operador`. |
| Responder a uma interrupção | Papel com a alçada da interrupção, declarada na AOP. |
| Ajustar um passo | Papel com a alçada do passo, declarada na AOP. |
| Auditar e fazer replay | Qualquer papel, com sessão. Os comandos só leem. |
| Backup e restauração da estação | Papel `operador` ou `engenharia`. Na restauração, um usuário do backup. |
| Administrar usuários | Papel `engenharia`. A recuperação local, só o dono da pasta da estação. |
| Qualquer ato | Um papel do usuário da sessão. |

Um ato recusado fica registrado na trilha, com usuário, papel e motivo.

## Testes

- Os cenários de aceitação ficam em `tests/aceitacao/` e rodam no modo controlado, com um comando: `uv run pytest tests/aceitacao`. Ao fim de cada cenário, toda execução gravada passa pelo replay.
- O roteiro da demonstração, com os comandos na ordem, está em [demonstracao.md](../demonstracao.md).
- Todo comando que altera algo tem um teste de recusa por papel.
