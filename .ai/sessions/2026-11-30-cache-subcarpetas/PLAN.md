# PLAN · Subcarpetas en la caché (`folder` y `list_subfolders`)

Sesión `2026-11-30-cache-subcarpetas` · skill `new-feature` · rama `feat/cache-subcarpetas` desde `develop` (`d8098d0`).
Versión objetivo: **2.9.0** (menor: API nueva, compatible).

Origen: en doc_organize_web, el filtro «Carpeta» de Documentos solo ofrece las carpetas de origen del proyecto; en un
proyecto con una sola carpeta de origen (la raíz) siempre sale «Raíz». Se quiere filtrar por las **subcarpetas reales**
de los documentos. La web no puede hacerlo sin leer toda la caché: `search` es una subcadena en cualquier parte de la
ruta (no un prefijo) y no hay agregación por carpeta. Lo que la web necesite se pide como API nueva de la librería
(`CLAUDE.md`).

## Inputs

| Input | Valor |
|---|---|
| Objetivo | Filtrar las entradas de la caché por subcarpeta y listar las subcarpetas con su recuento |
| Módulos | `src/doc_organize/cache/cache_manager.py`, `tests/unit/` de la caché, docs de la caché |
| API pública | `CacheManager.count_entries`, `load_cache_page` y `list_mime_types` aceptan `folder: str \| None = None`; nuevo `CacheManager.list_subfolders(parent="", *, relative_to=None, search=None, conversion_status=None, mime_type=None) -> list[tuple[str, int]]` |
| Contrato de entrada | `folder` y `parent`: ruta relativa a `relative_to` con `/` (sin `..`, sin barra inicial); `""` es la raíz. Sin `relative_to`, relativas a la ruta guardada |
| Contrato de salida | `folder` deja la carpeta **y todo lo que cuelga de ella**. `list_subfolders` devuelve las subcarpetas **inmediatas** de `parent` que tienen alguna entrada con los demás filtros, con el número de entradas bajo cada una (recursivo), ordenadas por nombre sin distinguir mayúsculas ni tildes |
| Reglas | Deterministas; mismas normalizaciones que `search` (`py_relpath`); separadores de Windows normalizados a `/` |
| Restricciones | Sin dependencias nuevas; solo lectura (vale con `read_only=True`); cachés antiguas (G25) siguen funcionando |
| Motores/formatos | SQLite (`cache.db`) |
| Archivos | Sí: `cache_manager.py` (`_build_filters`, `py_relpath`) |

## Diseño

- `_build_filters(..., folder=None)`: con `folder`, condición sobre la ruta relativa:
  `py_relpath(file_path, ?) LIKE ? ESCAPE '\'` con el patrón `<folder>/%` (escapando `%`, `_` y `\`, como
  `_like_pattern`). Comparación sin distinguir mayúsculas como el resto (`py_lower`).
- `list_subfolders`: `SELECT py_subfolder(py_relpath(file_path, ?), ?) AS name, COUNT(*) ... GROUP BY name` con una
  función Python registrada (`py_subfolder(rel, parent)` → primer segmento tras `parent/`, `NULL` si el fichero está
  directamente en `parent`). Así no se lee la caché entera en Python: SQLite agrupa.
- Validación de `folder` y `parent`: `ValueError` con `..`, barra inicial o caracteres de control.

## Riesgos

| Riesgo | Mitigación |
|---|---|
| Rendimiento con 100 000 entradas (`GROUP BY` sobre una función Python) | Medir con una caché sintética de 100 000 entradas en un test lento; objetivo < 1 s |
| Rutas de Windows (`\`) en cachés antiguas | `py_relpath` ya normaliza; test con rutas `\` |
| Mayúsculas y tildes en nombres de carpeta | Agrupar por el nombre tal cual (el primero visto); filtrar sin distinguir mayúsculas. Test |

## AUDIT_PLAN

**Riesgos funcionales**
- Una carpeta que solo difiere en mayúsculas en Linux saldría como dos entradas en `list_subfolders` pero el filtro
  `folder` las juntaría: agrupar con `py_lower` y devolver el primer nombre visto. Test.
- `folder` que no existe: lista vacía, no error.

**Riesgos técnicos**
- LSP: solo se añaden parámetros con valor por defecto y un método; nada cambia para quien no los usa.
- ISP: `CacheManager` crece en un método de lectura, coherente con `list_mime_types`.

**Riesgos de seguridad**
- `folder` y `parent` llegan de un usuario a través de la web: solo como parámetros SQL, nunca interpolados; rechazar
  `..`. No tocan el sistema de ficheros.

**Simplificaciones posibles**
- Árbol completo en una llamada en vez de un nivel: más simple para la web, pero con miles de carpetas es una respuesta
  grande. Un nivel por llamada; la web navega bajando.

### Auditoría independiente (2026-11-30)

Comprobado contra el código; corrige el diseño de arriba:

| # | Hallazgo | Corrección |
|---|---|---|
| A1 | **`py_relpath` no normaliza los separadores**: solo quita el inicial (`cache_manager.py:93-107`). En una caché escrita en Windows la ruta relativa sigue con `\` y `LIKE 'A/%'` no casaría | Normalizar `\` → `/` en el filtro `folder` y en `py_subfolder` (función nueva `py_relposix`, o normalizar dentro de `py_subfolder` y comparar contra esa forma). Test con rutas `\` |
| A2 | Sin `relative_to`, `folder` sería relativo a una ruta absoluta del servidor: ambiguo | `folder` y `list_subfolders` **exigen** `relative_to` (`ValueError` si falta) |
| A3 | «Primer nombre visto» con `GROUP BY` no es determinista en SQLite | Agrupar por `py_lower(nombre)` y devolver `MIN(nombre)` (regla de determinismo) |
| A4 | **Tipo MIME de Office vacío en Linux**: en el contenedor de la web no hay `/etc/mime.types` y `guess_mime_type` da `None` para `.docx`, `.xlsx` y `.pptx` (comprobado en `worker`); `.pdf` y `.doc` sí salen | Ampliar el alcance de 2.9.0: `guess_mime_type` registra los tipos OOXML y ODF (`mimetypes.add_type`) para no depender del sistema. Test sin `mime.types` |
| A5 | La fecha de creación es `None` siempre en Linux (`creation_time`, por diseño: no hay `st_birthtime`) | Sin cambio en la librería; lo documenta la web (ver su PLAN) |
| A6 | En CALIDAD_VD los 107 PDF tampoco tienen tipo aunque `application/pdf` se reconoce, y `_refresh_file_metadata` existe desde 1.5.0 | Investigar en IMPLEMENT con un reescaneo de una copia; si es un fallo del refresco, entra en 2.9.0 |

**Veredicto: GO_CONDICIONAL**
- **C1**: el CI de la librería vuelve a estar en verde en Windows con 3.14 (bloqueado por lxml 6.2.1 sin wheel en PyPI)
  antes de fusionar.
- **C2**: test de rendimiento con 100 000 entradas por debajo de 1 s.
- **C3**: A1-A4 cubiertos por tests; A6 explicado (arreglado o descartado con evidencia).
