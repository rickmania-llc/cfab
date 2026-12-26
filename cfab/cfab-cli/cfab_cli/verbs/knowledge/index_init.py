"""The index engine's commands on the ``index`` group: a whole initial index driven through the CLI."""

from __future__ import annotations

from pathlib import Path
from typing import Iterator, Optional

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine.hooks import now_utc
from ...engine.transaction import Transaction
from ...index_engine import repo, store
from ...index_engine.plan import Plan, build_plan, normalize_source_path
from ...validation.errors import ValidationError
from .index import index_group

ORIENTATION_MAX_CHARS = 8000


def _fail(verb: str, exc: Exception) -> None:
    error_mapping.emit_mapped_error(verb, store.map_db_error(exc))


def _cfab_dir(ctx: click.Context) -> Path:
    return ctx.obj.get("cfab_dir", CFAB_DIR)


def _read_body_bytes(body_file: str) -> bytes:
    if body_file == "-":
        return click.get_binary_stream("stdin").read()
    # Opened as given, not checked for a regular file, so a pipe or process substitution works.
    try:
        with open(body_file, "rb") as handle:
            return handle.read()
    except (FileNotFoundError, IsADirectoryError, NotADirectoryError) as exc:
        raise ValidationError(
            f"The body file '{body_file}' does not exist",
            details={"reason": "body_file_not_found", "body_file": body_file},
        ) from exc


def _decode(data: bytes, what: str) -> str:
    try:
        return data.decode("utf-8")
    except UnicodeDecodeError as exc:
        raise ValidationError(
            f"The {what} is not valid UTF-8 ({exc})", details={"reason": "invalid_body"}
        ) from exc


def _require_text(text: str, what: str) -> None:
    if not text.strip():
        raise ValidationError(f"The {what} is empty", details={"reason": "empty_body"})


def _machine_path_tokens(text: str, entry: dict) -> list[str]:
    """Absolute paths of this machine in *text*: under the project's directory or the home directory."""
    from ...engine.prose_paths import PathMap

    pairs = []
    try:
        pairs.append((entry.get("id"), str(store.resolve_project_dir(entry))))
    except ValidationError:
        pass
    return [token.text for token in PathMap.from_pairs(pairs, Path.home()).scan(text)]


def _refuse_machine_paths(text: str, entry: dict, what: str) -> None:
    tokens = _machine_path_tokens(text, entry)
    if tokens:
        raise ValidationError(
            f"The {what} holds a path of this machine; cite paths relative to the project root",
            details={"reason": "machine_path", "tokens": tokens},
        )


def _plan_at(project_dir: Path, commit: str, exclude: list[str]) -> Plan:
    return build_plan(repo.ls_tree(project_dir, commit), commit, exclude)


