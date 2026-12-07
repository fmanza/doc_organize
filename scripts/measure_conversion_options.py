"""Medición de las opciones de conversión de 3.3.0: `images_scale` (G60) y `DoclingDocument` sin pérdida (G61).

Herramienta de medición, **no** API ni test: usa internos del conversor y los modelos de Docling que haya en la caché
local de Hugging Face (`HF_HUB_OFFLINE=1`: no descarga nada; si falta un modelo, falla). No se empaqueta. El corpus es
sintético (PDF hechos con matplotlib, un HTML y un Markdown): no lee documentos del usuario.

G60
    Convierte los PDF con `extract_images=True` y escala 1.0 frente a 2.0, `--repeat` veces cada una, alternando el
    orden. Cada repetición corre en un proceso propio, con un documento de calentamiento para que la carga de los
    modelos no cuente. Mide los segundos por página, el tamaño de `img/<stem>/` y la memoria máxima del proceso.

G61
    Para cada documento, el tamaño de `save_as_json` (`PLACEHOLDER` y, si hay imágenes, `EMBEDDED`), en plano y con
    gzip; el tiempo de escribirlo; y el de `load_from_json` más volver a trocear, frente al de convertir. Aplica la
    puerta D-6 del PLAN: mediana con gzip ≤ 2 × (`.md` + `.json`) y escribir más leer ≤ 10 % de la conversión.

Uso (desde la raíz del repo, con el `.venv`):

    python scripts/measure_conversion_options.py [--out <carpeta>] [--repeat 3]

Escribe `informe.md` y `resultados.json` en `--out` (por defecto, una carpeta temporal) y el informe por la salida.
"""

from __future__ import annotations

import argparse
import asyncio
import gzip
import json
import os
import statistics
import subprocess
import sys
import tempfile
import time

from pathlib import Path
from typing import Any

SCALES = (1.0, 2.0)
PDF_PAGES = {"figuras.pdf": 6, "tablas.pdf": 4}


# --- Corpus sintético ----------------------------------------------------------------------------------------------


def _make_pdf(path: Path, pages: int, *, tables: bool) -> None:
    """PDF de `pages` páginas A4 con texto, una figura rasterizada, un gráfico vectorial y, con `tables`, una tabla."""
    import matplotlib

    matplotlib.use("Agg")
    matplotlib.rcParams["pdf.fonttype"] = 42  # TrueType incrustada: texto extraíble sin OCR
    import matplotlib.pyplot as plt
    import numpy as np

    from matplotlib.backends.backend_pdf import PdfPages

    rng = np.random.default_rng(len(path.name) * 1000 + pages)
    with PdfPages(path) as pdf:
        for page in range(1, pages + 1):
            fig = plt.figure(figsize=(8.27, 11.69))
            fig.text(0.1, 0.94, f"Informe sintético · página {page}", fontsize=16)
            body = " ".join(f"Frase {n} de la página {page} con texto corrido para el análisis de la maqueta." for n in range(6))
            fig.text(0.1, 0.86, "\n".join(body[i : i + 95] for i in range(0, len(body), 95)), fontsize=9, va="top")
            raster = fig.add_axes((0.1, 0.52, 0.38, 0.22))
            raster.imshow(rng.random((120, 180, 3)), interpolation="nearest")
            raster.set_axis_off()
            chart = fig.add_axes((0.56, 0.52, 0.36, 0.22))
            chart.plot(range(12), rng.random(12).cumsum(), marker="o")
            chart.set_title(f"Serie {page}")
            if tables:
                table_axes = fig.add_axes((0.1, 0.12, 0.8, 0.3))
                table_axes.set_axis_off()
                rows = [[f"Partida {page}.{r}", f"{rng.integers(100, 9999)},00", f"{rng.integers(-20, 20)} %"] for r in range(8)]
                table_axes.table(cellText=rows, colLabels=["Partida", "Importe", "Variación"], loc="center")
            pdf.savefig(fig)
            plt.close(fig)


