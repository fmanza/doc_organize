"""
Conversion de documentos a Markdown + JSON via Docling (REQ-003).
"""

import asyncio
import json
import math
import re
import shutil
import time
import uuid

from collections.abc import Sequence
from contextlib import nullcontext
from functools import partial
from pathlib import Path
from typing import Any, Literal, NamedTuple, Self, cast

from docling.datamodel.base_models import FormatToExtensions, InputFormat
from docling.datamodel.pipeline_options import EasyOcrOptions, OcrOptions, PdfPipelineOptions, RapidOcrOptions, smolvlm_picture_description
from docling.datamodel.settings import settings as docling_settings
from docling.document_converter import DocumentConverter as DoclingConverter, ImageFormatOption, PdfFormatOption
from docling_core.transforms.chunker.doc_chunk import DocChunk
from docling_core.transforms.chunker.hierarchical_chunker import HierarchicalChunker
from docling_core.types.doc.base import ImageRefMode
from docling_core.types.doc.document import DoclingDocument
from docling_core.types.doc.items.node import DocItem
from docling_core.types.doc.items.picture.picture import PictureItem
from docling_core.types.doc.items.table.table import TableItem

from doc_organize import __version__
from doc_organize.converter.conversion_format import (
    FORMAT_VERSION,
    ChunkSerializerProvider,
    ConversionOutcome,
    PictureDescription,
    clean_chunk_text,
    confidence_block,
    conversion_outcome,
    document_title,
    mark_descriptions_for_markdown,
    package_version,
    page_inventory,
    page_marked_markdown,
    picture_descriptions,
    posix_image_links,
    sha256_hex,
    sheet_name,
    split_markdown_table,
    table_ordinals,
    unique_labels,
    utc_now_iso,
    with_saved_pictures,
)
from doc_organize.core.exceptions import ConversionError, ModelsNotAvailableError
from doc_organize.core.models import MAX_IMAGES_SCALE, ConversionResult, DocumentMetadata, OcrBackend, OcrEngine
from doc_organize.core.models.scan import validate_ocr_options
from doc_organize.projects.layout import relative_source_path, resolve_images_dir, resolve_output_paths
from doc_organize.utils.atomic_write import write_text_atomic
from doc_organize.utils.logging import get_logger
from doc_organize.utils.office_detector import detect_office_status

_BYTES_PER_MB = 1_048_576

#: Extensiones que Docling convierte con el pipeline PDF/imagen, el único que usa modelos (layout, tablas, OCR).
_MODEL_PIPELINE_EXTENSIONS = frozenset(FormatToExtensions[InputFormat.PDF] + FormatToExtensions[InputFormat.IMAGE])

#: Comienzo del error de un documento que supera `max_pages` o `max_file_size_mb` (3.6.0). El escaneo lo usa para no
#: sumarle intentos fallidos: al subir el límite, el siguiente escaneo lo convierte.
INPUT_LIMIT_ERROR_PREFIX = "Supera el límite de entrada"

#: Margen mínimo (segundos) de la espera externa sobre el límite que ya aplica Docling a PDF e imágenes: carga de los
#: modelos la primera vez y parada ordenada de sus hilos.
_WATCHDOG_MARGIN_S = 60.0

_PAGE_LIMIT_MESSAGE = re.compile(r"Document has (\d+) pages, exceeding the max_num_pages limit")


class _Mode(NamedTuple):
    """Modo de conversión, clave de los convertidores de Docling y de sus opciones."""

    use_ocr: bool = False
    use_gpu: bool = False
    extract_images: bool = False
    use_picture_description: bool = False
    #: 1.0 sin extraer imágenes, donde no cuenta (G60).
    images_scale: float = 1.0
    #: Límite de tiempo que aplica Docling (3.6.0); `None` fuera de PDF e imágenes, donde lo aplica la espera externa.
    document_timeout_s: float | None = None
    ocr_engine: OcrEngine | None = None
    ocr_backend: OcrBackend | None = None
    ocr_batch_size: int | None = None


