"""Read side of the registry: versions, resolutions, dependents, impact, maturity (spec registry.md)."""

from __future__ import annotations

import json
from collections.abc import Callable, Iterator
from pathlib import Path
from typing import Any

from aopkb.core.blueprint import Blueprint, from_yaml, revision_id, to_yaml, walk
from aopkb.core.ports import Revision
from aopkb.language.printer import print_text

from .git import Git


def compatible_resolutions(
    root: Blueprint,
    lookup: Callable[[str, int], Blueprint | None],
    resolve: Callable[[str, str, int, int], int],
) -> dict[str, int]:
    """Record compatible versions throughout the call tree of a new instance."""
    versions: dict[str, int] = {}
    seen: set[tuple[str, int]] = set()

    def visit(blueprint: Blueprint) -> None:
        key = (blueprint.aop, blueprint.version)
        if key in seen:
            return
        seen.add(key)
        for call in blueprint.calls:
            callee_name = call["aop"]
            version = call["version"]
            if call["compatible"]:
                version = resolve(blueprint.aop, callee_name, version, blueprint.version)
                versions[f"{blueprint.ref}>{callee_name}"] = version
            callee = lookup(callee_name, version)
            if callee is not None:
                visit(callee)

    visit(root)
    return versions


class Registry:
    def __init__(self, trail: Any, base: Path) -> None:
        self.trail = trail
        self.base = base
        self.git = Git(base)

    # -- versions ------------------------------------------------------------------------
    def rows(self, aop: str | None = None) -> list[dict[str, Any]]:
        if aop:
            return self.trail.select("SELECT * FROM registro_versoes WHERE aop=? ORDER BY version", (aop,))
        return self.trail.select("SELECT * FROM registro_versoes ORDER BY aop, version")

    def row(self, aop: str, version: int) -> dict[str, Any] | None:
        rows = self.trail.select("SELECT * FROM registro_versoes WHERE aop=? AND version=?", (aop, version))
        return rows[0] if rows else None

    def latest(self, aop: str) -> int | None:
        rows = self.rows(aop)
        return rows[-1]["version"] if rows else None

    def get(self, aop: str, version: int) -> Blueprint | None:
        row = self.row(aop, version)
        return from_yaml(row["blueprint"]) if row else None

    def all_latest(self) -> list[Blueprint]:
        latest: dict[str, dict[str, Any]] = {}
        for r in self.rows():
            latest[r["aop"]] = r
        return [from_yaml(r["blueprint"]) for r in latest.values()]

    def all_blueprints(self) -> list[Blueprint]:
        return [from_yaml(r["blueprint"]) for r in self.rows()]

    def path_for(self, aop: str, version: int) -> str:
        dom, rest = aop.split(".", 1)
        sub, name = rest.split("/", 1)
        return f"aops/{dom}/{sub}/{name}.v{version}.blueprint.yaml"

    # -- compatible resolution -------------------------------------------------------------
    def homologations(self, callee: str | None = None) -> list[dict[str, Any]]:
        if callee:
            return self.trail.select("SELECT * FROM registro_homologacoes WHERE callee=? ORDER BY id", (callee,))
        return self.trail.select("SELECT * FROM registro_homologacoes ORDER BY id")

    def resolve_compatible(self, caller: str, callee: str, min_version: int, caller_version: int | None = None) -> int:
        best = min_version
        for h in self.homologations(callee):
            if h["caller"] != caller or not h["ok"] or h["resolved"] < min_version:
                continue
            if caller_version is not None and h["caller_version"] != caller_version:
                continue
            best = max(best, int(h["resolved"]))
        return best

    def resolutions(self, bp: Blueprint) -> dict[str, int]:
        return compatible_resolutions(bp, self.get, self.resolve_compatible)

    # -- dependents and impact ---------------------------------------------------------------
    def callers(self, aop: str, version: int | None = None) -> list[dict[str, Any]]:
        out = []
        for r in self.rows():
            for c in json.loads(r["calls"] or "[]"):
                if c["aop"] != aop:
                    continue
                if version is not None and not (c["version"] == version or (c["compatible"] and c["version"] <= version)):
                    continue
                out.append({"aop": r["aop"], "version": r["version"], "mode": "compativel" if c["compatible"] else "fixa",
                            "calls": f"{c['aop']}.v{c['version']}{'+' if c['compatible'] else ''}"})
        return out

    def dependents(self, aop: str, version: int | None = None) -> list[dict[str, Any]]:
        out, seen = [], set()
        frontier = [(aop, version, 0)]
        while frontier:
            a, v, depth = frontier.pop(0)
            for c in self.callers(a, v):
                key = (c["aop"], c["version"])
                if key in seen:
                    continue
                seen.add(key)
                c["depth"] = depth + 1
                c["direct"] = depth == 0
                out.append(c)
                frontier.append((c["aop"], c["version"], depth + 1))
        return out

    def impact(self, kind: str, name: str, catalog: Any) -> dict[str, list[str]]:
        """AOPs and integrations affected by a change to a field, type, integration, skill, guardrail or source."""
        aops: list[str] = []
        integrations: list[str] = []
        vocab = catalog.vocab
        fields_of_type = set()
        if kind == "tipo":
            def uses(ref: Any) -> bool:
                return ref.name == name or (ref.arg is not None and uses(ref.arg)) or (
                    ref.name in vocab.types and vocab.types[ref.name].kind == "registro"
                    and any(uses(m) for m in vocab.types[ref.name].members.values()) and ref.name != name)
            fields_of_type = {f for f, d in vocab.fields.items() if uses(d.tipo)}
            for iname, spec in catalog.integrations.items():
                if any(uses(t) for t in {**spec.entradas, **spec.saidas}.values()):
                    integrations.append(iname)
        for bp in self.all_latest():
            hit = False
            if kind in ("campo", "tipo"):
                targets = {name} if kind == "campo" else fields_of_type
                fields = set(bp.inputs) | set(bp.outputs) | set(bp.optional_outputs)
                for s in walk(bp.body):
                    fields |= set(s.reads) | set(s.writes)
                hit = bool(fields & targets)
                if not hit and kind == "tipo":
                    hit = any(s.integration in integrations for s in walk(bp.body))
            elif kind in ("integracao", "skill"):
                integ = name
                if kind == "skill":
                    integ_names = [i for i, s in catalog.integrations.items() if s.skill and s.skill.split("@")[0] == name.split("@")[0]]
                else:
                    integ_names = [integ]
                hit = any(s.integration in integ_names for s in walk(bp.body))
                integrations = integ_names
            elif kind == "guardrail":
                hit = any(g["name"] == name for g in bp.guardrails)
            elif kind == "fonte":
                hit = any(s.criteria == name or name in s.sources for s in walk(bp.body))
            elif kind == "recurso":
                hit = name in bp.resource_names
            if hit:
                aops.append(bp.ref)
        # callers of affected AOPs are affected too (they run them)
        for ref in list(aops):
            a, v = ref.rsplit(".v", 1)
            for d in self.dependents(a, int(v)):
                r = f"{d['aop']}.v{d['version']}"
                if r not in aops:
                    aops.append(r)
        return {"aops": aops, "integracoes": sorted(set(integrations))}

    def distinct_codes(self) -> set[str]:
        return {r["code"] for r in self.trail.select("SELECT code FROM registro_distintos")}

    # -- revisions for the executor --------------------------------------------------------------
    def revision_for(self, aop: str, version: int) -> Revision:
        row = self.row(aop, version)
        if row is None:
            raise KeyError(f"versão não publicada: {aop}.v{version}")
        bp = from_yaml(row["blueprint"])
        return Revision(revision_id=revision_id(row["blueprint"]), blueprint=bp, text=row["text"], origin="publicada",
                        commit=row["commit_ref"])

    def revision(self, revision_id_: str) -> Revision:
        rev = self.trail.get_revision(revision_id_)
        if rev is None:
            raise KeyError(f"revisão desconhecida: {revision_id_}")
        return rev

    def get_published(self, aop: str, version: int) -> Blueprint | None:
        return self.get(aop, version)

    # -- maturity card -------------------------------------------------------------------------------
    def maturity(self) -> dict[str, Any]:
        rows = self.rows()
        card: dict[str, Any] = {"aops": [], "por_fnf": {}, "por_extensao": {}, "por_ia": {}, "emergente": {}, "compartilhadas": []}
        for r in rows:
            sig = json.loads(r["signature"] or "{}")
            bp = from_yaml(r["blueprint"])
            card["aops"].append({"aop": r["aop"], "versao": r["version"], "fnf": sig.get("fnf"), "extensoes": sig.get("extensions"),
                                 "ia": sig.get("ai_level"), "ia_emergente": sig.get("emergent_ai_level"),
                                 "compartilhada": bool(r["shared"]), "commit": (r["commit_ref"] or "")[:10],
                                 "chamadas": [f"{c['aop']}.v{c['version']}{'+' if c['compatible'] else ''}" for c in bp.calls]})
            card["por_fnf"][str(sig.get("fnf"))] = card["por_fnf"].get(str(sig.get("fnf")), 0) + 1
            for e in sig.get("extensions", []):
                card["por_extensao"][e] = card["por_extensao"].get(e, 0) + 1
            card["por_ia"][str(sig.get("ai_level"))] = card["por_ia"].get(str(sig.get("ai_level")), 0) + 1
            em = "permitida" if bp.agency.get("emergent") else "desligada"
            card["emergente"][em] = card["emergente"].get(em, 0) + 1
            if r["shared"]:
                card["compartilhadas"].append({"aop": f"{r['aop']}.v{r['version']}",
                                               "chamadores": [f"{c['aop']}.v{c['version']}" for c in self.callers(r["aop"], r["version"])]})
        return card

    def iter_blueprint_files(self) -> Iterator[Path]:
        yield from sorted((self.base / "aops").glob("**/*.blueprint.yaml"))

    def text_of(self, bp: Blueprint) -> str:
        return print_text(bp)[0]

    def yaml_of(self, bp: Blueprint) -> str:
        return to_yaml(bp)
