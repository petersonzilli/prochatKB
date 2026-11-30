"""Reader of Structured Portuguese (spec aop-language.md).

The result is a Blueprint without what the compiler computes (effects, reads,
signature, limits and canonical lines). Each step keeps in `line` the line where
it was written; ids are positional.
"""

from __future__ import annotations

import difflib
import re
from dataclasses import dataclass, field
from typing import Any

from aopkb.core import expressions as ex
from aopkb.core.blueprint import Blueprint, Branch, Handling, Step
from aopkb.core.durations import is_duration
from aopkb.core.ids import AOP_ID_RE, INST_ID_RE, REF_RE

from .errors import AopSyntaxError, Problem, mark

HEADER_KEYS = (
    "aop", "versao", "nome", "descricao", "compartilhada", "canais", "entradas", "saidas", "saidas_condicionais",
    "desfechos", "recursos", "guardrails", "invariantes", "alcadas", "agencia", "limites",
)
REQUIRED = ("aop", "versao", "nome", "descricao", "entradas", "saidas", "recursos", "limites")
BLOCK_KEYS = ("invariantes", "alcadas", "agencia", "limites")
LIMIT_KEYS = {"tempo_maquina": "machine_time", "espera_humana": "human_wait", "chamadas_de_modelo": "model_calls",
              "tokens_de_modelo": "model_tokens"}
BUDGET_KEYS = {"tempo_maquina": "machine_time", "chamadas_de_modelo": "model_calls", "acoes": "actions",
               "tokens_de_modelo": "model_tokens"}
VERBS = ("executar", "buscar", "calcular", "interpretar", "avaliar", "planejar", "diagnosticar", "chamar",
         "solicitar", "confirmar", "se", "escolher", "repetir", "para cada", "checkpoint", "devolver", "encerrar")
OUTCOME_CLASSES = ("recusa", "encaminhado")
# common words people write for an instruction, mapped to the instruction
SYNONYMS = {"consult": "executar", "execut": "executar", "rod": "executar", "cham": "chamar", "invoc": "chamar",
            "busc": "buscar", "procur": "buscar", "pesquis": "buscar", "calcul": "calcular", "comput": "calcular",
            "pergunt": "solicitar", "pec": "solicitar", "pedir": "solicitar", "confirm": "confirmar", "retorn": "devolver",
            "devolv": "devolver", "termin": "encerrar", "fim": "encerrar", "interpret": "interpretar", "avali": "avaliar",
            "planej": "planejar", "diagnost": "diagnosticar", "enquanto": "repetir", "repit": "repetir"}
ROLE_TARGETS = ("solicitante", "atendente")

# options per instruction, in canonical order
OPTIONS = {
    "executar": ("com", "instrucao", "pre_condicao", "pos_condicao", "ajustavel", "tentativas", "prazo", "ao_esgotar"),
    "interpretar": ("objetivo", "como", "com", "pos_condicao", "ajustavel", "tentativas", "prazo", "ao_esgotar"),
    "avaliar": ("objetivo", "criterios", "decisoes", "com", "ajustavel", "tentativas", "prazo", "ao_esgotar"),
    "planejar": ("objetivo", "com", "devolve", "capacidades", "autorizacao", "limites", "prazo", "ao_recusar",
                 "ao_expirar"),
    "diagnosticar": ("objetivo", "com", "fontes", "orcamento"),
    "solicitar": ("pergunta", "mostrar", "campos", "escolher_de", "alcada", "prazo", "ao_expirar"),
    "confirmar": ("mostrar", "autenticar", "prazo", "ao_expirar", "ao_recusar"),
}
OPTIONS["buscar"] = OPTIONS["executar"]
MANDATORY = {
    "interpretar": ("objetivo", "como"),
    "avaliar": ("objetivo", "criterios", "decisoes"),
    "planejar": ("objetivo", "com", "devolve", "capacidades", "autorizacao"),
    "diagnosticar": ("objetivo", "com", "fontes", "orcamento"),
    "solicitar": ("pergunta",),
    "confirmar": ("mostrar",),
}

NAME = r"[a-z_][a-z0-9_]*"
_NAME_RE = re.compile(rf"^{NAME}$")
_PATH_RE = re.compile(rf"^{NAME}(?:\.{NAME})*$")
_TARGETS_RE = re.compile(rf"^(?P<targets>{NAME}(?:\s*,\s*{NAME})*)\s*=(?!=)\s*(?P<rest>.*)$")
_ARG_RE = re.compile(rf"^(?P<name>{NAME})\s*=(?!=)\s*(?P<expr>.+)$")
_FOREACH_RE = re.compile(
    rf"^para cada (?P<item>{NAME}) em (?P<source>.+?)(?:, no maximo (?P<max>\d+) itens)?(?:, em paralelo ate (?P<par>\d+))?:$"
)
_LOOP_RE = re.compile(r"^repetir ate (?P<cond>.+?)(?:, no maximo (?P<max>\d+) vezes)?:$")


@dataclass
class Line:
    no: int
    indent: int
    text: str
    comments: list[str] = field(default_factory=list)
    eol_comment: str | None = None
    children: list[Line] = field(default_factory=list)


