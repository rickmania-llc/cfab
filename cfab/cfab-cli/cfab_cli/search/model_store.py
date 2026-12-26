"""Pinned identity of the embedding model, where its files are found, and how they are placed.

Standard library only, so resolving the model never loads the runtime and
never opens a connection. Only fetch() downloads, and only through open_url().
"""

from __future__ import annotations

import hashlib
import os
import tempfile
from dataclasses import dataclass
from pathlib import Path
from typing import Iterator, NamedTuple, Optional

from .config import EMBEDDING_MODEL

MODEL_REPO = "sentence-transformers/all-MiniLM-L6-v2"
MODEL_REVISION = "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
MODEL_LICENSE = "Apache-2.0"

OVERRIDE_ENV = "CFAB_MODEL_DIR"


@dataclass(frozen=True)
class ModelFile:
    name: str
    upstream: str
    size: int
    sha256: str


MODEL_FILES: tuple[ModelFile, ...] = (
    ModelFile(
        "model.onnx", "onnx/model.onnx", 90_405_214,
        "6fd5d72fe4589f189f8ebc006442dbb529bb7ce38f8082112682524616046452",
    ),
    ModelFile(
        "tokenizer.json", "tokenizer.json", 466_247,
        "be50c3628f2bf5bb5e3a7f17b1f74611b2561a3a27eeab05e5aa30f411572037",
    ),
)


class ModelNotFoundError(RuntimeError):
    """Raised when no consulted location holds a usable copy of the model."""


class Candidate(NamedTuple):
    source: str
    path: Optional[Path]
    usable: bool
    detail: str


class ResolvedModel(NamedTuple):
    source: str
    path: Path


def package_model_dir() -> Path:
    """Return the model directory inside the installed package, so a bundled copy travels with it."""
    return Path(__file__).resolve().parents[1] / "models" / EMBEDDING_MODEL


def user_model_dir() -> Path:
    """Return the per-user model directory, read from the environment on every call."""
    base = os.environ.get("XDG_DATA_HOME") or str(Path.home() / ".local" / "share")
    return Path(base) / "cfab" / "models" / EMBEDDING_MODEL


def check_dir(path: Path) -> tuple[bool, str]:
    """Report whether *path* holds every pinned file at its pinned size; a stat, never a hash."""
    if not path.is_dir():
        return False, "directory does not exist"
    for f in MODEL_FILES:
        target = path / f.name
        if not target.is_file():
            return False, f"{f.name} missing"
        size = target.stat().st_size
        if size != f.size:
            return False, f"{f.name} has an unexpected size ({size} bytes, expected {f.size})"
    return True, "both files present at the pinned sizes"


def candidates() -> Iterator[Candidate]:
    """Walk the three locations in lookup order; a set override is the only one consulted."""
    override = os.environ.get(OVERRIDE_ENV)
    if override:
        path = Path(override)
        usable, detail = check_dir(path)
        yield Candidate("override", path, usable, f"{OVERRIDE_ENV}={override}: {detail}")
    else:
        yield Candidate("override", None, False, f"{OVERRIDE_ENV} is not set")
    for source, path in (("package", package_model_dir()), ("user", user_model_dir())):
        if override:
            yield Candidate(source, path, False, f"not consulted while {OVERRIDE_ENV} is set")
        else:
            usable, detail = check_dir(path)
            yield Candidate(source, path, usable, detail)


def resolve() -> ResolvedModel:
    """Return the first usable location, or raise ModelNotFoundError saying where it looked."""
    walk = list(candidates())
    for candidate in walk:
        if candidate.usable:
            return ResolvedModel(candidate.source, candidate.path)
    override = os.environ.get(OVERRIDE_ENV)
    if override:
        looked = [walk[0]]
        # A bare fetch places into the per-user directory, which is not consulted while the override is set.
        remedy = (f"run 'cfab model fetch --dest {override}' to install it there, "
                  f"or unset {OVERRIDE_ENV}")
    else:
        looked = walk
        remedy = "run 'cfab model fetch' to install it"
    places = "; ".join(f"{c.source}: {c.path or '-'} ({c.detail})" for c in looked)
    raise ModelNotFoundError(
        f"embedding model {EMBEDDING_MODEL} is not installed on this machine; {remedy} (looked in: {places})"
    )


DOWNLOAD_TIMEOUT = 30
_CHUNK = 1 << 20


class SourceError(ValueError):
    """A --from directory that is missing or lacks one of the pinned files."""

    def __init__(self, message: str, details: dict) -> None:
        super().__init__(message)
        self.details = details


