"""Command-line agents that answer model actions (integrations §5).

Every live model call goes to an agent installed on the machine, one request per call,
with the agent's own tools turned off: it reads the request and writes one JSON answer
that follows the output schema. Codex is the backend today; other agents plug in here
with their own invocation and output reading.
"""

from __future__ import annotations

import asyncio
import json
import os
import shutil
import subprocess
import tempfile
from dataclasses import dataclass, field
from functools import cache
from pathlib import Path
from typing import Any

# --- agents ------------------------------------------------------------------------------------


@dataclass
class AgentAnswer:
    text: str = ""
    failure: str | None = None
    error_kind: str | None = None
    timed_out: bool = False
    meta: dict[str, Any] = field(default_factory=dict)
    measures: dict[str, Any] = field(default_factory=dict)


# Environment the agent process receives: its own credentials and the basics, never the
# station's passwords, secrets or provider keys.
_ENV_KEEP = ("PATH", "HOME", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "CODEX_HOME", "OPENAI_API_KEY",
             "CODEX_API_KEY", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY", "https_proxy", "http_proxy", "no_proxy",
             "SSL_CERT_FILE")


def agent_env() -> dict[str, str]:
    return {k: v for k, v in os.environ.items() if k in _ENV_KEEP}


class Codex:
    """`codex exec` in a read-only sandbox, in an empty folder, without the user's configuration,
    rules, MCP servers, web search or tools; the final message follows `--output-schema`."""

    name = "codex"
    command = "codex"
    # Features that give the agent tools or outside reach. Only those this version knows are disabled.
    DISABLE = ("shell_tool", "unified_exec", "apps", "plugins", "remote_plugin", "plugin_discovery_prefetch",
               "browser_use", "browser_use_external", "browser_use_full_cdp_access", "browser_annotation_api",
               "in_app_browser", "computer_use", "image_generation", "view_image", "multi_agent", "multi_agent_v2",
               "hooks", "skill_search", "skill_mcp_dependency_install", "tool_suggest", "sleep_tool", "goals",
               "memories", "code_mode_host", "workspace_dependencies", "in_app_local_automation")
    # Item types that are not tool use.
    QUIET_ITEMS = ("agent_message", "reasoning", "error", "todo_list")

    @staticmethod
    @cache
    def features(exe: str) -> frozenset[str]:
        try:
            out = subprocess.run([exe, "features", "list"], capture_output=True, text=True, timeout=30, env=agent_env())
        except (OSError, subprocess.SubprocessError):
            return frozenset()
        return frozenset(line.split()[0] for line in out.stdout.splitlines() if line.strip())

    @staticmethod
    @cache
    def version(exe: str) -> str:
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, env=agent_env())
            return out.stdout.strip() or "?"
        except (OSError, subprocess.SubprocessError):
            return "?"

    def argv(self, exe: str, work: Path, schema: Path | None, out: Path, model: str | None) -> list[str]:
        known = self.features(exe)
        argv = [exe, "exec", "--sandbox", "read-only", "--skip-git-repo-check", "--ephemeral", "--ignore-user-config",
                "--ignore-rules", "--json", "--color", "never", "-C", str(work), "-o", str(out),
                "-c", 'web_search="disabled"', "-c", "project_doc_max_bytes=0",
                "-c", 'shell_environment_policy.inherit="none"']
        for feature in self.DISABLE:
            if feature in known:
                argv += ["--disable", feature]
        if schema is not None:
            argv += ["--output-schema", str(schema)]
        if model:
            argv += ["-m", model]
        return argv + ["-"]

    def read(self, exe: str, stdout: str, stderr: str, code: int | None, out: Path, model: str | None) -> AgentAnswer:
        thread, usage, last, errors, tools = None, {}, None, [], []
        for line in stdout.splitlines():
            try:
                ev = json.loads(line)
            except ValueError:
                continue
            kind = ev.get("type")
            if kind == "thread.started":
                thread = ev.get("thread_id")
            elif kind == "turn.completed":
                usage = ev.get("usage") or {}
            elif kind == "turn.failed":
                errors.append(str((ev.get("error") or {}).get("message", "falha do agente")))
            elif kind == "error":
                errors.append(str(ev.get("message", "falha do agente")))
            elif kind in ("item.started", "item.completed"):
                item = ev.get("item") or {}
                itype = item.get("type") or item.get("item_type")
                if itype == "agent_message" and kind == "item.completed":
                    last = item.get("text")
                elif itype and itype not in self.QUIET_ITEMS and itype not in tools:
                    tools.append(itype)
        meta = {"agente": self.name, "versao": self.version(exe), "sessao": thread, "modelo": model or "padrão do agente"}
        measures = {k: v for k, v in {"tokens_in": usage.get("input_tokens"), "tokens_cache": usage.get("cached_input_tokens"),
                                      "tokens_out": usage.get("output_tokens")}.items() if v is not None}
        if tools:
            return AgentAnswer(failure=f"o agente usou ferramentas: {', '.join(tools)}", error_kind="contrato", meta=meta,
                               measures=measures)
        text = out.read_text(encoding="utf-8") if out.exists() else ""
        text = text.strip() or (last or "").strip()
        if text:
            return AgentAnswer(text=text, meta=meta, measures=measures)
        reason = errors[-1] if errors else (stderr.strip().splitlines() or [f"o agente terminou com código {code}"])[-1]
        low = reason.lower()
        if "login" in low or "unauthorized" in low or "401" in low:
            reason = f"o agente não está autenticado ({self.name} login): {reason}"
        return AgentAnswer(failure=reason[:500], error_kind="indisponivel", meta=meta, measures=measures)

    def check(self, exe: str) -> tuple[bool, str]:
        try:
            out = subprocess.run([exe, "login", "status"], capture_output=True, text=True, timeout=30, env=agent_env())
        except (OSError, subprocess.SubprocessError) as exc:
            return False, str(exc)
        status = (out.stdout.strip() or out.stderr.strip()).splitlines()
        return out.returncode == 0, f"{self.version(exe)} · {status[0] if status else 'sem estado de login'}"


