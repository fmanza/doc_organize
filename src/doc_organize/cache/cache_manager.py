"""
Cache transaccional (SQLite + WAL) de hashes de documentos (REQ-006).
"""

import unicodedata

from collections.abc import AsyncIterator, Iterable, Iterator, Sequence
from contextlib import asynccontextmanager, contextmanager
from itertools import batched
from pathlib import Path
from typing import Literal, Self, get_args

import aiosqlite

from doc_organize.cache.exclusions import CacheExclusions
from doc_organize.core.constants import DEFAULT_CACHE_DB_NAME
from doc_organize.core.exceptions import CacheError, CacheNotFoundError
from doc_organize.core.models import CacheEntry, ConversionStatus, DocumentMetadata, DocumentStatus
from doc_organize.utils.hash_utils import hash_file
from doc_organize.utils.logging import get_logger

_SCHEMA = """
CREATE TABLE IF NOT EXISTS cache_entries (
    file_path TEXT PRIMARY KEY,
    sha256_hash TEXT NOT NULL,
    timestamp REAL NOT NULL,
    status TEXT NOT NULL,
    conversion_status TEXT,
    error_message TEXT,
    error_retry_count INTEGER NOT NULL DEFAULT 0,
    size_bytes INTEGER,
    created_time REAL,
    mime_type TEXT,
    file_permissions TEXT,
    owner_name TEXT,
    partial INTEGER
)
"""

_UPSERT = """
INSERT INTO cache_entries (
    file_path, sha256_hash, timestamp, status, conversion_status, error_message, error_retry_count,
    size_bytes, created_time, mime_type, file_permissions, owner_name, partial
)
VALUES (?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?, ?)
ON CONFLICT(file_path) DO UPDATE SET
    sha256_hash=excluded.sha256_hash,
    timestamp=excluded.timestamp,
    status=excluded.status,
    conversion_status=excluded.conversion_status,
    error_message=excluded.error_message,
    error_retry_count=excluded.error_retry_count,
    size_bytes=excluded.size_bytes,
    created_time=excluded.created_time,
    mime_type=excluded.mime_type,
    file_permissions=excluded.file_permissions,
    owner_name=excluded.owner_name,
    partial=excluded.partial
"""

#: Columnas añadidas después del esquema de 1.0 (`size_bytes` en 1.1.0, `partial` en 3.6.0, el resto en 1.5.0) y su tipo: en escritura se
#: añaden si faltan; en solo lectura, una que falte se lee como `NULL`.
_OPTIONAL_COLUMNS: dict[str, str] = {
    "size_bytes": "INTEGER",
    "created_time": "REAL",
    "mime_type": "TEXT",
    "file_permissions": "TEXT",
    "owner_name": "TEXT",
    "partial": "INTEGER",
}


def _py_lower(value: str | None) -> str | None:
    """Funcion SQL `py_lower`: plegado a minusculas Unicode-aware (registrada por conexion)."""
    return value.lower() if value is not None else None


_COLUMNS = ("file_path", "sha256_hash", "timestamp", "status", "conversion_status", "error_message", "error_retry_count")

CacheOrderBy = Literal[
    "file_path",
    "timestamp",
    "conversion_status",
    "status",
    "size_bytes",
    "error_retry_count",
    "mime_type",
    "created_time",
    "owner_name",
]
"""Columnas por las que `CacheManager.load_cache_page` puede ordenar (G40, 1.2.0; `mime_type`, `created_time` y
`owner_name` desde 1.6.0, G43)."""

_ORDER_BY_COLUMNS: frozenset[str] = frozenset(get_args(CacheOrderBy))

#: Columnas de texto libre que se ordenan sin distinguir mayúsculas (Unicode, con `py_lower`): un propietario "ana" y
#: otro "Zoe" no deben ordenarse por el código del carácter.
_CASE_INSENSITIVE_ORDER: frozenset[str] = frozenset({"owner_name"})


def _py_relpath(file_path: str | None, root: str | None) -> str | None:
    """Funcion SQL `py_relpath`: parte de `file_path` bajo `root` (sin separador inicial) o `NULL` si no cuelga de ella.

    Acepta `/` y `\\` como separador para que una caché escrita en Windows se filtre igual desde otro sistema.
    """
    if file_path is None or root is None:
        return None
    if not file_path.startswith(root):
        return None
    rest = file_path[len(root) :]
    if root.endswith(("/", "\\")):
        return rest
    if rest[:1] in ("/", "\\"):
        return rest[1:]
    return None


def _normalize_root(relative_to: str | Path) -> str:
    """Raiz resuelta como la guarda el escaneo (`DocumentScanner` usa rutas `resolve()`)."""
    return str(Path(relative_to).expanduser().resolve())


def _like_pattern(search: str) -> str:
    """Envuelve `search` en comodines `%...%` escapando `\\`, `%` y `_` (literales de LIKE)."""
    escaped = search.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"%{escaped}%"


