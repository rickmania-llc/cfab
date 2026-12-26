"""cfab model status and cfab model fetch."""

from __future__ import annotations

import hashlib
import io
import json
import os
import socket
import stat
import subprocess
import sys
import urllib.error
from pathlib import Path

import pytest
from click.testing import CliRunner

from tests.bundle_support import set_lock_timeout
from tests.embed_support import ConnectionRecorder, purge_cli_modules

MODEL = "all-MiniLM-L6-v2"
BASE = "https://huggingface.co/sentence-transformers/all-MiniLM-L6-v2/resolve/1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
PAYLOADS = {"model.onnx": b"onnx-model!", "tokenizer.json": b'{"tokenizer": "stand"}\n'}
CLI_ROOT = Path(__file__).resolve().parents[1]

_stdouts: list[str] = []


def _single_envelope(stdout: str) -> dict:
    text = stdout.strip()
    obj, end = json.JSONDecoder().raw_decode(text)
    assert isinstance(obj, dict) and text[end:].strip() == "", stdout
    return obj


@pytest.fixture(autouse=True)
def fresh_modules():
    purge_cli_modules()
    yield


@pytest.fixture
def store():
    from cfab_cli.search import model_store

    return model_store


@pytest.fixture
def pins(store, monkeypatch):
    files = tuple(
        store.ModelFile(f.name, f.upstream, len(PAYLOADS[f.name]), hashlib.sha256(PAYLOADS[f.name]).hexdigest())
        for f in store.MODEL_FILES
    )
    monkeypatch.setattr(store, "MODEL_FILES", files)
    return files


class Opener:
    """Stands in for model_store.open_url, serving the stand-in payloads by URL."""

    def __init__(self) -> None:
        self.requests: list[dict] = []
        self.bodies: dict[str, object] = {}

    def __call__(self, request, timeout):
        url = request.full_url
        self.requests.append({"url": url, "agent": request.get_header("User-agent"), "timeout": timeout})
        name = "model.onnx" if url.endswith("/onnx/model.onnx") else "tokenizer.json"
        body = self.bodies.get(name, PAYLOADS[name])
        if isinstance(body, BaseException):
            raise body
        if callable(body):
            return body()
        return io.BytesIO(body)


@pytest.fixture
def opener(store, pins, monkeypatch):
    rec = Opener()
    monkeypatch.setattr(store, "open_url", rec)
    return rec


def _run(args: list[str], cfab_dir: Path | None = None):
    from cfab_cli.cli import cli

    obj = {"cfab_dir": cfab_dir} if cfab_dir is not None else {}
    result = CliRunner().invoke(cli, ["model", *args], obj=obj)
    _stdouts.append(result.stdout)
    return result, _single_envelope(result.stdout)


def _user_dir() -> Path:
    return Path(os.environ["XDG_DATA_HOME"]) / "cfab" / "models" / MODEL


def _place(directory: Path, content: dict[str, bytes] | None = None) -> Path:
    directory.mkdir(parents=True, exist_ok=True)
    for name, data in (content or PAYLOADS).items():
        (directory / name).write_bytes(data)
    return directory


@pytest.fixture
def no_override(monkeypatch):
    monkeypatch.delenv("CFAB_MODEL_DIR", raising=False)


@pytest.fixture
def package_dir(store, tmp_path, monkeypatch):
    path = tmp_path / "package-side" / MODEL
    monkeypatch.setattr(store, "package_model_dir", lambda: path)
    return path


def _listing(*roots: Path) -> dict:
    out = {}
    for root in roots:
        for p in sorted(root.rglob("*")) if root.exists() else []:
            out[str(p)] = p.stat().st_mtime_ns
    return out


def test_R8_T1_model_group_is_registered_with_status_and_fetch():
    from cfab_cli.cli import cli

    assert "model" in cli.commands
    assert set(cli.commands["model"].commands) == {"status", "fetch"}


def test_R8_T2_model_is_exempt_from_the_store_gate():
    from cfab_cli import cli as cli_mod

    assert cli_mod.is_gated("model") is False
    assert cli_mod.GATE_EXEMPT_VERBS == {"list", "show", "context", "project", "search", "validate", "doctor",
                                         "store", "config", "branch", "run", "export", "import", "model",
                                         "setup", "sessions"}