@index_group.command("orient")
@click.argument("project_id")
@click.option("--body-file", "body_file", default="-", help="Orientation text, or '-' for stdin (default).")
@click.pass_context
def index_orient(ctx: click.Context, project_id: str, body_file: str) -> None:
    """Store the orientation for a project's run, and start the run on the first call."""
    verb = "index orient"
    cfab_dir = _cfab_dir(ctx)
    try:
        text = _decode(_read_body_bytes(body_file), "orientation")
        entry = store.require_entry(cfab_dir, project_id)
        _require_text(text, "orientation")
        if len(text) > ORIENTATION_MAX_CHARS:
            raise ValidationError(
                f"The orientation is {len(text)} characters; at most {ORIENTATION_MAX_CHARS} are allowed",
                details={"reason": "orientation_too_long", "length": len(text), "limit": ORIENTATION_MAX_CHARS},
            )
        _refuse_machine_paths(text, entry, "orientation")

        state_file = store.run_state_path(cfab_dir, project_id)
        touched = [str(state_file)]
        copied_from: Optional[str] = None
        directories_total: Optional[int] = None
        with store.locked_project(cfab_dir, project_id) as entry:
            status = entry.get("status")
            if status == "complete":
                raise store.refuse(
                    "already_complete",
                    f"Project '{project_id}' is already indexed. Use `cfab index reset {project_id} --confirm` "
                    "for a full re-index.",
                    project_id=project_id,
                )
            state = store.read_run_state(cfab_dir, project_id)
            if state is not None:
                store.check_exclude_list(entry, state)
                state["orientation"] = text
                state["orientation_set_at"] = now_utc()
                store.write_run_state(cfab_dir, project_id, state)
                created = False
                try:
                    config = store.effective_config(entry, None)
                    project_dir = store.resolve_project_dir(entry)
                    directories_total = len(_plan_at(project_dir, state["baseline_commit"], config.exclude))
                except ValidationError:
                    directories_total = None
            else:
                project_dir = store.resolve_project_dir(entry)
                head = repo.head_commit(project_dir)
                if head is None:
                    raise store.refuse(
                        "no_commit",
                        f"The repository of '{project_id}' has no commit yet; commit something first.",
                        project_id=project_id,
                    )
                if store.has_stored_list(entry):
                    exclude = list(entry["index_config"]["exclude"])
                else:
                    exclude, copied_from = store.machine_list_for_copy()
                plan = _plan_at(project_dir, head, exclude)
                if len(plan) == 0:
                    raise store.refuse(
                        "nothing_to_index",
                        f"Nothing to index in '{project_id}': no tracked file survives its exclusion list.",
                        project_id=project_id,
                    )
                if store.nodes_on_disk(cfab_dir, project_id):
                    raise store.refuse(
                        "nodes_without_run_state",
                        f"Project '{project_id}' has code-map nodes but no run state. "
                        f"Run `cfab index reset {project_id} --confirm` first.",
                        project_id=project_id,
                    )
                state = store.new_run_state(head, text)
                if copied_from is not None:
                    def _give_list(e: dict) -> None:
                        config = e.get("index_config") if isinstance(e.get("index_config"), dict) else {}
                        e["index_config"] = {**config, "exclude": list(exclude)}

                    store.change_entry(
                        cfab_dir, project_id, _give_list,
                        also=lambda txn: store.write_run_state(cfab_dir, project_id, state, txn),
                    )
                    touched.append(str(store.registry_path(cfab_dir)))
                else:
                    store.write_run_state(cfab_dir, project_id, state)
                created = True
                directories_total = len(plan)
    except Exception as exc:
        _fail(verb, exc)

    env.success(
        verb,
        statuses={project_id: status},
        files_touched=touched,
        extra={
            "created": created,
            "baseline_commit": state["baseline_commit"],
            "directories_total": directories_total,
            "exclude_copied_from": copied_from,
        },
    )


def _refuse_for_view(result) -> None:
    """The refusals ``index next`` makes once registration and a complete status are settled."""
    if result.exclude_missing:
        store.check_exclude_list(result.entry, result.run_state)
    if result.unresolved is not None:
        raise result.unresolved
    if result.plan_error is not None:
        raise result.plan_error


@index_group.command("next")
@click.argument("project_id")
@click.option("--batch", type=click.IntRange(min=1), default=4, show_default=True,
              help="At most this many ready units.")
