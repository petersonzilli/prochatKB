"""Knowledge adapter (integrations §7): approved answers and authorized source snapshots,
searched by term overlap. The full index with tiers and access filters arrives in phase 1b."""

from __future__ import annotations

import re
import unicodedata
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.ports import ActionRequest, Observation


def _tokens(text: str) -> set[str]:
    text = unicodedata.normalize("NFKD", text or "").encode("ascii", "ignore").decode().lower()
    return {t for t in re.findall(r"[a-z0-9]{3,}", text)}


def _score(query: str, text: str) -> float:
    q, t = _tokens(query), _tokens(text)
    return round(len(q & t) / len(q), 3) if q else 0.0


class KnowledgePort:
    def __init__(self, base: Path, catalog: Any) -> None:
        self.base = base
        self.catalog = catalog

    def answers(self) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for path in sorted((self.base / "respostas").glob("**/*.yaml")):
            a = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if a.get("resposta") and int(a.get("versao", 1)) >= int(latest.get(a["resposta"], {}).get("versao", 0)):
                latest[a["resposta"]] = a
        return list(latest.values())

    def passages(self) -> list[dict[str, Any]]:
        out = []
        for name, src in self.catalog.sources.items():
            local = src.get("local")
            if not local:
                continue
            for path in sorted((self.base / local).glob("**/*.md")):
                text = path.read_text(encoding="utf-8")
                for para in [p.strip() for p in re.split(r"\n\s*\n", text) if p.strip() and not p.startswith("---")]:
                    out.append({"fonte": name, "trecho": para, "autoridade": src.get("autoridade", "corporativa")})
        return out

    async def invoke(self, request: ActionRequest) -> Observation:
        name = request.integration.name
        if name == "respostas.candidatas":
            q = request.inputs.get("pergunta", "")
            itens = []
            for a in self.answers():
                s = max([_score(q, a.get("pergunta_canonica", ""))] + [_score(q, v) for v in a.get("variacoes") or []])
                if s > 0:
                    itens.append({"id": a["resposta"], "versao": int(a.get("versao", 1)),
                                  "pergunta_canonica": a.get("pergunta_canonica", ""), "texto": a.get("texto", "").strip(),
                                  "pontuacao": s})
            itens.sort(key=lambda i: -i["pontuacao"])
            return Observation("ok", output={"candidatas": {"ids": [i["id"] for i in itens[:5]], "itens": itens[:5]}})
        if name in ("conhecimento.pesquisar_fontes", "conhecimento.pesquisar_documentos"):
            q = request.inputs.get("consulta", "")
            found = sorted(({**p, "s": _score(q, p["trecho"])} for p in self.passages()), key=lambda p: -p["s"])
            fontes = [{"fonte": p["fonte"], "trecho": p["trecho"][:800], "autoridade": p["autoridade"]} for p in found[:5] if p["s"] > 0]
            return Observation("ok", output={"fontes": fontes})
        return Observation("falha", reason=f"busca desconhecida: {name}", error_kind="indisponivel")
