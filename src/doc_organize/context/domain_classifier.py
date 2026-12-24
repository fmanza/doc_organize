"""
Clasificación de documentos por dominio mediante reglas (Sub-fase A, sin IA).
"""

import re
import unicodedata

from pathlib import Path
from typing import Literal

from doc_organize.context.conversion_document import read_conversion_document
from doc_organize.core.models import ConversionResult, DomainDocument
from doc_organize.utils.folding import FoldedText
from doc_organize.utils.logging import get_logger

logger = get_logger(__name__)

_DEFAULT_THRESHOLD = 0.5
KeywordMatch = Literal["substring", "word"]
"""Cómo buscan las reglas de los ejes que organizan (4.1.0): `substring`, por trozos de texto («calidad» encaja en
«localidad»; lo de siempre), o `word`, por palabras o frases completas (`catalog_scores(whole_words=True)`)."""
_PATH_SIGNAL_BONUS = 0.25
_WORD_RE = re.compile(r"[a-záéíóúñü0-9]+")
_NON_WORD = re.compile(r"[^0-9a-z]+")
_COMBINING_MARKS = re.compile("[\u0300-\u036f]+")
#: Palabras del nombre de una entrada que no dicen de qué trata: con `whole_words` no puntúan (4.1.0). Ya plegadas.
_EMPTY_WORDS = frozenset(
    "a al ante bajo con contra de del desde e el en entre hacia hasta la las lo los o para por que segun sin sobre su sus tras u un una unas "  # noqa: SIM905 - una lista ocuparía 50 líneas
    "unos y an and at by for from in into of on or the to with".split()
)


def uses_whole_words(keyword_match: KeywordMatch) -> bool:
    """`True` con `"word"`.

    Raises:
        ValueError: `keyword_match` no es `"substring"` ni `"word"`.
    """
    if keyword_match not in ("substring", "word"):
        raise ValueError(f'keyword_match debe ser "substring" o "word", no {keyword_match!r}')
    return keyword_match == "word"


async def read_conversion_json(json_path: str) -> tuple[str, str | None] | None:
    """Lee `chunks`/`title` del `.json` de conversión en `json_path`.

    Extraída para que tanto `DomainClassifier` (Sub-fase A) como `ContextBuilder`
    (orquestando la Sub-fase B) lean el `.json` con el mismo criterio — ver §2.4
    del `00_REQUEST.md` de la sesión sobre por qué el `.json`, no el `.md`.

    Returns:
        `(chunks_text, title)`, o `None` si el fichero no existe, no se puede leer
        o está dañado (`read_conversion_document`, mismo criterio desde 4.1.0) — el
        llamador debe tratar el documento como artefacto incompleto (sin clasificar),
        nunca puntuarlo con contenido inventado.
    """
    document = await read_conversion_document(json_path)
    return None if document is None else (document.text, document.title)


def resolve_title_and_type(document: ConversionResult, title: str | None) -> tuple[str, str]:
    """Resuelve `(title, document_type)` para construir un `DomainDocument`.

    Compartida entre `DomainClassifier.classify()` (Sub-fase A) y
    `ContextBuilder._try_classify_document_with_ai()` (Sub-fase B) — antes cada
    una repetía el mismo fallback por su cuenta (AUDIT_CODE, sesión 2026-09-09).

    Args:
        document: Documento cuyo `markdown_path`/`source_path` usar como fallback.
        title: Título ya leído del `.json` de conversión (`read_conversion_json`),
            o `None` si no lo reportaba.

    Returns:
        `title` tal cual si no era `None`, o el `stem` de `markdown_path`; y la
        extensión de `source_path` en minúsculas sin el punto, o `"desconocido"`.
    """
    resolved_title = title or Path(document.markdown_path or "").stem
    document_type = Path(document.source_path).suffix.lstrip(".").lower() or "desconocido"
    return resolved_title, document_type


