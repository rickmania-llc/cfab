"""Read side of epic roadmaps: ``show roadmap``, ``list roadmaps`` and the roadmap fields of other views.

Read-only. Every document comes from ``roadmap_model``, the module the
roadmap write verbs use, so reads and writes share one validator.
"""

from __future__ import annotations

import glob
import json
import time
from datetime import datetime, timezone
from pathlib import Path
from typing import Any, Callable, Optional, TypeVar

from .. import envelope as env
from . import roadmap_model as rm
from .run_reader import _RUN_ID_RE
from .test_config import token_for_bytes

TERMINAL_RUN_STATUSES = frozenset({"completed", "failed", "cancelled"})
SETTLE_TRIES = 50
SETTLE_PAUSE = 0.002

T = TypeVar("T")


def _moved_aside(path: Path) -> bool:
    return any(path.parent.glob(f"{glob.escape(path.name)}.*.bak"))


def _settled(path: Path, read: Callable[[Path], T]) -> T:
    """Read *path*, waiting out a writer's swap of it; a file that is really gone still raises."""
    # A Transaction moves an existing target aside to a .bak sidecar before renaming the new file in,
    # so a lock-free read can find the path briefly absent.
    for attempt in range(SETTLE_TRIES):
        try:
            return read(path)
        except FileNotFoundError:
            if attempt == SETTLE_TRIES - 1 or not (_moved_aside(path) or path.exists()):
                raise
            time.sleep(SETTLE_PAUSE)
    raise AssertionError("unreachable")


def _present(path: Path) -> bool:
    for _attempt in range(SETTLE_TRIES):
        if path.is_file():
            return True
        if not _moved_aside(path):
            return path.is_file()
        time.sleep(SETTLE_PAUSE)
    return path.is_file()


def _read_json(path: Path) -> Any:
    try:
        return json.loads(_settled(path, lambda p: p.read_text(encoding="utf-8")))
    except (OSError, ValueError):
        return None


def _mtime_stamp(path: Path) -> str:
    return datetime.fromtimestamp(path.stat().st_mtime, tz=timezone.utc).strftime("%Y-%m-%dT%H:%M:%SZ")


def io_failure(verb: str, exc: OSError) -> None:
    """A read that still fails after settling answers IO_ERROR, so callers always get an envelope."""
    env.error(verb, env.EC_IO, f"{verb}: {exc}", {"path": str(exc.filename) if exc.filename else None},
              exit_code=env.EXIT_IO)


def log_failure(verb: str, epic: str, slug: str, reason: str) -> None:
    """A view that needs the log answers INTEGRITY_ERROR: read as empty, it would offer absorbed hand-offs again."""
    problem = f"was {rm.NEWER_SCHEMA_MESSAGE}" if reason == "newer_schema" else "cannot be read"
    env.error(verb, env.EC_INTEGRITY, f"log.json of roadmap '{slug}' {problem}",
              {"reason": reason, "epic": epic, "roadmap": slug})