def split_top(text: str, sep: str = ",") -> list[str]:
    """Splits by `sep` outside quotes and parentheses."""
    parts, buf, depth, quoted, i = [], [], 0, False, 0
    while i < len(text):
        ch = text[i]
        if ch == "\\" and quoted and i + 1 < len(text):
            buf.append(text[i:i + 2])
            i += 2
            continue
        if ch == '"':
            quoted = not quoted
        elif not quoted and ch == "(":
            depth += 1
        elif not quoted and ch == ")":
            depth -= 1
        if ch == sep and not quoted and depth == 0:
            parts.append("".join(buf).strip())
            buf = []
        else:
            buf.append(ch)
        i += 1
    tail = "".join(buf).strip()
    if tail or parts:
        parts.append(tail)
    return parts


def _strip_eol_comment(text: str) -> tuple[str, str | None]:
    quoted = False
    for i, ch in enumerate(text):
        if ch == '"' and (i == 0 or text[i - 1] != "\\"):
            quoted = not quoted
        elif ch == "#" and not quoted and i > 0 and text[i - 1] == " ":
            return text[:i].rstrip(), text[i + 1:].strip()
    return text, None


def _unquote(text: str) -> str | None:
    text = text.strip()
    if len(text) >= 2 and text[0] == '"' and text[-1] == '"':
        return text[1:-1].replace('\\"', '"').replace("\\\\", "\\")
    return None