def _make_corpus(folder: Path) -> list[Path]:
    folder.mkdir(parents=True, exist_ok=True)
    _make_pdf(folder / "figuras.pdf", PDF_PAGES["figuras.pdf"], tables=False)
    _make_pdf(folder / "tablas.pdf", PDF_PAGES["tablas.pdf"], tables=True)
    _make_pdf(folder / "calentamiento.pdf", 1, tables=True)
    sections = "".join(
        f"<h2>Sección {s}</h2><p>{'Texto de la sección con contenido de prueba. ' * 12}</p>"
        f"<table><tr><th>Concepto</th><th>Importe</th></tr>{''.join(f'<tr><td>C{s}.{r}</td><td>{r * 10}</td></tr>' for r in range(10))}</table>"
        for s in range(1, 13)
    )
    (folder / "informe.html").write_text(f"<html><body><h1>Informe HTML</h1>{sections}</body></html>", encoding="utf-8")
    notes = "\n\n".join(f"## Nota {n}\n\n{'Contenido de la nota con varias frases. ' * 10}\n\n- punto a\n- punto b" for n in range(1, 25))
    (folder / "notas.md").write_text(f"# Notas\n\n{notes}\n", encoding="utf-8")
    return [folder / name for name in ("figuras.pdf", "tablas.pdf", "informe.html", "notas.md")]


# --- Procesos hijo -------------------------------------------------------------------------------------------------


def _metadata(path: Path) -> Any:
    from doc_organize.core.models import DocumentMetadata

    stat = path.stat()
    return DocumentMetadata(
        full_path=str(path),
        display_name=path.name,
        extension=path.suffix.lstrip(".").lower(),
        size_bytes=stat.st_size,
        modified_time=stat.st_mtime,
        sha256_hash="0" * 64,
    )


def _peak_rss_bytes() -> int:
    if sys.platform == "win32":
        import psutil

        return int(psutil.Process().memory_info().peak_wset)
    import resource

    return int(resource.getrusage(resource.RUSAGE_SELF).ru_maxrss) * 1024


def _folder_bytes(folder: Path | None) -> int:
    return sum(path.stat().st_size for path in folder.rglob("*") if path.is_file()) if folder and folder.is_dir() else 0


async def _child_g60(corpus: Path, out: Path, scale: float) -> dict[str, Any]:
    from doc_organize.converter import DocumentConverter

    documents = []
    async with DocumentConverter() as converter:
        warm = await converter.convert_document(_metadata(corpus / "calentamiento.pdf"), out / "warm", extract_images=True, images_scale=scale)
        assert warm.success, warm.error
        for name, pages in PDF_PAGES.items():
            start = time.perf_counter()
            result = await converter.convert_document(_metadata(corpus / name), out / "g60", extract_images=True, images_scale=scale)
            seconds = time.perf_counter() - start
            assert result.success, result.error
            images = Path(result.images_dir) if result.images_dir else None
            documents.append(
                {
                    "name": name,
                    "pages": pages,
                    "seconds": seconds,
                    "images": len(list(images.iterdir())) if images else 0,
                    "img_bytes": _folder_bytes(images),
                }
            )
    return {"scale": scale, "documents": documents, "peak_rss": _peak_rss_bytes()}


async def _child_g61(corpus: Path, out: Path) -> dict[str, Any]:
    from docling_core.types.doc.base import ImageRefMode
    from docling_core.types.doc.document import DoclingDocument

    from doc_organize.converter import DocumentConverter

    rows = []
    async with DocumentConverter() as converter:
        warm = await converter.convert_document(_metadata(corpus / "calentamiento.pdf"), out / "warm")
        assert warm.success, warm.error
        for path in _corpus_documents(corpus):
            start = time.perf_counter()
            result = await converter.convert_document(_metadata(path), out / "g61")
            convert_s = time.perf_counter() - start
            assert result.success, result.error
            outputs = Path(result.markdown_path).stat().st_size + Path(result.json_path).stat().st_size
            # `save_as_json(image_mode=PLACEHOLDER)` no quita las imágenes que el documento ya lleva: PLACEHOLDER se
            # mide sobre la conversión por defecto (sin imágenes de figura) y EMBEDDED, sobre la de `extract_images`.
            documents = {
                ImageRefMode.PLACEHOLDER: converter._get_docling(False).convert(str(path)).document,
                ImageRefMode.EMBEDDED: converter._get_docling(False, extract_images=True).convert(str(path)).document,
            }
            assert not any(picture.image for picture in documents[ImageRefMode.PLACEHOLDER].pictures)
            pipeline = "pdf" if path.suffix == ".pdf" else "simple"
            row: dict[str, Any] = {"name": path.name, "pipeline": pipeline, "convert_s": convert_s, "outputs_bytes": outputs}
            for mode, document in documents.items():
                if mode is ImageRefMode.EMBEDDED and not any(picture.image for picture in document.pictures):
                    continue
                target = out / "g61" / f"{path.stem}.{mode.value}.docling.json"
                start = time.perf_counter()
                document.save_as_json(target, image_mode=mode)
                write_s = time.perf_counter() - start
                data = target.read_bytes()
                start = time.perf_counter()
                loaded = DoclingDocument.load_from_json(target)
                converter._build_chunks(loaded)
                load_s = time.perf_counter() - start
                row[mode.value] = {
                    "bytes": len(data),
                    "gzip_bytes": len(gzip.compress(data, compresslevel=6)),
                    "write_s": write_s,
                    "load_chunk_s": load_s,
                }
            rows.append(row)
    return {"documents": rows, "peak_rss": _peak_rss_bytes()}


