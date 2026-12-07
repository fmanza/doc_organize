# VERSION · 3.3.0 (G58, G60 y medición de G61)

## Commit (PR de la funcionalidad, squash a `develop`)

```
feat(converter): marcadores de página y escala de las imágenes extraídas (G58, G60)

El Markdown puede marcar dónde empieza cada página y la escala de las imágenes extraídas es configurable. MINOR
aditiva: nada cambia de firma y, con los valores por defecto, la salida es la de siempre.

- ScanOptions.page_markers y page_markers= en convert_document y process_with_ocr: una línea <!-- page: N -->
  delante del primer bloque de cada página (PDF, imágenes, PowerPoint y Excel), con un serializador propio en vez
  de page_break_placeholder de Docling. Con extract_images, las figuras las guarda doc_organize con los mismos
  nombres y bytes que Docling.
- ScanOptions.images_scale (0 < x <= 4) e images_scale= en los mismos métodos: PdfPipelineOptions.images_scale,
  solo con extract_images.
- Claves nuevas conversion.options.page_markers e images_scale (format_version sigue en 2).
- scripts/measure_conversion_options.py: medición de G60 y de la puerta de G61.
```

## Impacto en la API pública

| Nombre | Tipo | Cambio |
|---|---|---|
| `ScanOptions.page_markers` | Campo nuevo, `bool = False` | G58 |
| `ScanOptions.images_scale` | Campo nuevo, `float = 1.0` (`0 < x ≤ 4`) | G60 |
| `DocumentConverter.convert_document`, `OCRScheduler.process_with_ocr` | Parámetros nuevos `page_markers=False` e `images_scale=1.0`, solo por nombre | G58, G60 |
| Bloque `conversion` del `.json` | Claves nuevas `options.page_markers` y `options.images_scale` | G58, G60 |

Ningún nombre nuevo en `__all__`. `MAX_IMAGES_SCALE` queda en `doc_organize.core.models`, como
`MAX_IGNORE_PATTERN_LENGTH`; la web tiene el límite en el esquema JSON de `ScanOptions` (`maximum: 4.0`).

## Rollback

`git revert` del squash en `develop`. Los `.md` escritos con marcadores los siguen teniendo hasta que se reconviertan;
los `.json` con las claves nuevas siguen siendo formato 2 y los lee cualquier versión desde 2.17.0.

## Para `DOC_ORGANIZE_GAPS.md` de doc_organize_web

| Hueco | Estado en 3.3.0 | API |
|---|---|---|
| G58 | Cerrado | `ScanOptions(page_markers=True)`; `<!-- page: N -->` en el `.md` (contrato en `formato_conversion.md`); `conversion.options.page_markers` |
| G60 | Cerrado | `ScanOptions(extract_images=True, images_scale=x)` con 0 < x ≤ 4; `conversion.options.images_scale`. Medido: 2.0 cuesta × 1,03 en tiempo, × 2,87 en disco y × 1,02 en memoria |
| G61 | No se hace (puerta D-6 no superada) | Ninguna. Tamaño, pasa (0,27 ×); tiempo, no (12,2 %; en PDF, 0,3 %). Ver «Decisiones» del CHANGELOG |

## Pruebas sugeridas en doc_organize_web

- `ScanOptions(page_markers=True)` en el escaneo y, en el visor o el lector, la expresión `^<!-- page: (\d+) -->$`
  sobre las líneas fuera de los bloques de código (contrato en `docs/api/formato_conversion.md`).
- Para saber si un documento ya tiene marcadores: `conversion.options.page_markers` (la opción pedida; en un Word vale
  `true` aunque no haya ninguno). Si falta, se convirtió antes de 3.3.0.
- `ScanOptions(extract_images=True, images_scale=2.0)` si las imágenes se ven ampliadas en el visor (la medición da
  × 2,87 en disco y casi nada en tiempo), y
  `conversion.options.images_scale` para ver con qué escala se extrajo cada documento.
