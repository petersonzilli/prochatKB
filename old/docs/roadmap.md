# Roadmap

Este é o único documento do projeto que muda com frequência. Ele mostra a ordem de construção e a situação de cada fase. Os cenários estão em [mvp.md](mvp.md). As decisões estão em [decisoes.md](decisoes.md). O caminho até a plataforma, em etapas, está em [plataforma.md](plataforma.md): cada etapa vira uma fase aqui quando começa.

## Regras de uso

1. O status de uma fase muda no mesmo commit do trabalho que justifica a mudança.
2. Uma fase só fica **concluída** quando todas as entregas estão marcadas e a evidência (comando de teste e commit) está preenchida.
3. Uma fase **bloqueada** informa o motivo e o que a destrava.
4. Este documento cita os cenários só pelo identificador. O texto de cada cenário fica em `mvp.md`.
5. Uma entrega que mudar de fase é movida, não duplicada.

Status possíveis: `não iniciada`, `em andamento`, `concluída`, `bloqueada`.

## Situação geral

Atualizado em 19/11/2026.

| Fase | Entrega | Status |
| --- | --- | --- |
| 0 | Fundação | concluída |
| 1 | Núcleo e trilha | concluída |
| 2 | Executor | concluída |
| 3 | Integrações reais | concluída |
| 4 | Linguagem e compilador | concluída |
| 5 | Paralelismo (+O) | concluída |
| B-03 | Serviço local de CNPJ (CNPJota) | concluída |
| 6 | Aprendizado | concluída |
| 7 | Auditoria | concluída |
| 8 | Autoria assistida e demonstração | concluída |
| backlog | Evoluções pedidas depois do MVP | concluída |
| U | Usuários e painel web local | concluída |
| D | Demonstração fim a fim pelo painel | concluída |
| PL | Piloto com a operação | em andamento |
| R | Revisão de engenharia e arquitetura | concluída |
| DP | Departamentos | não iniciada |

Cenários de aceitação comprovados: 25 de 25, no modo controlado e com os adaptadores reais: MVP-A1 a A4, MVP-B1 a B6, MVP-C1 a C4, MVP-D1 a D3, MVP-E1 e E2, MVP-F1 a F6.

## Fase 0 · Fundação

- **Objetivo:** decidir o desenho, verificar as premissas externas e preparar o repositório.
- **Depende de:** nada.
- **Status:** concluída em 15/11/2026.

Entregas:

- [x] Verificações prévias V-01 a V-04, registradas em `decisoes.md`.
- [x] Documentos de produto: visão, intent, MVP, glossário.
- [x] Documentos técnicos: módulos, especificações, decisões, roadmap, `CLAUDE.md`.
- [x] Estrutura do repositório: `pyproject.toml` com `uv` e Python 3.13, pastas dos módulos, `pytest` rodando.
- [x] Teste de regras de dependência entre módulos (`tests/unit/test_dependencias.py`).

Evidência: commits `0dd343a`, `3c31209`, `9a9c2bb` e o commit da estrutura do repositório. Comando: `uv run pytest tests/unit/test_dependencias.py`.

## Fase 1 · Núcleo e trilha

- **Objetivo:** ter os modelos de dados e a trilha só de acréscimo.
- **Módulos:** `core`, `trail`.
- **Especificações:** `blueprint.md`, `trilha.md`.
- **Depende de:** fase 0.
- **Cenários que fecha:** nenhum. É base para todos.
- **Status:** concluída em 15/11/2026.

Entregas:

- [x] Modelos de `core`: blueprint, passos, contrato, escopo, assinatura, observação, evidência.
- [x] Leitura e gravação de blueprint em YAML, com chaves em ordem fixa.
- [x] Portas: `IntegrationPort`, `ActionRecorder`, `TrailPort`, `BlueprintSource`, `Clock`.
- [x] Trilha em SQLite, com gatilhos que recusam alteração e remoção.
- [x] Armazenamento de evidências por hash.
- [x] Tabela de revisões efetivas.
- [x] Trilha em memória para testes.
- [x] Estados de execução e de chamada calculados a partir dos eventos (`core.history`).

Evidência: `uv run pytest tests/unit/core tests/unit/trail` (50 testes) e o commit da fase 1.

## Fase 2 · Executor

- **Objetivo:** executar um blueprint escrito à mão, com integrações falsas, incluindo pausa e retomada.
- **Módulos:** `executor`, `adapters.local`.
- **Especificações:** `executor.md`.
- **Depende de:** fase 1.
- **Cenários que fecha:** MVP-D1, MVP-D2, MVP-D3, MVP-E1, MVP-E2.
- **Status:** concluída em 15/11/2026.

Entregas:

- [x] As sete construções, com estado por chamada e validação de contrato.
- [x] Conferência de escopo antes de cada ação externa.
- [x] Tentativas, prazos e tratamentos de esgotamento.
- [x] Interrupção, com resposta validada e alçada conferida.
- [x] Retomada após reinício, por repetição sobre a trilha.
- [x] Desfechos e propagação, incluindo `encaminhado_ao_manual`.
- [x] Marca de parcial que acompanha os valores.
- [x] Teste de propriedade: interromper depois de cada gravação na trilha e comparar o resultado.
- [x] Comandos mínimos: `executar`, `execucao ver`, `execucao listar`, `responder`, `retomar`.
- [x] Contratos tipados em `core.contracts`, guardrails com verificador e limites em execução.
- [x] Leitura mínima dos catálogos (`catalog.loader`) e dos blueprints em `base/aops/` (`registry.files`), para a linha de comando funcionar. Vieram das fases 3 e 4, que ficam com a validação de consistência e com o Git.

