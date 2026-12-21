"""
Plantillas de manifiesto de taxonomía como texto (L-8c, hueco G29 de doc_organize_web).

Parsear y renderizar el formato de fichero de una plantilla (front matter YAML + prosa libre) y leer las plantillas
empaquetadas con doc_organize, sin carpeta de usuario ni ``Path.home()``: un consumidor que guarda las plantillas en
su propia base de datos usa estas funciones; ``TaxonomyTemplateRegistry`` las usa por dentro.
"""

import re

from pathlib import Path

from doc_organize.context.project_profile import render_profile_sections
from doc_organize.context.taxonomy_front_matter import manifest_from_text, render_front_matter
from doc_organize.core.exceptions import TaxonomyTemplateError
from doc_organize.core.models import TaxonomyManifest, TaxonomyTemplateSummary
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

TEMPLATE_FILE_EXTENSION = ".md"

#: Plantillas de ejemplo distribuidas con el propio paquete (ver `MANIFEST.in`) — de solo lectura, nunca escritas por
#: la aplicación.
_BUILTIN_TEMPLATES_DIR = Path(__file__).parent / "taxonomy_templates_builtin"

#: Un nombre de plantilla llega desde un payload de API y se usa para construir una
#: ruta de fichero (`<templates_dir>/<name>.md`) — se valida contra este patrón ANTES
#: de tocar el filesystem, para que `../otra-cosa` o rutas absolutas nunca lleguen a
#: `Path.__truediv__` (path traversal fuera de las carpetas de plantillas).
_TEMPLATE_NAME_PATTERN = re.compile(r"^[a-z0-9][a-z0-9-]*$")

#: Nombres antiguos de plantillas incluidas que siguen cargando la nueva, con aviso en el log, y no salen en el listado.
#: `calidad` pasó a `calidad-iso9001` en 2.14.0 (sus slugs siguen todos en la nueva); se retira en 3.0.
DEPRECATED_BUILTIN_ALIASES = {"calidad": "calidad-iso9001"}


def parse_taxonomy_template(text: str, *, source: str = "<texto>") -> TaxonomyManifest:
    """Valida el front matter YAML de `text` (formato de fichero de una plantilla) como `TaxonomyManifest`.

    Lee el formato 2.0 (`schema: 2`, `axes:`) y el de 1.x, que migra en memoria (`migrate_manifest_v1`). El cuerpo
    tras el front matter es prosa libre y no se parsea.

    Args:
        text: Contenido completo de la plantilla.
        source: Cómo se nombra la plantilla en los mensajes de error (`TaxonomyTemplateRegistry` pasa la ruta).

    Raises:
        TaxonomyTemplateError: Falta el delimitador de front matter o no se cierra, el YAML no es válido o no cumple
            el schema de `TaxonomyManifest` (con el motivo: límites, ejes organizadores...).

    Example:
        >>> manifest = parse_taxonomy_template(
        ...     "---\\ndomains:\\n  - slug: calidad\\n    name: Calidad\\n"
        ...     "material_types:\\n  - slug: procedimiento\\n    name: Procedimiento\\n---\\n# Notas\\n"
        ... )
        >>> manifest.folder_axis.entries[0].slug
        'calidad'
    """
    return manifest_from_text(text, source, TaxonomyTemplateError)


def render_taxonomy_template(manifest: TaxonomyManifest, body: str = "") -> str:
    """Escribe `manifest` en el formato de fichero de una plantilla (2.0): front matter YAML entre `---` y `body`.

    Ida y vuelta estable: `parse_taxonomy_template(render_taxonomy_template(m)) == m` para cualquier `TaxonomyManifest`
    (incluidos `title`/`description` vacíos y textos con saltos de línea o `---`).

    Args:
        manifest: Catálogo a escribir.
        body: Prosa libre (Markdown) tras el front matter; vacío por defecto.

    Example:
        >>> from doc_organize.core.models import TaxonomyAxis, TaxonomyEntry
        >>> manifest = TaxonomyManifest(
        ...     title="Calidad",
        ...     axes=[
        ...         TaxonomyAxis(key="domains", name="Dominios", organizes="folder",
        ...                      entries=[TaxonomyEntry(slug="calidad", name="Calidad")]),
        ...         TaxonomyAxis(key="material_types", name="Tipos", organizes="subfolder",
        ...                      entries=[TaxonomyEntry(slug="procedimiento", name="Procedimiento")]),
        ...     ],
        ... )
        >>> text = render_taxonomy_template(manifest, "# Notas\\n")
        >>> text.splitlines()[:3]
        ['---', 'schema: 2', 'title: Calidad']
        >>> parse_taxonomy_template(text) == manifest
        True
    """
    text = render_front_matter(manifest)
    if not body and manifest.profile is not None and not manifest.profile.is_empty:
        body = render_profile_sections(manifest.profile)  # el perfil vive en el cuerpo (2.0.0, G2)
    return f"{text}\n{body}" if body else text


