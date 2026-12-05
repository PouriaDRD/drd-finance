"""Private filesystem primitives and a cross-process operation fence."""

from __future__ import annotations

import contextlib
import errno
import json
import os
import stat
import tempfile
import time
from pathlib import Path
from uuid import UUID


class OperationError(RuntimeError):
    """An operation failed a safety precondition."""


class OperationBusy(OperationError):
    """A verified lock is held by another process, not an I/O failure."""


def require(condition, message: str) -> None:
    if not condition:
        raise OperationError(message)


def identifier(value: str) -> str:
    try:
        canonical = str(UUID(value))
    except (ValueError, TypeError, AttributeError) as exc:
        raise OperationError("Invalid operation identifier.") from exc
    require(canonical == value, "Noncanonical operation identifier.")
    return canonical


def safe(root: Path, *parts: str) -> Path:
    """Only fixed names or validated identifiers may enter private storage."""
    root = root.absolute()
    require(
        all(
            p not in {"", ".", ".."} and "/" not in p and "\\" not in p and ":" not in p
            for p in parts
        ),
        "Unsafe path component.",
    )
    target = root.joinpath(*parts)
    for path in (target, *target.parents):
        require(not path.is_symlink() and not path.is_junction(), "Linked operations path.")
    require(target.resolve().is_relative_to(root.resolve()), "Escaping operations path.")
    return target


def private_dir(path: Path) -> Path:
    path.mkdir(mode=0o700, parents=True, exist_ok=True)
    require(path.is_dir() and not path.is_symlink() and not path.is_junction(), "Unsafe directory.")
    if os.name == "posix":
        info = path.stat()
        require(
            info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) & 0o077 == 0,
            "Private directory permissions required.",
        )
    return path


def regular(path: Path, limit: int, *, private: bool = True):
    """Open a bounded regular file; do not follow a final-component symlink."""
    require(not path.is_symlink() and not path.is_junction(), "Linked file.")
    before = path.lstat()
    require(stat.S_ISREG(before.st_mode) and before.st_nlink == 1, "Unsafe file type.")
    fd = os.open(
        path,
        os.O_RDONLY
        | getattr(os, "O_NOFOLLOW", 0)
        | getattr(os, "O_BINARY", 0)
        | getattr(os, "O_NONBLOCK", 0),
    )
    try:
        info = os.fstat(fd)
        require(
            stat.S_ISREG(info.st_mode)
            and info.st_nlink == 1
            and (info.st_dev, info.st_ino) == (before.st_dev, before.st_ino),
            "File identity changed.",
        )
        require(info.st_size <= limit, "File exceeds limit.")
        if private and os.name == "posix":
            require(
                info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) & 0o077 == 0,
                "Private file permissions required.",
            )
        with os.fdopen(fd, "rb", closefd=False) as handle:
            data = handle.read(limit + 1)
        require(len(data) <= limit, "File exceeds limit.")
        return data
    finally:
        os.close(fd)


def sync_directory(path: Path) -> None:
    if os.name == "posix":
        fd = os.open(path, os.O_RDONLY | os.O_DIRECTORY)
        try:
            os.fsync(fd)
        finally:
            os.close(fd)


# Windows antivirus/indexers or other processes can temporarily hold a handle
# without FILE_SHARE_DELETE. Do not delete destinations or weaken atomicity.
WINDOWS_FILE_RETRY_DELAYS = (0.1, 0.2, 0.4, 0.8, 1.0, 1.0, 1.0, 1.0, 1.0, 1.0)


def retry_windows_file_operation(operation, *args, **kwargs):
    """Retry a bounded Windows access/sharing/lock violation only.

    Callers retain path validation, operation fencing and recovery journals.
    A persistent denial or any other error propagates unchanged.
    """
    for attempt in range(len(WINDOWS_FILE_RETRY_DELAYS) + 1):
        try:
            return operation(*args, **kwargs)
        except OSError as exc:
            if getattr(exc, "winerror", None) not in {5, 32, 33} or attempt == len(
                WINDOWS_FILE_RETRY_DELAYS
            ):
                raise
            time.sleep(WINDOWS_FILE_RETRY_DELAYS[attempt])


