"""Machine-readable JSON output contract for the cfab CLI.

Every verb emits exactly ONE JSON object on stdout, always sharing the
``{"ok": <bool>, "verb": "<verb-name>"}`` preamble.  Nothing else is ever
written to stdout — this is the whole of the D:5 CliInvoker parser's
contract surface (R8: documenting these four shapes here, for the D:5 FRD
to cite, closes the read-side envelope-hygiene gap).

One group is an exception: ``cfab sessions`` is meant for a person at a
terminal. It prints text, and an error as one line on stderr, unless it is
given ``--json``; then it answers with the shapes below. ``sessions open``
has no ``--json``. The exit codes are the same either way.

Error (shared by every verb — success shapes vary, this one does not):
    {
      "ok": false,
      "verb": "<verb-name>",          # may be "unknown" for dispatch errors
      "error": {
        "code": "<ERROR_CODE>",
        "message": "<human-readable message>",
        "details": { ... }            # optional structured extras
      }
    }

Success — FOUR payload shapes, keyed by verb kind:

1. ``post_cascade`` (write verbs; indented JSON) — emitted by
   ``envelope.success()``. Every mutating verb (``create-*``, ``archive-*``,
   ``refine-*``, ``status-set``, ``branch switch|create|delete|rename``,
   ``run resume|cancel|cleanup``, ``testconfig set``, ``import`` apply,
   ``backlog`` write verbs, ...)
   uses this shape::

       {
         "ok": true,
         "verb": "<verb-name>",
         "post_cascade": {
           "statuses": { "<slug>": "<status>", ... },
           "files_touched": ["<absolute-or-relative-path>", ...],
           ...                        # optional extra keys via `extra=`
         }
       }

2. ``data`` (read views, ``export`` and ``import --preview``; indented JSON) —
   hand-emitted by each read-view module (``views/show_views``,
   ``views/list_views``, ``views/context_views``, ``views/project_path.py``,
   ``views/store_views.py``); ``export`` and ``import --preview`` emit it
   through ``envelope.data()``. The shape is uniform::

       {
         "ok": true,
         "verb": "<verb-name>",
         "data": { ... } | [ ... ]    # a single record, or a list of records
       }

3. Compact single-line ``search`` shape (``verbs/search.py`` only — the ONE
   exception to "indented JSON"; uses ``json.dumps(...)`` with no
   ``indent=``, and top-level keys instead of a nested envelope key)::

       {"ok": true, "verb": "search", "query": "...", "mode": "keyword",
        "result_count": N, "results": [...],
        "degraded": true, "degraded_reason": "..."}   # only when degraded

4. ``result`` (``validate``/``doctor``; indented JSON) — the report-only
   diagnostic shape (never mutates)::

       {
         "ok": true | false,          # false when issues were found
         "verb": "validate",
         "result": { "clean": <bool>, "issues": ["<description>", ...] }
       }

   ``doctor`` adds ``"sessions": [{"code", "message", "remedy"}, ...]``.

Exit codes:
    0   — success
    1   — validation failure, precondition failure, or referential-integrity
          failure (INTEGRITY_ERROR — a ValidationError subclass; R7 keeps it
          off the exit-2 IO bucket)
    2   — store I/O error (true I/O faults ONLY as of R7 — usage/lock/
          integrity errors are carved out of this bucket)
    3   — unknown verb / dispatch error
    4   — concurrency / locking error (LOCK_TIMEOUT)
    5   — Click usage/parse error (USAGE_ERROR — R7; missing argument, bad
          --choice value, unknown option, etc. — distinct from exit 2 so the
          app can tell "you invoked me wrong" from "the disk failed")
"""

from __future__ import annotations

import json
import os
import sys
from typing import Any, Iterable


# ---------------------------------------------------------------------------
# Error codes
# ---------------------------------------------------------------------------

EC_VALIDATION = "VALIDATION_ERROR"
EC_PRECONDITION = "PRECONDITION_ERROR"
EC_IO = "IO_ERROR"
EC_UNKNOWN_VERB = "UNKNOWN_VERB"
EC_LOCK_TIMEOUT = "LOCK_TIMEOUT"
EC_INTEGRITY = "INTEGRITY_ERROR"
EC_USAGE = "USAGE_ERROR"

# Exit codes
EXIT_OK = 0
EXIT_VALIDATION = 1
EXIT_IO = 2
EXIT_UNKNOWN_VERB = 3
EXIT_LOCK_TIMEOUT = 4
# R7 (C2 error-contract hardening): a Click usage/parse error is NEITHER a
# validation failure of the artifact being written (exit 1) NOR a store I/O
# fault (exit 2) — it means the CALLER invoked the gateway incorrectly
# (missing argument, bad --choice, unknown option). Picked 5 as the next
# free slot after 0-4, none of which are renumbered or repurposed (0/1/3
# are load-bearing for D:5 and untouched by this RD; R7 only carves usage/
# lock/integrity out of the former exit-2 catch-all).
EXIT_USAGE = 5


