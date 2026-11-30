"""Historical answer passages and current answer selection have different consumers."""

import asyncio
from pathlib import Path

import yaml

from aopkb.adapters.knowledge import KnowledgePort
from aopkb.catalog.loader import load
from aopkb.core.events import Actor
from aopkb.core.ports import ActionRequest
from aopkb.knowledge.answers import Answers
from aopkb.station.station import SEED


def test_search_indexes_history_and_delivers_the_latest_published_text(tmp_path: Path) -> None:
    folder = tmp_path / "respostas"
    folder.mkdir()
    answer_id = "contas.exemplo"
    for version, text in ((2, "expressão histórica"), (10, "texto vigente")):
        (folder / f"exemplo.v{version}.yaml").write_text(yaml.safe_dump(
            {"resposta": answer_id, "versao": version, "texto": text, "pergunta_canonica": "Dúvida"}
        ))
    catalog = load(SEED / "catalogos")
    port = KnowledgePort(tmp_path, catalog)
    answers = Answers(tmp_path)
    historical = answers.get(answer_id, 2)
    assert historical is not None and historical["texto"] == "expressão histórica"
    assert answers.get(answer_id, 3) is None
    assert port.answers() == [answers.latest(answer_id)]
    assert answers.listing() == [dict(port.answers()[0], arquivo=str(folder / "exemplo.v10.yaml"))]
    assert list(port.index().items)[:2] == [f"resposta:{answer_id}.v10", f"resposta:{answer_id}.v2"]
    request = ActionRequest(catalog.integrations["respostas.candidatas"], {"pergunta": "histórica"},
                            1, "", "ao_vivo", Actor("usuario", role="operador"))
    result = asyncio.run(port.invoke(request))
    assert result.output is not None
    item, = result.output["candidatas"]["itens"]
    assert (item["id"], item["versao"], item["texto"]) == (answer_id, 10, "texto vigente")
