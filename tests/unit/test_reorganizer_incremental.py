"""Copia incremental y cancelable de `Reorganizer.reorganize` (4.1.0).

La referencia es siempre la copia completa: con los mismos orígenes, los dos árboles tienen que ser iguales byte a byte.
"""

import os
import random
import shutil

from pathlib import Path

import pytest

from doc_organize.context import reorganizer as module
from doc_organize.context.reorganizer import Reorganizer
from doc_organize.context.site_generator import SiteGenerator
from doc_organize.core.exceptions import IncompleteConversionArtifactsError, InvalidPathError, OperationCancelledError
from doc_organize.core.models import Context, Domain, DomainDocument, Project
from doc_organize.core.progress import CancelToken

pytestmark = pytest.mark.asyncio


def _project(root: Path) -> Project:
    return Project(name="Demo", root_path=str(root), created_at="2026-01-01T00:00:00+00:00")


def _context(domains: dict[str, list[DomainDocument]], folder: str = "organizado") -> Context:
    return Context(
        project_name="Demo",
        created_at="2026-01-01",
        updated_at="2026-01-01",
        output_folder_name=folder,
        domains=[Domain(slug=slug, name=slug, documents=[doc.model_copy() for doc in docs]) for slug, docs in domains.items()],
    )


def _doc(root: Path, name: str, *, text: str = "texto", images: tuple[str, ...] = (), suffix: str = ".pdf") -> DomainDocument:
    source, base = root / "origen" / f"{name}{suffix}", root / "Conversión" / name
    source.parent.mkdir(parents=True, exist_ok=True)
    base.parent.mkdir(parents=True, exist_ok=True)
    source.write_bytes(f"original {name} {text}".encode())
    markdown, json_path = base.with_name(f"{base.name}.md"), base.with_name(f"{base.name}.json")
    markdown.write_text(f"# {name}\n\n{text}\n", encoding="utf-8")
    json_path.write_text('{"chunks": []}', encoding="utf-8")
    images_dir = base.parent / "img" / base.name
    if images_dir.exists():
        shutil.rmtree(images_dir)
    for image in images:
        (images_dir / image).parent.mkdir(parents=True, exist_ok=True)
        (images_dir / image).write_bytes(image.encode())
    return DomainDocument(
        source_path=str(source),
        markdown_path=str(markdown),
        json_path=str(json_path),
        images_dir=str(images_dir) if images else None,
        title=name,
        document_type=suffix[1:],
        confidence=1.0,
    )


def _tree(folder: Path) -> dict[str, bytes]:
    return {path.relative_to(folder).as_posix(): path.read_bytes() for path in sorted(folder.rglob("*")) if path.is_file()}


def _dirs(folder: Path) -> set[str]:
    return {path.relative_to(folder).as_posix() for path in folder.rglob("*") if path.is_dir()}


@pytest.fixture
def copied(monkeypatch) -> list[str]:
    """Los originales que se copian de verdad, en orden."""
    names: list[str] = []
    real = module._copy_artifacts

    def spy(document, artifacts, target_dir):
        names.append(Path(document.source_path).name)
        real(document, artifacts, target_dir)

    monkeypatch.setattr(module, "_copy_artifacts", spy)
    return names


async def test_first_incremental_copy_equals_the_full_one(tmp_path, copied):
    docs = {"uno": [_doc(tmp_path, "a", images=("x.png", "sub/y.png")), _doc(tmp_path, "b")]}
    full = await Reorganizer().reorganize(_project(tmp_path), _context(docs, "completa"))
    partial = await Reorganizer().reorganize(_project(tmp_path), _context(docs, "parcial"), incremental=True)
    assert _tree(partial) == _tree(full)
    assert _dirs(partial) == _dirs(full)


async def test_unchanged_documents_are_not_copied_and_count_as_progress(tmp_path, copied):
    docs = {"uno": [_doc(tmp_path, "a", images=("x.png",)), _doc(tmp_path, "b")]}
    project, seen = _project(tmp_path), []

    async def progress(index, total, path):
        seen.append((index, total, Path(path).name))

    await Reorganizer().reorganize(project, _context(docs))
    copied.clear()
    context = _context(docs)
    await Reorganizer().reorganize(project, context, progress, incremental=True)
    assert copied == []
    assert seen == [(1, 2, "a.pdf"), (2, 2, "b.pdf")]
    assert context.domains[0].documents[0].organized_path == "uno/pdf/a/a.md"