def test_R8_T3_status_works_with_no_store_and_creates_nothing(tmp_path, monkeypatch):
    absent = tmp_path / "no-store"
    monkeypatch.setenv("CFAB_DIR", str(absent))
    result, data = _run(["status"], absent)
    assert result.exit_code == 0 and data["ok"] is True
    assert not absent.exists()


def test_R8_T4_nothing_installed_reports_unavailable_with_three_candidates(package_dir):
    result, data = _run(["status"])
    assert result.exit_code == 0 and data["ok"] is True
    d = data["data"]
    assert (d["available"], d["source"], d["path"], d["verified"]) == (False, None, None, None)
    assert [c["source"] for c in d["candidates"]] == ["override", "package", "user"]
    for c in d["candidates"]:
        assert set(c) == {"source", "path", "usable", "detail"} and c["usable"] is False


def test_R8_T5_status_reports_the_pinned_identity():
    _, data = _run(["status"])
    d = data["data"]
    assert d["model"] == MODEL
    assert d["repo"] == "sentence-transformers/all-MiniLM-L6-v2"
    assert d["revision"] == "1110a243fdf4706b3f48f1d95db1a4f5529b4d41"
    assert d["license"] == "Apache-2.0"


def test_R8_T6_unset_override_is_explained(no_override, package_dir):
    _, data = _run(["status"])
    override = data["data"]["candidates"][0]
    assert override["usable"] is False
    assert "CFAB_MODEL_DIR" in override["detail"] and "not set" in override["detail"]


def test_R8_T7_missing_file_and_wrong_size_are_explained(pins, no_override, package_dir):
    _place(package_dir, {"tokenizer.json": PAYLOADS["tokenizer.json"]})
    _place(_user_dir(), {"model.onnx": PAYLOADS["model.onnx"][:-1], "tokenizer.json": PAYLOADS["tokenizer.json"]})
    _, data = _run(["status"])
    package, user = data["data"]["candidates"][1:]
    assert "model.onnx" in package["detail"] and "missing" in package["detail"]
    assert "model.onnx" in user["detail"] and "size" in user["detail"]


def test_R8_T8_per_user_copy_is_available_unverified_by_default(pins, no_override, package_dir):
    _place(_user_dir())
    _, data = _run(["status"])
    d = data["data"]
    assert (d["available"], d["source"], d["path"]) == (True, "user", str(_user_dir()))
    assert d["verified"] is None


def test_R8_T9_verify_confirms_a_matching_copy(pins, no_override, package_dir):
    _place(_user_dir())
    _, data = _run(["status", "--verify"])
    assert data["data"]["available"] is True and data["data"]["verified"] is True


def test_R8_T10_verify_catches_right_size_wrong_content(pins, no_override, package_dir):
    _place(_user_dir(), {n: b"x" * len(d) for n, d in PAYLOADS.items()})
    result, data = _run(["status", "--verify"])
    assert result.exit_code == 0
    assert data["data"]["available"] is True and data["data"]["verified"] is False


def test_R8_T11_status_reports_4_threads_on_16_cores(monkeypatch):
    monkeypatch.setattr(os, "cpu_count", lambda: 16)
    _, data = _run(["status"])
    assert data["data"]["threads"] == 4


def test_R8_T12_status_reports_the_override_thread_count(monkeypatch):
    monkeypatch.setenv("CFAB_EMBED_THREADS", "2")
    _, data = _run(["status"])
    assert data["data"]["threads"] == 2


def test_R8_T13_status_opens_no_socket_and_writes_nothing(pins, no_override, package_dir, monkeypatch):
    _place(_user_dir())
    sockets = ConnectionRecorder().install(monkeypatch)
    xdg = Path(os.environ["XDG_DATA_HOME"])
    before = _listing(_user_dir(), xdg)
    _run(["status", "--verify"])
    assert sockets.attempts == []
    assert _listing(_user_dir(), xdg) == before