AGENTS: dict[str, Codex] = {"codex": Codex()}


async def ask(agent: str, prompt: str, schema: dict[str, Any] | None, timeout: float, model: str | None = None) -> AgentAnswer:
    backend = AGENTS.get(agent)
    if backend is None:
        return AgentAnswer(failure=f"agente sem invocação conhecida: {agent}", error_kind="indisponivel")
    exe = shutil.which(backend.command)
    if exe is None:
        return AgentAnswer(failure=f"agente {agent} não instalado", error_kind="indisponivel")
    with tempfile.TemporaryDirectory(prefix="aopkb-agente-") as tmp:
        work, io = Path(tmp) / "trabalho", Path(tmp) / "es"
        work.mkdir()
        io.mkdir()
        schema_path = None
        if schema is not None:
            schema_path = io / "esquema.json"
            schema_path.write_text(json.dumps(schema, ensure_ascii=False), encoding="utf-8")
        out = io / "resposta.txt"
        argv = await asyncio.to_thread(backend.argv, exe, work, schema_path, out, model)
        proc = await asyncio.create_subprocess_exec(*argv, cwd=work, env=agent_env(), stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE)
        try:
            stdout, stderr = await asyncio.wait_for(proc.communicate(prompt.encode()), timeout=timeout)
        except TimeoutError:
            proc.kill()
            await proc.wait()
            return AgentAnswer(failure="o agente não respondeu no prazo", error_kind="prazo", timed_out=True,
                               meta={"agente": agent})
        return await asyncio.to_thread(backend.read, exe, stdout.decode(errors="replace"), stderr.decode(errors="replace"),
                                       proc.returncode, out, model)


def check(agent: str) -> tuple[bool, str]:
    backend = AGENTS.get(agent)
    if backend is None:
        return False, f"agente sem invocação conhecida: {agent}"
    exe = shutil.which(backend.command)
    if exe is None:
        return False, f"agente {agent} não instalado"
    return backend.check(exe)