@click.option("--unit", "unit_id", default=None, help="Return this one unit in full.")
@click.option("--summary", is_flag=True, default=False, help="Leave out file names, child nodes and orientation.")
@click.pass_context
def index_next(ctx: click.Context, project_id: str, batch: int, unit_id: Optional[str], summary: bool) -> None:
    """Read view: the next ready units of a project's run, or the state it is in."""
    from ...index_engine import progress

    verb = "index next"
    cfab_dir = _cfab_dir(ctx)
    try:
        result = progress.survey(cfab_dir, project_id)
        if result.status != "complete":
            _refuse_for_view(result)
        config = result.config
        data: dict = {
            "project_id": project_id,
            "status": result.status,
            "state": None,
            "orientation_stored": bool((result.run_state or {}).get("orientation")),
            "plan": None,
            "repository": None,
            "directories": None,
            "limits": {"max_dirs": config.max_dirs, "max_files": config.max_files},
            "units_ready": 0,
            "units": [],
        }
        if result.status != "complete":
            data["plan"] = {
                "commit": result.plan_commit,
                "source": result.plan_source,
                "exclude_source": config.exclude_source,
            }
            data["repository"] = {"head": result.head, "on_baseline": result.on_baseline}
            data["directories"] = progress.directory_totals(result)
        data["state"] = result.state
        if result.state == "needs_reset":
            data["reason"] = "nodes_without_run_state"
        ready = result.ready()
        if unit_id is not None:
            unit = progress.find_unit(result, unit_id)
            if unit is None:
                raise ValidationError(
                    f"'{unit_id}' is not a unit of the current plan of '{project_id}'",
                    details={"reason": "unknown_unit", "unit": unit_id},
                )
            waiting = progress.unit_waiting_on(result, unit)
            if waiting:
                raise store.refuse(
                    "unit_not_ready",
                    f"Unit '{unit_id}' waits on directories outside it that have no node yet",
                    unit=unit_id,
                    waiting_on=waiting,
                )
            data["units"] = [progress.unit_payload(result, unit, summary)]
        elif result.state == "units":
            data["units"] = [progress.unit_payload(result, u, summary) for u in ready[:batch]]
        data["units_ready"] = len(ready) if result.state == "units" else 0
    except Exception as exc:
        _fail(verb, exc)
    env.data(verb, data)


@index_group.command("progress")
@click.argument("project_id")
@click.pass_context
def index_progress(ctx: click.Context, project_id: str) -> None:
    """Read view: the size of the job, what remains, what was excluded and whether the index is whole."""
    from ...index_engine import progress

    verb = "index progress"
    cfab_dir = _cfab_dir(ctx)
    try:
        result = progress.survey(cfab_dir, project_id, with_git_when_complete=True)
        data = progress.progress_report(cfab_dir, result)
    except Exception as exc:
        _fail(verb, exc)
    env.data(verb, data)


def _new_exclude_list(
    entry: dict,
    set_patterns: list[str],
    clear: bool,
    from_machine: bool,
    remove: list[str],
    add: list[str],
) -> list[str]:
    """Starting point, then every removal, then every addition at the end."""
    if set_patterns:
        result = list(set_patterns)
    elif clear:
        result = []
    elif from_machine or not store.has_stored_list(entry):
        result, _ = store.machine_list_for_copy()
    else:
        result = list(entry["index_config"]["exclude"])
    for pattern in remove:
        if pattern not in result:
            raise ValidationError(
                f"'{pattern}' is not in the exclusion list",
                details={"reason": "pattern_not_in_list", "pattern": pattern},
            )
        result.remove(pattern)
    for pattern in add:
        if pattern in result:
            raise ValidationError(
                f"'{pattern}' is already in the exclusion list",
                details={"reason": "pattern_in_list", "pattern": pattern},
            )
        result.append(pattern)
    return result


@index_group.command("configure")
@click.argument("project_id")
@click.option("--add-exclude", "add", multiple=True, help="Add a pattern at the end of the project's list.")
@click.option("--remove-exclude", "remove", multiple=True, help="Take a pattern out of the project's list.")
@click.option("--set-exclude", "set_patterns", multiple=True, help="Replace the list with exactly these patterns.")
@click.option("--clear-excludes", "clear", is_flag=True, default=False, help="Start from an empty list.")
@click.option("--excludes-from-machine", "from_machine", is_flag=True, default=False,
              help="Start from this machine's exclusion list as it is now.")