async def test_default_still_copies_everything(tmp_path, copied):
    docs = {"uno": [_doc(tmp_path, "a"), _doc(tmp_path, "b")]}
    await Reorganizer().reorganize(_project(tmp_path), _context(docs))
    copied.clear()
    await Reorganizer().reorganize(_project(tmp_path), _context(docs))
    assert copied == ["a.pdf", "b.pdf"]


@pytest.mark.parametrize("change", ["original", "markdown", "json", "imagen", "imagen_nueva", "imagen_borrada", "sobra", "falta", "fecha"])
async def test_any_difference_copies_the_whole_document_again(tmp_path, copied, change):
    docs = {"uno": [_doc(tmp_path, "a", images=("x.png", "y.png")), _doc(tmp_path, "b")]}
    output = await Reorganizer().reorganize(_project(tmp_path), _context(docs))
    document, target = docs["uno"][0], output / "uno" / "pdf" / "a"
    images = Path(document.images_dir)
    match change:
        case "original":
            Path(document.source_path).write_bytes(b"otro contenido")
        case "markdown":
            Path(document.markdown_path).write_text("# cambiado", encoding="utf-8")
        case "json":
            Path(document.json_path).write_text("{}", encoding="utf-8")
        case "imagen":
            (images / "x.png").write_bytes(b"otra imagen")
        case "imagen_nueva":
            (images / "z.png").write_bytes(b"nueva")
        case "imagen_borrada":
            (images / "y.png").unlink()
        case "sobra":
            (target / "ajeno.txt").write_text("x", encoding="utf-8")
        case "falta":
            (target / "a.json").unlink()
        case "fecha":  # mismo tamaño, otra fecha
            os.utime(target / "a.md", ns=(1, 1_000_000_000))
    copied.clear()
    await Reorganizer().reorganize(_project(tmp_path), _context(docs), incremental=True)
    assert copied == ["a.pdf"]
    full = await Reorganizer().reorganize(_project(tmp_path), _context(docs, "completa"))
    assert _tree(output) == _tree(full)


async def test_a_page_rewritten_by_the_site_is_copied_again(tmp_path, copied):
    """El sitio redacta dentro de la carpeta reorganizada: esa página ya no es la de `Conversión/`."""
    project = _project(tmp_path)
    docs = {"uno": [_doc(tmp_path, "secreto", text="password = Xk29fjQpz81LmNb"), _doc(tmp_path, "normal")]}
    context = _context(docs)
    output = await Reorganizer().reorganize(project, context)
    result = await SiteGenerator().generate(project, context, build=False)
    assert result.credentials_redacted == ("uno/pdf/secreto/secreto.md",)
    copied.clear()

    context = _context(docs)
    await Reorganizer().reorganize(project, context, incremental=True)
    assert copied == ["secreto.pdf"]
    assert (output / "uno/pdf/secreto/secreto.md").read_bytes() == Path(docs["uno"][0].markdown_path).read_bytes()

    again = await SiteGenerator().generate(project, context, build=False)
    assert again.credentials_redacted == result.credentials_redacted
    assert "Xk29fjQpz81LmNb" not in (output / "uno/pdf/secreto/secreto.md").read_text(encoding="utf-8")


async def test_what_is_no_longer_in_the_context_is_removed(tmp_path):
    project = _project(tmp_path)
    a, b, c = (_doc(tmp_path, name) for name in "abc")
    output = await Reorganizer().reorganize(project, _context({"uno": [a, b], "dos": [c]}))
    (output / "uno" / "suelto.txt").write_text("x", encoding="utf-8")
    (output / "index.md").write_text("del sitio", encoding="utf-8")
    await Reorganizer().reorganize(project, _context({"uno": [a], "vacio": []}), incremental=True)
    assert set(_tree(output)) == {"index.md", "uno/pdf/a/a.pdf", "uno/pdf/a/a.md", "uno/pdf/a/a.json"}
    assert _dirs(output) == {"uno", "uno/pdf", "uno/pdf/a"}