def _emit(data: dict[str, Any]) -> None:
    """Write the envelope JSON to stdout."""
    sys.stdout.write(json.dumps(data, indent=2, default=str))
    sys.stdout.write("\n")
    sys.stdout.flush()


def success(
    verb: str,
    statuses: dict[str, str] | None = None,
    files_touched: list[str] | None = None,
    extra: dict[str, Any] | None = None,
) -> None:
    """Emit a success envelope and exit with code 0."""
    post_cascade: dict[str, Any] = {
        "statuses": statuses or {},
        "files_touched": files_touched or [],
    }
    if extra:
        post_cascade.update(extra)
    _emit({"ok": True, "verb": verb, "post_cascade": post_cascade})
    _link_session(post_cascade)
    sys.exit(EXIT_OK)


# Where the root callback keeps the store gate it holds for the verb.
STORE_GATE = "cfab.store_gate"
# The groups that speak to a person unless they are given --json.
TEXT_GROUPS = frozenset({"sessions"})


def verb_path(ctx: Any) -> str:
    """The verb as it is typed, such as "index next", without the program's name."""
    names: list[str] = []
    while ctx is not None and ctx.parent is not None:
        names.insert(0, ctx.info_name or "")
        ctx = ctx.parent
    return " ".join(names)


def _link_session(post_cascade: dict[str, Any]) -> None:
    """Link the caller's agent session to what was written. The answer is out, and nothing here may change it."""
    if os.environ.get("CFAB_SESSIONS_RECORD") == "off":
        return
    try:
        import click

        ctx = click.get_current_context(silent=True)
        if ctx is None:
            return
        # The verb is done, and waiting for a record is no reason to hold the store.
        gate = ctx.meta.get(STORE_GATE)
        if gate is not None:
            gate.release()
        from .sessionlib import join

        names = {**ctx.params, "project_id": ctx.params.get("project_id") or post_cascade.get("project_id")}
        join.link_call(os.environ, verb_path(ctx), names, wrote=bool(post_cascade["files_touched"]))
    except Exception:
        pass


def wants_text(verb: str, arguments: Iterable[str]) -> bool:
    return verb.split(" ")[0] in TEXT_GROUPS and "--json" not in arguments


def data(verb: str, data: Any) -> None:
    """Emit a ``data`` envelope and exit with code 0."""
    _emit({"ok": True, "verb": verb, "data": data})
    sys.exit(EXIT_OK)


def error(
    verb: str,
    code: str,
    message: str,
    details: dict[str, Any] | None = None,
    exit_code: int = EXIT_VALIDATION,
) -> None:
    """Emit an error envelope and exit with the given exit code."""
    err: dict[str, Any] = {"code": code, "message": message}
    if details:
        err["details"] = details
    _emit({"ok": False, "verb": verb, "error": err})
    sys.exit(exit_code)


def unknown_verb(verb: str) -> None:
    """Emit the standard 'unknown verb' error."""
    error(
        verb=verb,
        code=EC_UNKNOWN_VERB,
        message=f"Unknown verb: '{verb}'. This verb is not registered on the gateway surface.",
        exit_code=EXIT_UNKNOWN_VERB,
    )


def usage_error(verb: str, message: str) -> None:
    """Emit the standard Click usage/parse-error envelope (R7).

    Used by ``GatewayGroup.main`` when Click itself rejects the invocation
    (missing argument, bad ``--choice`` value, unknown option, etc.) before
    any verb callback ever runs — so a caller can distinguish "you invoked
    me wrong" (exit 5) from a genuine store I/O fault (exit 2).
    """
    error(verb=verb, code=EC_USAGE, message=message, exit_code=EXIT_USAGE)


# ---------------------------------------------------------------------------
# Click dispatch group honouring the structured "unknown verb" contract
# ---------------------------------------------------------------------------


