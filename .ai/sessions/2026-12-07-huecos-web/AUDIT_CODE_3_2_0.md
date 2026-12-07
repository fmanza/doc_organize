# AUDIT_CODE · 3.2.0 (G47)

Rama `feat/cache-exclusions`, apilada sobre `feat/llm-stream-structured` (PR #157, aún sin fusionar). Cuando se
fusione el #157, se rebasa sobre `develop`. Auditoría del código de IMPLEMENT contra el [PLAN](PLAN.md) (§G47).

## Alcance

| Fichero | Cambio |
|---|---|
| `src/doc_organize/cache/exclusions.py` (nuevo) | `CacheExclusions`: `build`, `empty` y `covers` |
| `src/doc_organize/cache/cache_manager.py` | `exclude=` en `count_entries`, `load_cache_page`, `list_mime_types` y `list_subfolders`; `delete_entries`, `delete_excluded`; función SQL `py_excluded` con ficha |
| `src/doc_organize/cache/__init__.py`, `src/doc_organize/__init__.py` | Exportación de `CacheExclusions` |
| `tests/unit/test_cache_exclusions.py` (nuevo) | 31 tests |
| `tests/unit/test_public_api.py` | `CacheExclusions` en `WEB_NAMES` |
| `docs/api/cache.md`, `docs/functional/cache.md`, `docs/api/publica.md`, `CHANGELOG.md` | Documentación y `[Unreleased]` |

## Comprobaciones

| Comprobación | Resultado |
|---|---|
| `ruff check` y `ruff format` | Sin errores ni cambios |
| `mypy src` | Sin errores (101 ficheros) |
| Tests de la caché, API pública y arquitectura | 182 pasan |
| Doctests de `doc_organize.cache` | 10 pasan |
| `zensical build --strict` | Sin problemas |
| `pytest` (completo) | 1767 pasan y 13 se saltan (32 más que en 3.1.0: los de `test_cache_exclusions.py` y `WEB_NAMES`) |

## Desviación del PLAN

El PLAN pasaba a `py_excluded` el JSON de las exclusiones como parámetro, con `lru_cache`. SQLite convierte ese texto
en una cadena de Python en cada fila, y el `lru_cache` tendría que calcular su hash también en cada fila: el coste sería
de filas × tamaño de las exclusiones. Se pasa una **ficha** (`id` en hexadecimal) de las exclusiones, registradas en el
`CacheManager` mientras dura la consulta, con un contador de usos. El registro mantiene vivo el objeto, así que su `id`
no se reutiliza mientras está registrado. Se cumple lo mismo que pedía el PLAN: ningún texto del llamador entra en el
SQL, y dos consultas a la vez no se pisan (test con `asyncio.gather`).

## Hallazgo de rendimiento (corregido durante IMPLEMENT)

`covers` comparaba la entrada con cada ruta excluida (`startswith`). Con 500 rutas y 100 000 entradas, contar tardaba
3 s. Ahora busca en un conjunto cada carpeta antecesora de la entrada (O(profundidad)), empezando por la longitud de la
ruta excluida más corta. Medido en Windows con 100 000 entradas:

| Exclusiones | `count_entries` | `list_subfolders` | `load_cache_page` (offset 50 000) |
|---|---|---|---|
| Ninguna | 10 ms | 169 ms | 6 ms |
| 10 rutas y 3 patrones | 330 ms | 457 ms | 244 ms |
| 5 000 rutas y 1 patrón | 343 ms | 498 ms | 200 ms |

Una llamada a `covers` cuesta unos 2 µs. El test `slow` (umbral de 1 s, el mismo que el de `list_subfolders`) corre en
el CI en Linux, donde `normcase` no hace nada.

## Revisión por categorías

### Bugs potenciales

- **Equivalencia con `EntryFilter.covers_cached`**: 10 escenarios × 15 rutas: solo rutas, ruta de fichero, separador
  final, patrones en mayúsculas, raíces anidadas (gana la primera que contiene la ruta, como en `covers_cached`), raíz
  que encaja con un patrón (no cuenta), patrones sin raíz y fuera de las raíces. Otro test comprueba que la batería
  tiene casos cubiertos y no cubiertos.
- **Diferencia teórica**: `covers_cached` parte la ruta con `Path(...).parts`, que quita los tramos `.`; `covers` la
  parte por `os.sep`. Las rutas de la caché son absolutas y resueltas (las escribe el escaneo), así que no tienen `.`.
  Está documentado en la docstring.
- **`delete_entries`**: lotes de 500 rutas, por debajo del límite de parámetros de SQLite. Hay test con 1 234 rutas.
  Repetidas y una cadena suelta (`TypeError`) también tienen test.
- **Transacción**: `BEGIN IMMEDIATE` explícito. Python `sqlite3`, en modo heredado, no abre otra transacción delante del
  DELETE. `ROLLBACK` ante cualquier excepción, cancelación incluida. Test: si `covers` falla, no se borra nada, no queda
  ninguna transacción abierta y el registro de fichas queda vacío.

### Edge cases

- Exclusiones vacías o `None`: no se añade ninguna condición al SQL, así que no hay coste. `delete_excluded` no borra
  nada.
- En solo lectura, el filtro funciona y el borrado lanza `CacheError`, también con exclusiones vacías.
- Si la consulta falla antes de ejecutarse (`folder` sin `relative_to`), la ficha se libera igualmente. Hay test.
- Validación como `ScanOptions`: rutas y patrones vacíos, separadores, longitud y cadena suelta.

### Rendimiento

- La condición `NOT py_excluded(...)` va la última en el `WHERE`, así que SQLite descarta antes con las condiciones
  baratas.
- `delete_excluded` borra por clave primaria (`executemany`), sin volver a evaluar `py_excluded` en cada fila.

### Seguridad

- No entra en el SQL ningún texto del llamador: las rutas van como parámetros, la ficha es un `id` y los marcadores
  `?` los genera el código.
- Los logs registran recuentos, nunca rutas.

### Tipado

- `mypy src` está limpio. `_values` es genérico (`[T]`). `_excluding` es un `contextmanager` síncrono que abarca
  `await`s, lo cual es válido porque no cede el bucle por su cuenta.

### Compatibilidad

- Nada cambia de firma: `exclude` va al final, solo por nombre y con `None` por defecto. Métodos nuevos.
- `cache/` sigue sin importar `scanner/` (`test_library_architecture.py`). `_resolve_exclusion` es una copia de 5
  líneas de `resolve_exclusion`, y el test de equivalencia la vigila.

### Deuda técnica

- `EntryFilter.covers_cached` y `CacheExclusions.covers` duplican el criterio. `scanner` y `cache` están al mismo nivel
  (2) y ninguno puede importar al otro, así que, para que `EntryFilter` delegue, habría que mover el criterio a un
  paquete de nivel 1 (`utils`). Es un refactor fuera de esta versión.
- Si dos documentos comparten salida (`acta.pdf` y `acta.docx` → `acta.md`), borrar la salida de uno borraría la del
  otro. `delete_*` no toca el disco y la guía lo avisa en la receta.

## Veredicto

**GO** para el PR de 3.2.0 cuando el #157 esté fusionado y la rama rebasada sobre `develop`.
