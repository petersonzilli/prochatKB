"""Knowledge adapter (integrations §7): builds the index from the station's sources
and answers the `conhecimento` integrations."""

from __future__ import annotations

import re
from pathlib import Path
from typing import Any

import yaml

from aopkb.core.ports import ActionRequest, Observation
from aopkb.knowledge.index import Index, Passage


def build_index(base: Path, catalog: Any, extra: list[Passage] | None = None, corporate: Path | None = None,
                *, scoped: set[str] | None = None) -> Index:
    idx = Index()
    for name, src in catalog.sources.items():
        local = src.get("local")
        if not local or (name not in scoped if scoped is not None else bool(src.get("finalidades"))):
            continue
        for path in sorted((base / local).glob("**/*.md")):
            text = path.read_text(encoding="utf-8")
            meta: dict[str, Any] = {}
            if text.startswith("---"):
                head, _, text = text[3:].partition("---")
                meta = yaml.safe_load(head) or {}
            for i, para in enumerate(p.strip() for p in re.split(r"\n\s*\n", text) if p.strip()):
                idx.add(Passage(id=f"{name}#{path.stem}-{i + 1}", fonte=name, texto=para, titulo=path.stem,
                                tipo=src.get("tipo", "documentos"), camada=src.get("camada", "B"),
                                autoridade=src.get("autoridade", "corporativa"), classificacao=src.get("classificacao", "interno"),
                                canais=list(src.get("canais") or ["processo", "conversa"]),
                                data=str(meta.get("recuperado_em") or meta.get("vigencia") or "") or None,
                                origem=src.get("origem")))
    for path in sorted((base / "respostas").glob("**/*.yaml")):
        a = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if scoped is None and a.get("resposta"):
            idx.add(Passage(id=f"resposta:{a['resposta']}.v{a.get('versao', 1)}", fonte="respostas", tipo="respostas",
                            titulo=a.get("pergunta_canonica", ""), texto=" ".join([a.get("pergunta_canonica", "")] +
                                                                                  list(a.get("variacoes") or []) + [a.get("texto", "")]),
                            autoridade="corporativa", classificacao=a.get("classe", "publico"),
                            canais=list(a.get("canais") or ["conversa", "processo"]), versao=str(a.get("versao", 1))))
    for name, spec in (catalog.integrations.items() if scoped is None else []):
        idx.add(Passage(id=f"catalogo:{name}", fonte="catalogo", tipo="catalogo", titulo=name, camada="B",
                        texto=f"{name} {spec.efeito} {spec.acesso} recurso {spec.recurso} entradas "
                              f"{' '.join(spec.entradas)} saidas {' '.join(spec.saidas)} skill {spec.skill or ''}",
                        autoridade="operacional", classificacao="interno"))
    if corporate is not None and corporate.exists():
        data = yaml.safe_load(corporate.read_text(encoding="utf-8")) or {}
        for d in data.get("conhecimento", []):
            source = d.get("fonte", "conhecimento.procedimentos")
            spec = catalog.sources.get(source)
            if spec is None or (source not in scoped if scoped is not None else bool(spec.get("finalidades"))):
                continue
            version = d.get("versao")
            identity = f"{source}:{d['id']}"
            if version:
                identity += f".v{version}"
            idx.add(Passage(id=identity, fonte=source, titulo=d["titulo"], texto=d["texto"].strip(),
                            autoridade=spec.get("autoridade", "corporativa"), classificacao=spec.get("classificacao", "interno"),
                            canais=list(spec.get("canais") or ["processo"]), versao=str(version) if version else None,
                            data=str(d["vigencia"]) if d.get("vigencia") else None))
    for p in extra or []:
        idx.add(p)
    return idx