class RoadmapReader:
    def __init__(self, cfab_dir: Path) -> None:
        self.cfab_dir = cfab_dir
        self.planning_dir = cfab_dir / "planning"
        self.runs_dir = cfab_dir / "factory" / "runs"

    def epic_dir(self, epic: str) -> Optional[Path]:
        if not rm.safe_epic(epic):
            return None
        path = self.planning_dir / "epics" / epic
        return path if (path / "epic.json").is_file() else None

    def epics(self) -> list[str]:
        """Registry epics that have an ``epic.json``, in registry order."""
        registry = _read_json(self.planning_dir / "epics.json")
        entries = registry.get("epics") if isinstance(registry, dict) else None
        slugs: list[str] = []
        for entry in entries if isinstance(entries, list) else []:
            slug = entry.get("slug") if isinstance(entry, dict) else None
            if isinstance(slug, str) and slug not in slugs and self.epic_dir(slug) is not None:
                slugs.append(slug)
        return slugs

    def slugs(self, epic: str) -> list[str]:
        epic_dir = self.epic_dir(epic)
        root = epic_dir / "roadmaps" if epic_dir else None
        if root is None or not root.is_dir():
            return []
        return sorted(
            child.name for child in root.iterdir()
            if rm.is_roadmap_slug(child.name) and _present(child / "roadmap.json")
        )

    def roadmap_dir(self, epic: str, slug: str) -> Path:
        return self.planning_dir / "epics" / epic / "roadmaps" / slug

    def load(self, epic: str, slug: str) -> dict[str, Any]:
        """The stored bytes, their token, the document and its problems."""
        # One read feeds both the token and the document, so the two always describe the same bytes.
        data = _settled(self.roadmap_dir(epic, slug) / "roadmap.json", Path.read_bytes)
        doc, problems = rm.validate_bytes(data, slug=slug)
        return {"bytes": data, "token": token_for_bytes(data), "doc": doc, "problems": problems}

    def documents(self, epic: str, slug: str, bodies: bool = False) -> list[dict[str, Any]]:
        docs_dir = self.roadmap_dir(epic, slug) / "docs"
        if not docs_dir.is_dir():
            return []
        # Scanning the names, then the sidecars, then the names again sees every document a writer is swapping.
        names = {p.name for p in docs_dir.glob("*.md")}
        names |= {p.name.split(".md.", 1)[0] + ".md" for p in docs_dir.glob("*.md.*.bak")}
        names |= {p.name for p in docs_dir.glob("*.md")}
        out: list[dict[str, Any]] = []
        for path in sorted((docs_dir / name for name in names), key=lambda p: p.stem):
            if not rm.is_doc_name(path.stem) or path.is_dir():
                continue
            try:
                entry = self.document(path)
            except FileNotFoundError:
                continue
            if not bodies:
                entry.pop("body")
            out.append(entry)
        return out

    def document(self, path: Path) -> dict[str, Any]:
        return _settled(path, self._document_once)

    @staticmethod
    def _document_once(path: Path) -> dict[str, Any]:
        raw = path.read_bytes()
        body = raw.decode("utf-8", errors="replace")
        return {"name": path.stem, "title": rm.doc_title(path.stem, body), "bytes": len(raw),
                "updated_at": _mtime_stamp(path), "body": body}

    def log_entries(self, epic: str, slug: str) -> tuple[list[dict[str, Any]], bool]:
        """The stored log entries in append order, and whether the log could be read."""
        entries, reason = self.read_log(epic, slug)
        return entries, reason is None

    def read_log(self, epic: str, slug: str) -> tuple[list[dict[str, Any]], Optional[str]]:
        """The stored log entries, and ``log_unreadable`` or ``newer_schema`` when they cannot be used."""
        path = self.roadmap_dir(epic, slug) / "log.json"
        if not (path.exists() or _present(path)):
            return [], None
        try:
            log = rm.parse_log(_settled(path, Path.read_bytes))
        except OSError:
            log = None
        if log is None:
            return [], "log_unreadable"
        if rm.is_newer_schema(log):
            return [], "newer_schema"
        return [e for e in log["entries"] if isinstance(e, dict)], None

    def log(self, epic: str, slug: str, limit: Optional[int] = None) -> tuple[Optional[dict[str, Any]], Optional[str]]:
        """``show roadmap-log``'s data, newest first, or None and the reason the log cannot be read."""
        entries, reason = self.read_log(epic, slug)
        if reason is not None:
            return None, reason
        newest = [{key: entry.get(key) for key in rm.LOG_ENTRY_KEYS} for entry in reversed(entries)]
        return {"total": len(entries), "entries": newest[:limit] if limit is not None else newest}, None

    def document_path(self, epic: str, slug: str, name: str) -> Optional[Path]:
        if not rm.is_doc_name(name):
            return None
        path = self.roadmap_dir(epic, slug) / "docs" / f"{name}.md"
        return path if _present(path) else None

    def features(self, epic: str, doc: dict[str, Any]) -> dict[str, Optional[dict[str, Any]]]:
        """Each linked feature's ``feature.json``, read once, or None when missing."""
        features: dict[str, Optional[dict[str, Any]]] = {}
        for slug in rm.linked_slugs(doc):
            data = _read_json(self.planning_dir / "epics" / epic / "features" / slug / "feature.json")
            features[slug] = data if isinstance(data, dict) else None
        return features

    def _active_runs(self, epic: str) -> dict[str, dict[str, Any]]:
        """The newest in-progress run of each feature of the epic, read from the raw run states."""
        # verbs.run imports the engine at module level; a lazy import keeps it out of every other view.
        from ..verbs.run import run_feature

        floor = datetime.min.replace(tzinfo=timezone.utc)
        runs: dict[str, tuple[datetime, dict[str, Any]]] = {}
        if not self.runs_dir.is_dir():
            return {}
        for run_dir in sorted(self.runs_dir.iterdir()):
            if not run_dir.is_dir() or not _RUN_ID_RE.fullmatch(run_dir.name):
                continue
            state = _read_json(run_dir / "run-state.json")
            if not isinstance(state, dict) or state.get("status") in TERMINAL_RUN_STATUSES:
                continue
            mapped = run_feature(state)
            if not mapped or mapped[0] != epic:
                continue
            started = rm.parsed_time(state.get("started_at")) or floor
            current = runs.get(mapped[1])
            if current is None or started > current[0]:
                runs[mapped[1]] = (started, {
                    "run_id": state.get("run_id") or run_dir.name,
                    "status": state.get("status"),
                    "phase": state.get("phase"),
                    "started_at": state.get("started_at"),
                })
        return {feature: run for feature, (_started, run) in runs.items()}

    def _view(self, epic: str, slug: str, loaded: dict[str, Any], with_runs: bool,
              features: Optional[dict[str, Optional[dict[str, Any]]]] = None) -> dict[str, Any]:
        doc = loaded["doc"]
        active = self._active_runs(epic) if with_runs else None
        features = self.features(epic, doc) if features is None else features
        items, issues = rm.derive_items(doc, features, active)
        entries, log_ok = self.log_entries(epic, slug)
        if not log_ok:
            issues.append({"item": None, "reason": "log_unreadable"})
        documents = self.documents(epic, slug)
        latest = entries[-1] if entries else None
        candidates = [doc.get("updated_at")] + ([latest.get("at")] if latest else [])
        candidates += [d["updated_at"] for d in documents]
        return {
            "doc": doc,
            "items": items,
            "issues": issues,
            "counts": rm.counts(items, doc, len(documents)),
            "latest_log": {key: latest.get(key) for key in ("seq", "at", "summary", "by")} if latest else None,
            "log_count": len(entries),
            "documents": documents,
            "last_activity_at": _latest_spelling(candidates),
        }

    def show(self, epic: str, slug: str, loaded: Optional[dict[str, Any]] = None, with_runs: bool = True,
             features: Optional[dict[str, Optional[dict[str, Any]]]] = None) -> dict[str, Any]:
        """``show roadmap``'s data for a roadmap that loads without problems."""
        loaded = loaded or self.load(epic, slug)
        view = self._view(epic, slug, loaded, with_runs, features)
        doc = view["doc"]
        return {
            "epic": epic,
            "slug": slug,
            "name": doc.get("name"),
            "summary": doc.get("summary"),
            "status": doc.get("status"),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
            "last_activity_at": view["last_activity_at"],
            "token": loaded["token"],
            "horizons": list(rm.HORIZONS),
            "columns": list(rm.COLUMNS),
            "lanes": [
                {"id": lane.get("id"), "name": lane.get("name"), "subtitle": lane.get("subtitle"), "index": index}
                for index, lane in enumerate(doc.get("lanes") or [])
            ],
            "items": view["items"],
            "asks": [rm.canonical_ask(entry) for entry in doc.get("asks") or []],
            "counts": view["counts"],
            "latest_log": view["latest_log"],
            "log_count": view["log_count"],
            "documents": view["documents"],
            "issues": view["issues"],
        }

    def planner_bundle(self, epic: str, slug: str, entries: list[dict[str, Any]],
                       loaded: Optional[dict[str, Any]] = None) -> dict[str, Any]:
        """``context roadmap --for planner``: the roadmap, recent log, documents and what changed since."""
        loaded = loaded or self.load(epic, slug)
        doc = loaded["doc"]
        features = self.features(epic, doc)
        roadmap = self.show(epic, slug, loaded, features=features)
        anchor = next((e for e in reversed(entries) if e.get("by") != "delete-feature"), None)
        since_at = anchor.get("at") if anchor else doc.get("created_at")
        return {
            "roadmap": roadmap,
            "log_recent": [{key: e.get(key) for key in rm.LOG_ENTRY_KEYS} for e in reversed(entries)][:5],
            "documents": self.documents(epic, slug, bodies=True),
            "since": {
                "at": since_at,
                "status_changes": _status_changes(anchor, roadmap["items"]),
                "runs": _runs_since(roadmap["items"], features, rm.parsed_time(since_at)),
                "handoffs": self._handoffs(epic, roadmap["items"], features, doc.get("created_at"), entries),
                "new_features": self._new_features(epic, roadmap["items"], rm.parsed_time(since_at)),
                "unblocked_stubs": [
                    e["id"] for e in roadmap["items"]
                    if e["stub_status"] == "waiting" and e["depends_on"] and not e["blocked_by"]
                ],
            },
        }

    def _handoffs(self, epic: str, items: list[dict[str, Any]], features: dict[str, Optional[dict[str, Any]]],
                  created_at: Any, entries: list[dict[str, Any]]) -> list[dict[str, Any]]:
        created = rm.parsed_time(created_at)
        absorbed = {
            (a.get("run_id"), a.get("signed_at"))
            for e in entries for a in e.get("absorbed") or [] if isinstance(a, dict)
        }
        found: list[tuple[datetime, dict[str, Any]]] = []
        for entry in items:
            feature = features.get(entry["feature"]) if entry["feature"] else None
            if not isinstance(feature, dict):
                continue
            rd_by_plan = {p.get("slug"): p.get("rd_slug") for p in feature.get("plans") or [] if isinstance(p, dict)}
            for run in feature.get("factory_runs") or []:
                sign_off = rm.latest_sign_off(run) if isinstance(run, dict) else None
                signed = rm.parsed_time(sign_off.get("signed_at")) if sign_off else None
                if signed is None or created is None or signed < created:
                    continue
                if (run.get("run_id"), sign_off.get("signed_at")) in absorbed:
                    continue
                body = self._handoff_body(epic, entry["feature"], run.get("run_id"))
                if body is not None and body.strip() == "(none)":
                    continue
                found.append((signed, {
                    "item": entry["id"],
                    "feature": entry["feature"],
                    "run_id": run.get("run_id"),
                    "plan_slug": run.get("plan_slug"),
                    "rd_slug": rd_by_plan.get(run.get("plan_slug")),
                    "signed_at": sign_off.get("signed_at"),
                    "outcome": sign_off.get("outcome"),
                    "body": body,
                    "missing": body is None,
                }))
        found.sort(key=lambda pair: pair[0])
        return [handoff for _signed, handoff in found]

    def _handoff_body(self, epic: str, feature: str, run_id: Any) -> Optional[str]:
        """The run's hand-off from the feature's mirror, else its run dir; the run id is checked before any join."""
        if not isinstance(run_id, str) or not _RUN_ID_RE.fullmatch(run_id):
            return None
        for path in (
            self.planning_dir / "epics" / epic / "features" / feature / "factory-runs" / run_id / "backlog-handoff.md",
            self.runs_dir / run_id / "backlog-handoff.md",
        ):
            try:
                return path.read_bytes().decode("utf-8", errors="replace")
            except OSError:
                continue
        return None

    def _new_features(self, epic: str, items: list[dict[str, Any]], since: Optional[datetime]) -> list[dict[str, Any]]:
        linked = {e["feature"] for e in items if e["feature"]}
        epic_data = _read_json(self.planning_dir / "epics" / epic / "epic.json")
        listed = epic_data.get("features") if isinstance(epic_data, dict) else None
        found: list[tuple[datetime, dict[str, Any]]] = []
        for entry in listed if isinstance(listed, list) else []:
            slug = entry.get("slug") if isinstance(entry, dict) else None
            if not rm.safe_epic(slug) or slug in linked:
                continue
            data = _read_json(self.planning_dir / "epics" / epic / "features" / slug / "feature.json")
            created = rm.parsed_time(data.get("created_at")) if isinstance(data, dict) else None
            if created is None or (since is not None and created <= since):
                continue
            found.append((created, {"slug": slug, "name": data.get("name"), "status": data.get("status"),
                                    "created_at": data.get("created_at")}))
        found.sort(key=lambda pair: pair[0])
        return [feature for _created, feature in found]

    def items_for_feature(self, epic: str, feature: str,
                          feature_data: dict[str, Any]) -> tuple[list[dict[str, Any]], list[dict[str, Any]]]:
        """The items of every roadmap of the epic that link *feature*, and the roadmaps that could not be read."""
        items: list[dict[str, Any]] = []
        issues: list[dict[str, Any]] = []
        if self.epic_dir(epic) is None:
            return items, issues
        for slug in self.slugs(epic):
            try:
                loaded = self.load(epic, slug)
                reasons = {p["reason"] for p in loaded["problems"]}
                if reasons:
                    reason = next((r for r in ("unreadable", "newer_schema") if r in reasons), "invalid")
                    issues.append({"roadmap": slug, "reason": reason})
                    continue
                items.extend(self._feature_items(slug, loaded["doc"], feature, feature_data))
            except Exception:  # noqa: BLE001 -- a roadmap never makes show feature fail
                issues.append({"roadmap": slug, "reason": "unreadable"})
        return items, issues

    @staticmethod
    def _feature_items(slug: str, doc: dict[str, Any], feature: str,
                       feature_data: dict[str, Any]) -> list[dict[str, Any]]:
        lane_names = {lane.get("id"): lane.get("name") for lane in doc.get("lanes") or []}
        out = []
        for entry in doc.get("items") or []:
            if entry.get("feature") != feature:
                continue
            status = rm.item_status(entry, feature_data)
            out.append({
                "roadmap": slug,
                "roadmap_name": doc.get("name"),
                "item": entry.get("id"),
                "title": entry.get("title"),
                "lane": entry.get("lane"),
                "lane_name": lane_names.get(entry.get("lane")),
                "horizon": entry.get("horizon"),
                "status": status,
                "column": "landed" if status == "landed" else entry.get("horizon"),
            })
        return out

    @staticmethod
    def integrity_message(slug: str, problems: list[dict[str, Any]]) -> str:
        if any(p.get("reason") == "newer_schema" for p in problems):
            return f"roadmap '{slug}' was {rm.NEWER_SCHEMA_MESSAGE}"
        return f"roadmap '{slug}' cannot be read: {len(problems)} problem(s)"

    def summary(self, epic: str, slug: str) -> dict[str, Any]:
        """``list roadmaps``' entry: a summary, or the problems of a roadmap ``show roadmap`` refuses."""
        loaded = self.load(epic, slug)
        if loaded["problems"]:
            return {"epic": epic, "slug": slug, "valid": False, "problems": loaded["problems"]}
        view = self._view(epic, slug, loaded, with_runs=False)
        doc = view["doc"]
        return {
            "epic": epic,
            "slug": slug,
            "name": doc.get("name"),
            "summary": doc.get("summary"),
            "status": doc.get("status"),
            "created_at": doc.get("created_at"),
            "updated_at": doc.get("updated_at"),
            "last_activity_at": view["last_activity_at"],
            "counts": view["counts"],
            "latest_log": view["latest_log"],
            "documents": len(view["documents"]),
            "valid": True,
        }


