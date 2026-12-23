"""Tests de SiteGenerator (L-8, G10: zensical.toml + index.md + build del sitio con Zensical)."""

import importlib.util
import subprocess
import tomllib

from datetime import UTC, datetime
from pathlib import Path

import pytest

from doc_organize.context import site_generator as site_generator_module
from doc_organize.context.reorganizer import Reorganizer
from doc_organize.context.site_generator import SiteGenerator, SiteResult
from doc_organize.core.exceptions import DocOrganizeError, InvalidPathError, SiteBuildError
from doc_organize.core.models import Context, Domain, DomainDocument, Project


def _make_project(tmp_path) -> Project:
    return Project(name="Demo", root_path=str(tmp_path), created_at=datetime.now(UTC).isoformat())


def _make_context(project: Project, domains: list[Domain]) -> Context:
    now = datetime.now(UTC).isoformat()
    return Context(project_name=project.name, domains=domains, created_at=now, updated_at=now)


def _document(stem: str, title: str, *, material_type: str | None = None, material_type_name: str | None = None) -> DomainDocument:
    return DomainDocument(
        source_path=f"/docs/{stem}.pdf",
        markdown_path=f"/out/{stem}.md",
        json_path=f"/out/{stem}.json",
        title=title,
        document_type="pdf",
        material_type=material_type,
        material_type_name=material_type_name,
        confidence=0.9,
    )


def _config(tmp_path) -> dict:
    return tomllib.loads((tmp_path / "zensical.toml").read_text(encoding="utf-8"))["project"]


def _fake_run(returncode: int = 0, stderr: str = "", calls: list | None = None):
    def run(*args, **kwargs):
        if calls is not None:
            calls.append((args, kwargs))
        return subprocess.CompletedProcess(args=args[0], returncode=returncode, stdout="", stderr=stderr)

    return run


@pytest.fixture
def zensical_installed(monkeypatch) -> list:
    """Simula `zensical` instalado sin ejecutarlo: devuelve las llamadas a `subprocess.run`."""
    calls: list = []
    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: ["zensical"]))
    monkeypatch.setattr(site_generator_module.subprocess, "run", _fake_run(calls=calls))
    return calls


# --- Configuración -------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_generate_writes_valid_toml_with_nav_grouped_by_domain(tmp_path):
    project = _make_project(tmp_path)
    context = _make_context(project, [Domain(slug="calidad", name="Calidad", documents=[_document("x", "Informe X")])])

    result = await SiteGenerator().generate(project, context, build=False)

    assert result == SiteResult(
        config_path=tmp_path / "zensical.toml", index_path=tmp_path / "organizado" / "index.md", site_dir=tmp_path / "site", site_built=False
    )
    config = _config(tmp_path)
    assert config["docs_dir"] == "organizado"
    assert config["site_dir"] == "site"
    assert config["nav"] == [{"Inicio": "index.md"}, {"Calidad": [{"Informe X": "calidad/pdf/x/x.md"}]}]


@pytest.mark.asyncio
async def test_generated_config_adds_no_javascript_plugins_nor_extensions(tmp_path):
    """L-8: sin JavaScript propio, `extra_javascript`, plugins ni extensiones Markdown distintas de las de Zensical."""
    project = _make_project(tmp_path)

    await SiteGenerator().generate(project, _make_context(project, []), build=False)

    config = _config(tmp_path)
    assert set(config) == {"site_name", "docs_dir", "site_dir", "nav", "theme"}
    # navigation.prune (1.7.1): solo la sección visible del nav en cada página; no añade JavaScript ni rutas.
    assert config["theme"] == {"language": "es", "font": False, "features": ["navigation.prune"]}


@pytest.mark.asyncio
async def test_generate_groups_nav_by_material_type_when_taxonomy_manifest_used(tmp_path):
    project = _make_project(tmp_path)
    documents = [_document("a", "Norma A", material_type="normativa"), _document("b", "Proc B", material_type="procedimiento")]
    context = _make_context(project, [Domain(slug="calidad", name="Calidad", documents=documents)])
    context.taxonomy_manifest_used = True

    await SiteGenerator().generate(project, context, build=False)

    assert _config(tmp_path)["nav"][1] == {
        "Calidad": [
            {"Normativa": [{"Norma A": "calidad/normativa/a/a.md"}]},
            {"Procedimiento": [{"Proc B": "calidad/procedimiento/b/b.md"}]},
        ]
    }