def _corpus_documents(corpus: Path) -> list[Path]:
    return [corpus / name for name in (*PDF_PAGES, "informe.html", "notas.md")]


def _run_child(args: list[str]) -> dict[str, Any]:
    env = {**os.environ, "HF_HUB_OFFLINE": "1", "PYTHONIOENCODING": "utf-8"}
    completed = subprocess.run([sys.executable, __file__, *args], capture_output=True, text=True, encoding="utf-8", env=env, check=False)
    if completed.returncode != 0:
        raise SystemExit(f"Falló el proceso hijo {args}:\n{completed.stderr[-4000:]}")
    return json.loads(completed.stdout.strip().splitlines()[-1])


# --- Informe -------------------------------------------------------------------------------------------------------


def _mib(value: float) -> str:
    return f"{value / 1_048_576:.1f} MiB"


def _g60_report(runs: list[dict[str, Any]]) -> tuple[list[str], dict[str, Any]]:
    lines = [
        "## G60 · `images_scale` (PDF con `extract_images=True`)",
        "",
        "| Escala | s/página (mediana) | s/página (mín.–máx.) | Imágenes | `img/` total | Memoria máxima (mediana) |",
        "|---|---|---|---|---|---|",
    ]
    summary: dict[str, Any] = {}
    pages = sum(PDF_PAGES.values())
    for scale in SCALES:
        mine = [run for run in runs if run["scale"] == scale]
        per_page = [sum(doc["seconds"] for doc in run["documents"]) / pages for run in mine]
        img_bytes = sum(doc["img_bytes"] for doc in mine[0]["documents"])  # las imágenes no cambian entre repeticiones
        images = sum(doc["images"] for doc in mine[0]["documents"])
        peak = statistics.median(run["peak_rss"] for run in mine)
        summary[str(scale)] = {"s_per_page": statistics.median(per_page), "img_bytes": img_bytes, "images": images, "peak_rss": peak}
        lines.append(
            f"| {scale:g} | {statistics.median(per_page):.2f} | {min(per_page):.2f}–{max(per_page):.2f} | {images} | {_mib(img_bytes)} | {_mib(peak)} |"
        )
    base, scaled = summary[str(SCALES[0])], summary[str(SCALES[1])]
    lines += [
        "",
        f"Con {SCALES[1]:g}: tiempo × {scaled['s_per_page'] / base['s_per_page']:.2f}, `img/` × "
        f"{scaled['img_bytes'] / max(base['img_bytes'], 1):.2f}, memoria máxima × {scaled['peak_rss'] / base['peak_rss']:.2f}.",
    ]
    return lines, summary