@click.option("--max-dirs", type=click.IntRange(min=1), default=None, help="Most directories in one unit.")
@click.option("--max-files", type=click.IntRange(min=1), default=None, help="Most files in one unit.")
@click.pass_context
def index_configure(
    ctx: click.Context,
    project_id: str,
    add: tuple[str, ...],
    remove: tuple[str, ...],
    set_patterns: tuple[str, ...],
    clear: bool,
    from_machine: bool,
    max_dirs: Optional[int],
    max_files: Optional[int],
) -> None:
    """Set a project's exclusion list (only before its run starts) and its unit limits."""
    from ...index_engine.exclusions import normalize_patterns

    verb = "index configure"
    cfab_dir = _cfab_dir(ctx)
    try:
        if sum(bool(x) for x in (set_patterns, clear, from_machine)) > 1:
            raise ValidationError(
                "Give at most one of --set-exclude, --clear-excludes and --excludes-from-machine",
                details={"reason": "conflicting_options"},
            )
        add_list = normalize_patterns(add)
        remove_list = normalize_patterns(remove)
        set_list = normalize_patterns(set_patterns)
        both = sorted(set(add_list) & set(remove_list))
        if both:
            raise ValidationError(
                f"A pattern cannot be both added and removed: {', '.join(both)}",
                details={"reason": "conflicting_options", "patterns": both},
            )
        changes_list = bool(add_list or remove_list or set_list or clear or from_machine)
        if not changes_list and max_dirs is None and max_files is None:
            raise ValidationError(
                "Nothing to configure: give a list option, --max-dirs or --max-files",
                details={"reason": "no_option"},
            )

        with store.locked_project(cfab_dir, project_id) as entry:
            new_list: Optional[list[str]] = None
            if changes_list:
                started = (
                    entry.get("status") != "pending"
                    or store.run_state_exists(cfab_dir, project_id)
                    or store.nodes_on_disk(cfab_dir, project_id)
                )
                if started:
                    raise store.refuse(
                        "run_started",
                        f"The exclusion list of '{project_id}' can change only before its run starts. "
                        f"Run `cfab index reset {project_id} --confirm` first.",
                        project_id=project_id,
                    )
                new_list = _new_exclude_list(entry, set_list, clear, from_machine, remove_list, add_list)

            def _mutate(e: dict) -> None:
                config = dict(e["index_config"]) if isinstance(e.get("index_config"), dict) else {}
                if new_list is not None:
                    config["exclude"] = new_list
                if max_dirs is not None:
                    config["unit_max_dirs"] = max_dirs
                if max_files is not None:
                    config["unit_max_files"] = max_files
                e["index_config"] = config

            updated = store.change_entry(cfab_dir, project_id, _mutate)
    except Exception as exc:
        _fail(verb, exc)

    effective = store.effective_config(updated, None)
    env.success(
        verb,
        statuses={project_id: updated.get("status")},
        files_touched=[str(store.registry_path(cfab_dir))],
        extra={
            "config": {
                "exclude": list(updated["index_config"]["exclude"]) if store.has_stored_list(updated) else None,
                "unit_max_dirs": effective.max_dirs,
                "unit_max_files": effective.max_files,
            }
        },
    )


def _derive(cfab_dir: Path, paths: list[Path], op: str = "upsert") -> None:
    """Journal marker, derive from disk, clear: search is in line when the verb returns."""
    from ...search import journal, write_through

    marker = journal.write_marker(cfab_dir, written_paths=[(p, op) for p in paths])
    write_through.derive_from_disk(cfab_dir, written_paths=paths)
    if marker is not None:
        journal.clear(marker)


def _require_run_state(cfab_dir: Path, entry: dict, verb_hint: str) -> dict:
    project_id = entry.get("id")
    state = store.read_run_state(cfab_dir, project_id)
    if state is None:
        if store.nodes_on_disk(cfab_dir, project_id):
            raise store.refuse(
                "nodes_without_run_state",
                f"Project '{project_id}' has code-map nodes but no run state. "
                f"Run `cfab index reset {project_id} --confirm`, then `cfab index orient {project_id}`.",
                project_id=project_id,
            )
        raise store.refuse(
            "no_run_state",
            f"Project '{project_id}' has no run in progress. Store the orientation first with "
            f"`cfab index orient {project_id}`, then {verb_hint}.",
            project_id=project_id,
        )
    store.check_exclude_list(entry, state)
    return state


def _baseline_checks(entry: dict, state: dict) -> tuple[Path, str, Plan]:
    """Resolve the project, confirm the baseline exists and plan at it."""
    from ...index_engine.progress import _baseline_unavailable

    project_id = entry.get("id")
    project_dir = store.resolve_project_dir(entry)
    baseline = state.get("baseline_commit")
    if not baseline or not repo.commit_exists(project_dir, baseline):
        raise _baseline_unavailable(project_id, baseline)
    return project_dir, baseline, _plan_at(project_dir, baseline, list(entry["index_config"]["exclude"]))