def _make_gateway_group():
    """Return a ``click.Group`` subclass enforcing the unknown-verb contract.

    ``click`` is imported lazily so the envelope module stays import-light for
    callers that only need the JSON contract helpers.
    """
    import click

    class GatewayGroup(click.Group):
        """Group whose unresolved sub-commands emit the UNKNOWN_VERB envelope.

        Click's default behaviour for an unregistered (or intentionally
        excluded) sub-command is a plain-text ``Error: No such command`` on
        stderr with exit code 2.  The R1/R7 contract requires that excluded /
        unknown verbs instead emit the machine-readable ``UNKNOWN_VERB`` JSON
        envelope on stdout and exit with code 3.

        This applies to the root gateway group *and* to nested groups such as
        ``index`` (so ``index run|remove`` honour the contract).
        Registered verbs are unaffected.

        ``main`` (R7) additionally converts a Click ``UsageError`` (missing
        argument, bad ``--choice`` value, unknown option, ...) into the
        ``USAGE_ERROR`` JSON envelope with the dedicated exit code 5, instead
        of Click's plain-text-to-stderr + exit-2 default. This override only
        matters on the ROOT command: ``main`` is the single outermost
        dispatch call (real invocation or ``CliRunner.invoke``); nested
        groups only ever have ``invoke``/``resolve_command`` called on them,
        so a ``UsageError`` raised while parsing ANY nested subcommand's
        arguments still propagates up through this one override.
        """

        def resolve_command(self, ctx: "click.Context", args: list[str]):
            cmd_name = args[0] if args else None
            if cmd_name is not None and self.get_command(ctx, cmd_name) is None:
                # Build a dotted verb name for nested groups (e.g. "index run").
                parent = getattr(ctx, "info_name", None)
                root = ctx.find_root().info_name if ctx else None
                if parent and parent != root:
                    verb = f"{parent} {cmd_name}"
                else:
                    verb = cmd_name
                if wants_text(verb, ctx.meta.get("cfab.arguments", args)):
                    sys.stderr.write(f"cfab: there is no command '{verb}'; see cfab {parent} --help\n")
                    sys.exit(EXIT_UNKNOWN_VERB)
                # Emits JSON on stdout and raises SystemExit(EXIT_UNKNOWN_VERB).
                unknown_verb(verb)
            ctx.meta.setdefault("cfab.arguments", list(args))
            return super().resolve_command(ctx, args)

        def main(self, *args: Any, **kwargs: Any) -> Any:
            # Force standalone_mode=False so Click RE-RAISES UsageError/
            # ClickException/Abort instead of handling them itself (its
            # default `standalone_mode=True` behaviour calls `e.show()` +
            # `sys.exit(e.exit_code)` *inside* the call below, before this
            # method's own try/except ever sees the exception).
            kwargs.setdefault("standalone_mode", False)
            try:
                rv = super().main(*args, **kwargs)
            except click.UsageError as exc:
                verb = _dotted_verb_from_usage_error(exc)
                if exc.ctx is not None and wants_text(verb, exc.ctx.meta.get("cfab.arguments", ())):
                    sys.stderr.write(f"cfab {verb}: {exc.format_message()}\n")
                    sys.exit(EXIT_USAGE)
                # Emits JSON on stdout and raises SystemExit(EXIT_USAGE).
                usage_error(verb, exc.format_message())
                return  # unreachable — usage_error always exits
            except click.ClickException as exc:
                # Any OTHER ClickException (not UsageError): preserve
                # Click's original standalone-mode behaviour unchanged —
                # only UsageError gets the new R7 JSON-envelope treatment.
                exc.show()
                sys.exit(exc.exit_code)
            except click.exceptions.Abort:
                click.echo("Aborted!", file=sys.stderr)
                sys.exit(1)
            # standalone_mode=False makes Click RETURN instead of exiting
            # for the paths that don't raise (e.g. --help/--version's
            # internal ctx.exit(), or the bare no-subcommand help-echo) —
            # exit here to preserve the normal top-level entry-point
            # contract (a real CLI invocation always terminates). Every
            # actual verb callback calls envelope.success/error, which
            # exits via SystemExit long before reaching this line — that
            # SystemExit propagates through untouched, regardless of
            # standalone_mode, so this fallback is only reached for the
            # non-verb Click-internal paths above.
            sys.exit(rv if isinstance(rv, int) else 0)

    return GatewayGroup


def _dotted_verb_from_usage_error(exc: "click.UsageError") -> str:
    """Best-effort dotted verb name (e.g. "branch switch") from a UsageError's context.

    Falls back to "unknown" if the exception carries no context (Click
    always attaches one during argument parsing, but this stays defensive).
    """
    ctx = getattr(exc, "ctx", None)
    if ctx is None:
        return "unknown"
    parts: list[str] = []
    node = ctx
    while node is not None:
        if node.info_name and node.parent is not None:
            parts.append(node.info_name)
        node = node.parent
    parts.reverse()
    return " ".join(parts) if parts else "unknown"


# Public alias used as ``cls=`` for the gateway groups.
GatewayGroup = _make_gateway_group()