class DomainClassifier:
    """Clasifica `ConversionResult` en dominios por reglas, sin IA (Sub-fase A).

    Lee `chunks`/`title` del `.json` que `converter.py` ya genera por documento
    (pensado para RAG) en vez de reparsear el `.md` — decisión documentada en
    `.ai/sessions/2026-09-08-organizacion-documental-contextos/00_REQUEST.md` §2.4.

    Dos modos:

    - **Catálogo** (`candidate_domains` no vacío): solo asigna a uno de esos
      dominios — nunca inventa uno nuevo. El score por dominio es la fracción de
      palabras del slug encontradas en `title`+`chunks`, con un bonus si la
      carpeta contenedora del documento coincide con el slug (señal secundaria
      de ruta, §2.4).
    - **Descubrimiento** (`candidate_domains=None`): sin catálogo, la única señal
      de "evidencia real" disponible es la carpeta contenedora inmediata del
      documento — se convierte en el slug del dominio descubierto.

    Un documento cuyo mejor score queda por debajo de `threshold` (o que no tiene
    los tres artefactos completos) se devuelve como no clasificado — candidato a
    la Sub-fase B, nunca se le asigna un dominio a la fuerza.

    Attributes:
        candidate_domains (list[str] | None): Catálogo de slugs permitidos, o `None` para descubrir.
        threshold (float): Score mínimo (0-1) para clasificar sin pasar a la Sub-fase B.
        whole_words (bool): Comparar por palabras completas en vez de por trozos (`catalog_scores`, 4.1.0).
        logger (logging.Logger): Logger estructurado de la instancia.

    Example:
        >>> import asyncio
        >>> from doc_organize.core.models import ConversionResult
        >>> async def main():
        ...     doc = ConversionResult(
        ...         source_path="/docs/Ciberseguridad/informe.pdf",
        ...         markdown_path="/out/informe.md",
        ...         json_path="/out/informe.json",
        ...         success=True,
        ...     )
        ...     classifier = DomainClassifier()
        ...     classified, unclassified = await classifier.classify([doc])
        ...     return sorted(classified.keys()), unclassified
        >>> asyncio.run(main())  # doctest: +SKIP
        (['ciberseguridad'], [])
    """

    def __init__(self, candidate_domains: list[str] | None = None, threshold: float = _DEFAULT_THRESHOLD, *, whole_words: bool = False) -> None:
        self.whole_words = whole_words
        self.candidate_domains = self._normalize_candidate_domains(candidate_domains)
        self.threshold = threshold
        self.logger = logger

    @staticmethod
    def _normalize_candidate_domains(candidate_domains: list[str] | None) -> list[str] | None:
        """Sanea cada dominio candidato con `_slugify()` antes de aceptarlo.

        Sin esto, un `candidate_domains` recibido tal cual desde una petición
        HTTP acababa como
        `Domain.slug` sin validar, y de ahí directamente en rutas de disco
        (`ContextRegistry._domain_dir`, `Reorganizer.reorganize`,
        `SiteGenerator`) — un valor como `"../../otro-sitio"` podía escapar de
        `project.root_path` si llegaba a "ganar" la clasificación de algún
        documento (AUDIT_CODE, sesión 2026-09-08). `_slugify()` solo conserva
        caracteres de palabra, así que el resultado nunca contiene `/` ni `..`.
        """
        if candidate_domains is None:
            return None
        seen: set[str] = set()
        normalized: list[str] = []
        for raw in candidate_domains:
            slug = DomainClassifier._slugify(raw)
            if slug and slug not in seen:
                seen.add(slug)
                normalized.append(slug)
        return normalized

    async def classify(self, documents: list[ConversionResult]) -> tuple[dict[str, list[DomainDocument]], list[ConversionResult]]:
        """Clasifica `documents` en dominios.

        Returns:
            Tupla `(clasificados, sin_clasificar)`: `clasificados` mapea slug de
            dominio a la lista de `DomainDocument` asignados; `sin_clasificar` son
            los `ConversionResult` cuyo mejor score quedó por debajo de
            `self.threshold`, o a los que les falta algún artefacto — candidatos a
            la Sub-fase B (ver `00_REQUEST.md` §4, Reglas de negocio: nunca se
            reorganiza a medias un documento incompleto).
        """
        classified: dict[str, list[DomainDocument]] = {}
        unclassified: list[ConversionResult] = []

        for document in documents:
            if not document.success or not document.markdown_path or not document.json_path:
                unclassified.append(document)
                continue

            chunks_result = await read_conversion_json(document.json_path)
            if chunks_result is None:
                unclassified.append(document)
                continue
            chunks_text, title = chunks_result
            slug, score = self._best_domain(document, chunks_text, title)

            if slug is None or score < self.threshold:
                unclassified.append(document)
                continue

            resolved_title, document_type = resolve_title_and_type(document, title)
            classified.setdefault(slug, []).append(
                DomainDocument(
                    source_path=document.source_path,
                    markdown_path=document.markdown_path,
                    json_path=document.json_path,
                    images_dir=document.images_dir,
                    title=resolved_title,
                    document_type=document_type,
                    confidence=score,
                    classified_by="rules",
                    rules_domain=slug,
                    rules_confidence=score,
                )
            )

        return classified, unclassified

    def _best_domain(
        self, document: ConversionResult, chunks_text: str, title: str | None, extra_keywords: dict[str, list[str]] | None = None
    ) -> tuple[str | None, float]:
        folder_slug = self._slugify(Path(document.source_path).parent.name)

        if self.candidate_domains:
            return self._best_from_catalog(folder_slug, chunks_text, title, extra_keywords=extra_keywords)
        return (folder_slug, 1.0) if folder_slug else (None, 0.0)

    def _best_from_catalog(
        self, folder_slug: str, chunks_text: str, title: str | None, extra_keywords: dict[str, list[str]] | None = None
    ) -> tuple[str | None, float]:
        haystack = f"{title or ''} {chunks_text}".lower()
        return score_catalog(self.candidate_domains or [], haystack, folder_slug, extra_keywords=extra_keywords, whole_words=self.whole_words)

    def score_domain(
        self, document: ConversionResult, chunks_text: str, title: str | None, *, extra_keywords: dict[str, list[str]] | None = None
    ) -> tuple[str | None, float]:
        """Puntúa `document` contra `self.candidate_domains` (envoltorio público de `_best_domain`).

        Reutilizado por `ContextBuilder._classify_with_manifest` (clasificación de 2 ejes,
        manifiesto de taxonomía) para no depender de un método "privado" de esta clase —
        mismo criterio de puntuación que usa `classify()` internamente, sin duplicarlo.

        Args:
            extra_keywords: Mapa slug saneado -> palabras clave adicionales del manifiesto
                (`TaxonomyEntry.keywords`), sumadas a las derivadas del propio slug
                para ese candidato. `None` (default, usado por `classify()` internamente)
                puntúa solo por las palabras del slug, igual que siempre.
        """
        return self._best_domain(document, chunks_text, title, extra_keywords=extra_keywords)

    def score_candidates(
        self, document: ConversionResult, chunks_text: str, title: str | None, *, extra_keywords: dict[str, list[str]] | None = None
    ) -> list[tuple[str, float]]:
        """La puntuación de cada dominio del catálogo (vacío sin catálogo), con el criterio de `score_domain`."""
        if not self.candidate_domains:
            return []
        folder_slug = self._slugify(Path(document.source_path).parent.name)
        haystack = f"{title or ''} {chunks_text}".lower()
        return catalog_scores(self.candidate_domains, haystack, folder_slug, extra_keywords=extra_keywords, whole_words=self.whole_words)

    @staticmethod
    def _slugify(name: str) -> str:
        return "-".join(_WORD_RE.findall(name.lower()))