def _status_changes(anchor: Optional[dict[str, Any]], items: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """Items whose status or feature status differs from the anchor entry's snapshot; live items, then removed."""
    if anchor is None:
        return []
    snapshot = anchor.get("status_snapshot") if isinstance(anchor.get("status_snapshot"), dict) else {}

    def pair(value: Any) -> Optional[dict[str, Any]]:
        if not isinstance(value, dict):
            return None
        return {"status": value.get("status"), "feature_status": value.get("feature_status")}

    changes: list[dict[str, Any]] = []
    live_ids = set()
    for entry in items:
        live_ids.add(entry["id"])
        before = pair(snapshot.get(entry["id"]))
        now = {"status": entry["status"], "feature_status": entry["feature_status"]}
        if before != now:
            changes.append({"item": entry["id"], "from": before, "to": now})
    for item_id, value in snapshot.items():
        if item_id not in live_ids:
            changes.append({"item": item_id, "from": pair(value), "to": None})
    return changes


def _runs_since(items: list[dict[str, Any]], features: dict[str, Optional[dict[str, Any]]],
                since: Optional[datetime]) -> list[dict[str, Any]]:
    """Linked features' runs completed or signed off after *since*, by the later of the two times."""
    found: list[tuple[datetime, dict[str, Any]]] = []
    for entry in items:
        feature = features.get(entry["feature"]) if entry["feature"] else None
        if not isinstance(feature, dict):
            continue
        for run in feature.get("factory_runs") or []:
            if not isinstance(run, dict):
                continue
            sign_off = rm.latest_sign_off(run)
            times = [t for t in (rm.parsed_time(run.get("completed_at")),
                                 rm.parsed_time(sign_off.get("signed_at")) if sign_off else None) if t is not None]
            if not times or (since is not None and max(times) <= since):
                continue
            found.append((max(times), {
                "item": entry["id"],
                "feature": entry["feature"],
                "run_id": run.get("run_id"),
                "plan_slug": run.get("plan_slug"),
                "status": run.get("status"),
                "qc_status": run.get("qc_status"),
                "triage_status": run.get("triage_status"),
                "test_status": run.get("test_status"),
                "completed_at": run.get("completed_at"),
                "sign_off": {"outcome": sign_off.get("outcome"), "signed_at": sign_off.get("signed_at")} if sign_off else None,
            }))
    found.sort(key=lambda pair: pair[0])
    return [run for _when, run in found]


def _latest_spelling(values: list[Any]) -> Any:
    """The value with the latest parsed time, as it was spelled; the first value when none parse."""
    best = values[0] if values else None
    best_time = rm.parsed_time(best)
    for value in values[1:]:
        parsed = rm.parsed_time(value)
        if parsed is not None and (best_time is None or parsed > best_time):
            best, best_time = value, parsed
    return best
