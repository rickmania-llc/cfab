"""Backlog commands for lists of other people: compare a list and settle what came of it."""

from __future__ import annotations

from pathlib import Path

import click

from ... import envelope as env
from ... import error_mapping
from ...config import CFAB_DIR
from ...engine import backlog as bl
from ...engine import backlog_accept as ba
from ...engine import backlog_answer as banswer
from ...engine import backlog_fill_proposal as bf
from ...engine import backlog_list_reader as reader
from ...engine import backlog_proposal as bp
from ...engine import backlog_verdicts as bv
from ...validation.errors import ValidationError
from ..session_guard import session_id
from . import backlog_group
from .items import read_json_source
from .markdown import _atomic_write_text, _check_out_path


def _read_bytes(path_arg: str) -> bytes:
    """Read one byte more than a list may have, so that the limit can be told without the rest."""
    try:
        if path_arg == "-":
            return click.get_binary_stream("stdin").read(reader.MAX_BYTES + 1)
        with open(path_arg, "rb") as fh:
            return fh.read(reader.MAX_BYTES + 1)
    except OSError as exc:
        raise ValidationError(
            f"Could not read file '{path_arg}': {exc.strerror}", details={"reason": "bad_input", "path": path_arg}
        ) from exc


@backlog_group.command("compare")
@click.argument("project_id")
@click.option("--from", "sender", required=True, help="Who the list is from.")
@click.option("--name", "name", default=None, help="Name of the list's file, only shown.")
@click.option("--list-file", "list_file", required=True, help="The list (or '-'): Markdown of CFAB or any text.")
@click.option("--as-free", "as_free", is_flag=True, default=False, help="Read a list of CFAB as a free text.")
@click.option("--by", default="user")
@click.pass_context
def compare_cmd(
    ctx: click.Context, project_id: str, sender: str, name: str | None, list_file: str, as_free: bool, by: str
) -> None:
    """Compare a list with the backlog and keep the result as a proposal; no item changes."""
    verb = "backlog compare"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        proposal, items = bp.compare(
            cfab_dir, project_id, _read_bytes(list_file), sender=sender, name=name or (None if list_file == "-" else list_file),
            as_free=as_free, by=by, session=session_id(),
        )
        entries = proposal["entries"]
        state = bp.state_of(proposal, items)
        needs = bp.needs_of(proposal, items)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(
        verb,
        statuses={proposal["id"]: state},
        files_touched=[str(bp.proposal_path(cfab_dir, project_id, proposal["id"]))],
        extra={
            "id": proposal["id"], "state": state, "revision": proposal["revision"], "form": proposal["source"]["form"],
            "entries": len(entries), "known": sum((e.get("here") or {}).get("by") in ("uid", "their_uid") for e in entries),
            "ticked": sum(e["ticked"] for e in entries), "with_differences": sum(bool(e["differs"]) for e in entries),
            "need_a_look": sum(map(bool, needs)), "needs_bot": any(needs),
            "removed_characters": proposal["source"]["removed_characters"],
        },
    )


@backlog_group.command("proposals")
@click.argument("project_id")
@click.pass_context
def proposals_cmd(ctx: click.Context, project_id: str) -> None:
    """List the proposals of a project, without any text of theirs."""
    verb = "backlog proposals"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        bp.require_project(cfab_dir, project_id)
        rows = bp.summaries(cfab_dir, project_id, bl.load_backlog(cfab_dir, project_id).items)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, {"project_id": project_id, "proposals": rows})


@backlog_group.command("proposal")
@click.argument("project_id")
@click.argument("proposal_id")
@click.option("--for-bot", "for_bot", is_flag=True, default=False, help="Only the entries that a bot has to look at.")
@click.pass_context
def proposal_cmd(ctx: click.Context, project_id: str, proposal_id: str, for_bot: bool) -> None:
    """Show one proposal against the backlog of now."""
    verb = "backlog proposal"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        bp.require_project(cfab_dir, project_id)
        bp.note_reader(cfab_dir, project_id, proposal_id, session_id())
        proposal = bp.read_proposal(cfab_dir, project_id, proposal_id)
        items = bl.load_backlog(cfab_dir, project_id).items
        answer = {**bp.summary_of(proposal, items), "project_id": project_id, "commit": proposal.get("commit")}
        if proposal["kind"] == bp.FILL:
            answer["past_runs"] = bf.runs_of(proposal)
            answer["groups"] = bf.fill_for_bot(proposal) if for_bot else bf.fill_rows(proposal)
        elif for_bot:
            answer["entries"] = bp.for_bot(proposal, items)
        else:
            answer["source"] = {key: value for key, value in proposal["source"].items() if key != "text"}
            answer["entries"] = bp.compare_rows(proposal, items)
            answer["other_lines"] = bp.other_texts(proposal)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, answer)