Evidência: `uv run pytest tests/unit/executor tests/unit/cli tests/aceitacao` (90 testes) e o commit da fase 2.

Limites desta fase: o `foreach` roda os itens em sequência (o paralelismo é da fase 5), e a linha de comando só tem os cálculos locais como integrações (as reais são da fase 3). Sem `language`, a revisão lida de arquivo não tem o texto em português estruturado, e a saída mostra só o número da linha.

## Fase 3 · Integrações reais

- **Objetivo:** rodar o fluxo do MVP contra os sites reais e contra o modo controlado, com blueprints ainda escritos à mão.
- **Módulos:** `catalog`, `gateway`, `adapters`, `browser`.
- **Especificações:** `integracoes.md`.
- **Depende de:** fase 2.
- **Cenários que fecha:** MVP-B1 a MVP-B6.
- **Status:** concluída em 16/11/2026, com o limite anotado na última entrega.

Entregas:

- [x] Catálogos do domínio `cadastro.empresas` em `seed/catalogos/`, com a validação de consistência entre catálogos.
- [x] Gateway HTTP local, com conferência de escopo e prazo.
- [x] `cadastro.consultar_cnpj` pelo gateway.
- [x] `bombeiros_rs.buscar_nome` pelo gateway. Comprovada também com o documento real.
- [x] `manual.entregar_caso` pelo gateway.
- [x] Adaptador `llm_devin` e as integrações `llm.extrair_socio`, `llm.redigir_resultado` e `llm.resumir`. Comprovado também com o Devin CLI real.
- [x] Adaptador `cua`, camada 1: roteiro `cnpj_biz.listar_empresas`, com filtros, paginação e pós-condição.
- [x] Adaptador `cua`, camada 3: operador na mesma janela, com registro de roteiro superado.
- [x] Modo controlado: site e documento fictícios, servidos pelo gateway, e interruptor de falha.
- [x] Cálculos locais do MVP.
- [x] Os quatro blueprints do MVP escritos à mão, em `seed/aops/`, e o fluxo completo rodando no modo controlado.
- [x] Comandos: `iniciar`, `gateway`, `assistir`, `catalogo validar`, `integracao testar`, `controlado falha`. O `iniciar` veio da fase 4 (D-45).
- [x] Fluxo completo no modo ao vivo: a AOP principal inteira na estação, com o CNPJota, o Devin CLI e o documento real dos Bombeiros (V-07 em `decisoes.md`). Rodou com o Chrome sem janela. A pausa para o operador na janela, ao vivo, segue sem comprovação.

Movida para a fase 8, e entregue nela: camada 2 do `cua`, a recuperação por agente.

Evidência: `uv run pytest` (198 testes, sem rede externa), commits `cd08432`, `6ff674b` e o commit de fechamento desta etapa. Verificações ao vivo V-05 e V-06 em `decisoes.md`.

## Fase 4 · Linguagem e compilador

- **Objetivo:** escrever as AOPs em português estruturado e publicá-las pelo fluxo normal.
- **Módulos:** `language`, `compiler`, `registry`, `studio` (compilar e publicar).
- **Especificações:** `linguagem-aop.md`, `compilador.md`, `blueprint.md`, `aprendizado.md` (publicação).
- **Depende de:** fase 3.
- **Cenários que fecha:** MVP-A2, MVP-A3, MVP-A4.
- **Status:** concluída em 16/11/2026.

Entregas:

- [x] Leitura do português estruturado, com erros `L001` a `L014`.
- [x] Gerador de texto canônico e mapeamento de linhas.
- [x] Resolução de nomes e verificações FNF-1 a FNF-4.
- [x] Verificação +B e cálculo de limites.
- [x] Verificação +O no compilador, com os erros `C601` e `C602`. Veio da fase 5, porque o rascunho principal do MVP pede o laço paralelo.
- [x] Assinatura.
- [x] Erros `C101` a `C602`, cada um com teste.
- [x] Registro no Git: publicação com commit, índice e consulta de dependentes.
- [x] As quatro AOPs do MVP em `seed/rascunhos/`, no lugar dos blueprints escritos à mão.
- [x] Teste de ida e volta para as quatro AOPs.
- [x] Linha da AOP em toda saída de acompanhamento e de erro.
- [x] Comandos: `aop compilar`, `aop comparar`, `aop publicar`, `aop abrir`, `aop ver`, `aop listar`, `aop dependentes`, `aop distinto`.

Movido para a fase 6: o comando `aop testar`, que roda um candidato no modo controlado antes de publicar.

Evidência: `uv run pytest tests/unit/language tests/unit/compiler tests/unit/registry tests/aceitacao/test_mvp_a_autoria.py` (81 testes) e o commit da fase 4.

O compilador apontou um defeito na AOP de análise escrita à mão na fase 3: `justificativa` era lida em um caminho em que podia não existir. O rascunho foi corrigido.

## Fase 5 · Paralelismo (+O)

- **Objetivo:** analisar as empresas em paralelo, com pausas independentes.
- **Módulos:** `compiler` (+O), `executor` (laço paralelo).
- **Especificações:** `compilador.md`, `executor.md`.
- **Depende de:** fase 4.
- **Cenários que fecha:** MVP-C1 a MVP-C4.
- **Status:** concluída em 16/11/2026.

Entregas:

- [x] Laço paralelo com limite de concorrência por integração.
- [x] Pausa de um item sem deter os outros.
- [x] Ordem da lista preservada na saída.
- [x] Resposta gravada por outro terminal libera a chamada em execução.
- [x] Condução exclusiva: um segundo comando sobre a mesma execução grava o ato e não repete nenhuma ação (D-52).

A verificação +O do compilador foi entregue na fase 4.

Evidência: `uv run pytest tests/unit/executor tests/aceitacao/test_mvp_c_paralelo.py` e o commit da fase 5.

## Fase B-03 · Serviço local de CNPJ (CNPJota)

Veio da fase backlog, a pedido do dono do produto em 16/11/2026, para ser feita antes da fase 6.

- **Objetivo:** ter uma fonte de CNPJ ao vivo que alcance qualquer semana, como um site de terceiros com conta e verificação de acesso.
- **Módulos:** pacote `cnpjota` (separado), `browser`, `catalog`, `adapters.cua`, `gateway`, `cli`.
- **Especificações:** `cnpjota.md`, `integracoes.md`.
- **Depende de:** fase 5.
- **Cenários que fecha:** nenhum novo. Sustenta MVP-B1 a MVP-B6 no modo ao vivo.
- **Status:** concluída em 16/11/2026.

Entregas:

- [x] Ingestão de um retrato da Receita Federal em SQLite, retomável, com recorte opcional por UF.
- [x] Site com ficha, filtros, diretório paginado com data de início, conta em todo o site e verificação de acesso simulada.
- [x] Recurso `cnpjota` e roteiro `cnpjota.listar_empresas` no catálogo. O cnpj.biz real fica como opção (D-54).
- [x] Segredo da estação e entrada no site pelo roteiro e pelo gateway (D-55). Comandos `segredo definir` e `segredo listar`.
- [x] Verificação de acesso no meio da paginação pede o operador, e a lista é relida inteira depois.
- [x] Retrato `2026-01` do Brasil inteiro ingerido na estação, e a empresa de referência e a semana dela conferidas ao vivo: 14 empresas, coleta completa.

Evidência: `uv run pytest tests/unit/cnpjota tests/aceitacao/test_cnpjota.py` e o commit desta fase.

Limites: o conjunto controlado do gateway continua existindo, com o mesmo formato de texto do CNPJota. O site não tem as páginas pagas nem os contatos do cnpj.biz.

## Fase 6 · Aprendizado

- **Objetivo:** fechar o ciclo da intervenção até a `v2`.
- **Módulos:** `learning`, `studio`.
- **Especificações:** `aprendizado.md`.
- **Depende de:** fase 5.
- **Cenários que fecha:** MVP-F1, MVP-F2, MVP-F3.
- **Status:** concluída em 16/11/2026.

Entregas:

- [x] Proposta a partir de intervenção, com origens e mudança sugerida.
- [x] Proposta a partir de roteiro superado e de caso concluído manualmente.
- [x] Estados da proposta, curadoria e agrupamento.
- [x] Decisão do arquiteto e vínculo com a publicação.
- [x] Atualização dos dependentes ao publicar.
- [x] Indicadores do piloto.
- [x] Conjunto controlado com um CNAE com rota e um sem rota. Já existia desde a fase 3.
- [x] Comandos de `proposta` e `indicadores`.
- [x] Comando `aop testar`: roda um candidato no modo controlado. Veio da fase 4.
- [x] Demonstração de uma rota nova pela proposta: a conferência de registro profissional (D-61), com a opção `--mudanca` em `proposta abrir`.

Evidência: `uv run pytest tests/unit/learning tests/aceitacao/test_mvp_f_aprendizado.py` (27 testes) e o commit da fase 6.

Limites desta fase: a proposta a partir de um ajuste local tem o caminho escrito e segue sem teste próprio. O comando `aop testar` foi comprovado pela interface dos módulos, não pela linha de comando com o gateway.

## Fase 7 · Auditoria

- **Objetivo:** auditar qualquer execução passo a passo, incluindo ajustes locais.
- **Módulos:** `replay`, `studio` (ajuste local).
- **Especificações:** `trilha.md`, `aprendizado.md` (ajuste local).
- **Depende de:** fase 6.
- **Cenários que fecha:** MVP-F4, MVP-F5, MVP-F6.
- **Status:** concluída em 16/11/2026.

Entregas:

- [x] Replay sobre observações gravadas, com comparação passo a passo.
- [x] Replay com a rede desligada e sem o repositório `base/`. Para isso, os contratos do catálogo passaram a ficar na trilha (D-62).
- [x] Ajuste local: validação, revisão efetiva e aplicação pelo executor.
- [x] Exibição das revisões e dos passos de cada uma.
- [x] Comandos: `auditar`, `replay`, `ajustar`.

Evidência: `uv run pytest tests/unit/replay tests/aceitacao/test_mvp_f_auditoria.py` (17 testes), o commit da fase 7 e a verificação V-08 em `decisoes.md`, com o replay das execuções ao vivo.

Limites desta fase: estão em `trilha.md`, seção "Limites" do replay. O ajuste local e a auditoria foram comprovados no modo controlado; nenhuma execução ao vivo teve ajuste local.

## Fase 8 · Autoria assistida e demonstração

- **Objetivo:** criar uma AOP a partir de instruções e demonstrar o ciclo inteiro.
- **Módulos:** `studio`, `cli`.
- **Especificações:** `aprendizado.md` (autoria), `cli.md`.
- **Depende de:** fase 7.
- **Cenários que fecha:** MVP-A1.
- **Status:** concluída em 16/11/2026.