def _require_on_baseline(project_dir: Path, project_id: str, baseline: str) -> None:
    head = repo.head_commit(project_dir)
    if head is None or not repo.is_ancestor(project_dir, baseline, head):
        raise store.refuse(
            "repository_off_baseline",
            f"The repository of '{project_id}' is not on the line of the run's baseline {baseline}. "
            "Check out a commit that descends from it, or reset the project.",
            project_id=project_id,
            baseline_commit=baseline,
            head=head,
        )


@index_group.command("write-node")
@click.argument("project_id")
@click.argument("source_path")
@click.option("--body-file", "body_file", default="-", help="The node's markdown, or '-' for stdin (default).")
@click.pass_context
def index_write_node(ctx: click.Context, project_id: str, source_path: str, body_file: str) -> None:
    """Write one directory's node during a run; every child directory must have its node first."""
    from ...index_engine.plan import node_path, why_not_in_plan
    from ...index_engine.progress import plan_totals

    verb = "index write-node"
    cfab_dir = _cfab_dir(ctx)
    try:
        body = _read_body_bytes(body_file)
        text = _decode(body, "node body")
        _require_text(text, "node body")
        directory = normalize_source_path(source_path)
        _refuse_machine_paths(text, store.require_entry(cfab_dir, project_id), "node body")
        node = store.project_dir(cfab_dir, project_id) / node_path(directory)
        touched = [str(node)]

        with store.locked_project(cfab_dir, project_id) as entry:
            status = entry.get("status")
            if status == "complete":
                raise store.refuse(
                    "already_complete",
                    f"Project '{project_id}' is already indexed. Maintain it with `cfab index update-codemap` "
                    f"or `cfab index refine-codemap`, or run `cfab index reset {project_id} --confirm` "
                    "for a full re-index.",
                    project_id=project_id,
                )
            state = _require_run_state(cfab_dir, entry, "write the nodes")
            project_dir, baseline, plan = _baseline_checks(entry, state)
            why = why_not_in_plan(plan, directory)
            if why is not None:
                raise store.refuse(
                    "not_indexable",
                    f"'{directory}' is not a directory of the plan of '{project_id}' ({why['cause']}).",
                    source_path=directory,
                    **why,
                )
            _require_on_baseline(project_dir, project_id, baseline)
            documented = set(store.nodes_on_disk(cfab_dir, project_id))
            missing = [c for c in plan.directories[directory].children if c not in documented]
            if missing:
                raise store.refuse(
                    "children_undocumented",
                    f"Write the nodes of the child directories of '{directory}' first.",
                    source_path=directory,
                    missing_children=missing,
                )

            if status in ("pending", "failed"):
                store.change_entry(
                    cfab_dir, project_id, lambda e: e.update(status="in_progress"),
                    also=lambda txn: txn.write_bytes(node, body),
                )
                touched.append(str(store.registry_path(cfab_dir)))
            else:
                with Transaction(cfab_dir) as txn:
                    txn.write_bytes(node, body)
            _derive(cfab_dir, [node])
            totals = plan_totals(plan, store.documented_set(cfab_dir, project_id, plan))
    except Exception as exc:
        _fail(verb, exc)

    env.success(
        verb,
        statuses={project_id: "in_progress"},
        files_touched=touched,
        extra={"source_path": directory, "directories": totals},
    )


DESCRIPTION_MAX_CHARS = 500
COMPONENT_KEYS = ("name", "type", "technology", "description")


def _invalid(message: str, **details) -> ValidationError:
    return ValidationError(message, details={"reason": "invalid_input", **details})


