"""
Registro local de proyectos (REQ-008).
"""

import asyncio
import json
import shutil

from datetime import UTC, datetime
from pathlib import Path
from typing import Self

from doc_organize.core.exceptions import (
    ProjectAlreadyExistsError,
    ProjectError,
    ProjectNameError,
    ProjectNotFoundError,
)
from doc_organize.core.models import Project
from doc_organize.projects._registry_lock import registry_lock
from doc_organize.utils.atomic_write import write_text_atomic
from doc_organize.utils.logging import get_logger
from doc_organize.utils.path_utils import move_tree, remove_tree, safe_path_join
from doc_organize.validators.project_validator import ProjectValidator

_DEFAULT_REGISTRY_PATH = Path.home() / ".doc_organize" / "projects.json"


class ProjectRegistry:
    """Registro local de proyectos: crea, lista y abre proyectos (REQ-008).

    Vive en `~/.doc_organize/projects.json` por defecto — fuera de cualquier
    proyecto concreto, porque cada proyecto puede estar en una ubicación distinta
    elegida por el usuario. Las escrituras son poco frecuentes (crear un proyecto es
    una acción deliberada y rara, no un hot path como `cache.db`): un `asyncio.Lock` en
    proceso, un bloqueo entre procesos (`projects.json.lock`) mientras se lee, se cambia y
    se guarda, y escritura atómica (3.5.3: antes, dos procesos podían perder un alta).

    Desde 1.0.0 no hay tenants (L-12): la unicidad del nombre es de todo el registro. Un
    `projects.json` antiguo con `tenant_id` se sigue leyendo (el campo se ignora y desaparece
    en la siguiente escritura); si traía el mismo nombre en dos tenants, `get_project` devuelve
    el primero.

    Attributes:
        registry_path (Path): Ruta al fichero JSON del registro.
        logger (logging.Logger): Logger estructurado de la instancia.

    Example:
        >>> import asyncio, tempfile
        >>> from pathlib import Path
        >>> async def main():
        ...     base_location = Path(tempfile.mkdtemp())
        ...     registry_path = base_location / "projects.json"
        ...     async with ProjectRegistry(registry_path) as registry:
        ...         project = await registry.create_project("Mi Proyecto", base_location)
        ...         all_projects = await registry.list_projects()
        ...         return len(all_projects)
        >>> asyncio.run(main())
        1
    """

    def __init__(self, registry_path: str | Path = _DEFAULT_REGISTRY_PATH) -> None:
        self.registry_path = Path(registry_path)
        self.logger = get_logger(__name__)
        self._validator = ProjectValidator()
        self._lock = asyncio.Lock()

    async def __aenter__(self) -> Self:
        await asyncio.to_thread(self.registry_path.parent.mkdir, parents=True, exist_ok=True)
        return self

    async def __aexit__(self, *exc_info: object) -> None:
        return None

    async def create_project(self, name: str, base_location: str | Path) -> Project:
        """Crea un proyecto nuevo bajo `base_location` y lo registra.

        Orden de operaciones (para no dejar estado parcial): valida nombre y
        unicidad en memoria -> crea la carpeta en disco -> escribe `project.json`
        dentro -> registra en `projects.json`. Si falla después de crear la carpeta,
        se hace rollback (se borra) antes de propagar el error.

        Args:
            name: Nombre candidato del proyecto (se valida y normaliza).
            base_location: Carpeta padre, ya existente, donde crear `<name>/`.

        Returns:
            El `Project` creado y registrado.

        Raises:
            ProjectNameError: Si el nombre no es válido.
            ProjectAlreadyExistsError: Si ya existe un proyecto con ese nombre (case-insensitive).
            ProjectError: Si `base_location` no existe/no es carpeta, o falla la creación.
        """
        validation = self._validator.validate_name(name)
        if not validation.is_valid or validation.normalized_name is None:
            raise ProjectNameError("; ".join(validation.warnings))
        normalized_name = validation.normalized_name

        base_path = Path(base_location)
        if not base_path.is_dir():
            raise ProjectError(f"La ubicación base no existe o no es una carpeta: {base_location}")

        async with self._lock, registry_lock(self.registry_path):
            projects = await self._load()
            if any(p.name.lower() == normalized_name.lower() for p in projects):
                raise ProjectAlreadyExistsError(normalized_name)

            project_root = safe_path_join(base_path, normalized_name)

            try:
                await asyncio.to_thread(project_root.mkdir, parents=False, exist_ok=False)
            except FileExistsError as exc:
                raise ProjectError(f"Ya existe una carpeta en '{project_root}' (no registrada por doc_organize).") from exc
            except OSError as exc:
                raise ProjectError(f"No se pudo crear la carpeta del proyecto en '{project_root}': {exc}") from exc

            try:
                project = Project(
                    name=normalized_name,
                    root_path=str(project_root),
                    created_at=datetime.now(UTC).isoformat(),
                )
                await asyncio.to_thread(
                    (project_root / "project.json").write_text,
                    project.model_dump_json(indent=2),
                    encoding="utf-8",
                )
                projects.append(project)
                await self._save(projects)
            except Exception as exc:
                # Rollback defensivo: si crear/guardar el proyecto falla, eliminamos la carpeta.
                # Capturamos Exception amplia para robustecer ante errores inesperados
                # (I/O, validación, JSON, etc.), pero siempre hacemos cleanup.
                self.logger.warning(
                    "Error al crear proyecto '%s' en '%s': %s. Limpiando carpeta de creación incompleta...",
                    normalized_name,
                    project_root,
                    exc,
                    exc_info=True,
                )
                await asyncio.to_thread(shutil.rmtree, project_root, ignore_errors=True)
                raise

        self.logger.info("Proyecto creado: '%s' en '%s'", normalized_name, project_root)
        return project

    async def list_projects(self) -> list[Project]:
        """Lista los proyectos del registro (no verifica que sus carpetas sigan existiendo)."""
        async with self._lock:
            projects = await self._load()
        return projects

    async def get_project(self, name: str) -> Project:
        """Devuelve el proyecto `name` (comparación de nombre case-insensitive).

        Raises:
            ProjectNotFoundError: Si no hay ningún proyecto con ese nombre.
        """
        async with self._lock:
            projects = await self._load()
        for project in projects:
            if project.name.lower() == name.lower():
                return project
        raise ProjectNotFoundError(name)

    async def delete_project(self, name: str) -> None:
        """Elimina `name` del registro y borra su carpeta de trabajo por completo.

        Orden de operaciones (mismo criterio que `create_project`, invertido): se
        borra primero la carpeta en disco -> si tiene éxito, se quita del registro.
        Si el borrado físico falla a mitad, el proyecto sigue registrado (y
        visible) para poder reintentarlo, en vez de desregistrar un proyecto cuya
        carpeta puede seguir ocupando espacio en disco.

        Args:
            name: Nombre del proyecto a eliminar.

        Raises:
            ProjectNotFoundError: Si no hay ningún proyecto con ese nombre.
            ProjectError: Si la carpeta del proyecto no se pudo borrar por completo.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     base_location = Path(tempfile.mkdtemp())
            ...     async with ProjectRegistry(base_location / "projects.json") as registry:
            ...         await registry.create_project("Temporal", base_location)
            ...         await registry.delete_project("Temporal")
            ...         return await registry.list_projects()
            >>> asyncio.run(main())
            []
        """
        async with self._lock:
            projects = await self._load()
            project = next((p for p in projects if p.name.lower() == name.lower()), None)
            if project is None:
                raise ProjectNotFoundError(name)

            root_path = Path(project.root_path)
            if root_path.exists():
                try:
                    await asyncio.to_thread(remove_tree, root_path)
                except OSError as exc:
                    raise ProjectError(f"No se pudo eliminar la carpeta del proyecto '{root_path}': {exc}") from exc

            # Borrar puede tardar minutos: el registro se relee ya con el bloqueo, por si otro proceso lo cambió.
            async with registry_lock(self.registry_path):
                await self._save([p for p in await self._load() if (p.name, p.root_path) != (project.name, project.root_path)])

        self.logger.info("Proyecto eliminado: '%s', carpeta '%s' borrada", name, root_path)

    async def move_project_root(self, name: str, destination_parent: str | Path) -> Project:
        """Mueve la carpeta raíz de `name` a `<destination_parent>/<name>/`.

        `destination_parent` debe ser una carpeta ya existente (la carpeta padre
        de destino, elegida por el usuario, no la ruta final) — igual que
        `base_location` en `create_project`. Usa `move_tree`: rename atómico si es
        el mismo volumen, si no copiar y borrar el origen (como `shutil.move`, pero
        el borrado también puede con ficheros de solo lectura de Windows, 1.1.1).

        Si el movimiento físico tiene éxito pero no se puede persistir el
        registro actualizado, se revierte el movimiento (misma carpeta física de
        vuelta al origen) antes de propagar el error, para no dejar el registro
        apuntando a una ruta que ya no coincide con el disco.

        Args:
            name: Nombre del proyecto a mover.
            destination_parent: Carpeta padre de destino, ya existente.

        Returns:
            El `Project` actualizado, con el nuevo `root_path`.

        Raises:
            ProjectNotFoundError: Si no hay ningún proyecto con ese nombre.
            ProjectError: Si `destination_parent` no existe, si el destino ya
                contiene una carpeta con ese nombre, si la carpeta actual del
                proyecto no existe, o si el destino es la ubicación actual.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     base_location = Path(tempfile.mkdtemp())
            ...     new_location = Path(tempfile.mkdtemp())
            ...     async with ProjectRegistry(base_location / "projects.json") as registry:
            ...         await registry.create_project("Movil", base_location)
            ...         moved = await registry.move_project_root("Movil", new_location)
            ...         return Path(moved.root_path).resolve() == (new_location / "Movil").resolve()
            >>> asyncio.run(main())
            True
        """
        destination_base = Path(destination_parent)
        if not destination_base.is_dir():
            raise ProjectError(f"La carpeta de destino no existe o no es una carpeta: {destination_parent}")

        async with self._lock:
            projects = await self._load()
            project = next((p for p in projects if p.name.lower() == name.lower()), None)
            if project is None:
                raise ProjectNotFoundError(name)

            old_root = Path(project.root_path)
            new_root = safe_path_join(destination_base, project.name)
            if new_root == old_root:
                raise ProjectError("El destino elegido es la ubicación actual del proyecto.")
            if new_root.exists():
                raise ProjectError(f"Ya existe una carpeta en el destino: {new_root}")
            if not old_root.is_dir():
                raise ProjectError(f"La carpeta actual del proyecto no existe: {old_root}")

            try:
                await asyncio.to_thread(move_tree, old_root, new_root)
            except OSError as exc:
                raise ProjectError(f"No se pudo mover la carpeta del proyecto de '{old_root}' a '{new_root}': {exc}") from exc
            updated = project.model_copy(update={"root_path": str(new_root)})
            try:
                # Mover puede tardar minutos: el registro se relee ya con el bloqueo, por si otro proceso lo cambió.
                async with registry_lock(self.registry_path):
                    current = await self._load()
                    index = next((i for i, p in enumerate(current) if (p.name, p.root_path) == (project.name, project.root_path)), None)
                    if index is None:
                        raise ProjectNotFoundError(name)
                    current[index] = updated
                    await self._save(current)
            except Exception as exc:
                # Rollback defensivo: si fallar guardar el proyecto actualizado, revertimos
                # la carpeta a su ubicación anterior. Captura Exception amplia para robustecer
                # ante errores inesperados (I/O, JSON, etc.), pero siempre hace rollback.
                self.logger.warning(
                    "Error al guardar proyecto '%s' tras mover a '%s': %s. Revirtiendo cambios de ubicación...", name, new_root, exc, exc_info=True
                )
                await asyncio.to_thread(move_tree, new_root, old_root)
                raise

        self.logger.info("Proyecto '%s' movido de '%s' a '%s'", name, old_root, new_root)
        return updated

    async def _load(self) -> list[Project]:
        if not self.registry_path.exists():
            return []
        raw = await asyncio.to_thread(self.registry_path.read_text, encoding="utf-8")
        try:
            payload = json.loads(raw)
        except json.JSONDecodeError as exc:
            raise ProjectError(f"El registro de proyectos está corrupto: {self.registry_path}") from exc
        return [Project(**entry) for entry in payload.get("projects", [])]

    async def _save(self, projects: list[Project]) -> None:
        payload = {"projects": [p.model_dump() for p in projects]}
        await asyncio.to_thread(write_text_atomic, self.registry_path, json.dumps(payload, indent=2, ensure_ascii=False))


__all__ = ["ProjectRegistry"]
