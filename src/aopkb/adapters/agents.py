"""Command-line agents that answer model actions (integrations §5).

Every live model call goes to an agent installed on the machine, one request per call,
with the agent's own tools turned off: it reads the request and writes one JSON answer
that follows the output schema. Codex and Devin are the backends; each plugs in here with
its own invocation, environment and output reading.
"""

from __future__ import annotations

import asyncio
import contextlib
import json
import os
import shutil
import signal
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
    stdin_prompt = True

    def env(self, tmp: Path) -> dict[str, str]:
        return agent_env()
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


def _data_home() -> str:
    return os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")


class Devin:
    """`devin -p` (print mode), in an empty folder, with a home of its own so that no user configuration, rules, skills
    or MCP servers load; only its sign-in is read from the data folder. The configuration it receives disables its
    tools and denies reads, writes, commands and fetches; the tools it cannot disable are kept by the platform: a tool
    call in the conversation it exports fails the attempt. Devin has no output-schema option: the schema goes in the
    request, and the answer is validated like any other."""

    name = "devin"
    command = "devin"
    stdin_prompt = False
    TOOLS = ("ask_user_question", "browser_preview", "close_browser_preview", "edit", "exec", "find_file_by_name",
             "get_output", "grep", "kill_shell", "mcp_call_tool", "mcp_list_servers", "mcp_list_tools",
             "mcp_read_resource", "notebook_edit", "notebook_read", "read", "read_page_content", "request_scope",
             "run_subagent", "skill", "todo_write", "web_search", "webfetch", "write", "write_to_process")
    KEEP = ("PATH", "USER", "LOGNAME", "LANG", "LC_ALL", "LC_CTYPE", "TMPDIR", "HTTPS_PROXY", "HTTP_PROXY", "NO_PROXY",
            "https_proxy", "http_proxy", "no_proxy", "SSL_CERT_FILE")

    @staticmethod
    @cache
    def version(exe: str) -> str:
        try:
            out = subprocess.run([exe, "--version"], capture_output=True, text=True, timeout=30, env=agent_env())
            return out.stdout.strip() or "?"
        except (OSError, subprocess.SubprocessError):
            return "?"

    def env(self, tmp: Path) -> dict[str, str]:
        home = tmp / "casa"
        (home / ".config").mkdir(parents=True, exist_ok=True)
        base = {k: v for k, v in os.environ.items() if k in self.KEEP}
        return {**base, "HOME": str(home), "XDG_CONFIG_HOME": str(home / ".config"), "XDG_CACHE_HOME": str(home / ".cache"),
                "XDG_DATA_HOME": _data_home()}

    def config(self) -> dict[str, Any]:
        return {"version": 1, "permission_mode": "auto", "subagents_enabled": False, "mcpServers": {},
                "disabled_tools": list(self.TOOLS), "skip_workspace_trust": True, "auto_update": False,
                "attribution": False, "permissions": {"deny": ["Read(**)", "Write(**)", "Exec(**)", "Fetch(*)"]}}

    def argv(self, exe: str, work: Path, schema: Path | None, out: Path, model: str | None) -> list[str]:
        io = out.parent
        (io / "config.json").write_text(json.dumps(self.config()), encoding="utf-8")
        argv = [exe, "--config", str(io / "config.json"), "--process-model", "in-process", "--permission-mode", "auto",
                "--respect-workspace-trust", "false", "--export", str(io / "conversa.json"),
                "--prompt-file", str(io / "pedido.txt")]
        if model:
            argv += ["--model", model]
        return argv + ["-p"]

    def read(self, exe: str, stdout: str, stderr: str, code: int | None, out: Path, model: str | None) -> AgentAnswer:
        export: dict[str, Any] = {}
        path = out.parent / "conversa.json"
        if path.exists():
            try:
                export = json.loads(path.read_text(encoding="utf-8"))
            except ValueError:
                export = {}
        agent = export.get("agent") or {}
        steps = export.get("steps") or []
        tools = []
        for s in steps:
            for call in s.get("tool_calls") or []:
                name = (call.get("function") or {}).get("name") or call.get("name") or call.get("function_name") or "?"
                if name not in tools:
                    tools.append(str(name))
        metrics = export.get("final_metrics") or {}
        meta = {"agente": self.name, "versao": self.version(exe), "sessao": export.get("session_id"),
                "modelo": agent.get("model_name") or model or "padrão do agente"}
        measures = {k: v for k, v in {"tokens_in": metrics.get("total_prompt_tokens"),
                                      "tokens_cache": metrics.get("total_cached_tokens"),
                                      "tokens_out": metrics.get("total_completion_tokens")}.items() if v is not None}
        if tools:
            return AgentAnswer(failure=f"o agente usou ferramentas: {', '.join(tools)}", error_kind="contrato", meta=meta,
                               measures=measures)
        text = stdout.strip()
        if code == 0 and text:
            return AgentAnswer(text=text, meta=meta, measures=measures)
        lines = [x for x in stderr.strip().splitlines() if x.strip() and "✓" not in x]   # "✓" lines are its sign-in banner
        reason = (lines or ([text] if text else [f"o agente terminou com código {code}"]))[-1]
        low = reason.lower()
        if "log in" in low or "login" in low or "not logged" in low or "unauthorized" in low or "401" in low:
            reason = f"o agente não está autenticado ({self.name} auth login): {reason}"
        return AgentAnswer(failure=reason[:500], error_kind="indisponivel", meta=meta, measures=measures)

    def check(self, exe: str) -> tuple[bool, str]:
        with tempfile.TemporaryDirectory(prefix="aopkb-agente-") as tmp:
            try:
                out = subprocess.run([exe, "auth", "status"], capture_output=True, text=True, timeout=30,
                                     env=self.env(Path(tmp)), cwd=tmp)
            except (OSError, subprocess.SubprocessError) as exc:
                return False, str(exc)
        status = (out.stdout.strip() or out.stderr.strip()).splitlines()
        ok = out.returncode == 0 and bool(status) and status[0].lower().startswith("logged in")
        return ok, f"{self.version(exe)} · {status[0] if status else 'sem estado de login'}"