Entregas:

- [x] Rascunho a partir de instruções, com perguntas do assistente e uma rodada de correção (MVP-A1, D-65 a D-67).
- [x] Camada 2 do `cua`: recuperação por agente, com o laço conduzido pelo adaptador (D-69, V-10). Veio da fase 3.
- [x] Roteiro da demonstração, do rascunho ao replay, nos dois modos: [demonstracao.md](demonstracao.md).
- [x] Suíte de aceitação completa rodando com um comando: `uv run pytest tests/aceitacao`. Ao fim de cada cenário, toda execução gravada passa pelo replay.
- [x] Relatório de indicadores do piloto: `aopkb indicadores --relatorio`.
- [x] Revisão final dos documentos contra o que foi construído. Entraram os comandos que a especificação citava e não existiam: `estado`, `execucao pendencias` e `catalogo publicar` (D-68). Saiu `roteiro testar`, que `integracao testar` já cobre.

Evidência: `uv run pytest` (394 testes, sem rede externa), os commits `d790616` e o da camada de agente, e as verificações V-09 e V-10 em `decisoes.md`.

Limites desta fase: a parte ao vivo do roteiro repete os comandos comprovados em V-07 e V-08, mas não foi executada de novo de ponta a ponta. O rascunho ao vivo foi exercitado uma vez (V-09). A camada de agente foi exercitada com o Devin real só sobre o site fictício (V-10), e os limites dela estão em `integracoes.md`, seção "Camada de agente".

## Fase backlog · Depois das fases 0 a 8

Itens pedidos pelo dono do produto em 16/11/2026, para trabalhar depois de todas as outras fases.

- **Objetivo:** evoluir o desenho depois do MVP fechado.
- **Depende de:** fase 8.
- **Status:** concluída. B-01, B-02, B-04, B-05 e B-06 concluídos. A simplificação do código (D-73) e a verificação fim a fim (V-14) foram feitas em 17/11/2026. B-05 e B-06 também (D-77, D-78). B-07 também (D-79, D-80, V-15). B-08 também (D-81, D-82, V-16). B-09 também (D-83, D-84, V-18). B-10 também, em 19/11/2026 (D-115). Nenhum item aberto.

Entregas:

- [x] **B-01 · Tabela de decisão.** Avaliar tirar a tabela (matriz) de dentro da AOP. Duas alternativas a validar: uma instrução de escolha (`switch`) entre as instruções da AOP, ou a tradução da tabela em uma série de `se` aninhados. Feito em 17/11/2026 com a instrução de escolha (D-71), sem leitura do formato antigo (D-72).
- [x] **B-02 · Vários agentes.** O Devin CLI é o primeiro agente. Codex, Claude Code, Pi e outros devem entrar depois, para os nós de modelo e para o CUA. A parte de agentes precisa se adaptar a vários deles de forma transparente para as AOPs.
- [x] **B-04 · Rota para os outros CNAEs da demonstração.** Na estação, os outros 11 CNAEs do recorte da ALPE SEG (V-07 em `decisoes.md`) viram linhas de `perfil_basico` na tabela, pelo ciclo de proposta, e a `empresas_abertas_na_semana` mais recente roda inteira ao vivo, sem perguntas. Pedido em 16/11/2026. Feito em 16/11/2026: V-11 em `decisoes.md`.
- [x] **B-05 · Dois-pontos nas respostas.** Uma resposta de operador, uma justificativa ou qualquer texto livre precisa poder conter `:` sem ser confundido com YAML. Pedido em 17/11/2026, a detalhar. Feito em 17/11/2026: o valor é lido pelo tipo do campo (D-77).
- [x] **B-06 · Execução e replay passo a passo.** Executar uma AOP um passo de cada vez, para demonstração, adoção e depuração: a pessoa vê o que cada passo leu, fez e gravou antes de seguir. O replay ganha a mesma navegação, para a auditoria. Pedido em 17/11/2026, a detalhar. Jornadas a considerar: o auditor anda alguns passos em detalhe; depois avança rápido até um ponto, sem examinar, sobre passos parecidos com os que já auditou (por exemplo, chamadas de API); e volta ao detalhe em outro tipo de passo (por exemplo, as ações de navegador). O mesmo vale para quem depura uma execução. Feito em 17/11/2026 (D-78): `--passo-a-passo` em `executar`, `retomar`, `responder`, `assistir` e `replay`.
- [x] **B-07 · Backup e restauração da estação.** Passar a estação da máquina atual do operador para a nova e ter backup para a continuidade, com tudo o que a auditoria precisa. Pedido em 17/11/2026. Feito em 17/11/2026 (D-79, D-80, V-15): `estacao backup`, `estacao restaurar`, `estacao conferir` e a cadeia de custódia na trilha. As contas do CNPJota têm `cnpjota backup` e `cnpjota restaurar`. Por ora, só manual.
- [x] **B-08 · Execuções de formato anterior.** As execuções E-0001 a E-0004 deixaram de passar pelo replay e pelo `auditar` depois de B-01 e B-02. Pedido em 17/11/2026. Feito em 17/11/2026: a estação foi arquivada com o código que a lê (D-81), e cada execução nova grava a versão do código, que o `replay` e o `auditar` apontam diante de um formato anterior (D-82, V-16). As AOPs da estação nova foram testadas ao vivo em V-17.
- [x] **B-09 · Horário local e auditoria automática da estação arquivada.** As saídas mostravam o horário em UTC, e auditar a estação arquivada pedia montar o código da época à mão. Pedido em 17/11/2026. Feito em 17/11/2026: o horário sai no fuso do computador, com o fuso indicado (INT-63, D-84), e o `auditar` e o `replay` rodam sozinhos com o código que gravou a execução (D-83, V-18).
- [x] **B-10 · CNPJota no ar.** Saber se há um CNPJota no ar numa porta e com que configuração, e pará-lo, para subir o site com outra `--verificacao-apos` sem usar o antigo por engano. Pedido em 19/11/2026. Feito em 19/11/2026 (D-115, `cnpjota.md`, "Serviço no ar"): `/saude`, `cnpjota no-ar`, `cnpjota parar` e `servir --substituir`, e o roteiro da demonstração passou a usá-los. Evidência: `uv run pytest tests/unit/cnpjota/test_servico.py`. Um CNPJota que subiu antes deste código não tem `/saude` e aparece como outro programa: pare-o uma vez à mão.