def test_R8_T14_status_works_while_the_store_gate_is_held(cfab_dir, monkeypatch):
    from cfab_cli.engine import store_gate

    set_lock_timeout(monkeypatch, 1)
    holder = store_gate.acquire_exclusive(cfab_dir)
    try:
        result, data = _run(["status"], cfab_dir)
    finally:
        holder.release()
    assert result.exit_code == 0 and data["ok"] is True


def test_R8_T15_hub_fetch_places_both_files_per_user(opener):
    result, data = _run(["fetch"])
    assert result.exit_code == 0 and data["ok"] is True
    pc = data["post_cascade"]
    assert (pc["action"], pc["source"], pc["path"]) == ("fetched", "hub", str(_user_dir()))
    for name, payload in PAYLOADS.items():
        assert (_user_dir() / name).read_bytes() == payload


def test_R8_T16_fetch_requests_exactly_the_pinned_urls(opener):
    _run(["fetch"])
    urls = [r["url"] for r in opener.requests]
    assert sorted(urls) == sorted([f"{BASE}/tokenizer.json", f"{BASE}/onnx/model.onnx"])
    assert len(urls) == len(set(urls)) == 2


def test_R8_T17_fetch_sends_generic_agent_with_30s_timeout(opener):
    _run(["fetch"])
    import getpass

    for r in opener.requests:
        assert r["agent"].startswith("cfab-cli/")
        assert getpass.getuser() not in r["agent"] and socket.gethostname() not in r["agent"]
        assert "@" not in r["agent"]
        assert r["timeout"] == 30


def test_R8_T18_fetch_reports_files_and_bytes(opener):
    assert (len(PAYLOADS["model.onnx"]), len(PAYLOADS["tokenizer.json"])) == (11, 23)
    _, data = _run(["fetch"])
    pc = data["post_cascade"]
    assert sorted(pc["files_touched"]) == sorted([str(_user_dir() / "model.onnx"), str(_user_dir() / "tokenizer.json")])
    assert pc["bytes_downloaded"] == 34


def test_R8_T19_successful_fetch_leaves_no_temporary_file(opener):
    _run(["fetch"])
    assert sorted(p.name for p in _user_dir().iterdir()) == ["model.onnx", "tokenizer.json"]


def test_R8_T19_placed_files_follow_the_umask_not_mkstemp(opener):
    old = os.umask(0o022)
    try:
        _run(["fetch"])
    finally:
        os.umask(old)
    for name in PAYLOADS:
        assert stat.S_IMODE((_user_dir() / name).stat().st_mode) == 0o644


def test_R8_T20_second_fetch_is_already_present(opener):
    _run(["fetch"])
    mtimes = {n: (_user_dir() / n).stat().st_mtime_ns for n in PAYLOADS}
    opener.requests.clear()
    _, data = _run(["fetch"])
    pc = data["post_cascade"]
    assert pc["action"] == "already_present" and pc["files_touched"] == [] and pc["bytes_downloaded"] == 0
    assert opener.requests == []
    assert {n: (_user_dir() / n).stat().st_mtime_ns for n in PAYLOADS} == mtimes


def test_R8_T21_already_present_needs_a_checksum_match(opener):
    _place(_user_dir(), {n: b"x" * len(d) for n, d in PAYLOADS.items()})
    _, data = _run(["fetch"])
    assert data["post_cascade"]["action"] == "fetched"
    for name, payload in PAYLOADS.items():
        assert (_user_dir() / name).read_bytes() == payload


def test_R8_T22_force_fetches_again(opener):
    _run(["fetch"])
    opener.requests.clear()
    _, data = _run(["fetch", "--force"])
    assert len(opener.requests) == 2
    assert data["post_cascade"]["action"] == "fetched"


def _corrupt_model() -> bytes:
    return b"X" * len(PAYLOADS["model.onnx"])


def test_R8_T23_checksum_mismatch_is_integrity_error(opener, pins):
    opener.bodies["model.onnx"] = _corrupt_model()
    result, data = _run(["fetch"])
    assert result.exit_code == 1 and data["ok"] is False
    assert data["error"]["code"] == "INTEGRITY_ERROR"
    details = data["error"]["details"]
    assert details["file"] == "model.onnx"
    assert details["expected_sha256"] == pins[0].sha256
    assert details["actual_sha256"] == hashlib.sha256(_corrupt_model()).hexdigest()


