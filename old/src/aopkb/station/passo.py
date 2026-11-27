"""Navegacao passo a passo, a mesma na execucao e no replay (B-06, D-78).

A cada passo mostrado em detalhe, quem acompanha escolhe como seguir: o proximo passo em detalhe,
avancar ate um ponto sem parar, passar de leve por um tipo de passo ja conhecido, ou ir ate o fim.
A navegacao so le: nada vai para a trilha.
"""

from __future__ import annotations

import asyncio
import sys
from collections.abc import Callable
from typing import Any

from aopkb.core.blueprint import STEP_KINDS
from aopkb.core.ports import StepView, TrailPort
from aopkb.core.records import Event, EventType

AJUDA = f"""Comandos:
  Enter                   o proximo passo, em detalhe
  ate <linha|passo|tipo>  avanca sem parar ate a linha (61), o passo (p2.3.1) ou o proximo passo do tipo
  resumir <tipo>          passos desse tipo passam em uma linha, sem parar
  detalhar <tipo>         passos desse tipo voltam a parar em detalhe
  fim                     segue ate o fim, um passo por linha
  sair                    para aqui
Tipos: {", ".join(STEP_KINDS)}"""


class Leave(BaseException):
    """`sair`. Na execucao, encerra o comando como uma queda: a execucao continua depois com `retomar`."""

    def __init__(self, run_id: str = "") -> None:
        super().__init__(run_id)
        self.run_id = run_id


def _say(text: str, nl: bool = True) -> None:
    """A saida da navegacao no terminal. O painel nao a usa: ele le `Navigator` e `happened` e mostra na tela."""
    sys.stdout.write(text + ("\n" if nl else ""))
    sys.stdout.flush()


def _read(prompt: str) -> str:
    _say(prompt, nl=False)
    line = sys.stdin.readline()
    if not line:
        raise EOFError
    if not sys.stdin.isatty():
        _say(line.rstrip("\n"))  # comandos vindos de um arquivo: o registro fica legivel
    return line


class Navigator:
    def __init__(self, *, read: Callable[[str], str] = _read) -> None:
        self.read = read
        self.interactive = True  # sem entrada (fim do arquivo), segue tudo em detalhe, sem perguntar
        self.summarized: set[str] = set()
        self.target: str | None = None
        self.to_end = False

    def wants_detail(self, kind: str, step_id: str, line: int | None) -> bool:
        if self.target is not None:
            if self.target in (kind, step_id) or (self.target.isdigit() and int(self.target) == line):
                self.target = None
                return True
            return False
        return not self.to_end and kind not in self.summarized

    def ask(self) -> None:
        """Espera o comando de quem acompanha. Volta quando e para seguir."""
        while self.interactive:
            try:
                text = self.read("passo> ").strip()
            except EOFError:
                self.interactive = False
                return
            word, _, argument = text.partition(" ")
            argument = argument.strip()
            if not text:
                return
            if word == "ate" and (argument in STEP_KINDS or argument.isdigit() or argument.startswith("p")):
                self.target = argument
                return
            if word in ("resumir", "detalhar") and argument in STEP_KINDS:
                (self.summarized.add if word == "resumir" else self.summarized.discard)(argument)
                _say(f"  passos de {argument}: {'em uma linha' if word == 'resumir' else 'em detalhe'}")
                continue
            if word == "fim":
                self.to_end = True
                return
            if word == "sair":
                raise Leave
            _say(AJUDA)


def short(value: Any, limit: int = 160) -> str:
    import json

    text = json.dumps(value, ensure_ascii=False, default=str)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def happened(event: Event) -> str | None:
    """Uma linha para cada coisa que um passo fez. O resto da trilha fica para `auditar --trilha`."""
    data = event.data
    match event.type:
        case EventType.ATTEMPT_FINISHED:
            return f"tentativa {data.get('attempt')}: {data.get('result')}" + (f" ({data['reason']})" if data.get("reason") else "")
        case EventType.BRANCH_TAKEN:
            if "by" in data:
                return f"escolha: {short(data['key'])} -> " + (f"caso {data['case']}" if data.get("case") else "outro")
            return f"condicao: {data.get('when') or 'nenhum ramo'}"
        case EventType.STEP_FINISHED:
            return ("gravou: " + short(data["writes"]) if data.get("writes") else "") + (
                f" encerrou como {data['ended']}" if data.get("ended") else ""
            ) or None
        case EventType.INTERRUPT_OPENED:
            return f"pergunta aberta a {data.get('role')}: {data.get('question')}"
        case EventType.STEP_PAUSED:
            return f"pausou: {data.get('reason')}"
        case EventType.ASSISTANCE_REQUESTED:
            return f"chamou o operador na janela: {data.get('reason')}"
        case EventType.CUA_ACTION:
            from .leitura import cua_action

            return cua_action(data)
    return None


class ExecutionStepper:
    """O observador da execucao passo a passo: mostra o que aconteceu e o proximo passo, e espera a pessoa."""

    def __init__(self, trail: TrailPort, navigator: Navigator) -> None:
        self.trail, self.navigator = trail, navigator
        self.lock = asyncio.Lock()  # em um laco paralelo, um passo de cada vez na tela
        self.seen = 0
        self.detail = False

    def flush(self, run_id: str) -> None:
        """O que aconteceu desde o ultimo passo mostrado. So depois de um passo em detalhe."""
        events = [event for event in self.trail.events(run_id) if event.event_id > self.seen]
        if events:
            self.seen = events[-1].event_id
        if self.detail:
            for event in events:
                line = happened(event)
                if line:
                    _say(f"    {event.call_id or '-'}: {line}")

    async def before_step(self, view: StepView) -> None:
        async with self.lock:
            self.flush(view.run_id)
            where = f"{view.call_id} · {view.aop.split('/')[-1]}.v{view.version} · passo {view.step_id}" + (
                f" · item {view.iteration}" if view.iteration else ""
            )
            self.detail = self.navigator.wants_detail(view.kind, view.step_id, view.line)
            if not self.detail:
                _say(f"  · {where} · {view.kind} · linha {view.line}: {view.line_text}")
                return
            _say(f"\n{where} · {view.kind}")
            _say(f"  > {view.line:>3}  {view.line_text}")
            if view.reads:
                _say(f"    vai ler: {short(view.reads)}")
            try:
                await asyncio.to_thread(self.navigator.ask)
            except Leave:
                raise Leave(view.run_id) from None