def _accent_folding_table() -> dict[int, str]:
    """Letra latina con diacrítico (Latin-1, Latin Extended-A/B y Additional) o ligadura → su forma sin él."""
    table: dict[int, str] = {}
    for start, end in ((0x00C0, 0x0250), (0x1E00, 0x1F00), (0xFB00, 0xFB07)):
        for codepoint in range(start, end):
            character = chr(codepoint)
            base = "".join(part for part in unicodedata.normalize("NFKD", character) if not unicodedata.combining(part))
            if base and base != character:
                table[codepoint] = base
    return table


# `unicodedata.normalize("NFKD")` sobre el texto entero tarda segundos con documentos de varios MB (5,8 s con 10 MB);
# traducir solo las letras latinas con diacrítico tarda una fracción y cubre lo que comparan las reglas.
_ACCENT_FOLDING = _accent_folding_table()


def fold_accents(text: str) -> str:
    """Texto en minúsculas y sin tildes ni diéresis, para comparar palabras clave con el contenido (1.5.0).

    La «ñ» pasa a «n», como cualquier letra latina con diacrítico; las ligaduras («ﬁ») se separan. Otros alfabetos se
    dejan como están.

    Example:
        >>> fold_accents("Gestión de CALIDAD, pingüino, año, ﬁcha")
        'gestion de calidad, pinguino, ano, ficha'
    """
    folded = text.casefold()
    return folded if folded.isascii() else folded.translate(_ACCENT_FOLDING)


def whole_word_text(text: str) -> FoldedText:
    """`text` preparado para buscar palabras o frases completas con `FoldedText.contains` (4.1.0).

    Lo mismo que `FoldedText.of`, pero con `fold_accents`, que no tarda segundos con un documento de varios MB. Los
    términos se pliegan con `whole_word_term`, para que texto y término pasen por lo mismo.

    Example:
        >>> whole_word_text("Conforme a ISO-9001:2015").contains(whole_word_term("ISO 9001"))
        True
    """
    folded = whole_word_term(text)
    return FoldedText(padded=f" {folded} ", words=frozenset(folded.split()))


