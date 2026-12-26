"""AES-256 wrapping of a bundle: one encrypted ``bundle.zip`` entry, WinZip AE-2 via pyzipper.

pyzipper is imported inside each function, so plain bundles never pay for it
and a broken install surfaces as a precondition error instead of a crash.
"""

from __future__ import annotations

import contextlib
import getpass
import os
import sys
import uuid
import zipfile
from pathlib import Path
from typing import Any, Iterator, Optional

from ..validation.errors import PreconditionError, ValidationError

INNER_NAME = "bundle.zip"


def _pyzipper() -> Any:
    try:
        import pyzipper
    except ImportError as exc:
        raise PreconditionError(
            "Encrypted bundles need the pyzipper package, which this cfab install cannot import; "
            "reinstall cfab to restore it",
            details={"package": "pyzipper"},
        ) from exc
    return pyzipper


def ensure_available() -> None:
    _pyzipper()


def new_password() -> str:
    return str(uuid.uuid4())


def write_encrypted(plain: Path, out: Path, password: str) -> None:
    """Write *plain* as the single AES-256 entry ``bundle.zip`` of a new zip at *out*."""
    pyzipper = _pyzipper()
    with pyzipper.AESZipFile(out, "w", compression=pyzipper.ZIP_STORED, encryption=pyzipper.WZ_AES) as zf:
        zf.setencryption(pyzipper.WZ_AES, nbits=256)
        zf.setpassword(password.encode("ascii"))
        zf.write(plain, arcname=INNER_NAME)


PASSWORD_ENV = "CFAB_BUNDLE_PASSWORD"
REASON_REQUIRED = "password_required"
REASON_BAD = "bad_password"
_CHUNK = 64 * 1024


def is_encrypted(path: Path) -> bool:
    """True for an AES wrapper (one encrypted ``bundle.zip``); any other encrypted zip is rejected."""
    try:
        with zipfile.ZipFile(path) as zf:
            infos = [info for info in zf.infolist() if not info.is_dir()]
    except (zipfile.BadZipFile, OSError, ValueError):
        return False
    if not any(info.flag_bits & 0x1 for info in infos):
        return False
    if len(infos) != 1 or infos[0].filename != INNER_NAME:
        raise ValidationError(
            f"An encrypted bundle must hold exactly one entry named {INNER_NAME}",
            details={"reason": "not_a_bundle_wrapper"},
        )
    return True


def _stdin_is_terminal() -> bool:
    try:
        return sys.stdin.isatty()
    except (AttributeError, ValueError):
        return False


def read_bundle_password() -> Optional[str]:
    """The password from the environment, else from a terminal prompt on stderr, else None."""
    password = os.environ.get(PASSWORD_ENV)
    if password:
        return password
    if _stdin_is_terminal():
        return getpass.getpass("Bundle password: ", stream=sys.stderr) or None
    return None


class _WriteFailed(Exception):
    """Writing the decrypted copy failed, which says nothing about the password."""

    def __init__(self, error: OSError) -> None:
        super().__init__(str(error))
        self.error = error


def _write(out: Any, chunk: bytes) -> None:
    try:
        out.write(chunk)
    except OSError as exc:
        raise _WriteFailed(exc) from exc


@contextlib.contextmanager
def decrypted(path: Path, store: Path, password: Optional[str], max_bytes: int) -> Iterator[Path]:
    """Stream the inner bundle into a temp file under the store's staging directory; removed on exit."""
    if password is None:
        raise ValidationError(
            f"This bundle is encrypted; set {PASSWORD_ENV} or run from a terminal to be prompted",
            details={"reason": REASON_REQUIRED},
        )
    pyzipper = _pyzipper()
    from .tree_swap import staging_root

    staging = staging_root(store)
    staging.mkdir(parents=True, exist_ok=True)
    target = staging / f"decrypt-{uuid.uuid4()}.zip"
    fd = os.open(target, os.O_WRONLY | os.O_CREAT | os.O_EXCL, 0o600)
    try:
        total = 0
        with os.fdopen(fd, "wb") as out:
            try:
                with pyzipper.AESZipFile(path) as zf:
                    zf.setpassword(password.encode("utf-8"))
                    with zf.open(INNER_NAME) as src:
                        while chunk := src.read(_CHUNK):
                            total += len(chunk)
                            if total > max_bytes:
                                raise ValidationError(
                                    f"The encrypted bundle holds more than {max_bytes} bytes",
                                    details={"reason": "byte_cap", "max_bytes": max_bytes},
                                )
                            _write(out, chunk)
            except (ValidationError, _WriteFailed):
                raise
            except (RuntimeError, zipfile.BadZipFile, pyzipper.BadZipFile, ValueError, OSError, EOFError) as exc:
                raise ValidationError(
                    "The bundle password is wrong, or the encrypted file is damaged",
                    details={"reason": REASON_BAD},
                ) from exc
        yield target
    except _WriteFailed as exc:
        raise exc.error from None
    finally:
        target.unlink(missing_ok=True)
        try:
            staging.rmdir()
        except OSError:
            pass