@backlog_group.command("discard")
@click.argument("project_id")
@click.argument("proposal_id")
@click.pass_context
def discard_cmd(ctx: click.Context, project_id: str, proposal_id: str) -> None:
    """Delete a proposal; no item changes."""
    verb = "backlog discard"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        path = bp.discard(cfab_dir, project_id, proposal_id, session=session_id())
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(
        verb, statuses={proposal_id: "discarded" if path else "already_gone"}, files_touched=[str(path)] if path else []
    )


@backlog_group.command("propose")
@click.argument("project_id")
@click.argument("proposal_id")
@click.option("--input", "input_file", required=True, help="JSON file (or '-') with the verdicts of a bot.")
@click.option("--by", default="backlog-checker")
@click.pass_context
def propose_cmd(ctx: click.Context, project_id: str, proposal_id: str, input_file: str, by: str) -> None:
    """Hand in what a bot found out about the entries of a proposal; no item changes."""
    verb = "backlog propose"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        proposal, items, kept = bv.propose(cfab_dir, project_id, proposal_id, read_json_source(input_file), by=by, session=session_id())
        state = bp.state_of(proposal, items)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(
        verb, statuses={proposal_id: state}, files_touched=[str(bp.proposal_path(cfab_dir, project_id, proposal_id))],
        extra={"id": proposal_id, "state": state, "revision": proposal["revision"], "done_already": kept},
    )


@backlog_group.command("decide")
@click.argument("project_id")
@click.argument("proposal_id")
@click.option("--input", "input_file", required=True, help="JSON file (or '-') with the user's decisions.")
@click.option("--revision", type=int, default=None, help="Refuse when the proposal has another revision.")
@click.option("--by", default="user")
@click.pass_context
def decide_cmd(ctx: click.Context, project_id: str, proposal_id: str, input_file: str, revision: int | None, by: str) -> None:
    """Store what the user chose for rows of a proposal; no item changes."""
    verb = "backlog decide"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        proposal, items = ba.decide(cfab_dir, project_id, proposal_id, read_json_source(input_file), revision=revision, by=by, session=session_id())
        state = bp.state_of(proposal, items)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(
        verb, statuses={proposal_id: state}, files_touched=[str(bp.proposal_path(cfab_dir, project_id, proposal_id))],
        extra={"id": proposal_id, "state": state, "revision": proposal["revision"]},
    )


@backlog_group.command("accept")
@click.argument("project_id")
@click.argument("proposal_id")
@click.option("--entries", "entries", default=None, help="Only these rows, such as 1,3.")
@click.option("--revision", type=int, default=None, help="Refuse when the proposal has another revision.")
@click.option("--preview", is_flag=True, default=False, help="Say what would be done and write nothing.")
@click.option("--by", default="user")
@click.pass_context
def accept_cmd(
    ctx: click.Context, project_id: str, proposal_id: str, entries: str | None, revision: int | None, preview: bool, by: str
) -> None:
    """Carry out the decided rows of a proposal, and those with a default."""
    verb = "backlog accept"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        proposal, items, outcome, touched = ba.accept(
            cfab_dir, project_id, proposal_id, numbers=ba.parse_entries(entries), revision=revision, preview=preview, by=by,
            session=session_id(),
        )
        state = bp.state_of(proposal, items)
        changed = {bl.item_name(project_id, number): item["state"] for number, item in sorted(outcome.dirty.items())}
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.success(
        verb, statuses={} if preview else changed, files_touched=touched,
        extra={
            "id": proposal_id, "preview": preview, "state": state, "revision": proposal["revision"], "done": outcome.done,
            "skipped": outcome.skipped, "undecided": outcome.undecided, "items": changed,
        },
    )


@backlog_group.command("answer")
@click.argument("project_id")
@click.argument("proposal_id")
@click.option("--out", "out_path", required=True, help="Destination Markdown file outside the store.")
@click.option("--force", is_flag=True, help="Overwrite an existing --out file.")
@click.pass_context
def answer_cmd(ctx: click.Context, project_id: str, proposal_id: str, out_path: str, force: bool) -> None:
    """Write a list again with what became of each entry; the store stays as it is."""
    verb = "backlog answer"
    cfab_dir: Path = ctx.obj.get("cfab_dir", CFAB_DIR)
    try:
        out = _check_out_path(cfab_dir, out_path, force=force)
        text, counts, warnings = banswer.answer(cfab_dir, project_id, proposal_id)
        _atomic_write_text(out, text)
    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

    env.data(verb, {"path": str(out), "entries": sum(counts.values()), "counts": counts, "warnings": warnings})