def list_builtin_templates() -> list[TaxonomyTemplateSummary]:
    """Plantillas empaquetadas con doc_organize, ordenadas por nombre (una con front matter inválido se omite).

    Example:
        >>> "calidad-iso9001" in [summary.name for summary in list_builtin_templates()]
        True
    """
    summaries = []
    for name in list_template_names(_BUILTIN_TEMPLATES_DIR):
        try:
            manifest = load_builtin_template(name)
        except TaxonomyTemplateError as exc:
            logger.warning("Plantilla de taxonomía empaquetada '%s' omitida: %s", name, exc)
            continue
        summaries.append(TaxonomyTemplateSummary(name=name, title=manifest.title, description=manifest.description))
    return summaries


def load_builtin_template(name: str) -> TaxonomyManifest:
    """Carga la plantilla empaquetada `name`.

    Un nombre antiguo de `DEPRECATED_BUILTIN_ALIASES` carga la plantilla que lo sustituye, con un aviso en el log.

    Raises:
        TaxonomyTemplateError: `name` no es un slug válido, no existe esa plantilla o su front matter no es válido.

    Example:
        >>> load_builtin_template("calidad-iso9001").folder_axis.entries[0].slug
        'liderazgo'
        >>> load_builtin_template("calidad").title  # nombre antiguo, obsoleto desde 2.14.0
        'Calidad ISO 9001'
    """
    if name in DEPRECATED_BUILTIN_ALIASES:
        replacement = DEPRECATED_BUILTIN_ALIASES[name]
        logger.warning("La plantilla de taxonomía '%s' ahora se llama '%s'; el nombre antiguo se retira en 3.0.", name, replacement)
        name = replacement
    template_path = template_file(_BUILTIN_TEMPLATES_DIR, name)
    if not template_path.is_file():
        raise TaxonomyTemplateError(f"No existe ninguna plantilla de taxonomía llamada '{name}' en '{_BUILTIN_TEMPLATES_DIR}'.")
    return parse_taxonomy_template(template_path.read_text(encoding="utf-8"), source=str(template_path))


def template_file(directory: Path, name: str) -> Path:
    """`<directory>/<name>.md`, tras validar que `name` sea un slug (minúsculas, dígitos y guiones).

    Raises:
        TaxonomyTemplateError: `name` no es un nombre de plantilla válido.
    """
    if not _TEMPLATE_NAME_PATTERN.match(name):
        raise TaxonomyTemplateError(f"'{name}' no es un nombre de plantilla válido — solo minúsculas, dígitos y guiones (p. ej. 'sgi-iso27001').")
    return directory / f"{name}{TEMPLATE_FILE_EXTENSION}"


def list_template_names(directory: Path) -> list[str]:
    """Nombres (sin extensión) de las plantillas de `directory`, ordenados; omite los que no son un slug válido."""
    if not directory.is_dir():
        return []
    # Mismo patrón que `template_file()`: un fichero cuyo nombre NO es un slug válido (mayúsculas, espacios...) se
    # omite del listado en vez de mostrarse y luego rechazarse al intentar cargarlo por ese mismo nombre (AUDIT_CODE).
    return sorted(path.stem for path in directory.glob(f"*{TEMPLATE_FILE_EXTENSION}") if path.is_file() and _TEMPLATE_NAME_PATTERN.match(path.stem))


__all__ = [
    "TEMPLATE_FILE_EXTENSION",
    "list_builtin_templates",
    "load_builtin_template",
    "parse_taxonomy_template",
    "render_taxonomy_template",
]
