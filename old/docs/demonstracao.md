# Roteiro da demonstração

Uma demonstração de 20 minutos para o time de operação, ao vivo, com foco no aprendizado. Ela começa com a estação zerada, na linha de comando, e segue pelo painel. A AOP para em duas empresas e o operador intervém. As intervenções viram propostas, o arquiteto publica a versão 2, e a mesma busca roda de novo sem pergunta. No fim, a auditoria refaz a primeira execução sem contatar nada.

A cola de uma página, para ter à mão durante a apresentação, está em [demonstracao-cola.md](demonstracao-cola.md). Os comandos estão em [specs/cli.md](specs/cli.md), as telas em [users-experiences.md](users-experiences.md) e os cenários comprovados em [mvp.md](mvp.md). O roteiro foi ensaiado de ponta a ponta numa estação temporária em 17/11/2026 (V-19 em [decisoes.md](decisoes.md)), e a primeira execução de novo em 18/11/2026, com o guardrail de nomes de pessoas (V-20).

## O recorte

A referência é a `47.658.148/0001-81`, uma empresa de Vera Cruz/RS aberta em 22/08/2022. A AOP `empresas_abertas_no_periodo` busca as empresas abertas no mesmo município num período que começa nesse dia e dura 3 dias, de 22 a 24/08/2022 (D-95). Três dias é o menor período com mais de uma empresa além da referência. Ele traz três:

| Empresa | CNAE | O que acontece na versão 1 | Na versão 2 |
| --- | --- | --- | --- |
| A de prevenção a incêndio | 43.22-3-03 | Segue sozinha para a consulta aos Bombeiros. É a rota que a AOP já conhece. | Igual. |
| A de transporte municipal de carga | 49.30-2-01 | Para: CNAE sem rota. O operador responde. | Vai direto para o perfil básico. |
| A de entrega rápida | 53.20-2-02 | Para: CNAE sem rota. O operador ajusta o texto e responde. | Vai direto para o perfil básico, com o texto novo. |

As duas últimas são de microempreendedores, cuja razão social traz o nome do titular. Isso motiva o ajuste: a apresentação de cada empresa não deve repetir nomes de pessoas. Os nomes das empresas e dos sócios são dados reais: aparecem na tela, mas não entram neste roteiro, na cola nem no repositório.

## Antes da plateia

| O que | Como |
| --- | --- |
| A estação zerada | `~/.aopkb` só com o `segredos.yaml`, que guarda a conta do CNPJota. Sem trilha, base, rascunhos nem usuários. |
| O CNPJota no ar, com a verificação de acesso depois de 8 páginas | Em outro terminal: `uv run cnpjota servir --verificacao-apos 8 --substituir`. O `--substituir` para o CNPJota que já estiver na porta. `uv run cnpjota no-ar` confere que o site no ar é o de 8 páginas. |
| O agente com sessão aberta | O Devin CLI responde no terminal. Ele atende os nós de modelo. |
| A janela do Chrome visível | O navegador da estação abre com janela. Deixe espaço na tela para ela ao lado do painel. |

A conta do número 8: o navegador e o gateway usam a mesma sessão do CNPJota. A E-0001 vê 6 páginas: a ficha da referência, o filtro, o diretório e as três fichas. A E-0002 vê a ficha da referência e o filtro, e a 9ª página, o diretório, pede a verificação. Qualquer consulta a mais ao CNPJota antes da E-0002, como "Testar integração", antecipa a verificação. Se isso acontecer, resolva na janela e siga.

## 1. Preparação, pela linha de comando (2 min)

```bash
uv run aopkb iniciar --primeiro-usuario demo
```

O comando cria a base Git com os catálogos, os rascunhos das AOPs e o primeiro usuário, de engenharia. Ele pede a senha duas vezes. O `segredos.yaml` que já estava na pasta fica como está.

```bash
uv run aopkb entrar demo
```

```bash
uv run aopkb usuario papeis demo --com-papel engenharia --com-papel operador --com-papel arquiteto --com-papel auditoria --papel engenharia
```

