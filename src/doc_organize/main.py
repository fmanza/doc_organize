"""
CLI de doc_organize: gestión de proyectos, escaneo/conversión de documentos (Fase D-1) y exportación (L-7).
"""

import argparse
import asyncio
import sys

from pathlib import Path

from doc_organize.core.constants import DEDUP_REPORT_JSON_NAME
from doc_organize.core.exceptions import DocOrganizeError, InvalidPathError
from doc_organize.core.models import DedupEventType, DeduplicationReport, DuplicateReason, ScanOptions
from doc_organize.export import (
    load_cache_entries,
    load_context_history,
    load_scan_error_history,
    preview_project_zip,
    write_cache_xlsx,
    write_context_history_xlsx,
    write_project_zip,
    write_scan_errors_xlsx,
)
from doc_organize.projects import ProjectLayout, ProjectRegistry
from doc_organize.scan import DeduplicationSummary, ScanCommand, ScanSummary
from doc_organize.utils.av_detector import detect_av_status
from doc_organize.utils.logging import configure_logging, get_logger

logger = get_logger(__name__)

__all__ = ["DeduplicationSummary", "ScanCommand", "ScanSummary", "build_parser", "main"]


def build_parser() -> argparse.ArgumentParser:
    """Construye el parser de argumentos del CLI de doc_organize."""
    parser = argparse.ArgumentParser(prog="python -m doc_organize", description="doc_organize CLI")
    subparsers = parser.add_subparsers(dest="command", required=True)

    registry_flag = argparse.ArgumentParser(add_help=False)
    registry_flag.add_argument(
        "--registry-path",
        help="Ruta alternativa al registro de proyectos (por defecto ~/.doc_organize/projects.json)",
    )

    project_parser = subparsers.add_parser("project", help="Gestión de proyectos (REQ-008)")
    project_subparsers = project_parser.add_subparsers(dest="project_command", required=True)

    create_parser = project_subparsers.add_parser("create", help="Crear un proyecto nuevo", parents=[registry_flag])
    create_parser.add_argument("name", help="Nombre único del proyecto")
    create_parser.add_argument("--location", required=True, help="Carpeta padre donde crear el proyecto")

    project_subparsers.add_parser("list", help="Listar proyectos existentes", parents=[registry_flag])

    scan_parser = subparsers.add_parser("scan", help="Escanear, cachear y convertir documentos", parents=[registry_flag])
    scan_parser.add_argument("--paths", nargs="+", required=True, help="Carpetas de entrada a escanear")
    scan_parser.add_argument("--project", help="Nombre de un proyecto existente (REQ-008)")
    scan_parser.add_argument("--output-dir", help="Carpeta de salida de conversión (uso avanzado sin proyecto)")
    scan_parser.add_argument("--cache-file", help="Ruta a cache.db (uso avanzado sin proyecto)")
    scan_parser.add_argument("--use-ocr", action="store_true", help="Reprocesar con OCR los documentos que lo necesiten")
    scan_parser.add_argument("--use-gpu", action="store_true", help="Usar motor OCR acelerado por GPU (EasyOCR) si --use-ocr")
    scan_parser.add_argument("--force", action="store_true", help="Forzar rescan completo: vacía la caché y reconvierte todos los documentos")
    scan_parser.add_argument(
        "--repair-outputs",
        action="store_true",
        help="Volver a convertir los documentos sin cambios cuyo .md o .json falta o está dañado (4.3.0)",
    )
    scan_parser.add_argument(
        "--include-audio-video",
        action="store_true",
        help="Incluir también audio/vídeo en el escaneo (requiere el extra [av] y el binario ffmpeg)",
    )
    scan_parser.add_argument(
        "--extract-images",
        action="store_true",
        help="Extraer las imágenes embebidas a 'img/<nombre>' junto al .md y referenciarlas, en vez del placeholder por defecto",
    )
    scan_parser.add_argument(
        "--use-picture-description",
        action="store_true",
        help="Generar descripción textual de imágenes (modelo local ligero) en el .json, solo para documentos PDF/imagen",
    )

    dedup_parser = subparsers.add_parser("deduplicate", help="Buscar duplicados y, si se pide, apartarlos (REQ-005)", parents=[registry_flag])
    dedup_parser.add_argument("--paths", nargs="+", required=True, help="Carpetas de entrada a deduplicar")
    dedup_parser.add_argument("--project", help="Nombre de un proyecto existente (REQ-008)")
    dedup_parser.add_argument("--duplicates-dir", help="Carpeta de duplicados (uso avanzado sin proyecto)")
    dedup_parser.add_argument(
        "--mode",
        choices=["report_only", "copy", "move"],
        default="report_only",
        help="Qué hacer con los descartados: solo informar (por defecto, 4.0.0), copiarlos o moverlos a la carpeta de duplicados",
    )
    dedup_parser.add_argument("--yes", action="store_true", help="Con --mode copy o move, no pedir confirmación (obligatorio sin terminal)")

    _add_export_parser(subparsers, registry_flag)

    return parser


