# Formato del `.json` de conversión y pasajes citables (2.17)

`DocumentConverter.convert_document` escribe dos ficheros por documento: el Markdown, que es para leer, y el `.json`,
que es para la IA y las búsquedas. Desde la 2.17.0 el `.json` tiene **formato 2**: es versionado y sirve para citar.
`parse_conversion_document` y `read_conversion_document` lo leen, y `iter_passages` saca de él los pasajes con su
localizador. Ninguno de los tres carga Docling.

El formato 2 es **aditivo**. No quita ninguna clave del formato anterior ni cambia su tipo, así que un lector de 2.16.0
lo sigue leyendo. Lo que cambia es el **contenido** de algunas claves que ya existían:

- `text` de una tabla: ahora es una tabla en Markdown con su cabecera, antes eran tripletas `fila, columna = valor`;
- `text` de un fragmento con imagen: ya no incluye la descripción automática;
- `chunks`: una tabla enorme sale ahora en varios fragmentos.

Los `.json` anteriores **no se reescriben**. Para tener el formato nuevo hay que reconvertir, y eso lo decide el usuario.

## Ejemplo

```json
{
  "source_path": "Informes/presupuesto.pdf",
  "title": "presupuesto",
  "size_bytes": 48211,
  "sha256_hash": "9f2c…",
  "modified_time": 1764928800.0,
  "ocr_required": false,
  "conversion": {
    "format_version": 2,
    "doc_organize": "2.17.0",
    "docling": "2.156.0",
    "docling_core": "2.109.0",
    "converted_at": "2026-12-05T10:42:47Z",
    "input_format": "pdf",
    "document_title": "Presupuesto anual 2026",
    "markdown_sha256": "3397f62a…",
    "options": {
      "ocr": {"enabled": true, "engine": "auto", "automatic": true},
      "picture_description": {"enabled": false, "model": null},
      "extract_images": true,
      "table_mode": "accurate"
    },
    "confidence": {
      "mean_grade": "good", "low_grade": "fair", "mean_score": 0.87, "low_score": 0.71,
      "parse_score": 0.95, "layout_score": 0.88, "table_score": null, "ocr_score": 0.84,
      "pages": {"1": {"…": "las mismas notas, por página"}}
    },
    "pages": {"total": 3, "native_text": [1, 3], "ocr": [2], "without_text": [], "unknown": []}
  },
  "chunks": [
    {"text": "Resumen del presupuesto.", "headings": ["1. Presupuesto"], "page_numbers": [1],
     "id": "#/texts/2", "labels": ["paragraph"]},
    {"text": "| Partida | Importe |\n| - | - |\n| Personal | 1.234,56 |", "headings": ["1. Presupuesto"],
     "page_numbers": [1], "id": "#/tables/0", "labels": ["table"], "table_ordinal": 1},
    {"text": "Figura 1. Gasto por año", "headings": ["1. Presupuesto"], "page_numbers": [2],
     "id": "#/pictures/0", "labels": ["picture", "caption"], "captions": ["Figura 1. Gasto por año"],
     "image_descriptions": ["A bar chart with three bars."],
     "image_description_details": [{"text": "A bar chart with three bars.",
       "model": "HuggingFaceTB/SmolVLM-256M-Instruct", "picture": "#/pictures/0"}]}
  ]
}
```

## Bloque `conversion` (L-23)

Va en la raíz del `.json`. Si no está, el `.json` es del formato 1, es decir, anterior a 2.17.0.