```bash
for aop in perfil_basico consultar_bombeiros conferir_registro_profissional analisar_empresa empresas_abertas_no_periodo; do uv run aopkb aop publicar $aop --papel arquiteto; done
```

As cinco AOPs iniciais vão para a base, cada uma num commit. As que chamam outras vêm depois delas.

```bash
uv run aopkb painel
```

O painel abre no navegador, em `http://127.0.0.1:8795`. Entre como `demo`. Tudo o que vem a seguir é pelo painel.

**O que dizer:** a estação é local, no computador de quem opera. Cada ato fica na trilha com o usuário e o papel ativo.

## 2. A primeira execução, com pausa em duas empresas (5 min)

Papel ativo: **operador**.

1. **Executar** → `cadastro.empresas/empresas_abertas_no_periodo`, versão 1. CNPJ de referência `47.658.148/0001-81`, modo **ao vivo**. Executar (J-O1).
2. A tela da execução se atualiza sozinha (J-O2). Em uns 5 segundos, a E-0001 fica **aguardando**. A empresa de prevenção a incêndio terminou pela rota dos Bombeiros. As outras duas aguardam resposta do operador, cada uma na sua chamada. **O que dizer:** um CNAE sem rota não é erro. É uma pergunta para a operação, e só aquela empresa espera.
3. Abra a pendência da **entrega rápida**: "Ajustar um passo desta chamada" (J-O7). Linha 61, a apresentação do resultado. Instrução: `Escreva uma frase com a rota, o CNAE e o resultado. Não cite a razão social nem nomes de pessoas.` Justificativa: `Microempreendedor tem o nome do titular na razão social; a apresentação não deve repetir.` **O que dizer:** o ajuste vale só para esta empresa, nesta execução. Nada é publicado.
4. Volte à pendência e responda (J-O3): rota `perfil_basico`, justificativa `Entrega rápida: sem exigência específica, segue o perfil básico.`
5. Responda a pendência do **transporte de carga**: `perfil_basico`, justificativa `Transporte municipal de carga: sem exigência específica, segue o perfil básico.`
6. Em uns 10 segundos, a E-0001 conclui. Em **Saídas**, cada empresa traz a rota, o resultado e a `apresentacao`. A da entrega rápida está em uma frase e sem nome de pessoa. As outras, não.

## 3. Da intervenção à proposta (3 min)

Ainda como **operador**, na tela da E-0001 (J-O8):

1. **Transporte de carga**: "Abrir proposta". O texto vem preenchido da resposta. Mude a mudança sugerida para `"49.30-2-01", "53.20-2-02" -> perfil_basico`, e "A que casos se aplica" para `Empresas com CNAE 49.30-2-01 ou 53.20-2-02.` Abrir. Fica a **P-0001**.
2. **Entrega rápida**: a chamada teve duas intervenções, e a tela oferece as duas origens. "Abrir proposta: do ajuste local (linha 61)". Alvo `etapa`. A mudança sugerida já é a instrução nova. Em "A que casos se aplica": `Todas as empresas.` Abrir. Fica a **P-0002**.
3. Ainda na entrega rápida: "da resposta (linha 35)", sem mudar nada. Abrir. Fica a **P-0003**, que repete parte da P-0001.
4. Em **Propostas**, encaminhe as três à curadoria.

**O que dizer:** quem opera não muda a AOP. Ele registra o que aconteceu, o que fez e o que sugere. Quem decide é o arquiteto.

## 4. Curadoria e versão 2 (5 min)

Troque o papel ativo para **arquiteto** (J-02).

1. **Propostas** (J-A6). Aprove a P-0001 (`Transporte e entrega não exigem análise especializada.`) e a P-0002 (`Vale para todas as empresas.`). Rejeite a P-0003: `Repete a P-0001.` **O que dizer:** aprovar não publica, e nem toda proposta vira regra.
2. Na P-0001: "Abrir nova versão da AOP". O editor abre a `analisar_empresa` versão 2 com a P-0001 à vista e a P-0002 listada logo abaixo (J-A2).
3. Edite duas linhas:
   - na escolha por CNAE, acrescente `"49.30-2-01", "53.20-2-02"` ao caso do perfil básico;
   - na linha 61, troque a instrução por `Escreva uma frase com a rota, o CNAE e o resultado. Não cite a razão social nem nomes de pessoas. Use só os dados recebidos.`