def test_R8_T24_mismatch_places_nothing_and_leaves_no_temp(opener):
    opener.bodies["model.onnx"] = _corrupt_model()
    _user_dir().mkdir(parents=True)
    _run(["fetch"])
    names = [p.name for p in _user_dir().iterdir()]
    assert "model.onnx" not in names
    assert set(names) <= {"tokenizer.json"}
    if names:
        assert (_user_dir() / "tokenizer.json").read_bytes() == PAYLOADS["tokenizer.json"]


def test_R8_T25_failed_fetch_leaves_a_good_file_untouched(opener):
    _place(_user_dir())
    before = ((_user_dir() / "model.onnx").read_bytes(), (_user_dir() / "model.onnx").stat().st_mtime_ns)
    opener.bodies["model.onnx"] = _corrupt_model()
    _, data = _run(["fetch", "--force"])
    assert data["error"]["code"] == "INTEGRITY_ERROR"
    assert ((_user_dir() / "model.onnx").read_bytes(), (_user_dir() / "model.onnx").stat().st_mtime_ns) == before


def test_R8_T26_short_download_is_integrity_error_with_sizes(opener):
    opener.bodies["model.onnx"] = PAYLOADS["model.onnx"][:-1]
    result, data = _run(["fetch"])
    assert result.exit_code == 1 and data["error"]["code"] == "INTEGRITY_ERROR"
    details = data["error"]["details"]
    assert details["file"] == "model.onnx"
    assert details["expected_size"] == 11 and details["actual_size"] == 10


def _no_model_files(directory: Path) -> bool:
    return not directory.exists() or [p.name for p in directory.iterdir()] == []


def test_R8_T27_opener_failure_is_io_error_and_places_nothing(opener):
    opener.bodies["model.onnx"] = urllib.error.URLError("unreachable")
    opener.bodies["tokenizer.json"] = urllib.error.URLError("unreachable")
    result, data = _run(["fetch"])
    assert result.exit_code == 2 and data["ok"] is False and data["error"]["code"] == "IO_ERROR"
    assert _no_model_files(_user_dir())


class _BreaksAfterFive(io.RawIOBase):
    def __init__(self) -> None:
        self.sent = False

    def readable(self):
        return True

    def read(self, n=-1):
        if not self.sent:
            self.sent = True
            return b"onnx-"
        raise OSError("connection reset")


def test_R8_T28_mid_download_failure_leaves_no_partial_model(opener):
    opener.bodies["model.onnx"] = _BreaksAfterFive
    result, data = _run(["fetch"])
    assert result.exit_code == 2 and data["error"]["code"] == "IO_ERROR"
    names = [p.name for p in _user_dir().iterdir()] if _user_dir().exists() else []
    assert "model.onnx" not in names and set(names) <= {"tokenizer.json"}


def test_R8_T29_unwritable_destination_is_io_error(opener, tmp_path):
    (tmp_path / "blocker").write_text("a regular file")
    result, data = _run(["fetch", "--dest", str(tmp_path / "blocker" / "models")])
    assert result.exit_code == 2 and data["error"]["code"] == "IO_ERROR"


@pytest.fixture
def refusing_opener(store, pins, monkeypatch):
    calls = []

    def refuse(*args, **_kwargs):
        calls.append(args)
        raise AssertionError("--from must not open a URL")

    monkeypatch.setattr(store, "open_url", refuse)
    return calls


def test_R8_T30_from_flat_directory_copies_without_network(refusing_opener, tmp_path):
    source = _place(tmp_path / "source")
    result, data = _run(["fetch", "--from", str(source)])
    assert result.exit_code == 0
    assert (data["post_cascade"]["action"], data["post_cascade"]["source"]) == ("copied", "local")
    for name, payload in PAYLOADS.items():
        assert (_user_dir() / name).read_bytes() == payload
    assert refusing_opener == []


def test_R8_T31_from_accepts_the_upstream_layout(refusing_opener, tmp_path):
    source = tmp_path / "upstream"
    (source / "onnx").mkdir(parents=True)
    (source / "onnx" / "model.onnx").write_bytes(PAYLOADS["model.onnx"])
    (source / "tokenizer.json").write_bytes(PAYLOADS["tokenizer.json"])
    _, data = _run(["fetch", "--from", str(source)])
    assert data["post_cascade"]["action"] == "copied"
    assert (_user_dir() / "model.onnx").read_bytes() == PAYLOADS["model.onnx"]