def whole_word_term(text: str) -> str:
    """Un término plegado para `whole_word_text`: sin tildes ni mayúsculas y con un espacio entre palabras.

    Example:
        >>> whole_word_term("Gestión/Calidad")
        'gestion calidad'
    """
    return _NON_WORD.sub(" ", _COMBINING_MARKS.sub("", fold_accents(text))).strip()


def entry_terms(slug: str, keywords: list[str], *, whole_words: bool = False) -> list[str]:
    """Los términos plegados con los que puntúa una entrada: las palabras de su slug y sus palabras clave.

    Con `whole_words` (4.1.0) las palabras vacías del slug («de», «la», «y»...) no cuentan, salvo que no tenga otras, ni
    las palabras clave sin letras ni dígitos.

    Example:
        >>> entry_terms("seguridad-de-la-informacion", ["SGSI"], whole_words=True)
        ['seguridad', 'informacion', 'sgsi']
    """
    words = slug.replace("-", " ").split()
    if not whole_words:
        return [fold_accents(term) for term in [*words, *(keyword for keyword in keywords if keyword)]]
    folded = [whole_word_term(word) for word in words]
    terms = [word for word in folded if word not in _EMPTY_WORDS] or folded
    return [term for term in [*terms, *map(whole_word_term, keywords)] if term]


def score_catalog(
    catalog: list[str],
    haystack: str,
    folder_slug: str,
    extra_keywords: dict[str, list[str]] | None = None,
    *,
    whole_words: bool = False,
) -> tuple[str | None, float]:
    """Puntúa cada slug de `catalog` contra `haystack` (título+chunks en minúsculas), con
    bonus si coincide con `folder_slug` (señal secundaria de ruta, §2.4 del `00_REQUEST.md`
    original). Desde 1.5.0 compara sin distinguir tildes (`fold_accents`): «gestión» cuenta
    para la palabra clave «gestion» y al revés.

    Extraída de `DomainClassifier._best_from_catalog` para que `MaterialTypeClassifier`
    (segundo eje de clasificación, manifiesto de taxonomía) reutilice el mismo criterio de
    puntuación sin duplicar la fórmula — mismo motivo que llevó a compartir
    `resolve_document_slug_parts` entre `Reorganizer`/`SiteGenerator` (AUDIT_CODE, sesión
    2026-09-09).

    Args:
        extra_keywords: Mapa slug -> palabras clave adicionales (p. ej.
            `TaxonomyEntry.keywords` de un manifiesto de taxonomía), sumadas a las
            derivadas del propio slug para ese candidato antes de puntuar. `None` (default)
            puntúa solo por las palabras del slug — comportamiento sin cambios para
            `DomainClassifier._best_from_catalog` (AUDIT_CODE, sesión de manifiesto de
            taxonomía: antes de esto, `keywords` del manifiesto se leía pero nunca se usaba).
        whole_words: Como en `catalog_scores`.

    Returns:
        `(slug, score)` del mejor candidato de `catalog`, o `(None, 0.0)` si `catalog` está
        vacío o ninguna palabra de ningún slug (ni sus `extra_keywords`) aparece en `haystack`.
    """
    best_slug: str | None = None
    best_score = 0.0
    for slug, score in catalog_scores(catalog, haystack, folder_slug, extra_keywords, whole_words=whole_words):
        if score > best_score:  # estricto: en empate gana el primero del catálogo
            best_slug, best_score = slug, score
    return best_slug, best_score


def catalog_scores(
    catalog: list[str],
    haystack: str,
    folder_slug: str,
    extra_keywords: dict[str, list[str]] | None = None,
    *,
    whole_words: bool = False,
) -> list[tuple[str, float]]:
    """La puntuación de **cada** slug de `catalog` (en su orden), con el criterio de `score_catalog`, que se queda con la
    mejor. Para ver empates y casi empates entre entradas (`check_taxonomy_rules`, 2.0.0).

    Por defecto busca trozos de texto: «calidad» encaja en «localidad». Con `whole_words` (4.1.0) solo cuentan palabras o
    frases completas, sin las palabras vacías del slug (`entry_terms`); a cambio, un plural ya no encaja con su singular.

    Example:
        >>> catalog_scores(["calidad", "seguridad-informacion"], "manual de calidad y seguridad", "")
        [('calidad', 1.0), ('seguridad-informacion', 0.5)]
        >>> catalog_scores(["calidad"], "vecinos de la localidad", "")
        [('calidad', 1.0)]
        >>> catalog_scores(["calidad"], "vecinos de la localidad", "", whole_words=True)
        [('calidad', 0.0)]
    """
    text = whole_word_text(haystack) if whole_words else None
    haystack = fold_accents(haystack) if text is None else ""
    folder = fold_accents(folder_slug)
    scores = []
    for slug in catalog:
        terms = entry_terms(slug, (extra_keywords or {}).get(slug, []), whole_words=whole_words)
        if not terms:
            continue
        hits = sum(1 for term in terms if (term in haystack if text is None else text.contains(term)))
        score = hits / len(terms)
        if folder and fold_accents(slug) == folder:
            score = min(1.0, score + _PATH_SIGNAL_BONUS)
        scores.append((slug, score))
    return scores


