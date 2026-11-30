"""Read the station's versioned YAML policies and approved answers."""

from __future__ import annotations

from collections.abc import Iterator
from pathlib import Path
from typing import Any

import yaml


def documents(folder: Path, key: str) -> Iterator[tuple[Path, dict[str, Any]]]:
    """Yield documents in file order, including historical versions."""
    for path in sorted(folder.glob("**/*.yaml")):
        data = yaml.safe_load(path.read_text(encoding="utf-8")) or {}
        if key in data:
            yield path, data


def read_versions(folder: Path, key: str) -> dict[str, list[tuple[int, Path, dict[str, Any]]]]:
    out: dict[str, list[tuple[int, Path, dict[str, Any]]]] = {}
    for path, data in documents(folder, key):
        out.setdefault(str(data[key]), []).append((int(data.get("versao", 1)), path, data))
    for v in out.values():
        v.sort(key=lambda x: x[0])
    return out


class Answers:
    """Approved answers (`respostas/`), latest version of each."""

    def __init__(self, base: Path) -> None:
        self.all = read_versions(base / "respostas", "resposta")
        self.current = {name: versions[-1] for name, versions in self.all.items()}

    def latest(self, answer_id: str) -> dict[str, Any] | None:
        entry = self.current.get(answer_id)
        return dict(entry[2]) if entry else None

    def get(self, answer_id: str, version: int | None = None) -> dict[str, Any] | None:
        if version is None:
            return self.latest(answer_id)
        for number, _, data in reversed(self.all.get(answer_id, [])):
            if number == version:
                return dict(data)
        return None

    def listing(self) -> list[dict[str, Any]]:
        return [dict(data, arquivo=str(path)) for _, (_, path, data) in sorted(self.current.items())]