AGENTS: dict[str, Codex | Devin] = {"codex": Codex(), "devin": Devin()}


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
        (io / "pedido.txt").write_text(prompt, encoding="utf-8")
        argv = await asyncio.to_thread(backend.argv, exe, work, schema_path, out, model)
        env = backend.env(Path(tmp))
        proc = await asyncio.create_subprocess_exec(*argv, cwd=work, env=env, stdin=asyncio.subprocess.PIPE,
                                                    stdout=asyncio.subprocess.PIPE, stderr=asyncio.subprocess.PIPE,
                                                    start_new_session=True)
        try:
            stdin = prompt.encode() if backend.stdin_prompt else b""
            stdout, stderr = await asyncio.wait_for(proc.communicate(stdin), timeout=timeout)
        except TimeoutError:
            return AgentAnswer(failure="o agente não respondeu no prazo", error_kind="prazo", timed_out=True,
                               meta={"agente": agent})
        finally:
            await _stop(proc)
        return await asyncio.to_thread(backend.read, exe, stdout.decode(errors="replace"), stderr.decode(errors="replace"),
                                       proc.returncode, out, model)


async def _stop(proc: asyncio.subprocess.Process) -> None:
    """The agent never outlives its call: on its own deadline or on the caller's (the step's deadline cancels the
    call), its whole process group is killed and reaped before the event loop can close."""
    if proc.returncode is not None:
        return
    with contextlib.suppress(ProcessLookupError, PermissionError):
        os.killpg(proc.pid, signal.SIGKILL)
    with contextlib.suppress(ProcessLookupError):
        proc.kill()
    await asyncio.shield(proc.wait())


def check(agent: str) -> tuple[bool, str]:
    backend = AGENTS.get(agent)
    if backend is None:
        return False, f"agente sem invocação conhecida: {agent}"
    exe = shutil.which(backend.command)
    if exe is None:
        return False, f"agente {agent} não instalado"
    return backend.check(exe)
