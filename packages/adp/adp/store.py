"""Where a device or the hub keeps its keys and certificates (ADP v1 §3).

A store holds named blobs: get / put / delete. Backends:
- FileStore: one file per name in a folder only the owner can read (0700 / 0600). On Windows each blob is
  also sealed with DPAPI for the current user, so a copied file is useless on another account or PC.
- MemoryStore: for tests.
macOS Keychain and Linux Secret Service backends can come later behind the same three methods; FileStore
already works on both.
"""

import os
import pathlib
import re
import sys
import tempfile

NAME = re.compile(r"^[a-z0-9][a-z0-9_.-]{0,63}$")


class StoreError(Exception):
    pass


def _check(name):
    if not NAME.match(name or ""):
        raise StoreError(f"bad store name {name!r}")


class MemoryStore:
    def __init__(self):
        self._data = {}

    def get(self, name):
        _check(name)
        return self._data.get(name)

    def put(self, name, data):
        _check(name)
        self._data[name] = bytes(data)

    def delete(self, name):
        _check(name)
        self._data.pop(name, None)


# Windows DPAPI ----------------------------------------------------------------------------------

if sys.platform == "win32":
    import ctypes
    from ctypes import wintypes

    class _Blob(ctypes.Structure):
        _fields_ = [("cbData", wintypes.DWORD), ("pbData", ctypes.POINTER(ctypes.c_char))]

    _crypt32 = ctypes.windll.crypt32
    _kernel32 = ctypes.windll.kernel32
    _ENTROPY = b"aurora-adp-v1"
    _UI_FORBIDDEN = 0x1

    def _blob(data):
        buf = ctypes.create_string_buffer(data, len(data))
        return _Blob(len(data), ctypes.cast(buf, ctypes.POINTER(ctypes.c_char))), buf

    def _dpapi(fn, data):
        src, _keep = _blob(data)
        ent, _keep2 = _blob(_ENTROPY)
        out = _Blob()
        if not fn(ctypes.byref(src), None, ctypes.byref(ent), None, None, _UI_FORBIDDEN, ctypes.byref(out)):
            raise StoreError(f"DPAPI failed ({ctypes.GetLastError()})")
        try:
            return ctypes.string_at(out.pbData, out.cbData)
        finally:
            _kernel32.LocalFree(out.pbData)

    def _seal(data):
        return _dpapi(_crypt32.CryptProtectData, data)

    def _open(data):
        return _dpapi(_crypt32.CryptUnprotectData, data)
else:
    def _seal(data):
        return data

    def _open(data):
        return data


class FileStore:
    """Blobs as files in `folder` (created 0700); each file written 0600 and atomically replaced."""

    def __init__(self, folder, seal=True):
        self.folder = pathlib.Path(folder)
        self.seal = seal and sys.platform == "win32"
        self.folder.mkdir(parents=True, exist_ok=True)
        if sys.platform != "win32":
            os.chmod(self.folder, 0o700)

    def _path(self, name):
        _check(name)
        return self.folder / (name + (".dpapi" if self.seal else ""))

    def get(self, name):
        try:
            data = self._path(name).read_bytes()
        except FileNotFoundError:
            return None
        return _open(data) if self.seal else data

    def put(self, name, data):
        data = _seal(bytes(data)) if self.seal else bytes(data)
        path = self._path(name)
        fd, tmp = tempfile.mkstemp(dir=self.folder, prefix=".tmp-")
        try:
            if sys.platform != "win32":
                os.fchmod(fd, 0o600)
            with os.fdopen(fd, "wb") as f:
                f.write(data)
            os.replace(tmp, path)
        except BaseException:
            pathlib.Path(tmp).unlink(missing_ok=True)
            raise

    def delete(self, name):
        self._path(name).unlink(missing_ok=True)


def data_dir(app):
    """The usual per-user data folder for `app` on this platform."""
    if sys.platform == "win32":
        base = pathlib.Path(os.environ.get("LOCALAPPDATA") or pathlib.Path.home() / "AppData" / "Local")
    elif sys.platform == "darwin":
        base = pathlib.Path.home() / "Library" / "Application Support"
    else:
        base = pathlib.Path(os.environ.get("XDG_DATA_HOME") or pathlib.Path.home() / ".local" / "share")
    return base / app / "adp"


def default(app):
    """The platform's store for `app` (e.g. default("aurora-camera"))."""
    return FileStore(data_dir(app))