def _read_documents(overview_file: Optional[str], tech_stack_file: Optional[str]) -> tuple[Optional[str], Optional[str]]:
    if overview_file == "-" and tech_stack_file == "-":
        raise _invalid("At most one of --overview-file and --tech-stack-file may be '-'")
    texts = []
    for option, value in (("overview", overview_file), ("tech-stack", tech_stack_file)):
        if value is None:
            texts.append(None)
            continue
        text = _decode(_read_body_bytes(value), f"{option} document")
        _require_text(text, f"{option} document")
        texts.append(text)
    return texts[0], texts[1]


def _parse_description(description: Optional[str]) -> Optional[str]:
    if description is None:
        return None
    if not description.strip():
        raise _invalid("--description is empty", field="description")
    if "\n" in description or "\r" in description:
        raise _invalid("--description must be one line", field="description")
    if len(description) > DESCRIPTION_MAX_CHARS:
        raise _invalid(f"--description is longer than {DESCRIPTION_MAX_CHARS} characters", field="description")
    return description


def _parse_components(components_json: Optional[str]) -> Optional[list]:
    import json

    if components_json is None:
        return None
    try:
        components = json.loads(components_json)
    except ValueError as exc:
        raise _invalid(f"--components-json is not valid JSON ({exc})", field="components_json") from exc
    if not isinstance(components, list):
        raise _invalid("--components-json must be a JSON array", field="components_json")
    for index, component in enumerate(components):
        if not isinstance(component, dict) or not all(isinstance(component.get(k), str) for k in COMPONENT_KEYS):
            raise _invalid(
                f"Component {index} needs the string keys {', '.join(COMPONENT_KEYS)}", field="components_json"
            )
        if not component["name"].strip():
            raise _invalid(f"Component {index} has an empty name", field="components_json")
    return components


def _strings_in(value) -> Iterator[str]:
    """Every string in a JSON value, keys included, at any depth."""
    if isinstance(value, str):
        yield value
    elif isinstance(value, dict):
        for key, item in value.items():
            yield str(key)
            yield from _strings_in(item)
    elif isinstance(value, list):
        for item in value:
            yield from _strings_in(item)


def _load_index_json(cfab_dir: Path, project_id: str) -> Optional[dict]:
    """index.json as an object, None when absent; anything else is refused before a write."""
    import json

    path = store.index_json_path(cfab_dir, project_id)
    if not path.is_file():
        return None
    try:
        data = json.loads(path.read_text(encoding="utf-8"))
    except ValueError as exc:
        data, problem = None, f"does not parse ({exc})"
    else:
        problem = None if isinstance(data, dict) else "is not a JSON object"
    if problem is not None:
        raise store.refuse(
            "index_json_unreadable",
            f"The index.json of '{project_id}' {problem}. Repair or remove it, then run the command again.",
            project_id=project_id,
        )
    return data


def _missing_options(**values) -> list[str]:
    return [f"--{name.replace('_', '-')}" for name, value in values.items() if value is None]


def _build_index_json(existing: Optional[dict], entry: dict, description: str, components: list,
                      branch: str, now: str, node_paths: list[str]) -> dict:
    data = dict(existing) if existing is not None else {"systems": []}
    data.pop("path", None)
    own = {"overview.md", "tech-stack.md"}
    kept = [f for f in store.listed_files(data) if isinstance(f, str) and f not in own and not f.startswith("code-map/")]
    data.update({
        "id": entry.get("id"),
        "name": entry.get("display_name") or entry.get("id"),
        "description": description,
        "branch": branch,
        "indexed_at": now,
        "entry_point": "code-map/index.md",
        "overview": "overview.md",
        "tech_stack": "tech-stack.md",
        "components": components,
        "files": ["overview.md", "tech-stack.md"] + sorted(node_paths) + kept,
        "updated_at": now,
    })
    return data