def _like_prefix(prefix: str) -> str:
    """`prefix%` para LIKE, escapando `\\`, `%` y `_` como `_like_pattern`."""
    escaped = prefix.replace("\\", "\\\\").replace("%", "\\%").replace("_", "\\_")
    return f"{escaped}%"


def _py_relposix(file_path: str | None, root: str | None) -> str | None:
    """Funcion SQL `py_relposix` (2.9.0): `py_relpath` con `/` como separador, también en una caché escrita en Windows."""
    relative = _py_relpath(file_path, root)
    return relative.replace("\\", "/") if relative is not None else None


def _py_subfolder(relative: str | None, parent: str | None) -> str | None:
    """Funcion SQL `py_subfolder` (2.9.0): la subcarpeta inmediata de `parent` donde está `relative` (ruta con `/`
    relativa a la raíz), o `NULL` si el fichero está directamente en `parent` o no cuelga de ella. Sin distinguir
    mayúsculas al comparar con `parent`."""
    if relative is None or parent is None:
        return None
    if parent:
        prefix = parent + "/"
        if not relative.lower().startswith(prefix.lower()):
            return None
        relative = relative[len(prefix) :]
    head, separator, _ = relative.partition("/")
    return head if separator and head else None


def _py_child(file_path: str | None, root: str | None, parent: str | None) -> str | None:
    """Funcion SQL `py_child` (2.9.0): `py_subfolder(py_relposix(file_path, root), parent)` en una sola llamada."""
    return _py_subfolder(_py_relposix(file_path, root), parent)


def normalize_cache_folder(folder: str) -> str:
    """Subcarpeta relativa a la raíz escaneada como la esperan `folder` y `parent` (2.9.0): `/` como separador, sin
    barras al principio ni al final; `""` es la raíz.

    Raises:
        ValueError: Con `..`, `.`, segmentos vacíos o caracteres de control.

    Example:
        >>> normalize_cache_folder("2024/enero/")
        '2024/enero'
        >>> normalize_cache_folder("")
        ''
    """
    value = folder.replace("\\", "/").strip("/")
    if not value:
        return ""
    parts = value.split("/")
    if any(part in ("", ".", "..") for part in parts) or any(ord(char) < 32 for char in value):
        raise ValueError(f"Subcarpeta no válida: {folder!r} (sin '..', '.', segmentos vacíos ni caracteres de control).")
    return value


#: Rutas por consulta en `delete_entries`: muy por debajo del límite de parámetros de SQLite (999 antes de 3.32).
_DELETE_BATCH = 500


def _fold(text: str) -> str:
    """Clave de orden sin mayúsculas ni tildes, para que `list_subfolders` ordene como una persona."""
    return "".join(char for char in unicodedata.normalize("NFKD", text.casefold()) if not unicodedata.combining(char))