@pytest.mark.asyncio
async def test_generate_nav_prefers_material_type_name_over_slug_derived_label(tmp_path):
    project = _make_project(tmp_path)
    document = _document("a", "Norma A", material_type="normativa", material_type_name="Normativa Vigente")
    context = _make_context(project, [Domain(slug="calidad", name="Calidad", documents=[document])])
    context.taxonomy_manifest_used = True

    await SiteGenerator().generate(project, context, build=False)

    assert _config(tmp_path)["nav"][1] == {"Calidad": [{"Normativa Vigente": [{"Norma A": "calidad/normativa/a/a.md"}]}]}


@pytest.mark.asyncio
async def test_titles_from_documents_are_escaped_in_toml(tmp_path):
    """Los títulos salen de documentos no confiables: barras, saltos y controles no rompen el TOML, y las comillas y
    `&` llegan escapados para el HTML (Zensical inserta las etiquetas del `nav` sin escapar)."""
    project = _make_project(tmp_path)
    title = "Tit 'uno' \\ dos\n]] = { x = 1 }\t\x00\x1f\x7f é 😀 & co"
    context = _make_context(project, [Domain(slug="calidad", name="Cal 'x'\n[project]", documents=[_document("x", title)])])

    await SiteGenerator().generate(project, context, build=False)

    expected_title = "Tit &#x27;uno&#x27; \\ dos\n]] = { x = 1 }\t\x00\x1f\x7f é 😀 &amp; co"
    assert _config(tmp_path)["nav"][1] == {"Cal &#x27;x&#x27;\n[project]": [{expected_title: "calidad/pdf/x/x.md"}]}


@pytest.mark.asyncio
async def test_html_in_labels_never_reaches_zensical_as_tags(tmp_path):
    """El tema mete el título en `<title>` con `striptags`, que deshace `&lt;`: `<`/`>` pasan a `＜`/`＞`."""
    project = Project(name="P</title><b>x</b>", root_path=str(tmp_path), created_at="x")
    document = _document("x", "</title><script>alert(1)</script>")
    context = _make_context(project, [Domain(slug="calidad", name="<svg onload=alert(2)>", documents=[document])])

    await SiteGenerator().generate(project, context, build=False)

    raw = (tmp_path / "zensical.toml").read_text(encoding="utf-8") + (tmp_path / "organizado" / "index.md").read_text(encoding="utf-8")
    assert "<" not in raw
    assert _config(tmp_path)["nav"][1] == {"＜svg onload=alert(2)＞": [{"＜/title＞＜script＞alert(1)＜/script＞": "calidad/pdf/x/x.md"}]}


@pytest.mark.asyncio
async def test_generate_writes_index_md_listing_domains_with_html_escaped(tmp_path):
    project = _make_project(tmp_path)
    context = _make_context(project, [Domain(slug="calidad", name="Calidad <script>alert(1)</script> & co")])

    await SiteGenerator().generate(project, context, build=False)

    index_content = (tmp_path / "organizado" / "index.md").read_text(encoding="utf-8")
    assert "Calidad ＜script＞alert(1)＜/script＞ &amp; co" in index_content
    assert "<script>" not in index_content


@pytest.mark.asyncio
async def test_generate_handles_empty_context_without_crashing(tmp_path):
    project = _make_project(tmp_path)

    await SiteGenerator().generate(project, _make_context(project, []), build=False)

    assert _config(tmp_path)["nav"] == [{"Inicio": "index.md"}]


@pytest.mark.asyncio
async def test_generate_removes_legacy_mkdocs_config(tmp_path):
    """Un contexto de antes de 0.13.0 (con `mkdocs.yml`) pasa a Zensical al regenerarlo."""
    project = _make_project(tmp_path)
    (tmp_path / "mkdocs.yml").write_text("site_name: viejo\n", encoding="utf-8")

    await SiteGenerator().generate(project, _make_context(project, []), build=False)

    assert not (tmp_path / "mkdocs.yml").exists()
    assert (tmp_path / "zensical.toml").is_file()


