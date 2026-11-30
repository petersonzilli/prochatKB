"""Refresh the standalone copies of the demonstration AOPs and controlled banking data."""

from pathlib import Path
from shutil import copyfile

from aopkb.language.parser import read

ROOT = Path(__file__).resolve().parents[1]


def seed_copies() -> dict[Path, Path]:
    """Map each derived path to the source consumed by the station or Simbanco."""
    seed = ROOT / "seed"
    copies = {seed / "controlado" / "dados.yaml": seed / "simbanco" / "dados.yaml"}
    for draft in sorted((seed / "rascunhos").glob("*.aop")):
        aop = read(draft.read_text(encoding="utf-8")).aop
        copies[ROOT / "docs" / "demos" / "aops" / f"{aop.replace('/', '.')}.aop"] = draft
    return copies


if __name__ == "__main__":
    for destination, source in seed_copies().items():
        if not destination.exists() or source.read_bytes() != destination.read_bytes():
            copyfile(source, destination)
