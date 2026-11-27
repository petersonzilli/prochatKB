"""Leitura do portugues estruturado (docs/specs/linguagem-aop.md).

O resultado e um documento: os mesmos dados do blueprint, sem o que o
compilador calcula (ids, linhas, efeitos, campos lidos e gravados, limites
calculados e assinatura). Cada passo guarda em `src` a linha em que foi escrito.
"""

from __future__ import annotations

import difflib
import re
from typing import Any

from aopkb.core import expressions
from aopkb.core.durations import to_seconds
from aopkb.core.ids import AOP_NAME_RE, AOP_REF_RE

from .errors import AopSyntaxError, Problem

Doc = dict[str, Any]

HEADER = {  # chave do texto -> chave do documento, na ordem canonica
    "aop": "aop",
    "versao": "version",
    "nome": "name",
    "descricao": "description",
    "entradas": "inputs",
    "saidas": "outputs",
    "saidas_condicionais": "optional_outputs",
    "desfechos": "outcomes",
    "recursos": "resources",
    "guardrails": "guardrails",
    "alcadas": "alcadas",
    "limites": "limits",
}
REQUIRED = ("aop", "versao", "nome", "descricao", "entradas", "saidas", "recursos", "limites")
LIMITS = {"tempo_maquina": "machine_time", "espera_humana": "human_wait", "chamadas_de_modelo": "model_calls"}
EXECUTAR_OPTIONS = {
    "com": "args",
    "instrucao": "instruction",
    "pos_condicao": "postcondition",
    "ajustavel": "adjustable_by",
    "tentativas": "attempts",
    "prazo": "timeout",
    "ao_esgotar": "on_exhausted",
}
SOLICITAR_OPTIONS = {
    "pergunta": "question",
    "mostrar": "show",
    "campos": "fields",
    "alcada": "alcada",
    "prazo": "timeout",
    "ao_expirar": "on_timeout",
}
VERBS = ("executar", "calcular", "chamar", "solicitar", "se", "escolher", "repetir", "para cada", "checkpoint", "devolver", "encerrar")
_NAME = r"[a-z_][a-z0-9_]*"
_TARGETS = rf"(?P<targets>{_NAME}(?:\s*,\s*{_NAME})*)"
_DOTTED = rf"{_NAME}(?:\.{_NAME})*"


def _fail(code: str, line: int, message: str, excerpt: str = "", hint: str = "") -> AopSyntaxError:
    return AopSyntaxError(Problem(code, line, message, excerpt, hint))


def split_comment(text: str) -> tuple[str, str | None]:
    """Separa o comentario do fim da linha, sem confundir `#` dentro de aspas."""
    quoted = False
    for index, char in enumerate(text):
        if char == '"' and (index == 0 or text[index - 1] != "\\"):
            quoted = not quoted
        elif char == "#" and not quoted:
            return text[:index].rstrip(), text[index + 1 :].strip()
    return text.rstrip(), None


def split_top(text: str, separator: str = ",") -> list[str]:
    """Divide por virgulas que estao fora de aspas e de parenteses."""
    parts, depth, quoted, current = [], 0, False, ""
    for index, char in enumerate(text):
        if char == '"' and (index == 0 or text[index - 1] != "\\"):
            quoted = not quoted
        elif not quoted and char == "(":
            depth += 1
        elif not quoted and char == ")":
            depth -= 1
        if char == separator and not quoted and depth == 0:
            parts.append(current.strip())
            current = ""
        else:
            current += char
    if current.strip() or parts:
        parts.append(current.strip())
    return parts


def unquote(text: str, line: int, raw: str) -> str:
    text = text.strip()
    if len(text) < 2 or text[0] != '"' or text[-1] != '"':
        raise _fail("L013", line, "texto esperado entre aspas", raw, 'Escreva o texto entre aspas duplas: "..."')
    return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")


class _Line:
    __slots__ = ("comments", "indent", "number", "raw", "text", "trailing")

    def __init__(self, number: int, indent: int, text: str, raw: str, comments: list[str], trailing: str | None) -> None:
        self.number, self.indent, self.text, self.raw, self.comments, self.trailing = number, indent, text, raw, comments, trailing

    @property
    def comment(self) -> str | None:
        return "\n".join(self.comments) if self.comments else None


