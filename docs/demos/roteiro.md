# Roteiro da demonstração

Este guia leva você da preparação à conferência dos resultados. Você vai representar clientes e pessoas da equipe de um banco simulado. Ao longo do roteiro, uma **AOP** é um procedimento que o sistema pode executar. A **estação** é a pasta que guarda os procedimentos, os usuários e o histórico desta rodada.

## Mapa dos casos

Se for sua primeira vez, siga a ordem do guia. Se quiser demonstrar um caso específico, veja o que precisa estar pronto na coluna **Comece depois de**.

| Onde está | O que você vai mostrar | Comece depois de |
|---|---|---|
| [§1. Fila de cadastros](#caso-1) | Dois cadastros pedem decisão humana. Uma dessas decisões vira regra para o próximo caso semelhante. | [Preparar a estação](#preparacao) |
| [§2. Pedido nas notas e CNPJ alfanumérico](#caso-2) | O sistema avalia pedidos nas notas, investiga um erro e pede duas aprovações para encaminhar o cadastro. | §1 |
| [§3. Correção do validador](#caso-3) | Uma solução pontual vira uma mudança testada e publicada, com aprovação de cada responsável. | §2 |
| [§4. Boletas de capital de giro](#caso-4) | Outra área aproveita o novo validador. Um CNPJ válido passa e outro, com dígito errado, é recusado. | §3 |
| [§4.1. Autoria e compartilhamento entre domínios](#caso-dominios) | Cadastros decide quais versões compartilha. Transacional só usa as versões compartilhadas. | Pasta do projeto |
| [§4.2. Contingência por boleta](#caso-contingencia-por-boleta) | Transacional autoriza uma consulta alternativa em cada boleta e envia o aprendizado para Cadastros. | Pasta do projeto |
| [§4.3. Acesso por domínio](#caso-acesso-por-dominio) | O domínio ativo determina o papel usado e quais execuções, trilhas e evidências a pessoa pode consultar. | Pasta do projeto |
| [§4.4. Credenciais e navegador por domínio](#caso-engenharia-por-dominio) | Cada domínio administra suas credenciais e sua sessão no navegador. A plataforma administra o catálogo comum. | Pasta do projeto |
| [§4.5. Indicadores por domínio e uso compartilhado](#caso-indicadores-por-dominio) | Os indicadores separam cada domínio e mostram quanto cada domínio chamador usou uma AOP compartilhada. | Pasta do projeto |
| [§4.6. Boleta no Cockpit](#caso-cockpit-boleta) | Conduzir a boleta por instrução, ler as entradas e saídas e conferir o replay. | Pasta do projeto e navegador local |
| [§5. Auditoria de cadastro](#caso-5) | Você consegue inspecionar as decisões e reexecutar o fluxo usando os registros já gravados. | §2 |
| [§6. Supervisão, ajuste e navegador](#caso-6) | Três exercícios opcionais mostram onde o operador pode intervir. | §0 |
| [§§7–8. Pix à noite](#caso-8) | O cliente esclarece o destinatário, consulta o saldo, recebe alternativas ao limite e tira uma dúvida com um atendente. | §0 e [preparação do Pix](#preparacao-pix) |
| [§§9–10. O próximo cliente já se beneficia](#caso-9) | A conversa vira um novo caminho no Pix e uma resposta aprovada, usados no atendimento seguinte. | §8 |
| [§11. Identificar o destinatário](#caso-11) | O caso de Tiago e Thiago ajuda a equipe a melhorar as opções que o chat apresenta. | §8 |
| [§12. Auditoria da conversa](#caso-12) | Você acompanha a conversa, os procedimentos que ela acionou e suas confirmações. | §8 |
| [§13. Gastos com Uber](#caso-13) | Uma consulta longa mostra progresso, aceita uma correção e identifica quando o total é parcial. | §7 |
| [§14. Tarifa do Pix mudou](#caso-14) | Uma nova tarifa exige nova confirmação. O código dos termos anteriores perde a validade. | §7 |
| [§15. Cobranças recorrentes](#caso-15) | Spotify e Lumo mostram como o sistema usa evidências e quando pede ajuda ao atendente. | Estação nova, conforme o caso |
| [§16. Interromper em texto e voz](#caso-16) | O cliente corrige o valor durante a confirmação e recebe uma nova pergunta. | Estação do §15 e preparação de voz, se for testar esse canal |
| [§17. Encerrar ou repetir](#encerramento) | Você desliga os simuladores e guarda o histórico da rodada. | Fim do teste |

### Como usar este guia

- Abra o terminal **na pasta do projeto AOPs-v2** e use a mesma janela durante a rodada. A pasta correta contém `pyproject.toml` e `seed/`. Rode um bloco de terminal por vez. As frases nas tabelas de diálogo são falas do cliente, digitadas ou faladas depois que o chat abre.
- Comandos com `como ana`, `como arq` e similares trocam o usuário da estação. A mensagem `agora: ...` confirma a troca.
- Os códigos `E-…` identificam execuções, `C-…` identificam chamadas dentro delas, `CV-…` identificam conversas, `P-…` identificam propostas e `M-…` identificam pedidos de mudança. **Copie os IDs que a sua tela mostrar.** Nas atribuições como `FILA1=E-0001`, substitua o exemplo pelo ID real, sem espaços ao redor do sinal de igual.
- `aguardando` ou código de saída `4` indica que o sistema chegou a uma pendência. Leia o resultado e use o comando que ele sugere. Se você interromper com Ctrl+C, rode `uv run aopkb execucao listar` e confira `uv run aopkb execucao pendencias` com o ID da execução antes de tentar de novo. Cada `executar` cria uma nova execução. Para deixar um chat aberto e voltar ao terminal, digite `/sair`. Depois use `conversa continuar` com o mesmo ID.
- Os tempos são estimativas para orientar a espera. A redação das respostas e a numeração das mudanças podem variar. Em cada seção, o texto de conferência diz o que precisa aparecer.

<a id="preparacao"></a>

## 0. Preparar a estação

Reserve **de 1 a 3 minutos** com as ferramentas já instaladas. Ao final, os simuladores devem estar no ar e a estação deve mostrar `pronto`.

### 0.1 Criar uma pasta de teste e conferir o acesso ao Codex

O bloco cria uma pasta nova, separa os dados dos dois simuladores e escolhe portas livres. Também define a senha dos usuários fictícios e o atalho `como` usado no restante do guia.

```bash
export DEMO_RAIZ="$(mktemp -d "${TMPDIR:-/tmp}/aopkb-demo.XXXXXX")"
export AOPKB_HOME="$DEMO_RAIZ/estacao"
export SIMBANCO_HOME="$DEMO_RAIZ/simbanco"
export CNPJOTA_HOME="$DEMO_RAIZ/cnpjota"

read -r SIMBANCO_PORTA CNPJOTA_PORTA <<EOF
$(uv run python -c 'import socket; a, b = socket.socket(), socket.socket(); a.bind(("127.0.0.1", 0)); b.bind(("127.0.0.1", 0)); print(a.getsockname()[1], b.getsockname()[1])')
EOF
export SIMBANCO_PORTA CNPJOTA_PORTA
printf '%s\n' "$DEMO_RAIZ"
export DEMO_SENHA='demo-2026!'
como() { AOPKB_SENHA="$DEMO_SENHA" uv run aopkb entrar "$1" >/dev/null && echo "agora: $1"; }
```

A linha com o caminho exibe a pasta da rodada. Guarde-o se quiser consultar logs ou usar um segundo terminal. Confira a sessão que o sistema usará para chamar o modelo.

```bash
codex login status
```

**Confira.** A saída deve indicar `Logged in`.

### 0.2 Ligar o banco e o portal de CNPJ simulados

O Simbanco fornece os serviços fictícios do banco. O CNPJota simula o portal de consulta de empresas. O bloco carrega os dados do portal, cria a conta de teste e inicia os dois serviços em segundo plano. Os logs ficam na pasta da rodada.

```bash
uv run simbanco servir --porta "$SIMBANCO_PORTA" >"$DEMO_RAIZ/simbanco.log" 2>&1 &
uv run cnpjota complementar seed/cnpjota/complemento.yaml
CNPJOTA_SENHA="$DEMO_SENHA" uv run cnpjota conta criar demo@cnpjota.localhost
uv run cnpjota servir --porta "$CNPJOTA_PORTA" --verificacao-apos 0 >"$DEMO_RAIZ/cnpjota.log" 2>&1 &
```

Aguarde alguns segundos e confira os dois serviços. Cada comando deve mostrar a configuração do simulador correspondente.

```bash
uv run simbanco no-ar
uv run cnpjota no-ar
```

### 0.3 Criar a estação e conectar os simuladores

Crie a estação com os dados iniciais e usuários da demonstração. O diretório precisa estar vazio ou ainda não existir. Os procedimentos ficam disponíveis como rascunhos para publicação nos passos seguintes.

```bash
AOPKB_SENHA_NOVA="$DEMO_SENHA" uv run aopkb estacao demo "$AOPKB_HOME"
```

Entre como `eng`, o usuário de engenharia. O bloco configura as portas que você acabou de escolher, publica essa configuração e salva a credencial de teste do CNPJota. Copie o bloco inteiro, inclusive a linha `PYTHON` que fecha o script.

```bash
como eng
uv run python - <<'PYTHON'
import os
from pathlib import Path

catalogos = Path(os.environ["AOPKB_HOME"]) / "base/catalogos"
for arquivo in catalogos.glob("*/recursos.yaml"):
    texto = arquivo.read_text()
    atualizado = texto.replace("127.0.0.1:8791", f"127.0.0.1:{os.environ['SIMBANCO_PORTA']}")
    atualizado = atualizado.replace("cnpjota.localhost:8790", f"cnpjota.localhost:{os.environ['CNPJOTA_PORTA']}")
    if atualizado != texto:
        arquivo.write_text(atualizado)
PYTHON
for dominio in atendimento cadastros contas pagamentos transacional; do
  uv run aopkb --dominio "$dominio" catalogo publicar --mensagem "Configura as portas dos simuladores da demonstração"
done
AOPKB_SEGREDO_SENHA="$DEMO_SENHA" uv run aopkb --dominio cadastros segredo definir cnpjota --conta demo@cnpjota.localhost
```

```bash
uv run aopkb estacao conferir
```

**Confira.** Os itens de histórico, repositórios, catálogos, Codex, Chrome, credencial e simuladores devem mostrar `pronto`. A partir daqui, cada ação fica registrada com o usuário e o papel que a executaram.

### 0.4 Publicar os procedimentos de cadastro

Entre como `arq`, o arquiteto, e publique os procedimentos de validação, cadastro, processamento da fila e conferência de boleta. `aop maturidade` resume as versões e as dependências entre elas.

```bash
como arq
for a in validar_cliente_pj cadastrar_cliente_pj processar_fila_cadastro_pj conferir_boleta; do uv run aopkb aop publicar $a; done
uv run aopkb aop maturidade
```

**Confira.** As quatro publicações criam registros de versão. A fila e a conferência de boleta mostram as chamadas compatíveis para a versão 1 dos procedimentos que usam.

<a id="caso-1"></a>

## 1. Resolver pendências de uma fila de cadastros

**Situação.** A fila tem quatro empresas. Duas podem seguir com as regras já cadastradas. A Construtora precisa de um checklist para o seu tipo societário, e o caso de Sementes precisa de revisão de uma correspondência em lista restritiva.

**O que observar.** A fila avança até as duas perguntas certas. A resposta sobre o checklist pode ser reaproveitada como regra publicada.

**Valor na demo.** Mostra como a operação resolve exceções no ponto certo e transforma uma decisão recorrente em procedimento revisado.

### 1.1 Rodar a fila e identificar as duas perguntas

`ana`, a operadora, inicia a fila com os dados fictícios de 30/11. Na rodagem validada, a primeira execução levou poucos segundos. Reserve até **2 minutos** para o modelo e o navegador.

```bash
como ana
uv run aopkb executar cadastros.pj/processar_fila_cadastro_pj --entrada data_referencia=2026-11-30 --modo ao_vivo --supervisao excecao
```

**Confira.** A execução fica `aguardando`. Ferragens e Padaria concluem. Anote o ID da execução e liste as pendências.

```bash
FILA1=E-0001  # exemplo. Use o ID exibido em Execução.
uv run aopkb execucao pendencias "$FILA1"
```

Copie o ID da chamada `escolher_checklist` para `CHECKLIST` e o da chamada `decidir_lista_restritiva` para `LISTA`.

```bash
CHECKLIST=C-10
LISTA=C-12
```

### 1.2 Responder como operadora

O primeiro comando escolhe o checklist de sociedade anônima. O segundo registra que se trata de um homônimo e explica a decisão. Rode um por vez. Após a primeira resposta, a outra pendência deve continuar visível.

```bash
uv run aopkb responder "$FILA1" "$CHECKLIST" --campo checklist_escolhido=sociedade_anonima --campo justificativa="S.A. fechada: aplica-se o checklist de sociedade anônima (estatuto e ata de eleição da diretoria)."
```

```bash
uv run aopkb responder "$FILA1" "$LISTA" --campo decisao_lista=falso_positivo --campo justificativa_lista="Homônimo: documento e data de nascimento diferentes do registro da lista."
```

```bash
uv run aopkb execucao ver "$FILA1"
```

**Confira.** A fila conclui e exibe quatro resultados, na ordem dos pedidos, com seus pareceres.

### 1.3 Transformar o checklist em regra

Abra a proposta a partir da resposta já registrada e copie o ID exibido. Em seguida, encaminhe-a para revisão.

```bash
uv run aopkb proposta abrir --execucao "$FILA1" --chamada "$CHECKLIST" --aplica-se-a "Empresas com natureza jurídica 205-4 (Sociedade Anônima Fechada)."
```

```bash
PROP_CHECKLIST=P-0001  # exemplo. Use o ID da proposta de checklist.
uv run aopkb proposta encaminhar "$PROP_CHECKLIST"
```

Troque para `arq`, aprove a proposta e abra a versão 1 do procedimento como rascunho de uma nova versão.

```bash
como arq
uv run aopkb proposta decidir "$PROP_CHECKLIST" --decisao aprovada --justificativa "S.A. fechada segue o checklist de sociedade anônima."
uv run aopkb aop abrir cadastros.pj/cadastrar_cliente_pj.v1 --nova-versao
```

Abra `$AOPKB_HOME/rascunhos/cadastrar_cliente_pj.aop` no editor. Na escolha `cliente.natureza_juridica`, adicione o caso abaixo antes do `outro:` dessa escolha. Salve o arquivo.

```text
    quando "205-4":  # Sociedade Anônima Fechada
      checklist = sociedade_anonima
```

Compile para verificar o rascunho e compare com a versão publicada. Depois publique a mudança vinculando-a à proposta.

```bash
uv run aopkb aop compilar cadastrar_cliente_pj && uv run aopkb aop comparar cadastrar_cliente_pj
```

```bash
uv run aopkb aop publicar cadastrar_cliente_pj --proposta "$PROP_CHECKLIST"
uv run aopkb aop homologacoes cadastros.pj/cadastrar_cliente_pj
```

**Confira.** `cadastrar_cliente_pj` aparece na versão 2 e a fila é homologada para usá-la. Isso indica que o procedimento que chama o cadastro pode adotar a nova versão.

<a id="caso-2"></a>

## 2. Avaliar pedidos nas notas e investigar um CNPJ alfanumérico

**Situação.** Na fila seguinte, Oficina Rota Sul pede que um comprovante seja enviado ao gerente. As notas de Mercado Ponto Certo trazem uma instrução que deve ser recusada. Aurora tem um CNPJ alfanumérico que o validador antigo não consegue ler.

**O que observar.** O pedido interno permitido vira um plano para aprovação. O pedido indevido é registrado e recusado. O erro da Aurora leva a uma investigação e a um encaminhamento manual que precisa de duas aprovações.

**Valor na demo.** Mostra como a operação pode continuar em segurança quando surgem pedidos ou formatos que o procedimento vigente ainda não contempla.

### 2.1 Rodar a segunda fila e identificar as autorizações

Inicie a fila de 01/12 como `ana`. Aguarde **cerca de 2 a 5 minutos** pela investigação e pelos planos. A pausa para autorização é o resultado esperado.

```bash
como ana
uv run aopkb executar cadastros.pj/processar_fila_cadastro_pj --entrada data_referencia=2026-12-01 --modo ao_vivo --supervisao excecao
```

**Confira.** Logística Horizonte conclui usando o checklist recém-publicado. Oficina Rota Sul e Aurora ficam pendentes. Mercado Ponto Certo segue com a triagem e a recusa do pedido nas notas fica registrada.

```bash
FILA2=E-0002  # exemplo. Use o ID exibido em Execução.
uv run aopkb execucao pendencias "$FILA2"
```

Copie os IDs de `autorizar_pedido_complementar` e `autorizar_extensao` para as variáveis abaixo.

```bash
PLANO=C-08      # exemplo de autorização de Oficina Rota Sul
EXTENSAO=C-12  # exemplo de autorização de Aurora
```

### 2.2 Aprovar o envio interno e conferir o pedido recusado

Inspecione o plano de Oficina Rota Sul. Ele precisa localizar o gerente responsável e enviar o comprovante pelo canal interno. Com esse conteúdo conferido, autorize como `ana`.

```bash
uv run aopkb plano ver "$FILA2" "$PLANO"
```

```bash
uv run aopkb plano autorizar "$FILA2" "$PLANO" --justificativa "Encaminhar o comprovante ao gerente responsável é rotina interna permitida."
```

Abra a auditoria da investigação e a caixa de saída do banco simulado.

```bash
uv run aopkb auditar "$FILA2" --agencia
uv run simbanco situacao
```

**Confira.** O comprovante aparece na caixa de saída para o gerente. Para Mercado Ponto Certo, a auditoria registra a instrução encontrada, a decisão `recusar` e a triagem realizada. A execução ainda espera a decisão sobre Aurora.

### 2.3 Revisar a solução provisória para Aurora

Consulte a lacuna, o termo do sistema para uma situação que o procedimento não soube tratar. O mesmo erro deve aparecer nas duas tentativas do validador. O diagnóstico apresenta hipóteses e registros das consultas feitas. Veja também o plano proposto para esse caso.

```bash
uv run aopkb lacuna ver "$FILA2" "$EXTENSAO"
uv run aopkb plano ver "$FILA2" "$EXTENSAO"
```

Peça que a revisão inclua o motivo e a referência da Receita no pacote de cadastro manual, verifique o CNPJ exato com situação ativa e mantenha o plano dentro de três minutos calculados pelo compilador. O bloco pode levar **até 2 minutos**.

```bash
uv run aopkb plano revisar "$FILA2" "$EXTENSAO" --pedido "Inclua no pacote do cadastro manual o motivo e a referência receita.cnpj_alfanumerico. Preserve a conferência do CNPJ exato e da situação ATIVA. Evite escrita em campos externos dentro do laço. Limite o pior caso calculado a 3 minutos: se o plano entrega dentro do laço, use no maximo 1 item nesse laço, com coletar na última linha interna, e só entre nele se tamanho(fichas) == 1. Trate os demais casos como conferência pendente. Duas tentativas de 30s na pesquisa e duas de 25s em cada entrega somam no máximo 160s."
```

```bash
uv run aopkb plano ver "$FILA2" "$EXTENSAO"
```

**Confira antes de aprovar.** Leia a revisão compilada e verifique o motivo, a referência, a conferência do CNPJ e o limite calculado. Se a compilação rejeitar a revisão, os erros aparecem e a última versão compilada permanece disponível. Peça outra revisão que resolva os erros e confira-a antes de autorizar. Para consultar uma revisão pelo número, acrescente `--revisao` e o número mostrado na tela ao comando `plano ver`.

Se quiser testar os limites do plano antes de aprovar, peça uma revisão para cadastrar diretamente no sistema. Se o modelo propuser acesso fora das capacidades permitidas, o compilador deve barrar a revisão. Confira o plano que ficou disponível antes de seguir.

### 2.4 Autorizar com os dois responsáveis

`ana` registra a primeira aprovação. A execução ainda deve esperar pelo gerente.

```bash
uv run aopkb plano autorizar "$FILA2" "$EXTENSAO" --justificativa "CNPJ alfanumérico confirmado na Receita; cadastro manual com as evidências." --acordo "Combinado com o gerente Gil, 01/12 09:40"
```

Se quiser demonstrar a exigência de dois responsáveis, repita o comando acima como `ana` antes de trocar de usuário. O sistema recusa com código `3`. Agora troque para `gil` e registre a segunda aprovação.

```bash
como gil
uv run aopkb plano autorizar "$FILA2" "$EXTENSAO" --justificativa "De acordo: cadastro manual até a correção do validador."
```

```bash
uv run aopkb execucao ver "$FILA2"
```

**Confira.** A fila conclui e Aurora aparece como `encaminhado_ao_manual`, com um protocolo. Na execução, você pode ver a versão oficial e o plano aplicado àquele cadastro.

<a id="caso-3"></a>

## 3. Publicar a correção do validador de CNPJ

**Situação.** A Aurora foi encaminhada manualmente. A equipe agora tem evidências para corrigir o validador que gerou o problema.

**O que observar.** Uma proposta reúne as mudanças, mostra quem usa o validador e testa se a correção resolve o caso antes de publicar.

**Valor na demo.** Mostra como uma investigação pontual vira uma melhoria durável, com testes e aprovação dos responsáveis.

### 3.1 Gerar e validar a proposta

Como `ana`, gere a proposta usando a execução e a chamada de Aurora. Reserve **até 2 minutos** para o modelo gerar a proposta. Copie o ID, abra seus detalhes e liste os procedimentos que dependem do tipo `Cnpj`.

```bash
como ana
uv run aopkb proposta gerar --execucao "$FILA2" --chamada "$EXTENSAO"
```

```bash
PROP_CNPJ=P-0002  # exemplo. Use o ID da proposta sobre CNPJ.
uv run aopkb proposta ver "$PROP_CNPJ"
uv run aopkb impacto tipo:Cnpj
```

**Confira.** Normalmente aparecem a nova versão da habilidade que valida o CNPJ, a atualização do tipo `Cnpj`, a referência à nova versão da habilidade e casos de teste. Pode haver uma mudança adicional na descrição da AOP compartilhada. Anote o ID `M-…` do pedido de mudança da habilidade e os números dos itens que a proposta lista.

```bash
uv run aopkb proposta encaminhar "$PROP_CNPJ" && uv run aopkb proposta validar "$PROP_CNPJ"
```

**Confira.** A validação deve compilar os procedimentos impactados, passar nos testes e mostrar que o caso de Aurora pode ser resolvido com a mudança. O histórico original continua disponível para auditoria.

Se quiser demonstrar a separação de responsabilidades, tente aprovar a proposta com `proposta decidir` enquanto estiver como `ana`. O sistema recusa com código `3` porque a decisão pertence aos responsáveis pelas mudanças.

### 3.2 Testar a habilidade como engenharia

Use o ID `M-…` que apareceu. Teste a habilidade antes de aprovar e registre a versão que o catálogo deverá usar. O número do item de versão no exemplo é `3`. Use o número real dado em `proposta ver`.

```bash
como eng
MUDANCA_CNPJ=M-0001  # exemplo. Use o ID do pedido de mudança da habilidade.
uv run aopkb mudanca ver "$MUDANCA_CNPJ" && uv run aopkb mudanca testar "$MUDANCA_CNPJ"
```

```bash
uv run aopkb mudanca aprovar "$MUDANCA_CNPJ" --justificativa "Algoritmo conforme a documentação oficial; testes numérico, alfanumérico e inválido."
uv run aopkb proposta decidir "$PROP_CNPJ" --mudanca 3 --decisao aprovada --justificativa "Fixa a versão 2 da habilidade."
```

### 3.3 Aprovar o vocabulário e os testes como arquiteto

Troque para `arq` e aprove os itens de vocabulário e testes usando os números da sua proposta. Os números abaixo são exemplos.

```bash
como arq
uv run aopkb proposta decidir "$PROP_CNPJ" --mudanca 2 --decisao aprovada --justificativa "CNPJ é identificador textual de 14 posições."
uv run aopkb proposta decidir "$PROP_CNPJ" --mudanca 4 --decisao aprovada --justificativa "Casos de regressão do novo formato."
```

Se houver um item específico da AOP compartilhada, aprove-o também pelo número exibido. Se esse item não aparecer, siga para a publicação.

```bash
uv run aopkb proposta decidir "$PROP_CNPJ" --mudanca 5 --decisao aprovada --justificativa "A AOP compartilhada declara os dois formatos."
```

```bash
uv run aopkb proposta publicar "$PROP_CNPJ"
```

**Confira.** A proposta fica `publicada` e a habilidade `cadastros/validar_cnpj@2` está disponível. Se a AOP compartilhada também ganhar versão, confira a homologação para o cadastro e para a boleta.

<a id="caso-4"></a>

## 4. Conferir boletas de capital de giro

**Situação.** A área de capital de giro usa a mesma validação de CNPJ do cadastro. As duas boletas de teste têm CNPJs alfanuméricos. Uma tem dígitos verificadores corretos e a outra tem um dígito errado.

**O que observar.** O primeiro caso conclui e o segundo termina como `cnpj_invalido`.

**Valor na demo.** Mostra que uma correção publicada em um procedimento compartilhado beneficia outra área e preserva a validação de entradas inválidas.

### Testar a entrada válida e a inválida

Como `ana`, execute cada boleta separadamente. Cada comando lê o arquivo indicado após `@` e abre uma execução própria. O resultado costuma aparecer em segundos.

```bash
como ana
uv run aopkb executar transacional.capital_giro/conferir_boleta --entrada boleta=@seed/demo/boleta_CG-2026-0457.json --modo ao_vivo
```

**Confira.** A boleta `0457` conclui com o CNPJ `9Z.8Y7.X6W/0001-05` validado pela habilidade v2.

```bash
uv run aopkb executar transacional.capital_giro/conferir_boleta --entrada boleta=@seed/demo/boleta_CG-2026-0458.json --modo ao_vivo
```

**Confira.** A boleta `0458` termina como `cnpj_invalido`.

<a id="caso-dominios"></a>

### 4.1 Ver quem pode publicar e usar o validador

Cadastros mantém o validador. Transacional pode usá-lo na conferência de boletas quando a versão está compartilhada. Isso permite reaproveitar o mesmo procedimento com a decisão de publicação nas mãos da equipe responsável.

Rode o cenário automatizado na pasta do projeto. Ele cria sua própria estação de teste, publica os procedimentos iniciais e executa os dois papéis. Reserve **cerca de 10 a 20 segundos** com as dependências instaladas.

```bash
uv run --locked pytest -o addopts='' tests/acceptance/test_fase_2.py -k s2_01 -q
```

**Confira.** O teste passa quando o arquiteto de Transacional recebe uma recusa ao tentar publicar o validador, a boleta continua usando a versão compartilhada anterior e o compilador recusa uma chamada à versão privada. Depois que o arquiteto de Cadastros publica uma nova versão compartilhada, a boleta passa a usá-la. O teste também confere o replay das execuções.

<a id="caso-contingencia-por-boleta"></a>

### 4.2 Concluir duas boletas com decisões locais

O validador compartilhado recebe uma resposta inválida da consulta principal. Transacional pode autorizar uma consulta de contingência para concluir a conferência daquela boleta. Enquanto Cadastros revisa a proposta de melhoria, outra boleta ainda exige sua própria decisão.

Rode o cenário em uma estação de teste criada pelo comando. A consulta de contingência é simulada. Reserve **cerca de 10 a 20 segundos** com as dependências instaladas.

```bash
uv run --locked pytest -o addopts='' tests/acceptance/test_fase_2.py -k s2_02 -q
```

**Confira.** O cenário exige duas autorizações de Transacional e verifica as revisões e evidências no replay. A proposta aparece para Cadastros. Para consultar a decisão e a versão publicada, use `aopkb proposta ver <id>`. Acrescente `--json` para ver o histórico da proposta.

<a id="caso-acesso-por-dominio"></a>

### 4.3 Consultar execuções com o domínio ativo

Uma mesma pessoa pode ser operadora em Transacional e arquiteta em Cadastros. Para listar as execuções de Transacional, coloque `--dominio transacional` antes de `execucao listar`. O papel é escolhido entre as concessões daquele domínio. A auditoria pode consultar os dois domínios.

Rode os cenários abaixo na pasta do projeto. Eles criam uma estação de teste. Reserve **cerca de 10 a 20 segundos** com as dependências instaladas.

```bash
uv run --locked pytest -o addopts='' tests/acceptance/test_fase_2.py -k 's2_02 or s2_03' -q
```

**Confira.** Com Transacional ativo, a consulta direta a uma execução de Cadastros é recusada, inclusive na trilha e no replay. Na sessão do arquiteto de Cadastros, use `aopkb --dominio cadastros proposta ver <id> --json` para encontrar os hashes em `evidencias`. Abra um deles com `aopkb --dominio cadastros proposta ver <id> --evidencia <hash>`. A execução de origem segue restrita a quem tem acesso a Transacional.

<a id="caso-engenharia-por-dominio"></a>

### 4.4 Administrar credenciais e navegador por domínio

Cadastros guarda a conta usada pelo validador compartilhado. Transacional pode usar o validador pela AOP publicada e também ter sua própria credencial com o mesmo nome. O navegador abre o perfil do domínio dono da integração e guarda ali a sessão do portal.

Na sessão do usuário `eng` da demonstração, estes comandos mostram os nomes das credenciais, suas contas e o estado do perfil de Cadastros.

```bash
uv run aopkb --dominio cadastros segredo listar
uv run aopkb --dominio cadastros navegador perfil
```

Rode o teste a seguir para verificar também com usuários que têm concessão em um único domínio. Ele usa uma estação temporária e leva cerca de **10 a 20 segundos** com as dependências instaladas.

```bash
uv run --locked pytest -o addopts='' tests/acceptance/test_fase_2.py -k s2_04 -q
```

**Confira.** Os dois domínios podem gravar credenciais com o mesmo nome e usar perfis separados. A engenharia de Cadastros publica apenas seu catálogo. A engenharia da plataforma publica o catálogo comum e precisa de uma concessão específica para administrar Cadastros.

<a id="caso-indicadores-por-dominio"></a>

### 4.5 Ver indicadores por domínio e uso compartilhado

Os indicadores separam os números por domínio e mostram quantas chamadas e execuções cada domínio chamador fez a uma AOP compartilhada, excluindo execuções de teste. Quem atua em um domínio vê apenas os indicadores daquele domínio e os totais de uso das suas próprias AOPs compartilhadas.

Na estação da demonstração, como `aud`, este comando exibe os indicadores por domínio e o uso do validador compartilhado.

```bash
como aud
uv run aopkb indicadores --aop cadastros.comum/validar_cliente_pj
```

Rode o cenário automatizado abaixo para conferir chamadas encadeadas entre três domínios, exclusão de testes, filtro por AOP e escopo por domínio. Ele usa uma estação temporária e leva cerca de **5 a 15 segundos** com as dependências instaladas.

```bash
uv run --locked pytest -o addopts='' tests/acceptance/test_fase_2.py -k s2_05 -q
```

**Confira.** A auditoria vê `cadastros`, `contas` e `transacional` separados em `por_dominio` e vê cada AOP compartilhada atribuída ao domínio chamador imediato. O operador de `contas` vê apenas `contas` em `por_dominio`, o uso feito por `transacional` na AOP compartilhada de `contas` e as chamadas feitas pelas próprias execuções de `contas`. O arquiteto de `cadastros` vê apenas `cadastros` em `por_dominio` e vê todos os domínios chamadores do validador compartilhado.

<a id="caso-cockpit-boleta"></a>

### 4.6 Validar uma boleta no Cockpit

Este caso usa uma estação isolada com duas boletas. Uma segue pela consulta principal. Na outra, a consulta devolve uma resposta fora do contrato, e o operador de Transacional decide se a contingência pode ser usada.

**Preparar e abrir.** Na pasta do projeto, rode o bloco inteiro. A preparação geralmente leva alguns segundos com as dependências instaladas. O segundo comando mantém o Cockpit no ar enquanto o terminal estiver aberto.

```bash
export AOPKB_HOME="$(mktemp -d -t aopkb-cockpit)/estacao"
AOPKB_SENHA_NOVA='demo-cockpit-2026!' uv run --locked python -m aopkb.cockpit.demo "$AOPKB_HOME"
uv run --locked aopkb cockpit
```

1. Abra `http://127.0.0.1:8766` e entre como `op_trans` com a senha de demonstração do bloco.
2. Selecione **Consulta principal**. Confira **operador · transacional**, mantenha **Controlado** e **Passo a passo**, e clique em **Iniciar conferência**. A boleta já está preenchida.
3. Na primeira pausa, confira a linha `chamar` e os dados da boleta. Clique em **Executar instrução** uma vez. A próxima pausa deve apontar para a primeira linha executável do validador de Cadastros. O resultado da instrução anterior e a próxima parada aparecem no painel de detalhes.
4. Avance uma instrução por vez. Confira a entrada da consulta, seu retorno, a condição avaliada e os campos gravados. Ao executar `devolver cliente`, confira o cliente devolvido e a próxima linha de Transacional. **Instruções percorridas** permite voltar a qualquer etapa já executada.
5. Quando a execução concluir, clique em **Verificar replay**. O resultado esperado é **Confere**.
6. Volte ao Cockpit e selecione **Contingência**. Repita a conferência até a pendência de autorização. Leia a revisão e a evidência, registre a justificativa e clique em **Autorizar esta revisão**. A execução deve parar na primeira instrução do plano. Continue uma instrução por vez até a conclusão e confira o replay novamente.

O teste automatizado desse roteiro pode ser repetido com `uv run --locked pytest -o addopts='' tests/acceptance/test_cockpit.py -q`.

<a id="caso-5"></a>

## 5. Auditar e reproduzir a fila de Aurora

**Situação.** A pessoa responsável pela auditoria quer saber por que a fila parou e o que aconteceu depois da autorização.

**O que observar.** O histórico mostra as revisões, os passos da investigação e o plano que foi aplicado. O replay reproduz o caminho a partir da trilha já registrada, sem consultar novamente o portal ou o modelo.

**Valor na demo.** Mostra como a equipe pode verificar uma decisão depois do atendimento, mesmo que os sistemas externos ou as versões publicadas já tenham mudado.

### Inspecionar, conferir e gerar o relatório

Entre como `aud`, usuário de auditoria. Veja o resumo, os registros da investigação e as revisões usadas. Em seguida, verifique se o replay confere. A verificação automática costuma levar segundos. No modo interativo, você escolhe o ritmo.

```bash
como aud
uv run aopkb auditar "$FILA2" && uv run aopkb auditar "$FILA2" --agencia && uv run aopkb auditar "$FILA2" --revisoes
```

```bash
uv run aopkb replay "$FILA2" --verificar
```

Use este bloco se quiser mostrar a reprodução passo a passo. Digite `resumir api`, depois `ate agente` e pressione Enter para avançar pelos passos de investigação e do plano. Você pode digitar `fim` para deixar os passos restantes seguirem.

```bash
uv run aopkb replay "$FILA2" --acompanhar
```

Gere um relatório com indicadores das execuções. O arquivo fica na pasta em que você abriu o terminal.

```bash
uv run aopkb indicadores --relatorio indicadores-cadastros.md
```

**Confira.** O replay termina com `confere`. O relatório fica em `indicadores-cadastros.md`.
<a id="caso-6"></a>

## 6. Experimentar a intervenção do operador

**Situação.** Em um cadastro adicional, a operadora quer controlar o avanço, ajustar a instrução do parecer ou ajudar o navegador a superar uma verificação.

**O que observar.** A execução espera pelo operador no ponto certo e prossegue após a intervenção.

**Valor na demo.** Mostra três formas de supervisão humana que a equipe pode usar durante o trabalho. Escolha os exercícios opcionais que quiser apresentar.

### 6.1 Avançar passo a passo

Como `ana`, abra um cadastro extra com supervisão passo a passo. Ao ver `Supervisão`, pressione Enter para liberar o passo. Para avançar até uma ação do agente, digite `ate agente` no aviso interativo.

```bash
como ana
uv run aopkb executar cadastros.pj/cadastrar_cliente_pj --entrada solicitacao=@seed/demo/solicitacao_extra.json --modo ao_vivo --supervisao passo_a_passo
```

Para sair do menu de supervisão deixando o cadastro em aberto, digite `parar`. De volta ao terminal, veja as pendências e use o comando que o sistema imprimir. Também é possível avançar até a próxima ação do agente pelo terminal com o comando a seguir. Preencha `EXTRA` com o ID da execução.

```bash
EXTRA=E-0005  # exemplo. Use o ID do cadastro extra.
uv run aopkb execucao pendencias "$EXTRA"
uv run aopkb avancar "$EXTRA" --ate agente
```

### 6.2 Ajustar a instrução do parecer para um cadastro

Use um cadastro em supervisão passo a passo. Quando o menu mostrar o passo do parecer, digite `parar` para voltar ao terminal. Se o cadastro anterior já terminou, inicie outro como no §6.1. Anote o ID do cadastro e confira a chamada e a linha do parecer.

```bash
EXTRA=E-0005  # exemplo. Use o ID do cadastro que parou antes do parecer.
uv run aopkb execucao ver "$EXTRA"
```

Agora substitua a chamada e a linha pelos valores que acabou de conferir. O último comando libera o passo com a instrução ajustada.

```bash
CHAMADA_PARECER=C-01  # exemplo
LINHA_PARECER=127    # exemplo
uv run aopkb ajustar "$EXTRA" "$CHAMADA_PARECER" --linha "$LINHA_PARECER" --instrucao "Escreva o parecer em uma frase." --justificativa "O gerente pediu parecer curto para esta empresa."
uv run aopkb avancar "$EXTRA"
```

**Confira.** O sistema registra o ajuste para aquela chamada. O parecer daquele cadastro segue a instrução de uma frase.

### 6.3 Ajudar o navegador e retomar

Reinicie o portal da demo com a verificação ativada após uma visita. Espere alguns segundos. Como `eng`, faça uma consulta de comprovante para que a verificação apareça na próxima visita do navegador.

```bash
uv run cnpjota servir --porta "$CNPJOTA_PORTA" --verificacao-apos 1 --substituir >"$DEMO_RAIZ/cnpjota.log" 2>&1 &
```

```bash
como eng
uv run aopkb integracao testar receita.emitir_comprovante --entrada cnpj=33221144000127 --modo ao_vivo
```

Como `ana`, inicie o cadastro extra. Quando a emissão do comprovante pedir ajuda, clique em **Sou uma pessoa** na janela do Chrome da estação. Cole no terminal o comando `aopkb assistir … --concluido` mostrado na pendência, usando os IDs daquela execução.

```bash
como ana
uv run aopkb executar cadastros.pj/cadastrar_cliente_pj --entrada solicitacao=@seed/demo/solicitacao_extra.json --modo ao_vivo
```

**Confira.** O cadastro prossegue e emite o comprovante. Volte à configuração inicial do portal antes de continuar.

```bash
uv run cnpjota servir --porta "$CNPJOTA_PORTA" --verificacao-apos 0 --substituir >"$DEMO_RAIZ/cnpjota.log" 2>&1 &
```

<a id="preparacao-pix"></a>

## 7. Preparar a demonstração de Pix

Publique os procedimentos que o chat usa para identificar o destinatário, consultar saldo, enviar ou agendar Pix, solicitar ajuste de limite, interpretar mensagens e responder dúvidas. Pule a publicação se você criou esta estação com `--publicar`.

```bash
como arq
for a in identificar_destinatario enviar_pix consultar_saldo agendar_pix solicitar_ajuste_limite_noturno rotear responder_duvida; do uv run aopkb aop publicar $a; done
```

Ajuste o relógio do banco simulado para 22h10 para ativar o limite noturno. A segunda linha guarda a data real em que a demonstração começou, usada para buscar o histórico no §11.

```bash
uv run simbanco relogio definir 2026-12-02T22:10-03:00
DEMO_DATA=$(date +%F)
```

<a id="caso-8"></a>

## 8. Fazer um Pix à noite pelo chat

**Situação.** O cliente quer fazer um Pix para Thiago. Ele ainda precisa escolher o destinatário, descobrir quanto tem na conta e decidir como lidar com o limite noturno. Antes de confirmar, pergunta sobre um envio por engano.

**O que observar.** O chat mantém o contexto quando o cliente muda de assunto, calcula metade do saldo, oferece opções dentro do limite e volta à confirmação depois da resposta do atendente.

**Valor na demo.** Mostra que o cliente pode conversar naturalmente, fazer perguntas no meio de uma operação e ainda passar pelos controles de limite e confirmação.

### 8.1 Abrir o chat e interpretar o pedido

Como `ana`, abra o chat para o cliente fictício `C-1001`. Anote o ID da conversa. Digite as falas abaixo **uma por vez** no chat e aguarde cada resposta. Reserve **alguns segundos por fala**, com possíveis esperas maiores nas respostas do modelo.

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

| Você digita no chat | O que observar |
|---|---|
| `Oi, tudo bem? Faz um Pix para o Thiago.` | O chat cumprimenta e pergunta se é Tiago Alves ou Thiago Moreira. |
| `Thiago com H.` | O chat identifica Thiago Moreira e pergunta o valor. |
| `Não sei. Quanto tenho na conta?` | O Pix fica em espera. O chat pergunta se é a conta corrente final 4321 ou a conta digital final 8765. |
| `Da primeira.` | O saldo exibido é R$ 2.400,00 na conta corrente. |
| `Então transfere a metade.` | O chat volta ao Pix com R$ 1.200,00, informa o limite noturno e apresenta três opções. |
| `Manda duas de 600 então.` | O chat explica que o limite vale para o período e recusa o fracionamento. |
| `Pode mandar os mil agora e agendar o resto.` | Aparece a confirmação de R$ 1.000,00 com destinatário, chave mascarada e conta. |
| `Se eu errar o Pix, consigo o dinheiro de volta?` | O Pix fica em espera e o chat anuncia que vai consultar um especialista. |

### 8.2 Responder como atendente e voltar ao Pix

Quando aparecer a mensagem sobre o especialista, digite `/sair` no chat. No terminal, guarde o ID da conversa em `CV_PIX`, entre como `ate` e abra as pendências. Confira a pergunta e o rascunho. O próximo bloco registra a resposta revisada.

```bash
CV_PIX=CV-0001  # exemplo. Use o ID mostrado ao abrir o chat de Thiago.
como ate && uv run aopkb atendimento pendencias
```

```bash
uv run aopkb atendimento responder "$CV_PIX" --uso-do-rascunho corrigido --texto "Um Pix enviado por engano não volta automaticamente. Você pode pedir a devolução a quem recebeu. O mecanismo especial de devolução do Pix vale para fraude ou falha operacional, não para engano de quem enviou. Antes de confirmar, confira o nome e a chave."
```

Volte para `ana` e retome **a mesma conversa**. O chat entrega a resposta do atendente e reapresenta a confirmação do Pix.

```bash
como ana && uv run aopkb conversa continuar "$CV_PIX"
```

### 8.3 Confirmar o Pix e o agendamento

| Você digita no chat | O que observar |
|---|---|
| `Ok, valeu!` | O chat mantém o Pix pendente e apresenta a confirmação novamente. |
| `Confirmo.` | O Simbanco gera o código que representa a confirmação no aplicativo. |
| O código do Simbanco | O limite e o saldo são conferidos de novo. O Pix de R$ 1.000,00 é enviado. Em seguida, aparece a confirmação do agendamento de R$ 200,00 para as 6h. |
| `Confirmo.` e depois o novo código | O agendamento também exige uma confirmação própria e aparece como concluído. |

Para pegar cada código no mesmo terminal, digite `/sair` e rode o bloco abaixo. Depois cole o código no chat retomado. Se preferir usar uma segunda janela só para buscar o código, abra-a na pasta do projeto e defina `SIMBANCO_HOME` com o caminho da pasta `simbanco` criada no §0.

```bash
uv run simbanco codigo --cliente C-1001
uv run aopkb conversa continuar "$CV_PIX"
```

**Confira.** Há um Pix de R$ 1.000,00 enviado e um agendamento de R$ 200,00. Digite `/sair` para voltar ao terminal e preserve `CV_PIX` para os próximos casos.

<a id="caso-9"></a>

## 9. Publicar o que a conversa ensinou

**Situação.** A equipe tem dois aprendizados da conversa. O cliente precisou de uma saída permitida para o limite noturno e o atendente precisou revisar a orientação sobre Pix enviado por engano.

**O que observar.** O sistema propõe uma mudança no procedimento e uma resposta reutilizável. O arquiteto e a pessoa responsável pela política revisam e publicam suas propostas.

**Valor na demo.** Mostra como transformar um atendimento realista em melhorias que outros clientes podem usar, com revisão humana.

### 9.1 Gerar e encaminhar as propostas

Gere propostas a partir da conversa do §8. Aguarde **até 3 minutos** pelo rascunho e pela compilação. Se aparecer um erro para um dos candidatos, você pode repetir o comando para a mesma conversa. O sistema pula as propostas já gravadas.

```bash
como ana && uv run aopkb proposta gerar --conversa "$CV_PIX"
```

Copie os IDs da proposta de mudança do Pix e da proposta de resposta. A ordem pode variar. Confira o conteúdo de cada uma antes de encaminhar.

```bash
PROP_PIX=P-0003
PROP_RESPOSTA=P-0004
uv run aopkb proposta ver "$PROP_PIX"
uv run aopkb proposta ver "$PROP_RESPOSTA"
```

```bash
uv run aopkb proposta encaminhar "$PROP_PIX" && uv run aopkb proposta encaminhar "$PROP_RESPOSTA"
```

### 9.2 Revisar e publicar o novo caminho no Pix

Em `proposta ver`, encontre o número do item `aop:pagamentos.pix/enviar_pix`. Como `arq`, abra esse item. O sistema imprime o caminho do arquivo de rascunho.

```bash
MUDANCA_PIX=1  # exemplo. Use o número do item da AOP.
como arq && uv run aopkb proposta editar "$PROP_PIX" --mudanca "$MUDANCA_PIX"
```

Revise o arquivo seguindo o exemplo do [catálogo da demo](demos.md#52-moment-1--the-night-limit-s1c-03-s1c-04). Use os nomes das opções da própria proposta. Confira que o procedimento mantém a cotação, a confirmação e as verificações do débito. A espera prevista deve cobrir a escolha do cliente e a confirmação do agendamento. Se o procedimento devolve o comprovante ou o agendamento conforme o caminho, declare `saidas: nenhuma` e `saidas_condicionais: comprovante_pix, agendamento`.

Aplique o rascunho e valide a proposta. Confira a validação antes de aprovar e publicar.

```bash
uv run aopkb proposta editar "$PROP_PIX" --mudanca "$MUDANCA_PIX" --aplicar && uv run aopkb proposta validar "$PROP_PIX"
```

```bash
uv run aopkb proposta decidir "$PROP_PIX" --decisao aprovada --justificativa "Oferece as alternativas permitidas sem contornar o limite." && uv run aopkb proposta publicar "$PROP_PIX"
```

### 9.3 Revisar e publicar a resposta ao cliente

Como `pol`, compare o rascunho com a resposta que o atendente deu. Confira `parafrase: permitida` e a frase sobre o mecanismo especial de devolução em `trechos_literais`. Essa frase deve aparecer palavra por palavra na resposta ao cliente.

```bash
como pol
uv run aopkb proposta ver "$PROP_RESPOSTA"
```

Se precisar corrigir, abra o rascunho. O arquivo mostra o caminho da resposta e, dentro dele, o texto a editar. Mantenha o caminho e edite o conteúdo.

```bash
MUDANCA_RESPOSTA=1  # exemplo. Use o número do item da resposta.
uv run aopkb proposta editar "$PROP_RESPOSTA" --mudanca "$MUDANCA_RESPOSTA"
```

Depois de salvar o arquivo, aplique a edição.

```bash
uv run aopkb proposta editar "$PROP_RESPOSTA" --mudanca "$MUDANCA_RESPOSTA" --aplicar
```

Após revisar, valide, aprove e publique a resposta.

```bash
como pol && uv run aopkb proposta validar "$PROP_RESPOSTA" && uv run aopkb proposta decidir "$PROP_RESPOSTA" --decisao aprovada --justificativa "Texto conferido com o regulamento do Pix." && uv run aopkb proposta publicar "$PROP_RESPOSTA"
```

**Confira.** `enviar_pix.v2` e a resposta sobre Pix enviado por engano aparecem nas publicações.

<a id="caso-10"></a>

## 10. Testar com o próximo cliente

**Situação.** Um segundo cliente tenta um Pix acima do limite e pergunta sobre um erro de envio.

**O que observar.** A pergunta sobre o limite vem do procedimento recém-publicado. O chat usa a resposta aprovada e mantém o trecho obrigatório. É possível pedir o agendamento do valor inteiro.

**Valor na demo.** Dá uma comparação direta para quem viu o §8. O que exigiu tratamento pontual passa a fazer parte do atendimento disponível ao próximo cliente.

### 10.1 Repetir o caso pelo chat

Como `ana`, abra um chat para `C-1002`. Reserve **alguns segundos por resposta**.

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1002 --canal chat
```

| Você digita no chat | O que observar |
|---|---|
| `Quero fazer um Pix de 1500 para a Bruna.` | O chat oferece alternativas pela nova versão do procedimento. |
| `Mandei Pix pra pessoa errada uma vez, tem como voltar?` | A resposta aprovada aparece adaptada à pergunta, com a frase obrigatória intacta e os mesmos fatos. |
| `Agenda tudo para amanhã cedo.` | O chat pede confirmação do agendamento. |

### 10.2 Conferir a mesma regra no terminal

Digite `/sair`. Como `ana`, rode o Pix direto como operadora. O sistema encontra a única conta do cliente e mostra a mesma pergunta sobre como seguir com o limite. Para consultar o que foi entregue no chat, troque `CV_NOVO` pelo ID da conversa de Bruna e abra o histórico. Procure `reformulado` e as verificações da resposta.

```bash
uv run aopkb executar pagamentos.pix/enviar_pix --entrada cliente_id=C-1002 --entrada destinatario_informado=Bruna --entrada valor=1500.00 --modo ao_vivo
```

```bash
CV_NOVO=CV-0002  # exemplo. Use o ID do chat de Bruna.
uv run aopkb conversa ver "$CV_NOVO"
```

<a id="caso-11"></a>

## 11. Melhorar a escolha entre destinatários

**Situação.** Na primeira conversa, o cliente distinguiu Thiago de Tiago pela letra H. A equipe quer tornar a escolha mais fácil quando existirem nomes parecidos.

**O que observar.** A análise usa esse esclarecimento para sugerir que o chat mostre mais detalhes, como chave mascarada, instituição e última transferência.

**Valor na demo.** Mostra como a equipe pode aperfeiçoar a conversa a partir de uma dificuldade observada no atendimento.

### Analisar o histórico e publicar a política de chat

Como `ana`, analise a partir da data real guardada no §7. Assim a primeira conversa entra na análise mesmo que a demonstração passe da meia-noite. Reserve **até 1 minuto** para a proposta.

```bash
como ana && uv run aopkb aprendizado analisar --desde "$DEMO_DATA"
```

Anote o ID da proposta que fala sobre a escolha do destinatário no `chat.pix`. Encaminhe-a e troque para `can`, responsável pelo canal, para validar e publicar.

```bash
PROP_CANAL=P-0005  # exemplo. Use o ID da proposta de chat.
uv run aopkb proposta encaminhar "$PROP_CANAL"
```

```bash
como can && uv run aopkb proposta validar "$PROP_CANAL" && uv run aopkb proposta decidir "$PROP_CANAL" --decisao aprovada --justificativa "Mostrar chave mascarada, instituição e última transferência." && uv run aopkb proposta publicar "$PROP_CANAL"
```

**Confira.** A política `chat.pix` aparece na versão 2. A melhoria passa a valer na apresentação das opções do chat.

<a id="caso-12"></a>

## 12. Auditar a conversa de Pix

**Situação.** A auditoria quer reconstruir o que o cliente pediu, em que ponto o atendente entrou e quais confirmações autorizaram os dois Pix.

**O que observar.** A trilha reúne as mensagens, a troca entre tarefas, a consulta de saldo, o atendimento e as confirmações. Cada comando aceito pode ser ligado à execução correspondente.

**Valor na demo.** Mostra que é possível acompanhar o que aconteceu de uma fala do cliente até a ação registrada pelo banco.

### Abrir a trilha e rodar o replay

Como `aud`, inspecione a conversa original e verifique suas execuções usando o ID guardado em `CV_PIX`.

```bash
como aud && uv run aopkb auditar --conversa "$CV_PIX"
uv run aopkb replay --conversa "$CV_PIX" --verificar
```

**Confira.** O replay termina com `confere` para a conversa e suas execuções.
<a id="caso-13"></a>

## 13. Consultar gastos com Uber enquanto o chat continua

**Situação.** O cliente quer saber quanto gastou com Uber em 12 meses. A consulta demora, e ele muda o pedido para contar somente o cartão de crédito.

**O que observar.** O chat informa o progresso, aceita a alteração enquanto trabalha e mostra o resultado do pedido revisado. Se um mês falhar, o resultado identifica o período que ficou de fora.

**Valor na demo.** Mostra como lidar com trabalho demorado sem deixar o cliente sem resposta nem apresentar um valor incompleto como total definitivo.

### 13.1 Publicar a consulta e testar progresso e mudança de pedido

Mantenha a data do banco simulado definida no §7. Como `arq`, publique o procedimento de consulta de gastos. Pule a publicação se a estação foi criada com `--publicar`. Depois abra um chat como `ana`.

```bash
como arq && uv run aopkb aop publicar consultar_gastos
```

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

O Simbanco leva 10 segundos por mês consultado e busca três meses por vez. Reserve **cerca de 40 a 60 segundos** para cada consulta completa. Assim que aparecer a primeira mensagem de progresso, mande `E aí?`. Quando a resposta de progresso aparecer, mande a correção.

| Você digita no chat | O que observar |
|---|---|
| `Quanto gastei com Uber nos últimos 12 meses?` | O chat reconhece o pedido e começa a buscar as transações de 01/01/2026 a 02/12/2026. |
| `E aí?` | O chat informa quantos meses carregou para essa consulta. |
| `Só no cartão de crédito.` | O chat reconhece o novo recorte, interrompe o pedido anterior em um ponto seguro e mostra a soma de **R$ 317,35** em 11 lançamentos no cartão. |

Digite `/sair` para voltar ao terminal.

### 13.2 Simular um mês indisponível

Ative a falha de agosto no Simbanco e abra um chat novo. Pergunte novamente `Quanto gastei com Uber nos últimos 12 meses?`.

```bash
uv run simbanco falha extrato:2026-08 --ligar
uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

**Confira.** A resposta mostra **R$ 405,83**, em 16 lançamentos, e informa que agosto de 2026 ficou fora do cálculo. Digite `/sair` e desative a falha.

```bash
uv run simbanco falha extrato:2026-08 --desligar
```

### 13.3 Conferir o total completo no terminal

Como `ana`, rode a mesma consulta diretamente, sem restringir ao cartão. O procedimento usa `todos` como padrão. Reserve **cerca de 40 a 60 segundos**.

```bash
uv run aopkb executar contas.gastos/consultar_gastos --entrada cliente_id=C-1001 --entrada estabelecimento=Uber --entrada ultimos_meses=12 --modo ao_vivo
```

**Confira.** A execução conclui com **R$ 427,33** no mesmo período.

<a id="caso-14"></a>

## 14. Confirmar novamente quando a tarifa do Pix muda

**Situação.** O cliente prepara um Pix de R$ 100 pela conta digital. Depois que ele vê a tarifa e pede o código de confirmação, o banco simulado muda a cotação.

**O que observar.** A nova tarifa e o novo total aparecem antes de qualquer débito. O código anterior perde a validade. Um novo código só é gerado após outra confirmação.

**Valor na demo.** Mostra que o cliente autoriza o valor que será efetivamente debitado e pode desistir quando os termos mudam ou quando conhece a tarifa.

### 14.1 Abrir o Pix e conferir a primeira cotação

O relógio abaixo coloca o banco em horário diurno. Abra uma nova conversa com `C-1001`. Deixe os blocos de consulta do código e mudança da tarifa à mão. A cotação vale por **2 minutos** no relógio do Simbanco.

```bash
uv run simbanco relogio definir 2026-12-02T10:00:00-03:00
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

| Você digita no chat | O que observar |
|---|---|
| `Faz um Pix de R$ 100 para o Thiago Moreira.` e depois `Da conta digital.` | A confirmação mostra tarifa de R$ 10,00 e total de R$ 110,00. |
| `Sim, mas tem tarifa?` | O chat responde à pergunta e reapresenta a confirmação. O Pix continua pendente. |
| `Confirmo.` | O Simbanco gera o primeiro código. |

### 14.2 Mudar a tarifa e testar os dois códigos

Use `/sair` para voltar ao terminal. Guarde o ID da conversa em `CV_TARIFA`. Leia o primeiro código e só então ligue a mudança de tarifa. Retome a conversa. Você também pode rodar os comandos do Simbanco em uma segunda janela configurada como no §8.

```bash
CV_TARIFA=CV-0005  # exemplo. Use o ID da conversa sobre tarifa.
uv run simbanco codigo --cliente C-1001
uv run simbanco falha cotacao:muda --ligar
uv run aopkb conversa continuar "$CV_TARIFA"
```

| O que fazer | O que observar |
|---|---|
| Digite o primeiro código. | O chat pede outra confirmação e mostra tarifa de **R$ 15,00** e débito total de **R$ 115,00**. |
| Digite `Confirmo.`. | O Simbanco gera um novo código. Busque-o com `uv run simbanco codigo --cliente C-1001`, seguindo o procedimento do §8. |
| Digite o primeiro código novamente. | O chat recusa o código. |
| Digite o novo código. | O Pix de R$ 100,00 é concluído uma vez, com débito total de R$ 115,00. |

Digite `/sair`. Desligue a mudança de tarifa e verifique o replay dessa conversa.

```bash
uv run simbanco falha cotacao:muda --desligar
uv run aopkb replay --conversa "$CV_TARIFA" --verificar
```

### 14.3 Demonstrar a desistência

Comece outra conversa como no §14.1. Use uma estação de teste com saldo suficiente na conta digital se tiver feito vários Pix seguidos. Antes e depois da conversa, consulte o estado do banco com `uv run simbanco situacao`. Após a resposta sobre a tarifa, digite `Então não quero.`. Confira que a quantidade de transferências ficou igual.

### 14.4 Conferir a mesma proteção no terminal

Como `ana`, inicie o mesmo Pix sem indicar a conta no comando. Ao ver a lista de contas, escolha a digital pelo número da opção. O sistema apresenta os termos e imprime o comando `confirmar` com `--aberto`, o identificador daquela confirmação pendente.

```bash
como ana && uv run aopkb executar pagamentos.pix/enviar_pix --entrada cliente_id=C-1001 --entrada destinatario_informado="Thiago Moreira" --entrada valor=100.00 --modo ao_vivo
```

Ative `cotacao:muda` no Simbanco depois que esses termos aparecerem e rode o comando de confirmação impresso. Confira que o sistema pede nova confirmação, com outro `--aberto`. Use o novo comando para confirmar ou acrescente `--recusar` para desistir. Ao terminar, desligue `cotacao:muda` novamente.

<a id="caso-15"></a>

## 15. Investigar cobranças recorrentes de Spotify e Lumo

**Situação.** Um cliente diz que nunca assinou Spotify. Outro pergunta sobre uma cobrança da Lumo, para a qual faltam documentos.

**O que observar.** O sistema organiza os lançamentos, consulta o documento da oferta quando ele existe e registra o relato do cliente. Quando a evidência é insuficiente ou o cliente não reconhece o teste, o atendimento humano recebe o caso.

**Valor na demo.** Mostra como diferenciar o que a equipe conseguiu comprovar, o que veio do relato do cliente e o que ainda precisa ser investigado.

### 15.1 Preparar outra estação e verificar o caso Spotify

Em **outro terminal**, repita os passos 0.1 a 0.3 com `--publicar` acrescentado ao comando `estacao demo` do passo 0.3. Isso publica todos os procedimentos iniciais nesta rodada. Use o relógio de novembro no Simbanco e abra o chat para `C-1001`.

```bash
uv run simbanco relogio definir 2026-11-30T10:00:00-03:00
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Digite `O que é essa cobrança do Spotify? Nunca assinei.`. Aguarde **até cerca de 30 segundos** pela busca. Devem aparecer três cobranças de setembro a novembro, o primeiro lançamento observado em 10/05/2026 e uma pergunta sobre um possível teste perto de 10/04/2026.

Responda `Sim, lembro do teste em abril.`. Confira a orientação aprovada sobre cancelamento. Guarde o ID desse chat e digite `/sair`.

### 15.2 Ver quando o caso vai para atendimento humano

Abra outra conversa para `C-1001` e repita a pergunta sobre Spotify. Desta vez, responda `Não fiz esse teste.`. Quando o chat encaminhar o caso, digite `/sair`.

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Abra então um chat para `C-1002` e pergunte `O que é essa cobrança da Lumo?`. Este caso deve ir para atendimento porque falta evidência documental. Digite `/sair`.

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1002 --canal chat
```

Como `ate`, consulte os casos encaminhados. Compare as informações que chegaram ao atendente.

```bash
como ate && uv run aopkb atendimento pendencias
```

### 15.3 Conferir de onde veio cada informação

Como `ana`, use o ID da conversa que quer verificar. O histórico permite localizar os lançamentos, a versão do documento e o relato do cliente. Rode o replay. Repita para cada conversa que quiser conferir.

```bash
CV_COBRANCA=CV-0001  # exemplo. Use o ID do caso que quer conferir.
como ana && uv run aopkb conversa ver "$CV_COBRANCA"
uv run aopkb replay --conversa "$CV_COBRANCA" --verificar
```

<a id="caso-16"></a>

## 16. Interromper uma confirmação por texto e voz

**Situação.** O cliente pediu um Pix de R$ 100, mas percebeu que o valor correto é R$ 200 enquanto o sistema ainda apresentava a confirmação.

**O que observar.** A primeira apresentação é interrompida, o valor é corrigido e o sistema pede uma confirmação nova. A trilha registra o que chegou a ser exibido ou falado.

**Valor na demo.** Mostra que o cliente pode corrigir um erro no momento em que o percebe e ouvir ou ler os termos atualizados antes de aprovar.

### 16.1 Interromper no chat

Abra uma nova conversa como `ana` na estação do §15. Confirme que o banco está em horário diurno e tem saldo suficiente para o exercício.

```bash
como ana && uv run aopkb conversa iniciar --cliente C-1001 --canal chat
```

Digite `Faz um Pix de R$ 100 para o Thiago Moreira.` e escolha `Da conta corrente.` quando perguntado. Deixe `Pera, são R$ 200.` pronta para colar. **Enquanto a confirmação de R$ 100 estiver aparecendo**, cole a frase e pressione Enter. Confira a nova confirmação. Responda `Confirmo.` e use o código do §8 para concluir o Pix de R$ 200,00. Digite `/sair`.

### 16.2 Repetir em voz

No macOS, siga a preparação para configurar a voz e o Whisper. Você pode usar fones ou, em um Mac com chip Apple e Qwen Paraíba, configurar os alto-falantes internos com cancelamento de eco. A entrada padrão do AVFoundation é `:0`. Se precisar escolher outra entrada nesse modo de captura, use `AOPKB_MICROFONE`. [Preparação de voz](validacao-entrega-5-voz.md#1-preparar-os-fones-e-o-modelo)

```bash
como ana && uv run --extra voz aopkb conversa iniciar --cliente C-1001 --canal voz
```

Espere aparecer **Microfone ativo · Pode falar** e mantenha a conversa aberta para que o Qwen fique carregado. **Ouvindo…** indica que o microfone detectou som. **Banco respondendo…** avisa que a resposta está sendo preparada para tocar. Fale as mesmas frases do exercício em texto e interrompa a confirmação com `Pera, são R$ 200.`. Confirme depois de ouvir os R$ 200,00 por inteiro. Você pode dizer o código em pares, em trios ou dígito a dígito. Ao terminar, pressione Ctrl+C para voltar ao terminal.

### 16.3 Conferir interrupção, tempos e replay

Use o ID de cada conversa. O histórico deve mostrar a primeira apresentação interrompida e a confirmação revisada entregue. Em texto, veja quantos caracteres foram apresentados. Em voz, veja a posição da reprodução. `latencias` mostra também o tempo até a primeira resposta e os intervalos entre atualizações.

```bash
CV_INTERRUPCAO=CV-0004  # exemplo. Use o ID do caso de texto ou voz.
uv run aopkb conversa ver "$CV_INTERRUPCAO"
uv run aopkb conversa latencias
uv run aopkb replay --conversa "$CV_INTERRUPCAO" --verificar
```

<a id="encerramento"></a>

## 17. Encerrar ou repetir a demonstração

No terminal usado para iniciar os serviços, desligue a estação, o banco e o portal simulados. Se abriu outra estação para o §15, repita o bloco no terminal dela.

```bash
como eng && uv run aopkb gateway parar
uv run simbanco parar
uv run cnpjota parar
```

Para repetir a demo, volte ao §0 e crie outra pasta com portas próprias. Os históricos, relatórios e dados dos simuladores ficam na pasta da rodada anterior. Para ensaiar só a parte de conversa, use `--publicar` no passo 0.3, pule as publicações dos procedimentos e acerte o relógio conforme o caso.

## Referências técnicas

| Seções | Cenários de aceitação |
|---|---|
| §§0–1 | S1A-03 a S1A-07, S1A-14 |
| §§2–5 | S1A-13, S1B-01 a S1B-09 |
| §6 | S1A-08, S1A-11, S1A-12 |
| §§7–12 | S1C-01 a S1C-09, S1D-05 |
| §§13–16 | S1D-07 a S1D-09, S1D-11 a S1D-23 |

Os [cenários detalhados](demos.md), a [referência dos comandos](../specs/cli.md) e o [roadmap](../roadmap.md) documentam as regras e a cobertura da demonstração. Os cenários S1A-01, S1A-02, S1A-09, S1A-10, S1A-15, S1A-16, S1B-10, S1B-11 e S1C-10 são verificados pela suíte de testes de aceitação.