| Clave | Contenido |
|---|---|
| `format_version` | Entero. Vale `2` desde 2.17.0 y sube cuando cambia lo que significa una clave o cómo se trocea el documento. No sube cuando se añade una clave opcional |
| `doc_organize`, `docling`, `docling_core` | Versiones instaladas al convertir |
| `converted_at` | Fecha y hora UTC en ISO 8601 (`2026-12-05T10:42:47Z`). Es lo único que cambia entre dos conversiones iguales |
| `status` | 3.6.0. `success`, o `partial_success` si faltan páginas o Docling anotó errores al convertir. No está en los `.json` anteriores |
| `errors` | 3.6.0. Los errores que anotó Docling (hasta 20), cada uno con `page` (o `null`), `category` y `message`. Los mensajes van recortados y sin rutas |
| `input_format` | Formato según Docling: `pdf`, `docx`, `xlsx`, `pptx`, `image`, `html`… |
| `document_title` | Primer título o encabezado de sección del documento, en orden de lectura y con 300 caracteres como máximo. Es el primer `#` del Markdown. Vale `null` si el documento no tiene títulos, y entonces se usa el nombre del fichero. `title`, en la raíz, sigue siendo el nombre del fichero |
| `markdown_sha256` | SHA-256 de los bytes del Markdown hermano tal como se escribió. Sirve para saber si el `.md` y el `.json` son de la misma conversión |
| `options.ocr` | `enabled` indica si se aplicó OCR: solo se aplica a PDF e imágenes y solo si se pidió. `engine` es el `kind` del motor configurado en Docling (`auto`, `rapidocr`, `easyocr`…): con `auto`, Docling elige el motor al convertir. `automatic` vale `true` si fue el segundo pase automático porque la primera conversión dio `ocr_required`. Ese segundo pase lo hace `OCRScheduler`, al que `convert_document(ocr_trigger="ocr_required")` deja indicarlo |
| `options.picture_description` | Indica si se generaron descripciones automáticas de imágenes y con qué modelo |
| `options.extract_images` | Si se pidió extraer las imágenes a `img/<stem>/` |
| `options.table_mode` | Modo de TableFormer (`accurate` o `fast`) en PDF e imágenes. En el resto de formatos vale `null` |
| `options.page_markers` | 3.3.0. Si se pidieron los [marcadores de página](#marcadores-de-pagina-g58-330) en el Markdown (G58). Es la opción pedida, como `extract_images`: en un formato sin páginas (Word, HTML, Markdown) vale `true` aunque el Markdown no lleve ninguno, así que sirve para saber si hay que reconvertir. No está en los `.json` anteriores a 3.3.0 |
| `options.images_scale` | 3.3.0. Escala con que se extrajeron las imágenes (G60): 1.0 son 72 ppp. Vale `null` si no se extrajeron imágenes o si el formato no es PDF ni imagen. No está en los `.json` anteriores a 3.3.0 |
| `confidence` | Notas de calidad de Docling: global y por página (`pages`, con las claves contadas desde 1). Vale `null` fuera de PDF e imágenes. Una nota que Docling no calcula (NaN) se escribe como `null`, nunca como NaN. Las notas van redondeadas a 6 decimales |
| `pages` | Inventario de páginas en PDF e imágenes. Vale `null` en el resto de formatos. Ver abajo |

### Inventario de páginas

Sale de las notas por página de la misma conversión que escribe el `.json`. Cuando hubo OCR, esa conversión es la del
pase con OCR. `parse_score` mide la capa de texto del PDF, haya o no OCR, así que no hace falta conservar el primer
pase.

| Lista | Regla |
|---|---|
| `native_text` | La página tiene capa de texto: `parse_score` es un número mayor que 0 |
| `ocr` | El texto lo dio el OCR: `ocr_score` es un número, y la capa de texto falta o Docling la dio por rota (`parse_score` 0) |
| `without_text` | No hay capa de texto ni texto de OCR, por ejemplo una página escaneada convertida sin OCR |
| `unknown` | Páginas del fichero sin notas en la conversión o que no se llegaron a convertir (`status` = `partial_success`) |

Límites: una capa de texto invisible o basura cuenta como nativa. Una página con capa de texto que además tiene texto
de OCR en sus imágenes cuenta como nativa. `PageInventory.complete` en el tipo público vale `True` si todas las páginas
tienen texto.

## Fragmentos (L-24, L-25)

Las claves `text`, `headings` y `page_numbers` y, cuando hay, `captions` e `image_descriptions` son las del formato 1.
`image_descriptions` sigue siendo una lista de cadenas. Las claves nuevas son estas:

| Clave | Contenido |
|---|---|
| `id` | Identificador estable dentro de la conversión: el `self_ref` de Docling de su primer elemento (`#/texts/12`, `#/tables/0`). Cada parte de una tabla partida lleva `<ref>:<n>`. Convertir otra vez con las mismas opciones da los mismos `id`, pero cambiar las opciones (por ejemplo, el OCR) puede cambiarlos |
| `labels` | Etiquetas de Docling de sus elementos, sin repetir y en orden: `paragraph`, `text`, `table`, `list_item`, `title`, `section_header`, `picture`, `caption`, `formula`, `code`, `footnote`, `document_index`… Las cabeceras y los pies de página de Docling no llegan a los fragmentos |
| `table_ordinal` | Solo en las tablas: posición de la tabla, desde 1, entre las tablas del Markdown del documento |
| `table_part`, `table_parts` | Solo en una tabla partida: número de la parte y total de partes |
| `sheet` | Solo en una tabla de una hoja de cálculo: el nombre de la hoja. `page_numbers` da su número |
| `image_description_details` | Las descripciones automáticas con su modelo y la imagen: `[{"text", "model", "picture"}]`. Acompaña a `image_descriptions`, que sigue siendo una lista de cadenas por compatibilidad |

**Tablas.** El `text` de una tabla se genera **desde la estructura de Docling**, no reinterpretando el Markdown: es
Markdown compacto con la fila de cabecera (`| Partida | Importe |` y `| - | - |`). En el `.md` la misma tabla va con
relleno de columnas, y las dos coinciden si se colapsan los espacios. Una tabla de más de 3072 caracteres (768
tokens × 4) se parte por filas y cada parte repite la cabecera. El pie de la tabla va en la primera parte y las notas
en la última.

Límite de `table_ordinal`: una imagen con datos de gráfico (`PictureTabularChartData`) también escribe una tabla en el
Markdown. La librería no activa esa extracción.

**Descripciones automáticas.** El texto que genera el modelo de descripción de imágenes nunca va en `text` (G57). Va
solo en `image_descriptions` y en `image_description_details`. Una imagen sin pie conserva su fragmento, con `text`
vacío. En el Markdown, cada descripción va como cita con su rótulo y el modelo que la generó:

```markdown
<!-- image -->

> [Descripción automática de imagen · HuggingFaceTB/SmolVLM-256M-Instruct] A bar chart with three bars.
```

Esto solo se aplica cuando se aplicó la descripción de imágenes (`options.picture_description.enabled`). Sin ella, lo
que Docling deje en `meta.description` es del documento y se queda en `text`, sin rótulo. Es el caso del texto
alternativo de una imagen de Excel, que Docling pone ahí desde 2.156, la versión mínima de la librería.

## Markdown (L-26)

Las referencias a las imágenes extraídas usan siempre `/` (`![Image](img/informe/image_000000_….png)`), también en
Windows (G59).

### Marcadores de página (G58, 3.3.0)

Con `page_markers=True` (`ScanOptions.page_markers`), el Markdown lleva una línea `<!-- page: N -->` delante del
primer bloque de cada página:

```markdown
<!-- page: 1 -->

# Memoria anual

Texto de la primera página.

<!-- page: 2 -->

Texto de la segunda página.
```

El contrato:

- **Forma**: el marcador es una línea entera, `<!-- page: N -->` con N ≥ 1 (`^<!-- page: (\d+) -->$`), con una línea
  en blanco antes y otra después. Solo cuentan las líneas que están fuera de los bloques de código. Docling escapa
  `<!--` en el texto del documento (sale `&lt;!--`), así que un documento no puede colar un marcador, salvo dentro de
  un bloque de código, donde no se escapa.
- **Orden**: lo que sigue a `<!-- page: N -->` empieza en la página N, y los números siempre crecen. Si un bloque de
  una página anterior aparece después en el orden de lectura, no se marca de nuevo.
- **Páginas sin marcador**: una página sin contenido no lleva marcador, pero la siguiente lleva su número correcto.
  Tampoco se parte un bloque que cruza de página (una lista, una tabla, un párrafo largo): la página siguiente se
  marca delante del siguiente bloque que empieza en ella y, si no lo hay, queda sin marcar. Para citar, la fuente
  fiable siguen siendo los `page_numbers` de cada fragmento.
- **Qué es un bloque**: un elemento de primer nivel del documento de Docling. En PowerPoint es una diapositiva entera
  y en Excel, una hoja entera, así que hay un marcador por diapositiva o por hoja.
- **Formatos**: PDF, imágenes, PowerPoint (una página por diapositiva) y Excel (una por hoja). Word, HTML y Markdown no
  llevan marcadores, porque Docling no conoce sus páginas.
- **Sin los marcadores**, el Markdown es idéntico al que se escribe sin la opción, con imágenes extraídas o sin ellas.

El visor no muestra los marcadores (son comentarios HTML) y la detección de duplicados por contenido los ignora.
`markdown_sha256` sí cambia: es la huella del Markdown tal como se escribió.

## Lectura: `parse_conversion_document`

`parse_conversion_document(payload)` lee el formato 2 y los anteriores. `read_conversion_document(path)` hace lo mismo
leyendo el fichero. Lo que un `.json` no trae queda en `None` o vacío, nunca se inventa.

- **`ConversionDocument`**: `title` (el nombre del fichero), `chunks`, `source_sha256`, `document_title`, `conversion`
  (`ConversionInfo` o `None`) y `format_version` (`None` en el formato 1). `text` une el texto de los fragmentos. En
  el formato 2 ya no incluye las descripciones automáticas.
- **`ConversionChunk`**: `text`, `headings`, `id`, `labels`, `page_numbers`, `captions`, `image_descriptions` (tupla
  de `ImageDescription(text, model, picture)`), `table_ordinal`, `sheet` e `is_table`. Los campos nuevos van después
  de `text` y `headings` y tienen valor por defecto, así que `ConversionChunk("texto", ("Título",))` sigue valiendo.
- **`ConversionInfo`**: `format_version`, `doc_organize`, `docling`, `converted_at`, `markdown_sha256`, `pages`
  (`PageInventory`), `options` y `confidence`. Las dos últimas son diccionarios de solo lectura.

## Pasajes: `iter_passages` (L-27)

`iter_passages(document, *, max_chars=3072, repeated_min_chars=30, repeated_min_count=5)` devuelve los `Passage` del
documento en orden. Cada uno tiene `kind`, `text`, `model` (solo en `generated`) y `locator`, un `PassageLocator` con
`section`, `ordinal`, `page_numbers`, `chunk_ids`, `table_ordinal` y `sheet`. Es puro y determinista. Es un iterador:
quien lo llama puede parar cuando llegue a su tope de texto.

Aplica las reglas del §8.1 del chat documental de doc_organize_web que dependen solo del documento, en este orden:

1. **`generated`**: un pasaje por descripción automática, con su modelo. Va antes del texto de su fragmento. En los
   `.json` del formato 1, donde la descripción también estaba en `text`, se quita de ahí.
2. **`repeated`**: un texto de más de `repeated_min_chars` caracteres que aparece `repeated_min_count` veces o más
   (marcas de agua, avisos, cabeceras no detectadas) se queda en un solo pasaje, el de su primera aparición.
3. **`index`**: un fragmento con la etiqueta `document_index`. En un `.json` sin `labels`, también un fragmento con 3
   o más entradas terminadas en un número de página que no decrece (puntos guía, tabuladores o espacios).
4. **`table`**: cada fragmento de tabla es un pasaje propio. Si pasa de `max_chars`, se parte por filas y cada parte
   repite la cabecera.
5. **`text`**: los fragmentos consecutivos de la misma sección se unen hasta `max_chars`. Uno más largo se parte por
   párrafos.

La **sección** es la racha de fragmentos con la misma ruta de títulos, unida con « › ». Sin títulos, la sección es
«Inicio del documento». `page_numbers` es la posición en el fichero (página del PDF, diapositiva u hoja), nunca el
número impreso en el documento. Los valores por defecto son los umbrales de la web: `WINDOW_CHARS`,
`REPEATED_MIN_CHARS` y `REPEATED_MIN_COUNT` de `backend/app/domain/passages/build.py`.

Con un `.json` del formato 1 no hay `labels` ni `id`. Sus tablas en tripletas salen como pasajes `text` y el
localizador no lleva `chunk_ids`. La web mantiene su rodeo para esos `.json` y usa `iter_passages` cuando
`format_version` es 2 o mayor. Lo que depende del índice de la web no está aquí: la normalización NFC, la redacción,
el truncado por documento y las generaciones.

```python
from doc_organize import iter_passages, read_conversion_document

document = await read_conversion_document("Conversión/Informes/presupuesto.json")
for passage in iter_passages(document):
    print(passage.kind, passage.locator.section, passage.locator.page_numbers, passage.locator.chunk_ids)
```

## Páginas de un PDF: `count_pages`

`count_pages(path) -> int | None` cuenta las páginas de un PDF con pypdfium2. Lo hace bajo el cerrojo de PDFium del
proceso, el mismo que usa Docling, así que se puede llamar mientras otro hilo convierte (G67). Devuelve `None` en
estos casos, sin lanzar excepción:

- el fichero no es un PDF;
- no existe, es un enlace simbólico o está dañado;
- está cifrado.