def test_R8_T32_from_directory_missing_a_file_is_validation_error(refusing_opener, tmp_path):
    source = _place(tmp_path / "half", {"model.onnx": PAYLOADS["model.onnx"]})
    result, data = _run(["fetch", "--from", str(source)])
    assert result.exit_code == 1 and data["error"]["code"] == "VALIDATION_ERROR"
    assert _no_model_files(_user_dir())


def test_R8_T33_from_regular_file_is_validation_error(refusing_opener, tmp_path):
    plain = tmp_path / "plain.txt"
    plain.write_text("not a directory")
    result, data = _run(["fetch", "--from", str(plain)])
    assert result.exit_code == 1 and data["error"]["code"] == "VALIDATION_ERROR"


def test_R8_T34_from_absent_path_is_validation_error(refusing_opener, tmp_path):
    result, data = _run(["fetch", "--from", str(tmp_path / "absent")])
    assert result.exit_code == 1 and data["error"]["code"] == "VALIDATION_ERROR"


def test_R8_T35_from_wrong_content_is_integrity_error(refusing_opener, tmp_path):
    source = _place(tmp_path / "bad", {"model.onnx": _corrupt_model(), "tokenizer.json": PAYLOADS["tokenizer.json"]})
    result, data = _run(["fetch", "--from", str(source)])
    assert result.exit_code == 1 and data["error"]["code"] == "INTEGRITY_ERROR"
    assert not (_user_dir() / "model.onnx").exists()


def test_R8_T36_dest_places_files_there_only(opener, tmp_path):
    dest = tmp_path / "staged" / "model"
    _, data = _run(["fetch", "--dest", str(dest)])
    assert sorted(p.name for p in dest.iterdir()) == ["model.onnx", "tokenizer.json"]
    assert data["post_cascade"]["path"] == str(dest)
    assert _no_model_files(_user_dir())


def test_R8_T37_from_and_dest_combine(refusing_opener, tmp_path):
    source = _place(tmp_path / "source")
    dest = tmp_path / "dest"
    _, data = _run(["fetch", "--from", str(source), "--dest", str(dest)])
    assert data["post_cascade"]["action"] == "copied"
    assert sorted(p.name for p in dest.iterdir()) == ["model.onnx", "tokenizer.json"]


def test_R8_T38_default_fetch_writes_under_tmp_path_only(opener, tmp_path):
    _, data = _run(["fetch"])
    pc = data["post_cascade"]
    assert Path(pc["path"]).is_relative_to(tmp_path)
    assert pc["files_touched"] and all(Path(p).is_relative_to(tmp_path) for p in pc["files_touched"])


def test_R8_T39_fetch_works_with_no_store_and_creates_none(opener, tmp_path, monkeypatch):
    absent = tmp_path / "no-store"
    monkeypatch.setenv("CFAB_DIR", str(absent))
    result, data = _run(["fetch"], absent)
    assert result.exit_code == 0 and data["post_cascade"]["action"] == "fetched"
    assert not absent.exists()


def test_R8_T40_every_verb_case_printed_exactly_one_envelope():
    assert len(_stdouts) >= 30
    for stdout in _stdouts:
        _single_envelope(stdout)


def test_R8_T41_loading_the_cli_imports_no_embedder_or_runtime():
    script = ("import sys, cfab_cli.cli; "
              "print(sorted({'cfab_cli.search.embedder', 'onnxruntime'} & set(sys.modules)))")
    proc = subprocess.run([sys.executable, "-c", script], cwd=str(CLI_ROOT), capture_output=True, text=True,
                          timeout=120)
    assert proc.returncode == 0, proc.stderr
    assert proc.stdout.strip() == "[]"


def test_R8_T17_user_agent_falls_back_when_the_version_is_unknown(store, monkeypatch):
    from cfab_cli import version

    assert not (version.PAYLOAD_DIR / version.BUILD_FILE).exists()
    assert store.user_agent() == "cfab-cli/0.0.0.dev0"
