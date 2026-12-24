# Trazabilidad: doc_organize 4.3.0

**Fecha**: 2026-12-24. Cuatro huecos anotados por doc_organize_web (G80, G85, G87 y G88).

| Hueco | Qué cambia | Pruebas |
|---|---|---|
| G88 | `Reorganizer`: vale la fecha del original truncada al segundo o a 100 ns | `test_reorganizer_incremental.py` |
| G85 | `ScanOptions.repair_outputs`, `scan/_broken_outputs.py` | `test_broken_outputs.py` |
| G80 | `partial=` en `list_mime_types` y `list_subfolders` | `test_cache_partial_filter.py` |
| G87 | `ContextBuilder.save`, público | `test_context_save.py` |

## Decisiones

- **G88, truncar y no tolerar un margen**: un fichero escrito en el momento conserva las fracciones de segundo, así que la página que
  reescribe el sitio sigue saliendo distinta.
- **G85, apagado por defecto**: mirar las salidas costó unos 6 ms por documento en una carpeta de Windows montada en Docker Desktop.
- **G85, sin OCR no se rehace media salida de un PDF o una imagen**: se podría perder el texto que ya tenía.
- **G87, un paso aparte y no un callback**: quien llama decide qué hay entre clasificar y guardar.

## Riesgos residuales

- Sin medir en carpetas de red (SMB, NFS): PENDIENTE DE VERIFICAR.
- `repair_outputs` no detecta un fichero dañado por el medio ni imágenes extraídas que falten.

## Directrices para Futuras IAs

- **[pruebas]**: usa el `.venv` del repositorio; otro Python puede tener un Docling antiguo y ni cargar las pruebas.
- **[reorganizer]**: `_same_date` compara valores truncados exactos; no lo cambies por una tolerancia.