class CacheManager:
    """Gestiona el cache transaccional de hashes en `cache.db` (SQLite, WAL).

    Unica fuente de verdad de hashing: `compute_hash()` delega en
    `utils.hash_utils.hash_file()`, nunca reimplementa SHA-256. El modo WAL
    permite lecturas concurrentes mientras otro proceso escribe.

    Con `read_only=True` (L-10e, G21) abre la caché con la URI `mode=ro`: no
    cambia el modo de diario, no crea la tabla ni migra columnas, y
    `save_entries`/`clear` lanzan `CacheError`. Pensado para leer la caché que
    otro proceso escribe (p. ej. la API de doc_organize_web mientras su worker escanea).

    Attributes:
        db_path (Path): Ruta al archivo SQLite de cache.
        read_only (bool): Si la caché se abre en solo lectura.
        logger (logging.Logger): Logger estructurado de la instancia.

    Example:
        >>> import asyncio, tempfile
        >>> from pathlib import Path
        >>> async def main():
        ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
        ...     async with CacheManager(db_path) as cache:
        ...         entries = await cache.load_cache()
        ...     return entries
        >>> asyncio.run(main())
        {}
    """

    def __init__(self, db_path: str | Path = DEFAULT_CACHE_DB_NAME, *, read_only: bool = False) -> None:
        self.db_path = Path(db_path)
        self.read_only = read_only
        self.logger = get_logger(__name__)
        self._conn: aiosqlite.Connection | None = None
        self._optional_present: frozenset[str] = frozenset(_OPTIONAL_COLUMNS)
        #: Exclusiones de las consultas en curso por su ficha, con cuántas las usan (G47): `py_excluded` recibe la ficha
        #: y no el texto de las exclusiones, que SQLite convertiría en cada fila.
        self._exclusions: dict[str, tuple[CacheExclusions, int]] = {}

    async def __aenter__(self) -> Self:
        """Abre la conexion (y, en escritura, prepara WAL, tabla y columnas).

        Raises:
            CacheNotFoundError: `read_only=True` y `db_path` no existe (no se crea).
            CacheError: `read_only=True` y la caché no tiene la tabla o las columnas
                actuales (abrela una vez en escritura para migrarla).
        """
        if self.read_only:
            await self._connect_read_only()
        else:
            self._conn = await aiosqlite.connect(self.db_path)
            await self._conn.execute("PRAGMA journal_mode=WAL")
            await self._conn.execute(_SCHEMA)
            await self._conn.commit()
            await self._migrate_schema()
        # Ordenaciones en memoria (G40): con el valor por defecto SQLite vuelca a ficheros temporales en disco al ordenar
        # una página con offset alto por una columna sin índice (~1 s con 100 000 entradas; ~0,1 s así). Solo afecta a
        # esta conexión: no cambia el fichero, así que vale también en solo lectura.
        await self._connection.execute("PRAGMA temp_store=MEMORY")
        # SQLite LIKE/LOWER() solo pliegan mayusculas para ASCII: sin esto, buscar
        # "cafe" no encontraria "CAFE" en nombres de archivo en espanol con tildes.
        await self._connection.create_function("py_lower", 1, _py_lower, deterministic=True)
        await self._connection.create_function("py_relpath", 2, _py_relpath, deterministic=True)
        await self._connection.create_function("py_relposix", 2, _py_relposix, deterministic=True)
        await self._connection.create_function("py_subfolder", 2, _py_subfolder, deterministic=True)
        await self._connection.create_function("py_child", 3, _py_child, deterministic=True)
        await self._connection.create_function("py_excluded", 2, self._py_excluded)
        return self

    async def _connect_read_only(self) -> None:
        """Conexion `mode=ro` sin PRAGMA, CREATE ni ALTER; comprueba que el esquema es el actual (G21)."""
        if not self.db_path.is_file():
            raise CacheNotFoundError(f"No existe la caché '{self.db_path}'.")
        uri = f"{self.db_path.resolve().as_uri()}?mode=ro"
        self._conn = await aiosqlite.connect(uri, uri=True)
        try:
            cursor = await self._conn.execute("PRAGMA table_info(cache_entries)")
            columns = {row[1] for row in await cursor.fetchall()}
        except Exception as exc:  # p. ej. sqlite3.DatabaseError si el fichero no es una base SQLite
            await self.__aexit__()
            raise CacheError(f"No se pudo leer la caché '{self.db_path}': {exc}") from exc
        self._optional_present = frozenset(_OPTIONAL_COLUMNS) & columns
        missing = set(_COLUMNS) - columns
        if missing:
            await self.__aexit__()
            raise CacheError(
                f"La caché '{self.db_path}' no tiene el esquema actual (faltan {', '.join(sorted(missing))}): "
                "ábrela una vez sin `read_only` para migrarla."
            )

    async def _migrate_schema(self) -> None:
        """Anade columnas nuevas a `cache_entries` si faltan (bases de datos creadas
        antes de esta revision). SQLite no soporta `ADD COLUMN IF NOT EXISTS`, de ahi
        la comprobacion manual via `PRAGMA table_info` — migración aditiva
        de columnas."""
        cursor = await self._connection.execute("PRAGMA table_info(cache_entries)")
        columns = {row[1] for row in await cursor.fetchall()}

        altered = False
        if "error_message" not in columns:
            await self._connection.execute("ALTER TABLE cache_entries ADD COLUMN error_message TEXT")
            altered = True
        if "error_retry_count" not in columns:
            await self._connection.execute("ALTER TABLE cache_entries ADD COLUMN error_retry_count INTEGER NOT NULL DEFAULT 0")
            altered = True
        for name, sql_type in _OPTIONAL_COLUMNS.items():
            if name not in columns:
                # Nombre y tipo salen de `_OPTIONAL_COLUMNS`, nunca de datos externos.
                await self._connection.execute(f"ALTER TABLE cache_entries ADD COLUMN {name} {sql_type}")
                altered = True
        if altered:
            await self._connection.commit()

    async def __aexit__(self, *exc_info: object) -> None:
        if self._conn is not None:
            await self._conn.close()
            self._conn = None

    @property
    def _connection(self) -> aiosqlite.Connection:
        if self._conn is None:
            raise CacheError("CacheManager debe usarse como context manager async ('async with').")
        return self._conn

    def _ensure_writable(self) -> None:
        if self.read_only:
            raise CacheError(f"La caché '{self.db_path}' está abierta en solo lectura.")

    def _py_excluded(self, file_path: str | None, token: str | None) -> int:
        """Funcion SQL `py_excluded` (3.2.0, G47): 1 si las exclusiones de la ficha `token` cubren `file_path`."""
        held = self._exclusions.get(token) if token is not None else None
        return int(held is not None and file_path is not None and held[0].covers(file_path))

    @contextmanager
    def _excluding(self, exclude: CacheExclusions | None) -> Iterator[str | None]:
        """La ficha de `exclude` para `py_excluded` mientras dura la consulta; `None` si no excluye nada.

        Cada consulta en curso tiene sus exclusiones registradas: dos a la vez en la misma conexión no se pisan.
        """
        if exclude is None or exclude.empty:
            yield None
            return
        token = f"{id(exclude):x}"  # único mientras está registrada: el registro la mantiene viva
        _, uses = self._exclusions.get(token, (exclude, 0))
        self._exclusions[token] = (exclude, uses + 1)
        try:
            yield token
        finally:
            _, uses = self._exclusions[token]
            if uses > 1:
                self._exclusions[token] = (exclude, uses - 1)
            else:
                del self._exclusions[token]

    def _build_filters(
        self,
        search: str | None,
        relative_to: str | Path | None,
        conversion_status: ConversionStatus | str | None,
        mime_type: str | Sequence[str] | None = None,
        folder: str | None = None,
        excluded_token: str | None = None,
        partial: bool | None = None,
    ) -> tuple[str, list[object]]:
        """Clausula `WHERE` (o cadena vacia) y parametros comunes a `count_entries`, `load_cache_page`, `list_mime_types`
        y `list_subfolders`. `excluded_token` es la ficha de `_excluding` (G47).

        Raises:
            ValueError: `folder` sin `relative_to`, o `folder` no válida (`normalize_cache_folder`).
        """
        conditions: list[str] = []
        params: list[object] = []
        if folder is not None:
            if relative_to is None:
                raise ValueError("«folder» necesita «relative_to»: la subcarpeta es relativa a la raíz escaneada.")
            normalized = normalize_cache_folder(folder)
            if normalized:
                # 2.9.0: la carpeta y todo lo que cuelga de ella, con `/` aunque la caché se escribiera en Windows.
                conditions.append("py_lower(py_relposix(file_path, ?)) LIKE py_lower(?) ESCAPE '\\'")
                params.extend([_normalize_root(relative_to), _like_prefix(normalized + "/")])
        if relative_to is not None:
            root = _normalize_root(relative_to)
            params.append(root)
            conditions.append("py_relpath(file_path, ?) IS NOT NULL")
            if search:
                conditions.append("py_lower(py_relpath(file_path, ?)) LIKE py_lower(?) ESCAPE '\\'")
                params.extend([root, _like_pattern(search)])
        elif search:
            conditions.append("py_lower(file_path) LIKE py_lower(?) ESCAPE '\\'")
            params.append(_like_pattern(search))
        if conversion_status is not None:
            conditions.append("conversion_status = ?")
            params.append(ConversionStatus(conversion_status).value)
        # Sin repetir: cada tipo es un parámetro de SQLite, que tiene un límite (32 766 desde SQLite 3.32).
        mime_types = [mime_type] if isinstance(mime_type, str) else list(dict.fromkeys(mime_type or []))
        if mime_types:
            if "mime_type" in self._optional_present:
                # Solo marcadores `?`: los valores van siempre como parámetros.
                conditions.append(f"mime_type IN ({', '.join('?' * len(mime_types))})")
                params.extend(mime_types)
            else:
                conditions.append("0")  # caché anterior a 1.5.0 en solo lectura: ninguna entrada tiene tipo
        if partial is not None:
            if "partial" in self._optional_present:
                conditions.append("partial = 1" if partial else "partial IS NOT 1")
            elif partial:
                conditions.append("0")  # caché anterior a 3.6.0 en solo lectura: ninguna entrada está marcada
        if excluded_token is not None:
            # La última: SQLite evalúa las condiciones en orden y las demás son más baratas que una función Python.
            conditions.append("NOT py_excluded(file_path, ?)")
            params.append(excluded_token)
        return (" WHERE " + " AND ".join(conditions) if conditions else ""), params

    async def load_cache(self) -> dict[str, CacheEntry]:
        """Lee todas las entradas de `cache.db`."""
        cache: dict[str, CacheEntry] = {}
        query = f"SELECT {self._select_columns()} FROM cache_entries"
        async with self._connection.execute(query) as cursor:
            async for row in cursor:
                entry = self._row_to_entry(row)
                cache[entry.file_path] = entry
        return cache

    def _select_columns(self) -> str:
        """Columnas del `SELECT`; las de `_OPTIONAL_COLUMNS` que falten, como `NULL` (caché antigua en solo lectura, G25)."""
        optional = (name if name in self._optional_present else "NULL" for name in _OPTIONAL_COLUMNS)
        return ", ".join((*_COLUMNS, *optional))

    @staticmethod
    def _row_to_entry(row: tuple[object, ...] | aiosqlite.Row) -> CacheEntry:
        (
            file_path,
            sha256_hash,
            timestamp,
            status,
            conversion_value,
            error_message,
            error_retry_count,
            size_bytes,
            created_time,
            mime_type,
            file_permissions,
            owner_name,
            partial,
        ) = row
        return CacheEntry(
            file_path=file_path,
            sha256_hash=sha256_hash,
            timestamp=timestamp,
            status=DocumentStatus(status),
            conversion_status=ConversionStatus(conversion_value) if conversion_value else None,
            error_message=error_message,
            error_retry_count=error_retry_count,
            size_bytes=size_bytes,
            created_time=created_time,
            mime_type=mime_type,
            file_permissions=file_permissions,
            owner_name=owner_name,
            partial=bool(partial) if partial is not None else None,
        )

    async def count_entries(
        self,
        search: str | None = None,
        *,
        relative_to: str | Path | None = None,
        conversion_status: ConversionStatus | str | None = None,
        mime_type: str | Sequence[str] | None = None,
        folder: str | None = None,
        exclude: CacheExclusions | None = None,
        partial: bool | None = None,
    ) -> int:
        """Cuenta entradas de `cache_entries`, opcionalmente filtradas.

        Args:
            search (str | None): Subcadena a buscar en `file_path` (nombre o carpeta),
                insensible a mayusculas/tildes. `None` o cadena vacia cuenta todas.
            relative_to (str | Path | None): Raiz escaneada (G22): solo cuenta las
                entradas que cuelgan de ella y `search` se aplica a la ruta relativa
                a esa raiz (sin el prefijo del montaje).
            conversion_status (ConversionStatus | str | None): Solo las entradas con
                ese estado de conversion (p. ej. `ConversionStatus.ERROR`).
            mime_type (str | Sequence[str] | None): Solo las entradas con ese tipo MIME
                exacto, o con alguno de la lista (G43, 1.6.0). `None` o lista vacía no
                filtra. Las entradas sin tipo (anteriores a 1.5.0) nunca coinciden.
            folder (str | None): Solo las entradas de esa subcarpeta de `relative_to` **y de lo que cuelga de ella**
                (2.9.0), con `/` como separador y sin distinguir mayúsculas; `""` es la raíz (no filtra). Exige
                `relative_to`.
            exclude (CacheExclusions | None): Deja fuera las entradas que cubren estas exclusiones (3.2.0, G47); `None`
                o vacías no filtran. El filtro lo hace SQLite, sin leer la caché entera.
            partial (bool | None): `True`, solo las entradas con salida incompleta (`CacheEntry.partial`, 3.6.0);
                `False`, solo las que no lo están (también las anteriores a 3.6.0); `None` no filtra.

        Returns:
            int: Numero de entradas que coinciden.

        Raises:
            ValueError: `folder` sin `relative_to`, o con `..`, `.` o caracteres de control.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
            ...     async with CacheManager(db_path) as cache:
            ...         return await cache.count_entries("informe")
            >>> asyncio.run(main())
            0
        """
        with self._excluding(exclude) as token:
            where, params = self._build_filters(search, relative_to, conversion_status, mime_type, folder, token, partial)
            async with self._connection.execute("SELECT COUNT(*) FROM cache_entries" + where, params) as cursor:
                row = await cursor.fetchone()
                return int(row[0]) if row else 0

    async def list_mime_types(
        self,
        search: str | None = None,
        *,
        relative_to: str | Path | None = None,
        conversion_status: ConversionStatus | str | None = None,
        folder: str | None = None,
        exclude: CacheExclusions | None = None,
        partial: bool | None = None,
    ) -> list[tuple[str, int]]:
        """Tipos MIME presentes en la caché con cuántas entradas tiene cada uno (G43, 1.6.0).

        Para construir el filtro por tipo de una lista sin leer la caché entera. Admite los mismos filtros que
        `count_entries` (salvo el propio `mime_type`; `folder` desde 2.9.0, `exclude` desde 3.2.0, `partial` desde 4.3.0). Las
        entradas sin tipo (anteriores a 1.5.0) no aparecen.

        Returns:
            list[tuple[str, int]]: `(tipo, entradas)`, de más a menos entradas y, con empate, por tipo.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
            ...     async with CacheManager(db_path) as cache:
            ...         return await cache.list_mime_types()
            >>> asyncio.run(main())
            []
        """
        if "mime_type" not in self._optional_present:
            return []
        with self._excluding(exclude) as token:
            where, params = self._build_filters(search, relative_to, conversion_status, folder=folder, excluded_token=token, partial=partial)
            condition = " AND mime_type IS NOT NULL" if where else " WHERE mime_type IS NOT NULL"
            query = f"SELECT mime_type, COUNT(*) FROM cache_entries{where}{condition} GROUP BY mime_type ORDER BY COUNT(*) DESC, mime_type ASC"
            async with self._connection.execute(query, params) as cursor:
                return [(str(mime), int(count)) async for mime, count in cursor]

    async def list_subfolders(
        self,
        parent: str = "",
        *,
        relative_to: str | Path,
        search: str | None = None,
        conversion_status: ConversionStatus | str | None = None,
        mime_type: str | Sequence[str] | None = None,
        exclude: CacheExclusions | None = None,
        partial: bool | None = None,
    ) -> list[tuple[str, int]]:
        """Subcarpetas inmediatas de `parent` con cuántas entradas cuelgan de cada una (2.9.0).

        Para navegar por carpetas en una lista sin leer la caché entera: SQLite agrupa con `py_subfolder`. Una
        subcarpeta solo aparece si alguna entrada que cuelga de ella cumple los demás filtros (los de `count_entries`).
        Los ficheros que están directamente en `parent` no cuentan en ninguna. Dos carpetas que solo difieren en
        mayúsculas (en Linux) se juntan, como en el filtro `folder`, con el menor de sus nombres.

        Args:
            parent (str): Subcarpeta de `relative_to` cuyas hijas se listan, con `/`; `""` es la raíz.
            relative_to (str | Path): Raíz escaneada (G22).
            search (str | None): Igual que en `count_entries`.
            conversion_status (ConversionStatus | str | None): Igual que en `count_entries`.
            mime_type (str | Sequence[str] | None): Igual que en `count_entries`.
            exclude (CacheExclusions | None): Igual que en `count_entries` (3.2.0, G47): una subcarpeta cuyas entradas
                están todas excluidas no aparece.
            partial (bool | None): Igual que en `count_entries` (4.3.0).

        Returns:
            list[tuple[str, int]]: `(nombre, entradas)`, ordenadas por nombre sin distinguir mayúsculas ni tildes.

        Raises:
            ValueError: `parent` con `..`, `.` o caracteres de control.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
            ...     async with CacheManager(db_path) as cache:
            ...         return await cache.list_subfolders(relative_to=db_path.parent)
            >>> asyncio.run(main())
            []
        """
        normalized = normalize_cache_folder(parent)
        # Una sola función Python por fila (`py_child`): ya deja fuera lo que no cuelga de `relative_to` ni de `parent`,
        # así que `relative_to` solo entra en el `WHERE` si hay `search` (que se aplica a la ruta relativa). Con 100 000
        # entradas, tres llamadas por fila pasaban de 1 s en el CI.
        merged: dict[str, tuple[str, int]] = {}
        with self._excluding(exclude) as token:
            where, params = self._build_filters(
                search, relative_to if search else None, conversion_status, mime_type, excluded_token=token, partial=partial
            )
            query = f"SELECT name, COUNT(*) FROM (SELECT py_child(file_path, ?, ?) AS name FROM cache_entries{where}) WHERE name IS NOT NULL GROUP BY name"
            async with self._connection.execute(query, [_normalize_root(relative_to), normalized, *params]) as cursor:
                async for name, count in cursor:
                    # Las que solo difieren en mayúsculas (Linux) se juntan, como en el filtro `folder`, con el menor nombre.
                    key = str(name).lower()
                    previous = merged.get(key)
                    merged[key] = (min(previous[0], str(name)), previous[1] + int(count)) if previous else (str(name), int(count))
        return sorted(merged.values(), key=lambda item: (_fold(item[0]), item[0]))

    async def load_cache_page(
        self,
        limit: int,
        offset: int,
        search: str | None = None,
        *,
        relative_to: str | Path | None = None,
        conversion_status: ConversionStatus | str | None = None,
        order_by: CacheOrderBy = "file_path",
        descending: bool = False,
        mime_type: str | Sequence[str] | None = None,
        folder: str | None = None,
        exclude: CacheExclusions | None = None,
        partial: bool | None = None,
    ) -> list[CacheEntry]:
        """Lee una pagina de `cache_entries`, ordenada por `file_path` (o por `order_by`) para paginacion estable.

        Pensado para listados paginados (listas largas); no sustituye a
        `load_cache()`, que sigue siendo la fuente completa para `get_changes()` y
        la exportacion ZIP.

        Args:
            limit (int): Numero maximo de entradas a devolver.
            offset (int): Entradas a saltar desde el principio del orden.
            search (str | None): Subcadena a buscar en `file_path`, insensible a
                mayusculas/tildes. `None` o cadena vacia no filtra.
            relative_to (str | Path | None): Igual que en `count_entries` (G22).
            conversion_status (ConversionStatus | str | None): Igual que en `count_entries`.
            order_by (CacheOrderBy): Columna de orden (G40, 1.2.0). Los empates se resuelven siempre por
                `file_path` ascendente, asi que el orden es total y el mismo en cualquier caché. `conversion_status` y
                `status` se ordenan por el texto de su valor (`"error"` < `"ocr_pending"` < `"success"`). Desde 1.6.0
                (G43) también `mime_type`, `created_time` y `owner_name`; este último sin distinguir mayúsculas.
                `created_time` es la fecha de creación en Windows y macOS y `None` en Linux (ver `CacheEntry`).
            descending (bool): Orden descendente de `order_by` (el desempate por `file_path` sigue ascendente). Los
                `NULL` (`size_bytes` de entradas anteriores a 1.1.0, `conversion_status` sin valor, los metadatos de
                1.5.0 en entradas anteriores) van al final en los dos sentidos.
            mime_type (str | Sequence[str] | None): Igual que en `count_entries` (G43, 1.6.0).
            folder (str | None): Igual que en `count_entries` (2.9.0).
            exclude (CacheExclusions | None): Igual que en `count_entries` (3.2.0, G47): las entradas excluidas no
                ocupan sitio en ninguna página.
            partial (bool | None): Igual que en `count_entries` (3.6.0).

        Returns:
            list[CacheEntry]: Entradas de la pagina solicitada, en ese orden.

        Raises:
            ValueError: Si `order_by` no es una de las columnas de `CacheOrderBy`, o `folder` no es válida.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
            ...     async with CacheManager(db_path) as cache:
            ...         return await cache.load_cache_page(limit=50, offset=0, order_by="size_bytes", descending=True)
            >>> asyncio.run(main())
            []
        """
        order_clause = self._order_clause(order_by, descending)
        with self._excluding(exclude) as token:
            where, params = self._build_filters(search, relative_to, conversion_status, mime_type, folder, token, partial)
            if order_by == "file_path":
                query = f"SELECT {self._select_columns()} FROM cache_entries{where} ORDER BY {order_clause} LIMIT ? OFFSET ?"
            else:
                # Se ordenan solo las claves y luego se leen las filas de la página: ordenar filas completas cuesta el doble.
                query = (
                    f"SELECT {self._select_columns()} FROM cache_entries WHERE rowid IN "
                    f"(SELECT rowid FROM cache_entries{where} ORDER BY {order_clause} LIMIT ? OFFSET ?) ORDER BY {order_clause}"
                )
            params.extend([limit, offset])
            async with self._connection.execute(query, params) as cursor:
                return [self._row_to_entry(row) async for row in cursor]

    def _order_clause(self, order_by: str, descending: bool) -> str:
        """`ORDER BY` de `load_cache_page`; solo con nombres de `CacheOrderBy`, nunca con texto del llamador (G40)."""
        if order_by not in _ORDER_BY_COLUMNS:
            raise ValueError(f"order_by no válido: {order_by!r}; usa uno de {', '.join(get_args(CacheOrderBy))}.")
        direction = "DESC" if descending else "ASC"
        if order_by == "file_path":
            return f"file_path {direction}"
        column = "NULL" if order_by in _OPTIONAL_COLUMNS and order_by not in self._optional_present else order_by
        if column in _CASE_INSENSITIVE_ORDER:
            column = f"py_lower({column})"
        return f"{column} IS NULL, {column} {direction}, file_path ASC"

    async def compute_hash(self, file_path: str) -> str:
        """Delega en `utils.hash_utils.hash_file()` — no reimplementa el hashing."""
        return await hash_file(file_path)

    def get_changes(
        self,
        cache: dict[str, CacheEntry],
        current_docs: list[DocumentMetadata],
    ) -> tuple[list[str], list[str], list[str]]:
        """Compara `current_docs` contra `cache` y clasifica cada ruta.

        Sincrono a proposito: solo compara datos ya cargados en memoria
        (sin I/O), igual que `FolderValidator.validate_folder_set` y
        `DeduplicationManager.find_duplicates`.

        Returns:
            Tupla (new_files, modified_files, unchanged_files) con rutas absolutas.
        """
        new_files: list[str] = []
        modified_files: list[str] = []
        unchanged_files: list[str] = []

        for doc in current_docs:
            cached = cache.get(doc.full_path)
            if cached is None:
                new_files.append(doc.full_path)
            elif cached.sha256_hash != doc.sha256_hash:
                modified_files.append(doc.full_path)
            else:
                unchanged_files.append(doc.full_path)

        self.logger.info("Cambios detectados: %s nuevos, %s modificados, %s sin cambios", len(new_files), len(modified_files), len(unchanged_files))
        return new_files, modified_files, unchanged_files

    async def clear(self) -> None:
        """Vacia `cache_entries` por completo — usado por "forzar rescan".

        A diferencia de `save_entries()`, no es un upsert: borra toda fila
        existente para que la proxima comparacion (`get_changes()`) trate
        todos los documentos como nuevos, sin depender de ningun hash previo.
        """
        self._ensure_writable()
        await self._connection.execute("DELETE FROM cache_entries")
        await self._connection.commit()
        self.logger.info("Cache vaciada (forzar rescan)")

    async def replace_all(self, entries: Iterable[CacheEntry]) -> None:
        """Sustituye todo el contenido de la caché por `entries` en una sola transacción (3.7.0).

        A diferencia de `clear()` seguido de `save_entries()`, un corte a mitad deja la caché como estaba, y quien la lee
        a la vez ve la anterior o la nueva, nunca una vacía.

        Args:
            entries: Las entradas que quedan; ninguna vacía la caché.

        Raises:
            CacheError: La caché está abierta en solo lectura.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     async with CacheManager(Path(tempfile.mkdtemp()) / "cache.db") as cache:
            ...         await cache.replace_all([])
            ...         return await cache.count_entries()
            >>> asyncio.run(main())
            0
        """
        self._ensure_writable()
        rows = [_entry_row(entry) for entry in entries]
        async with self._transaction():
            await self._connection.execute("DELETE FROM cache_entries")
            await self._connection.executemany(_UPSERT, rows)
        self.logger.info("Caché sustituida: %s entradas", len(rows))

    async def delete_entries(self, paths: Iterable[str]) -> list[str]:
        """Borra las entradas de estas rutas exactas y devuelve las que existían (3.2.0, G47).

        Solo toca `cache.db`: el `.md`, el `.json` y las imágenes de la conversión siguen en disco (ver la guía de la
        caché para borrarlos con `resolve_output_paths` y `resolve_images_dir`). Todo va en una transacción.

        Args:
            paths: Rutas tal como están en la caché (`CacheEntry.file_path`); las que no están se ignoran.

        Returns:
            list[str]: Las rutas borradas, ordenadas.

        Raises:
            CacheError: La caché está abierta en solo lectura.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
            ...     async with CacheManager(db_path) as cache:
            ...         return await cache.delete_entries(["/no/existe.pdf"])
            >>> asyncio.run(main())
            []
        """
        self._ensure_writable()
        wanted = list(dict.fromkeys(_values_of(paths)))
        if not wanted:
            return []
        deleted: list[str] = []
        async with self._transaction():
            for batch in batched(wanted, _DELETE_BATCH, strict=False):
                marks = ", ".join("?" * len(batch))  # solo marcadores: las rutas van como parámetros
                async with self._connection.execute(f"SELECT file_path FROM cache_entries WHERE file_path IN ({marks})", batch) as cursor:
                    deleted.extend([str(row[0]) async for row in cursor])
                await self._connection.execute(f"DELETE FROM cache_entries WHERE file_path IN ({marks})", batch)
        self.logger.info("Caché: %s entradas borradas por ruta", len(deleted))
        return sorted(deleted)

    async def delete_excluded(self, exclude: CacheExclusions) -> list[str]:
        """Borra las entradas que cubren estas exclusiones y devuelve sus rutas (3.2.0, G47).

        Es lo que deja la caché como si esas entradas nunca se hubieran escaneado: lo que se excluye después de escanear
        deja de ocupar sitio y de aparecer en los listados. Como `delete_entries`, solo toca `cache.db`. Unas exclusiones
        vacías no borran nada. Todo va en una transacción.

        Args:
            exclude: Las exclusiones (`CacheExclusions.build`).

        Returns:
            list[str]: Las rutas borradas, ordenadas: sirven para borrar sus salidas en disco.

        Raises:
            CacheError: La caché está abierta en solo lectura.

        Example:
            >>> import asyncio, tempfile
            >>> from pathlib import Path
            >>> async def main():
            ...     db_path = Path(tempfile.mkdtemp()) / "cache.db"
            ...     async with CacheManager(db_path) as cache:
            ...         return await cache.delete_excluded(CacheExclusions.build(ignore_patterns=["*.tmp"]))
            >>> asyncio.run(main())
            []
        """
        self._ensure_writable()
        deleted: list[str] = []
        with self._excluding(exclude) as token:
            if token is None:
                return []
            async with self._transaction():
                async with self._connection.execute("SELECT file_path FROM cache_entries WHERE py_excluded(file_path, ?)", [token]) as cursor:
                    deleted = [str(row[0]) async for row in cursor]
                # Por clave primaria: no vuelve a pasar cada fila por `py_excluded`.
                await self._connection.executemany("DELETE FROM cache_entries WHERE file_path = ?", [(path,) for path in deleted])
        self.logger.info("Caché: %s entradas excluidas borradas", len(deleted))
        return sorted(deleted)

    @asynccontextmanager
    async def _transaction(self) -> AsyncIterator[None]:
        """Una transacción de escritura (`BEGIN IMMEDIATE`): `COMMIT` al salir bien, `ROLLBACK` si algo falla."""
        await self._connection.execute("BEGIN IMMEDIATE")
        try:
            yield
        except BaseException:
            await self._connection.rollback()
            raise
        await self._connection.commit()

    async def save_entries(self, entries: list[CacheEntry]) -> None:
        """Upsert transaccional de `entries` en `cache.db`."""
        self._ensure_writable()
        if not entries:
            return
        await self._connection.executemany(_UPSERT, [_entry_row(entry) for entry in entries])
        await self._connection.commit()
        self.logger.info("Cache actualizado: %s entradas", len(entries))


def _entry_row(entry: CacheEntry) -> tuple[object, ...]:
    """Los parámetros de `_UPSERT` para `entry`."""
    return (
        entry.file_path,
        entry.sha256_hash,
        entry.timestamp,
        entry.status.value,
        entry.conversion_status.value if entry.conversion_status else None,
        entry.error_message,
        entry.error_retry_count,
        entry.size_bytes,
        entry.created_time,
        entry.mime_type,
        entry.file_permissions,
        entry.owner_name,
        int(entry.partial) if entry.partial is not None else None,
    )


def _values_of(paths: Iterable[str]) -> list[str]:
    """`paths` como lista; una cadena suelta es un error (iterarla daría sus caracteres)."""
    if isinstance(paths, str | bytes):
        raise TypeError("paths es una colección de rutas (lista, tupla…), no una cadena suelta")
    return [str(path) for path in paths]


__all__ = ["CacheManager", "CacheOrderBy"]
