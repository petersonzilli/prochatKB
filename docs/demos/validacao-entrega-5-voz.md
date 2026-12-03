# Validação por voz · Interromper uma confirmação de Pix

Você vai pedir um Pix simulado de R$ 100, corrigir o valor para R$ 200 enquanto o banco estiver falando e confirmar o pedido corrigido. O objetivo é conferir que **a sua fala no microfone interrompe a reprodução nos fones** e que a trilha registra o que foi ouvido antes da correção.

Reserve **10 a 15 minutos**, mais o tempo de download dos modelos na primeira preparação. Use dois terminais. No **Terminal 1**, você prepara a estação e conversa por voz. No **Terminal 2**, você só consulta o código gerado pelo banco simulado.

## 1. Preparar os fones e o modelo

Conecte os fones e selecione a saída de áudio do Mac que você vai usar. No **Terminal 1**, abra a pasta do projeto e confira as ferramentas.

```bash
cd "$HOME/Claude/AOPs-v2"
command -v uv codex ffmpeg whisper-cli
codex login status
say "Teste de áudio nos fones"
```

O Codex deve indicar `Logged in`. O comando `say` testa a saída dos fones.

Em um Mac com chip Apple, a demonstração usa a voz paraibana `pb_sotaque` do Qwen3-TTS. Rode o bloco abaixo uma vez. A primeira preparação baixa cerca de 4,5 GB. Depois, a síntese é feita no Mac. Em Macs Intel, o canal usa a voz Luciana do sistema. [Modelo Qwen Paraíba](https://huggingface.co/acidente/fala_pb_checkpoints/blob/2a35881bcb7996d46533f88914c18b386b9d1ee3/QwenTTS/README.md)

```bash
uv run --extra voz hf download acidente/fala_pb_checkpoints \
  --revision 2a35881bcb7996d46533f88914c18b386b9d1ee3 \
  --include 'QwenTTS/checkpoint-step-015000/*'
```

Se você selecionou outra voz nesse terminal antes, rode `unset AOPKB_TTS AOPKB_KOKORO_VOICE` para usar a paraibana na demo.

### Usar os alto-falantes do Mac com cancelamento de eco

No Mac com chip Apple e Qwen Paraíba, você pode testar a demo com os alto-falantes internos e o microfone aberto. Selecione a entrada e a saída em **Ajustes do Sistema → Som** e rode este bloco no Terminal 1. O primeiro início desse modo compila o executável de áudio com o Swift das ferramentas de linha de comando do Xcode.

```bash
command -v swiftc
unset AOPKB_MICROFONE
export AOPKB_AUDIO=macos-aec
```

Permita o uso do microfone se o macOS pedir. Durante a demo, primeiro deixe o banco terminar uma frase com você em silêncio. Depois interrompa a confirmação de R$ 100 falando desde o começo da correção. Confira a interrupção na trilha e o novo pedido de confirmação de R$ 200. Para voltar ao caminho de áudio da demo com fones, rode `unset AOPKB_AUDIO` antes de abrir outra sessão.

### Usar a Dora como alternativa

Em um Mac com chip Apple, baixe o Kokoro e selecione `AOPKB_TTS=kokoro`. O download ocupa cerca de 312 MiB. Para experimentar outro pacote Kokoro, defina `AOPKB_KOKORO_VOICE` com o caminho do arquivo `.safetensors`. [Modelo Kokoro para Apple Silicon](https://huggingface.co/mlx-community/Kokoro-82M-bf16)

```bash
unset AOPKB_AUDIO
uv run --extra voz hf download mlx-community/Kokoro-82M-bf16 \
  --revision a71e4d38b236d968966a2002c4c895dbd12b1c3c \
  config.json kokoro-v1_0.safetensors voices/pf_dora.safetensors &&
  export AOPKB_TTS=kokoro
```

### Preparar o microfone

O roteiro usa o **Whisper Small multilíngue** para transcrever o que você diz. No Terminal 1, copie o bloco. Ele seleciona o modelo nesta sessão, baixa cerca de 466 MiB se for a primeira vez e confere a integridade do arquivo. A transcrição roda no Mac depois que você termina de falar. [Modelos do whisper.cpp](https://github.com/ggml-org/whisper.cpp/blob/master/models/README.md)

```bash
export AOPKB_WHISPER_MODEL="$HOME/.cache/aopkb/whisper/ggml-small.bin"
mkdir -p "$(dirname "$AOPKB_WHISPER_MODEL")"
if [ ! -f "$AOPKB_WHISPER_MODEL" ]; then
  curl --fail --location --output "$AOPKB_WHISPER_MODEL.download" \
    https://huggingface.co/ggerganov/whisper.cpp/resolve/main/ggml-small.bin &&
    mv "$AOPKB_WHISPER_MODEL.download" "$AOPKB_WHISPER_MODEL"
fi
printf '55356645c2b361a969dfd0ef2c5a50d530afd8d5  %s\n' "$AOPKB_WHISPER_MODEL" | shasum -a 1 -c
```

Quando a verificação mostrar `OK`, siga para a criação da estação.

## 2. Criar uma estação limpa para o teste

Ainda no **Terminal 1**, copie o bloco inteiro. Ele cria uma estação com os procedimentos publicados, reserva uma porta e liga o Simbanco. Guarde o caminho `SIMBANCO_HOME` que aparece no final.

```bash
export VALIDACAO_VOZ_RAIZ="$(mktemp -d "${TMPDIR:-/tmp}/aopkb-validacao-voz.XXXXXX")"
export AOPKB_HOME="$VALIDACAO_VOZ_RAIZ/estacao"
export SIMBANCO_HOME="$VALIDACAO_VOZ_RAIZ/simbanco"
export VALIDACAO_VOZ_SENHA='demo-2026!'
export SIMBANCO_PORTA="$(uv run python -c 'import socket; s = socket.socket(); s.bind(("127.0.0.1", 0)); print(s.getsockname()[1])')"
AOPKB_SENHA_NOVA="$VALIDACAO_VOZ_SENHA" uv run aopkb estacao demo "$AOPKB_HOME" --publicar
uv run simbanco servir --porta "$SIMBANCO_PORTA" >"$VALIDACAO_VOZ_RAIZ/simbanco.log" 2>&1 &
printf 'SIMBANCO_HOME=%s\n' "$SIMBANCO_HOME"
```

Aguarde alguns segundos e configure a estação para usar a porta que acabou de ser escolhida. A data fictícia coloca o Pix em horário diurno. `situacao` deve indicar `transferências: 0`.

```bash
uv run simbanco no-ar
AOPKB_SENHA="$VALIDACAO_VOZ_SENHA" uv run aopkb entrar eng
uv run python - <<'PYTHON'
import os
from pathlib import Path

catalogos = Path(os.environ["AOPKB_HOME"]) / "base/catalogos"
porta = os.environ["SIMBANCO_PORTA"]
for dominio in ("atendimento", "contas", "pagamentos"):
    arquivo = catalogos / dominio / "recursos.yaml"
    texto = arquivo.read_text()
    arquivo.write_text(texto.replace("127.0.0.1:8791", f"127.0.0.1:{porta}"))
PYTHON
for dominio in atendimento contas pagamentos; do
  uv run aopkb --dominio "$dominio" catalogo publicar --mensagem "Configura o Simbanco da validação de voz"
done
uv run simbanco relogio definir 2026-12-02T10:00:00-03:00
uv run simbanco situacao
```

## 3. Abrir a conversa e interromper a fala

No **Terminal 1**, entre como a operadora de teste e abra a conversa para o cliente fictício `C-1001`.

```bash
AOPKB_SENHA="$VALIDACAO_VOZ_SENHA" uv run aopkb entrar ana &&
  uv run --extra voz aopkb conversa iniciar --cliente C-1001 --canal voz
```

Anote o identificador que aparece em `Conversa CV-…`. O Qwen carrega e aquece enquanto o terminal exibe `Preparando a voz do atendimento…`. Espere aparecer **Microfone ativo · Pode falar**. Ao detectar som, o terminal mostra **Ouvindo…**. Depois da pausa no fim da fala, ele mostra **Transcrevendo…** e, se houver texto, **Entendendo seu pedido…**. **Banco respondendo…** indica que a resposta está sendo preparada para tocar. Se o macOS pedir acesso ao microfone para o aplicativo do terminal, permita. Mantenha o comando aberto durante todo o exercício. O Qwen fica na memória entre as falas e carrega de novo se você retomar a conversa em outro processo. Em geral, a resposta pode levar **alguns segundos**, e uma etapa que consulta o Codex pode levar mais.

| Você fala | O que observar |
|---|---|
| **Faz um Pix de cem reais para o Thiago Moreira.** | O sistema pergunta qual conta usar. |
| **Da conta corrente.** | O sistema começa a ler a confirmação de R$ 100. |
| Enquanto ouve a confirmação de R$ 100, fale **Pera, são duzentos reais.** | A reprodução para assim que você começa a falar. Depois que você termina a frase, o sistema lê uma nova confirmação de R$ 200. |

Se a fala de R$ 100 terminar antes de você intervir, pressione Ctrl+C e repita o exercício com uma conversa nova. Se o microfone ficar sem resposta, pressione Ctrl+C e confira a permissão em **Ajustes do Sistema → Privacidade e Segurança → Microfone**. Este comando lista os dispositivos de áudio.

```bash
ffmpeg -hide_banner -f avfoundation -list_devices true -i ""
```

Se precisar selecionar outro microfone, troque o índice de exemplo pelo número indicado na lista de **dispositivos de áudio**. Depois retome a conversa com o ID anotado.

```bash
export AOPKB_MICROFONE=":1"  # exemplo de índice na lista de dispositivos de áudio
CV_VOZ=CV-0001  # exemplo. Use o ID anotado.
uv run --extra voz aopkb conversa continuar "$CV_VOZ"
```

## 4. Confirmar só o valor corrigido

Após ouvir **a confirmação completa de R$ 200**, diga **Confirmo**. Espere o sistema pedir o código do aplicativo.

No **Terminal 2**, entre na pasta do projeto e substitua o caminho de exemplo pelo `SIMBANCO_HOME` que o Terminal 1 mostrou na preparação. Consulte o código.

```bash
cd "$HOME/Claude/AOPs-v2"
export SIMBANCO_HOME="/caminho/mostrado/no/terminal-1/simbanco"
uv run simbanco codigo --cliente C-1001
```

Volte ao **Terminal 1** e **fale o código completo**, dígito a dígito, em pares ou em trios. Por exemplo, `123456` pode ser lido como “doze, trinta e quatro, cinquenta e seis” ou “cento e vinte e três, quatrocentos e cinquenta e seis”. Use pausas breves entre os grupos e fale explicitamente qualquer zero inicial. Aguarde o sistema anunciar o Pix de R$ 200 e o comprovante. Se o banco pedir para repetir, consulte o código no Terminal 2 e diga-o por inteiro. Depois do comprovante, pressione **Ctrl+C** no Terminal 1 para voltar ao prompt.

## 5. Conferir o resultado e o replay

No **Terminal 1**, substitua `CV-0001` pelo ID que você anotou. Rode um bloco por vez.

```bash
CV_VOZ=CV-0001  # exemplo. Use o ID da conversa que você testou.
uv run aopkb conversa ver "$CV_VOZ"
```

Procure `presentation_interrupted` com `canal: voz` e a posição de reprodução em `parte`. Confira que esse registro corresponde à confirmação de R$ 100. Em seguida, procure `presentation_delivered` com o texto completo da confirmação de R$ 200 e o comprovante do envio de R$ 200.

```bash
uv run aopkb conversa latencias
uv run aopkb replay --conversa "$CV_VOZ" --verificar
uv run simbanco situacao
```

O relatório deve mostrar as medições do canal `voz`, em especial `interrupcao` e `primeira_resposta`. O replay deve terminar com `confere` e o Simbanco deve mostrar **uma transferência** na estação criada para este teste.

## 6. Anotar o resultado

- [ ] A fala no microfone interrompeu a confirmação de R$ 100 nos fones.
- [ ] O sistema apresentou por completo a confirmação de R$ 200 e pediu minha aprovação.
- [ ] O comprovante foi de R$ 200 e o Simbanco registrou uma única transferência.
- [ ] A trilha registrou a interrupção e a posição do áudio, mostrou a nova confirmação entregue e o replay conferiu.

| O que anotar | Seu resultado |
|---|---|
| Data e ID da conversa | |
| Fones e microfone usados | |
| Posição do áudio interrompido e latência `interrupcao` | |
| Replay e quantidade de transferências | |
| Se algo falhou, em qual etapa e o que aconteceu | |

## 7. Encerrar

No **Terminal 1**, pare os serviços da estação de teste. A pasta exibida continua com a trilha e os logs.

```bash
AOPKB_SENHA="$VALIDACAO_VOZ_SENHA" uv run aopkb entrar eng &&
  uv run aopkb gateway parar
uv run simbanco parar
printf 'Evidências em %s\n' "$VALIDACAO_VOZ_RAIZ"
```

Este teste corresponde à validação ao vivo da [Entrega 5 no roadmap](../roadmap.md#phase-1d--conversational-evolution). O [roteiro completo](roteiro.md#caso-16) também cobre o exercício equivalente em texto.
