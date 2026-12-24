# Inicio rápido

## 1. Crea un proyecto

Un proyecto agrupa la carpeta de conversión, el caché y los duplicados de un
conjunto de documentos bajo una única carpeta raíz.

```bash
python -m doc_organize project create "Mi Proyecto" --location /ruta/a/workspaces
```

Crea `/ruta/a/workspaces/Mi Proyecto/` y lo registra en
`~/.doc_organize/projects.json`.

```bash
python -m doc_organize project list
```

## 2. Busca duplicados y escanea

`deduplicate` y `scan` son dos acciones independientes, en ese orden:

```bash
python -m doc_organize deduplicate --project "Mi Proyecto" --paths /ruta/a/documentos
python -m doc_organize scan --project "Mi Proyecto" --paths /ruta/a/documentos
```

`deduplicate` busca duplicados exactos (por hash SHA-256) y versiones de un mismo
documento en la misma carpeta (`manual_v1`, `manual_v2`), y muestra qué se
conservaría y qué se apartaría. Desde 4.0.0 **no mueve nada** si no se le pide:

```bash
--mode move   # mueve los descartados a duplicados/ (pide confirmación)
--mode copy   # los copia, sin tocar los originales (pide confirmación)
--yes         # no pide confirmación; obligatorio si no hay terminal
```

Cada ejecución queda registrada, sin sobrescribir las
anteriores, en `duplicados/DEDUP_HISTORY.jsonl`.

`scan` escanea `/ruta/a/documentos` recursivamente, convierte los
nuevos/modificados a Markdown + JSON dentro de `Mi Proyecto/Conversión/`
(replicando su estructura de origen) y actualiza el caché. Una segunda
ejecución sobre la misma carpeta solo procesa lo que cambió. Ya no deduplica
por sí solo — para eso está `deduplicate`.

Flags útiles de `scan`:

```bash
--use-ocr                   # reprocesa con OCR los documentos sin capa de texto nativa
--use-gpu                   # OCR acelerado por GPU (requiere el extra ocr-gpu), solo con --use-ocr
--repair-outputs            # rehace los documentos sin cambios cuyo .md o .json falta o está dañado
--force                     # vacía la caché y reconvierte todos los documentos
--include-audio-video       # incluye audio/vídeo (requiere el extra av y ffmpeg)
--extract-images            # extrae las imágenes embebidas a img/<nombre> junto al .md
--use-picture-description   # describe las imágenes en el .json (solo PDF e imágenes)
```

Con los documentos ya convertidos puedes buscar también **duplicados por contenido**
(el mismo texto en un `.docx` y su `.pdf`, versiones reescritas, un anexo contenido
en otro informe). No hay subcomando de CLI: se hace desde Python con
`ContentDuplicateFinder`, ver [Duplicados por contenido](duplicados_por_contenido.md).

## 3. Desde Python

Lo mismo que el CLI, como librería. `ScanCommand` es la orquestación que usa `scan`; las rutas del proyecto salen de
`ProjectLayout`:

```python
import asyncio

from doc_organize import ProjectLayout, ProjectRegistry, ScanCommand


async def main() -> None:
    async with ProjectRegistry() as registry:
        project = await registry.get_project("Mi Proyecto")
    layout = ProjectLayout.for_project(project)

    summary = await ScanCommand().run(
        paths=["/ruta/a/documentos"],
        output_dir=layout.conversion_dir,
        cache_db=layout.cache_db,
        folders_json=layout.folders_json,
    )
    print(summary.render())


asyncio.run(main())
```

La API pública estable son los nombres de `doc_organize.__all__`: ver
[API pública y compatibilidad](../api/publica.md).

La librería no incluye interfaz web: es [doc_organize_web](https://github.com/fmanza/doc_organize_web), un proyecto
aparte. Si venías de la web integrada (retirada en 1.0.0), lee [De la web integrada a doc_organize_web](migracion_web.md).

## 4. Uso avanzado sin proyecto

`scan` y `deduplicate` también funcionan sin `--project`, indicando las rutas
explícitamente:

```bash
python -m doc_organize scan \
  --paths /ruta/a/documentos \
  --output-dir ./Conversión \
  --cache-file ./cache.db

python -m doc_organize deduplicate \
  --paths /ruta/a/documentos \
  --duplicates-dir ./duplicados
```
