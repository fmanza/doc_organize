"""Tests de TaxonomyTemplateRegistry (biblioteca de plantillas de manifiesto de taxonomía)."""

import pytest

from doc_organize.context.taxonomy_template_registry import TaxonomyTemplateRegistry
from doc_organize.core.exceptions import TaxonomyTemplateError
from doc_organize.core.models import TaxonomyEntry, TaxonomyManifest
from tests.unit.taxonomy_helpers import two_axis_manifest

_USER_TEMPLATE = """---
title: Plantilla de Usuario
description: Una plantilla creada por el usuario, fuera del paquete.
domains:
  - slug: dominio-usuario
    name: Dominio Usuario
material_types:
  - slug: registro
    name: Registro
---

Prosa libre, no se parsea.
"""

_INVALID_TEMPLATE = "# Sin front matter\n"


@pytest.mark.asyncio
async def test_list_templates_includes_the_three_builtin_templates(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path / "no-existe-todavia")

    summaries = await registry.list_templates()

    names = [summary.name for summary in summaries]
    assert names == sorted(names)
    assert "sgi-iso27001" in names
    assert "calidad-iso9001" in names
    assert "calidad" not in names  # nombre antiguo (alias obsoleto desde 2.14.0), no se lista
    assert "sgi-integrado" in names
    sgi = next(summary for summary in summaries if summary.name == "sgi-iso27001")
    assert sgi.title == "SGI ISO 27001"
    assert sgi.description is not None
    integrado = next(summary for summary in summaries if summary.name == "sgi-integrado")
    assert integrado.title == "SGI Integrado"
    assert integrado.description is not None


