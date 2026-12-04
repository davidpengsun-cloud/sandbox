"""A local folder as the object store: the ObjectStore port (kge/ports.py) on this machine, STORE_URL /abs/path or
file:///abs/path."""
from __future__ import annotations

import hashlib
import os
import secrets
from collections.abc import Generator, Iterable
from contextlib import contextmanager
from pathlib import Path
from typing import BinaryIO

from kge.adapters.objstore.keys import PROBE, check, check_prefix
from kge.ports import StoreConflict, StoreError


def exclusive(held: BinaryIO, take: bool) -> None:
    """Take or release the same file lock on POSIX and Windows."""
    if os.name == "nt":
        import msvcrt

        held.seek(0)
        msvcrt.locking(held.fileno(), msvcrt.LK_LOCK if take else msvcrt.LK_UNLCK, 1)
    else:
        import fcntl

        fcntl.flock(held, fcntl.LOCK_EX if take else fcntl.LOCK_UN)


class LocalStore:
    """A folder: each key a file under it, written whole (a temporary file, then os.replace)."""

    def __init__(self, url: str, root: Path, *, private: bool = False):
        self.url, self.root = url, Path(root)
        self._private = private

    def get(self, key: str) -> bytes | None:
        path = self.root / check(key)
        try:
            return path.read_bytes() if path.is_file() else None
        except OSError as exc:
            raise StoreError(f"cannot read {key} at {self.url}: {type(exc).__name__}") from None

    def get_many(self, keys: Iterable[str]) -> Generator[bytes | None, None, None]:
        for key in keys:
            yield self.get(key)

    def probe(self) -> str:
        """A read and a list; a folder not made yet is made by the first put, as the emulator makes a bucket."""
        self.get(PROBE)
        self.list()
        return "read, list" if self.root.is_dir() else "read, list, of a folder its first write makes"

    def bucket_metadata(self) -> str:
        try:
            if not self.root.is_dir():
                raise StoreError(f"folder {self.url} does not exist")
            self.root.stat()
        except OSError as exc:
            raise StoreError(f"cannot read the metadata of {self.url}: {type(exc).__name__}") from None
        return "bucket metadata"

    def put(self, key: str, data: bytes) -> None:
        path = self.root / check(key)
        try:
            with self._key_lock(key):
                self._put(path, data)
        except OSError as exc:
            raise StoreError(f"cannot put {key} at {self.url}: {type(exc).__name__}") from None

    def _put(self, path: Path, data: bytes) -> None:
        tmp = path.with_name(f".{path.name}.{os.getpid()}.{secrets.token_hex(4)}")
        try:
            path.parent.mkdir(parents=True, exist_ok=True)
            if self._private:
                with os.fdopen(os.open(tmp, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600), "wb") as stream:
                    stream.write(data)
            else:
                tmp.write_bytes(data)
            os.replace(tmp, path)
        except OSError:
            tmp.unlink(missing_ok=True)
            raise

    @staticmethod
    def _read_version(path: Path) -> tuple[bytes | None, str]:
        try:
            with path.open("rb") as stream:
                data = stream.read()
                stat = os.fstat(stream.fileno())
        except FileNotFoundError:
            return None, "0"
        return data, f"{stat.st_ino}:{stat.st_mtime_ns}:{stat.st_size}:{hashlib.sha256(data).hexdigest()}"

    @staticmethod
    def _version(path: Path) -> str:
        return LocalStore._read_version(path)[1]

    def get_version(self, key: str) -> tuple[bytes | None, str]:
        path = self.root / check(key)
        try:
            return self._read_version(path)
        except OSError as exc:
            raise StoreError(f"cannot read {key} at {self.url}: {type(exc).__name__}") from None

    @contextmanager
    def _key_lock(self, key: str) -> Generator[None, None, None]:
        lock = self.root / ".locks" / hashlib.sha256(os.path.normcase(key).encode()).hexdigest()
        lock.parent.mkdir(parents=True, exist_ok=True)
        with lock.open("a+b") as held:
            exclusive(held, True)
            try:
                yield
            finally:
                exclusive(held, False)

    def put_version(self, key: str, data: bytes, version: str, *, retry_ambiguous: bool = True,
                    require_receipt: bool = False) -> str:
        path = self.root / check(key)
        try:
            with self._key_lock(key):
                if self._version(path) != version:
                    raise StoreConflict(f"cannot put {key} at {self.url}: object changed concurrently")
                self._put(path, data)
                return self._version(path)
        except OSError as exc:
            raise StoreError(f"cannot put {key} at {self.url}: {type(exc).__name__}") from None

    def list(self, prefix: str = "") -> list[str]:
        check_prefix(prefix)
        out = []
        for root, dirs, files in os.walk(self.root):
            dirs[:] = [d for d in dirs if not d.startswith(".")]
            rel = Path(root).relative_to(self.root)
            out += [(rel / f).as_posix() for f in files if not f.startswith(".")]
        return sorted(k for k in out if k.startswith(prefix))

    def delete(self, key: str, *, version: str | None = None) -> None:
        path = self.root / check(key)
        try:
            if not self.root.exists():
                if version is None:
                    return
                raise FileNotFoundError(path)
            with self._key_lock(key):
                if version is not None and (version == "0" or self._version(path) != version):
                    raise StoreConflict(f"cannot delete {key} at {self.url}: object changed concurrently")
                path.unlink(missing_ok=version is None)
        except OSError as exc:
            if version is not None and isinstance(exc, FileNotFoundError):
                raise StoreConflict(f"cannot delete {key} at {self.url}: object changed concurrently") from None
            raise StoreError(f"cannot delete {key} at {self.url}: {type(exc).__name__}") from None

    def source_uri(self, key: str) -> str | None:
        """None: no Google Cloud service reads a local folder."""
        check(key)
        return None