@index_group.command("finalize")
@click.argument("project_id")
@click.option("--overview-file", default=None, help="The project overview, or '-' for stdin.")
@click.option("--tech-stack-file", default=None, help="The tech-stack document, or '-' for stdin.")
@click.option("--description", default=None, help="One line, at most 500 characters.")
@click.option("--components-json", default=None, help="JSON array of {name, type, technology, description}.")
@click.pass_context
def index_finalize(
    ctx: click.Context,
    project_id: str,
    overview_file: Optional[str],
    tech_stack_file: Optional[str],
    description: Optional[str],
    components_json: Optional[str],
) -> None:
    """Complete a run once every plan directory has its node: documents, index.json, then the registry."""
    from ...index_engine.plan import node_path

    verb = "index finalize"
    cfab_dir = _cfab_dir(ctx)
    knowledge = store.project_dir(cfab_dir, project_id)
    try:
        overview, tech_stack = _read_documents(overview_file, tech_stack_file)
        description = _parse_description(description)
        components = _parse_components(components_json)
        entry = store.require_entry(cfab_dir, project_id)
        for text in [description or ""] + list(_strings_in(components or [])):
            _refuse_machine_paths(text, entry, "description or component list")
        for text, what in ((overview, "overview document"), (tech_stack, "tech-stack document")):
            if text is not None:
                _refuse_machine_paths(text, entry, what)

        with store.locked_project(cfab_dir, project_id) as entry:
            if entry.get("status") == "complete":
                if store.remove_run_state(cfab_dir, project_id):
                    env.success(
                        verb,
                        statuses={project_id: "complete"},
                        files_touched=[str(store.run_state_path(cfab_dir, project_id))],
                        extra={"cleaned_run_state": True},
                    )
                raise store.refuse(
                    "already_complete",
                    f"Project '{project_id}' is already indexed. Run `cfab index reset {project_id} --confirm` "
                    "for a full re-index.",
                    project_id=project_id,
                )
            missing = _missing_options(
                overview_file=overview, tech_stack_file=tech_stack,
                description=description, components_json=components,
            )
            if missing:
                raise ValidationError(
                    f"index finalize needs {', '.join(missing)}",
                    details={"reason": "missing_option", "missing": missing},
                )
            state = store.read_run_state(cfab_dir, project_id)
            if state is None:
                raise store.refuse(
                    "no_run_state",
                    f"Project '{project_id}' has no run in progress; start one with `cfab index orient {project_id}`.",
                    project_id=project_id,
                )
            store.check_exclude_list(entry, state)
            project_dir, baseline, plan = _baseline_checks(entry, state)
            documented = store.documented_set(cfab_dir, project_id, plan)
            undocumented = [d for d in plan.directories if d not in documented]
            if undocumented:
                raise store.refuse(
                    "undocumented_directories",
                    f"{len(undocumented)} plan directories of '{project_id}' have no node yet.",
                    count=len(undocumented),
                    paths=undocumented[:20],
                )
            _require_on_baseline(project_dir, project_id, baseline)

            branch = repo.branch_name(project_dir)
            now = now_utc()
            index_file = knowledge / "index.json"
            existing = _load_index_json(cfab_dir, project_id)
            nodes = [node_path(d) for d in store.nodes_on_disk(cfab_dir, project_id)]
            index_data = _build_index_json(existing, entry, description, components, branch, now, nodes)
            overview_path, tech_path = knowledge / "overview.md", knowledge / "tech-stack.md"
            with Transaction(cfab_dir) as txn:
                txn.write_markdown(overview_path, overview)
                txn.write_markdown(tech_path, tech_stack)
                txn.write_json(index_file, index_data)
            _derive(cfab_dir, [overview_path, tech_path])
            store.change_entry(
                cfab_dir, project_id,
                lambda e: e.update(status="complete", indexed_at=now, branch=branch, git_commit=baseline),
            )
            store.remove_run_state(cfab_dir, project_id)
    except Exception as exc:
        _fail(verb, exc)

    env.success(
        verb,
        statuses={project_id: "complete"},
        files_touched=[
            str(overview_path), str(tech_path), str(index_file),
            str(store.registry_path(cfab_dir)), str(store.run_state_path(cfab_dir, project_id)),
        ],
        extra={
            "git_commit": baseline,
            "branch": branch,
            "indexed_at": now,
            "nodes": len(nodes),
            "index_json_created": existing is None,
            "systems_preserved": existing is not None,
        },
    )