@pytest.mark.asyncio
async def test_list_templates_includes_user_template_alongside_builtin(tmp_path):
    (tmp_path / "propia.md").write_text(_USER_TEMPLATE, encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    summaries = await registry.list_templates()

    names = {summary.name for summary in summaries}
    assert names == {"calidad-iso9001", "ens", "ia-iso42001", "ia-reglamento-ue", "sgi-integrado", "sgi-iso27001", "propia"}
    propia = next(summary for summary in summaries if summary.name == "propia")
    assert propia.title == "Plantilla de Usuario"
    assert propia.description == "Una plantilla creada por el usuario, fuera del paquete."


@pytest.mark.asyncio
async def test_list_templates_user_override_replaces_builtin_of_same_name(tmp_path):
    (tmp_path / "calidad-iso9001.md").write_text(_USER_TEMPLATE.replace("Plantilla de Usuario", "Calidad Personalizada"), encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    summaries = await registry.list_templates()

    calidad = next(summary for summary in summaries if summary.name == "calidad-iso9001")
    assert calidad.title == "Calidad Personalizada"


@pytest.mark.asyncio
async def test_list_templates_skips_user_template_with_invalid_name(tmp_path):
    """Un fichero cuyo nombre no es un slug válido (mayúsculas) nunca debe aparecer
    listado — si apareciera, seleccionarlo fallaría en `load_template()` con el mismo
    nombre exacto que el listado ofreció, una experiencia confusa."""
    (tmp_path / "Plantilla Invalida.md").write_text(_USER_TEMPLATE, encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    summaries = await registry.list_templates()

    assert "Plantilla Invalida" not in {summary.name for summary in summaries}


@pytest.mark.asyncio
async def test_list_templates_skips_malformed_user_template(tmp_path):
    (tmp_path / "rota.md").write_text(_INVALID_TEMPLATE, encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    summaries = await registry.list_templates()

    assert "rota" not in {summary.name for summary in summaries}
    assert "sgi-iso27001" in {summary.name for summary in summaries}


@pytest.mark.asyncio
async def test_load_template_returns_builtin_manifest(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path / "no-existe-todavia")

    manifest = await registry.load_template("sgi-iso27001")

    assert manifest.title == "SGI ISO 27001"
    assert "gobierno-seguridad" in [entry.slug for entry in manifest.folder_axis.entries]
    assert "politica" in [entry.slug for entry in manifest.subfolder_axis.entries]


@pytest.mark.asyncio
async def test_load_template_returns_sgi_integrado_manifest(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path / "no-existe-todavia")

    manifest = await registry.load_template("sgi-integrado")

    assert manifest.title == "SGI Integrado"
    domain_slugs = [entry.slug for entry in manifest.folder_axis.entries]
    assert domain_slugs == [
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
    ]
    material_type_slugs = [entry.slug for entry in manifest.subfolder_axis.entries]
    # En un empate gana el primero: «manual» antes que «politica» (un manual cita su política, 2.10.0) y, desde 2.11.0,
    # «guia» antes que ambos (una guía CCN-STIC describe políticas y procedimientos ajenos).
    assert material_type_slugs == [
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
    ]
    assert all(entry.description and entry.keywords for entry in manifest.folder_axis.entries)
    assert all(entry.description and entry.keywords for entry in manifest.subfolder_axis.entries)


@pytest.mark.asyncio
async def test_load_template_user_override_takes_priority_over_builtin(tmp_path):
    (tmp_path / "calidad.md").write_text(_USER_TEMPLATE, encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    manifest = await registry.load_template("calidad")

    assert manifest.title == "Plantilla de Usuario"
    assert [entry.slug for entry in manifest.folder_axis.entries] == ["dominio-usuario"]


@pytest.mark.asyncio
async def test_load_template_raises_for_unknown_name(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)

    with pytest.raises(TaxonomyTemplateError, match="No existe"):
        await registry.load_template("no-existe-esta-plantilla")


@pytest.mark.asyncio
async def test_load_template_rejects_path_traversal_name(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)

    with pytest.raises(TaxonomyTemplateError, match="no es un nombre de plantilla válido"):
        await registry.load_template("../secreto")


@pytest.mark.asyncio
async def test_load_template_rejects_malformed_front_matter(tmp_path):
    (tmp_path / "rota.md").write_text(_INVALID_TEMPLATE, encoding="utf-8")
    registry = TaxonomyTemplateRegistry(tmp_path)

    with pytest.raises(TaxonomyTemplateError, match="delimitador"):
        await registry.load_template("rota")


def _manifest(title: str | None = None) -> TaxonomyManifest:
    return two_axis_manifest(
        title=title,
        domains=[TaxonomyEntry(slug="dominio-nuevo", name="Dominio Nuevo")],
        material_types=[TaxonomyEntry(slug="registro", name="Registro")],
    )


@pytest.mark.asyncio
async def test_save_template_creates_a_new_user_template(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)

    await registry.save_template("plantilla-nueva", _manifest(title="Nueva"))

    manifest = await registry.load_template("plantilla-nueva")
    assert manifest.title == "Nueva"
    assert [entry.slug for entry in manifest.folder_axis.entries] == ["dominio-nuevo"]
    assert (tmp_path / "plantilla-nueva.md").is_file()


@pytest.mark.asyncio
async def test_save_template_overwrites_an_existing_user_template(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)
    await registry.save_template("plantilla", _manifest(title="Version 1"))

    await registry.save_template("plantilla", _manifest(title="Version 2"))

    manifest = await registry.load_template("plantilla")
    assert manifest.title == "Version 2"


@pytest.mark.asyncio
async def test_save_template_rejects_invalid_name(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)

    with pytest.raises(TaxonomyTemplateError, match="no es un nombre de plantilla válido"):
        await registry.save_template("Nombre Invalido", _manifest())

    assert not (tmp_path / "Nombre Invalido.md").exists()


@pytest.mark.asyncio
async def test_save_template_creates_templates_dir_if_missing(tmp_path):
    templates_dir = tmp_path / "no-existe-todavia"
    registry = TaxonomyTemplateRegistry(templates_dir)

    await registry.save_template("plantilla", _manifest())

    assert (templates_dir / "plantilla.md").is_file()


@pytest.mark.asyncio
async def test_delete_template_removes_a_user_template(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)
    await registry.save_template("plantilla", _manifest())

    await registry.delete_template("plantilla")

    with pytest.raises(TaxonomyTemplateError):
        await registry.load_template("plantilla")


@pytest.mark.asyncio
async def test_delete_template_raises_for_unknown_user_template(tmp_path):
    registry = TaxonomyTemplateRegistry(tmp_path)

    with pytest.raises(TaxonomyTemplateError, match="No existe ninguna plantilla de usuario"):
        await registry.delete_template("no-existe")


@pytest.mark.asyncio
async def test_delete_template_never_deletes_a_builtin_template(tmp_path):
    """Borrar un nombre que solo existe como empaquetada (nunca hay override de
    usuario) debe fallar igual que "no existe" -- nunca tocar `_BUILTIN_TEMPLATES_DIR`."""
    registry = TaxonomyTemplateRegistry(tmp_path)

    with pytest.raises(TaxonomyTemplateError, match="No existe ninguna plantilla de usuario"):
        await registry.delete_template("calidad-iso9001")

    # La empaquetada sigue intacta y cargable.
    manifest = await registry.load_template("calidad-iso9001")
    assert manifest.title == "Calidad ISO 9001"


@pytest.mark.asyncio
async def test_load_template_resolves_the_deprecated_builtin_name(tmp_path):
    """`calidad` (2.14.0: `calidad-iso9001`) sigue cargando la incluida; una plantilla de usuario con ese nombre gana."""
    registry = TaxonomyTemplateRegistry(tmp_path)

    assert (await registry.load_template("calidad")).title == "Calidad ISO 9001"

    (tmp_path / "calidad.md").write_text(_USER_TEMPLATE, encoding="utf-8")
    assert (await registry.load_template("calidad")).title == "Plantilla de Usuario"
