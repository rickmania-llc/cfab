---
name: cfab-sessions
description: "Shows the list of running CFAB sessions, so the user can go to another one. Explicit launch only."
disable-model-invocation: true
allowed-tools: Bash(cfab *)
---

# /cfab-sessions

The CFAB hook answers this command before you see it, and opens the list in the user's terminal. **You are reading this, so the hook did not run.** Do this instead, and nothing else:

1. Run `cfab sessions`. It only reads.
2. Show the user its output as it is, one line per session.
3. Tell the user that the list could not be opened here because the CFAB hook did not run, that `cfab sessions` in a terminal of its own opens the list there, and that `cfab doctor` says what is wrong and how to repair it.

If `cfab sessions` fails, show its error and name `cfab doctor`. Do not try to open, end or change a session yourself.
