# VERSION · 3.2.0 (G47)

## Commit (PR de la funcionalidad, squash a `develop`)

```
feat(cache): exclusiones en la caché, filtro exclude y borrado de entradas (G47)

Lo excluido de un escaneo después de escanearlo deja de aparecer en los listados y en los recuentos, y se puede borrar
de la caché sin leerla entera. MINOR aditiva: nada cambia de firma.

- CacheExclusions.build(*, roots, exclude_paths, ignore_patterns), covers(file_path) y empty: el criterio de
  EntryFilter.covers_cached (comprobado con un test), validado como ScanOptions.
- exclude= en CacheManager.count_entries, load_cache_page, list_mime_types y list_subfolders (también en solo
  lectura), con py_excluded en SQLite: coste por entrada independiente del número de rutas excluidas.
- CacheManager.delete_excluded(exclude) y delete_entries(paths), en una transacción, devuelven las rutas borradas;
  las salidas en disco no se tocan (receta en la referencia).
```

## Impacto en la API pública

| Nombre | Tipo | Cambio |
|---|---|---|
| `CacheExclusions` | Nuevo en `__all__` y `doc_organize.cache` | G47 |
| `CacheManager.count_entries`, `load_cache_page`, `list_mime_types`, `list_subfolders` | Parámetro nuevo `exclude=None`, solo por nombre | G47 |
| `CacheManager.delete_excluded`, `CacheManager.delete_entries` | Métodos nuevos | G47 |

## Rollback

`git revert` del squash en `develop`. No cambia el esquema de `cache.db`: la función `py_excluded` solo existe en la
conexión. Lo ya borrado con `delete_*` vuelve a la caché en el siguiente escaneo que lo recorra.

## Pruebas sugeridas en doc_organize_web

- Sustituir `PathFilter` por `CacheExclusions.covers`. Su copia del criterio tiene un detalle distinto: ordena las raíces
  de más larga a más corta; `CacheExclusions` usa la primera que contiene la ruta, como el escaneo. Solo cambia con
  raíces anidadas.
- Listado de documentos con `exclude=` y recuento real de lo excluido (`count_entries()` menos
  `count_entries(exclude=…)`), en lugar del aviso sin recuento.
- «Aplicar exclusiones»: `delete_excluded` y, con las rutas devueltas, borrar las salidas (receta de
  `docs/api/cache.md`, con la comprobación de salidas compartidas).
