"""Agentes de linha de comando que atendem os nos de modelo (docs/specs/integracoes.md, "Agentes", D-70).

Cada agente e acionado como funcao: a instrucao entra, um texto sai. Nenhum
recebe ferramentas, e todos rodam em uma pasta vazia e temporaria. Este e o
unico modulo que conhece o nome e as opcoes de cada agente.
"""

from __future__ import annotations

import asyncio
import os
import shutil
import tempfile
from dataclasses import dataclass


@dataclass(frozen=True)
class AgentCli:
    """Como acionar um agente sem interacao e sem ferramentas."""

    name: str
    command: str
    arguments: tuple[str, ...]  # `{arquivo}`: a instrucao em arquivo. `{saida}`: onde o agente grava a resposta
    model_flag: str
    prompt: str = "arquivo"  # como a instrucao chega: `arquivo` (citado nos argumentos), `entrada` (entrada padrao) ou `argumento`
    output: str = "saida_padrao"  # onde a resposta fica: `saida_padrao` ou `arquivo`


AGENTS: dict[str, AgentCli] = {
    agent.name: agent
    for agent in (
        # V-02. O modo `auto` nao aprova ferramentas, e a pasta de trabalho so tem a instrucao.
        AgentCli(
            "devin",
            "devin",
            ("-p", "--prompt-file", "{arquivo}", "--permission-mode", "auto", "--respect-workspace-trust", "false"),
            "--model",
        ),
        # V-12. Sem ferramentas, sem configuracoes do usuario, sem servidores MCP e sem guardar a sessao.
        AgentCli(
            "claude",
            "claude",
            ("-p", "--tools", "", "--no-session-persistence", "--setting-sources", "", "--strict-mcp-config", "--output-format", "text"),
            "--model",
            prompt="entrada",
        ),
        # V-12. Caixa de areia so de leitura, sem sessao guardada. A resposta final vai para um arquivo.
        AgentCli(
            "codex",
            "codex",
            ("exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--color", "never", "-o", "{saida}", "-"),
            "--model",
            prompt="entrada",
            output="arquivo",
        ),
        # V-13. O pi nao tem provedor padrao utilizavel: o catalogo precisa dizer o modelo, como `deepseek/deepseek-v4-pro`.
        AgentCli(
            "pi",
            "pi",
            ("-p", "--no-tools", "--no-session", "--no-extensions", "--no-skills", "--no-context-files", "--no-prompt-templates"),
            "--model",
            prompt="argumento",
        ),
    )
}


@dataclass(frozen=True)
class AgentReply:
    text: str | None  # a resposta do agente, ou None quando ele nao respondeu
    reason: str | None = None  # por que nao respondeu
    raw: str = ""  # o que saiu, para a evidencia


def available(name: str, command: str | None = None) -> bool:
    return shutil.which(command or AGENTS[name].command) is not None


async def ask(name: str, prompt: str, *, model: str | None = None, command: str | None = None) -> AgentReply:
    """Envia a instrucao ao agente e devolve o texto da resposta. Quem chama cuida do prazo: no cancelamento, o processo e encerrado."""
    agent = AGENTS[name]
    # Pasta de trabalho vazia e temporaria: o agente nao ve arquivos do projeto nem da estacao.
    with tempfile.TemporaryDirectory(prefix="aopkb-llm-") as folder, tempfile.TemporaryDirectory(prefix="aopkb-llm-saida-") as answer:
        out = os.path.join(answer, "resposta.txt")
        path = os.path.join(folder, "instrucao.md")
        if agent.prompt == "arquivo":
            with open(path, "w", encoding="utf-8") as file:
                file.write(prompt)
        arguments = [command or agent.command, *(item.format(arquivo=path, saida=out) for item in agent.arguments)]
        if model:
            arguments += [agent.model_flag, model]
        if agent.prompt == "argumento":
            arguments += ["--", prompt]  # depois de `--`, o agente nao le a instrucao como opcao
        by_stdin = agent.prompt == "entrada"
        try:
            process = await asyncio.create_subprocess_exec(
                *arguments,
                cwd=folder,
                stdin=asyncio.subprocess.PIPE if by_stdin else asyncio.subprocess.DEVNULL,
                stdout=asyncio.subprocess.PIPE,
                stderr=asyncio.subprocess.PIPE,
            )
        except OSError as error:
            return AgentReply(None, f"agente `{name}` indisponivel: {error}")
        try:
            stdout, stderr = await process.communicate(prompt.encode("utf-8") if by_stdin else None)
        except asyncio.CancelledError:
            process.kill()  # prazo estourado: o processo nao fica para tras
            raise
        raw = stdout.decode("utf-8", "replace")
        if agent.output == "arquivo":
            try:
                with open(out, encoding="utf-8") as file:
                    raw = file.read()
            except OSError:
                raw = ""
    if process.returncode != 0:
        # As duas saidas: alguns agentes poem so um aviso na saida de erro e a causa na saida padrao.
        detail = " | ".join(part for part in (stderr.decode("utf-8", "replace").strip(), stdout.decode("utf-8", "replace").strip()) if part)
        return AgentReply(None, f"agente `{name}` saiu com codigo {process.returncode}: {detail[-600:]}", raw)
    return AgentReply(raw, None, raw)