def _lines(text: str) -> list[_Line]:
    lines: list[_Line] = []
    pending: list[str] = []
    pending_at = 0
    for number, raw in enumerate(text.splitlines(), start=1):
        if "\t" in raw:
            raise _fail("L003", number, "tabulacao na linha", raw, "Use dois espacos por nivel de indentacao.")
        stripped = raw.strip()
        if not stripped:
            continue
        if stripped.startswith("#"):
            pending.append(stripped[1:].strip())
            pending_at = number
            continue
        indent = len(raw) - len(raw.lstrip(" "))
        if indent % 2:
            raise _fail("L003", number, "indentacao invalida", raw, "Use dois espacos por nivel de indentacao.")
        body, trailing = split_comment(stripped)
        lines.append(_Line(number, indent, body, raw, pending, trailing))
        pending = []
    if pending:
        raise _fail(
            "L012",
            pending_at,
            "comentario que nao antecede nada",
            "# " + pending[-1],
            "Um comentario fica logo acima de uma instrucao ou de uma chave do cabecalho.",
        )
    return lines


def _names(value: str, line: _Line, *, empty: tuple[str, ...] = ()) -> list[str]:
    if value.strip() in empty:
        return []
    names = [item.strip() for item in value.split(",")]
    for name in names:
        if not re.fullmatch(_DOTTED, name):
            raise _fail("L013", line.number, f'nome invalido: "{name}"', line.raw, "Use nomes do catalogo, separados por virgula.")
    return names


def _expression(text: str, line: _Line) -> str:
    text = text.strip()
    try:
        expressions.parse(text)
    except expressions.ExpressionError:
        raise _fail(
            "L013",
            line.number,
            f'expressao invalida: "{text}"',
            line.raw,
            "Uma expressao compara campos e valores com ==, !=, <, <=, >, >=, e, ou, nao, vazio(x) e tamanho(x).",
        ) from None
    return text


def _arguments(text: str, line: _Line) -> dict[str, str]:
    arguments: dict[str, str] = {}
    for part in split_top(text):
        name, separator, value = part.partition("=")
        name = name.strip()
        if not separator or not re.fullmatch(_NAME, name) or value.startswith("="):
            raise _fail("L013", line.number, f'argumento invalido: "{part}"', line.raw, "Escreva os argumentos como parametro = expressao.")
        if name in arguments:
            raise _fail("L008", line.number, f'argumento repetido: "{name}"', line.raw)
        arguments[name] = _expression(value, line)
    return arguments


def _literal(text: str, line: _Line) -> Any:
    """Um valor escrito: texto entre aspas, numero, logico ou valor de enumeracao."""
    text = text.strip()
    if text.startswith('"'):
        return unquote(text, line.number, line.raw)
    if re.fullmatch(r"\d+", text):
        return int(text)
    if text in ("verdadeiro", "falso"):
        return text == "verdadeiro"
    if re.fullmatch(_NAME, text) or re.fullmatch(r"\d{4}-\d{2}-\d{2}|(?:\d+(?:h|min|s))+", text):
        return text
    raise _fail("L013", line.number, f'valor invalido: "{text}"', line.raw)


def _integer(text: str, line: _Line, what: str) -> int:
    if not re.fullmatch(r"[1-9]\d*", text.strip()):
        raise _fail("L013", line.number, f"{what}: esperado um numero inteiro maior que zero", line.raw)
    return int(text)


def _duration(text: str, line: _Line) -> str:
    try:
        to_seconds(text.strip())
    except ValueError:
        raise _fail("L013", line.number, f'duracao invalida: "{text.strip()}"', line.raw, "Exemplos: 30s, 5min, 24h, 3min10s.") from None
    return text.strip()


