"""Taxonomía del proyecto: ejes, entradas, perfil, manifiesto e informes."""

from typing import Final, Literal

from pydantic import BaseModel, ConfigDict, Field, field_validator, model_validator

#: Límites de un manifiesto de taxonomía (2.0.0, A1): protegen la construcción, el prompt y la web de un YAML enorme.
TAXONOMY_MAX_AXES: Final = 10
TAXONOMY_MAX_ENTRIES_PER_AXIS: Final = 150
TAXONOMY_MAX_DESCRIPTION_CHARS: Final = 500
#: Clave de un eje: también es nombre de columna en el Excel y segmento de URL en el sitio.
TAXONOMY_AXIS_KEY_PATTERN: Final = r"^[a-z][a-z0-9_]{0,40}$"

AxisOrganizes = Literal["folder", "subfolder"]


class TaxonomyEntry(BaseModel):
    """Un valor de un eje de la taxonomía (un dominio, un tipo de material, un marco normativo...).

    Attributes:
        slug (str): Identificador corto; se sanea a kebab-case antes de usarse como carpeta o clave.
        name (str): Nombre legible.
        description (str | None): Qué cubre el valor; en 2.0 se envía al modelo para desempatar.
        keywords (list[str]): Términos para la clasificación por reglas, además del slug.
        examples (list[str]): Títulos o frases de ejemplo de documentos de este valor.

    Example:
        >>> TaxonomyEntry(slug="iso-27001", name="ISO/IEC 27001", keywords=["SGSI"]).keywords
        ['SGSI']
    """

    slug: str = Field(..., min_length=1, description="Identificador corto (se sanea a kebab-case antes de usarse como segmento de carpeta)")
    name: str = Field(..., min_length=1, description="Nombre legible")
    description: str | None = Field(
        default=None, max_length=TAXONOMY_MAX_DESCRIPTION_CHARS, description="Descripción de la entrada, o `None` si no se rellenó"
    )
    keywords: list[str] = Field(default_factory=list, description="Palabras clave adicionales para la puntuación por reglas, además de `slug`")
    examples: list[str] = Field(default_factory=list, description="Ejemplos de documentos de este valor (títulos o frases)")


class TaxonomyAxis(BaseModel):
    """Un eje de la taxonomía: un catálogo cerrado de valores en el que se clasifica cada documento.

    El eje con `organizes="folder"` es el **dominio** (carpeta de la reorganización y sección del sitio) y el de
    `organizes="subfolder"` el **tipo de material** (subcarpeta). Los demás ejes (marcos normativos, sistema de
    gestión...) solo etiquetan: no cambian carpetas.

    Attributes:
        key (str): Identificador del eje (`^[a-z][a-z0-9_]{0,40}$`), único en el manifiesto.
        name (str): Nombre legible del eje.
        description (str | None): Qué clasifica el eje.
        multiple (bool): Si un documento puede tener varios valores (como mucho 5). Los ejes organizadores no.
        threshold (float | None): Confianza mínima propia del eje; `None` = el umbral de la construcción.
        rules (bool): `False` si el eje no se clasifica por palabras (solo IA o semántica).
        organizes (Literal["folder", "subfolder"] | None): Si el eje decide la carpeta o la subcarpeta.
        entries (list[TaxonomyEntry]): Valores del eje (1-150).

    Example:
        >>> axis = TaxonomyAxis(
        ...     key="normative_frameworks",
        ...     name="Marcos normativos",
        ...     multiple=True,
        ...     entries=[TaxonomyEntry(slug="ens", name="ENS")],
        ... )
        >>> axis.organizes is None
        True
    """

    key: str = Field(..., pattern=TAXONOMY_AXIS_KEY_PATTERN, description="Identificador del eje, único en el manifiesto")
    name: str = Field(..., min_length=1, description="Nombre legible del eje")
    description: str | None = Field(default=None, max_length=TAXONOMY_MAX_DESCRIPTION_CHARS, description="Qué clasifica el eje")
    multiple: bool = Field(default=False, description="Un documento puede tener varios valores del eje (como mucho 5)")
    threshold: float | None = Field(default=None, ge=0.0, le=1.0, description="Umbral propio del eje; `None` = el de la construcción")
    rules: bool = Field(default=True, description="`False`: el eje no se clasifica por reglas (solo IA o semántica)")
    organizes: AxisOrganizes | None = Field(default=None, description="`folder` = dominio, `subfolder` = tipo de material, `None` = solo etiqueta")
    entries: list[TaxonomyEntry] = Field(..., description="Valores del eje")

    @field_validator("entries")
    @classmethod
    def _check_entries(cls, entries: list[TaxonomyEntry]) -> list[TaxonomyEntry]:
        if not entries:
            raise ValueError("un eje necesita al menos una entrada")
        if len(entries) > TAXONOMY_MAX_ENTRIES_PER_AXIS:
            raise ValueError(f"un eje admite como mucho {TAXONOMY_MAX_ENTRIES_PER_AXIS} entradas (tiene {len(entries)})")
        return entries

    @model_validator(mode="after")
    def _check_organizing(self) -> TaxonomyAxis:
        if self.organizes is not None and self.multiple:
            raise ValueError(f"el eje '{self.key}' organiza carpetas ({self.organizes}) y no puede ser de varios valores")
        if self.organizes is not None and not self.rules:
            raise ValueError(f"el eje '{self.key}' organiza carpetas ({self.organizes}) y necesita reglas")
        return self