async def test_a_name_collision_moves_both_documents(tmp_path):
    project = _project(tmp_path)
    first, second = _doc(tmp_path, "x/Acta"), _doc(tmp_path, "y/acta")
    output = await Reorganizer().reorganize(project, _context({"uno": [first]}))
    await Reorganizer().reorganize(project, _context({"uno": [first, second]}), incremental=True)
    full = await Reorganizer().reorganize(project, _context({"uno": [first, second]}, "completa"))
    assert _tree(output) == _tree(full)
    await Reorganizer().reorganize(project, _context({"uno": [first]}), incremental=True)
    assert set(_tree(output)) == {"uno/pdf/Acta/Acta.pdf", "uno/pdf/Acta/Acta.md", "uno/pdf/Acta/Acta.json"}


async def test_a_folder_that_only_changes_its_case_is_not_lost(tmp_path):
    """En Windows y SMB `Calidad` y `calidad` son la misma carpeta: lo que sobra no puede ser lo que se acaba de copiar."""
    project = _project(tmp_path)
    document = _doc(tmp_path, "a")
    output = await Reorganizer().reorganize(project, _context({"Calidad": [document]}))
    await Reorganizer().reorganize(project, _context({"calidad": [document]}), incremental=True)
    assert set(_tree(output)) == {"calidad/pdf/a/a.pdf", "calidad/pdf/a/a.md", "calidad/pdf/a/a.json"}


@pytest.mark.parametrize("seed", range(6))
async def test_random_changes_give_the_same_tree_as_a_full_copy(tmp_path, seed):
    rng, project = random.Random(seed), _project(tmp_path)
    names = [f"{folder}/{stem}" for folder in ("p", "q") for stem in ("acta", "Acta-2", "informe", "plan")]
    state: dict[str, tuple[str, DomainDocument]] = {}
    for step in range(12):
        for name in rng.sample(names, rng.randint(1, 3)):
            action = rng.choice(["alta", "alta", "baja", "mover"])
            if action == "baja":
                state.pop(name, None)
            elif action == "mover" and name in state:
                state[name] = (rng.choice(["uno", "dos", "tres"]), state[name][1])
            else:
                images = tuple(rng.sample(["a.png", "b.png", "sub/c.png"], rng.randint(0, 3)))
                text = rng.choice(["corto", "password = Xk29fjQpz81LmNb", f"paso {step}"])
                state[name] = (rng.choice(["uno", "dos", "tres"]), _doc(tmp_path, name, text=text, images=images))
        docs: dict[str, list[DomainDocument]] = {}
        for domain, document in state.values():
            docs.setdefault(domain, []).append(document)
        context = _context(docs, "parcial")
        partial = await Reorganizer().reorganize(project, context, incremental=True)
        full = await Reorganizer().reorganize(project, _context(docs, "completa"))
        extra = {"index.md", "llms.txt"}
        assert {k: v for k, v in _tree(partial).items() if k not in extra} == _tree(full), f"paso {step}"
        assert _dirs(partial) == _dirs(full), f"paso {step}"
        if rng.random() < 0.5:
            options = {"offline": rng.random() < 0.5, "llms_txt": rng.random() < 0.5, "redact_credentials": rng.random() < 0.7}
            await SiteGenerator().generate(project, context, build=False, **options)


@pytest.mark.parametrize("stop_after", [0, 1, 2, 3])
async def test_cancelling_leaves_whole_documents_and_the_next_run_finishes(tmp_path, copied, stop_after):
    project = _project(tmp_path)
    old = {"uno": [_doc(tmp_path, name, text="viejo") for name in "abc"], "dos": [_doc(tmp_path, "d")]}
    output = await Reorganizer().reorganize(project, _context(old))
    before = _tree(output)
    new = {"uno": [_doc(tmp_path, name, text="texto nuevo") for name in "abc"]}
    token, done = CancelToken(), 0
    if stop_after == 0:
        token.cancel()

    async def progress(index, total, path):
        nonlocal done
        done = index
        if index == stop_after:
            token.cancel()

    with pytest.raises(OperationCancelledError):
        await Reorganizer().reorganize(project, _context(new), progress, incremental=True, cancel_token=token)
    assert done == stop_after
    full = _tree(await Reorganizer().reorganize(project, _context(new, "completa")))
    after = _tree(output)
    for position, name in enumerate("abc"):
        expected = full if position < stop_after else before
        assert {k: v for k, v in after.items() if k.startswith(f"uno/pdf/{name}/")} == {
            k: v for k, v in expected.items() if k.startswith(f"uno/pdf/{name}/")
        }
    assert "dos/pdf/d/d.md" in after  # lo que sobra no se borra al cancelar
    assert not [path for path in output.iterdir() if path.name.startswith(".")]

    copied.clear()
    await Reorganizer().reorganize(project, _context(new), incremental=True)
    assert copied == [f"{name}.pdf" for name in "abc"[stop_after:]]
    assert _tree(output) == full