# --- site_dir --------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_custom_site_dir_inside_project_is_written_relative(tmp_path, zensical_installed):
    project = _make_project(tmp_path)

    result = await SiteGenerator().generate(project, _make_context(project, []), site_dir=Path("publicado") / "web")

    assert result.site_dir == tmp_path / "publicado" / "web"
    assert result.site_built is True
    assert _config(tmp_path)["site_dir"] == "publicado/web"


@pytest.mark.asyncio
@pytest.mark.parametrize("site_dir", ["../fuera", ".", "organizado", "organizado/site", "Conversión", "domains/x", "duplicados", ".cache"])
async def test_invalid_site_dir_is_rejected_before_writing(tmp_path, site_dir):
    """Zensical vacía `site_dir` al construir: nunca la raíz, la carpeta reorganizada ni otra reservada."""
    project = _make_project(tmp_path)

    with pytest.raises(InvalidPathError):
        await SiteGenerator().generate(project, _make_context(project, []), site_dir=Path(site_dir), build=False)

    assert not (tmp_path / "zensical.toml").exists()


@pytest.mark.asyncio
async def test_absolute_site_dir_outside_project_is_rejected(tmp_path):
    project_root = tmp_path / "proyecto"
    project_root.mkdir()
    project = _make_project(project_root)

    with pytest.raises(InvalidPathError):
        await SiteGenerator().generate(project, _make_context(project, []), site_dir=tmp_path / "otro", build=False)


# --- Build -----------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_build_runs_zensical_on_the_generated_config(tmp_path, zensical_installed):
    project = _make_project(tmp_path)

    result = await SiteGenerator().generate(project, _make_context(project, []), timeout=30)

    assert result.site_built is True
    (args, kwargs) = zensical_installed[0]
    assert args[0] == ["zensical", "build", "-f", str(tmp_path / "zensical.toml")]
    assert kwargs["timeout"] == 30


@pytest.mark.asyncio
async def test_missing_zensical_raises_site_build_error_after_writing_config(tmp_path, monkeypatch):
    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: None))
    project = _make_project(tmp_path)

    with pytest.raises(SiteBuildError, match="zensical no está instalado"):
        await SiteGenerator().generate(project, _make_context(project, []))

    assert (tmp_path / "zensical.toml").is_file()
    assert not (tmp_path / "site").exists()


@pytest.mark.asyncio
async def test_failed_build_raises_site_build_error_with_output(tmp_path, monkeypatch):
    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: ["zensical"]))
    monkeypatch.setattr(site_generator_module.subprocess, "run", _fake_run(returncode=1, stderr="Error: boom"))
    project = _make_project(tmp_path)

    with pytest.raises(SiteBuildError, match="boom"):
        await SiteGenerator().generate(project, _make_context(project, []))


@pytest.mark.asyncio
async def test_build_timeout_raises_site_build_error(tmp_path, monkeypatch):
    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs["timeout"])

    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: ["zensical"]))
    monkeypatch.setattr(site_generator_module.subprocess, "run", timeout)
    project = _make_project(tmp_path)

    with pytest.raises(SiteBuildError, match="tiempo máximo"):
        await SiteGenerator().generate(project, _make_context(project, []), timeout=0.5)


def test_site_build_error_is_a_doc_organize_error():
    assert issubclass(SiteBuildError, DocOrganizeError)


