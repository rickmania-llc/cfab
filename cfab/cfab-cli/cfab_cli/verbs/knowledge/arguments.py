"""Checks of the ids that become a folder or a file name in the store."""

from __future__ import annotations

import click

from ... import envelope as env
from ...engine.bundle import is_safe_id


def safe_id(ctx: click.Context, param: click.Parameter, value: str) -> str:
    """Refuse an id that would lead out of its folder, before anything is read or written."""
    if not is_safe_id(value):
        verb = f"{ctx.parent.info_name} {ctx.info_name}" if ctx.parent else str(ctx.info_name)
        env.error(
            verb,
            env.EC_VALIDATION,
            f"{verb}: '{value}' is not a valid id (letters, digits, '.', '_', '-'; "
            "starting with a letter or digit; no '..').",
            {"reason": "invalid_id", param.name: value},
            exit_code=env.EXIT_VALIDATION,
        )
    return value