async def test_full_copy_can_be_cancelled_before_touching_anything(tmp_path):
    project, document = _project(tmp_path), _doc(tmp_path, "a")
    output = await Reorganizer().reorganize(project, _context({"uno": [document]}))
    before, token = _tree(output), CancelToken()
    token.cancel()
    with pytest.raises(OperationCancelledError):
        await Reorganizer().reorganize(project, _context({"dos": [document]}), cancel_token=token)
    assert _tree(output) == before


async def test_full_copy_can_be_cancelled_between_documents(tmp_path):
    token = CancelToken()

    async def progress(index, total, path):
        token.cancel()

    docs = {"uno": [_doc(tmp_path, "a"), _doc(tmp_path, "b")]}
    with pytest.raises(OperationCancelledError):
        await Reorganizer().reorganize(_project(tmp_path), _context(docs), progress, cancel_token=token)
    assert {name.split("/")[2] for name in _tree(tmp_path / "organizado")} == {"a"}


async def test_missing_artifact_stops_before_touching_anything(tmp_path):
    project, a, b = _project(tmp_path), _doc(tmp_path, "a"), _doc(tmp_path, "b")
    output = await Reorganizer().reorganize(project, _context({"uno": [a, b]}))
    before = _tree(output)
    Path(b.json_path).unlink()
    with pytest.raises(IncompleteConversionArtifactsError):
        await Reorganizer().reorganize(project, _context({"dos": [a, b]}), incremental=True)
    assert _tree(output) == before


async def test_a_document_that_fails_does_not_keep_its_old_copy(tmp_path, monkeypatch):
    project = _project(tmp_path)
    docs = {"uno": [_doc(tmp_path, "a"), _doc(tmp_path, "b")]}
    output = await Reorganizer().reorganize(project, _context(docs))
    docs = {"uno": [_doc(tmp_path, "a", text="nuevo"), _doc(tmp_path, "b", text="nuevo")]}
    real = module.copy_file_nofollow

    def fail(source, target, **kwargs):
        if Path(source).name == "a.json":
            raise PermissionError("denegado")
        real(source, target, **kwargs)

    monkeypatch.setattr(module, "copy_file_nofollow", fail)
    errors, context = [], _context(docs)

    async def failed(index, total, path, error):
        errors.append((index, total, Path(path).name, error))

    await Reorganizer().reorganize(project, context, incremental=True, on_document_failed=failed)
    assert errors == [(1, 2, "a.pdf", "denegado")]
    assert context.reorganize_failed_documents == [docs["uno"][0].source_path]
    assert {name.split("/")[2] for name in _tree(output)} == {"b"}
    monkeypatch.undo()
    await Reorganizer().reorganize(project, context, incremental=True)
    assert context.reorganize_failed_documents == []
    assert {name.split("/")[2] for name in _tree(output)} == {"a", "b"}