_XLSX_OUTPUT_HELP = "Ruta del .xlsx a escribir (se sobrescribe si existe)"


def _add_export_parser(subparsers: argparse._SubParsersAction[argparse.ArgumentParser], registry_flag: argparse.ArgumentParser) -> None:
    """`export zip | cache-xlsx | errors-xlsx | context-xlsx` (L-7, 1.5.0): rutas de un proyecto del registro o explícitas."""
    sources = argparse.ArgumentParser(add_help=False, parents=[registry_flag])
    sources.add_argument("--project", help="Nombre de un proyecto existente (REQ-008)")
    sources.add_argument("--output-root", help="Raíz de salidas del proyecto (contiene Conversión/), sin --project")
    sources.add_argument("--state-root", help="Raíz del estado (cache.db, errores_escaneo/, duplicados/) si no es la de salidas")
    sources.add_argument("--cache-file", nargs="+", help="Una o varias cache.db (por defecto la del proyecto)")

    export_parser = subparsers.add_parser("export", help="Exportar un proyecto: ZIP, Excel de caché o Excel de errores (L-7)")
    export_subparsers = export_parser.add_subparsers(dest="export_command", required=True)

    zip_parser = export_subparsers.add_parser("zip", help="ZIP con Conversión/, cache_export.json y DEDUP_REPORT.json (si existe)", parents=[sources])
    zip_target = zip_parser.add_mutually_exclusive_group(required=True)
    zip_target.add_argument("-o", "--output", help="Ruta del ZIP a escribir (se sobrescribe si existe)")
    zip_target.add_argument("--preview", action="store_true", help="Solo mostrar cuántos ficheros y bytes incluiría el ZIP")

    cache_parser = export_subparsers.add_parser("cache-xlsx", help="Excel con todas las entradas de la caché", parents=[sources])
    cache_parser.add_argument("-o", "--output", required=True, help=_XLSX_OUTPUT_HELP)

    errors_parser = export_subparsers.add_parser("errors-xlsx", help="Excel de errores de escaneo: estado actual e histórico", parents=[sources])
    errors_parser.add_argument("-o", "--output", required=True, help=_XLSX_OUTPUT_HELP)
    errors_parser.add_argument("--errors-log", nargs="+", help="Uno o varios SCAN_ERRORS_HISTORY.jsonl (por defecto el del proyecto)")

    context_parser = export_subparsers.add_parser(
        "context-xlsx", help="Excel del historial del contexto: construcciones y documentos que cambiaron (1.5.0)", parents=[sources]
    )
    context_parser.add_argument("-o", "--output", required=True, help=_XLSX_OUTPUT_HELP)
    context_parser.add_argument("--history-log", nargs="+", help="Uno o varios CONTEXT_HISTORY.jsonl (por defecto el del proyecto)")


def _registry(args: argparse.Namespace) -> ProjectRegistry:
    registry_path = getattr(args, "registry_path", None)
    return ProjectRegistry(registry_path) if registry_path else ProjectRegistry()


async def _resolve_scan_paths(args: argparse.Namespace) -> tuple[Path, Path, Path]:
    """Resuelve (output_dir, cache_db, folders_json) para `scan`.

    Si se indica --project, las rutas se derivan de su carpeta raíz. Los flags
    explícitos (--output-dir, --cache-file) tienen prioridad si se combinan con
    --project (con warning), tal como especifica REQ-008. `scan` ya no
    deduplica (ver `deduplicate`, acción separada) así que no resuelve
    `duplicates_dir` — solo lo necesita `_resolve_dedup_paths`.
    """
    explicit_any = bool(args.output_dir or args.cache_file)

    if args.project:
        async with _registry(args) as registry:
            project = await registry.get_project(args.project)
        root = Path(project.root_path)
        if explicit_any:
            logger.warning("Se combinó --project con flags explícitos; los flags explícitos tienen prioridad sobre las rutas derivadas del proyecto.")
        layout = ProjectLayout(root)
        output_dir = Path(args.output_dir) if args.output_dir else layout.conversion_dir
        cache_db = Path(args.cache_file) if args.cache_file else layout.cache_db
        return output_dir, cache_db, layout.folders_json

    if not args.output_dir or not args.cache_file:
        raise DocOrganizeError("Sin --project, hay que indicar --output-dir y --cache-file explícitamente.")
    output_dir = Path(args.output_dir)
    cache_db = Path(args.cache_file)
    return output_dir, cache_db, ProjectLayout(output_dir.parent).folders_json