class KnowledgePort:
    def __init__(self, base: Path, catalog: Any, corporate: Path | None = None, cases: Any = None) -> None:
        self.base = base
        self.catalog = catalog
        self.corporate = corporate
        self.cases = cases
        self._index: Index | None = None

    def index(self) -> Index:
        if self._index is None:
            extra = list(self.cases()) if self.cases else []
            self._index = build_index(self.base, self.catalog, extra, self.corporate)
        return self._index

    def answers(self) -> list[dict[str, Any]]:
        latest: dict[str, dict[str, Any]] = {}
        for path in sorted((self.base / "respostas").glob("**/*.yaml")):
            a = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
            if a.get("resposta") and int(a.get("versao", 1)) >= int(latest.get(a["resposta"], {}).get("versao", 0)):
                latest[a["resposta"]] = a
        return list(latest.values())

    def scoped_search(self, request: ActionRequest) -> Observation:
        integration = request.integration
        model = self.catalog.model_resource_for(integration.modelo_destino) if integration.modelo_destino else None
        allowed = set(model.classes) if model is not None else set()
        eligible: set[str] = set()
        denied = {}
        for name in integration.fontes:
            source = self.catalog.sources.get(name)
            if source is None:
                denied[name] = "fonte ausente"
                continue
            actor = request.actor
            roles = source.get("papeis") or []
            permitted_actor = (bool(actor.customer) and source.get("classificacao") == "publico"
                               if actor.kind == "cliente" else actor.kind == "usuario" and actor.role in roles)
            if not permitted_actor:
                denied[name] = "ator"
            elif request.channel not in (source.get("canais") or []):
                denied[name] = "canal"
            elif integration.finalidade not in (source.get("finalidades") or []):
                denied[name] = "finalidade"
            elif source.get("classificacao") not in allowed:
                denied[name] = "classe não aceita pelo modelo destinatário"
            else:
                eligible.add(name)
        index = build_index(self.base, self.catalog, corporate=self.corporate, scoped=eligible)
        try:
            results = index.search(str(request.inputs.get("consulta", "")), channel=request.channel)
        finally:
            index.db.close()
        offers = [{"id": r["id"], "fonte": r["fonte"], "trecho": r["trecho"],
                   "versao": r["versao"], "vigencia": r["data"]} for r in results if r["versao"] and r["data"]]
        return Observation("ok", output={"ofertas": offers}, meta={"fontes_recusadas": denied, "finalidade": integration.finalidade})

    async def invoke(self, request: ActionRequest) -> Observation:
        name = request.integration.name
        if request.integration.fontes:
            return self.scoped_search(request)
        if name == "respostas.orientar_cancelamento":
            for answer in self.answers():
                now = str(request.inputs.get("data", ""))
                validity = answer.get("vigencia") or {}
                if (answer["resposta"] == "contas.cancelar_assinatura" and request.channel in answer.get("canais", [])
                        and str(validity.get("de") or "") <= now <= str(validity.get("ate") or "9999-12-31")):
                    return Observation("ok", output={"orientacao_cancelamento": answer["texto"]},
                                       meta={"resposta": answer["resposta"], "versao": answer["versao"]})
            return Observation("falha", reason="orientação aprovada indisponível", error_kind="indisponivel")
        if name == "respostas.candidatas":
            q = str(request.inputs.get("pergunta", ""))
            found = {r["id"].split(":", 1)[1].rsplit(".v", 1)[0]: r for r in self.index().search(q, sources=["respostas"], limit=5)}
            itens = []
            for a in self.answers():
                if a["resposta"] in found:
                    itens.append({"id": a["resposta"], "versao": int(a.get("versao", 1)),
                                  "pergunta_canonica": a.get("pergunta_canonica", ""), "texto": str(a.get("texto", "")).strip(),
                                  "pontuacao": found[a["resposta"]]["cobertura"]})
            itens.sort(key=lambda i: -i["pontuacao"])
            return Observation("ok", output={"candidatas": {"ids": [i["id"] for i in itens], "itens": itens}})
        if name in ("conhecimento.pesquisar_fontes", "conhecimento.pesquisar_documentos"):
            q = str(request.inputs.get("consulta", ""))
            sources = ["conhecimento.procedimentos"] if name.endswith("documentos") else [
                source for source in self.catalog.sources if not self.catalog.sources[source].get("finalidades")]
            res = self.index().search(q, sources=sources, limit=5)
            fontes = [{"fonte": r["fonte"], "trecho": r["trecho"], "autoridade": r["autoridade"], "data": r["data"],
                       "versao": r["versao"]} for r in res if r["fonte"] not in ("catalogo", "respostas")]
            return Observation("ok", output={"fontes": fontes})
        return Observation("falha", reason=f"busca desconhecida: {name}", error_kind="indisponivel")
