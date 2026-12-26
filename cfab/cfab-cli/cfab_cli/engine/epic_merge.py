"""Build the merged epic directory an epic import swaps in, and report what it did.

Pure over paths and the validated bundle: it reads the live epic and writes
only below the stage directory it is given.
"""

from __future__ import annotations

import json
import shutil
from dataclasses import dataclass, field
from pathlib import Path
from typing import Any, Optional

from . import bundle
from .frd_cascade import normalize_frd_status_header, splice_authored_frd
from ..validation.errors import PreconditionError

FEATURES, QUESTS = "features", "quests"


@dataclass
class MergeReport:
    features: dict[str, str] = field(default_factory=dict)
    quests: dict[str, str] = field(default_factory=dict)
    local_features_updated: list[str] = field(default_factory=list)
    back_refs_removed: list[dict[str, str]] = field(default_factory=list)
    warnings: list[str] = field(default_factory=list)


def json_bytes(data: Any) -> bytes:
    """The store's JSON write format, as ``Transaction.write_json`` writes it."""
    return (json.dumps(data, indent=2, default=str) + "\n").encode("utf-8")


def read_object(path: Path) -> Optional[dict[str, Any]]:
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except (OSError, UnicodeDecodeError, ValueError):
        return None
    return data if isinstance(data, dict) else None


def _copy_local(stage: Path, local_dir: Path, features: set[str], quests: set[str]) -> None:
    # Bundled folders are skipped, not overlaid, so a file only the local copy had is gone after the swap;
    # copying (never hard-linking) keeps the later JSON writes into the stage away from the live tree.
    files, _skipped = bundle.walk_planning(local_dir)
    for rel in files:
        parts = rel.split("/")
        if len(parts) > 2 and ((parts[0] == FEATURES and parts[1] in features)
                               or (parts[0] == QUESTS and parts[1] in quests)):
            continue
        target = stage / rel
        target.parent.mkdir(parents=True, exist_ok=True)
        shutil.copy2(local_dir / rel, target, follow_symlinks=False)


def _upsert(entries: list[Any], incoming: dict[str, Any]) -> None:
    for index, entry in enumerate(entries):
        if isinstance(entry, dict) and entry.get("slug") == incoming.get("slug"):
            entries[index] = incoming
            return
    entries.append(incoming)


def _synced(entries: Any, statuses: dict[str, str]) -> list[Any]:
    synced = []
    for entry in entries if isinstance(entries, list) else []:
        if isinstance(entry, dict) and entry.get("slug") in statuses:
            entry = {**entry, "status": statuses[entry["slug"]]}
        synced.append(entry)
    return synced


def _merge_epic_json(local: Optional[dict[str, Any]], incoming: dict[str, Any], vb: bundle.ValidatedBundle,
                     now: str) -> dict[str, Any]:
    epic = vb.manifest.epic
    statuses = {"features": {f.slug: f.status for f in epic.features},
                "quests": {q.slug: q.status for q in epic.quests}}
    if local is None:
        merged = dict(incoming)
        for key in (FEATURES, QUESTS):
            merged[key] = _synced(incoming.get(key), statuses[key])
    else:
        merged = dict(local)
        for key in (FEATURES, QUESTS):
            entries = list(merged.get(key)) if isinstance(merged.get(key), list) else []
            for entry in _synced(incoming.get(key), statuses[key]):
                if isinstance(entry, dict):
                    _upsert(entries, entry)
            merged[key] = entries
        ours = merged.get("related_projects")
        ours = list(ours) if isinstance(ours, list) else []
        theirs = incoming.get("related_projects")
        added = [v for v in (theirs if isinstance(theirs, list) else []) if isinstance(v, str) and v not in ours]
        added = list(dict.fromkeys(added))
        if added:
            merged["related_projects"] = ours + added
    merged["updated_at"] = now
    return merged


def _write_if_changed(path: Path, before: dict[str, Any], after: dict[str, Any]) -> bool:
    # An unchanged file keeps its exact bytes, so it is never rewritten, even in the same format.
    if after == before:
        return False
    path.write_bytes(json_bytes(after))
    return True


def _string_list(value: Any) -> list[str]:
    return [v for v in value if isinstance(v, str)] if isinstance(value, list) else []


def _ref_slugs(feature: dict[str, Any]) -> list[str]:
    refs = feature.get("quest_refs")
    if not isinstance(refs, list):
        return []
    return [r["slug"] for r in refs if isinstance(r, dict) and isinstance(r.get("slug"), str)]


def _staged(stage: Path, kind: str) -> dict[str, dict[str, Any]]:
    folder, json_name = (FEATURES, "feature.json") if kind == FEATURES else (QUESTS, "quest.json")
    root = stage / folder
    found = {}
    for item in sorted(root.iterdir()) if root.is_dir() else []:
        data = read_object(item / json_name)
        if data is not None:
            found[item.name] = data
    return found


def _sync_imported_back_refs(stage: Path, local_dir: Path, quests: list[str], features: dict[str, Any]) -> None:
    # Only staged quest_refs decide membership: either store's list can name a feature that no longer refs the quest.
    for quest in quests:
        path = stage / QUESTS / quest / "quest.json"
        incoming = read_object(path)
        if incoming is None:
            continue
        local = read_object(local_dir / QUESTS / quest / "quest.json") or {}
        merged = _string_list(local.get("referenced_by_features"))
        merged += [s for s in _string_list(incoming.get("referenced_by_features")) if s not in merged]
        referencing = [s for s, data in features.items() if quest in _ref_slugs(data)]
        kept = [s for s in merged if s in referencing] + [s for s in referencing if s not in merged]
        if kept != incoming.get("referenced_by_features"):
            _write_if_changed(path, incoming, {**incoming, "referenced_by_features": kept})


