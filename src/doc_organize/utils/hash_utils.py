"""
Utilities for file hashing with SHA-256.

This module provides the **single source of truth** for SHA-256 computation.
Both DocumentScanner and CacheManager delegate to hash_file() here.

The whole file is read and hashed in one worker thread, so the event loop is never blocked.
"""

import asyncio
import hashlib

from pathlib import Path

__all__ = ["hash_file"]


async def hash_file(file_path: str, chunk_size: int = 65536) -> str:
    """
    Compute SHA-256 hash of a file asynchronously.

    Reads and hashes the file in a worker thread with `hashlib.file_digest` (3.7.0).
    This is the **unique source of truth** for hashing across doc_organize.

    Args:
        file_path: Absolute or relative path to the file.
        chunk_size: Kept for compatibility; it has no effect since 3.7.0.

    Returns:
        Hex-encoded SHA-256 digest (lowercase, 64 characters).

    Raises:
        FileNotFoundError: If the file does not exist.
        IOError: If the file cannot be read.

    Example:
        >>> import asyncio, hashlib, tempfile
        >>> from pathlib import Path
        >>> async def main():
        ...     file_path = Path(tempfile.mkdtemp()) / "documento.pdf"
        ...     file_path.write_bytes(b"contenido")
        ...     digest = await hash_file(str(file_path))
        ...     return digest == hashlib.sha256(b"contenido").hexdigest()
        >>> asyncio.run(main())
        True
    """
    return await asyncio.to_thread(_hash_sync, file_path)


def _hash_sync(file_path: str) -> str:
    path = Path(file_path)

    if not path.exists():
        raise FileNotFoundError(f"File not found: {file_path}")

    if not path.is_file():
        raise OSError(f"Path is not a file: {file_path}")

    try:
        with path.open("rb") as handle:
            return hashlib.file_digest(handle, "sha256").hexdigest()
    except OSError as e:
        raise OSError(f"Cannot read file {file_path}: {e}") from e