Feito em B-02 (D-70, V-12): Devin, Claude Code e Codex atendem os nós de modelo e a camada de agente do navegador, com a escolha em `agentes.yaml`. O Pi foi verificado depois, com o provedor `deepseek` (V-13).

## Fase U · Usuários e painel web local

Pedida pelo dono do produto em 17/11/2026 (D-85, D-86, D-87). As jornadas, as telas e as etapas estão em [users-experiences.md](users-experiences.md), aprovado em 17/11/2026.

- **Objetivo:** cada ato feito por um usuário autenticado, com um papel ativo, e todas as ações também num painel web local.
- **Depende de:** fase backlog.
- **Status:** concluída em 17/11/2026. U-1 a U-7 entregues.

Entregas:

- [x] **U-1 · Usuários e sessão na linha de comando.** O cadastro em `usuarios.sqlite`, com o histórico. O primeiro usuário no `iniciar`. `entrar`, `sair`, `quem`, `senha` e `usuario`. `--papel` entre os papéis do usuário, sem `--usuario`. O backup leva o cadastro. Jornadas: J-00 pela linha de comando e a seção 10 de `users-experiences.md`. Feito em 17/11/2026: módulo `users` (R13), `cli/sessao.py` e `cli/usuarios.py`; o backup passou ao formato 2.
- [x] **U-2 · Base do painel.** `aopkb painel`, entrada, sessão, papel ativo, moldura, Início e estado da estação. Jornadas J-00 a J-04 e J-S1. Feito em 17/11/2026 (D-88): `cli/painel`, com a especificação em `specs/painel.md`; o Início lista as pendências do papel ativo, e as ações sobre elas chegam na U-3.
- [x] **U-3 · Painel do operador.** Jornadas J-O1 a J-O10. Feito em 17/11/2026 (D-89): as conduções em segundo plano, com o passo a passo pela tela, em `cli/painel/conducao.py` e `operador.py`.
- [x] **U-4 · Painel da auditoria.** Jornadas J-U1 a J-U7. Feito em 17/11/2026 (D-90): `cli/painel/auditoria.py`, com a leitura da trilha separada do `auditar` em `cli/leitura.py`.
- [x] **U-5 · Painel do arquiteto.** Jornadas J-A1 a J-A7. Feito em 17/11/2026 (D-91): `cli/painel/arquiteto.py`, com a publicação de catálogos separada do comando em `estacao.publish_catalogs`.
- [x] **U-6 · Painel da engenharia e tarefas da estação.** Jornadas J-E1 a J-E6 e J-S2 a J-S4. Feito em 17/11/2026 (D-92): `cli/painel/engenharia.py`, com os testes de integração e de agente separados dos comandos em `estacao.test_integration` e `estacao.test_agent`. J-S4, a restauração, já estava na tela de primeiro uso desde a U-2.
- [x] **U-7 · Auditoria com o código da época pelo painel.** A execução de formato anterior e a estação arquivada, que ficavam só na linha de comando (D-83). Pedido em 17/11/2026. Feito em 17/11/2026 (D-94): `cli/painel/epoca.py`, com a captura do comando em `arquivo.capture`. A tela de liberar a janela do navegador (J-O4) ganhou o teste que faltava.

## Fase D · Demonstração fim a fim pelo painel

Pedida pelo dono do produto em 17/11/2026: uma demonstração de 20 minutos para o time de operação, ao vivo, que começa na linha de comando e segue pelo painel, com foco no aprendizado.

- **Objetivo:** uma estação zerada e um roteiro ensaiado em que a execução depois da nova versão passa direto.
- **Depende de:** fase U.
- **Status:** concluída em 17/11/2026. D-01 a D-03 entregues.

Entregas:

- [x] **D-01 · Período em vez de semana.** O recorte começa no dia da abertura da referência e dura os dias fixados na AOP (D-95). Feito em 17/11/2026.
- [x] **D-02 · Roteiro e cola.** `demonstracao.md` reescrito para o painel, ao vivo, e uma cola de uma página, ensaiados de ponta a ponta. Feito em 17/11/2026 (V-19), com as correções do painel de D-96.
- [x] **D-03 · Estação zerada.** Sem a estação arquivada nem execuções anteriores. A demonstração começa no `aopkb iniciar`. Feito em 17/11/2026 (D-96).

## Fase PL · Piloto com a operação