class IntegrityMismatch(Exception):
    """A file whose size or SHA-256 differs from its pin; nothing was placed for it."""

    def __init__(self, pinned: ModelFile, actual_size: int, actual_sha256: str) -> None:
        kind = "size" if actual_size != pinned.size else "SHA-256"
        super().__init__(f"{pinned.name} failed verification: unexpected {kind}")
        self.details = {
            "file": pinned.name,
            "expected_size": pinned.size,
            "actual_size": actual_size,
            "expected_sha256": pinned.sha256,
            "actual_sha256": actual_sha256,
        }


def file_url(pinned: ModelFile) -> str:
    return f"https://huggingface.co/{MODEL_REPO}/resolve/{MODEL_REVISION}/{pinned.upstream}"


def user_agent() -> str:
    """A generic agent naming only the client and its version, never the user or the host."""
    from ..version import PRODUCT_VERSION

    return f"cfab-cli/{PRODUCT_VERSION}"


def open_url(request, timeout: float):
    """Open *request*; the one place the CLI connects to the network for the model."""
    import urllib.request

    return urllib.request.urlopen(request, timeout=timeout)  # pragma: no cover - never run in tests


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with open(path, "rb") as fh:
        for chunk in iter(lambda: fh.read(_CHUNK), b""):
            digest.update(chunk)
    return digest.hexdigest()


def verify_dir(path: Path) -> bool:
    """True only when every pinned file is present with its pinned SHA-256."""
    for f in MODEL_FILES:
        target = path / f.name
        if not target.is_file() or target.stat().st_size != f.size or sha256_of(target) != f.sha256:
            return False
    return True


def _local_sources(source: Path) -> dict[str, Path]:
    if not source.is_dir():
        raise SourceError(f"--from '{source}' is not an existing directory", {"from": str(source)})
    found: dict[str, Path] = {}
    for f in MODEL_FILES:
        for candidate in (source / f.name, source / f.upstream):
            if candidate.is_file():
                found[f.name] = candidate
                break
        else:
            raise SourceError(
                f"--from '{source}' has no {f.name} (looked for {f.name} and {f.upstream})",
                {"from": str(source), "missing": f.name},
            )
    return found


def _current_umask() -> int:
    mask = os.umask(0)
    os.umask(mask)
    return mask


def _place(stream, target_dir: Path, pinned: ModelFile) -> int:
    """Write *stream* beside its final name, verify it, then rename it into place atomically."""
    fd, tmp_name = tempfile.mkstemp(dir=str(target_dir), prefix=f".{pinned.name}.", suffix=".part")
    try:
        # mkstemp is always 0600; a shared or package-side copy must stay readable by other accounts.
        os.fchmod(fd, 0o666 & ~_current_umask())
        digest = hashlib.sha256()
        size = 0
        with os.fdopen(fd, "wb") as out:
            for chunk in iter(lambda: stream.read(_CHUNK), b""):
                digest.update(chunk)
                out.write(chunk)
                size += len(chunk)
            out.flush()
            os.fsync(out.fileno())
        if size != pinned.size or digest.hexdigest() != pinned.sha256:
            raise IntegrityMismatch(pinned, size, digest.hexdigest())
        os.replace(tmp_name, target_dir / pinned.name)
    except BaseException:
        Path(tmp_name).unlink(missing_ok=True)
        raise
    return size


def fetch(source: Optional[str] = None, dest: Optional[str] = None, force: bool = False) -> dict:
    """Place both pinned files in *dest* (default: the per-user location), from *source* or the hub."""
    import urllib.request

    target = Path(dest) if dest else user_model_dir()
    local = _local_sources(Path(source)) if source is not None else None
    origin = "local" if local is not None else "hub"
    target.mkdir(parents=True, exist_ok=True)
    if not force and verify_dir(target):
        return {"action": "already_present", "source": origin, "path": str(target),
                "files_touched": [], "bytes_downloaded": 0}
    written: list[str] = []
    downloaded = 0
    for f in MODEL_FILES:
        if local is not None:
            with open(local[f.name], "rb") as stream:
                _place(stream, target, f)
        else:
            request = urllib.request.Request(file_url(f), headers={"User-Agent": user_agent()})
            with open_url(request, timeout=DOWNLOAD_TIMEOUT) as stream:
                downloaded += _place(stream, target, f)
        written.append(str(target / f.name))
    return {"action": "copied" if local is not None else "fetched", "source": origin, "path": str(target),
            "files_touched": written, "bytes_downloaded": downloaded}