@pytest.mark.parametrize("which", ["apartar", "colocar"])
async def test_rename_failure_only_affects_that_document(tmp_path, monkeypatch, which):
    project = _project(tmp_path)
    docs = {"uno": [_doc(tmp_path, "a"), _doc(tmp_path, "b")]}
    output = await Reorganizer().reorganize(project, _context(docs))
    docs = {"uno": [_doc(tmp_path, "a", text="nuevo"), _doc(tmp_path, "b", text="nuevo")]}
    target, real = output / "uno" / "pdf" / "a", os.rename

    def rename(source, destination):
        if (Path(source) if which == "apartar" else Path(destination)) == target:
            raise PermissionError("en uso")
        real(source, destination)

    monkeypatch.setattr(module, "_RENAME_RETRY_DELAYS", ())
    monkeypatch.setattr(module.os, "rename", rename)
    context = _context(docs)
    await Reorganizer().reorganize(project, context, incremental=True)
    assert context.reorganize_failed_documents == [docs["uno"][0].source_path]
    assert {name.split("/")[2] for name in _tree(output)} == {"b"}
    assert not [path for path in output.iterdir() if path.name.startswith(".")]


async def test_a_brief_lock_is_retried(tmp_path, monkeypatch):
    project, real, calls = _project(tmp_path), os.rename, []

    def rename(source, destination):
        calls.append(destination)
        if len(calls) == 1:
            raise PermissionError("antivirus")
        real(source, destination)

    monkeypatch.setattr(module, "_RENAME_RETRY_DELAYS", (0,))
    monkeypatch.setattr(module.os, "rename", rename)
    context = _context({"uno": [_doc(tmp_path, "a")]})
    output = await Reorganizer().reorganize(project, context, incremental=True)
    assert context.reorganize_failed_documents == []
    assert "uno/pdf/a/a.md" in _tree(output)


async def test_leftovers_of_an_interrupted_run_are_removed(tmp_path):
    project, docs = _project(tmp_path), {"uno": [_doc(tmp_path, "a")]}
    output = await Reorganizer().reorganize(project, _context(docs))
    (output / ".tmp-cortada" / "1").mkdir(parents=True)
    (output / ".tmp-cortada" / "1" / "a.pdf").write_bytes(b"a medias")
    await Reorganizer().reorganize(project, _context(docs), incremental=True)
    assert _dirs(output) == {"uno", "uno/pdf", "uno/pdf/a"}


def _link(link: Path, target: Path) -> None:
    try:
        os.symlink(target, link, target_is_directory=target.is_dir())
    except OSError:
        pytest.skip("crear enlaces simbólicos exige privilegios en Windows")


@pytest.mark.parametrize("level", ["uno", "uno/pdf", "uno/pdf/a", "uno/pdf/a/a.md", "sobra"])
async def test_links_in_the_output_are_replaced_without_touching_their_target(tmp_path, level):
    project, docs = _project(tmp_path), {"uno": [_doc(tmp_path, "a")]}
    output = await Reorganizer().reorganize(project, _context(docs))
    outside, place = tmp_path / "fuera", output / level
    shutil.copytree(output, outside)
    target = outside / level if level != "sobra" else outside
    if place.is_dir():
        shutil.rmtree(place)
    elif place.exists():
        place.unlink()
    _link(place, target)
    before = _tree(outside)
    context = _context(docs)
    await Reorganizer().reorganize(project, context, incremental=True)
    assert context.reorganize_failed_documents == []
    assert _tree(outside) == before
    assert not [path for path in output.rglob("*") if path.is_symlink()]
    assert set(_tree(output)) == {"uno/pdf/a/a.pdf", "uno/pdf/a/a.md", "uno/pdf/a/a.json"}


async def test_a_linked_original_fails_even_if_its_copy_matches(tmp_path):
    project, document = _project(tmp_path), _doc(tmp_path, "a")
    output = await Reorganizer().reorganize(project, _context({"uno": [document]}))
    source, moved = Path(document.source_path), tmp_path / "secreto.pdf"
    source.rename(moved)
    _link(source, moved)
    context = _context({"uno": [document]})
    await Reorganizer().reorganize(project, context, incremental=True)
    assert context.reorganize_failed_documents == [str(source)]
    assert _tree(output) == {}


async def test_a_linked_folder_of_the_originals_fails_even_if_the_copies_match(tmp_path):
    project, docs = _project(tmp_path), [_doc(tmp_path, "p/a"), _doc(tmp_path, "q/b")]
    output = await Reorganizer().reorganize(project, _context({"uno": docs}))
    folder, moved = tmp_path / "origen" / "p", tmp_path / "fuera"
    folder.rename(moved)
    _link(folder, moved)
    context = _context({"uno": docs})
    await Reorganizer().reorganize(project, context, incremental=True)
    assert context.reorganize_failed_documents == [docs[0].source_path]
    assert {name.split("/")[2] for name in _tree(output)} == {"b"}