def test_zensical_command_prefers_the_current_environment(monkeypatch):
    monkeypatch.setattr(site_generator_module.importlib.util, "find_spec", lambda name: object())

    command = SiteGenerator._zensical_command()

    assert command is not None
    assert command[1:] == ["-m", "zensical"]


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("zensical") is None, reason="Requiere el extra 'site' (zensical)")
async def test_real_build_produces_site_and_keeps_embedded_html_as_zensical_does(tmp_path):
    """Build real con Zensical. Documenta el comportamiento por defecto con Markdown no confiable: el HTML
    incrustado llega tal cual al sitio (ver `SiteGenerator` y docs/functional/context.md); quien sirve el sitio debe
    aislarlo. La configuración generada no añade ningún `<script>` propio."""
    project = _make_project(tmp_path)
    for name in ("informe.pdf", "informe.json"):
        (tmp_path / name).write_bytes(b"{}")
    (tmp_path / "informe.md").write_text("# Informe\n\n<script>alert('x')</script>\n", encoding="utf-8")
    document = DomainDocument(
        source_path=str(tmp_path / "informe.pdf"),
        markdown_path=str(tmp_path / "informe.md"),
        json_path=str(tmp_path / "informe.json"),
        title="</title><script>alert('titulo')</script>",
        document_type="pdf",
        confidence=0.9,
    )
    context = _make_context(project, [Domain(slug="calidad", name="Calidad", documents=[document])])
    await Reorganizer().reorganize(project, context)

    result = await SiteGenerator().generate(project, context, timeout=120)

    assert result.site_built is True
    page = (tmp_path / "site" / "calidad" / "pdf" / "informe" / "informe" / "index.html").read_text(encoding="utf-8")
    assert "<script>alert('x')</script>" in page  # HTML del propio Markdown: Zensical lo deja pasar
    index = (tmp_path / "site" / "index.html").read_text(encoding="utf-8")
    assert "<script>alert(" not in index  # el título (nav) no llega como HTML a ninguna página
    assert "<script>alert('titulo')" not in page


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("zensical") is None, reason="Requiere el extra 'site' (zensical)")
async def test_real_build_pages_carry_only_their_own_section_of_the_nav(tmp_path):
    """1.7.1: con `navigation.prune` una página no lleva en el `nav` los documentos de otros dominios (sin él, cada
    página llevaba el árbol entero y el sitio crecía con el cuadrado del número de documentos)."""
    project = _make_project(tmp_path)
    domains = []
    for slug in ("calidad", "obras"):
        documents = []
        for index in range(3):
            stem = f"{slug}{index}"
            for suffix in (".pdf", ".json"):
                (tmp_path / f"{stem}{suffix}").write_bytes(b"{}")
            (tmp_path / f"{stem}.md").write_text(f"# {stem}\n", encoding="utf-8")
            documents.append(
                DomainDocument(
                    source_path=str(tmp_path / f"{stem}.pdf"),
                    markdown_path=str(tmp_path / f"{stem}.md"),
                    json_path=str(tmp_path / f"{stem}.json"),
                    title=f"Titulo {stem}",
                    document_type="pdf",
                    confidence=0.9,
                )
            )
        domains.append(Domain(slug=slug, name=slug.title(), documents=documents))
    context = _make_context(project, domains)
    await Reorganizer().reorganize(project, context)

    await SiteGenerator().generate(project, context, timeout=120)

    page = next((tmp_path / "site" / "calidad").rglob("calidad0/index.html")).read_text(encoding="utf-8")
    assert "Titulo calidad1" in page  # su sección, abierta
    assert "Titulo obras1" not in page  # la de otro dominio, podada


# --- Límite del buscador de Zensical (1.4.0) -------------------------------------------------------------------------

_PAGE = "calidad/pdf/x/x.md"


def _words(count: int) -> str:
    return " ".join(f"w{index}" for index in range(count))


def _site_with_page(tmp_path, content: str | bytes) -> tuple[Project, Context, Path]:
    project = _make_project(tmp_path)
    context = _make_context(project, [Domain(slug="calidad", name="Calidad", documents=[_document("x", "Informe X")])])
    page = tmp_path / "organizado" / "calidad" / "pdf" / "x" / "x.md"
    page.parent.mkdir(parents=True)
    if isinstance(content, bytes):
        page.write_bytes(content)
    else:
        page.write_text(content, encoding="utf-8", newline="")
    return project, context, page


@pytest.fixture
def small_search_limit(monkeypatch):
    """Con 3 entradas (índice + página, con margen) el máximo baja a 2**(16 - 2) = 16 384 posiciones (umbral 14 745)."""
    monkeypatch.setattr(site_generator_module, "_SEARCH_POSITION_BITS", 16)


@pytest.mark.asyncio
async def test_page_with_an_oversized_section_is_excluded_from_search(tmp_path, small_search_limit):
    body = _words(20_000) + "\n"
    project, context, page = _site_with_page(tmp_path, body)

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == (_PAGE,)
    assert page.read_text(encoding="utf-8") == "---\nsearch:\n  exclude: true\n---\n\n" + body


