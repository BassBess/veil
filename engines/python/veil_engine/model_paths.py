"""Local catalog filesystem checks and crash-released advisory locks."""
from contextlib import contextmanager
import os
from pathlib import Path
import stat
import time

from veil_engine.components import EngineError

UNSAFE = "The local model library contains an unsafe path. Preserve it and review the installation."


def check_object(info, directory, *, managed=True):
    valid_type = stat.S_ISDIR(info.st_mode) if directory else stat.S_ISREG(info.st_mode)
    if (not valid_type or getattr(info, "st_file_attributes", 0) & 0x400
            or (not directory and managed and info.st_nlink != 1)
            or (managed and hasattr(os, "getuid")
                and (info.st_uid != os.getuid() or info.st_mode & 0o022))):
        raise EngineError(UNSAFE, "invalid_model_path")


def check_path(path, *, directory=False, missing=False, managed=True):
    try:
        info = path.lstat()
    except FileNotFoundError:
        if missing:
            return False
        raise
    check_object(info, directory, managed=managed)
    return True


@contextmanager
def open_artifact(root, relative, *, managed=False, append=False):
    """Open beneath a checked directory, pinning each directory during traversal on POSIX."""
    root = Path(root)
    if relative.is_absolute() or not relative.parts or ".." in relative.parts:
        raise EngineError(UNSAFE, "invalid_model_path")
    flags = os.O_WRONLY | os.O_APPEND if append else os.O_RDONLY
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    flags |= getattr(os, "O_BINARY", 0)
    if os.open in os.supports_dir_fd:
        # Only the final artifact may be opened for writing during resume.
        directory_flags = os.O_RDONLY | os.O_DIRECTORY | getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
        parent = os.open(root, directory_flags)
        try:
            check_object(os.fstat(parent), True, managed=managed)
            for part in relative.parts[:-1]:
                child = os.open(part, directory_flags, dir_fd=parent)
                os.close(parent)
                parent = child
                check_object(os.fstat(parent), True, managed=managed)
            fd = os.open(relative.name, flags, dir_fd=parent)
        finally:
            os.close(parent)
    else:
        path = root
        check_path(path, directory=True, managed=managed)
        for part in relative.parts[:-1]:
            path /= part
            check_path(path, directory=True, managed=managed)
        path /= relative.name
        check_path(path, managed=managed)
        fd = os.open(path, flags)
    with os.fdopen(fd, "ab" if append else "rb") as stream:
        check_object(os.fstat(stream.fileno()), False, managed=managed)
        if append and not os.path.samestat(os.fstat(stream.fileno()), (root / relative).lstat()):
            raise EngineError(UNSAFE, "invalid_model_path")
        yield stream


def try_lock(fd, exclusive):
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes
        import msvcrt

        class Overlapped(ctypes.Structure):
            _fields_ = [("internal", ctypes.c_size_t), ("internal_high", ctypes.c_size_t),
                        ("offset", wintypes.DWORD), ("offset_high", wintypes.DWORD),
                        ("event", wintypes.HANDLE)]

        lock = ctypes.WinDLL("kernel32", use_last_error=True).LockFileEx
        lock.argtypes = [wintypes.HANDLE, wintypes.DWORD, wintypes.DWORD, wintypes.DWORD,
                         wintypes.DWORD, ctypes.POINTER(Overlapped)]
        lock.restype = wintypes.BOOL
        if not lock(msvcrt.get_osfhandle(fd), 1 | (2 if exclusive else 0), 0, 1, 0,
                    ctypes.byref(Overlapped(offset=4096))):
            error = ctypes.get_last_error()
            if error == 33:
                raise BlockingIOError
            raise ctypes.WinError(error)
    else:
        import fcntl
        fcntl.flock(fd, (fcntl.LOCK_EX if exclusive else fcntl.LOCK_SH) | fcntl.LOCK_NB)


def acquire(path, *, exclusive, checkpoint=lambda: None, timeout=0.75, existing_only=False):
    """Return a noninheritable descriptor. Closing it releases the lease."""
    check_path(path, missing=not existing_only)
    flags = os.O_RDONLY if existing_only else os.O_RDWR | os.O_CREAT
    flags |= getattr(os, "O_NOFOLLOW", 0) | getattr(os, "O_NONBLOCK", 0)
    fd = os.open(path, flags, 0o600)
    try:
        check_object(os.fstat(fd), False)
        deadline = time.monotonic() + timeout
        while True:
            checkpoint()
            try:
                try_lock(fd, exclusive)
                if not os.path.samestat(os.fstat(fd), path.lstat()):
                    raise EngineError(UNSAFE, "invalid_model_path")
                return fd
            except BlockingIOError:
                remaining = deadline - time.monotonic()
                if remaining <= 0:
                    raise EngineError("The model library is busy. Unload the model in other Veil sessions and retry.",
                                      "model_busy") from None
                time.sleep(min(remaining, 0.025))
    except BaseException:
        os.close(fd)
        raise


@contextmanager
def lease(path, **options):
    fd = acquire(path, **options)
    try:
        yield
    finally:
        os.close(fd)
