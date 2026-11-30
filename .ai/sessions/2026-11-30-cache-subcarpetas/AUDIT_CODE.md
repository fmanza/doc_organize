# AUDIT_CODE · Subcarpetas en la caché y tipos MIME de Office (2.9.0)

## Bugs potenciales

- `list_subfolders`: los marcadores del `SELECT` (`py_relposix(?)`, `py_subfolder(?)`) van antes que los del `WHERE`;
  los parámetros se pasan en ese orden (`[root, parent, *where]`). Cubierto por los tests con filtros.
- `folder` y `parent` juntos: `list_subfolders` filtra por `parent` (como `folder`) y agrupa por el segmento siguiente;
  sin `parent`, no añade filtro de carpeta.
- Comodines de LIKE en nombres de carpeta (`a_b%c`): escapados con `_like_prefix`; test con una carpeta `ab` que no
  debe casar.
- `2024` no casa con `2024-bis`: el patrón es `2024/%`. Test.

## Edge cases

- Caché escrita en Windows (`\`): `py_relposix` normaliza; test con una caché sintética de rutas `C:\docs\…`.
- Mayúsculas: el filtro no las distingue (`py_lower`); la lista junta las carpetas que solo difieren en mayúsculas y
  devuelve `MIN(nombre)` (determinista).
- Caché antigua en solo lectura: las funciones SQL se registran en cada conexión, también en `read_only`.
- `folder=""` no filtra; `folder` sin `relative_to`: `ValueError`.

## Performance

- 100 000 entradas en 50 carpetas: `list_subfolders` por debajo de 1 s (test `slow`). Recorre la tabla una vez con dos
  funciones Python por fila; no hay índice útil para un prefijo de ruta relativa, igual que `search`.

## Seguridad

- `folder` y `parent` solo como parámetros SQL; `normalize_cache_folder` rechaza `..`, `.`, segmentos vacíos y
  caracteres de control. No tocan el sistema de ficheros.

## Tipado

- `ruff` y `mypy` limpios (98 ficheros). Doctests de `normalize_cache_folder`, `list_subfolders` y `guess_mime_type`.

## Deuda técnica

- `guess_mime_type` lleva su propia tabla de tipos de Office y OpenDocument (14 extensiones) en vez de
  `mimetypes.add_type`, que cambiaría el estado global del proceso que use la librería.

## A6 (PDF sin tipo en CALIDAD_VD)

No es un fallo de la librería: el último escaneo del proyecto (2026-11-13) es anterior a la 1.5.0 (2026-11-16), que
empezó a guardar los metadatos de fichero; `_refresh_file_metadata` los rellenará al reescanear.

## Pruebas

- Suite completa: 1530 passed, 9 skipped. Nuevos en `tests/unit/test_cache_subfolders.py`.
- `zensical build --strict` sin avisos.

**Veredicto**: sin bloqueantes. C1 del AUDIT_PLAN (CI de Windows con 3.14) depende de que el CI de este PR pase ahora
que lxml 6.2.1 tiene wheel.
