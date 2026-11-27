"""As telas do arquiteto (U-5: J-A1 a J-A7): rascunhos, editor e compilacao, comparar, testar, publicar, versoes
publicadas, decisao de propostas e catalogos. Os catalogos servem tambem a engenharia (J-E2),
cada papel nos que mantem.

Cada ato chama a mesma rotina da linha de comando (`studio`, `registry`, `learning`, `station.servicos.publish_catalogs`). Todos
os papeis veem AOPs, rascunhos e catalogos; so o arquiteto edita, publica e decide (users-experiences 3.2). O rascunho
por instrucoes roda em segundo plano, porque o modelo pode levar minutos (D-91).
"""

from __future__ import annotations

import asyncio
import difflib
import logging
import re
import secrets
import shutil
import tempfile
import threading
from dataclasses import dataclass, field
from datetime import datetime
from pathlib import Path
from typing import Any, cast

import yaml
from starlette.requests import Request
from starlette.responses import RedirectResponse, Response
from starlette.routing import Route

from aopkb.catalog.loader import load_catalog, problems
from aopkb.compiler import CompileError
from aopkb.core.errors import AopkbError, NotFoundError
from aopkb.core.ids import AopRef
from aopkb.core.records import DataMode
from aopkb.language import AopSyntaxError, text_of
from aopkb.learning import ProposalError
from aopkb.registry.base import changed_catalogs, git
from aopkb.station.servicos import CATALOG_OWNERS, CatalogRefused, publish_catalogs
from aopkb.station.station import Station
from aopkb.studio import NotAllowed, Studio

from .conducao import landing
from .nucleo import Context, Panel, Redirect, sentence
from .operador import _field_spec, _values

ARQUITETO = ("arquiteto",)
DRAFT_FILE = re.compile(r"[a-z][a-z0-9_]*\.aop")
DISTINCT = re.compile(r"aop distinto ([0-9a-f]{16})")
HEADER = re.compile(r"^aop:\s*(\S+)\s*$.*?^versao:\s*(\d+)\s*$", re.MULTILINE | re.DOTALL)


@dataclass
class Compilation:
    """O resultado da ultima compilacao de um rascunho, guardado na memoria do painel para o rodape do editor."""

    at: datetime
    ok: bool
    problems: list[Any] = field(default_factory=list)
    blueprint: Any = None


@dataclass
class DraftJob:
    """Um rascunho por instrucoes em andamento (J-A1)."""

    job_id: str
    usuario: str
    dominio: str
    nome: str
    instrucoes: str
    modo: str
    state: str = "trabalhando"  # trabalhando, perguntas, pronto, falhou
    drafted: Any = None
    error: str | None = None


def _header(text: str) -> tuple[str, int] | None:
    found = HEADER.search(text)
    return (found.group(1), int(found.group(2))) if found else None


def _check(station: Station, path: Path) -> str:
    """Se o rascunho compila, sem regrava-lo: a compilacao roda numa copia."""
    with tempfile.TemporaryDirectory() as folder:
        copy = Path(folder) / path.name
        shutil.copyfile(path, copy)
        try:
            Studio(station.registry, station.catalog, Path(folder)).compile(copy)
        except (AopSyntaxError, CompileError) as error:
            return f"{len(error.problems)} erro(s)"
        except AopkbError as error:
            return sentence(error)
    return "compila"


def _signature(blueprint: Any) -> dict[str, Any]:
    signature, limits = blueprint.signature, blueprint.limits.computed
    return {
        "fnf": signature.fnf,
        "extensoes": "+".join(signature.extensions) or "nenhuma",
        "ia": signature.ai_level,
        "busca": signature.fnf3_search,
        "tempo": limits.machine_time,
        "espera": limits.human_wait,
        "modelo": limits.model_calls,
    }


def _diff_lines(before: str, after: str, label_before: str, label_after: str) -> list[str]:
    return [
        line.rstrip("\n")
        for line in difflib.unified_diff(before.splitlines(keepends=True), after.splitlines(keepends=True), label_before, label_after)
    ]


