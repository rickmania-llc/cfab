"""Shared error-mapping helper for gateway verbs (R7 — C2 error-contract hardening).

Classifies an exception raised inside a verb's cascade into the correct
envelope error code + exit code, so ``LockTimeoutError`` and
``IntegrityError`` are no longer swallowed into the generic IO/exit-2
catch-all a plain ``except Exception`` produces. A verb calls
``emit_mapped_error(verb, exc)`` as its LAST except clause, replacing::

    except (PreconditionError,) as exc:
        env.error(verb, exc.code, exc.message, exc.details, exit_code=env.EXIT_VALIDATION)
    except Exception as exc:
        env.error(verb, env.EC_IO, str(exc), exit_code=env.EXIT_IO)

with a single::

    except Exception as exc:
        error_mapping.emit_mapped_error(verb, exc)

Precedence (checked in this order):
  1. ``LockTimeoutError`` (``engine.transaction.LockTimeoutError``, raised by
     ``Transaction.__enter__``/``_acquire_locks`` on a lock-acquisition
     timeout) -> ``EC_LOCK_TIMEOUT`` / ``EXIT_LOCK_TIMEOUT`` (4). Checked
     first since it does not subclass ``ValidationError``.
  2. ``IntegrityError`` (a ``ValidationError`` subclass) -> ``EC_INTEGRITY``
     at ``EXIT_VALIDATION`` (1) — split off the exit-2 IO bucket per R7;
     exit 1 is its natural home since it subclasses ``ValidationError``.
  3. ``PreconditionError`` / ``ValidationError`` (any other subclass) ->
     ``exc.code`` / ``EXIT_VALIDATION`` (1).
  4. Anything else -> ``EC_IO`` / ``EXIT_IO`` (2) — the exit-2 bucket now
     holds ONLY true I/O faults, per R7's channel-contract ratification.

Applied (per the RD's "at minimum the new R1/R3/R4/R6 verbs must use it")
to the R4 archive-matrix verbs (``archive-epic``/``unarchive-epic``,
``archive-quest``/``unarchive-quest``, ``status-set``,
``archive-feature``/``unarchive-feature``, ``archive-project``/
``unarchive-project``), all of which run a ``Transaction`` and can
therefore genuinely hit a lock timeout. ``verbs/branch.py`` (R3) and
``verbs/knowledge/testconfig.py`` (R9) already perform equivalent manual
classification (branch-lib raises the BUILT-IN ``TimeoutError``, not this
module's ``engine.transaction.LockTimeoutError`` — a different class this
helper does not recognize) and are left as-is.
"""

from __future__ import annotations

from . import envelope as env
from .engine.transaction import LockTimeoutError
from .validation.errors import IntegrityError, PreconditionError, ValidationError


def classify(exc: Exception) -> tuple[str, str, dict | None, int]:
    """Return ``(code, message, details, exit_code)`` for *exc*, in the precedence above."""
    if isinstance(exc, LockTimeoutError):
        return env.EC_LOCK_TIMEOUT, str(exc), None, env.EXIT_LOCK_TIMEOUT
    if isinstance(exc, (IntegrityError, PreconditionError, ValidationError)):
        return exc.code, exc.message, exc.details, env.EXIT_VALIDATION
    return env.EC_IO, str(exc), None, env.EXIT_IO


def emit_mapped_error(verb: str, exc: Exception) -> None:
    """Classify *exc* and emit the correctly-coded/exited error envelope.

    Always exits via ``envelope.error`` (which calls ``sys.exit``) — never
    returns normally.
    """
    code, message, details, exit_code = classify(exc)
    env.error(verb, code, message, details, exit_code=exit_code)