class DocumentConverter:
    """Convierte documentos a Markdown + JSON usando Docling (REQ-003).

    Guarda salida dual (`<nombre>.md` + `<nombre>.json`) manteniendo la
    estructura de directorios original bajo `output_dir`. El `.json` esta
    pensado para consumo por IA (RAG/embeddings), no como export de layout:
    en vez del arbol completo de Docling (con bounding boxes, coordenadas y
    referencias internas — ruido de formato irrelevante para un LLM), usa
    `HierarchicalChunker` (sin dependencias de tokenizer/descarga de modelo)
    para trocear el documento en chunks por seccion, cada uno con su texto,
    la ruta de encabezados (`headings`) y las paginas de origen. La metadata
    propia de doc_organize (hash, tamano, fecha, ocr_required) va en el nivel
    raiz del mismo fichero, junto a la lista `chunks`. Los errores de
    conversion se capturan y se devuelven en `ConversionResult.error`, sin
    interrumpir el resto de un batch (responsabilidad del llamante).

    La deteccion de `ocr_required` (REQ-004) se basa en
    `result.confidence.parse_score` siendo `NaN` — señal confirmada
    empiricamente con un spike real (ver `doclink_extractor_plan.md` §2.4):
    un documento sin capa de texto nativa no tiene `parse_score`, tenga o
    no OCR aplicado en esa misma pasada. Como el global descarta las paginas
    `NaN`, tambien se marca si alguna pagina de `confidence.pages` lo es (PDF
    mixto con paginas escaneadas).

    Los modelos de Docling (layout, tablas, OCR) se descargan la primera vez que se usan, salvo que se indique
    `artifacts_path` (carpeta con los modelos ya descargados, p. ej. con `docling-tools models download`): entonces
    Docling solo los lee de ahí. Con `allow_model_downloads=False` esa carpeta es obligatoria (la indicada o
    `DOCLING_ARTIFACTS_PATH`) y, si falta un modelo, `convert_document` lanza `ModelsNotAvailableError` en vez de
    marcar cada documento como fallido (L-10b, G17).

    Attributes:
        logger (logging.Logger): Logger estructurado de la instancia.
        artifacts_path (Path | None): Carpeta de modelos de Docling, si se indicó.
        allow_model_downloads (bool): Si Docling puede descargar los modelos que falten.

    Example:
        >>> import asyncio
        >>> from pathlib import Path
        >>> async def main():
        ...     async with DocumentConverter(artifacts_path=Path("/modelos"), allow_model_downloads=False) as converter:
        ...         result = await converter.convert_document(doc, Path("./Conversión"))
        >>> asyncio.run(main())  # doctest: +SKIP
    """

    # El Example de arriba se marca +SKIP deliberadamente (AUDIT_CODE, sesión
    # 2026-09-03/04): `convert_document()` necesita un documento real parseable
    # por Docling (carga de modelos incluida) para no fallar -- igual que los
    # tests reales de este módulo, marcados `@pytest.mark.slow` y excluidos de
    # la matriz rápida de CI. Convertir esto en un ejemplo runnable exigiría la
    # misma máquina pesada, en cada job de `pytest --doctest-modules`, solo
    # para un docstring.

    def __init__(self, *, artifacts_path: Path | str | None = None, allow_model_downloads: bool = True) -> None:
        self.logger = get_logger(__name__)
        self.artifacts_path = Path(artifacts_path).expanduser() if artifacts_path is not None else None
        self.allow_model_downloads = allow_model_downloads
        self._docling_by_mode: dict[_Mode, DoclingConverter] | None = None
        self._initialized_modes: set[_Mode] = set()
        self._pipeline_options: dict[_Mode, PdfPipelineOptions] = {}
        self._chunker: HierarchicalChunker | None = None
        self._plain_chunker: HierarchicalChunker | None = None

    async def __aenter__(self) -> Self:
        self._docling_by_mode = {}
        # Tablas en Markdown con cabecera y sin descripciones automáticas en el texto (formato 2, L-24/L-25); el
        # segundo, para cuando no se aplicó la descripción de imágenes (`meta.description` es entonces del documento).
        self._chunker = HierarchicalChunker(serializer_provider=ChunkSerializerProvider())
        self._plain_chunker = HierarchicalChunker(serializer_provider=ChunkSerializerProvider(separate_descriptions=False))
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        self._docling_by_mode = None
        self._initialized_modes = set()
        self._chunker = None
        self._plain_chunker = None

    def _get_docling(
        self,
        use_ocr: bool,
        use_gpu: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        images_scale: float = 1.0,
        **mode_options: Any,
    ) -> DoclingConverter:
        if self._docling_by_mode is None:
            raise ConversionError("DocumentConverter debe usarse como context manager async ('async with').")

        key = self._mode(use_ocr, use_gpu, extract_images, use_picture_description, images_scale, **mode_options)
        if key not in self._docling_by_mode:
            options = PdfPipelineOptions()
            options.do_ocr = use_ocr
            if self.artifacts_path is not None:
                options.artifacts_path = self.artifacts_path
            if key.document_timeout_s is not None:
                # Docling corta entre lotes, conserva las páginas hechas y no deja hilos trabajando (3.6.0).
                options.document_timeout = key.document_timeout_s
            if use_ocr:
                ocr_options = self._ocr_options(key)
                if ocr_options is not None:
                    options.ocr_options = ocr_options
                if key.ocr_batch_size is not None:
                    options.ocr_batch_size = key.ocr_batch_size
            if extract_images:
                options.generate_picture_images = True
                # Solo aquí (G60): el preprocesado renderiza cada página también a esta escala, aunque no se guarde
                # ninguna imagen, así que fuera de `extract_images` encarecería todos los PDF sin ningún efecto.
                if key.images_scale != 1.0:
                    options.images_scale = key.images_scale
            if use_picture_description:
                # smolvlm_picture_description (HuggingFaceTB/SmolVLM-256M-Instruct) en vez
                # del preset granite: mismo patron que EasyOCR/RapidOCR, se prioriza el
                # modelo local mas ligero por defecto (AUDIT_PLAN "soporte de formatos
                # docling"). Solo tiene efecto en InputFormat.PDF/IMAGE (StandardPdfPipeline,
                # unicos formatos configurados abajo con estas `options`) — el resto de
                # formatos (SimplePipeline) lo ignora sin fallar, ver `convert_document`.
                options.do_picture_description = True
                options.picture_description_options = smolvlm_picture_description
            # InputFormat.IMAGE tambien usa StandardPdfPipeline (igual que PDF); sin
            # configurarlo aqui, docling aplicaba sus PdfPipelineOptions() por defecto
            # (do_ocr=True) para imagenes sueltas, ignorando el `use_ocr` del llamante.
            # ImageFormatOption (no PdfFormatOption) para IMAGE: comparte pipeline_cls
            # (StandardPdfPipeline) pero su backend por defecto es ImageDocumentBackend,
            # no el de PDF — reutilizar PdfFormatOption ahi esta deprecado en docling.
            self._pipeline_options[key] = options
            self._docling_by_mode[key] = DoclingConverter(
                format_options={
                    InputFormat.PDF: PdfFormatOption(pipeline_options=options),
                    InputFormat.IMAGE: ImageFormatOption(pipeline_options=options),
                }
            )
        return self._docling_by_mode[key]

    @staticmethod
    def _ocr_options(mode: _Mode) -> OcrOptions | None:
        """Opciones de OCR de Docling para `mode`; `None` deja las suyas (elige el motor según lo instalado).

        Sin `ocr_engine`, lo de siempre: con `use_gpu`, EasyOCR en la GPU; sin ella, lo que elija Docling (RapidOCR con
        onnxruntime si está instalado). RapidOCR también puede usar la GPU, según el backend: el dispositivo lo decide
        Docling (`DOCLING_DEVICE`), no `use_gpu`.
        """
        if mode.ocr_engine == "rapidocr":
            return RapidOcrOptions(backend=mode.ocr_backend) if mode.ocr_backend is not None else RapidOcrOptions()
        if mode.ocr_engine == "easyocr" or (mode.ocr_engine is None and mode.use_gpu):
            return EasyOcrOptions(use_gpu=mode.use_gpu)
        return None

    @staticmethod
    def _mode(
        use_ocr: bool,
        use_gpu: bool,
        extract_images: bool,
        use_picture_description: bool,
        images_scale: float,
        *,
        document_timeout_s: float | None = None,
        ocr_engine: OcrEngine | None = None,
        ocr_backend: OcrBackend | None = None,
        ocr_batch_size: int | None = None,
    ) -> _Mode:
        """Clave del modo de conversión: sin `extract_images` no cuenta la escala (G60), ni sin OCR sus opciones."""
        return _Mode(
            use_ocr=use_ocr,
            use_gpu=use_gpu,
            extract_images=extract_images,
            use_picture_description=use_picture_description,
            images_scale=images_scale if extract_images else 1.0,
            document_timeout_s=document_timeout_s,
            ocr_engine=ocr_engine if use_ocr else None,
            ocr_backend=ocr_backend if use_ocr else None,
            ocr_batch_size=ocr_batch_size if use_ocr else None,
        )

    async def _ensure_models(self, docling_converter: DoclingConverter, key: _Mode, extension: str) -> None:
        """Con descargas prohibidas, carga los modelos del pipeline PDF/imagen antes del primer documento (L-10b).

        Un modelo que falta se detecta aquí, una vez por modo, como `ModelsNotAvailableError` (que se propaga), y no
        como un error repetido en cada documento. El resto de formatos (Word, HTML…) no usa modelos y no se comprueba.
        """
        if self.allow_model_downloads or extension not in _MODEL_PIPELINE_EXTENSIONS or key in self._initialized_modes:
            return
        folder = self.artifacts_path or docling_settings.artifacts_path
        if folder is None:
            raise ModelsNotAvailableError(
                "Las descargas de modelos están prohibidas y no hay carpeta de modelos: indica `artifacts_path` "
                "(o DOCLING_ARTIFACTS_PATH) con los modelos descargados (`docling-tools models download`)."
            )
        try:
            await asyncio.to_thread(docling_converter.initialize_pipeline, InputFormat.PDF)
        except Exception as exc:  # Docling lanza RuntimeError, FileNotFoundError u OSError según el modelo
            raise ModelsNotAvailableError(f"Faltan modelos de Docling en '{folder}' y las descargas están prohibidas: {exc}") from exc
        self._initialized_modes.add(key)

    async def convert_document(
        self,
        source_doc: DocumentMetadata,
        output_dir: Path,
        use_ocr: bool = False,
        use_gpu: bool = False,
        extract_images: bool = False,
        use_picture_description: bool = False,
        scan_roots: Sequence[str] = (),
        *,
        include_root_name: bool = False,
        json_source_path: Literal["relative", "absolute"] = "relative",
        timeout_s: float | None = None,
        ocr_trigger: Literal["requested", "ocr_required"] = "requested",
        page_markers: bool = False,
        images_scale: float = 1.0,
        include_extension: bool = False,
        max_pages: int | None = None,
        max_file_size_mb: int | None = None,
        ocr_engine: OcrEngine | None = None,
        ocr_backend: OcrBackend | None = None,
        ocr_batch_size: int | None = None,
    ) -> ConversionResult:
        """Convierte `source_doc` a Markdown + JSON bajo `output_dir`.

        Args:
            source_doc: Metadata del documento a convertir (ya escaneado y con hash).
            output_dir: Carpeta raiz de salida (`Conversión/`); se replica la
                estructura de directorios original del documento debajo de ella.
            use_ocr: Si `True`, activa OCR en Docling para este documento.
            use_gpu: Si `True` (y `use_ocr=True`), usa un motor OCR acelerado
                por GPU (EasyOCR) en vez del motor CPU por defecto (RapidOCR).
            extract_images: Si `True`, extrae las imagenes embebidas a
                `<carpeta_salida>/img/<stem>/` y el `.md` las referencia con rutas
                relativas (`ImageRefMode.REFERENCED`) en vez del placeholder
                `<!-- image -->` por defecto. Solo tiene efecto real en documentos
                que usan el pipeline PDF/imagen; el resto de formatos no generan
                imagenes extraibles de la misma forma. Por defecto `False`: cambia
                el formato del `.md` de salida respecto al comportamiento previo,
                asi que es opt-in explicito, no automatico.
            use_picture_description: Si `True`, genera una descripcion textual de
                cada imagen (modelo local `smolvlm_picture_description`) incluida
                en el `.json` de salida — pensado para RAG. Solo tiene efecto en
                documentos PDF/imagen (`StandardPdfPipeline`); se acepta sin error
                para el resto de formatos, pero no hace nada (ver
                `ConversionResult.picture_description_applied`). Coste real no
                trivial: descarga del modelo en el primer uso y latencia de
                inferencia por imagen.
            scan_roots: Carpetas raiz que el usuario indico al escanear (p.ej.
                `clean_paths` de `ScanCommand`). Se usan solo para calcular donde
                cuelga `source_doc.full_path` y replicar esa jerarquia relativa
                bajo `output_dir` (ver `resolve_output_paths`) -- nunca la ruta
                absoluta completa del disco de origen. Vacio por defecto: sin
                ninguna raiz conocida, la salida se aplana a `output_dir/<stem>`.
            include_root_name: Antepone el nombre de la raiz a la ruta de salida
                (ver `resolve_output_paths`, L-10c). Por defecto `False`.
            json_source_path: `source_path` del `.json`: `"relative"` (por defecto
                desde 0.12.0, ruta relativa a la raiz escaneada, sin rutas del
                servidor, G23) o `"absolute"` (la ruta completa, como antes).
            timeout_s: Segundos maximos para que Docling convierta el documento
                (G11, 1.1.0). `None` (por defecto): sin limite. En PDF e imagenes lo
                aplica Docling (3.6.0): para, y las paginas hechas se guardan con
                `partial=True`; si no dio tiempo a ninguna, es un error. No cuenta la
                carga de los modelos. En el resto de formatos, y si Docling no para a
                tiempo, el resultado es un error y no se escribe salida: el hilo de
                Docling no se puede interrumpir y sigue en segundo plano, asi que el
                convertidor de ese modo se descarta y el siguiente documento usa otro.
            ocr_trigger: Por qué se pide el OCR, para el bloque `conversion` del `.json` (2.17.0, L-23):
                `"requested"` (por defecto, lo pidió quien llama) u `"ocr_required"` (segundo pase automático porque
                la primera conversión dio `ocr_required`, lo que hace `OCRScheduler`). No cambia la conversión.
            page_markers: Si `True`, el `.md` lleva una línea `<!-- page: N -->` (entre líneas en blanco) delante del
                primer bloque de cada página N (G58, 3.3.0). Solo en los formatos con páginas: PDF, imágenes,
                PowerPoint (una por diapositiva) y Excel (una por hoja). Un bloque que cruza de página no se parte, y
                una página sin contenido no lleva marcador. Por defecto `False`: el `.md` de siempre.
            images_scale: Escala de las imágenes extraídas de PDF e imágenes (G60, 3.3.0): 1.0 (por defecto) son
                72 ppp; 2.0, el doble de resolución. Solo cuenta con `extract_images=True`. Entre 0 (excluido) y
                `MAX_IMAGES_SCALE` (4.0).
            include_extension: Conserva la extensión en el nombre de la salida (`acta.pdf.md`; 3.6.0, ver
                `resolve_output_paths`), para que `acta.pdf` y `acta.docx` no vayan a la misma. Por defecto `False`.
            max_pages: Páginas máximas (diapositivas en PowerPoint, hojas en Excel) del documento (3.6.0); con más, es
                un error y no se convierte nada. `None` (por defecto): sin límite.
            max_file_size_mb: Tamaño máximo en MB (de 1 048 576 bytes) del documento (3.6.0); por encima, es un error y
                ni se abre. `None` (por defecto): sin límite.
            ocr_engine: Motor de OCR (3.6.0): `"rapidocr"`, `"easyocr"` o `"auto"` (el que elija Docling). `None` (por
                defecto): EasyOCR con `use_gpu`; sin ella, `"auto"`.
            ocr_backend: Backend de RapidOCR (3.6.0); exige `ocr_engine="rapidocr"` y tenerlo instalado.
            ocr_batch_size: Páginas por lote del OCR (3.6.0). `None`: el valor de Docling.

        Returns:
            ConversionResult con las rutas de salida, si tuvo exito, y si el
            documento requiere OCR (para REQ-004). Con `partial=True` (3.6.0) hay
            salida, pero incompleta: `partial_reason` dice que paginas faltan.

        Raises:
            ModelsNotAvailableError: `allow_model_downloads=False` y faltan modelos
                de Docling (se comprueba con el primer PDF/imagen de cada modo).
            ValueError: `images_scale` fuera de rango, u opciones de OCR que no se pueden combinar.
        """
        if not 0 < images_scale <= MAX_IMAGES_SCALE:
            raise ValueError(f"images_scale debe ser mayor que 0 y como mucho {MAX_IMAGES_SCALE:g}: {images_scale!r}")
        validate_ocr_options(ocr_engine, ocr_backend, ocr_batch_size)
        start = time.monotonic()

        if max_file_size_mb is not None and source_doc.size_bytes > max_file_size_mb * _BYTES_PER_MB:
            size_mb = source_doc.size_bytes / _BYTES_PER_MB
            error = f"{INPUT_LIMIT_ERROR_PREFIX}: el documento ocupa {size_mb:.1f} MB y el máximo es {max_file_size_mb} MB"
            self.logger.warning("No se convierte '%s': %s", source_doc.full_path, error)
            return self._failed(source_doc, error, start)

        # Corte temprano para .xls: Docling delega en LibreOffice (binario
        # externo, no instalado via pip) la conversion a .xlsx antes de poder
        # parsearlo, y sin el en el PATH esa conversion falla siempre (nunca
        # es un problema transitorio del documento). Sin este corte, cada .xls
        # agota los reintentos automaticos con el mismo mensaje generico de
        # Docling (bug real: sesion 2026-09-16).
        if source_doc.extension == "xls":
            office_status = detect_office_status()
            if not office_status.libreoffice_installed:
                self.logger.warning("Omitiendo conversion de '%s': %s", source_doc.full_path, office_status.instructions)
                return self._failed(source_doc, office_status.instructions or "LibreOffice no está instalado", start)

        output_dir = Path(output_dir)
        # _get_docling() valida el uso como context manager; ese error de programacion
        # se propaga (no se atrapa como fallo de conversion de este documento).
        mode_options: dict[str, Any] = {
            "document_timeout_s": timeout_s if source_doc.extension in _MODEL_PIPELINE_EXTENSIONS else None,
            "ocr_engine": ocr_engine,
            "ocr_backend": ocr_backend,
            "ocr_batch_size": ocr_batch_size,
        }
        mode = self._mode(use_ocr, use_gpu, extract_images, use_picture_description, images_scale, **mode_options)
        docling_converter = self._get_docling(use_ocr, use_gpu, extract_images, use_picture_description, images_scale, **mode_options)
        await self._ensure_models(docling_converter, mode, source_doc.extension)

        try:
            docling_result = await self._run_docling(docling_converter, source_doc.full_path, mode, timeout_s, max_pages)
            outcome = conversion_outcome(docling_result)
            if outcome.nothing_converted:
                raise TimeoutError(_timeout_message(timeout_s)) if outcome.timed_out else ConversionError(outcome.reason or "Sin páginas convertidas")
            ocr_required = self._needs_ocr(docling_result, outcome.missing_pages)
            # do_picture_description solo se configura para InputFormat.PDF/IMAGE en
            # _get_docling (StandardPdfPipeline) — el resto de formatos usan SimplePipeline,
            # que no tiene ese paso, asi que el flag pedido por el llamante no tuvo efecto.
            picture_description_applied = use_picture_description and docling_result.input.format in (InputFormat.PDF, InputFormat.IMAGE)
            markdown_path, json_path, images_dir = await self._write_outputs(
                source_doc,
                docling_result,
                output_dir,
                ocr_required,
                extract_images,
                picture_description_applied,
                scan_roots,
                include_root_name=include_root_name,
                json_source_path=json_source_path,
                mode=mode,
                ocr_trigger=ocr_trigger,
                page_markers=page_markers,
                include_extension=include_extension,
                outcome=outcome,
            )
        # Excepcion amplia deliberada: cualquier fallo de conversion o de escritura de
        # salida (incluida la limpieza de img/<stem>/, AUDIT_CODE) se reporta en
        # ConversionResult (success=False), nunca se relanza — un documento bloqueado
        # (fichero en uso, permiso denegado) no debe abortar el resto del batch.
        except Exception as exc:
            # str(exc) puede ser "" (excepciones sin mensaje, p.ej. algunas fallas
            # internas de bs4/lxml al parsear HTML grande/patologico) -- sin el
            # fallback, el documento queda marcado ERROR sin ninguna pista visible
            # para el usuario (bug real, informe ZAP, sesion 2026-09-05).
            # exc_info=True para que el traceback completo quede en el log aunque
            # el mensaje de usuario (`error=`) tenga que recurrir al fallback.
            if isinstance(exc, MemoryError):
                # MemoryError nunca lleva mensaje propio -- se muestra el tamano del
                # documento (correlacion, no causa cierta: tambien puede deberse a
                # presion de memoria del sistema en ese instante) como pista util en
                # vez del fallback generico (bug real: informe ZAP de ~60 MB, sesion
                # 2026-09-05).
                size_mb = source_doc.size_bytes / _BYTES_PER_MB
                error_message = f"Memoria insuficiente durante la conversion (documento de {size_mb:.1f} MB)"
            elif max_pages is not None and (page_limit := _PAGE_LIMIT_MESSAGE.search(str(exc))):
                error_message = f"{INPUT_LIMIT_ERROR_PREFIX}: el documento tiene {page_limit[1]} páginas y el máximo es {max_pages}"
            else:
                error_message = str(exc) or f"{type(exc).__name__} sin mensaje de error"
                cause_hint = self._root_cause_hint(exc, error_message)
                if cause_hint:
                    error_message = f"{error_message} (causa: {cause_hint})"
            self.logger.warning("Error convirtiendo '%s': %s", source_doc.full_path, error_message, exc_info=True)
            return self._failed(source_doc, error_message, start)

        duration = time.monotonic() - start
        if outcome.partial:
            self.logger.warning("Conversión parcial de '%s': %s", source_doc.full_path, outcome.reason)
        self.logger.info("Convertido '%s' en %.2fs (ocr_required=%s)", source_doc.full_path, duration, ocr_required)
        return ConversionResult(
            source_path=source_doc.full_path,
            markdown_path=str(markdown_path),
            json_path=str(json_path),
            success=True,
            error=None,
            ocr_required=ocr_required,
            duration_seconds=duration,
            images_dir=str(images_dir) if images_dir else None,
            picture_description_applied=picture_description_applied,
            partial=outcome.partial,
            partial_reason=outcome.reason if outcome.partial else None,
        )

    @staticmethod
    def _failed(source_doc: DocumentMetadata, error: str, start: float) -> ConversionResult:
        """El resultado de un documento que no se convirtió, sin ninguna salida."""
        return ConversionResult(source_path=source_doc.full_path, success=False, error=error, duration_seconds=time.monotonic() - start)

    async def _run_docling(
        self, docling_converter: DoclingConverter, full_path: str, key: _Mode, timeout_s: float | None, max_pages: int | None = None
    ) -> Any:
        """`docling_converter.convert(full_path)` en un hilo, con limite de tiempo opcional (G11).

        Si el límite ya lo aplica Docling (`key.document_timeout_s`), la espera externa es solo una red de seguridad y
        lleva un margen. `asyncio.wait` en vez de `wait_for` para no confundir un `TimeoutError` lanzado por el propio
        Docling con el limite de tiempo.

        Raises:
            TimeoutError: Se supero `timeout_s`; el convertidor de `key` se descarta.
        """
        convert = (
            partial(docling_converter.convert, full_path, max_num_pages=max_pages)
            if max_pages is not None
            else partial(docling_converter.convert, full_path)
        )
        if timeout_s is None:
            return await asyncio.to_thread(convert)
        wait_s = timeout_s if key.document_timeout_s is None else timeout_s + max(_WATCHDOG_MARGIN_S, timeout_s)
        task = asyncio.ensure_future(asyncio.to_thread(convert))
        try:
            done, _pending = await asyncio.wait({task}, timeout=wait_s)
        except BaseException:
            task.cancel()
            raise
        if not done:
            task.cancel()  # deja de esperarlo; el hilo sigue hasta terminar y su resultado se pierde
            if self._docling_by_mode is not None:
                self._docling_by_mode.pop(key, None)
            self._initialized_modes.discard(key)
            raise TimeoutError(_timeout_message(timeout_s))
        return task.result()

    @staticmethod
    def resolve_output_paths(
        full_path: str, output_dir: Path, scan_roots: Sequence[str] = (), *, include_root_name: bool = False, include_extension: bool = False
    ) -> tuple[Path, Path]:
        """Alias de `doc_organize.projects.layout.resolve_output_paths` (movida en 0.12.0 a un módulo sin Docling, G20)."""
        return resolve_output_paths(full_path, output_dir, scan_roots, include_root_name=include_root_name, include_extension=include_extension)

    @staticmethod
    def resolve_images_dir(markdown_path: Path) -> Path:
        """Alias de `doc_organize.projects.layout.resolve_images_dir` (movida en 0.12.0, G20)."""
        return resolve_images_dir(markdown_path)

    async def _write_outputs(
        self,
        source_doc: DocumentMetadata,
        # Any: objeto real de Docling (ConversionResult) -- `docling.*` tiene
        # `follow_imports = "skip"` en mypy (pyproject.toml).
        docling_result: Any,
        output_dir: Path,
        ocr_required: bool,
        extract_images: bool,
        picture_description_applied: bool,
        scan_roots: Sequence[str] = (),
        *,
        include_root_name: bool = False,
        json_source_path: Literal["relative", "absolute"] = "relative",
        mode: _Mode,
        ocr_trigger: Literal["requested", "ocr_required"] = "requested",
        page_markers: bool = False,
        include_extension: bool = False,
        outcome: ConversionOutcome,
    ) -> tuple[Path, Path, Path | None]:
        markdown_path, json_path = resolve_output_paths(
            source_doc.full_path, output_dir, scan_roots, include_root_name=include_root_name, include_extension=include_extension
        )
        await asyncio.to_thread(markdown_path.parent.mkdir, parents=True, exist_ok=True)
        document = docling_result.document
        description_model = self._picture_description_model() if picture_description_applied else None
        # Los fragmentos se construyen antes de escribir el Markdown, que rotula temporalmente las descripciones.
        chunks = await asyncio.to_thread(self._build_chunks, document, picture_description_applied, description_model)

        images_dir: Path | None = None
        if extract_images:
            # Relativo (no absoluto): `DoclingDocument._get_output_paths` resuelve un
            # artifacts_dir relativo contra `markdown_path.parent` y genera referencias
            # relativas en el .md ("img/<stem>/imagen.png"); uno absoluto produciria
            # rutas absolutas no portables. Se namespacea por `stem` (no una carpeta
            # "img" compartida a secas) para que dos documentos distintos convertidos en
            # el mismo `output_dir` no se pisen las imagenes entre si.
            relative_images_dir = Path("img") / markdown_path.stem
            absolute_images_dir = resolve_images_dir(markdown_path)
            # Se borra ANTES de escribir (AUDIT_CODE): `save_as_markdown` solo hace
            # `mkdir(exist_ok=True)`, nunca limpia el directorio previo, y Docling nombra
            # cada imagen con un sufijo de hash de contenido — una reconversion con
            # imagenes distintas (documento editado, o el segundo pase de OCR
            # reconvirtiendo tras el primero) ACUMULARIA ficheros obsoletos en vez de
            # sobrescribirlos, y `_finalize_images_dir` no podria distinguir "sin
            # imagenes en esta conversion" de "restos de una conversion anterior".
            # Sin ignore_errors=True: un fallo real (permiso denegado, fichero
            # bloqueado) debe propagarse y marcar la conversion como fallida (capturado
            # por el try/except de `convert_document`), no dejar `img/<stem>/` a medio
            # limpiar en silencio.
            if await asyncio.to_thread(absolute_images_dir.exists):
                await asyncio.to_thread(shutil.rmtree, absolute_images_dir)
            await asyncio.to_thread(self._save_referenced_markdown, document, markdown_path, relative_images_dir, description_model, page_markers)
            images_dir = await asyncio.to_thread(self._finalize_images_dir, absolute_images_dir)
        else:
            await asyncio.to_thread(self._save_markdown, document, markdown_path, description_model, page_markers)
        markdown_sha256 = sha256_hex(await asyncio.to_thread(markdown_path.read_bytes))

        document_json = {
            "source_path": (source_doc.full_path if json_source_path == "absolute" else relative_source_path(source_doc.full_path, scan_roots)),
            "title": Path(source_doc.full_path).stem.rstrip(" ."),
            "size_bytes": source_doc.size_bytes,
            "sha256_hash": source_doc.sha256_hash,
            "modified_time": source_doc.modified_time,
            "ocr_required": ocr_required,
            "conversion": self._conversion_block(
                docling_result,
                mode=mode,
                ocr_trigger=ocr_trigger,
                page_markers=page_markers,
                picture_description_applied=picture_description_applied,
                description_model=description_model,
                markdown_sha256=markdown_sha256,
                outcome=outcome,
            ),
            "chunks": chunks,
        }

        await asyncio.to_thread(write_text_atomic, json_path, json.dumps(document_json, indent=2, ensure_ascii=False))
        return markdown_path, json_path, images_dir

    @staticmethod
    def _save_markdown(document: DoclingDocument, markdown_path: Path, description_model: str | None, page_markers: bool = False) -> None:
        """Markdown con placeholders de imagen y, si se describieron las imágenes (`description_model`), las
        descripciones automáticas rotuladas (G57). Con `page_markers`, con los marcadores de página (G58)."""
        with mark_descriptions_for_markdown(document, description_model) if description_model else nullcontext():
            markdown_text = page_marked_markdown(document) if page_markers else document.export_to_markdown()
        write_text_atomic(markdown_path, markdown_text)

    @staticmethod
    def _save_referenced_markdown(
        document: DoclingDocument, markdown_path: Path, relative_images_dir: Path, description_model: str | None, page_markers: bool = False
    ) -> None:
        """Markdown con las imágenes guardadas en `relative_images_dir`, referencias con `/` (G59) y descripciones rotuladas.

        Con `page_markers` (G58), las figuras las guarda `with_saved_pictures` con los mismos nombres y bytes que
        `save_as_markdown`, y el Markdown lleva los marcadores de página.

        `save_as_markdown` escribe el fichero él mismo, así que lo hace en un temporal junto al definitivo (las
        referencias son relativas a esa carpeta) y luego se pone en su sitio de forma atómica (3.6.0).
        """
        if page_markers:
            with mark_descriptions_for_markdown(document, description_model) if description_model else nullcontext():
                referenced = with_saved_pictures(document, markdown_path.parent, relative_images_dir)
                markdown_text = page_marked_markdown(referenced, image_mode=ImageRefMode.REFERENCED)
            write_text_atomic(markdown_path, posix_image_links(markdown_text))
            return
        temporary = markdown_path.with_name(f".{uuid.uuid4().hex}.tmp")
        try:
            with mark_descriptions_for_markdown(document, description_model) if description_model else nullcontext():
                document.save_as_markdown(temporary, artifacts_dir=relative_images_dir, image_mode=ImageRefMode.REFERENCED)
            markdown_text = temporary.read_text(encoding="utf-8", newline="")
        finally:
            temporary.unlink(missing_ok=True)
        # docling-core < 2.94 escribía en Windows `img\<stem>\…`; el resolvedor de la web solo admite `/`.
        write_text_atomic(markdown_path, posix_image_links(markdown_text), newline="")

    def _picture_description_model(self) -> str | None:
        """Modelo configurado para describir imágenes (el de `_get_docling`)."""
        return getattr(smolvlm_picture_description, "repo_id", None)

    def _conversion_block(
        self,
        docling_result: Any,
        *,
        mode: _Mode,
        ocr_trigger: Literal["requested", "ocr_required"],
        page_markers: bool = False,
        picture_description_applied: bool,
        description_model: str | None,
        markdown_sha256: str,
        outcome: ConversionOutcome,
    ) -> dict[str, Any]:
        """Bloque `conversion` del `.json` (formato 2, L-23): versiones, opciones efectivas, calidad y páginas.

        Todo sale de la conversión o de las opciones con que se hizo; lo que no aplica al formato es `None`. Sin
        rutas ni datos personales. Solo `converted_at` cambia entre dos conversiones iguales.
        """
        input_format = docling_result.input.format
        model_pipeline = input_format in (InputFormat.PDF, InputFormat.IMAGE)
        options = self._pipeline_options.get(mode) if model_pipeline else None
        ocr_enabled = bool(mode.use_ocr and model_pipeline)
        ocr_engine = str(getattr(options.ocr_options, "kind", "")) or None if ocr_enabled and options is not None else None
        table_options = getattr(options, "table_structure_options", None) if options is not None else None
        table_mode = getattr(getattr(table_options, "mode", None), "value", None) if getattr(options, "do_table_structure", False) else None
        confidence = docling_result.confidence if model_pipeline else None
        return {
            "format_version": FORMAT_VERSION,
            "doc_organize": __version__,
            "docling": package_version("docling"),
            "docling_core": package_version("docling-core"),
            "converted_at": utc_now_iso(),
            # 3.6.0 (claves opcionales): si la conversión quedó a medias y por qué.
            "status": "partial_success" if outcome.partial else "success",
            "errors": [error.as_dict() for error in outcome.errors],
            "input_format": getattr(input_format, "value", str(input_format)),
            "document_title": document_title(docling_result.document),
            "markdown_sha256": markdown_sha256,
            "options": {
                "ocr": {"enabled": ocr_enabled, "engine": ocr_engine, "automatic": ocr_enabled and ocr_trigger == "ocr_required"},
                "picture_description": {"enabled": picture_description_applied, "model": description_model},
                "extract_images": mode.extract_images,
                "table_mode": table_mode,
                # 3.3.0 (claves opcionales): la opción pedida, y la escala efectiva o `None` si no se aplicó (G58, G60).
                "page_markers": page_markers,
                "images_scale": mode.images_scale if mode.extract_images and model_pipeline else None,
            },
            "confidence": confidence_block(confidence) if confidence is not None else None,
            "pages": page_inventory(confidence, int(docling_result.input.page_count or 0), outcome.missing_pages) if confidence is not None else None,
        }

    @staticmethod
    def _finalize_images_dir(candidate_dir: Path) -> Path | None:
        """Devuelve `candidate_dir` si `save_as_markdown` escribio alguna imagen ahi,
        o `None` tras borrarla si quedo vacia (documento sin imagenes embebidas pese
        a `extract_images=True` — `save_as_markdown` crea el directorio igualmente)."""
        if not candidate_dir.is_dir():
            return None
        if any(candidate_dir.iterdir()):
            return candidate_dir
        candidate_dir.rmdir()
        return None

    def _build_chunks(
        self, document: DoclingDocument, include_picture_descriptions: bool = False, description_model: str | None = None
    ) -> list[dict[str, Any]]:
        """Trocea `document` en chunks por seccion, sin geometria (REQ-003), en el formato 2 (2.17.0).

        Usa `HierarchicalChunker` en vez de `HybridChunker`: no necesita un
        tokenizer (ni su descarga inicial de HuggingFace), suficiente para
        chunks alineados con la estructura del documento sin acotar por
        limite de tokens (ver AUDIT_PLAN, sesion JSON-para-IA).

        Por fragmento (L-24, L-25): `id` (el `self_ref` de su primer elemento; `<ref>:<n>` en cada parte de una tabla
        partida), `labels` de Docling, tablas en Markdown con cabecera (partidas por filas si pasan de
        `TABLE_PART_MAX_CHARS`, con `table_ordinal`, `table_part`/`table_parts` y `sheet`) y las descripciones
        automáticas solo en `image_descriptions` (cadenas, como antes) e `image_description_details` (texto, modelo e
        imagen), nunca en `text`.
        """
        chunker = self._chunker if include_picture_descriptions else self._plain_chunker
        if chunker is None:
            raise ConversionError("DocumentConverter debe usarse como context manager async ('async with').")

        ordinals = table_ordinals(document)
        chunks: list[dict[str, Any]] = []
        used_ids: set[str] = set()
        for base_chunk in chunker.chunk(document):
            # HierarchicalChunker siempre produce DocChunk (meta: DocMeta); el tipo
            # declarado del iterador es la base generica BaseChunk (meta: BaseMeta).
            chunk = cast(DocChunk, base_chunk)
            doc_items = chunk.meta.doc_items
            page_numbers = sorted({prov.page_no for item in doc_items for prov in item.prov})
            base_id = doc_items[0].self_ref if doc_items else f"#/chunks/{len(chunks)}"
            extra: dict[str, Any] = {"labels": unique_labels(doc_items)}
            if chunk.meta.captions:
                extra["captions"] = chunk.meta.captions
            if include_picture_descriptions:
                descriptions = self._collect_picture_descriptions(doc_items, description_model)
                if descriptions:
                    extra["image_descriptions"] = [description.text for description in descriptions]
                    extra["image_description_details"] = [
                        {"text": description.text, "model": description.model, "picture": description.picture_ref} for description in descriptions
                    ]
            table = next((item for item in doc_items if isinstance(item, TableItem)), None)
            text = clean_chunk_text(chunk.text)
            parts = [text]
            if table is not None:
                if table.self_ref in ordinals:
                    extra["table_ordinal"] = ordinals[table.self_ref]
                sheet = sheet_name(table, document)
                if sheet:
                    extra["sheet"] = sheet
                parts = split_markdown_table(text)
            for number, part in enumerate(parts, start=1):
                chunk_id = base_id if len(parts) == 1 else f"{base_id}:{number}"
                while chunk_id in used_ids:  # no debería pasar: cada elemento solo entra en un fragmento
                    chunk_id = f"{chunk_id}+"
                used_ids.add(chunk_id)
                entry: dict[str, Any] = {"text": part, "headings": chunk.meta.headings or [], "page_numbers": page_numbers, "id": chunk_id, **extra}
                if len(parts) > 1:
                    entry["table_part"] = number
                    entry["table_parts"] = len(parts)
                    if number > 1:
                        entry.pop("image_descriptions", None)
                        entry.pop("image_description_details", None)
                chunks.append(entry)
        return chunks

    @staticmethod
    def _collect_picture_descriptions(doc_items: list[DocItem], default_model: str | None = None) -> list[PictureDescription]:
        """Descripciones automáticas de las `PictureItem` de `doc_items` (generadas por `do_picture_description`, ver
        `_get_docling`), con su modelo: `meta.description` en Docling reciente, las anotaciones antiguas si no."""
        descriptions: list[PictureDescription] = []
        for item in doc_items:
            if isinstance(item, PictureItem):
                descriptions.extend(picture_descriptions(item, default_model))
        return descriptions

    # `docling_result: Any` -- mismo motivo que en `_write_outputs`
    # (objeto real de Docling, `follow_imports = "skip"` para `docling.*`).
    @staticmethod
    def _needs_ocr(docling_result: Any, missing_pages: Sequence[int] = ()) -> bool:
        """`True` si el documento es PDF/imagen y no tiene capa de texto nativa
        (`parse_score` es `NaN`) — señal confirmada empiricamente en el spike de REQ-004.

        Solo `StandardPdfPipeline` (PDF/imagen) calcula `parse_score`; en `SimplePipeline`
        (docx, xlsx, pptx, html...) se queda en su valor por defecto (`NaN`) aunque el
        documento tenga texto, asi que esos formatos nunca requieren OCR (G39, 1.0.1).

        Docling agrega el `parse_score` global con `np.nanquantile` sobre
        `confidence.pages`, descartando las paginas `NaN`: un PDF mixto (paginas
        nativas + escaneadas) tiene un global numerico. Por eso tambien basta con que
        una pagina de `confidence.pages` tenga `parse_score` `NaN` (sin texto nativo).

        Las páginas que no se llegaron a convertir (`missing_pages`, 3.6.0) no cuentan: su nota no dice si tienen texto."""
        if docling_result.input.format not in (InputFormat.PDF, InputFormat.IMAGE):
            return False
        confidence = docling_result.confidence
        if math.isnan(confidence.parse_score):
            return True
        return any(math.isnan(page.parse_score) for number, page in confidence.pages.items() if number not in missing_pages)

    @staticmethod
    def _root_cause_hint(exc: BaseException, error_message: str) -> str | None:
        """Busca en la cadena `exc.__cause__` (hasta 2 niveles) un mensaje que
        no este ya incluido en `error_message`, para dar una pista mas
        accionable que el envoltorio generico de Docling.

        Docling encadena la excepcion original del backend via `raise ...
        from ...` (ver `document_converter.py`, docling#1920) precisamente
        para que el llamante pueda diagnosticar la causa real -- p.ej. un
        `ConversionError` de `MsExcelDocumentBackend` cuyo primer `__cause__`
        (`DocumentLoadError`) ya esta repetido en `error_message`, pero cuyo
        segundo `__cause__` (`zipfile.BadZipFile: File is not a zip file`)
        revela que el .xlsx fuente esta truncado/corrupto (bug real, sesion
        2026-09-16).
        """
        cause = exc.__cause__
        for _ in range(2):
            if cause is None:
                return None
            cause_text = str(cause).strip()
            if cause_text and cause_text not in error_message:
                return cause_text
            cause = cause.__cause__
        return None


def _timeout_message(timeout_s: float | None) -> str:
    return f"Superado el tiempo máximo de conversión por documento ({timeout_s:g} s)" if timeout_s is not None else "Docling agotó su tiempo"


__all__ = ["INPUT_LIMIT_ERROR_PREFIX", "DocumentConverter"]