@pytest.mark.asyncio
async def test_long_page_split_by_headings_stays_in_search(tmp_path, small_search_limit):
    body = "\n\n".join(f"## Parte {index}\n\n{_words(5_000)}" for index in range(4))
    project, context, page = _site_with_page(tmp_path, body)

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == ()
    assert page.read_text(encoding="utf-8") == body


@pytest.mark.asyncio
async def test_exclusion_keeps_the_existing_front_matter(tmp_path, small_search_limit):
    project, context, page = _site_with_page(tmp_path, "---\ntitle: Informe\ntags: [a]\n---\n\n" + _words(20_000))

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == (_PAGE,)
    assert page.read_text(encoding="utf-8").startswith("---\nsearch:\n  exclude: true\ntitle: Informe\ntags: [a]\n---\n\n")


@pytest.mark.asyncio
async def test_generating_twice_does_not_duplicate_the_exclusion(tmp_path, small_search_limit):
    project, context, page = _site_with_page(tmp_path, _words(20_000))
    await SiteGenerator().generate(project, context, build=False)
    first = page.read_text(encoding="utf-8")

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == (_PAGE,)
    assert page.read_text(encoding="utf-8") == first


@pytest.mark.asyncio
async def test_a_search_key_of_its_own_is_left_untouched(tmp_path, small_search_limit):
    content = "---\nsearch:\n  boost: 2\n---\n\n" + _words(20_000)
    project, context, page = _site_with_page(tmp_path, content)

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == ()
    assert page.read_text(encoding="utf-8") == content


@pytest.mark.asyncio
async def test_a_leading_thematic_break_is_not_taken_for_front_matter(tmp_path, small_search_limit):
    body = "---\n\n" + _words(20_000) + "\n\n---\n"
    project, context, page = _site_with_page(tmp_path, body)

    await SiteGenerator().generate(project, context, build=False)

    assert page.read_text(encoding="utf-8") == "---\nsearch:\n  exclude: true\n---\n\n" + body


@pytest.mark.asyncio
async def test_exclusion_keeps_crlf_line_endings_and_bom(tmp_path, small_search_limit):
    project, context, page = _site_with_page(tmp_path, ("﻿# Informe\r\n\r\n" + _words(20_000) + "\r\n").encode())

    await SiteGenerator().generate(project, context, build=False)

    raw = page.read_bytes()
    assert raw.startswith("﻿---\r\nsearch:\r\n  exclude: true\r\n---\r\n\r\n# Informe\r\n".encode())
    assert b"\r\r\n" not in raw


@pytest.mark.asyncio
async def test_page_that_is_not_utf8_is_not_rewritten(tmp_path, small_search_limit):
    content = _words(20_000).encode() + b"\xff"
    project, context, page = _site_with_page(tmp_path, content)

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == ()
    assert page.read_bytes() == content


@pytest.mark.asyncio
async def test_a_big_section_fits_in_a_small_site(tmp_path):
    """El máximo depende del tamaño del sitio: con pocas entradas, 70 000 palabras en una sección caben."""
    project, context, page = _site_with_page(tmp_path, _words(70_000))

    result = await SiteGenerator().generate(project, context, build=False)

    assert result.search_excluded == ()
    assert page.read_text(encoding="utf-8") == _words(70_000)


def test_search_profile_counts_entries_and_largest_section_like_zensical():
    count = site_generator_module._search_profile
    assert count("# Título\n\ntexto\n\n## A\n\nuno dos\n") == (2, 2)  # el `#` inicial se funde con la página
    assert count("## A\n\nx\n\n## B\n\ny\n") == (3, 1)
    assert count("Título\n======\n\nuno\n\nOtro\n----\n\ndos tres\n") == (2, 2)  # setext
    assert count("```\n## no es título\n## tampoco\n```\n") == (1, 6)  # en un bloque de código no hay títulos
    assert count("| a | b |\n|---|---|\n| c | d |\n") == (1, 4)  # una fila de tabla no es un título setext
    assert count("![Image](img/a%20b.png)\n\n[enlace](http://x/y) final.\n") == (1, 2)
    assert count("---\ntitle: X\n---\n\nuno\n") == (1, 1)  # la cabecera no cuenta