def atomic_replace(source: Path, destination: Path) -> None:
    """Keep the existing atomic rename contract on the same filesystem."""
    retry_windows_file_operation(os.replace, source, destination)


def atomic_write(path: Path, data: bytes, *, replace: bool = True) -> None:
    """Publish fully flushed bytes without exposing partial output."""
    require(not path.is_symlink() and not path.is_junction(), "Linked destination.")
    fd, filename = tempfile.mkstemp(prefix=".pending-", dir=path.parent)
    temp = Path(filename)
    try:
        with os.fdopen(fd, "wb") as handle:
            handle.write(data)
            handle.flush()
            os.fsync(handle.fileno())
        if replace:
            atomic_replace(temp, path)
        else:
            retry_windows_file_operation(os.link, temp, path)  # Atomic no-clobber publication.
        sync_directory(path.parent)
    finally:
        retry_windows_file_operation(temp.unlink, missing_ok=True)


def write_json(path: Path, value: dict, *, replace: bool = True) -> None:
    atomic_write(
        path,
        (json.dumps(value, sort_keys=True, separators=(",", ":")) + "\n").encode(),
        replace=replace,
    )


def read_json(path: Path, limit: int = 32768) -> dict:
    result = json.loads(regular(path, limit))
    require(isinstance(result, dict), "Invalid operation metadata.")
    return result


@contextlib.contextmanager
def fence(root: Path, *, wait_seconds: float = 0):
    """One shared lock for backup, restore, queue and deployment.

    Never remove the lock inode. OS locks are released after a process exits.
    A separate journal marks interrupted operations that require investigation.
    """
    require(0 <= wait_seconds <= 60, "Invalid operation lock wait.")
    deadline = time.monotonic() + wait_seconds
    directory = private_dir(safe(root, ".operations"))
    path = safe(directory, "operation.lock")
    require(not path.is_symlink() and not path.is_junction(), "Linked lock.")
    if path.exists():
        info = path.lstat()
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Unsafe lock file.")
    fd = os.open(
        path,
        os.O_CREAT | os.O_RDWR | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_BINARY", 0),
        0o600,
    )
    locked = False
    try:
        info = os.fstat(fd)
        require(stat.S_ISREG(info.st_mode) and info.st_nlink == 1, "Unsafe lock file.")
        if os.name == "nt":
            import msvcrt

            if info.st_size == 0:
                os.write(fd, b"0")
            os.lseek(fd, 0, os.SEEK_SET)

            def acquire():
                os.lseek(fd, 0, os.SEEK_SET)
                msvcrt.locking(fd, msvcrt.LK_NBLCK, 1)

            def busy(exc):
                return getattr(exc, "winerror", None) == 33 or (
                    getattr(exc, "winerror", None) is None
                    and exc.errno in {errno.EACCES, errno.EAGAIN, errno.EDEADLK}
                )
        else:
            import fcntl

            require(
                info.st_uid == os.geteuid() and stat.S_IMODE(info.st_mode) & 0o077 == 0,
                "Unsafe lock permissions.",
            )

            def acquire():
                fcntl.flock(fd, fcntl.LOCK_EX | fcntl.LOCK_NB)

            def busy(exc):
                return exc.errno in {errno.EACCES, errno.EAGAIN}

        while True:
            try:
                acquire()
                break
            except OSError as exc:
                if not busy(exc):
                    raise
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise OperationBusy("Another operation is active.") from exc
                time.sleep(min(0.2, remaining))
        locked = True
        yield directory
    finally:
        if locked and os.name == "nt":
            import msvcrt

            os.lseek(fd, 0, os.SEEK_SET)
            msvcrt.locking(fd, msvcrt.LK_UNLCK, 1)
        os.close(fd)
