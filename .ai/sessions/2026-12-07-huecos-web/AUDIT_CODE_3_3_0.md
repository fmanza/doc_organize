# AUDIT_CODE · 3.3.0 (G58, G60 y medición de G61)

Rama `feat/conversion-options`, apilada sobre `feat/cache-exclusions` (3.2.0, commit local), que a su vez va sobre
`feat/llm-stream-structured` (PR #157, aún sin fusionar). Auditoría del código de IMPLEMENT contra el
[PLAN](PLAN.md) (§G58, §G60 y §G61).

## Alcance

| Fichero | Cambio |
|---|---|
| `src/doc_organize/converter/conversion_format.py` | `PAGE_MARKER_TEMPLATE`, `page_marker`, `_PageMarkedMarkdownSerializer` (solo redefine `serialize_doc`), `page_marked_markdown` y `with_saved_pictures` |
| `src/doc_organize/converter/converter.py` | `page_markers` e `images_scale` en `convert_document`; clave de modo `_Mode` de 5 componentes (`_mode`); `images_scale` en `PdfPipelineOptions` solo con `extract_images`; `_save_markdown` y `_save_referenced_markdown` con `page_markers`; `options.page_markers` y `options.images_scale` en el bloque `conversion` |
| `src/doc_organize/converter/ocr_scheduler.py` | `page_markers` e `images_scale` en `process_with_ocr`, reenviados solo si no son los de por defecto |
| `src/doc_organize/core/models.py` | `ScanOptions.page_markers`, `ScanOptions.images_scale` (`gt=0`, `le=MAX_IMAGES_SCALE`) y la constante `MAX_IMAGES_SCALE = 4.0` |
| `src/doc_organize/scan/scan_command.py` | `_conversion_kwargs`: `page_markers` si es `True`; `images_scale` con `extract_images` y si no es 1.0 |
| `src/doc_organize/context/conversion_document.py` | Docstring de `ConversionInfo.options` |
| `tests/unit/test_conversion_options.py` (nuevo) | 23 tests |
| `scripts/measure_conversion_options.py` (nuevo) | Medición de G60 y G61 (no es test ni API; no se empaqueta) |
| `docs/api/formato_conversion.md`, `docs/api/converter.md`, `docs/api/scan.md`, `docs/functional/converter.md`, `docs/api/publica.md`, `CHANGELOG.md` | Contrato de los marcadores, parámetros, claves nuevas del bloque `conversion` y `[Unreleased]` |

## Comprobaciones

| Comprobación | Resultado |
|---|---|
| `ruff check` y `ruff format` | Sin errores ni cambios |
| `mypy src` (con el `.venv`: docling-core 2.109.0) | Sin errores (101 ficheros) |
| `tests/unit/test_conversion_options.py` | 23 pasan |
| `pytest` (completo) | 1790 pasan y 13 se saltan (23 más que en 3.2.0: los del fichero nuevo) |

Aviso de entorno: el `python` del PATH de esta máquina es el del sistema, con docling-core 2.87.1 en el `site` del
usuario (sin `docling_core.types.doc.items.track`). Todo se comprueba con `.venv/Scripts/python`, que tiene las
versiones fijadas (docling 2.156.0 y docling-core 2.109.0).

## Desviaciones y precisiones respecto al PLAN

- **Excel tiene páginas** (D12, que corrige D8): Docling crea un grupo `sheet` por hoja, con `prov` en su página, así
  que un `.xlsx` lleva un marcador por hoja. Está probado (test con un `.xlsx` de dos hojas) y documentado.
- **`conversion.options.page_markers`** registra la opción **pedida**, como `extract_images`. Con la efectiva, un Word
  convertido con la opción diría `false` y la web lo reconvertiría una y otra vez buscando unos marcadores que nunca
  tendrá.
- **`images_scale` en `_conversion_kwargs`**: solo con `extract_images` y si no es 1.0. Sin `extract_images` no tiene
  efecto, y así no se pasa un argumento nuevo a quien sustituye `convert_document` sin necesidad.
- **Validación en `convert_document`**: además de `ScanOptions`, `convert_document` rechaza con `ValueError` una
  escala fuera de rango (también NaN e infinito), antes de tocar nada. Es un error de programación y se propaga, como
  el `ConversionError` de usarlo fuera de `async with`.

## Medición (G60 y G61)

`scripts/measure_conversion_options.py --repeat 3`. Corpus sintético: `figuras.pdf` (6 páginas) y `tablas.pdf` (4),
hechos con matplotlib, un HTML y un Markdown. Windows 11, CPU, sin OCR, docling 2.156.0. Cada repetición de G60 en
un proceso propio, con `HF_HUB_OFFLINE=1` y un documento de calentamiento.

| G60 | 1.0 | 2.0 |
|---|---|---|
| Segundos por página (mediana; mín.–máx.) | 0,78 (0,77–0,79) | 0,80 (0,80–0,82) |
| `img/` (10 figuras) | 0,9 MiB | 2,7 MiB |
| Memoria máxima (mediana) | 1803 MiB | 1846 MiB |

Docling agrupa en una figura la imagen y el gráfico de cada página (están uno al lado del otro): 10 figuras en 10
páginas, no 20.

**G61**: tamaño, pasa (0,27 × con gzip); tiempo, no pasa (12,2 %, límite 10 %). Por formato: PDF 0,52 × y 0,3 %;
HTML y Markdown 0,13 × y 24,6 %. Decisión registrada en el CHANGELOG («Decisiones»): no se hace en 3.3.0, y el
resultado no es concluyente porque, con 2 documentos de cada tipo, la mediana depende de la mezcla.

**Fallo de la primera medición (corregido)**: `save_as_json(image_mode=PLACEHOLDER)` no quita las imágenes que el
documento ya lleva (`_make_copy_with_refmode` devuelve el mismo documento con `PLACEHOLDER`). La primera pasada medía
`PLACEHOLDER` sobre la conversión con `extract_images` y daba el mismo tamaño que `EMBEDDED` (648 KiB con gzip en
`figuras.pdf`), con lo que la puerta de tamaño salía 14,66 ×. El script mide ahora `PLACEHOLDER` sobre la conversión por
defecto (con una aserción de que no hay imágenes) y `EMBEDDED` sobre la de `extract_images`. Los números de arriba
son los de la segunda pasada.

Limitación conocida del corpus: el texto de los PDF se parte cada 95 caracteres, a veces a mitad de palabra
(`par a`). No afecta a lo medido (tiempo, tamaño de las imágenes y del documento), pero el `.md` del corpus no es
texto limpio.

## Revisión por categorías

### Bugs potenciales

- **Posición de los marcadores**: solo se marca una parte con texto. Las partes vacías no entran en el `join` de
  `serialize_doc`, así que un marcador delante de una de ellas quedaría pegado a la parte siguiente, que puede ser de
  otra página. Test con páginas 1, 2, 3, 5 y 6, una lista que cruza de la 2 a la 3 y la 4 vacía.
- **Orden de lectura no monótono**: un bloque de una página anterior que aparece después no genera un marcador menor
  (`page > last_page`). Test `test_markers_never_go_backwards`.
- **PowerPoint (D7)**: cada diapositiva es un grupo `chapter` de primer nivel; su primera página es la menor de sus
  elementos, así que el marcador va delante de cada diapositiva y no sobra ninguno al final. Probado con grupos
  sintéticos y con un `.pptx` real de tres diapositivas convertido con Docling.
- **Figuras (D10)**: `with_saved_pictures` recorre la copia con `iterate_items(with_groups=False)`, como
  `_with_pictures_refs`, y toma la imagen del documento original, como Docling. Test con figuras con imagen propia,
  sin imagen y recortada de la imagen de la página (sin `ImageRef`, dpi calculado): nombres, bytes y Markdown sin
  marcadores idénticos a `save_as_markdown`, y el original sin cambios.
- **Descripciones rotuladas**: la copia se hace dentro de `mark_descriptions_for_markdown`, así que lleva el rótulo, y
  el original se restaura al salir. Test de combinación (marcadores, imágenes, descripciones y escala 2.0) en una
  conversión PDF simulada.
- **Clave de modo**: `images_scale` vale 1.0 en la clave sin `extract_images`, así que no separa modos ni recarga
  modelos. `2` y `2.0` son la misma clave (mismo hash y `==`). NaN no llega: se rechaza antes.

### Edge cases

- Documento sin páginas (Word, HTML, Markdown): sin marcadores y Markdown idéntico al de `export_to_markdown()`. Un
  `.docx` real con un salto de página explícito sale igual con la opción que sin ella.
- Opción desactivada: test que sustituye `page_marked_markdown` y `with_saved_pictures` por funciones que fallan y
  convierte con y sin `extract_images`: no se llaman, y el Markdown es el de Docling.
- Figura con `bbox` de ancho 0 y sin `ImageRef`: división por cero, igual que en Docling (`_with_pictures_refs`). No
  se ha visto nunca en un documento real; se registra la paridad.
- `images_scale=True` (pydantic en modo flexible lo acepta como 1.0): sin efecto, como el resto de campos `float` de
  `ScanOptions`.

### Rendimiento

- `_first_page` recorre los elementos de cada parte una vez: lineal en el tamaño del documento.
- Con `page_markers` y `extract_images` hay una copia profunda del documento, la misma que hace `save_as_markdown`.
  Sin `extract_images` no se copia nada.
- `images_scale` solo cambia el pipeline con `extract_images` (D2). El coste medido está en el CHANGELOG y en
  `docs/api/converter.md`.

### Seguridad

- **Suplantación de marcadores (D11)**: Docling escapa `<!--` en el texto (`&lt;!--`). Test con un párrafo que es
  exactamente `<!-- page: 9 -->` y otro con el marcador tras un salto de línea. Una descripción generada por un modelo
  va citada (`> …`), así que tampoco forma una línea de marcador (test). Queda una vía documentada en el contrato: los
  bloques de código no se escapan, y por eso solo cuentan las líneas fuera de ellos.
- Los nombres de las imágenes salen de un hash del contenido y la carpeta es la de siempre (`img/<stem>`): ningún
  texto del documento entra en una ruta.
- `neutralize_untrusted_markdown` conserva los comentarios HTML completos (no ejecutan), y la detección de
  duplicados por contenido (`plain_text`) los quita, así que los marcadores no alteran la huella de contenido.

### Tipado

- `mypy src` limpio. `_Mode` es un alias PEP 695 (`type _Mode = tuple[bool, bool, bool, bool, float]`), válido con
  Python ≥ 3.12. `serialize_doc` lleva `@override`.

### Compatibilidad

- Nada cambia de firma: `page_markers` e `images_scale` van al final, solo por nombre y con el valor de antes por
  defecto, en `convert_document` y `process_with_ocr`. `ScanCommand` y `process_with_ocr` solo los pasan si no son
  los de por defecto, así que quien sustituye esos métodos no se rompe.
- `_get_docling` gana `images_scale` con valor por defecto; los tests que lo llaman con 1 o 2 argumentos siguen igual.
- Claves nuevas del bloque `conversion` opcionales: `format_version` sigue en 2 y `ConversionInfo.options` las expone
  sin cambios en el lector.

### Deuda técnica

- `with_saved_pictures` reproduce unas 20 líneas de un método privado de docling-core (`_with_pictures_refs`). Lo
  vigila el test de equivalencia (nombres, bytes y Markdown); si Docling cambia su nombrado, nuestros nombres siguen
  siendo válidos, porque el Markdown solo los referencia e `img/<stem>/` se vacía antes de escribir.
- `page_marked_markdown` usa `MarkdownParams(image_mode=…)` y confía en que sus valores por defecto sean los de
  `export_to_markdown()`. Lo vigila el test de equivalencia sobre un documento rico.
- El aviso de Sonar S3776 que aparece en `conversion_format.py` es de una función anterior (`split_markdown_table`),
  no de lo nuevo.

## Veredicto

**GO** para el commit local de 3.3.0 y, cuando estén fusionadas 3.1.0 (#157) y 3.2.0, para su PR a `develop`.