def _treatment(text: str, line: _Line, *, interrupt: bool) -> Any:
    text = text.strip()
    if text == "pausar":
        return "pause"
    match = re.fullmatch(rf"encerrar como ({_NAME})", text)
    if match:
        return {"end": match[1]}
    if interrupt and text.startswith("seguir com "):
        values: dict[str, Any] = {}
        for part in split_top(text[len("seguir com ") :]):
            name, separator, value = part.partition("=")
            if not separator or not re.fullmatch(_NAME, name.strip()):
                raise _fail("L013", line.number, f'valor invalido: "{part}"', line.raw, "Escreva: seguir com campo = valor.")
            values[name.strip()] = _literal(value, line)
        return {"continue_with": values}
    options = "pausar, encerrar como <desfecho> ou seguir com <campo> = <valor>" if interrupt else "pausar ou encerrar como <desfecho>"
    raise _fail("L008", line.number, f'tratamento desconhecido: "{text}"', line.raw, f"Os tratamentos sao: {options}.")


class _Parser:
    def __init__(self, text: str) -> None:
        self.lines = _lines(text)
        self.position = 0

    def _peek(self) -> _Line | None:
        return self.lines[self.position] if self.position < len(self.lines) else None

    def _take(self) -> _Line:
        line = self.lines[self.position]
        self.position += 1
        return line

    def _no_trailing(self, line: _Line) -> None:
        if line.trailing is not None:
            raise _fail(
                "L012",
                line.number,
                "comentario no fim da linha",
                line.raw,
                "So uma linha `quando` aceita comentario no fim. Ponha o comentario na linha de cima.",
            )

    # --- cabecalho ---

    def parse(self) -> Doc:
        doc: Doc = {"comments": {}, "optional_outputs": [], "outcomes": [], "guardrails": [], "alcadas": {}}
        seen: dict[str, _Line] = {}
        while (line := self._peek()) is not None and line.indent == 0 and line.text != "passos:":
            self._take()
            self._no_trailing(line)
            key, separator, value = line.text.partition(":")
            key, value = key.strip(), value.strip()
            if not separator or key not in HEADER:
                close = difflib.get_close_matches(key, HEADER, n=1)
                raise _fail(
                    "L002",
                    line.number,
                    f'chave do cabecalho desconhecida: "{key}"',
                    line.raw,
                    f'Voce quis dizer "{close[0]}"?' if close else "As chaves sao: " + ", ".join(HEADER) + ".",
                )
            if key in seen:
                raise _fail("L002", line.number, f'chave do cabecalho repetida: "{key}"', line.raw)
            seen[key] = line
            if line.comment:
                doc["comments"][key] = line.comment
            doc[HEADER[key]] = self._header_value(key, value, line)
        last = self.lines[self.position - 1].number if self.position else 1
        for key in REQUIRED:
            if key not in seen:
                raise _fail(
                    "L001", last, f'chave obrigatoria do cabecalho ausente: "{key}"', hint=f"Acrescente a linha `{key}: ...` ao cabecalho."
                )
        line = self._peek()
        if line is None or line.text != "passos:" or line.indent:
            where = line or self.lines[-1]
            raise _fail("L007", where.number, "esperado `passos:` depois do cabecalho", where.raw)
        self._take()
        self._no_trailing(line)
        if line.comments:
            raise _fail("L012", line.number, "comentario que nao antecede nada", line.raw, "`passos:` nao aceita comentario.")
        doc["body"] = self._block(2)
        extra = self._peek()
        if extra is not None:
            raise _fail("L003", extra.number, "indentacao invalida", extra.raw, "Os passos ficam dentro de `passos:`, com dois espacos.")
        if not doc["body"]:
            raise _fail("L007", line.number, "a AOP nao tem passos", line.raw)
        return doc

    def _header_value(self, key: str, value: str, line: _Line) -> Any:
        if key == "aop":
            if not AOP_NAME_RE.match(value):
                raise _fail(
                    "L004",
                    line.number,
                    f'identificador de AOP fora do formato: "{value}"',
                    line.raw,
                    "O formato e dominio.subdominio/nome, sem a versao.",
                )
            return value
        if key == "versao":
            return _integer(value, line, "versao")
        if key in ("nome", "descricao"):
            if not value:
                raise _fail("L001", line.number, f"`{key}` esta vazio", line.raw)
            return value
        if key in ("alcadas", "limites"):
            if value:
                raise _fail("L003", line.number, f"`{key}:` tem um item por linha, indentado", line.raw)
            entries: dict[str, Any] = {}
            while (item := self._peek()) is not None and item.indent == 2:
                self._take()
                self._no_trailing(item)
                name, separator, text = item.text.partition(":")
                name = name.strip()
                if not separator or name in entries:
                    raise _fail("L002", item.number, f'item invalido ou repetido em `{key}`: "{name}"', item.raw)
                if key == "limites":
                    if name not in LIMITS:
                        raise _fail(
                            "L002", item.number, f'limite desconhecido: "{name}"', item.raw, "Os limites sao: " + ", ".join(LIMITS) + "."
                        )
                    entries[LIMITS[name]] = int(text) if name == "chamadas_de_modelo" and text.strip().isdigit() else _duration(text, item)
                    if name == "chamadas_de_modelo" and not text.strip().isdigit():
                        raise _fail("L013", item.number, "chamadas_de_modelo: esperado um numero inteiro", item.raw)
                else:
                    entries[name] = _names(text, item)
            if key == "limites" and set(entries) != set(LIMITS.values()):
                raise _fail("L001", line.number, "`limites` precisa de tempo_maquina, espera_humana e chamadas_de_modelo", line.raw)
            return entries
        return _names(value, line, empty=("nenhuma", "nenhum", ""))

    # --- passos ---

    def _block(self, indent: int, *, in_foreach: bool = False) -> list[dict[str, Any]]:
        steps: list[dict[str, Any]] = []
        while (line := self._peek()) is not None and line.indent >= indent:
            if line.indent > indent:
                raise _fail("L003", line.number, "indentacao invalida", line.raw, "Esta linha esta mais a direita do que o bloco permite.")
            if steps and steps[-1]["kind"] in ("return", "end"):
                raise _fail(
                    "L014",
                    line.number,
                    "instrucao depois de `devolver` ou `encerrar` no mesmo bloco",
                    line.raw,
                    "Nada roda depois de `devolver` ou `encerrar`. Remova a instrucao ou mova-a para antes.",
                )
            if line.text.startswith("coletar "):
                if in_foreach:
                    break  # fecha o bloco de um `para cada`
                raise _fail(
                    "L010", line.number, "`coletar` fora de `para cada`", line.raw, "`coletar` e a ultima linha do bloco de um `para cada`."
                )
            self._take()
            self._no_trailing(line)
            step = self._statement(line, indent)
            step["comment"] = line.comment
            step["src"] = line.number
            steps.append(step)
        return steps

    def _options(self, indent: int, known: dict[str, str], head: _Line) -> dict[str, tuple[str, _Line]]:
        found: dict[str, tuple[str, _Line]] = {}
        while (line := self._peek()) is not None and line.indent == indent:
            self._take()
            self._no_trailing(line)
            if line.comments:
                raise _fail("L012", line.number, "comentario acima de uma opcao", line.raw, "Ponha o comentario acima da instrucao.")
            key, separator, value = line.text.partition(":")
            key = key.strip()
            if not separator or key not in known:
                close = difflib.get_close_matches(key, known, n=1)
                raise _fail(
                    "L008",
                    line.number,
                    f'opcao desconhecida: "{key}"',
                    line.raw,
                    (f'Voce quis dizer "{close[0]}"? ' if close else "") + "As opcoes sao: " + ", ".join(known) + ".",
                )
            if key in found:
                raise _fail("L008", line.number, f'opcao repetida: "{key}"', line.raw)
            found[key] = (value.strip(), line)
        if (line := self._peek()) is not None and line.indent > indent:
            raise _fail("L003", line.number, "indentacao invalida", line.raw)
        if not found:
            raise _fail("L008", head.number, "bloco de opcoes vazio", head.raw)
        return found

    def _if(self, line: _Line, indent: int, match: re.Match[str]) -> dict[str, Any]:
        """`se`, com os `senao se` e o `senao` do mesmo nivel."""
        branches = [{"when": _expression(match[1], line), "body": self._body(indent, line)}]
        while (nxt := self._peek()) is not None and nxt.indent == indent and nxt.text.startswith("senao"):
            self._take()
            self._no_trailing(nxt)
            if nxt.comments:
                raise _fail("L012", nxt.number, "comentario acima de `senao`", nxt.raw, "Ponha o comentario acima do `se`.")
            if branches[-1]["when"] == "otherwise":
                raise _fail("L007", nxt.number, "`senao` precisa ser o ultimo ramo", nxt.raw)
            if nxt.text == "senao:":
                branches.append({"when": "otherwise", "body": self._body(indent, nxt)})
            elif other := re.fullmatch(r"senao se (.+):", nxt.text):
                branches.append({"when": _expression(other[1], nxt), "body": self._body(indent, nxt)})
            else:
                raise _fail("L007", nxt.number, "ramo mal escrito", nxt.raw, "Escreva `senao se <condicao>:` ou `senao:`.")
        return {"kind": "if", "branches": branches}

    def _loop(self, line: _Line, indent: int, text: str) -> dict[str, Any]:
        """`repetir ate <condicao>, no maximo <N> vezes:`, com o `ao_esgotar` opcional."""
        match = re.fullmatch(r"repetir ate (.+), no maximo (\d+) vezes:", text)
        if not match:
            code = "L009" if "no maximo" not in text else "L007"
            raise _fail(
                code,
                line.number,
                "laco sem teto" if code == "L009" else "laco mal escrito",
                line.raw,
                "Escreva: repetir ate <condicao>, no maximo <N> vezes:",
            )
        step = {
            "kind": "loop",
            "until": _expression(match[1], line),
            "max_iterations": _integer(match[2], line, "no maximo"),
            "body": self._body(indent, line),
            "on_exhausted": "pause",
        }
        if (nxt := self._peek()) is not None and nxt.indent == indent and nxt.text.startswith("ao_esgotar:"):
            self._take()
            self._no_trailing(nxt)
            step["on_exhausted"] = _treatment(nxt.text.partition(":")[2], nxt, interrupt=False)
        return step

    def _foreach(self, line: _Line, indent: int, text: str, match: re.Match[str]) -> dict[str, Any]:
        """`<lista> = para cada <item> em <origem>, no maximo <N> itens:`, fechado por `coletar`."""
        head = re.fullmatch(rf"({_NAME}) em (.+?), no maximo (\d+) itens(?:, em paralelo ate (\d+))?:", match[2])
        if not head:
            code = "L009" if "no maximo" not in text else "L007"
            raise _fail(
                code,
                line.number,
                "laco sem teto" if code == "L009" else "laco mal escrito",
                line.raw,
                "Escreva: <lista> = para cada <item> em <origem>, no maximo <N> itens[, em paralelo ate <K>]:",
            )
        body = self._body(indent, line, allow_empty=True)
        collect = self._peek()
        if collect is None or collect.indent != indent + 2 or not collect.text.startswith("coletar "):
            raise _fail(
                "L010",
                line.number,
                "`para cada` sem `coletar`",
                line.raw,
                "A ultima linha do bloco diz o campo que forma a lista: coletar <campo>",
            )
        self._take()
        self._no_trailing(collect)
        field = collect.text[len("coletar ") :].strip()
        if not re.fullmatch(_NAME, field) or not body:
            raise _fail("L010", collect.number, "`coletar` invalido ou bloco vazio", collect.raw)
        if (after := self._peek()) is not None and after.indent >= indent + 2:
            raise _fail("L010", after.number, "instrucao depois de `coletar`", after.raw, "`coletar` e a ultima linha do bloco.")
        return {
            "kind": "foreach",
            "targets": [match[1]],
            "item": head[1],
            "source": _expression(head[2], line),
            "max_items": _integer(head[3], line, "no maximo"),
            "parallel": int(head[4]) if head[4] else None,
            "collect": field,
            "body": body,
        }

    def _interrupt(self, line: _Line, indent: int, match: re.Match[str]) -> dict[str, Any]:
        """`solicitar a <papel>:`, com as opcoes do bloco."""
        options = self._options(indent + 2, SOLICITAR_OPTIONS, line)
        step: dict[str, Any] = {
            "kind": "interrupt",
            "role": match[1],
            "question": None,
            "show": [],
            "fields": [],
            "alcada": None,
            "timeout": None,
            "on_timeout": None,
        }
        for key, (value, at) in options.items():
            if key == "pergunta":
                step["question"] = unquote(value, at.number, at.raw)
            elif key in ("mostrar", "campos"):
                step[SOLICITAR_OPTIONS[key]] = _names(value, at)
            elif key == "alcada":
                step["alcada"] = _names(value, at)[0]
            elif key == "prazo":
                step["timeout"] = _duration(value, at)
            else:
                step["on_timeout"] = _treatment(value, at, interrupt=True)
        return step

    def _invoke(self, line: _Line, indent: int, match: re.Match[str]) -> dict[str, Any]:
        """`<alvos> = executar <integracao>`, com `com` na linha ou com o bloco de opcoes."""
        step = {
            "kind": "action",
            "op": "invoke",
            "integration": match["name"],
            "targets": _names(match["targets"], line),
            "args": _arguments(match["args"], line) if match["args"] else {},
        }
        if match["block"]:
            if match["args"]:
                raise _fail(
                    "L008",
                    line.number,
                    "`com` na linha e bloco de opcoes ao mesmo tempo",
                    line.raw,
                    "Com outras opcoes, `com:` vai dentro do bloco.",
                )
            for key, (value, at) in self._options(indent + 2, EXECUTAR_OPTIONS, line).items():
                name = EXECUTAR_OPTIONS[key]
                if key == "com":
                    step["args"] = _arguments(value, at)
                elif key == "instrucao":
                    step[name] = unquote(value, at.number, at.raw)
                elif key == "pos_condicao":
                    step[name] = _expression(value, at)
                elif key == "ajustavel":
                    step[name] = _names(value, at)[0]
                elif key == "tentativas":
                    step[name] = _integer(value, at, "tentativas")
                elif key == "prazo":
                    step[name] = _duration(value, at)
                else:
                    step[name] = _treatment(value, at, interrupt=False)
        return step

    def _call(self, line: _Line, match: re.Match[str]) -> dict[str, Any]:
        """`<alvos> = chamar <dominio.subdominio/nome.vN>`: a versao e obrigatoria."""
        ref = AOP_REF_RE.match(match["ref"])
        if not ref:
            code = "L011" if AOP_NAME_RE.match(match["ref"]) else "L004"
            raise _fail(
                code,
                line.number,
                "chamada sem versao" if code == "L011" else "identificador de AOP fora do formato",
                line.raw,
                "A versao e obrigatoria: chamar dominio.subdominio/nome.v<N>",
            )
        return {
            "kind": "call",
            "aop": ref["aop"],
            "version": int(ref["version"]),
            "targets": _names(match["targets"], line),
            "args": _arguments(match["args"], line) if match["args"] else {},
        }

    def _statement(self, line: _Line, indent: int) -> dict[str, Any]:
        text = line.text
        if match := re.fullmatch(r"se (.+):", text):
            return self._if(line, indent, match)
        if text.startswith("senao"):
            raise _fail("L007", line.number, "`senao` sem um `se` antes", line.raw)
        if match := re.fullmatch(r"escolher conforme (.+):", text):
            return self._switch(_expression(match[1], line), line, indent)
        if text.startswith(("escolher", "quando", "outro")):
            raise _fail(
                "L007",
                line.number,
                "escolha mal escrita",
                line.raw,
                "Escreva `escolher conforme <expressao>:` e, dentro, `quando <valor>, <valor>:` e por ultimo `outro:`.",
            )
        if text.startswith("repetir"):
            return self._loop(line, indent, text)
        if match := re.fullmatch(rf"({_NAME}) = para cada (.+)", text):
            return self._foreach(line, indent, text, match)
        if text.startswith("coletar"):
            raise _fail("L010", line.number, "`coletar` fora de `para cada`", line.raw)
        if match := re.fullmatch(rf"solicitar a ({_NAME}):", text):
            return self._interrupt(line, indent, match)
        if match := re.fullmatch(r'checkpoint (".*")', text):
            return {"kind": "checkpoint", "name": unquote(match[1], line.number, line.raw)}
        if match := re.fullmatch(r"devolver(?: (.*))?", text):
            return {"kind": "return", "fields": _names(match[1] or "", line, empty=("",))}
        if match := re.fullmatch(rf"encerrar como ({_NAME})", text):
            return {"kind": "end", "outcome": match[1]}
        if match := re.fullmatch(rf"{_TARGETS} = executar (?P<name>{_DOTTED})(?: com (?P<args>[^:].*?))?(?P<block>:)?", text):
            return self._invoke(line, indent, match)
        if match := re.fullmatch(rf"{_TARGETS} = calcular (?P<name>{_DOTTED})(?: com (?P<args>.+))?", text):
            return {
                "kind": "action",
                "op": "compute",
                "function": match["name"],
                "targets": _names(match["targets"], line),
                "args": _arguments(match["args"], line) if match["args"] else {},
            }
        if match := re.fullmatch(rf"{_TARGETS} = chamar (?P<ref>\S+?)(?: com (?P<args>.+))?", text):
            return self._call(line, match)
        word = text.split()[0] if text.split() else ""
        if match := re.fullmatch(rf"({_NAME}) = (.+)", text):
            try:
                expressions.parse(match[2].strip())
            except expressions.ExpressionError:
                if " " not in match[2].strip():
                    _expression(match[2], line)  # levanta L013
                word = match[2].split()[0]  # parece uma instrucao com o verbo errado
            else:
                return {"kind": "action", "op": "assign", "targets": [match[1]], "args": {"value": match[2].strip()}}
        close = difflib.get_close_matches(word, VERBS, n=1)
        raise _fail(
            "L007",
            line.number,
            f'instrucao desconhecida "{word}"',
            line.raw,
            "As instrucoes sao: executar, calcular, chamar, solicitar, se, escolher, repetir, para cada, checkpoint, devolver, encerrar."
            + (f' Voce quis dizer "{close[0]}"?' if close else ""),
        )

    def _switch(self, by: str, head: _Line, indent: int) -> dict[str, Any]:
        """`escolher conforme`: casos `quando <valores>:` e, por ultimo e obrigatorio, `outro:` (INT-12)."""
        cases: list[dict[str, Any]] = []
        seen: set[str] = set()
        while (line := self._peek()) is not None and line.indent == indent + 2:
            self._take()
            if line.comments:
                raise _fail("L012", line.number, "comentario acima de um caso", line.raw, "Ponha o comentario no fim da linha do caso.")
            if cases and cases[-1]["when"] == "otherwise":
                raise _fail("L005", line.number, "`outro` precisa ser o ultimo caso", line.raw)
            if line.text == "outro:":
                self._no_trailing(line)
                cases.append({"when": "otherwise", "comment": None, "body": self._body(indent + 2, line)})
                continue
            match = re.fullmatch(r"quando (.+):", line.text)
            if not match:
                raise _fail("L005", line.number, "caso invalido", line.raw, "Escreva `quando <valor>, <valor>:` ou `outro:`.")
            values = [str(_literal(value, line)) for value in split_top(match[1])]
            for value in values:
                if value in seen:
                    raise _fail("L006", line.number, f'valor repetido na escolha: "{value}"', line.raw)
                seen.add(value)
            cases.append({"when": values, "comment": line.trailing or None, "body": self._body(indent + 2, line)})
        if not cases or cases[-1]["when"] != "otherwise":
            raise _fail(
                "L005",
                head.number,
                "a escolha nao tem o caso `outro`",
                head.raw,
                "O caso `outro:` diz o que fazer com o que a escolha ainda nao cobre.",
            )
        if (line := self._peek()) is not None and line.indent > indent:
            raise _fail("L003", line.number, "indentacao invalida", line.raw)
        return {"kind": "switch", "by": by, "branches": cases}

    def _body(self, indent: int, head: _Line, *, allow_empty: bool = False) -> list[dict[str, Any]]:
        body = self._block(indent + 2, in_foreach=allow_empty)
        if not body and not allow_empty:
            raise _fail(
                "L003", head.number, "bloco vazio", head.raw, "As instrucoes do bloco ficam na linha de baixo, com mais dois espacos."
            )
        return body


def parse(text: str) -> Doc:
    """Le uma AOP em portugues estruturado. Levanta `AopSyntaxError` no primeiro erro."""
    return _Parser(text).parse()