async def _resolve_dedup_paths(args: argparse.Namespace) -> tuple[Path, Path]:
    """Resuelve (duplicates_dir, folders_json) para `deduplicate`.

    A diferencia de `_resolve_scan_paths`, esta acción no convierte ni cachea
    nada, así que no exige --output-dir/--cache-file cuando no hay --project:
    solo necesita saber dónde mover los duplicados.
    """
    if args.project:
        async with _registry(args) as registry:
            project = await registry.get_project(args.project)
        root = Path(project.root_path)
        if args.duplicates_dir:
            logger.warning("Se combinó --project con --duplicates-dir; el flag explícito tiene prioridad sobre la ruta derivada del proyecto.")
        layout = ProjectLayout(root)
        duplicates_dir = Path(args.duplicates_dir) if args.duplicates_dir else layout.duplicates_dir
        return duplicates_dir, layout.folders_json

    if not args.duplicates_dir:
        raise DocOrganizeError("Sin --project, hay que indicar --duplicates-dir explícitamente.")
    duplicates_dir = Path(args.duplicates_dir)
    return duplicates_dir, ProjectLayout(duplicates_dir.parent).folders_json


async def _resolve_export_layout(args: argparse.Namespace) -> ProjectLayout:
    """Rutas de `export`: las del proyecto `--project` o las de `--output-root`, con `--state-root` opcional."""
    state_root = Path(args.state_root) if args.state_root else None
    if args.project and args.output_root:
        raise DocOrganizeError("Indica --project o --output-root, no ambos.")
    if args.project:
        async with _registry(args) as registry:
            project = await registry.get_project(args.project)
        return ProjectLayout.for_project(project, state_root=state_root)
    if not args.output_root:
        raise DocOrganizeError("Indica --project o --output-root.")
    return ProjectLayout(Path(args.output_root), state_root=state_root)


async def _run_export(args: argparse.Namespace) -> int:
    layout = await _resolve_export_layout(args)
    cache_dbs = [Path(cache_file) for cache_file in args.cache_file] if args.cache_file else [layout.cache_db]
    entries = await load_cache_entries(cache_dbs)

    if args.export_command == "zip" and args.preview:
        stats = preview_project_zip(entries, layout=layout)
        print(f"El ZIP incluiría {stats.file_count} ficheros ({stats.total_size_bytes} bytes sin comprimir).")
        return 0

    output = Path(args.output)
    if not output.parent.is_dir():
        raise InvalidPathError(f"No existe la carpeta de destino '{output.parent}'.")
    if args.export_command == "zip":
        stats = write_project_zip(output, entries, layout=layout)
        print(f"ZIP escrito en '{output}': {stats.file_count} ficheros ({stats.total_size_bytes} bytes sin comprimir).")
    elif args.export_command == "cache-xlsx":
        rows = write_cache_xlsx(output, entries)
        print(f"Excel de caché escrito en '{output}': {rows} filas.")
    elif args.export_command == "context-xlsx":
        history_logs = [Path(log) for log in args.history_log] if args.history_log else [layout.context_history]
        rows = write_context_history_xlsx(output, load_context_history(history_logs))
        print(f"Excel del historial del contexto escrito en '{output}': {rows} filas.")
    else:
        history_logs = [Path(log) for log in args.errors_log] if args.errors_log else [layout.scan_errors_log]
        rows = write_scan_errors_xlsx(output, entries, load_scan_error_history(history_logs))
        print(f"Excel de errores escrito en '{output}': {rows} filas.")
    return 0


async def _run_project_create(args: argparse.Namespace) -> int:
    async with _registry(args) as registry:
        project = await registry.create_project(args.name, Path(args.location))
    print(f"Proyecto creado: '{project.name}' en '{project.root_path}'")
    return 0


async def _run_project_list(args: argparse.Namespace) -> int:
    async with _registry(args) as registry:
        projects = await registry.list_projects()

    if not projects:
        print("No hay proyectos registrados.")
    else:
        for project in projects:
            missing = "" if Path(project.root_path).exists() else "  [carpeta no encontrada]"
            print(f"{project.name}\t{project.root_path}\t{project.created_at}{missing}")
    return 0


