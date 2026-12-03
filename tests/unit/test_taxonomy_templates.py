"""Plantillas de taxonomía como texto (L-8c, G29): parsear, renderizar y plantillas empaquetadas sin carpeta de usuario."""

import random
import subprocess
import sys

from pathlib import Path

import pytest

import doc_organize

from doc_organize.context import TaxonomyTemplateRegistry, taxonomy_templates
from doc_organize.context.taxonomy_templates import list_builtin_templates, load_builtin_template, parse_taxonomy_template, render_taxonomy_template
from doc_organize.core.exceptions import TaxonomyTemplateError
from doc_organize.core.models import TaxonomyEntry, TaxonomyManifest
from doc_organize.utils.folding import fold
from tests.unit.taxonomy_helpers import two_axis_manifest

BUILTIN_DIR = Path(taxonomy_templates.__file__).parent / "taxonomy_templates_builtin"


def _manifest(**kwargs) -> TaxonomyManifest:
    return two_axis_manifest(
        domains=[TaxonomyEntry(slug="calidad", name="Calidad", description="Gestión", keywords=["iso 9001"])],
        material_types=[TaxonomyEntry(slug="procedimiento", name="Procedimiento")],
        **kwargs,
    )


def test_public_names_are_exported() -> None:
    for name in ("parse_taxonomy_template", "render_taxonomy_template", "list_builtin_templates", "load_builtin_template"):
        assert getattr(doc_organize, name) is getattr(taxonomy_templates, name)


def test_parse_ignores_the_body() -> None:
    text = "---\ndomains:\n  - slug: a\n    name: A\nmaterial_types:\n  - slug: b\n    name: B\n---\n# Cuerpo\n\n---\nmás\n"

    manifest = parse_taxonomy_template(text)

    assert [entry.slug for entry in manifest.folder_axis.entries] == ["a"]