PROFILE_MAX_CHARS: Final = 8000
PROFILE_MAX_EXAMPLES: Final = 20


class ProjectProfile(BaseModel):
    """Lo que el modelo necesita saber del proyecto para clasificar como lo haría una persona de dentro (2.0.0, G2).

    Sale de cuatro secciones del cuerpo del manifiesto o la plantilla (`## Contexto del proyecto`, `## Reglas de
    desempate`, `## Glosario` y `## Ejemplos`) y, si existe, de `<raíz>/.doc_organize/profile.md` del proyecto, que
    **añade** a lo de la plantilla (D11). Va en el prompt, así que tiene un tope: `PROFILE_MAX_CHARS` caracteres en total
    y `PROFILE_MAX_EXAMPLES` ejemplos.

    Attributes:
        context (str | None): Qué es el proyecto y qué documentos tiene.
        tie_breakers (str | None): Cómo decidir entre dos valores parecidos («una norma publicada por ISO es referencial
            normativo aunque hable de procedimientos»).
        glossary (str | None): Siglas y términos propios.
        examples (list[str]): Ejemplos de documentos y su clasificación, uno por línea.

    Example:
        >>> ProjectProfile(context="SGSI de una empresa", examples=["Política de seguridad → gobernanza"]).is_empty
        False
    """

    context: str | None = None
    tie_breakers: str | None = None
    glossary: str | None = None
    examples: list[str] = Field(default_factory=list)

    @property
    def is_empty(self) -> bool:
        """Sin nada que decir al modelo."""
        return not (self.context or self.tie_breakers or self.glossary or self.examples)

    def merged(self, other: ProjectProfile | None) -> ProjectProfile:
        """Este perfil con lo de `other` añadido detrás (D11: el del proyecto añade al de la plantilla)."""
        if other is None:
            return self

        def join(first: str | None, second: str | None) -> str | None:
            return "\n\n".join(part for part in (first, second) if part) or None

        return ProjectProfile(
            context=join(self.context, other.context),
            tie_breakers=join(self.tie_breakers, other.tie_breakers),
            glossary=join(self.glossary, other.glossary),
            examples=[*self.examples, *other.examples][:PROFILE_MAX_EXAMPLES],
        )


class TaxonomyManifest(BaseModel):
    """Manifiesto de taxonomía de un proyecto o de una plantilla: una lista de **ejes** (2.0.0).

    Se lee del front matter YAML de `<project.root_path>/taxonomy_manifest.md` o de una plantilla
    (`schema: 2` y `axes:`); el cuerpo Markdown es de lectura humana. Un front matter de 1.x (`domains`,
    `material_types`, `facets:` o ejes implícitos) se migra al leerlo (`migrate_manifest_v1`).

    Debe haber exactamente un eje `organizes="folder"` (dominio) y uno `organizes="subfolder"` (tipo de material): la
    reorganización y el sitio salen de ellos, como en 1.x. Los demás ejes solo etiquetan.

    Attributes:
        schema_version (int): Versión del formato (`schema` en el YAML); siempre 2.
        title (str | None): Título legible (plantillas compartidas).
        description (str | None): Descripción breve (plantillas compartidas).
        axes (list[TaxonomyAxis]): Ejes de la taxonomía (1-10, claves únicas).

    Example:
        >>> manifest = TaxonomyManifest(
        ...     axes=[
        ...         TaxonomyAxis(key="domains", name="Dominios", organizes="folder",
        ...                      entries=[TaxonomyEntry(slug="ciberseguridad", name="Ciberseguridad")]),
        ...         TaxonomyAxis(key="material_types", name="Tipos de material", organizes="subfolder",
        ...                      entries=[TaxonomyEntry(slug="normativa", name="Normativa")]),
        ...     ]
        ... )
        >>> manifest.folder_axis.entries[0].slug
        'ciberseguridad'
    """

    model_config = ConfigDict(populate_by_name=True)

    schema_version: Literal[2] = Field(default=2, alias="schema", description="Versión del formato del manifiesto (`schema` en el YAML)")
    title: str | None = Field(
        default=None,
        description="Título legible, solo relevante para una plantilla compartida (ver `TaxonomyTemplateRegistry`); `None` en un manifiesto de proyecto",
    )
    description: str | None = Field(
        default=None,
        description="Descripción breve, solo relevante para una plantilla compartida (ver `TaxonomyTemplateRegistry`); `None` en un manifiesto de proyecto",
    )
    axes: list[TaxonomyAxis] = Field(..., description="Ejes de la taxonomía")
    profile: ProjectProfile | None = Field(
        default=None, description="Perfil del proyecto, de las secciones del cuerpo (2.0.0, G2); `None` si no tiene"
    )

    @field_validator("axes")
    @classmethod
    def _check_axes(cls, axes: list[TaxonomyAxis]) -> list[TaxonomyAxis]:
        if len(axes) > TAXONOMY_MAX_AXES:
            raise ValueError(f"un manifiesto admite como mucho {TAXONOMY_MAX_AXES} ejes (tiene {len(axes)})")
        keys = [axis.key for axis in axes]
        repeated = sorted({key for key in keys if keys.count(key) > 1})
        if repeated:
            raise ValueError(f"claves de eje repetidas: {', '.join(repeated)}")
        for organizes, label in (("folder", "dominio"), ("subfolder", "tipo de material")):
            found = [axis.key for axis in axes if axis.organizes == organizes]
            if len(found) != 1:
                detail = f"hay {len(found)}: {', '.join(found)}" if found else "no hay ninguno"
                raise ValueError(f"debe haber exactamente un eje con organizes: {organizes} ({label}); {detail}")
        return axes

    @property
    def folder_axis(self) -> TaxonomyAxis:
        """El eje que decide la carpeta (dominio)."""
        return next(axis for axis in self.axes if axis.organizes == "folder")

    @property
    def subfolder_axis(self) -> TaxonomyAxis:
        """El eje que decide la subcarpeta (tipo de material)."""
        return next(axis for axis in self.axes if axis.organizes == "subfolder")

    @property
    def tag_axes(self) -> list[TaxonomyAxis]:
        """Los ejes que solo etiquetan (sin `organizes`), en el orden del manifiesto."""
        return [axis for axis in self.axes if axis.organizes is None]

    def axis(self, key: str) -> TaxonomyAxis | None:
        """El eje de clave `key`, o `None`."""
        return next((axis for axis in self.axes if axis.key == key), None)