def routes(panel: Panel) -> list[Route]:
    conductor = panel.conductor
    assert conductor is not None
    compilations: dict[str, Compilation] = {}
    drafting: dict[str, DraftJob] = {}
    lock = threading.Lock()

    def need(request: Request, ctx: Context, ato: str) -> Response | None:
        if ctx.papel in ARQUITETO:
            return None
        return panel.refused(request, ctx, ato, f"o papel ativo é {ctx.papel}", ARQUITETO)

    def draft_of(station: Station, arquivo: str) -> Path:
        if not DRAFT_FILE.fullmatch(arquivo):
            raise Redirect("/rascunhos?nao_encontrado=" + arquivo[:60])
        path = station.studio.drafts / arquivo
        if not path.exists():
            raise Redirect("/rascunhos?nao_encontrado=" + arquivo)
        return path

    # --- J-A2 · rascunhos e editor ---------------------------------------------------

    async def rascunhos(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        rows = []
        folder = station.studio.drafts
        for path in sorted(folder.glob("*.aop")) if folder.exists() else []:
            header = _header(path.read_text(encoding="utf-8"))
            origem, publicada = "—", False
            if header:
                versions = station.registry.versions(header[0])
                earlier = [version for version in versions if version < header[1]]
                origem, publicada = (f"v{earlier[-1]} publicada" if earlier else "primeira versão"), header[1] in versions
            rows.append(
                {
                    "arquivo": path.name,
                    "aop": header[0] if header else "?",
                    "versao": header[1] if header else "?",
                    "origem": origem,
                    "publicada": publicada,
                    "estado": _check(station, path),
                    "mudado": datetime.fromtimestamp(path.stat().st_mtime).astimezone(),
                }
            )
        return panel.render(request, "rascunhos.html", ctx, rows=rows, nao_encontrado=request.query_params.get("nao_encontrado"))

    async def editor(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        arquivo = request.path_params["arquivo"]
        path = draft_of(station, arquivo)
        text = path.read_text(encoding="utf-8")
        header = _header(text)
        origem = None
        if header:
            earlier = [version for version in station.registry.versions(header[0]) if version < header[1]]
            origem = f"{header[0].split('/')[-1]}.v{earlier[-1]}" if earlier else None
        last = compilations.get(arquivo)
        by_line: dict[int, list[Any]] = {}
        for problem in last.problems if last else []:
            by_line.setdefault(problem.line, []).append(
                {
                    "code": problem.code,
                    "message": problem.message,
                    "hint": problem.hint,
                    "distinto": (m.group(1) if (m := DISTINCT.search(problem.hint or "")) else None),
                }
            )
        proposta = request.query_params.get("proposta")
        item = None
        if proposta:
            try:
                item = station.proposals.get(proposta)
            except (ProposalError, AopkbError):
                item = None
        # As outras propostas aprovadas para a mesma AOP ficam a vista: a nova versao pode atender a mais de uma (INT-55).
        outras = [
            other
            for other in station.proposals.list("aprovada")
            if header and other.aop == header[0] and (item is None or other.proposta_id != item.proposta_id)
        ]
        return panel.render(
            request,
            "rascunho.html",
            ctx,
            arquivo=arquivo,
            texto=text,
            linhas=text.splitlines(),
            header=header,
            outras=outras,
            origem=origem,
            ultima=last,
            por_linha=by_line,
            assinatura=_signature(last.blueprint) if last and last.ok else None,
            proposta=item,
            salvo=request.query_params.get("salvo"),
            distinto=request.query_params.get("distinto"),
        )

    async def salvar(request: Request) -> Response:
        """Salvar e compilar. Ao compilar, o texto e regravado na forma canonica, e as linhas dos erros sao as dela."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, "editar um rascunho")) is not None:
            return refused
        data = await panel.form(request)
        station = panel.station()
        arquivo = request.path_params["arquivo"]
        path = draft_of(station, arquivo)
        text = data.get("texto", "").replace("\r\n", "\n")
        if text and not text.endswith("\n"):
            text += "\n"
        path.write_text(text, encoding="utf-8")
        volta = f"/rascunhos/{arquivo}" + (f"?proposta={data['proposta']}" if data.get("proposta") else "")
        if data.get("acao") != "compilar":
            compilations.pop(arquivo, None)
            return RedirectResponse(volta + ("&" if "?" in volta else "?") + "salvo=1", status_code=303)
        now = datetime.now().astimezone()
        try:
            compiled = station.studio.compile(path)
        except (AopSyntaxError, CompileError) as error:
            compilations[arquivo] = Compilation(now, False, list(error.problems))
        except AopkbError as error:
            compilations[arquivo] = Compilation(now, False, [_Problem("—", 0, sentence(error))])
        else:
            compilations[arquivo] = Compilation(now, True, blueprint=compiled.blueprint)
        return RedirectResponse(volta, status_code=303)

    async def distinto(request: Request) -> Response:
        """J-A2, C302: declarar distintos dois trechos apontados como copia exata, com a justificativa."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, "declarar trechos distintos")) is not None:
            return refused
        data = await panel.form(request)
        station = panel.station()
        arquivo = request.path_params["arquivo"]
        draft_of(station, arquivo)
        try:
            station.studio.declare_distinct(data.get("trecho", ""), data.get("justificativa", "").strip() or "", ctx.actor)
        except (NotAllowed, AopkbError, ValueError) as error:
            return panel.render(
                request, "erro.html", ctx, status=400, erro=f"Não deu para declarar os trechos distintos: {sentence(error)}"
            )
        compilations.pop(arquivo, None)
        return RedirectResponse(f"/rascunhos/{arquivo}?distinto={data.get('trecho', '')}", status_code=303)

    # --- J-A1 · rascunho por instrucoes ------------------------------------------------

    def _domains(station: Station) -> list[str]:
        found = []
        for area, data in station.catalog.domains.items():
            if isinstance(data, dict):
                found += [f"{area}.{sub}" for sub in (data.get("subdominios") or {})]
        return sorted(found)

    def _run_draft(job: DraftJob, answers: list[str]) -> None:
        station: Station | None = None
        try:
            station = Station(panel.home)
            from aopkb.core.records import Actor

            actor = Actor(usuario=job.usuario, papel="arquiteto")
            job.drafted = asyncio.run(
                station.studio.draft(
                    station.port("llm.rascunhar_aop"),
                    instructions=job.instrucoes,
                    domain=job.dominio,
                    name=job.nome,
                    actor=actor,
                    answers=answers,
                    data_mode=cast("DataMode", job.modo),  # conferido no formulario
                )
            )
            job.state = "perguntas" if job.drafted.questions else "pronto"
        except (AopkbError, KeyError, OSError, ValueError) as error:
            job.state, job.error = "falhou", sentence(error)
        except Exception as error:  # a tela mostra a falha em vez de o trabalho sumir
            job.state, job.error = "falhou", f"{type(error).__name__}: {error}"
            logging.getLogger("aopkb.painel").exception("rascunho por instrucoes: erro inesperado")
        finally:
            if station is not None:
                station.release_browser()
                station.close()

    def _launch_draft(job: DraftJob, answers: list[str]) -> None:
        with lock:
            drafting[job.job_id] = job
        threading.Thread(target=_run_draft, args=(job, answers), name=f"rascunho-{job.job_id}", daemon=True).start()

    async def novo(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, "criar um rascunho por instruções")) is not None:
            return refused
        station = panel.station()
        dominios = _domains(station)
        if request.method == "GET":
            return panel.render(request, "rascunho_novo.html", ctx, dominios=dominios, valores={})
        data = await panel.form(request)
        modo = data.get("modo", "controlado")
        if modo not in ("controlado", "ao_vivo") or not data.get("nome") or not data.get("instrucoes", "").strip():
            return panel.render(
                request,
                "rascunho_novo.html",
                ctx,
                dominios=dominios,
                valores=data,
                status=400,
                erro="Informe o domínio, o nome, as instruções e o modo.",
            )
        job = DraftJob(
            job_id=secrets.token_hex(6),
            usuario=ctx.user.usuario,
            dominio=data.get("dominio", ""),
            nome=data["nome"].strip(),
            instrucoes=data["instrucoes"],
            modo=modo,
        )
        _launch_draft(job, [])
        return RedirectResponse(f"/rascunhos/novo/{job.job_id}", status_code=303)

    async def novo_andamento(request: Request) -> Response:
        ctx = panel.context(request)
        job = drafting.get(request.path_params["job_id"])
        if job is None:
            return panel.render(
                request, "erro.html", ctx, status=404, erro="Este rascunho por instruções não existe mais: o painel foi reiniciado."
            )
        if job.state == "pronto" and not job.drafted.errors and job.drafted.path:
            raise Redirect(f"/rascunhos/{job.drafted.path.name}?novo=1")
        return panel.render(request, "rascunho_andamento.html", ctx, job=job)

    async def responder(request: Request) -> Response:
        """Cada resposta reenvia ao assistente, com as instrucoes de antes (J-A1)."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, "responder ao assistente")) is not None:
            return refused
        await panel.form(request)
        job = drafting.get(request.path_params["job_id"])
        if job is None or job.state != "perguntas" or job.usuario != ctx.user.usuario:
            raise Redirect("/rascunhos/novo")
        answers = [answer.strip() for answer in request.state.lists.get("resposta", [])]
        again = DraftJob(
            job_id=secrets.token_hex(6), usuario=job.usuario, dominio=job.dominio, nome=job.nome, instrucoes=job.instrucoes, modo=job.modo
        )
        _launch_draft(again, answers)
        return RedirectResponse(f"/rascunhos/novo/{again.job_id}", status_code=303)

    # --- J-A3 · comparar e testar -------------------------------------------------------

    async def comparar(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        arquivo = request.path_params["arquivo"]
        path = draft_of(station, arquivo)
        try:
            diff, summary = station.studio.compare(path)
        except (AopSyntaxError, CompileError, AopkbError) as error:
            return panel.render(
                request, "rascunho_comparar.html", ctx, arquivo=arquivo, erro=_not_compiling(error), diferenca=[], resumo=[]
            )
        return panel.render(request, "rascunho_comparar.html", ctx, arquivo=arquivo, diferenca=diff.splitlines(), resumo=summary)

    def _not_compiling(error: BaseException) -> str:
        if isinstance(error, (AopSyntaxError, CompileError)):
            return f"O rascunho não compila ({len(error.problems)} erro(s)). Compile no editor para ver os erros ao lado das linhas."
        return sentence(error)

    def _cases(station: Station, aop: str) -> list[dict[str, Any]]:
        """Os casos gravados da AOP, com as propostas aprovadas que nasceram de cada um."""
        origins: dict[str, list[str]] = {}
        for item in station.proposals.list("aprovada"):
            for origin in item.origens:
                if (
                    item.aop == aop
                    and origin.chamada
                    and item.proposta_id not in origins.get(key := f"{origin.execucao}/{origin.chamada}", [])
                ):
                    origins.setdefault(key, []).append(item.proposta_id)
        return [{**case, "propostas": origins.get(case["caso"], [])} for case in station.recorded_cases(aop)]

    async def testar(request: Request) -> Response:
        """J-A3: o candidato roda no modo controlado, como execucao de teste. Nada e publicado."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, "testar um rascunho")) is not None:
            return refused
        station = panel.station()
        arquivo = request.path_params["arquivo"]
        path = draft_of(station, arquivo)
        try:
            compiled = station.studio.compile(path)
        except (AopSyntaxError, CompileError, AopkbError) as error:
            return panel.render(
                request, "rascunho_testar.html", ctx, arquivo=arquivo, erro=_not_compiling(error), campos=[], valores={}, erros={}
            )
        campos = [_field_spec(station, name) for name in compiled.blueprint.contract.inputs]
        ref = compiled.blueprint.ref
        page = {"arquivo": arquivo, "ref": ref, "campos": campos, "casos": _cases(station, ref.aop)}
        if request.method == "GET":
            return panel.render(request, "rascunho_testar.html", ctx, **page, valores={}, erros={})
        data = await panel.form(request)
        if data.get("caso"):  # PL-03: as entradas de uma chamada gravada, no modo em que ela rodou
            try:
                values, mode = station.recorded_case(data["caso"], ref.aop)
            except AopkbError as error:
                return panel.render(request, "rascunho_testar.html", ctx, **page, valores=data, erros={"caso": sentence(error)}, status=400)
        else:
            values, errors = _values(station, [spec["name"] for spec in campos], data)
            if errors:
                return panel.render(request, "rascunho_testar.html", ctx, **page, valores=data, erros=errors, status=400)
            mode = "controlado"
        candidate = compiled.revision(datetime.now().astimezone())
        actor = ctx.actor
        job = conductor.launch(
            "testar",
            actor,
            lambda s: s.candidate_executor(candidate).start(ref, values, actor, data_mode=mode, test=True),
            step_by_step=data.get("passo_a_passo") == "1",
        )
        return RedirectResponse(await landing(job), status_code=303)

    # --- J-A4 · publicar ---------------------------------------------------------------

    def _confirmation(station: Station, path: Path) -> dict[str, Any]:
        compiled = station.studio.compile(path)
        ref = compiled.blueprint.ref
        versions = station.registry.versions(ref.aop)
        earlier = [version for version in versions if version < ref.version]
        anterior = None
        dependentes: list[Any] = []
        if earlier:
            previous = AopRef(ref.aop, earlier[-1])
            entry = next((item for item in station.registry.entries() if item.ref == previous), None)
            anterior = {"ref": previous, "commit": entry.commit if entry else None}
            dependentes = station.registry.dependents(previous)
        diff, summary = station.studio.compare(path)
        aprovadas = sorted(station.proposals.list("aprovada"), key=lambda item: (item.aop != ref.aop, item.proposta_id))
        existe = ref.version in versions
        return {
            "ref": ref,
            "assinatura": _signature(compiled.blueprint),
            "anterior": anterior,
            "dependentes": dependentes,
            "diferenca": diff.splitlines(),
            "resumo": summary,
            "aprovadas": aprovadas,
            "existe": existe,
            "proxima": (max(versions) + 1) if versions else 1,
        }

    async def publicar(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, "publicar uma AOP")) is not None:
            return refused
        station = panel.station()
        arquivo = request.path_params["arquivo"]
        path = draft_of(station, arquivo)
        try:
            page = _confirmation(station, path)
        except (AopSyntaxError, CompileError, AopkbError) as error:
            return panel.render(request, "rascunho_publicar.html", ctx, arquivo=arquivo, erro=_not_compiling(error), page=None, marcadas=[])
        marcadas = [request.query_params.get("proposta")] if request.query_params.get("proposta") else []
        if request.method == "GET":
            return panel.render(request, "rascunho_publicar.html", ctx, arquivo=arquivo, page=page, marcadas=marcadas)
        await panel.form(request)
        chosen = tuple(item for item in request.state.lists.get("proposta", []) if item)
        abrir = request.state.lists.get("abrir_dependentes", [""])[0] == "1"
        try:
            published = station.studio.publish(path, ctx.actor, proposals=chosen)
        except (AopSyntaxError, CompileError) as error:
            return panel.render(
                request, "rascunho_publicar.html", ctx, arquivo=arquivo, erro=_not_compiling(error), page=None, marcadas=[], status=400
            )
        except (NotAllowed, ProposalError, AopkbError) as error:
            return panel.render(
                request,
                "rascunho_publicar.html",
                ctx,
                arquivo=arquivo,
                page=page,
                marcadas=list(chosen),
                status=400,
                erro=f"Nada foi publicado: {sentence(error)}",
            )
        compilations.pop(arquivo, None)
        abertos = station.studio.open_dependents(published) if abrir and published.dependents else []
        return panel.render(request, "publicado.html", ctx, published=published, abertos=[item.name for item in abertos], propostas=chosen)

    # --- J-A5 · versoes publicadas -----------------------------------------------------

    async def aops(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        grouped: dict[str, list[Any]] = {}
        for entry in sorted(station.registry.entries(), key=lambda item: (item.ref.aop, -item.ref.version)):
            grouped.setdefault(entry.ref.aop, []).append(entry)
        return panel.render(request, "aops.html", ctx, grupos=grouped)

    async def versao(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        params = request.path_params
        aop = f"{params['dominio']}/{params['nome']}"
        try:
            ref = AopRef(aop, int(params["versao"])) if "versao" in params else station.registry.latest(aop)
            revision = station.registry.get(ref)
        except (ValueError, NotFoundError, AopkbError) as error:
            return panel.render(request, "erro.html", ctx, status=404, erro=sentence(error))
        entry = next((item for item in station.registry.entries() if item.ref == ref), None)
        ver = request.query_params.get("ver", "texto")
        return panel.render(
            request,
            "aop_versao.html",
            ctx,
            ref=ref,
            entry=entry,
            ver=ver,
            versoes=station.registry.versions(aop),
            texto=text_of(revision.blueprint()) if ver != "blueprint" else revision.blueprint_yaml,
            dependentes=station.registry.dependents(ref),
            descricao=revision.blueprint().description,
        )

    async def abrir(request: Request) -> Response:
        """J-A5 e J-A6: gera o texto de uma versao publicada em `rascunhos/`, como esta ou com a proxima versao."""
        ctx = panel.context(request)
        if (refused := need(request, ctx, "abrir uma versão como rascunho")) is not None:
            return refused
        data = await panel.form(request)
        station = panel.station()
        try:
            ref = AopRef.parse(data.get("ref", ""))
            path = station.studio.open(ref, new_version=data.get("nova_versao") == "1")
        except (ValueError, AopkbError) as error:
            return panel.render(request, "erro.html", ctx, status=400, erro=sentence(error))
        compilations.pop(path.name, None)
        proposta = data.get("proposta")
        return RedirectResponse(f"/rascunhos/{path.name}" + (f"?proposta={proposta}" if proposta else ""), status_code=303)

    # --- J-A6 · decidir uma proposta -----------------------------------------------------

    async def decidir(request: Request) -> Response:
        ctx = panel.context(request)
        if (refused := need(request, ctx, "decidir uma proposta")) is not None:
            return refused
        data = await panel.form(request)
        proposta_id = request.path_params["proposta_id"]
        try:
            panel.station().proposals.decide(proposta_id, data.get("decisao", ""), data.get("justificativa", ""), ctx.actor)
        except (ProposalError, AopkbError) as error:
            return panel.refused(request, ctx, f"decidir {proposta_id}", sentence(error).rstrip("."))
        return RedirectResponse(f"/propostas/{proposta_id}", status_code=303)

    # --- J-A7 · catalogos ----------------------------------------------------------------

    def _catalog_files(station: Station) -> list[dict[str, Any]]:
        folder = station.base / "catalogos"
        owners = {name: role for role, names in CATALOG_OWNERS.items() for name in names}
        changed = set(changed_catalogs(station.base))
        files = []
        for path in sorted(folder.rglob("*.yaml")):
            name = path.relative_to(folder).as_posix()
            owner = next((role for prefix, role in owners.items() if name.startswith(prefix)), "—")
            files.append({"nome": name, "dono": owner, "mudado": name in changed})
        return files

    def _catalog_path(station: Station, nome: str) -> Path:
        known = {item["nome"] for item in _catalog_files(station)}
        if nome not in known:
            raise Redirect("/catalogos?nao_encontrado=" + nome[:60])
        return station.base / "catalogos" / nome

    def _owns(ctx: Context, nome: str) -> bool:
        return ctx.papel in CATALOG_OWNERS and nome.startswith(CATALOG_OWNERS[ctx.papel])

    async def catalogos(request: Request) -> Response:
        ctx = panel.context(request)
        station = panel.station()
        found = problems(load_catalog(station.base / "catalogos")) if request.query_params.get("validar") else None
        return panel.render(
            request,
            "catalogos.html",
            ctx,
            arquivos=_catalog_files(station),
            problemas=found,
            publicado=request.query_params.get("publicado"),
            nao_encontrado=request.query_params.get("nao_encontrado"),
        )

    async def catalogo(request: Request) -> Response:
        """O arquivo como texto YAML. Ao salvar, o texto precisa ler e os catalogos precisam continuar consistentes."""
        ctx = panel.context(request)
        station = panel.station()
        nome = request.path_params["nome"]
        path = _catalog_path(station, nome)
        if request.method == "GET":
            return panel.render(
                request,
                "catalogo.html",
                ctx,
                nome=nome,
                texto=path.read_text(encoding="utf-8"),
                pode=_owns(ctx, nome),
                salvo=request.query_params.get("salvo"),
            )
        if not _owns(ctx, nome):
            return panel.refused(
                request,
                ctx,
                f"editar {nome}",
                f"o papel ativo é {ctx.papel}, e {nome} é mantido por outro papel",
                [role for role, names in CATALOG_OWNERS.items() if nome.startswith(names)],
            )
        data = await panel.form(request)
        text = data.get("texto", "").replace("\r\n", "\n")
        found = _try_catalog(station.base / "catalogos", nome, text)
        if found:
            return panel.render(request, "catalogo.html", ctx, nome=nome, texto=text, pode=True, problemas=found, status=400)
        path.write_text(text, encoding="utf-8")
        return RedirectResponse(f"/catalogos/{nome}?salvo=1", status_code=303)

    async def catalogos_publicar(request: Request) -> Response:
        ctx = panel.context(request)
        if ctx.papel not in CATALOG_OWNERS:
            return panel.refused(request, ctx, "publicar os catálogos", f"o papel ativo é {ctx.papel}", tuple(CATALOG_OWNERS))
        station = panel.station()
        changed = changed_catalogs(station.base)
        mine = [name for name in changed if name.startswith(CATALOG_OWNERS[ctx.papel])]
        diff = git(station.base, "diff", "HEAD", "--", *[f"catalogos/{name}" for name in mine]).splitlines() if mine else []
        novos = [name for name in mine if not git(station.base, "ls-files", "--", f"catalogos/{name}")]
        page: dict[str, Any] = {
            "mine": mine,
            "outros": [name for name in changed if name not in mine],
            "diferenca": diff,
            "novos": novos,
            "aprovadas": station.proposals.list("aprovada"),
        }
        if request.method == "GET":
            return panel.render(request, "catalogos_publicar.html", ctx, **page, valores={})
        data = await panel.form(request)
        chosen = tuple(item for item in request.state.lists.get("proposta", []) if item)
        mensagem = data.get("mensagem", "").strip()
        found = problems(load_catalog(station.base / "catalogos"))
        if not mensagem or found:
            return panel.render(
                request,
                "catalogos_publicar.html",
                ctx,
                **page,
                valores=data,
                status=400,
                problemas=found,
                erro="Escreva a mensagem da publicação." if not mensagem else "Os catálogos estão inconsistentes.",
            )
        try:
            commit, _mine, _others = publish_catalogs(panel.home, ctx.actor, mensagem, chosen)
        except (CatalogRefused, ProposalError, AopkbError) as error:
            return panel.render(
                request, "catalogos_publicar.html", ctx, **page, valores=data, status=400, erro=f"Nada foi publicado: {sentence(error)}"
            )
        if commit is None:
            return panel.render(
                request, "catalogos_publicar.html", ctx, **page, valores=data, status=400, erro="Nada a publicar: os catálogos não mudaram."
            )
        return RedirectResponse(f"/catalogos?publicado={commit[:10]}", status_code=303)

    return [
        Route("/rascunhos", rascunhos),
        Route("/rascunhos/novo", novo, methods=["GET", "POST"]),
        Route("/rascunhos/novo/{job_id}", novo_andamento),
        Route("/rascunhos/novo/{job_id}/responder", responder, methods=["POST"]),
        Route("/rascunhos/{arquivo}", editor),
        Route("/rascunhos/{arquivo}/salvar", salvar, methods=["POST"]),
        Route("/rascunhos/{arquivo}/distinto", distinto, methods=["POST"]),
        Route("/rascunhos/{arquivo}/comparar", comparar),
        Route("/rascunhos/{arquivo}/testar", testar, methods=["GET", "POST"]),
        Route("/rascunhos/{arquivo}/publicar", publicar, methods=["GET", "POST"]),
        Route("/aops", aops),
        Route("/aops/abrir", abrir, methods=["POST"]),
        Route("/aops/{dominio}/{nome}", versao),
        Route("/aops/{dominio}/{nome}/v{versao:int}", versao),
        Route("/propostas/{proposta_id}/decidir", decidir, methods=["POST"]),
        Route("/catalogos", catalogos),
        Route("/catalogos/publicar", catalogos_publicar, methods=["GET", "POST"]),
        Route("/catalogos/{nome:path}", catalogo, methods=["GET", "POST"]),
    ]


@dataclass(frozen=True)
class _Problem:
    code: str
    line: int
    message: str
    hint: str = ""


def _try_catalog(folder: Path, nome: str, text: str) -> list[str]:
    """Os problemas que o texto novo traria, conferidos numa copia dos catalogos. Vazio: pode salvar."""
    try:
        yaml.safe_load(text)
    except yaml.YAMLError as error:
        return [f"o YAML não se lê: {' '.join(str(error).split())}"]
    with tempfile.TemporaryDirectory() as tmp:
        copy = Path(tmp) / "catalogos"
        shutil.copytree(folder, copy)
        (copy / nome).write_text(text, encoding="utf-8")
        try:
            found = problems(load_catalog(copy))
        except AopkbError as error:
            return [sentence(error)]
        except (ValueError, TypeError, KeyError) as error:
            return [f"{type(error).__name__}: {error}"]
    return found