@pytest.mark.parametrize(
    ("text", "message"),
    [
        ("domains: []\n", "debe empezar con el delimitador"),
        ("---\ndomains: []\n", "no cierra el front matter"),
        ("---\ndomains: [\n---\n", "no es válido"),
        ("---\n- a\n---\n", "debe ser un mapeo YAML"),
        ("---\ndomains: []\nmaterial_types: []\n---\n", "no cumple el schema"),
        ("", "debe empezar con el delimitador"),
    ],
)
def test_parse_raises_the_same_errors_as_loading_a_template_file(tmp_path: Path, text: str, message: str) -> None:
    with pytest.raises(TaxonomyTemplateError, match=message) as from_text:
        parse_taxonomy_template(text, source="mi-plantilla")
    (tmp_path / "rota.md").write_text(text, encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    import asyncio

    with pytest.raises(TaxonomyTemplateError) as from_file:
        asyncio.run(registry.load_template("rota"))

    assert "'mi-plantilla'" in str(from_text.value)
    assert str(from_file.value) == str(from_text.value).replace("mi-plantilla", str(tmp_path / "rota.md"))


@pytest.mark.parametrize(
    "manifest",
    [
        _manifest(),
        _manifest(title="Calidad", description="Plantilla de ejemplo"),
        _manifest(title="", description=""),
        _manifest(title="a\n---\nb", description="línea 1\r\nlínea 2 tres\x85cuatro"),
        _manifest(title="yes", description="null"),
    ],
)
def test_render_then_parse_is_identity(manifest: TaxonomyManifest) -> None:
    assert parse_taxonomy_template(render_taxonomy_template(manifest)) == manifest
    assert parse_taxonomy_template(render_taxonomy_template(manifest, "# Notas\n\n---\n")) == manifest


def test_render_then_parse_is_identity_for_random_texts() -> None:
    pieces = ["a", "-", "---", "\n", "\r", "\r\n", " ", " ", "\x85", "\x0b", "\x0c", "\x1c", "\t", " ", "'", '"', "#", ":",
              "é", "...", "\x00", "﻿", "yes", "null", "1.0", "~", "&", "*", "!", "%", "@", "`", "|", ">", "{", "}", "[", "]"]  # fmt: skip
    rng = random.Random(8)

    def text() -> str:
        return "".join(rng.choice(pieces) for _ in range(rng.randint(1, 10)))

    for _ in range(500):
        manifest = two_axis_manifest(
            title=rng.choice([None, "", text()]),
            description=rng.choice([None, "", text()]),
            domains=[TaxonomyEntry(slug=text(), name=text(), description=rng.choice([None, text()]), keywords=[text()])],
            material_types=[TaxonomyEntry(slug=text(), name=text())],
        )
        assert parse_taxonomy_template(render_taxonomy_template(manifest, text())) == manifest


def test_render_body_follows_the_front_matter() -> None:
    text = render_taxonomy_template(_manifest(), "# Notas\n")

    assert text.startswith("---\n")
    assert text.endswith("---\n\n# Notas\n")


def test_builtin_templates_are_listed_and_loaded_from_the_package() -> None:
    names = [summary.name for summary in list_builtin_templates()]

    assert names == sorted(path.stem for path in BUILTIN_DIR.glob("*.md"))
    for name in names:
        assert load_builtin_template(name).folder_axis.entries


#: Slugs de los ejes que organizan de cada plantilla incluida. Las decisiones y los contextos guardados se refieren a
#: ellos: cambiar las palabras clave o las descripciones (2.10.0) no puede cambiarlos.
BUILTIN_SLUGS = {
    # 2.14.0: `calidad` pasa a `calidad-iso9001` y conserva todos sus slugs (procesos, mejora-continua,
    # satisfaccion-cliente, gestion-proveedores; procedimiento, instruccion-tecnica, registro, evidencia).
    "calidad-iso9001": {
        "domains": [
            "liderazgo",
            "riesgos-oportunidades",
            "competencia",
            "procesos",
            "produccion",
            "satisfaccion-cliente",
            "gestion-proveedores",
            "mejora-continua",
        ],
        "material_types": [
            "normativa-legal",
            "guia",
            "manual",
            "politica",
            "procedimiento",
            "instruccion-tecnica",
            "acuerdo",
            "plan",
            "registro",
            "informe-auditoria",
            "evidencia",
        ],
    },
    "sgi-integrado": {
        # 2.11.0 añade personas, proteccion-datos y cumplimiento-legal; acuerdo y guia. Ninguno de 2.10 se quita.
        "domains": [
            "gobernanza",
            "riesgos",
            "incidencia",
            "continuidad",
            "cadena-suministro",
            "tecnologia",
            "personas",
            "proteccion-datos",
            "compromiso-mejora-continua",
            "cumplimiento-legal",
        ],
        "material_types": [
            "normativa-legal",
            "guia",
            "manual",
            "politica",
            "procedimiento",
            "acuerdo",
            "plan-estrategia",
            "declaracion",
            "registro-evidencia",
            "informe-auditoria",
            "certificado",
        ],
    },
    # 2.12.0 añade dominios (incidentes, proveedores, operaciones-tecnologia, personas, proteccion-datos) y
    # tipos (normativa-legal, guia, manual, acuerdo, plan, informe-auditoria). Ninguno de 2.11 se quita.
    "sgi-iso27001": {
        "domains": [
            "gobierno-seguridad",
            "gestion-riesgos",
            "control-acceso",
            "continuidad-negocio",
            "incidentes",
            "proveedores",
            "operaciones-tecnologia",
            "personas",
            "proteccion-datos",
            "cumplimiento",
        ],
        "material_types": [
            "normativa-legal",
            "guia",
            "manual",
            "politica",
            "procedimiento",
            "acuerdo",
            "plan",
            "registro",
            "informe-auditoria",
            "evidencia",
        ],
    },
    # 2.13.0: plantillas nuevas (Revisión 23).
    "ens": {
        "domains": [
            "marco-organizativo",
            "planificacion",
            "control-acceso",
            "explotacion",
            "incidentes",
            "recursos-externos",
            "continuidad",
            "monitorizacion",
            "instalaciones",
            "personas",
            "equipos-soportes",
            "comunicaciones",
            "aplicaciones",
        ],
        "material_types": [
            "normativa-legal",
            "guia",
            "manual",
            "politica",
            "normas-internas",
            "procedimiento",
            "acuerdo",
            "plan",
            "declaracion-aplicabilidad",
            "registro",
            "informe-auditoria",
            "certificado",
        ],
    },
    "ia-iso42001": {
        "domains": [
            "gobierno",
            "competencias",
            "impacto",
            "ciclo-vida",
            "datos-entrenamiento",
            "transparencia",
            "utilizacion",
            "terceros",
            "riesgos",
            "mejora",
        ],
        "material_types": [
            "normativa-legal",
            "guia",
            "manual",
            "politica",
            "procedimiento",
            "acuerdo",
            "plan",
            "ficha-modelo",
            "registro",
            "informe-auditoria",
            "certificado",
        ],
    },
    "ia-reglamento-ue": {
        "domains": [
            "practicas-prohibidas",
            "alfabetizacion",
            "salvaguardas",
            "despliegue",
            "conformidad",
            "transparencia",
            "uso-general",
            "vigilancia",
            "sanciones",
            "proveedor",
        ],
        "material_types": [
            "normativa-legal",
            "guia",
            "politica",
            "procedimiento",
            "acuerdo",
            "evaluacion-impacto",
            "documentacion-tecnica",
            "declaracion-conformidad",
            "registro",
            "informe-auditoria",
        ],
    },
}


@pytest.mark.parametrize("name", sorted(BUILTIN_SLUGS))
def test_builtin_templates_keep_the_slugs_of_their_organizing_axes(name: str) -> None:
    template = load_builtin_template(name)

    slugs = {axis.key: [entry.slug for entry in axis.entries] for axis in template.axes if axis.organizes is not None}
    assert {key: sorted(values) for key, values in slugs.items()} == {key: sorted(values) for key, values in BUILTIN_SLUGS[name].items()}


@pytest.mark.parametrize("name", sorted(BUILTIN_SLUGS))
def test_builtin_templates_are_written_for_the_rules_of_their_axes(name: str) -> None:
    """Criterio de las plantillas incluidas desde 2.10.0 (`score_catalog` puntúa aciertos ÷ términos): en los ejes que
    organizan, cada valor tiene palabras clave, como mucho 6 términos (slug y palabras clave; hace falta la mitad) y
    ninguno compartido con otro valor del eje; el front matter es el de 2.0 sin claves de más. Solo `calidad-iso9001` trae
    perfil: en las SGI, el perfil no pasó la puerta de la IA (Revisiones 20, 21 y 22), y las de 2.13.0 no lo traen."""
    text = (BUILTIN_DIR / f"{name}.md").read_text(encoding="utf-8")
    template = load_builtin_template(name)

    report = doc_organize.inspect_taxonomy_front_matter(text)
    assert report.implicit_axes == []
    assert report.ignored_keys == []
    if name == "calidad-iso9001":
        assert template.profile is not None
        assert template.profile.context
    for axis in (axis for axis in template.axes if axis.organizes is not None):
        owners: dict[str, set[str]] = {}
        for entry in axis.entries:
            assert entry.keywords, f"{axis.key}/{entry.slug} sin palabras clave"
            assert len(entry.slug.split("-")) + len(entry.keywords) <= 6, f"{axis.key}/{entry.slug}: demasiados términos"
            for term in {fold(word) for word in entry.slug.split("-")} | {fold(keyword) for keyword in entry.keywords}:
                owners.setdefault(term, set()).add(entry.slug)
        assert {term: slugs for term, slugs in owners.items() if len(slugs) > 1} == {}, axis.key


def test_deprecated_builtin_name_loads_its_replacement_and_is_not_listed() -> None:
    """`calidad` se llama `calidad-iso9001` desde 2.14.0: el nombre antiguo carga la nueva, que conserva sus slugs."""
    old_slugs = {
        "domains": {"procesos", "mejora-continua", "satisfaccion-cliente", "gestion-proveedores"},
        "material_types": {"procedimiento", "instruccion-tecnica", "registro", "evidencia"},
    }

    template = load_builtin_template("calidad")

    assert template == load_builtin_template("calidad-iso9001")
    assert "calidad" not in [summary.name for summary in list_builtin_templates()]
    for axis in template.axes:
        if axis.key in old_slugs:
            assert old_slugs[axis.key] <= {entry.slug for entry in axis.entries}


@pytest.mark.parametrize("name", ["../calidad", "Calidad", "no-existe", ""])
def test_load_builtin_template_rejects_bad_or_unknown_names(name: str) -> None:
    with pytest.raises(TaxonomyTemplateError):
        load_builtin_template(name)


def test_builtin_templates_do_not_need_a_home_directory() -> None:
    """Las plantillas empaquetadas no usan la carpeta de usuario: con `Path.home()` roto, siguen funcionando, y el
    módulo de plantillas como texto se importa sin llamarlo."""
    code = (
        "import pathlib\n"
        "def fail(*args, **kwargs): raise RuntimeError('Path.home()')\n"
        "from doc_organize.context import list_builtin_templates, load_builtin_template\n"
        "pathlib.Path.home = classmethod(fail)\n"
        "import importlib, doc_organize.context.taxonomy_templates as module\n"
        "importlib.reload(module)\n"
        "print(len(module.list_builtin_templates()), bool(module.load_builtin_template('calidad-iso9001').folder_axis.entries))\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False)

    assert result.returncode == 0, result.stderr
    assert result.stdout.split()[1] == "True"


def test_registry_module_does_not_call_path_home_on_import() -> None:
    code = (
        "import pathlib, importlib\n"
        "import doc_organize.context.taxonomy_template_registry as module\n"
        "def fail(*args, **kwargs): raise RuntimeError('Path.home()')\n"
        "pathlib.Path.home = classmethod(fail)\n"
        "importlib.reload(module)\n"
        "print(module.TaxonomyTemplateRegistry('/tmp/x').templates_dir.name)\n"
    )
    result = subprocess.run([sys.executable, "-c", code], capture_output=True, text=True, timeout=120, check=False)

    assert result.returncode == 0, result.stderr


@pytest.mark.asyncio
async def test_registry_saves_with_render_and_reloads_identical(tmp_path: Path) -> None:
    registry = TaxonomyTemplateRegistry(tmp_path)
    manifest = _manifest(title="T", description="línea\n---\notra")

    await registry.save_template("mia", manifest)

    assert (tmp_path / "mia.md").read_text(encoding="utf-8") == render_taxonomy_template(manifest)
    assert await registry.load_template("mia") == manifest


@pytest.mark.asyncio
async def test_registry_delete_rejects_names_that_are_not_slugs(tmp_path: Path) -> None:
    victim = tmp_path / "fuera.md"
    victim.write_text("no borrar", encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path / "plantillas")

    with pytest.raises(TaxonomyTemplateError, match="no es un nombre de plantilla válido"):
        await registry.delete_template("../fuera")

    assert victim.exists()