Pedida pelo dono do produto em 17/11/2026, depois da fase D. A operação passa a usar a estação, e o que ela vai sentir primeiro entra antes de ampliar o produto. Os achados do ensaio estão em V-19, em [decisoes.md](decisoes.md).

- **Objetivo:** a estação pronta para o uso diário pela operação, com os nomes de pessoas protegidos nas saídas e o arquiteto testando cada versão com casos reais antes de publicar.
- **Depende de:** fase D.
- **Status:** em andamento. PL-01 é da operação e espera a demonstração.

Entregas:

- [ ] **PL-01 · Retorno da demonstração.** Apresentar o roteiro de [demonstracao.md](demonstracao.md) ao time de operação e registrar o que ele pedir. O que mudar a ordem desta fase entra antes das outras entregas. A sequência foi ensaiada de novo em 18/11/2026, com o guardrail de nomes da PL-02 (V-20): a E-0001 parou só nas duas perguntas previstas, a E-0002 só na verificação de acesso, e nenhuma saída do modelo citou nome de pessoa.
- [x] **PL-02 · Nomes de pessoas nas saídas.** O guardrail `sem_dados_pessoais_no_resumo` procura só e-mail, telefone e CPF. A razão social de um microempreendedor é o nome do titular e passa. No ensaio, só a instrução ao modelo segurou isso, e nem sempre. O verificador passa a recusar os nomes de pessoas que vieram nos dados da chamada: titular, sócios e administradores (INT-23). Feito em 18/11/2026: o verificador recebe também o que foi enviado ao modelo e recusa os nomes de pessoas dele, inclusive o titular de MEI pela razão social. Um nome isolado passa, para não recusar texto comum.
- [x] **PL-03 · Testar o candidato com um caso gravado.** O "Testar" do editor roda só no modo controlado (J-A3). O arquiteto passa a poder rodar o candidato com as entradas de uma chamada gravada, como a que originou a proposta, como execução de teste, fora dos indicadores e sem publicar. Feito em 18/11/2026: `aop testar --caso` e a escolha do caso na tela Testar, que mostra as propostas aprovadas nascidas de cada chamada. O caso roda no modo em que foi gravado.
- [x] **PL-04 · Arestas do painel vistas no ensaio.** As iterações de um `para cada` aparecem na tabela de chamadas com o nome da AOP que as contém. O aviso "Outro comando conduz esta execução" fica na tela depois de a execução concluir. O consumo mostra cerca de 1,5 milhão de caracteres recebidos do modelo numa execução de três empresas, o que precisa ser conferido. Feito em 18/11/2026: a chamada de um item diz qual item é e de que passo do laço; o aviso só aparece enquanto a execução não termina; o consumo separa o modelo das outras integrações, porque a página inteira de um site contava como recebida junto com o modelo.
- [x] **PL-05 · Replay depois de um cálculo local mudar de versão.** Uma execução gravada com `consolidar` na versão 1 diverge no replay depois da versão 2. O replay passa a dizer que o cálculo mudou de versão, em vez de mostrar uma divergência comum (INT-60). Feito em 18/11/2026 (D-98): a versão foi do catálogo para o código da função, e o passo aparece como `outra_versao`, fora das divergências.
- [x] **PL-06 · Testes sem processos soltos.** Os testes deixam processos do gateway rodando depois de terminar. Feito em 18/11/2026: o `executar` e o painel sobem o gateway na estação temporária do teste e o deixam no ar, como numa estação de verdade. Uma fixture de todos os testes para, ao fim de cada um, o gateway que ficou na pasta dele.
- [x] **PL-07 · Backup automático.** O backup da estação, hoje só manual (B-07), passa a rodar sozinho num intervalo, com a conferência e um aviso no painel quando falhar. Feito em 18/11/2026 (D-99): o painel faz o backup quando vence, enquanto está aberto, sem os segredos, e mostra a falha no alto de todas as telas. `estacao backup-automatico` liga, muda e desliga.

Depois desta fase, a escolha entre um segundo domínio, a importação de SOP em Word e os gatilhos sai do retorno da operação em PL-01.

## Fase R · Revisão de engenharia e arquitetura

Pedida pelo dono do produto em 17/11/2026 (D-97). A revisão corre em paralelo com o piloto. Primeiro vem o diagnóstico, que não muda código. As mudanças só entram depois do retorno da operação em PL-01 e do aceite de cada achado. O `cnpjota` fica fora.

- **Objetivo:** um código mais simples, com menos repetição, fronteiras garantidas por teste e as boas práticas de D-97 aplicadas onde compensam.
- **Depende de:** fase D. As mudanças dependem também de PL-01.
- **Status:** concluída em 18/11/2026, com a ordem sugerida dos achados feita: A-01 a A-10, menos a parte de A-04 que copiaria a estação com o fluxo principal já rodado. A A-06 foi revista sem corte. Ficam para quando houver motivo: A-13 (teste ao vivo), A-14, A-15, e A-16 e A-17, que a revisão recomendou não fazer.
- **Critério:** quando simplificar e preparar para crescer conflitam, prevalece simplificar. Só se prepara o que já se sabe que vai acontecer.

Entregas do diagnóstico, todas registradas em `docs/revisao-engenharia.md`:

- [x] **R-01 · Medições de base.** A cobertura dos testes, o tempo de cada teste e da suíte, a complexidade por função e um ensaio de ruff e de mypy e pyright, sem mudar código. São a régua para comparar o antes e o depois. Feito em 17/11/2026: 469 testes em 153 s, 90,6% de cobertura, quatro funções de complexidade F e cerca de 60 erros de tipo no mypy padrão, com os comandos para medir de novo.
- [x] **R-02 · Retrato da arquitetura.** O que existe hoje, nos níveis 1 a 3 do C4: contexto, contêineres (estação, painel, gateway, Chrome e agente) e componentes. Onde o código se afastou de `modules.md`, e onde um efeito vazou para o núcleo funcional. Feito em 18/11/2026.
- [x] **R-03 · Testes repetidos.** Testes que cobrem a mesma coisa, preparações copiadas e aceitação que repete unitário, classificados por tamanho (pequeno, médio e grande). O objetivo é uma suíte menor e mais rápida, sem perder cobertura. Feito em 18/11/2026.
- [x] **R-04 · Simplificação.** Módulos a juntar ou desfazer, camadas que não pagam o que custam e código morto. Mudanças grandes, como reescrever `modules.md`, podem ser propostas. Feito em 18/11/2026.
- [x] **R-05 · Reúso.** Partes repetidas que viram uma só, como a lógica dividida entre comando e painel, a montagem das páginas, a leitura da trilha e a condução. Feito em 18/11/2026.
- [x] **R-06 · Boas práticas.** Estilo e tipagem, tratamento de erros, nomes, configuração e logs. As fronteiras de `modules.md` como funções de aptidão, talvez com `import-linter` no lugar do teste próprio. O painel pela lista do OWASP ASVS nível 1. Cada ferramenta nova com sua justificativa. Feito em 18/11/2026.
- [x] **R-07 · Achados priorizados.** Cada achado com custo, ganho e risco. O dono do produto escolhe os que viram entregas de mudança desta fase. Feito em 18/11/2026.

Entregas de mudança, na ordem sugerida em R-07. O dono do produto pediu em 18/11/2026 que elas começassem já, sem esperar o retorno de PL-01 que D-97 previa.

- [x] **A-01 · CI no GitHub.** A suíte padrão em cada push e pull request, com o Chrome do runner. Feito em 18/11/2026. A primeira rodada achou uma falha que só aparece no Linux: depois da assistência, o adaptador do navegador continuava numa aba de fundo, que o Chrome sem janela não fotografa. A aba volta para a frente.
- [x] **A-07 · ruff configurado.** 140 colunas, regras `E`, `W`, `F`, `I`, `B`, `UP`, `SIM`, `C4` e `RUF`, `ruff format` no código e nos testes, sem `fmt: skip` nem `noqa` sem uso, e os `B023` dos testes resolvidos. No CI. Feito em 18/11/2026.
- [x] **A-08 · mypy no modo padrão, zerado, no CI.** Feito em 18/11/2026: 67 erros resolvidos, quase todos de anotação. O mypy é dependência de desenvolvimento e roda no CI depois do ruff.
- [x] **A-03 · `aopkb.station` e as interfaces irmãs**, com A-11, A-12 e A-18. Feito em 18/11/2026 (D-100): os serviços saíram de `cli`, o painel virou `aopkb.painel`, interface não importa interface (R14), as propostas leem o relógio pela porta, o candidato é montado no studio, e `load_contracts`, sem uso, saiu.
- [x] **A-02 · Uma estação por requisição do painel, fechada no fim.** Feito em 18/11/2026: cada tela monta uma estação e o cabeçalho a reaproveita, em vez de montar duas; o painel fecha as conexões no fim da requisição, e as conduções, ao terminar. Nos testes do painel e da linha de comando, as conexões deixadas abertas caíram de 1.197 para 309, quase todas de comandos que os testes rodam no próprio processo. Uma estação só por processo ficou de fora: o catálogo é lido ao montar a estação, e uma estação longa não veria o catálogo publicado depois.
- [x] **A-04 e A-05 · Estação de teste pronta e testes por tamanho.** Feito em 18/11/2026, em parte: a estação semeada e publicada é montada uma vez por processo e copiada para cada teste, e os testes que sobem uma estação inteira ou são de aceitação ganham a marca `grande`, sozinha (96 de 476). A suíte foi de 153 s para 138 s, e os 380 rápidos rodam em 23 s com `-m "not grande"`. Ficou de fora copiar a estação já com o fluxo principal rodado, que economizaria mais cerca de 40 s: os 23 testes que o rodam leem o relatório devolvido por ele, e a troca mexe em cada um.
- [x] **A-06 · Interfaces testam só a tradução.** Revisto em 18/11/2026, sem corte: lidos um a um, os testes do painel e da linha de comando já conferem só a tradução de cada interface (telas, filtros, cabeçalhos, códigos de saída). O que se repete entre eles é a preparação, rodar o fluxo principal para montar o cenário, que é a parte de A-04 que ficou de fora.
- [x] **A-10 · O registro de operação.** Feito em 18/11/2026: `aopkb.log`, na pasta da estação, com rotação, ligado pelo `aopkb painel`. O backup automático, as conduções e o rascunho por instruções registram o que falhou, e o laço do backup automático não engole mais um erro sem rastro.
- [x] **A-09 · As funções de nota F.** Feito em 18/11/2026: nenhuma função ficou com nota F. `auditar` virou uma função por modo; `_Parser._statement` (66) passou a 23, com um método para `se`, `repetir`, `para cada`, `solicitar a`, `executar` e `chamar`; `from_intervention` (48) passou a 19, com uma função por tipo de intervenção; `_Replayer._compare` (67) virou o fim das chamadas (21), o veredito de cada passo (12) e a montagem dele (35, que são as condições simples de cada campo). As notas: 767 A, 156 B, 59 C, 19 D, 5 E e nenhuma F.