# --- Errores del build -----------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_failed_build_error_leads_with_the_last_line_of_zensical_output(tmp_path, monkeypatch):
    cause = "RuntimeError: Search field 'text' at 'x/' exceeds the search index limit"
    stderr = "Build started\nTraceback (most recent call last):\n" + "  File x\n" * 500 + cause + "\n"
    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: ["zensical"]))
    monkeypatch.setattr(site_generator_module.subprocess, "run", _fake_run(returncode=1, stderr=stderr))
    project = _make_project(tmp_path)

    with pytest.raises(SiteBuildError) as raised:
        await SiteGenerator().generate(project, _make_context(project, []))

    assert raised.value.cause == cause
    assert str(raised.value) == f"'zensical build' falló para 'Demo' (código 1): {cause}"
    assert raised.value.output_tail is not None
    assert raised.value.output_tail.endswith(cause)
    assert len(raised.value.output_tail) <= 2000


@pytest.mark.asyncio
async def test_missing_zensical_and_timeout_errors_carry_a_cause(tmp_path, monkeypatch):
    project = _make_project(tmp_path)
    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: None))
    with pytest.raises(SiteBuildError) as missing:
        await SiteGenerator().generate(project, _make_context(project, []))
    assert missing.value.cause == "zensical no está instalado (extra 'doc_organize[site]')"
    assert missing.value.output_tail is None

    def timeout(*args, **kwargs):
        raise subprocess.TimeoutExpired(cmd=args[0], timeout=kwargs["timeout"])

    monkeypatch.setattr(SiteGenerator, "_zensical_command", staticmethod(lambda: ["zensical"]))
    monkeypatch.setattr(site_generator_module.subprocess, "run", timeout)
    with pytest.raises(SiteBuildError) as timed_out:
        await SiteGenerator().generate(project, _make_context(project, []), timeout=0.5)
    assert timed_out.value.cause == "'zensical build' superó el tiempo máximo (0.5 s)"


@pytest.mark.slow
@pytest.mark.asyncio
@pytest.mark.skipif(importlib.util.find_spec("zensical") is None, reason="Requiere el extra 'site' (zensical)")
async def test_real_build_succeeds_when_a_section_exceeds_the_search_index_limit(tmp_path):
    """Reproduce el fallo de 1.3.0: con más de 8 192 entradas en el índice, una sección de 70 000 palabras supera el
    máximo de 65 536 posiciones y `zensical build` falla entero. `generate` saca esa página del buscador."""
    project = _make_project(tmp_path)
    documents = []
    for stem, body in (("tabla", _words(70_000)), ("manual", "\n\n".join(f"## Apartado {i}\n\nTexto {i}" for i in range(9_000)))):
        for suffix in (".pdf", ".json"):
            (tmp_path / f"{stem}{suffix}").write_bytes(b"{}")
        (tmp_path / f"{stem}.md").write_text(body, encoding="utf-8")
        documents.append(
            DomainDocument(
                source_path=str(tmp_path / f"{stem}.pdf"),
                markdown_path=str(tmp_path / f"{stem}.md"),
                json_path=str(tmp_path / f"{stem}.json"),
                title=stem,
                document_type="pdf",
                confidence=0.9,
            )
        )
    context = _make_context(project, [Domain(slug="calidad", name="Calidad", documents=documents)])
    await Reorganizer().reorganize(project, context)

    result = await SiteGenerator().generate(project, context, timeout=300)

    assert result.site_built is True
    assert result.search_excluded == ("calidad/pdf/tabla/tabla.md",)
    assert (tmp_path / "site" / "calidad" / "pdf" / "tabla" / "tabla" / "index.html").is_file()

    # Sin la exclusión, el mismo sitio no se construye (si una versión de zensical quita el límite, esto lo avisa).
    page = tmp_path / "organizado" / "calidad" / "pdf" / "tabla" / "tabla.md"
    page.write_text(_words(70_000), encoding="utf-8")
    with pytest.raises(SiteBuildError) as raised:
        await SiteGenerator().build_site(project, timeout=300)
    assert raised.value.cause is not None
    assert "search index limit" in raised.value.cause


