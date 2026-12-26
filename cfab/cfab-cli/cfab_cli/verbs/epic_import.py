"""Epic bundle import: the per-feature run guard, classification and the merge-then-swap apply."""

from __future__ import annotations

import json
import os
from pathlib import Path
from typing import Any, Iterable, Optional

from ..engine import bundle, tree_swap
from ..validation.errors import PreconditionError
from ..views.run_reader import RunReader
from .bundle_export import _parsed_time
from .run import run_feature


def bundled_feature_runs(store: Path, epic: str, slugs: Iterable[str]) -> list[dict[str, str]]:
    """Running factory runs on one of the bundled features, whether or not this store has that feature."""
    wanted = set(slugs)
    reader = RunReader(store / "factory" / "runs")
    blocked = []
    for summary in reader.list_runs(status="running"):
        detail = reader.get_run(summary.run_id)
        state = detail.run_state if detail is not None else {"plan_path": summary.plan_path}
        mapped = run_feature(state)
        if mapped is not None and mapped[0] == epic and mapped[1] in wanted:
            blocked.append({"feature": mapped[1], "run_id": summary.run_id})
    return blocked


def refuse_bundled_runs(blocked: list[dict[str, str]]) -> None:
    if not blocked:
        return
    run_ids = list(dict.fromkeys(b["run_id"] for b in blocked))
    named = ", ".join(f"{b['feature']} ({b['run_id']})" for b in blocked)
    commands = ", ".join(f"cfab run cancel {run_id}" for run_id in run_ids)
    raise PreconditionError(
        f"The epic cannot be imported while a factory run is running on a bundled feature: {named}. "
        f"A stale record left by a crashed run is cleared with {commands}.",
        details={"run_ids": run_ids, "blocked_by_runs": blocked},
    )


def check_bundled_feature_runs(store: Path, epic: str, slugs: Iterable[str]) -> None:
    refuse_bundled_runs(bundled_feature_runs(store, epic, slugs))


def _read_object(path: Path) -> Optional[dict[str, Any]]:
    if path.is_symlink() or not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def epic_dir(store: Path, slug: str) -> Path:
    return store / "planning" / "epics" / slug


def check_local_readable(store: Path, slug: str) -> Optional[dict[str, Any]]:
    """The local epic.json (None for a new epic); unreadable local state is refused, never overwritten."""
    tree_swap.read_epics_registry(store)
    local = epic_dir(store, slug)
    if not os.path.lexists(local):
        return None
    data = _read_object(local / "epic.json") if local.is_dir() and not local.is_symlink() else None
    if data is None:
        raise tree_swap.RegistryError(f"{local / 'epic.json'} cannot be read as an epic; repair it and retry")
    return data


def _local_newer(incoming: Any, local: Any) -> bool:
    theirs, ours = _parsed_time(incoming), _parsed_time(local)
    return theirs is not None and ours is not None and ours > theirs


def local_features(local: Path) -> dict[str, dict[str, Any]]:
    """Every local feature folder with a readable feature.json, by folder name."""
    features_dir = local / "features"
    if features_dir.is_symlink() or not features_dir.is_dir():
        return {}
    found = {}
    for folder in sorted(features_dir.iterdir()):
        if folder.is_dir() and not folder.is_symlink():
            data = _read_object(folder / "feature.json")
            if data is not None:
                found[folder.name] = data
    return found


def ref_slugs(feature: dict[str, Any]) -> list[str]:
    refs = feature.get("quest_refs")
    if not isinstance(refs, list):
        return []
    return [r["slug"] for r in refs if isinstance(r, dict) and isinstance(r.get("slug"), str)]


def _item_row(local: Path, kind: str, item: Any) -> dict[str, Any]:
    folder, json_name = ("features", "feature.json") if kind == "feature" else ("quests", "quest.json")
    path = local / folder / item.slug / json_name
    data = _read_object(path)
    local_updated = data.get("updated_at") if data is not None else None
    return {
        "slug": item.slug, "name": item.name, "status": item.status,
        "action": "replace" if path.is_file() else "new",
        "incoming_updated_at": item.updated_at, "local_updated_at": local_updated,
        "local_newer": _local_newer(item.updated_at, local_updated),
    }