## Fase DP · Departamentos

Pedida pelo dono do produto em 18/11/2026, como primeira etapa do caminho até a plataforma ([plataforma.md](plataforma.md), D-113). A plataforma passa a organizar as AOPs, os catálogos, os segredos, as pessoas e as execuções por departamento, numa máquina só, com os usuários da ferramenta. As regras que a fase faz valer são INT-68 a INT-79, e as decisões D-102 a D-109. A experiência está em [users-experiences.md](users-experiences.md), seção 14.

- **Objetivo:** vários departamentos numa estação, cada um com o seu mandato, reaproveitando as AOPs que os outros compartilham.
- **Depende de:** fase R.
- **Status:** não iniciada.
- **Fora da fase:** o servidor, o Windows, a separação entre centro de controle e estação de execução, o login corporativo e o canal de quem está fora (P-08).

Entregas. Cada uma muda o contrato nas especificações no mesmo commit do código, com o contrato escrito primeiro (D-114):

- [ ] **DP-01 · Departamentos como domínios.** Os departamentos de partida no `dominios.yaml` (Cadastro, Operações, Comercial, Marketing, Data Science e IA, RH) e a pasta comum. Cada AOP, item de catálogo, segredo e execução pertence a um departamento (INT-68). O `cadastro.empresas` do MVP passa a ser do Cadastro.
- [ ] **DP-02 · Papéis por departamento.** O cadastro de usuários dá papéis em cada departamento. Cada ato usa um departamento ativo e um papel ativo, gravados na trilha (INT-69). A linha de comando e o painel escolhem o departamento ativo.
- [ ] **DP-03 · Mandato por verbo.** Executar, responder, ajustar, propor, decidir e publicar conferidos pelo departamento: a execução é do departamento da AOP inicial; quem responde numa AOP emprestada é o departamento da execução; a proposta vai ao dono do passo; só o arquiteto do dono publica (INT-70, INT-72 a INT-74).
- [ ] **DP-04 · Compartilhar.** A marca de compartilhada nas AOPs e nos itens de catálogo, e a regra de chamada entre departamentos conferida pelo compilador (INT-71).
- [ ] **DP-05 · Catálogo e segredos por departamento.** O catálogo em pastas por departamento mais a comum, com vocabulário único; os segredos e o perfil do navegador por departamento; a engenharia da plataforma e a do departamento (INT-76 a INT-78).
- [ ] **DP-06 · Visibilidade e painel por departamento.** Cada um vê o próprio departamento, e a auditoria vê todos. O painel com o departamento ativo, os filtros e os indicadores por departamento (INT-75, INT-79, jornadas J-D1 a J-D11).
- [ ] **DP-07 · Demonstração com dois departamentos.** Uma semente fictícia em que o Comercial prepara a visão de um cliente chamando uma AOP compartilhada do Cadastro: a pergunta respondida pelo Comercial, a proposta indo ao Cadastro, a versão nova publicada pelo Cadastro e adotada pelo Comercial. Atualiza [demonstracao.md](demonstracao.md).

### Fases seguintes

Já nomeadas em [plataforma.md](plataforma.md), "O caminho", e ainda sem entregas: pontas do processo; centro de controle e estação de execução; modelos e classes de dados; trabalhos longos; Windows e desktop; identidade corporativa. Cada uma ganha entregas aqui quando começar.

## Pendências abertas

| ID | Pendência | Afeta | Situação |
| --- | --- | --- | --- |
| P-01 | Aprovar por programa as ações do Devin no navegador (V-03). | Fase 8, camada 2 do CUA. | Encerrada em 16/11/2026: o adaptador conduz o laço, e o Devin não dirige o navegador (D-69). |
| P-02 | Exercitar filtros e paginação da listagem do cnpj.biz. | Fase 3. | Respondida em V-05. Os filtros funcionam e informam só a contagem. |
| P-03 | Saber se a listagem limita resultados sem cadastro. | Fase 3, coleta parcial. | Respondida em V-05. A lista é paga, e o diretório público alcança cerca de 30 empresas. |
| P-04 | Medir consumo do Devin CLI além de chamadas e caracteres. | Fase 3, limites de custo. | Respondida em V-06. O Devin CLI não informa tokens. O limite fica em chamadas, tempo e caracteres. |
| P-05 | Escolher a fonte da lista de empresas para recortes antigos, como a semana da ALPE SEG em 2024. | Fase 3, fluxo ao vivo. | Respondida em 16/11/2026 pelo CNPJota (D-54, fase B-03). |
| P-06 | Passar a verificação de acesso do cnpj.biz na janela do navegador da estação e repetir o fluxo ao vivo. | Fase 3, fluxo ao vivo. | Encerrada em 16/11/2026: o fluxo ao vivo passou a usar o CNPJota (D-54). O cnpj.biz real ficou como opção. |
| P-07 | Verificar o agente `pi` ao vivo. A estação não tem credencial de provedor para ele. | B-02. | Encerrada em 17/11/2026: verificado com o provedor `deepseek` (V-13). |
| P-08 | Escolher o canal de quem precisa responder à plataforma sem usá-la (formulário por link, e-mail ou só usuários) e como a trilha identifica quem respondeu ([plataforma.md](plataforma.md), "Pessoas e outros departamentos"). | Etapa "pontas do processo". | Aberta em 18/11/2026: para pensar antes de fazer (D-113). |
