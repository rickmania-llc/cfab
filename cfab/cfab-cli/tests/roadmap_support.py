"""Shared builders for the roadmap tests."""

from __future__ import annotations

import copy
from typing import Any

STAMP = "2026-12-02T15:00:00Z"


def lane(lane_id: str = "billing", name: str = "Billing", **extra: Any) -> dict[str, Any]:
    return {"id": lane_id, "name": name, **extra}


def item(item_id: str, lane_id: str = "billing", horizon: str = "now", order: int = 0, **extra: Any) -> dict[str, Any]:
    entry: dict[str, Any] = {"id": item_id, "title": f"Item {item_id}", "lane": lane_id, "horizon": horizon, "order": order}
    entry.update(extra)
    if "feature" not in entry and "stub_status" not in entry:
        entry["stub_status"] = "idea"
    return entry


def ask(ask_id: str, status: str = "open", **extra: Any) -> dict[str, Any]:
    return {"id": ask_id, "title": f"Ask {ask_id}", "status": status, **extra}


def doc(**overrides: Any) -> dict[str, Any]:
    """A valid input document: two lanes, one stub item, no asks."""
    base: dict[str, Any] = {
        "name": "Main",
        "summary": None,
        "status": "active",
        "lanes": [lane(), lane("sms", "SMS")],
        "items": [item("A")],
        "asks": [],
    }
    base.update(copy.deepcopy(overrides))
    return base


def stored_doc(slug: str = "main", **overrides: Any) -> dict[str, Any]:
    """A valid stored document in canonical form."""
    from cfab_cli.views.roadmap_model import canonical

    base = doc(**overrides)
    for entry in base["asks"]:
        entry.setdefault("opened_at", STAMP)
        entry.setdefault("closed_at", None if entry.get("status") == "open" else STAMP)
    stored = canonical({"schema_version": 1, "slug": slug, "created_at": STAMP, "updated_at": STAMP, **base})
    for key in ("schema_version", "slug", "created_at", "updated_at"):
        if key in overrides:
            stored[key] = overrides[key]
    return stored


def reasons(problems: list[dict[str, Any]]) -> list[tuple[str, str]]:
    return [(p["reason"], p["path"]) for p in problems]


def invoke(cfab_dir, args: list[str], stdin: Any = None) -> tuple[int, Any]:
    """Run one CLI call in-process and return its exit code and parsed envelope."""
    import json

    from click.testing import CliRunner

    from cfab_cli.cli import cli

    result = CliRunner().invoke(cli, args, input=stdin, catch_exceptions=False,
                                obj={"human": False, "cfab_dir": cfab_dir})
    try:
        return result.exit_code, json.loads(result.output)
    except ValueError:
        return result.exit_code, None


def envelope(cfab_dir, args: list[str], stdin: Any = None) -> dict[str, Any]:
    """The envelope of a call that must succeed."""
    code, env = invoke(cfab_dir, args, stdin)
    assert code == 0 and env and env["ok"] is True, env
    return env


def epic_dir(cfab_dir, epic: str = "E"):
    return cfab_dir / "planning" / "epics" / epic


def roadmap_dir(cfab_dir, slug: str = "main", epic: str = "E"):
    return epic_dir(cfab_dir, epic) / "roadmaps" / slug


def feature_file(cfab_dir, slug: str, epic: str = "E"):
    return epic_dir(cfab_dir, epic) / "features" / slug / "feature.json"


def _feature(cfab_dir, epic: str, slug: str, status: str) -> None:
    import json

    name = slug.upper()
    if status == "dev_frd":
        envelope(cfab_dir, ["create-feature", epic, slug, name, "--dev-frd"])
        return
    args = ["create-feature", epic, slug, name]
    if status == "defined":
        args += ["--quest-refs", json.dumps([{"slug": f"q-{slug}", "provides": "findings"}])]
    envelope(cfab_dir, args)
    if status in ("rds_complete", "planning", "complete", "executed"):
        envelope(cfab_dir, ["create-rd", epic, slug, "1-x", "RD x", "--body-file", "-"], "# RD x\n")
    if status == "planning":
        envelope(cfab_dir, ["create-rd", epic, slug, "2-y", "RD y", "--body-file", "-"], "# RD y\n")
    if status in ("planning", "complete", "executed"):
        envelope(cfab_dir, ["create-plan", epic, slug, "1-x", "Plan x", "--body-file", "-"], "# Plan x\n")
    if status == "executed":
        envelope(cfab_dir, ["mark-executed", epic, slug])
    if status == "archived":
        envelope(cfab_dir, ["archive-feature", epic, slug])


