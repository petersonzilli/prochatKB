"""Inventory the public parsers without running command handlers."""

from __future__ import annotations

import argparse
import asyncio
import json
import sys
from collections.abc import Callable
from inspect import formatannotation
from pathlib import Path
from typing import Any
from unittest.mock import patch

import httpx
import pytest
from starlette.applications import Starlette
from typer.core import TyperArgument
from typer.main import get_command

from aopkb.cli import common
from aopkb.cli.app import app
from cnpjota import cli as cnpjota
from cnpjota.site import create_app as cnpjota_app
from simbanco import cli as simbanco
from simbanco.app import create_app as simbanco_app

FIXTURE = Path(__file__).with_name("fixtures") / "cli-contract.json"


def typer_rows(command: Any, path: str) -> dict[str, Any]:
    params: list[dict[str, Any]] = []
    for param in command.params:
        entry: dict[str, Any]
        if isinstance(param, TyperArgument):
            entry = {"argument": param.metavar or param.name}
        else:
            entry = {"flags": param.opts + param.secondary_opts}
        entry["type"] = formatannotation(param.type_descriptor.annotation)
        switch = getattr(param, "is_flag", False)
        entry["arity"] = 0 if switch else param.nargs
        if param.required:
            entry["required"] = True
        else:
            entry["default"] = param.default
        if switch:
            entry["switch"] = True
        if param.multiple:
            entry["repeatable"] = True
        if param.envvar:
            entry["envvar"] = param.envvar
        params.append(entry)
    row: dict[str, Any] = {"params": params}
    if hasattr(command, "commands"):
        row["no_args_is_help"] = command.no_args_is_help
    if command.add_help_option:
        row["help"] = command.context_settings.get("help_option_names", ["--help"])
    rows = {path: row}
    for name, child in sorted(getattr(command, "commands", {}).items()):
        rows.update(typer_rows(child, f"{path} {name}"))
    return rows


class ParserCaptured(Exception):
    def __init__(self, parser: argparse.ArgumentParser) -> None:
        self.parser = parser


def capture_parser(main: Callable[[], None]) -> argparse.ArgumentParser:
    def stop(parser: argparse.ArgumentParser) -> None:
        raise ParserCaptured(parser)

    # Both simulator entry points build their parser before accessing station data or the network.
    with patch.object(argparse.ArgumentParser, "parse_args", stop):
        try:
            main()
        except ParserCaptured as captured:
            return captured.parser
    raise AssertionError("the CLI did not invoke its parser")


def argparse_rows(parser: argparse.ArgumentParser, path: str) -> dict[str, Any]:
    params: list[dict[str, Any]] = []
    row: dict[str, Any] = {"params": params}
    children: dict[str, Any] = {}
    for action in parser._actions:
        if isinstance(action, argparse._SubParsersAction):
            row["subcommand_required"] = action.required
            for name, child in sorted(action.choices.items()):
                children.update(argparse_rows(child, f"{path} {name}"))
            continue
        if isinstance(action, argparse._HelpAction):
            row["help"] = action.option_strings
            continue
        entry: dict[str, Any] = {"flags": action.option_strings} if action.option_strings else {"argument": action.dest}
        value_type = action.type or str
        entry["type"] = "bool" if action.nargs == 0 else getattr(value_type, "__name__", str(value_type))
        entry["arity"] = 1 if action.nargs is None else action.nargs
        if action.required:
            entry["required"] = True
        else:
            entry["default"] = action.default
        if action.choices is not None:
            entry["choices"] = list(action.choices)
        if isinstance(action, argparse._AppendAction):
            entry["repeatable"] = True
        params.append(entry)
    if parser._mutually_exclusive_groups:
        row["mutually_exclusive"] = [
            {"required": group.required, "flags": [flag for action in group._group_actions for flag in action.option_strings]}
            for group in parser._mutually_exclusive_groups
        ]
    return {path: row, **children}


def inventory() -> dict[str, Any]:
    return {
        "aopkb_exit_codes": {name: getattr(common, name) for name in ("OK", "USAGE", "COMPILE", "REFUSED", "WAITING", "FAILED")},
        "commands": {
            **typer_rows(get_command(app), "aopkb"),
            **argparse_rows(capture_parser(simbanco.main), "simbanco"),
            **argparse_rows(capture_parser(cnpjota.main), "cnpjota"),
        },
    }


def test_registered_cli_contract() -> None:
    assert inventory() == json.loads(FIXTURE.read_text(encoding="utf-8"))


async def request_in_process(service: Starlette, method: str, url: str, timeout: int) -> httpx.Response:
    async with httpx.AsyncClient(transport=httpx.ASGITransport(app=service), timeout=timeout) as client:
        return await client.request(method, url)


def test_simbanco_no_ar_json(tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str]) -> None:
    monkeypatch.setenv("SIMBANCO_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["simbanco", "no-ar"])
    service = simbanco_app(tmp_path, simbanco.SEED, simbanco.DEFAULT_PORT)

    def request(method: str, url: str, *, timeout: int) -> httpx.Response:
        assert url == "http://127.0.0.1:8791/saude"
        return asyncio.run(request_in_process(service, method, url, timeout))

    monkeypatch.setattr(httpx, "request", request)
    simbanco.main()
    captured = capsys.readouterr()
    assert not captured.err
    payload = json.loads(captured.out)
    assert set(payload) == {"servico", "pid", "porta", "dados", "desde", "relogio", "falhas", "carregado"}
    assert (payload["servico"], payload["porta"], payload["dados"]) == ("simbanco", 8791, str(tmp_path))


@pytest.mark.parametrize("command", ["no-ar", "situacao"])
def test_cnpjota_status_json(
    command: str, tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CNPJOTA_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["cnpjota", command])
    service = cnpjota_app(tmp_path)

    def get(url: str, *, timeout: int) -> httpx.Response:
        assert url == "http://127.0.0.1:8790/saude"
        return asyncio.run(request_in_process(service, "GET", url, timeout))

    monkeypatch.setattr(httpx, "get", get)
    cnpjota.main()
    captured = capsys.readouterr()
    assert not captured.err
    payload = json.loads(captured.out)
    assert set(payload) == {"servico", "pid", "porta", "dados", "empresas", "contas", "verificacao_apos", "aviso", "desde"}
    assert (payload["servico"], payload["porta"], payload["dados"]) == ("cnpjota", 8790, str(tmp_path))


def test_cnpjota_ingestion_reports_unavailable(
    tmp_path: Path, monkeypatch: pytest.MonkeyPatch, capsys: pytest.CaptureFixture[str],
) -> None:
    monkeypatch.setenv("CNPJOTA_HOME", str(tmp_path))
    monkeypatch.setattr(sys, "argv", ["cnpjota", "ingerir", str(tmp_path), "--uf", "SP"])
    with pytest.raises(SystemExit) as exit_info:
        cnpjota.main()
    captured = capsys.readouterr()
    assert exit_info.value.code == 1
    assert not captured.out and "não faz parte desta versão" in captured.err


if __name__ == "__main__":
    # Keep one command per line for readable diffs.
    current = inventory()
    exits = json.dumps(current["aopkb_exit_codes"])
    commands = ",\n".join(f"    {json.dumps(path)}: {json.dumps(row)}" for path, row in current["commands"].items())
    print(f'{{\n  "aopkb_exit_codes": {exits},\n  "commands": {{\n{commands}\n  }}\n}}')