async def test_linked_output_folder_is_rejected(tmp_path):
    outside = tmp_path / "fuera"
    outside.mkdir()
    _link(tmp_path / "organizado", outside)
    with pytest.raises(InvalidPathError):
        await Reorganizer().reorganize(_project(tmp_path), _context({"uno": [_doc(tmp_path, "a")]}), incremental=True)
    assert _tree(outside) == {}


async def test_an_original_that_is_markdown_is_conserved_too(tmp_path, copied):
    """El original y el `.md` convertido se llaman igual y comparten destino: queda el convertido, como en la completa."""
    docs = {"uno": [_doc(tmp_path, "nota", suffix=".md")]}
    project = _project(tmp_path)
    output = await Reorganizer().reorganize(project, _context(docs))
    before = _tree(output)
    copied.clear()
    await Reorganizer().reorganize(project, _context(docs), incremental=True)
    assert copied == []
    assert _tree(output) == before


_SECOND = 1_000_000_000


def _set_dates(root: Path, date) -> None:
    for path in root.rglob("*"):
        if path.is_file():
            ns = date(path.stat().st_mtime_ns)
            os.utime(path, ns=(ns, ns))


async def _copied_with_whole_seconds(root: Path) -> tuple[Project, dict[str, list[DomainDocument]], Path]:
    """Una copia en un destino que trunca las fechas al segundo, como una carpeta de Windows montada en Docker Desktop."""
    docs = {"uno": [_doc(root, "a", images=("x.png",)), _doc(root, "b")]}
    for folder in ("origen", "Conversión"):
        _set_dates(root / folder, lambda ns: ns // _SECOND * _SECOND + 987_654_300)
    output = await Reorganizer().reorganize(_project(root), _context(docs))
    _set_dates(output, lambda ns: ns // _SECOND * _SECOND)
    return _project(root), docs, output


async def test_dates_truncated_to_the_second_still_match(tmp_path, copied):
    project, docs, output = await _copied_with_whole_seconds(tmp_path)
    before = _tree(output)
    copied.clear()
    await Reorganizer().reorganize(project, _context(docs), incremental=True)
    assert copied == []
    assert _tree(output) == before


@pytest.mark.parametrize("shift", [-_SECOND, _SECOND, 100, 987_654_200], ids=["antes", "despues", "fraccion", "casi-exacta"])
async def test_any_other_date_is_copied_again(tmp_path, copied, shift):
    project, docs, output = await _copied_with_whole_seconds(tmp_path)
    page = output / "uno" / "pdf" / "a" / "a.md"
    ns = page.stat().st_mtime_ns + shift
    os.utime(page, ns=(ns, ns))
    copied.clear()
    await Reorganizer().reorganize(project, _context(docs), incremental=True)
    assert copied == ["a.pdf"]


async def test_a_page_rewritten_where_dates_are_truncated_is_copied_again(tmp_path, copied):
    project, docs, output = await _copied_with_whole_seconds(tmp_path)
    page, original = output / "uno" / "pdf" / "a" / "a.md", Path(docs["uno"][0].markdown_path).read_bytes()
    page.write_bytes(b"x" * len(original))
    copied.clear()
    await Reorganizer().reorganize(project, _context(docs), incremental=True)
    assert copied == ["a.pdf"]
    assert page.read_bytes() == original


@pytest.mark.parametrize(
    ("copy", "source", "same"),
    [
        (1_234_567_891, 1_234_567_891, True),
        (1_234_567_800, 1_234_567_891, True),  # 100 ns: NTFS y SMB
        (1_000_000_000, 1_234_567_891, True),  # 1 s
        (1_234_567_000, 1_234_567_891, False),
        (1_234_567_900, 1_234_567_891, False),  # Hacia arriba no: sería posterior al origen
        (2_000_000_000, 1_999_999_999, False),
        (0, 1_234_567_891, False),
    ],
)
async def test_same_date(copy, source, same):
    assert module._same_date(copy, source) is same