def seed(cfab_dir, features: dict[str, str] | None = None, epic: str = "E") -> None:
    """Epic *epic* and one feature per ``{slug: status}``, each reached through the CLI."""
    if not (epic_dir(cfab_dir, epic) / "epic.json").is_file():
        envelope(cfab_dir, ["create-epic", epic, f"Epic {epic}"])
    for slug, status in (features or {}).items():
        _feature(cfab_dir, epic, slug, status)


def write_seed(tmp_path, data: Any, name: str = "seed.json"):
    import json

    path = tmp_path / name
    path.write_text(data if isinstance(data, str) else json.dumps(data), encoding="utf-8")
    return path


def create(cfab_dir, tmp_path, data: Any = None, slug: str = "main", name: str = "Main", epic: str = "E",
           extra: tuple[str, ...] = ()) -> tuple[int, Any]:
    args = ["create-roadmap", *extra]
    if data is not None:
        args += ["--roadmap-file", str(write_seed(tmp_path, data, "seed.json"))]
    return invoke(cfab_dir, [*args, "--", epic, slug, name])


def file_bytes(*paths) -> list[bytes]:
    return [path.read_bytes() for path in paths]


def registries(cfab_dir, epic: str = "E") -> list[bytes]:
    return file_bytes(epic_dir(cfab_dir, epic) / "epic.json", cfab_dir / "planning" / "epics.json")


def token_of(path) -> str:
    from cfab_cli.views.test_config import token_for_bytes

    return token_for_bytes(path.read_bytes())


def write_doc(cfab_dir, tmp_path, doc: str, body: bytes, roadmap: str = "main", epic: str = "E") -> tuple[int, Any]:
    path = tmp_path / f"body-{doc}.md"
    path.write_bytes(body)
    return invoke(cfab_dir, ["write-roadmap-doc", "--body-file", str(path), "--", epic, roadmap, doc])


def append_log(cfab_dir, tmp_path, entry: Any, roadmap: str = "main", epic: str = "E") -> tuple[int, Any]:
    path = write_seed(tmp_path, entry, "entry.json")
    return invoke(cfab_dir, ["append-roadmap-log", "--entry-file", str(path), "--", epic, roadmap])


def edit_roadmap(cfab_dir, change, slug: str = "main", epic: str = "E") -> None:
    """Hand-edit a stored roadmap.json, as a person outside the CLI would."""
    import json

    path = roadmap_dir(cfab_dir, slug, epic) / "roadmap.json"
    data = json.loads(path.read_text(encoding="utf-8"))
    change(data)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def show(cfab_dir, slug: str = "main", epic: str = "E") -> dict[str, Any]:
    return envelope(cfab_dir, ["show", "roadmap", epic, slug])["data"]


def write_factory_run_state(cfab_dir, run_id: str, folder: str | None = None, **fields: Any):
    """Write a factory run's run-state.json into the store's agent-owned run workspace."""
    import json

    state = {"run_id": run_id, **fields}
    path = cfab_dir / "factory" / "runs" / (folder or run_id) / "run-state.json"
    path.parent.mkdir(parents=True, exist_ok=True)
    path.write_text(json.dumps({k: v for k, v in state.items() if v is not None}), encoding="utf-8")
    return path


def add_run(path, **entry: Any) -> None:
    """Append one factory_runs[] entry to a feature.json, as record-factory-run would leave it."""
    import json

    data = json.loads(path.read_text(encoding="utf-8"))
    data.setdefault("factory_runs", []).append(entry)
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def set_mtime(path, stamp: str) -> None:
    import os
    from datetime import datetime

    moment = datetime.fromisoformat(stamp.replace("Z", "+00:00")).timestamp()
    os.utime(path, (moment, moment))


def refine(cfab_dir, data: Any, slug: str = "main", epic: str = "E", base_token: str | None = None) -> tuple[int, Any]:
    """refine-roadmap with *data* on stdin, as the planner sends show roadmap's edited data."""
    import json

    args = ["refine-roadmap", "--roadmap-file", "-"]
    if base_token is not None:
        args += ["--base-token", base_token]
    return invoke(cfab_dir, [*args, "--", epic, slug], json.dumps(data))