def classify_epic(store: Path, vb: bundle.ValidatedBundle) -> dict[str, Any]:
    """Compare an epic bundle with this store: what each bundled item replaces and what blocks the apply."""
    epic = vb.manifest.epic
    local_epic = check_local_readable(store, epic.slug)
    local = epic_dir(store, epic.slug)
    bundled = {f.slug for f in epic.features}
    blocked = bundled_feature_runs(store, epic.slug, [f.slug for f in epic.features])
    outside = {slug: data for slug, data in local_features(local).items() if slug not in bundled}
    features = [{**_item_row(local, "feature", f),
                 "blocked_by_runs": [b["run_id"] for b in blocked if b["feature"] == f.slug]}
                for f in epic.features]
    quests = [{**_item_row(local, "quest", q),
               "local_referenced_by": sorted(s for s, data in outside.items() if q.slug in ref_slugs(data))}
              for q in epic.quests]
    return {
        "epic": {
            "slug": epic.slug, "name": epic.name, "action": "create" if local_epic is None else "update",
            "local": None if local_epic is None else {"name": local_epic.get("name"),
                                                       "status": local_epic.get("status")},
        },
        "features": features,
        "quests": quests,
        "blocked_by_runs": blocked,
    }


class EpicCommittedError(Exception):
    """The merged epic is in place but a later step failed; the import counts as applied."""

    def __init__(self, cause: Exception) -> None:
        super().__init__(str(cause))
        self.cause = cause


def epics_entry(store: Path, slug: str, local_epic: Optional[dict[str, Any]], incoming: dict[str, Any],
                now: str) -> dict[str, Any]:
    """The epics.json entry the swap registers: the existing one, or one built from the epic.json kept."""
    if local_epic is not None:
        existing = next((e for e in tree_swap.read_epics_registry(store)["epics"]
                         if isinstance(e, dict) and e.get("slug") == slug), None)
        if existing is not None:
            return {**existing, "updated_at": now}
    source = local_epic if local_epic is not None else incoming
    return {"slug": slug, "name": source.get("name"), "status": source.get("status"),
            "created_at": source.get("created_at"), "updated_at": now}


def apply_epic_bundle(given: Path, store: Path, vb: bundle.ValidatedBundle, temp: Optional[Path]) -> dict[str, Any]:
    """Merge the bundle into the epic and swap it in under the exclusive gate, judged on the current store."""
    from .. import manifest as store_manifest
    from ..engine import hooks
    from ..engine.epic_merge import build_merged_epic
    from .bundle_import import _exclusive_gate, _hint, remove_leftovers

    epic = vb.manifest.epic
    features = [f.slug for f in epic.features]
    gate = _exclusive_gate(store)
    try:
        tree_swap.settle_pending(store)
        remove_leftovers(store, keep=temp)
        plan = classify_epic(store, vb)
        refuse_bundled_runs(plan["blocked_by_runs"])
        local_dir = epic_dir(store, epic.slug)
        local_epic = _read_object(local_dir / "epic.json") if plan["epic"]["action"] == "update" else None
        now = hooks.now_utc()
        entry = epics_entry(store, epic.slug, local_epic, vb.json_entry(bundle.EPIC_JSON_NAME), now)
        reports = []
        try:
            tree_swap.replace_tree(
                given, tree_swap.KIND_EPIC, f"planning/epics/{epic.slug}",
                lambda stage: reports.append(build_merged_epic(stage, local_dir, vb, now)),
                registry_entry=entry, precheck=lambda: check_bundled_feature_runs(store, epic.slug, features),
                store=store,
            )
        except tree_swap.CommittedError as exc:
            store_manifest.bump_manifest_best_effort(store)
            raise EpicCommittedError(exc.cause) from exc
        store_manifest.bump_manifest_best_effort(store)
    finally:
        gate.release()
    report = reports[-1]
    return {
        "statuses": {epic.slug: "created" if local_epic is None else "updated"},
        "files_touched": [str(given / "planning" / "epics" / epic.slug), str(given / "planning" / "epics.json")],
        "extra": {"extra": {
            "features": report.features,
            "quests": report.quests,
            "local_features_updated": report.local_features_updated,
            "back_refs_removed": report.back_refs_removed,
            "warnings": report.warnings,
            "hint": _hint(0, True),
        }},
    }