class MaterialTypeClassifier:
    """Clasifica documentos por tipo de material de origen (segundo eje, manifiesto de taxonomía).

    Mismo algoritmo de puntuación que `DomainClassifier` en modo catálogo (`score_catalog`),
    aplicado al catálogo `material_types` de un `TaxonomyManifest` — nunca inventa un tipo
    fuera de ese catálogo. A diferencia de `DomainClassifier`, no tiene modo "descubrimiento":
    un manifiesto siempre declara su catálogo de tipos de material explícitamente.

    Attributes:
        material_types (list[str]): Catálogo de slugs de tipo de material permitidos (saneados).
        threshold (float): Score mínimo (0-1) para clasificar; por debajo, `classify_text()` devuelve `None`.
        whole_words (bool): Comparar por palabras completas en vez de por trozos (`catalog_scores`, 4.1.0).
        logger (logging.Logger): Logger estructurado de la instancia.

    Example:
        >>> classifier = MaterialTypeClassifier(["normativa", "procedimiento"])
        >>> slug, score = classifier.classify_text(title="Política de calidad", chunks_text="normativa ISO 9001 vigente")
        >>> slug
        'normativa'
    """

    def __init__(self, material_types: list[str], threshold: float = _DEFAULT_THRESHOLD, *, whole_words: bool = False) -> None:
        self.whole_words = whole_words
        self.material_types = self._normalize(material_types)
        self.threshold = threshold
        self.logger = logger

    def classify_text(self, *, title: str | None, chunks_text: str, extra_keywords: dict[str, list[str]] | None = None) -> tuple[str | None, float]:
        """Puntúa `title`/`chunks_text` contra `self.material_types`.

        Args:
            extra_keywords: Mapa slug saneado -> palabras clave adicionales del manifiesto
                (`TaxonomyEntry.keywords`), ver `domain_classifier.score_catalog()`.

        Returns:
            `(slug, score)` — `slug` es `None` si el mejor score queda por debajo de
            `self.threshold` (el llamador decide qué hacer: en `ContextBuilder`, se asigna
            el placeholder `sin-clasificar` en vez de excluir el documento).
        """
        haystack = f"{title or ''} {chunks_text}".lower()
        slug, score = score_catalog(self.material_types, haystack, folder_slug="", extra_keywords=extra_keywords, whole_words=self.whole_words)
        return (slug, score) if slug is not None and score >= self.threshold else (None, score)

    def score_candidates(self, *, title: str | None, chunks_text: str, extra_keywords: dict[str, list[str]] | None = None) -> list[tuple[str, float]]:
        """La puntuación de cada tipo de material, con el criterio de `classify_text`."""
        haystack = f"{title or ''} {chunks_text}".lower()
        return catalog_scores(self.material_types, haystack, folder_slug="", extra_keywords=extra_keywords, whole_words=self.whole_words)

    @staticmethod
    def _normalize(material_types: list[str]) -> list[str]:
        # Mismo saneado que `DomainClassifier._normalize_candidate_domains`: un slug de tipo
        # de material también acaba como segmento de carpeta física
        # (`reorganizer.py::resolve_document_slug_parts`), así que necesita la misma
        # protección contra segmentos maliciosos (p. ej. "../otro-sitio").
        seen: set[str] = set()
        normalized: list[str] = []
        for raw in material_types:
            slug = DomainClassifier._slugify(raw)
            if slug and slug not in seen:
                seen.add(slug)
                normalized.append(slug)
        return normalized


__all__ = [
    "DomainClassifier",
    "KeywordMatch",
    "MaterialTypeClassifier",
    "catalog_scores",
    "read_conversion_json",
    "resolve_title_and_type",
    "score_catalog",
]
