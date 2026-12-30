"""Project backlog command group (`cfab backlog`)."""

from __future__ import annotations

from typing import Any

import click

from ... import envelope as env
from ...config import CFAB_DIR
from ..session_guard import refuse_reading_session

# Only what is named here is free for a session that reads a list, so a new writing verb is guarded from the start.
READING_VERBS = frozenset({
    "list", "show", "changes", "known", "trail", "counts", "markdown", "proposals", "proposal", "answer", "gather",
})
# These test the session themselves: they may change the proposal that it has read.
PROPOSAL_VERBS = frozenset({"propose", "decide", "accept", "discard"})


def _asks_for_help(ctx: click.Context, command: click.Command, args: list[str]) -> bool:
    """Ask click's own parser, since --help can also stand as the value of an option."""
    own = click.Context(command, info_name=command.name, parent=ctx)
    asked = command.get_help_option(own)
    try:
        given, _rest, _order = command.make_parser(own).parse_args(list(args))
    except click.UsageError:
        return False
    return asked is not None and bool(given.get(asked.name))


class BacklogGroup(env.GatewayGroup):
    """The group, with a guard before every verb that writes."""

    def resolve_command(self, ctx: click.Context, args: list[str]) -> Any:
        name, command, rest = super().resolve_command(ctx, args)
        ctx.meta["cfab.backlog.arguments"] = rest
        ctx.meta["cfab.backlog.help"] = _asks_for_help(ctx, command, rest)
        return name, command, rest


@click.group("backlog", cls=BacklogGroup)
@click.pass_context
def backlog_group(ctx: click.Context) -> None:
    """Manage per-project backlogs of bugs, fixes, and vulnerabilities."""
    name, given = ctx.invoked_subcommand, ctx.meta.get("cfab.backlog.arguments", [])
    begins_a_proposal = name == "gather" and "--propose" in given
    if ctx.meta.get("cfab.backlog.help") or (name in READING_VERBS | PROPOSAL_VERBS and not begins_a_proposal):
        return
    refuse_reading_session(f"backlog {name}", ctx.obj.get("cfab_dir", CFAB_DIR))


from . import checking as _checking  # noqa: E402, F401
from . import exchange as _exchange  # noqa: E402, F401
from . import filling as _filling  # noqa: E402, F401
from . import items as _items  # noqa: E402, F401
from . import markdown as _markdown  # noqa: E402, F401
from . import planning as _planning  # noqa: E402, F401
from . import runs as _runs  # noqa: E402, F401