# --- Borrado ---------------------------------------------------------------------------------------------------------


@pytest.mark.asyncio
async def test_delete_site_removes_config_legacy_config_site_and_cache(tmp_path):
    project = _make_project(tmp_path)
    generator = SiteGenerator()
    await generator.generate(project, _make_context(project, []), build=False)
    (tmp_path / "mkdocs.yml").write_text("site_name: viejo\n", encoding="utf-8")
    for directory in ("site", ".cache"):
        (tmp_path / directory).mkdir()
        (tmp_path / directory / "x").write_text("x", encoding="utf-8")

    await generator.delete_site(project)

    for name in ("zensical.toml", "mkdocs.yml", "site", ".cache"):
        assert not (tmp_path / name).exists()
    assert (tmp_path / "organizado" / "index.md").exists()  # la carpeta reorganizada no es suya


@pytest.mark.asyncio
async def test_delete_site_is_idempotent_when_nothing_to_delete(tmp_path):
    await SiteGenerator().delete_site(_make_project(tmp_path))  # no debe lanzar


@pytest.mark.asyncio
async def test_delete_site_with_custom_site_dir(tmp_path):
    project = _make_project(tmp_path)
    (tmp_path / "publicado").mkdir()
    (tmp_path / "publicado" / "index.html").write_text("x", encoding="utf-8")

    await SiteGenerator().delete_site(project, site_dir=Path("publicado"))

    assert not (tmp_path / "publicado").exists()


# --- Retirados en 1.0.0 (alias de antes de 0.13.0) -------------------------------------------------------------------


def test_mkdocs_generator_no_longer_exists():
    import doc_organize
    import doc_organize.context

    assert "MkDocsGenerator" not in doc_organize.__all__
    assert not hasattr(doc_organize.context, "MkDocsGenerator")
    with pytest.raises(ImportError):
        import doc_organize.context.mkdocs_generator


def test_legacy_context_json_mkdocs_keys_are_still_read_but_properties_are_gone():
    legacy = Context.model_validate({"project_name": "x", "created_at": "a", "updated_at": "b", "mkdocs_generated": True, "mkdocs_site_built": True})

    assert (legacy.site_generated, legacy.site_built) == (True, True)
    assert "mkdocs_generated" not in legacy.model_dump()
    assert not hasattr(legacy, "mkdocs_generated")
    assert not hasattr(legacy, "mkdocs_site_built")


@pytest.mark.asyncio
async def test_generate_rejects_a_linked_output_folder_before_writing(tmp_path):
    secret = tmp_path / "fuera"
    secret.mkdir()
    (tmp_path / "proyecto").mkdir()
    try:
        (tmp_path / "proyecto" / "organizado").symlink_to(secret, target_is_directory=True)
    except OSError:
        import _winapi  # Windows sin privilegio de symlink: una unión

        _winapi.CreateJunction(str(secret), str(tmp_path / "proyecto" / "organizado"))
    project = _make_project(tmp_path / "proyecto")

    with pytest.raises(InvalidPathError):
        await SiteGenerator().generate(project, _make_context(project, []), build=False)

    assert list(secret.iterdir()) == []
    assert not (tmp_path / "proyecto" / "zensical.toml").exists()


# --- 3.5.3: una página que no se puede redactar no se publica -----------------------------------------------------------


@pytest.mark.parametrize("failure", ["write", "read"])
def test_a_page_that_cannot_be_redacted_stops_the_site(tmp_path, monkeypatch, failure) -> None:
    from doc_organize.context import site_generator as module

    (tmp_path / "a.md").write_text("password: Sup3rS3creta!2026\n", encoding="utf-8")

    def _fails(*_args: object, **_kwargs: object) -> None:
        raise PermissionError(13, "Acceso denegado")

    if failure == "write":
        monkeypatch.setattr(module, "write_text_atomic", _fails)
    else:
        monkeypatch.setattr(Path, "read_bytes", _fails)

    with pytest.raises(SiteBuildError, match=r"a\.md") as error:
        module._redact_pages(tmp_path, ["a.md"])

    assert "Sup3rS3creta" not in str(error.value)