4. Salvar e compilar. **Comparar** (J-A3): a tela resume os dois CNAEs novos e a instrução nova, com a diferença linha a linha.
5. **Publicar** (J-A4): marque P-0001 e P-0002 e "abrir os dependentes". A confirmação mostra a assinatura, a versão anterior e quem depende dela. Publique.
6. O rascunho da `empresas_abertas_no_periodo` versão 2 abre com a chamada atualizada. Na instrução do resumo, troque `Use só os dados recebidos.` por `Cite cada empresa pelo CNAE e pela rota, nunca pela razão social nem por nomes de pessoas. Use só os dados recebidos.` A razão social de um microempreendedor é o nome dele: no ensaio, só "não cite nomes de pessoas" não bastou para o resumo. Compile e publique.

**O que dizer:** cada versão é um commit, ligado às propostas que atendeu. A E-0001 continua ligada à versão 1.

## 5. A segunda execução passa direto (3 min)

Papel ativo: **operador**.

1. **Executar** de novo, com a mesma referência, versão 2, ao vivo.
2. Em uns 3 segundos, a chamada principal fica **aguardando assistência**: o CNPJota pediu a verificação de acesso ao abrir o diretório (J-O4). **O que dizer:** o aplicativo nunca contorna uma verificação. Ele para e chama o operador.
3. Na janela do Chrome, clique em "Sou uma pessoa, continuar". No painel, na pendência: "Concluí na janela: liberar esta".
4. A E-0002 conclui **sem nenhuma pergunta**. Nas saídas, as três apresentações estão em uma frase e sem nomes de pessoas, e o resumo cita as empresas pelo CNAE.

Se a verificação pedir duas chamadas ao mesmo tempo, a tela oferece "Liberar todas".
5. **Indicadores** (J-O10): duas execuções, duas respostas e um ajuste na primeira, nenhum na segunda.

## 6. Auditoria (2 min)

Papel ativo: **auditoria**.

1. **Auditoria** → E-0001 (J-U1, J-U2). O resumo mostra o código que gravou a execução, as revisões efetivas, inclusive a do ajuste local, as três intervenções com autor e horário, e o consumo.
2. **Revisões** (J-U4): a diferença do ajuste local, com alçada e justificativa.
3. **Replay** (J-U6): todos os passos refeitos conferem. "Andar passo a passo", depois "Até pergunta": o replay vai direto à pergunta do operador, sem contatar site nem modelo.

**O que dizer:** daqui a um ano, a auditoria refaz esta execução com o que ficou gravado.

## Se perguntarem

| Assunto | Onde mostrar |
| --- | --- |
| Executar um passo de cada vez | Executar com "passo a passo" (J-O9). |
| A estação depois de um reinício | Pare o painel com uma pendência aberta e suba de novo: a pendência continua lá, e "Retomar a execução" segue (J-O5). |
| Usuários e papéis | **Estação** → Usuários, como engenharia (J-E1). |
| Catálogos, agentes e roteiros | **Catálogos**, como arquiteto ou engenharia (J-A7, J-E2, J-E4). |
| Backup e conferência | **Estação** → Backup e Conferir (J-S2, J-S3). |
| Testar o candidato antes de publicar | **Testar** no editor (J-A3). Roda no modo controlado, com dados fictícios. |
| Uma AOP nova a partir de instruções | **Rascunhos** → Novo (J-A1). O assistente pode devolver uma pergunta antes de escrever. |

## Depois da demonstração

O CNPJota pode voltar ao normal: `uv run cnpjota servir --substituir`. A estação fica com as duas execuções, as três propostas e as versões 2, como registro da demonstração.