class Reader:
    def __init__(self, text: str) -> None:
        self.text = text
        self.lines = text.split("\n")
        self.problems: list[Problem] = []

    # -- problems -------------------------------------------------------------
    def problem(self, code: str, no: int, message: str, token: str = "", hints: list[str] | None = None) -> None:
        excerpt = self.lines[no - 1].strip() if 0 < no <= len(self.lines) else ""
        col, width = mark(excerpt, token) if token else (0, 0)
        self.problems.append(Problem(code, no, message, excerpt, col, width, hints or []))

    # -- entry ---------------------------------------------------------------
    def read(self) -> Blueprint:
        for i, raw in enumerate(self.lines, 1):
            if "\t" in raw:
                self.problem("L003", i, "tabulação no texto; use dois espaços por nível", "\t")
        body_at = None
        for i, raw in enumerate(self.lines):
            if raw.rstrip() == "passos:":
                body_at = i
                break
        header_lines = self.lines[: body_at if body_at is not None else len(self.lines)]
        header = self.read_header(header_lines)
        bp = self.build_header(header)
        if body_at is None:
            self.problem("L001", 0, "falta o corpo: a linha 'passos:' e os passos")
        else:
            tree = self.tree(body_at + 1)
            bp.body = self.block(tree, "p", top=True)
        if self.problems:
            raise AopSyntaxError(self.problems)
        return bp

    # -- header ----------------------------------------------------------------
    def read_header(self, lines: list[str]) -> dict[str, tuple[int, Any, str | None]]:
        found: dict[str, tuple[int, Any, str | None]] = {}
        comments: list[str] = []
        current_block: str | None = None
        block_items: list[tuple[int, str]] = []
        last_key_line = 0

        def close_block() -> None:
            nonlocal current_block, block_items
            if current_block is not None:
                no, _, com = found[current_block]
                found[current_block] = (no, block_items, com)
            current_block, block_items = None, []

        for i, raw in enumerate(lines, 1):
            line = raw.rstrip()
            if not line.strip():
                if comments:
                    self.problem("L012", i - 1, "comentário que não precede nada")
                    comments = []
                continue
            indent = len(line) - len(line.lstrip(" "))
            stripped = line.strip()
            if stripped.startswith("#"):
                comments.append(stripped[1:].strip())
                continue
            if indent > 0:
                if current_block is None:
                    self.problem("L003", i, "recuo inesperado no cabeçalho")
                    continue
                if indent != 2:
                    self.problem("L003", i, "recuo inválido; use dois espaços por nível")
                block_items.append((i, stripped))
                continue
            close_block()
            m = re.match(r"^([a-z_]+):\s*(.*)$", stripped)
            if not m:
                self.problem("L002", i, "linha de cabeçalho fora do formato 'chave: valor'")
                continue
            key, value = m.group(1), m.group(2).strip()
            if key not in HEADER_KEYS:
                close = difflib.get_close_matches(key, HEADER_KEYS, n=1)
                self.problem("L002", i, f"chave de cabeçalho desconhecida \"{key}\"", key,
                             [f"Você quis dizer \"{close[0]}\"?"] if close else [])
                comments = []
                continue
            if key in found:
                self.problem("L002", i, f"chave de cabeçalho repetida \"{key}\"", key)
                continue
            if HEADER_KEYS.index(key) < max((HEADER_KEYS.index(k) for k in found), default=-1):
                self.problem("L002", i, f"chave \"{key}\" fora da ordem do cabeçalho", key,
                             ["A ordem é: " + ", ".join(HEADER_KEYS) + "."])
            found[key] = (i, value, "\n".join(comments) if comments else None)
            comments = []
            last_key_line = i
            if key in BLOCK_KEYS:
                if value:
                    self.problem("L018" if key in ("agencia", "alcadas") else "L002", i,
                                 f"\"{key}\" é um bloco: escreva os itens nas linhas seguintes, com recuo")
                current_block = key
        close_block()
        if comments:
            self.problem("L012", last_key_line, "comentário que não precede nada")
        for key in REQUIRED:
            if key not in found:
                self.problem("L001", 0, f"falta a chave obrigatória \"{key}\" no cabeçalho")
        return found

    def build_header(self, h: dict[str, tuple[int, Any, str | None]]) -> Blueprint:
        def val(key: str, default: Any = "") -> Any:
            return h[key][1] if key in h else default

        def no(key: str) -> int:
            return h[key][0] if key in h else 0

        aop = str(val("aop"))
        if "aop" in h and not (AOP_ID_RE.match(aop) or INST_ID_RE.match(aop)):
            self.problem("L004", no("aop"), f"identificador de AOP fora do formato: \"{aop}\"", aop,
                         ["Use dominio.subdominio/nome, em minúsculas, com _ entre palavras."])
        version = 0
        if "versao" in h:
            if re.fullmatch(r"\d+", str(val("versao"))) and int(val("versao")) >= 1:
                version = int(val("versao"))
            else:
                self.problem("L002", no("versao"), "versão deve ser um inteiro a partir de 1")
        bp = Blueprint(aop=aop, version=version, name=str(val("nome")), description=str(val("descricao")))
        bp.comments = {k: v[2] for k, v in h.items() if v[2]}
        if "compartilhada" in h:
            if val("compartilhada") not in ("sim", "nao"):
                self.problem("L002", no("compartilhada"), "compartilhada aceita sim ou nao")
            bp.shared = val("compartilhada") == "sim"
        bp.channels = self.names(val("canais", ""), no("canais"))
        for ch in bp.channels:
            if ch not in ("processo", "conversa"):
                self.problem("L002", no("canais"), f"canal desconhecido \"{ch}\"", ch, ["Canais: processo, conversa."])
        bp.inputs = self.names_or_none(val("entradas"), no("entradas"), "nenhuma")
        bp.outputs = self.names_or_none(val("saidas"), no("saidas"), "nenhuma")
        bp.optional_outputs = self.names(val("saidas_condicionais"), no("saidas_condicionais"))
        bp.outcomes = {"concluido": "sucesso"}
        if "desfechos" in h:
            for item in split_top(val("desfechos")):
                m = re.match(rf"^({NAME})\s*\(\s*([a-z_]+)\s*\)$", item)
                if not m:
                    self.problem("L016", no("desfechos"), f"desfecho sem classe: \"{item}\"", item,
                                 ["Escreva cada desfecho com a classe entre parênteses: nome (recusa) ou nome (encaminhado)."])
                elif m.group(2) not in OUTCOME_CLASSES:
                    self.problem("L016", no("desfechos"), f"classe de desfecho desconhecida: \"{m.group(2)}\"",
                                 m.group(2), ["Classes: recusa, encaminhado."])
                else:
                    bp.outcomes[m.group(1)] = m.group(2)
        bp.declared_resources = self.names_or_none(val("recursos"), no("recursos"), "nenhum", dotted=True)
        bp.declared_guardrails = self.names(val("guardrails"), no("guardrails"))
        if "invariantes" in h:
            for i, item in h["invariantes"][1]:
                m = re.match(rf"^({NAME}):\s*(.+)$", item)
                if not m:
                    self.problem("L002", i, "invariante fora do formato 'nome: expressão'")
                    continue
                expr = self.expr(m.group(2), i)
                if expr is not None:
                    bp.invariants.append({"name": m.group(1), "expr": expr, "reads": []})
        if "alcadas" in h:
            for i, item in h["alcadas"][1]:
                m = re.match(rf"^({NAME}):\s*(.+)$", item)
                if not m:
                    self.problem("L018", i, "alçada fora do formato 'nome: papel, papel' ou 'nome: papel + papel'")
                    continue
                value = m.group(2)
                if "+" in value and "," in value:
                    self.problem("L018", i, "misture não: use 'a, b' (qualquer um) ou 'a + b' (todos)")
                    continue
                mode = "all" if "+" in value else "any"
                roles = [r.strip() for r in re.split(r"[+,]", value)]
                if not all(_NAME_RE.match(r) for r in roles):
                    self.problem("L018", i, "papéis da alçada fora do formato")
                    continue
                bp.alcadas[m.group(1)] = {"roles": roles, "mode": mode}
        if "agencia" in h:
            bp.agency = self.agency_block(h["agencia"][1], no("agencia"))
        if "limites" in h:
            for i, item in h["limites"][1]:
                m = re.match(r"^([a-z_]+):\s*(\S+)$", item)
                if not m or m.group(1) not in LIMIT_KEYS:
                    self.problem("L002", i, "limite desconhecido ou fora do formato",
                                 hints=["Limites: tempo_maquina, espera_humana, chamadas_de_modelo, tokens_de_modelo."])
                    continue
                key, value = LIMIT_KEYS[m.group(1)], m.group(2)
                if key in ("machine_time", "human_wait"):
                    if not is_duration(value):
                        self.problem("L002", i, f"duração fora do formato: \"{value}\"", value)
                        continue
                    bp.limits_declared[key] = value
                else:
                    if not value.isdigit():
                        self.problem("L002", i, f"número inteiro esperado: \"{value}\"", value)
                        continue
                    bp.limits_declared[key] = int(value)
        return bp

    def agency_block(self, items: list[tuple[int, str]], header_no: int) -> dict[str, Any]:
        agency: dict[str, Any] = {"emergent": False}
        seen: set[str] = set()
        for i, item in items:
            m = re.match(r"^([a-z_]+):\s*(.+)$", item)
            if not m or m.group(1) not in ("emergente", "capacidades", "autorizacao", "investigacao") or m.group(1) in seen:
                self.problem("L018", i, "item de agencia desconhecido, repetido ou fora do formato",
                             hints=["Itens: emergente, capacidades, autorizacao, investigacao."])
                continue
            key, value = m.group(1), m.group(2).strip()
            seen.add(key)
            if key == "emergente":
                if value not in ("permitida", "desligada"):
                    self.problem("L018", i, "emergente aceita permitida ou desligada")
                agency["emergent"] = value == "permitida"
            elif key == "capacidades":
                agency["capabilities"] = self.names(value, i, dotted=True)
            elif key == "autorizacao":
                agency["authorization"] = value
            else:
                budget = self.budget(value, i, BUDGET_KEYS)
                if budget is not None:
                    agency["investigation"] = budget
        if agency["emergent"]:
            for key in ("capabilities", "authorization"):
                if key not in agency:
                    self.problem("L018", header_no, f"agencia permitida precisa de {key == 'capabilities' and 'capacidades' or 'autorizacao'}")
        return agency

    def budget(self, value: str, no: int, keys: dict[str, str]) -> dict[str, Any] | None:
        out: dict[str, Any] = {}
        for part in split_top(value):
            m = re.match(r"^([a-z_]+)\s+(\S+)$", part)
            if not m or m.group(1) not in keys:
                self.problem("L008", no, f"item de limite desconhecido: \"{part}\"", part,
                             ["Use: " + ", ".join(f"{k} <valor>" for k in keys) + "."])
                return None
            key = keys[m.group(1)]
            if key in ("machine_time",):
                if not is_duration(m.group(2)):
                    self.problem("L008", no, f"duração fora do formato: \"{m.group(2)}\"", m.group(2))
                    return None
                out[key] = m.group(2)
            else:
                if not m.group(2).isdigit():
                    self.problem("L008", no, f"número inteiro esperado: \"{m.group(2)}\"", m.group(2))
                    return None
                out[key] = int(m.group(2))
        return out

    def names(self, value: str, no: int, dotted: bool = False) -> list[str]:
        if not value:
            return []
        out = []
        for item in split_top(value):
            ok = _PATH_RE.match(item) if dotted else _NAME_RE.match(item)
            if not ok:
                self.problem("L002", no, f"nome fora do formato: \"{item}\"", item)
            else:
                out.append(item)
        return out

    def names_or_none(self, value: str, no: int, none_word: str, dotted: bool = False) -> list[str]:
        if value.strip() == none_word:
            return []
        if not value.strip():
            return []
        return self.names(value, no, dotted)

    # -- body tree ---------------------------------------------------------------
    def tree(self, start: int) -> list[Line]:
        items: list[Line] = []
        pending: list[tuple[int, int, str]] = []  # comments: (no, indent, text)
        for idx in range(start, len(self.lines)):
            no = idx + 1
            raw = self.lines[idx].rstrip()
            if not raw.strip():
                continue
            indent = len(raw) - len(raw.lstrip(" "))
            stripped = raw.strip()
            if indent % 2:
                self.problem("L003", no, "recuo ímpar; use dois espaços por nível")
            if stripped.startswith("#"):
                pending.append((no, indent, stripped[1:].strip()))
                continue
            text, eol = _strip_eol_comment(stripped)
            line = Line(no, indent, text, eol_comment=eol)
            if pending:
                bad = [c for c in pending if c[1] != indent]
                if bad or text.startswith(("quando ", "outro", "senao", "coletar ", "ao_esgotar")):
                    for c in pending:
                        self.problem("L012", c[0], "comentário que não precede uma instrução no mesmo recuo")
                else:
                    line.comments = [c[2] for c in pending]
                pending = []
            items.append(line)
        for c in pending:
            self.problem("L012", c[0], "comentário que não precede nada")
        # nest by indentation (body starts at indent 2)
        root = Line(0, 0, "passos:")
        stack = [root]
        for line in items:
            while stack and line.indent <= stack[-1].indent and stack[-1] is not root:
                stack.pop()
            parent = stack[-1]
            expected = parent.indent + 2
            if line.indent != expected:
                self.problem("L003", line.no, "recuo inválido; cada nível usa dois espaços a mais que o anterior")
                if line.indent < expected:
                    continue
            parent.children.append(line)
            stack.append(line)
        return root.children

    # -- statements -------------------------------------------------------------------
    def block(self, lines: list[Line], prefix: str, top: bool = False) -> list[Step]:
        steps: list[Step] = []
        i = 0
        ended = False
        n = 0
        while i < len(lines):
            line = lines[i]
            if ended:
                self.problem("L014", line.no, "instrução depois de devolver ou encerrar no mesmo bloco",
                             hints=["Uma instrução depois do fim nunca executa. Remova-a ou mova-a para outro bloco."])
                break
            n += 1
            sid = f"{prefix}{n}" if prefix == "p" else f"{prefix}.{n}"
            if line.eol_comment is not None and not line.text.startswith(("quando ", "outro")):
                self.problem("L012", line.no, "comentário no fim da linha só é permitido em quando",
                             hints=["Escreva o comentário na linha de cima da instrução."])
            text = line.text
            consumed = 1
            step: Step | None
            if text.startswith("se ") and text.endswith(":"):
                step, consumed = self.if_(lines, i, sid)
            elif text.startswith("senao"):
                self.problem("L007", line.no, "senao sem se antes", "senao")
                step = None
            elif text.startswith("escolher conforme ") and text.endswith(":"):
                step = self.switch(line, sid)
            elif text.startswith("repetir"):
                step = self.loop(line, sid)
                if step and i + 1 < len(lines) and lines[i + 1].text.startswith("ao_esgotar:"):
                    step.on_exhausted = self.handling(lines[i + 1].text.split(":", 1)[1].strip(), lines[i + 1].no)
                    consumed = 2
            elif text.startswith("ao_esgotar:"):
                self.problem("L008", line.no, "ao_esgotar fora de lugar: ele segue um repetir no mesmo recuo")
                step = None
            elif text.startswith("solicitar a ") and text.endswith(":"):
                step = self.interrupt(line, sid)
            elif text.startswith("confirmar com ") and text.endswith(":"):
                step = self.confirm(line, sid)
            elif text.startswith("checkpoint "):
                name = _unquote(text[len("checkpoint "):])
                if name is None:
                    self.problem("L013", line.no, "checkpoint precisa de um nome entre aspas")
                step = Step(kind="checkpoint", name=name or "")
            elif text.startswith("devolver"):
                fields = self.names(text[len("devolver"):].strip(), line.no)
                if not fields:
                    self.problem("L013", line.no, "devolver precisa dos campos de saída")
                step = Step(kind="return", fields=fields)
                ended = True
            elif text.startswith("encerrar como "):
                outcome = text[len("encerrar como "):].strip()
                if not _NAME_RE.match(outcome):
                    self.problem("L013", line.no, f"desfecho fora do formato: \"{outcome}\"", outcome)
                step = Step(kind="end", outcome=outcome)
                ended = True
            elif text.startswith("coletar "):
                self.problem("L010", line.no, "coletar fora de para cada", "coletar")
                step = None
            elif text in ("outro:",) or text.startswith("quando "):
                self.problem("L005", line.no, "caso fora de escolher conforme", text.split()[0])
                step = None
            else:
                step = self.targeted(line, sid)
            if step is not None:
                step.id = sid
                step.line = line.no
                if line.comments:
                    step.comment = "\n".join(line.comments)
                steps.append(step)
            i += consumed
        return steps

    def targeted(self, line: Line, sid: str) -> Step | None:
        m = _TARGETS_RE.match(line.text)
        if not m:
            self.unknown(line)
            return None
        targets = [t.strip() for t in m["targets"].split(",")]
        rest = m["rest"].strip()
        word = rest.split(" ", 1)[0].rstrip(":")
        if word in ("executar", "buscar"):
            return self.action(line, targets, rest, word)
        if word == "calcular":
            return self.compute(line, targets, rest)
        if word in ("interpretar", "avaliar", "diagnosticar"):
            return self.agentic(line, targets, rest, word)
        if word == "planejar":
            return self.agentic(line, targets, rest, "planejar")
        if word == "chamar":
            return self.call(line, targets, rest)
        if rest.startswith("para cada "):
            return self.foreach(line, targets, rest, sid)
        # assignment
        if len(targets) != 1:
            self.problem("L013", line.no, "uma atribuição grava um único campo")
            return None
        try:
            node = ex.parse(rest)
        except ex.ExpressionError:
            if re.match(r"^[a-z_]+ [a-z_]", rest) and word not in ex.KEYWORDS:
                self.unknown(line, word)
            else:
                self.problem("L013", line.no, f"expressão inválida: {rest}", rest)
            return None
        return Step(kind="action", op="assign", expr=ex.to_text(node), writes=targets)

    def unknown(self, line: Line, word: str | None = None) -> None:
        word = word or line.text.split(" ", 1)[0].rstrip(":")
        close = [SYNONYMS[k] for k in SYNONYMS if word.lower().startswith(k)][:1] or difflib.get_close_matches(
            word, [v for v in VERBS if " " not in v], n=1, cutoff=0.5)
        hints = ["As instruções são: executar, buscar, calcular, interpretar, avaliar, planejar, diagnosticar,",
                 "chamar, solicitar, confirmar, se, escolher, repetir, para cada, checkpoint, devolver, encerrar."]
        if close:
            hints.append(f"Você quis dizer \"{close[0]}\"?")
        self.problem("L007", line.no, f"instrução desconhecida \"{word}\"", word, hints)

    # -- options -----------------------------------------------------------------------
    def options(self, line: Line, verb: str) -> dict[str, tuple[int, str]]:
        allowed = OPTIONS[verb]
        out: dict[str, tuple[int, str]] = {}
        for child in line.children:
            if child.children:
                self.problem("L003", child.children[0].no, "recuo inesperado dentro das opções")
            m = re.match(r"^([a-z_]+):\s*(.*)$", child.text)
            if not m:
                self.problem("L008", child.no, "opção fora do formato 'opção: valor'")
                continue
            key, value = m.group(1), m.group(2).strip()
            if key not in allowed:
                close = difflib.get_close_matches(key, allowed, n=1)
                self.problem("L008", child.no, f"opção desconhecida \"{key}\" em {verb}", key,
                             [f"Opções de {verb}: {', '.join(allowed)}."] + ([f"Você quis dizer \"{close[0]}\"?"] if close else []))
                continue
            if key in out:
                self.problem("L008", child.no, f"opção repetida \"{key}\"", key)
                continue
            if not value:
                self.problem("L008", child.no, f"opção \"{key}\" sem valor", key)
                continue
            out[key] = (child.no, value)
        missing = [k for k in MANDATORY.get(verb, ()) if k not in out]
        if missing and verb in ("interpretar", "avaliar", "planejar", "diagnosticar"):
            self.problem("L015", line.no, f"{verb} sem as opções obrigatórias: {', '.join(missing)}", verb)
        elif missing:
            self.problem("L008", line.no, f"{verb} sem as opções obrigatórias: {', '.join(missing)}", verb)
        return out

    def args(self, text: str, no: int) -> dict[str, str]:
        out: dict[str, str] = {}
        for part in split_top(text):
            m = _ARG_RE.match(part)
            if not m:
                self.problem("L013", no, f"argumento fora do formato 'parametro = expressão': \"{part}\"", part)
                continue
            if m["name"] in out:
                self.problem("L008", no, f"argumento repetido \"{m['name']}\"", m["name"])
                continue
            expr = self.expr(m["expr"], no)
            if expr is not None:
                out[m["name"]] = expr
        return out

    def expr(self, text: str, no: int) -> str | None:
        try:
            return ex.canonical(text)
        except ex.ExpressionError as exc:
            self.problem("L013", no, f"expressão inválida: {exc}", text.strip())
            return None

    def handling(self, text: str, no: int) -> Handling | None:
        text = text.strip()
        if text == "pausar":
            return Handling("pause")
        if text.startswith("encerrar como "):
            outcome = text[len("encerrar como "):].strip()
            if _NAME_RE.match(outcome):
                return Handling("end", outcome=outcome)
        if text.startswith("seguir com "):
            values: dict[str, str] = {}
            for part in split_top(text[len("seguir com "):]):
                m = _ARG_RE.match(part)
                if not m:
                    self.problem("L013", no, f"seguir com fora do formato 'campo = valor': \"{part}\"", part)
                    return None
                try:
                    ex.literal_value(m["expr"])
                    values[m["name"]] = ex.canonical(m["expr"])
                except ex.ExpressionError:
                    self.problem("L013", no, f"em seguir com, use valores literais: \"{m['expr']}\"", m["expr"])
                    return None
            return Handling("continue_with", values=values)
        self.problem("L013", no, f"tratamento desconhecido: \"{text}\"", text,
                     ["Tratamentos: pausar, encerrar como <desfecho>, seguir com <campo> = <valor>, ..."])
        return None

    def common_options(self, step: Step, opts: dict[str, tuple[int, str]]) -> None:
        for key, (no, value) in opts.items():
            if key == "com":
                step.args = self.args(value, no)
            elif key in ("instrucao", "objetivo", "pergunta"):
                q = _unquote(value)
                if q is None:
                    self.problem("L013", no, f"{key} é um texto entre aspas", value)
                    continue
                setattr(step, {"instrucao": "instruction", "objetivo": "objective", "pergunta": "question"}[key], q)
            elif key in ("pre_condicao", "pos_condicao"):
                setattr(step, "precondition" if key == "pre_condicao" else "postcondition", self.expr(value, no))
            elif key in ("ajustavel", "alcada", "autorizacao", "criterios", "como"):
                grammar = _PATH_RE if key == "criterios" else _NAME_RE
                if not grammar.match(value) and not (key == "como" and re.match(r"^[A-Z][A-Za-z0-9_]*$", value)):
                    self.problem("L008", no, f"{key} espera um nome: \"{value}\"", value)
                    continue
                setattr(step, {"ajustavel": "adjustable_by", "alcada": "alcada", "autorizacao": "authorization",
                               "criterios": "criteria", "como": "output_type"}[key], value)
            elif key == "tentativas":
                if not value.isdigit() or int(value) < 1:
                    self.problem("L008", no, "tentativas espera um inteiro a partir de 1", value)
                    continue
                step.attempts = int(value)
            elif key == "prazo":
                if not is_duration(value):
                    self.problem("L008", no, f"prazo fora do formato: \"{value}\"", value, ["Use 30s, 5min, 24h, 3min10s."])
                    continue
                step.timeout = value
            elif key in ("ao_esgotar", "ao_expirar", "ao_recusar"):
                h = self.handling(value, no)
                if h is not None:
                    setattr(step, {"ao_esgotar": "on_exhausted", "ao_expirar": "on_timeout", "ao_recusar": "on_rejected"}[key], h)
            elif key in ("mostrar",):
                step.show = self.names(value, no, dotted=True)
            elif key in ("campos", "devolve"):
                names = self.names(value, no)
                if key == "campos":
                    step.fields = names
                else:
                    step.returns = names
            elif key == "decisoes":
                step.decisions = self.names(value, no)
            elif key in ("capacidades", "fontes"):
                names = self.names(value, no, dotted=True)
                if key == "capacidades":
                    step.capabilities = names
                else:
                    step.sources = names
            elif key == "escolher_de":
                if not _PATH_RE.match(value):
                    self.problem("L013", no, f"escolher_de espera um campo: \"{value}\"", value)
                    continue
                step.choose_from = value
            elif key == "autenticar":
                if value not in ("sim", "nao"):
                    self.problem("L008", no, "autenticar aceita sim ou nao", value)
                step.authenticate = value == "sim"
            elif key == "limites":
                step.plan_limits = self.budget(value, no, {"tempo_maquina": "machine_time", "chamadas_de_modelo": "model_calls",
                                                            "tokens_de_modelo": "model_tokens"}) or {}
            elif key == "orcamento":
                step.budget = self.budget(value, no, BUDGET_KEYS) or {}

    # -- instructions -------------------------------------------------------------------
    def action(self, line: Line, targets: list[str], rest: str, verb: str) -> Step | None:
        m = re.match(rf"^{verb} (?P<integ>{NAME}(?:\.{NAME})+)(?P<tail>.*)$", rest)
        if not m:
            self.problem("L013", line.no, f"{verb} espera o nome de uma integração do catálogo", verb)
            return None
        step = Step(kind="action", op="retrieve" if verb == "buscar" else "invoke", integration=m["integ"], writes=targets)
        tail = m["tail"].strip()
        if tail.startswith("com "):
            if line.children:
                self.problem("L008", line.no, "com na linha e bloco de opções ao mesmo tempo; use só o bloco")
            step.args = self.args(tail[4:], line.no)
        elif tail == ":":
            self.common_options(step, self.options(line, verb))
        elif tail:
            self.problem("L013", line.no, f"trecho inesperado depois da integração: \"{tail}\"", tail)
        if step.on_exhausted is None:
            step.on_exhausted = Handling("pause")
        return step

    def compute(self, line: Line, targets: list[str], rest: str) -> Step | None:
        m = re.match(rf"^calcular (?P<fn>{NAME})(?: com (?P<args>.+))?$", rest)
        if not m:
            self.problem("L013", line.no, "calcular espera: calcular <função> com <argumentos>", "calcular")
            return None
        if line.children:
            self.problem("L003", line.children[0].no, "calcular não tem bloco de opções")
        return Step(kind="action", op="compute", function=m["fn"], args=self.args(m["args"], line.no) if m["args"] else {},
                    writes=targets)

    def agentic(self, line: Line, targets: list[str], rest: str, verb: str) -> Step | None:
        if not rest.endswith(":"):
            self.problem("L015", line.no, f"{verb} precisa de um bloco de opções", verb)
            return None
        subject = rest[len(verb):-1].strip()
        kind = {"interpretar": "interpret", "avaliar": "assess", "planejar": "plan", "diagnosticar": "diagnose"}[verb]
        step = Step(kind=kind, writes=targets)
        if verb == "planejar":
            if subject:
                self.problem("L013", line.no, "planejar não recebe expressão: use com", subject)
        else:
            if not subject:
                self.problem("L013", line.no, f"{verb} espera o que analisar: {verb} <campo>:")
            else:
                step.subject = self.expr(subject, line.no)
        self.common_options(step, self.options(line, verb))
        if kind in ("interpret", "assess") and step.on_exhausted is None:
            step.on_exhausted = Handling("pause")
        return step

    def call(self, line: Line, targets: list[str], rest: str) -> Step | None:
        m = re.match(r"^chamar (?P<ref>\S+)(?: com (?P<args>.+))?$", rest)
        if not m:
            self.problem("L013", line.no, "chamar espera: chamar <dominio.subdominio/nome>.v<N> com <argumentos>")
            return None
        ref = REF_RE.match(m["ref"])
        if not ref:
            if AOP_ID_RE.match(m["ref"]):
                self.problem("L011", line.no, f"chamada sem versão: \"{m['ref']}\"", m["ref"],
                             ["Use .vN para fixar a versão ou .vN+ para seguir as versões compatíveis."])
            else:
                self.problem("L004", line.no, f"identificador de AOP fora do formato: \"{m['ref']}\"", m["ref"])
            return None
        if line.children:
            self.problem("L003", line.children[0].no, "chamar não tem bloco de opções")
        return Step(kind="call", aop=ref["aop"], version=int(ref["version"]), compatible=bool(ref["plus"]),
                    args=self.args(m["args"], line.no) if m["args"] else {}, writes=targets if targets != [""] else [])

    def if_(self, lines: list[Line], i: int, sid: str) -> tuple[Step, int]:
        step = Step(kind="if")
        first = lines[i]
        cond = self.expr(first.text[3:-1], first.no)
        step.branches.append(Branch(when=cond or "verdadeiro", body=self.block(first.children, f"{sid}.1")))
        self.nonempty(first)
        consumed = 1
        j = i + 1
        while j < len(lines) and lines[j].text.startswith("senao"):
            line = lines[j]
            k = len(step.branches) + 1
            if line.text == "senao:":
                step.branches.append(Branch(when="otherwise", body=self.block(line.children, f"{sid}.{k}")))
                self.nonempty(line)
                consumed += 1
                j += 1
                break
            if line.text.startswith("senao se ") and line.text.endswith(":"):
                cond = self.expr(line.text[len("senao se "):-1], line.no)
                step.branches.append(Branch(when=cond or "verdadeiro", body=self.block(line.children, f"{sid}.{k}")))
                self.nonempty(line)
            else:
                self.problem("L007", line.no, "senao fora do formato: use 'senao se <condição>:' ou 'senao:'")
            consumed += 1
            j += 1
        return step, consumed

    def nonempty(self, line: Line) -> None:
        if not line.children:
            self.problem("L003", line.no, "bloco vazio: escreva os passos com recuo de dois espaços")

    def switch(self, line: Line, sid: str) -> Step:
        step = Step(kind="switch", by=self.expr(line.text[len("escolher conforme "):-1], line.no) or "")
        seen: list[str] = []
        has_other = False
        for n, child in enumerate(line.children, 1):
            if has_other:
                self.problem("L005", child.no, "outro deve ser o último caso", "outro")
                break
            if child.text == "outro:":
                has_other = True
                step.branches.append(Branch(when="otherwise", body=self.block(child.children, f"{sid}.{n}"),
                                            comment=child.eol_comment))
                self.nonempty(child)
                continue
            m = re.match(r"^quando (?P<values>.+):$", child.text)
            if not m:
                self.problem("L005", child.no, "caso fora do formato: use 'quando <valor>, <valor>:' ou 'outro:'")
                continue
            values = []
            for v in split_top(m["values"]):
                try:
                    node = ex.parse(v)
                except ex.ExpressionError:
                    node = None
                if not (isinstance(node, ex.Lit) or (isinstance(node, ex.Path) and len(node.parts) == 1)):
                    self.problem("L005", child.no, f"valor de caso inválido: \"{v}\"", v,
                                 ["Um caso lista textos entre aspas, números ou valores de enumeração."])
                    continue
                canon = ex.to_text(node)
                if canon in seen or canon in values:
                    self.problem("L006", child.no, f"valor repetido na escolha: {canon}", v)
                    continue
                values.append(canon)
            seen.extend(values)
            step.branches.append(Branch(when=values, body=self.block(child.children, f"{sid}.{n}"),
                                        comment=child.eol_comment))
            self.nonempty(child)
        if not has_other:
            self.problem("L005", line.no, "escolher sem outro", "escolher",
                         ["outro é obrigatório e último: diz o que fazer com o que os casos ainda não cobrem."])
        return step

    def loop(self, line: Line, sid: str) -> Step | None:
        m = _LOOP_RE.match(line.text)
        if not m:
            self.problem("L013", line.no, "repetir fora do formato: repetir ate <condição>, no maximo <N> vezes:")
            return None
        if not m["max"]:
            self.problem("L009", line.no, "repetir sem no maximo", "repetir",
                         ["Todo laço tem teto: repetir ate <condição>, no maximo <N> vezes:"])
        step = Step(kind="loop", until=self.expr(m["cond"], line.no), max_iterations=int(m["max"] or 0),
                    on_exhausted=Handling("pause"))
        step.body = self.block(line.children, f"{sid}.1")
        self.nonempty(line)
        return step

    def foreach(self, line: Line, targets: list[str], rest: str, sid: str) -> Step | None:
        m = _FOREACH_RE.match(rest)
        if not m:
            self.problem("L013", line.no, "para cada fora do formato: para cada <item> em <lista>, no maximo <N> itens:")
            return None
        if not m["max"]:
            self.problem("L009", line.no, "para cada sem no maximo", "para cada",
                         ["Todo laço tem teto: para cada <item> em <lista>, no maximo <N> itens:"])
        if len(targets) != 1:
            self.problem("L013", line.no, "para cada grava uma única lista")
        source = self.expr(m["source"], line.no)
        body_lines = list(line.children)
        collect = None
        if body_lines and body_lines[-1].text.startswith("coletar "):
            collect = body_lines[-1].text[len("coletar "):].strip()
            body_lines = body_lines[:-1]
        else:
            self.problem("L010", line.no, "para cada sem coletar no fim do bloco", "para cada")
        par = int(m["par"]) if m["par"] else None
        step = Step(kind="foreach", item=m["item"], source=source, max_items=int(m["max"] or 0), requested_parallel=par,
                    parallel=par, collect=collect, writes=targets[:1])
        step.body = self.block(body_lines, f"{sid}.1")
        return step

    def interrupt(self, line: Line, sid: str) -> Step | None:
        target = line.text[len("solicitar a "):-1].strip()
        if not _NAME_RE.match(target):
            self.problem("L013", line.no, f"solicitar a <papel | solicitante | atendente>: \"{target}\"", target)
            return None
        to = "requester" if target == "solicitante" else "attendant" if target == "atendente" else f"role:{target}"
        step = Step(kind="interrupt", to=to)
        opts = self.options(line, "solicitar")
        self.common_options(step, opts)
        if step.choose_from and len(step.fields) != 1:
            self.problem("L017", opts["escolher_de"][0], "escolher_de com mais de um campo de retorno", "escolher_de",
                         ["escolher_de restringe um único campo a um elemento da lista."])
        step.writes = list(step.fields)
        return step

    def confirm(self, line: Line, sid: str) -> Step | None:
        who = line.text[len("confirmar com "):-1].strip()
        if who != "solicitante":
            self.problem("L013", line.no, "confirmar é sempre com solicitante", who)
        step = Step(kind="confirm")
        self.common_options(step, self.options(line, "confirmar"))
        return step


def read(text: str) -> Blueprint:
    """Reads a draft. Raises AopSyntaxError with every problem found."""
    return Reader(text.replace("\r\n", "\n")).read()
