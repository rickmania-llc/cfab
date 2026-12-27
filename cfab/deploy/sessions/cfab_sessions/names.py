"""Keeps the names that users give their sessions in the agents in the records."""

from __future__ import annotations

from . import adapters, records


def follow(store: records.Records) -> None:
    """Take over new names of the running sessions; an ended one keeps the last it had."""
    known: dict[str, dict] = {}
    for record in store.scan()[0]:
        agent = (record.get("agent") or {}).get("name")
        adapter = adapters.by_name(agent)
        if adapter is None or not records.is_live(record):
            continue
        if agent not in known:
            known[agent] = adapter.given_names()
        conversation = (record.get("conversation") or {}).get("id")
        if conversation not in known[agent] or records.title(known[agent][conversation]) == record.get("given_name"):
            continue
        name = known[agent][conversation]
        try:
            store.update(record["id"], lambda found: records.set_given_name(found, name))
        except (records.RecordError, OSError):
            continue