def _drop_stale_back_refs(stage: Path, quests: list[str], bundled_features: list[str],
                          features: dict[str, Any], now: str, report: MergeReport) -> None:
    for quest, data in _staged(stage, QUESTS).items():
        if quest in quests:
            continue
        refs = data.get("referenced_by_features")
        if not isinstance(refs, list):
            continue
        dropped = [s for s in refs if s in bundled_features and quest not in _ref_slugs(features.get(s, {}))]
        if dropped:
            _write_if_changed(stage / QUESTS / quest / "quest.json", data,
                              {**data, "referenced_by_features": [s for s in refs if s not in dropped],
                               "updated_at": now})
            report.back_refs_removed.extend({"quest": quest, "feature": s} for s in dropped)


def _mirror_into_local_features(stage: Path, epic_slug: str, quest_statuses: dict[str, Any],
                                bundled_features: list[str], merged_epic: dict[str, Any], now: str,
                                report: MergeReport) -> None:
    for slug, feature in _staged(stage, FEATURES).items():
        refs = feature.get("quest_refs")
        if slug in bundled_features or not any(r in quest_statuses for r in _ref_slugs(feature)):
            continue
        new_refs, changed = [], False
        for ref in refs:
            if isinstance(ref, dict) and ref.get("slug") in quest_statuses:
                status = quest_statuses[ref["slug"]]
                updated = {**ref, "status": status}
                if status == "complete":
                    updated["grail_path"] = f"../quests/{ref['slug']}/grail.md"
                else:
                    updated.pop("grail_path", None)
                changed = changed or updated != ref
                ref = updated
            new_refs.append(ref)
        complete = sum(1 for r in new_refs if isinstance(r, dict) and r.get("status") == "complete")
        promoted = feature.get("status") == "defined" and complete == len(new_refs)
        if not changed and not promoted:
            continue
        status = "ready" if promoted else feature.get("status")
        feature_dir = stage / FEATURES / slug
        _write_if_changed(feature_dir / "feature.json", feature,
                          {**feature, "quest_refs": new_refs, "status": status, "updated_at": now})
        for entry in merged_epic.get(FEATURES) or []:
            if isinstance(entry, dict) and entry.get("slug") == slug:
                entry["quest_progress"] = f"{complete}/{len(new_refs)}"
                if promoted:
                    entry["status"] = status
        _rewrite_frd(feature_dir / "frd.md", slug, epic_slug, status, new_refs, report)
        report.local_features_updated.append(slug)


def _rewrite_frd(frd: Path, slug: str, epic_slug: str, status: Any, refs: list[Any], report: MergeReport) -> None:
    try:
        text = frd.read_text(encoding="utf-8")
    except OSError:
        report.warnings.append(f"Feature {slug} has no readable frd.md, so its Research Dependencies were not updated")
        return
    try:
        updated = splice_authored_frd(text, slug, epic_slug, str(status), refs)
    except PreconditionError:
        updated = normalize_frd_status_header(text, slug, epic_slug, str(status))
        report.warnings.append(f"Feature {slug}'s frd.md has no '## Research Dependencies' heading, "
                               "so only its Status header was updated")
    if updated != text:
        frd.write_text(updated, encoding="utf-8")


def _apply_back_refs(stage: Path, local_dir: Path, vb: bundle.ValidatedBundle, merged_epic: dict[str, Any],
                     now: str, report: MergeReport) -> None:
    epic = vb.manifest.epic
    quests = [q.slug for q in epic.quests]
    bundled_features = [f.slug for f in epic.features]
    features = _staged(stage, FEATURES)
    _sync_imported_back_refs(stage, local_dir, quests, features)
    _drop_stale_back_refs(stage, quests, bundled_features, features, now, report)
    imported = _staged(stage, QUESTS)
    statuses = {q: imported[q].get("status") for q in quests if q in imported}
    _mirror_into_local_features(stage, epic.slug, statuses, bundled_features, merged_epic, now, report)


def build_merged_epic(stage: Path, local_dir: Path, vb: bundle.ValidatedBundle, now: str) -> MergeReport:
    """Write into *stage* the local epic with every bundled feature and quest replaced wholesale."""
    epic = vb.manifest.epic
    features = [f.slug for f in epic.features]
    quests = [q.slug for q in epic.quests]
    local_exists = local_dir.is_dir() and not local_dir.is_symlink()
    report = MergeReport(
        features={s: "replaced" if (local_dir / FEATURES / s / "feature.json").is_file() else "added"
                  for s in features},
        quests={s: "replaced" if (local_dir / QUESTS / s / "quest.json").is_file() else "added" for s in quests},
    )
    local_epic = read_object(local_dir / "epic.json") if local_exists else None
    if local_exists:
        _copy_local(stage, local_dir, set(features), set(quests))
    vb.extract(bundle.EPIC_FEATURES_PREFIX, stage / FEATURES)
    vb.extract(bundle.EPIC_QUESTS_PREFIX, stage / QUESTS)
    if local_epic is None and bundle.EPIC_DESCRIPTION_NAME in vb.names:
        vb.extract(bundle.EPIC_DESCRIPTION_NAME, stage / "description.md")
    merged = _merge_epic_json(local_epic, vb.json_entry(bundle.EPIC_JSON_NAME), vb, now)
    _apply_back_refs(stage, local_dir, vb, merged, now, report)
    (stage / "epic.json").write_bytes(json_bytes(merged))
    return report
