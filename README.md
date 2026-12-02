# AOP Platform

A plataforma executa procedimentos operacionais em uma estação local. Cada procedimento é escrito em Português Estruturado, compilado, versionado e publicado. O executor conduz as instâncias, registra decisões e efeitos e abre pendências quando precisa de intervenção humana. A mesma base de procedimentos atende o terminal e as conversas por chat ou voz.

## Instalação

Use **Git** e **uv**. Execute os comandos a partir do checkout, que fornece tanto o código quanto os catálogos, procedimentos e dados iniciais em `seed/`.

```bash
git clone https://github.com/petersonzilli/prochatKB.git
cd prochatKB
uv sync --locked
uv run aopkb --help
```

O `uv` prepara o ambiente Python 3.13 conforme o lockfile. O caminho de instalação suportado é o checkout. O wheel empacota os módulos Python e o auxiliar de áudio, enquanto a criação da estação e os dados iniciais do Simbanco são carregados de `seed/` na raiz do projeto.

## Primeira estação

Este bloco cria uma estação temporária com dados fictícios e lista os procedimentos publicados. Use uma pasta nova para cada execução de teste.

```bash
DEMO_RAIZ="$(mktemp -d)"
export AOPKB_HOME="$DEMO_RAIZ/estacao"
AOPKB_SENHA_NOVA='demo-2026!' uv run aopkb estacao demo "$AOPKB_HOME" --publicar
AOPKB_SENHA='demo-2026!' uv run aopkb entrar ana
uv run aopkb aop listar
```

Para percorrer os casos completos em uma estação própria, siga o [roteiro da demonstração](docs/demos/roteiro.md). Ele prepara o Simbanco, o portal CNPJota e o agente usado no modo ao vivo. No Mac, o [roteiro de voz](docs/demos/validacao-entrega-5-voz.md) explica como preparar o microfone e os modelos locais e como verificar a interrupção de uma confirmação.

## Entender e verificar o sistema

- [Arquitetura](docs/architecture.md) explica a estação, os dois harnesses, o executor, a trilha e os simuladores.
- [Referência da CLI](docs/specs/cli.md) descreve os comandos, as opções e os papéis.
- [Índice da documentação](docs/README.md) reúne as especificações e os cenários de demonstração.
- [Roadmap](docs/roadmap.md) registra as entregas, os critérios de aceite e suas evidências.

Use `uv run pytest` para executar a suíte automatizada padrão. Os casos de aceite usam uma estação controlada e conferem a reprodução das execuções pela trilha.