def _remove_nodes(cfab_dir: Path, project_id: str) -> list[Path]:
    """Every node file: one delete marker for all, unlink, derive, clear."""
    from ...search import journal, write_through

    root = store.code_map_dir(cfab_dir, project_id)
    nodes = sorted(p for p in root.rglob("index.md") if p.is_file()) if root.is_dir() else []
    if not nodes:
        return []
    marker = journal.write_marker(cfab_dir, deleted_paths=nodes)
    for node in nodes:
        node.unlink(missing_ok=True)
    write_through.derive_from_disk(cfab_dir, deleted_paths=nodes)
    if marker is not None:
        journal.clear(marker)
    return nodes


def _remove_legacy_markers(cfab_dir: Path, project_id: str) -> int:
    root = store.code_map_dir(cfab_dir, project_id)
    if not root.is_dir():
        return 0
    markers = [p for p in root.rglob("metaIndex.json") if p.is_file()]
    for marker in markers:
        marker.unlink()
    for directory in sorted((p for p in root.rglob("*") if p.is_dir()), key=lambda p: -len(p.parts)):
        try:
            directory.rmdir()
        except OSError:
            pass
    return len(markers)


@index_group.command("reset")
@click.argument("project_id")
@click.option("--confirm", is_flag=True, default=False, help="Required: removes every node of the project.")
@click.pass_context
def index_reset(ctx: click.Context, project_id: str, confirm: bool) -> None:
    """Return a project to pending for a full re-index; systems and their documents are kept."""
    verb = "index reset"
    cfab_dir = _cfab_dir(ctx)
    knowledge = store.project_dir(cfab_dir, project_id)
    try:
        store.require_entry(cfab_dir, project_id)
        if not confirm:
            raise store.refuse(
                "confirmation_required",
                f"index reset removes every node of '{project_id}'. Run it again with --confirm.",
                project_id=project_id,
                nodes=len(store.nodes_on_disk(cfab_dir, project_id)),
                run_state_present=store.run_state_exists(cfab_dir, project_id),
            )
        touched = [str(store.registry_path(cfab_dir))]
        with store.locked_project(cfab_dir, project_id):
            index_data = _load_index_json(cfab_dir, project_id)
            store.change_entry(
                cfab_dir, project_id, lambda e: e.update(status="pending", indexed_at=None, git_commit=None)
            )
            removed = _remove_nodes(cfab_dir, project_id)
            touched += [str(p) for p in removed]
            markers = _remove_legacy_markers(cfab_dir, project_id)
            run_state_removed = store.remove_run_state(cfab_dir, project_id)
            if run_state_removed:
                touched.append(str(store.run_state_path(cfab_dir, project_id)))
            index_file = knowledge / "index.json"
            if index_data is not None:
                index_data["files"] = [f for f in store.listed_files(index_data) if not str(f).startswith("code-map/")]
                index_data["updated_at"] = now_utc()
                with Transaction(cfab_dir) as txn:
                    txn.write_json(index_file, index_data)
                touched.append(str(index_file))
    except Exception as exc:
        _fail(verb, exc)

    env.success(
        verb,
        statuses={project_id: "pending"},
        files_touched=touched,
        extra={
            "nodes_removed": len(removed),
            "markers_removed": markers,
            "run_state_removed": run_state_removed,
        },
    )


@index_group.command("fail")
@click.argument("project_id")
@click.pass_context
def index_fail(ctx: click.Context, project_id: str) -> None:
    """Mark a run as given up; nodes and the run state are kept so it can be taken up again."""
    verb = "index fail"
    cfab_dir = _cfab_dir(ctx)
    try:
        with store.locked_project(cfab_dir, project_id) as entry:
            if entry.get("status") == "complete":
                raise store.refuse(
                    "already_complete",
                    f"Project '{project_id}' is already indexed; there is no run to fail.",
                    project_id=project_id,
                )
            store.change_entry(cfab_dir, project_id, lambda e: e.update(status="failed"))
    except Exception as exc:
        _fail(verb, exc)

    env.success(verb, statuses={project_id: "failed"}, files_touched=[str(store.registry_path(cfab_dir))])