def _g61_report(result: dict[str, Any]) -> tuple[list[str], dict[str, Any]]:
    lines = [
        "## G61 · `DoclingDocument` sin pérdida",
        "",
        "| Documento | `.md` + `.json` | `PLACEHOLDER` | con gzip | `EMBEDDED` con gzip | Escribir | Leer y trocear | Convertir |",
        "|---|---|---|---|---|---|---|---|",
    ]
    size_ratios, time_ratios = [], []
    for doc in result["documents"]:
        placeholder, embedded = doc["placeholder"], doc.get("embedded")
        size_ratios.append(placeholder["gzip_bytes"] / doc["outputs_bytes"])
        time_ratios.append((placeholder["write_s"] + placeholder["load_chunk_s"]) / doc["convert_s"])
        lines.append(
            f"| {doc['name']} | {doc['outputs_bytes'] / 1024:.0f} KiB | {placeholder['bytes'] / 1024:.0f} KiB | "
            f"{placeholder['gzip_bytes'] / 1024:.0f} KiB | {f'{embedded["gzip_bytes"] / 1024:.0f} KiB' if embedded else '—'} | "
            f"{placeholder['write_s']:.3f} s | {placeholder['load_chunk_s']:.3f} s | {doc['convert_s']:.2f} s |"
        )
    size_ratio, time_ratio = statistics.median(size_ratios), statistics.median(time_ratios)
    passed = size_ratio <= 2 and time_ratio <= 0.10
    lines += [
        "",
        f"Puerta D-6 (todos los documentos): mediana con gzip = {size_ratio:.2f} × (`.md` + `.json`) (límite 2) y "
        f"escribir más leer = {time_ratio:.1%} de la conversión (límite 10 %): **{'pasa' if passed else 'no pasa'}**.",
    ]
    by_pipeline: dict[str, Any] = {}
    for pipeline in ("pdf", "simple"):
        indexes = [i for i, doc in enumerate(result["documents"]) if doc["pipeline"] == pipeline]
        sizes, times = [size_ratios[i] for i in indexes], [time_ratios[i] for i in indexes]
        by_pipeline[pipeline] = {"size_ratio": statistics.median(sizes), "time_ratio": statistics.median(times)}
        lines.append(
            f"- Solo {'PDF' if pipeline == 'pdf' else 'HTML y Markdown'}: {statistics.median(sizes):.2f} × y {statistics.median(times):.1%}."
        )
    return lines, {"size_ratio": size_ratio, "time_ratio": time_ratio, "gate_passed": passed, "by_pipeline": by_pipeline}


def main() -> None:
    parser = argparse.ArgumentParser(description=__doc__.splitlines()[1])
    parser.add_argument("--out", type=Path, default=None, help="Carpeta de resultados (por defecto, una temporal)")
    parser.add_argument("--repeat", type=int, default=3, help="Repeticiones por escala (G60)")
    parser.add_argument("--child", choices=("g60", "g61"), help=argparse.SUPPRESS)
    parser.add_argument("--corpus", type=Path, help=argparse.SUPPRESS)
    parser.add_argument("--scale", type=float, default=1.0, help=argparse.SUPPRESS)
    args = parser.parse_args()

    if args.child == "g60":
        print(json.dumps(asyncio.run(_child_g60(args.corpus, args.out, args.scale))))
        return
    if args.child == "g61":
        print(json.dumps(asyncio.run(_child_g61(args.corpus, args.out))))
        return

    out = args.out or Path(tempfile.mkdtemp(prefix="medicion_conversion_"))
    corpus = out / "corpus"
    _make_corpus(corpus)
    runs = []
    for repetition in range(args.repeat):
        for scale in SCALES if repetition % 2 == 0 else reversed(SCALES):
            child_out = out / f"g60_{scale:g}_{repetition}"
            runs.append(_run_child(["--child", "g60", "--corpus", str(corpus), "--out", str(child_out), "--scale", str(scale)]))
    g61 = _run_child(["--child", "g61", "--corpus", str(corpus), "--out", str(out / "g61")])

    g60_lines, g60_summary = _g60_report(runs)
    g61_lines, g61_summary = _g61_report(g61)
    import platform

    from importlib.metadata import version

    header = [
        "# Medición de las opciones de conversión (3.3.0)",
        "",
        f"{platform.system()} {platform.release()}, {platform.processor() or platform.machine()}, Python {platform.python_version()}, "
        f"docling {version('docling')}, docling-core {version('docling-core')}. Sin GPU para el pipeline (CPU), sin OCR. "
        f"Corpus sintético: {', '.join(f'{name} ({pages} págs.)' for name, pages in PDF_PAGES.items())}, informe.html y notas.md. "
        f"{args.repeat} repeticiones por escala.",
        "",
    ]
    report = "\n".join([*header, *g60_lines, "", *g61_lines, ""])
    (out / "informe.md").write_text(report, encoding="utf-8")
    (out / "resultados.json").write_text(
        json.dumps({"g60": {"runs": runs, "summary": g60_summary}, "g61": {**g61, "summary": g61_summary}}, indent=2), encoding="utf-8"
    )
    print(report)
    print(f"Resultados en {out}")


if __name__ == "__main__":
    main()
