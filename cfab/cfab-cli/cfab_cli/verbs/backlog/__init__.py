"""Project backlog command group (`cfab backlog`)."""

from __future__ import annotations

import click

from ... import envelope as env


@click.group("backlog", cls=env.GatewayGroup)
def backlog_group() -> None:
    """Manage per-project backlogs of bugs, fixes, and vulnerabilities."""


from . import checking as _checking  # noqa: E402, F401
from . import exchange as _exchange  # noqa: E402, F401
from . import filling as _filling  # noqa: E402, F401
from . import items as _items  # noqa: E402, F401
from . import markdown as _markdown  # noqa: E402, F401
from . import planning as _planning  # noqa: E402, F401
from . import runs as _runs  # noqa: E402, F401
