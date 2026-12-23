# De 3.x a 4.0

doc_organize 4.0 cambia lo que hace la búsqueda de duplicados: qué se considera una versión, cuál se conserva y qué hace la
orden `deduplicate` si no se le dice nada. **Las firmas no cambian**, pero el mismo código puede dar otro resultado. El
resto de la librería (escaneo, conversión, caché, contexto, IA) sigue igual que en 3.7.

Si no buscas duplicados, no tienes que hacer nada.

## Pasos para actualizar

1. **Si usas la orden `deduplicate` para mover ficheros**, añade `--mode move --yes` ([detalle](#la-orden-deduplicate)).
2. **Si guardas grupos de `find_duplicates`** (una vista previa pendiente de confirmar), vuelve a calcularlos. El
   `group_id` se calcula igual, así que un grupo con los mismos ficheros conserva el suyo, pero puede cambiar cuál se conserva.
3. **Si usas `VERSION_SUFFIX_PATTERN`**, cámbialo por `read_version_name` ([detalle](#version_suffix_pattern)).

## Qué es una versión

Un conflicto de versión (`version_conflict`) son dos o más ficheros con contenido distinto, de la **misma carpeta y
extensión**, cuyo nombre solo se diferencia en una marca de versión.

| Caso | 3.x | 4.0 |
|---|---|---|
| `2023/enero.pdf` y `2024/enero.pdf` | Versiones: se apartaba uno | Documentos distintos |
| `manual_v1.pdf` y `manual_v2.pdf` | Versiones | Versiones |
| `informe.pdf` e `informe_v2.pdf` | Versiones | Versiones |
| `informe.pdf`, `informe - copia.pdf` e `informe (1).pdf` | No se detectaba | Versiones |
| `informe_borrador.pdf` e `informe_final.pdf` | No se detectaba (`borrador`) | Versiones |
| `manual rev 3.pdf`, `manual v1.2.pdf` | No se detectaba | Versiones |
| `foto (1).pdf` y `foto (2).pdf`, sin `foto.pdf` | No se detectaba | Documentos distintos |
| `final.pdf` y `semifinal.pdf`; `manualv2.pdf`, con la marca pegada | La marca no necesitaba separador | Sin marca: hace falta un separador |

Dos versiones guardadas en carpetas distintas ya no se agrupan. Los ficheros **idénticos** se siguen encontrando en todo el
árbol, como antes.

## Cuál se conserva

En 3.x se conservaba siempre el fichero más antiguo: de `manual_v1` y `manual_v2` se apartaba el `v2`. En 4.0 depende del motivo:

- **Mismo fichero** (`exact_duplicate`), **nombre parecido** y **por contenido**: el más antiguo, como antes.
- **Versiones** (`version_conflict`): la más nueva.
    - Si todas llevan número, la de número más alto (`v1.10` va después de `v1.9`).
    - Si alguna no lo lleva, la fecha más reciente entre las que no llevan número y la de número más alto. `informe.pdf` puede
      ser el original o el que está en uso, y su nombre no lo dice.
    - `copia` y `(1)` no indican una versión más nueva: decide la fecha.

La fecha es la de modificación del fichero, que una copia o una restauración puede haber cambiado: revisa el informe antes de
mover. `user_choice` sigue teniendo prioridad.

## La orden deduplicate

Sin `--mode`, solo informa: escribe en pantalla qué se conservaría y qué se apartaría en cada grupo, y guarda
`DEDUP_REPORT.json`.

| 3.x | 4.0 |
|---|---|
| `deduplicate --project P --paths R` (movía) | `deduplicate --project P --paths R --mode move --yes` |
| — | `deduplicate --project P --paths R` (solo informa) |
| — | `deduplicate --project P --paths R --mode copy --yes` (copia sin tocar los originales) |

Sin `--yes`, `move` y `copy` piden confirmación en la terminal. Si no hay terminal (una tarea programada, una tubería), la
orden termina con error y no toca nada.

`ScanCommand.deduplicate_streaming`, `resolve_duplicates` y `move_group` **siguen moviendo por defecto**: quien llama a la API
ya decide qué hacer. Pasa `mode="report_only"` para solo informar.

## VERSION_SUFFIX_PATTERN

`doc_organize.core.constants.VERSION_SUFFIX_PATTERN` se retira. No estaba en la [API pública](../api/publica.md), pero sí se
podía importar.

```python
from doc_organize.utils.version_names import read_version_name

name = read_version_name("manual_v2_final.docx")
print(name.base, name.numbers, name.marked)  # manual (2,) True
```

## Volver a 3.7

Fija `doc_organize==3.7.0`. No cambia ningún formato en disco: la caché, los informes y las conversiones de 4.0 se leen con 3.7.