class FreshnessReport(BaseModel):
    """Si el contexto de un proyecto sigue al día respecto a la caché del último escaneo (2.0.0, F4).

    Lo calcula `check_context_freshness` sin leer originales ni `.json`. Las rutas son `source_path`, ordenadas.

    Attributes:
        changed (list[str]): Originales cuya huella en la caché ya no es la del contexto.
        added (list[str]): Originales convertidos que el contexto no tiene.
        removed (list[str]): Documentos del contexto que ya no están convertidos en la caché (borrados, movidos o
            que ahora fallan).
        unknown (list[str]): Documentos del contexto sin huella (construido antes de 2.0 o sin `source_sha256`):
            no se puede saber si cambiaron; reconstruir una vez lo activa.
        stale_site (bool): El sitio se generó antes de la última construcción del contexto.
        scanned_at (str | None): Cuándo se escaneó por última vez, si lo dio quien llama: el informe solo es tan
            reciente como la caché.
    """

    changed: list[str] = Field(default_factory=list)
    added: list[str] = Field(default_factory=list)
    removed: list[str] = Field(default_factory=list)
    unknown: list[str] = Field(default_factory=list)
    stale_site: bool = False
    scanned_at: str | None = None

    @property
    def up_to_date(self) -> bool:
        """Sin cambios, altas, bajas ni sitio desfasado (los `unknown` no cuentan: no se sabe)."""
        return not (self.changed or self.added or self.removed or self.stale_site)


class TaxonomyFrontMatterReport(BaseModel):
    """Qué se leerá de un front matter de taxonomía, para avisar al autor (`inspect_taxonomy_front_matter`).

    Attributes:
        axes (list[str]): Claves de los ejes que se leerán, en orden.
        implicit_axes (list[str]): Las que salen del formato implícito de 1.x (claves de nivel superior con una lista
            de entradas `{slug, name}`): conviene declararlas como ejes explícitos.
        ignored_keys (list[str]): Claves de nivel superior que no se usan.
        legacy_format (bool): El front matter es de 1.x (sin `schema: 2`) y se migra al leerlo.
    """

    axes: list[str] = Field(default_factory=list, description="Claves de los ejes que se leerán")
    implicit_axes: list[str] = Field(default_factory=list, description="Ejes leídos del formato implícito de 1.x")
    ignored_keys: list[str] = Field(default_factory=list, description="Claves de nivel superior que no se usan")
    legacy_format: bool = Field(default=False, description="Front matter de 1.x, migrado al leerlo")


class TaxonomyTemplateSummary(BaseModel):
    """Entrada de listado de `TaxonomyTemplateRegistry.list_templates()`: identifica una
    plantilla de manifiesto compartida sin cargar/parsear sus catálogos completos.
    """

    name: str = Field(..., description="Nombre de la plantilla (slug del fichero, sin extensión) — el identificador que se pasa a `load_template()`")
    title: str | None = Field(default=None, description="Título legible de la plantilla (front matter `title`), o `None` si no se rellenó")
    description: str | None = Field(
        default=None, description="Descripción breve de la plantilla (front matter `description`), o `None` si no se rellenó"
    )