async def _run_scan(args: argparse.Namespace) -> int:
    if args.include_audio_video:
        # Pre-check ANTES de tocar cache_db: sin esto, un escaneo con audio/vídeo sin
        # el extra [av]/ffmpeg instalados fallaría archivo por archivo con una traza
        # críptica de docling, en vez de un mensaje claro de qué falta instalar.
        av_status = detect_av_status()
        if not av_status.ready:
            raise DocOrganizeError(av_status.instructions)

    output_dir, cache_db, folders_json = await _resolve_scan_paths(args)
    state = ProjectLayout(folders_json.parent)
    error_log_path = state.scan_errors_log
    history_log_path = state.scan_history_log
    summary = await ScanCommand().run(
        paths=args.paths,
        output_dir=output_dir,
        cache_db=cache_db,
        folders_json=folders_json,
        options=ScanOptions(
            use_ocr=args.use_ocr,
            use_gpu=args.use_gpu,
            force=args.force,
            repair_outputs=args.repair_outputs,
            include_audio_video=args.include_audio_video,
            extract_images=args.extract_images,
            use_picture_description=args.use_picture_description,
        ),
        error_log_path=error_log_path,
        history_log_path=history_log_path,
    )
    print(summary.render())
    return 0


async def _run_deduplicate(args: argparse.Namespace) -> int:
    duplicates_dir, folders_json = await _resolve_dedup_paths(args)
    if args.mode != "report_only" and not args.yes and not _confirm_dedup(args.mode, duplicates_dir):
        print("No se ha tocado ningún fichero.")
        return 1
    summary = DeduplicationSummary(mode=args.mode)
    async for event in ScanCommand().deduplicate_streaming(
        paths=args.paths, duplicates_dir=duplicates_dir, folders_json=folders_json, mode=args.mode
    ):
        if event.event is DedupEventType.COMPLETED:
            summary = DeduplicationSummary(**event.data, mode=args.mode)
    report_path = duplicates_dir / DEDUP_REPORT_JSON_NAME
    if args.mode == "report_only" and summary.groups_found:
        report = DeduplicationReport.model_validate_json(await asyncio.to_thread(report_path.read_text, encoding="utf-8"))
        print(_render_groups(report))
    print(summary.render())
    print(f"Informe: {report_path}")
    if args.mode == "report_only" and summary.moved:
        print("Para apartarlos, repite la orden con --mode move (o --mode copy, que no toca los originales).")
    return 0


def _confirm_dedup(mode: str, duplicates_dir: Path) -> bool:
    """Pide confirmación antes de mover o copiar (4.0.0).

    Raises:
        DocOrganizeError: No hay terminal donde preguntar: hay que pasar `--yes`.
    """
    no_terminal = DocOrganizeError(f"--mode {mode} necesita confirmación y no hay terminal donde pedirla: añade --yes.")
    if not sys.stdin.isatty():
        raise no_terminal
    action = "moverán" if mode == "move" else "copiarán"
    try:
        answer = input(f"Los duplicados y las versiones antiguas se {action} a '{duplicates_dir}'. ¿Continuar? [s/N] ")
    except EOFError as exc:  # en Windows, `NUL` dice que es una terminal
        raise no_terminal from exc
    return answer.strip().lower() in {"s", "si", "sí"}


def _render_groups(report: DeduplicationReport) -> str:
    """Qué se conservaría y qué se apartaría en cada grupo."""
    lines = []
    for group in report.groups:
        lines.append("Mismo fichero:" if group.reason is DuplicateReason.EXACT_DUPLICATE else "Versiones del mismo documento:")
        lines.append(f"  se conserva  {group.canonical_doc.full_path}")
        lines.extend(f"  se aparta    {doc.full_path}" for doc in group.duplicates)
    return "\n".join(lines)


def main(argv: list[str] | None = None) -> int:
    """Punto de entrada del CLI (`python -m doc_organize ...`).

    Configura el logging de todo el proceso (consola + fichero con rotación diaria,
    ver `utils.logging.configure_logging`) antes de despachar cualquier subcomando. Es el
    único punto donde se llama a `configure_logging()`: la librería no lo hace por su
    cuenta, para no imponer esa configuración global a quien la embebe.

    Desde 1.0.0 no hay subcomandos `web`, `tenant` ni `user` (L-11): la interfaz web es
    doc_organize_web.
    """
    configure_logging()
    parser = build_parser()
    args = parser.parse_args(argv)

    try:
        if args.command == "project" and args.project_command == "create":
            return asyncio.run(_run_project_create(args))
        if args.command == "project" and args.project_command == "list":
            return asyncio.run(_run_project_list(args))
        if args.command == "scan":
            return asyncio.run(_run_scan(args))
        if args.command == "deduplicate":
            return asyncio.run(_run_deduplicate(args))
        if args.command == "export":
            return asyncio.run(_run_export(args))
    except DocOrganizeError as exc:
        print(f"Error: {exc}", file=sys.stderr)
        return 1

    parser.error("Comando no reconocido")
    return 2


if __name__ == "__main__":
    sys.exit(main())
