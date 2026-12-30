"""Requirement 12 tests: private_text scrubbing, boundaries, precedence, and escaping order (R12-T4, R12-T7, R12-T8)."""

from __future__ import annotations


def test_R12_T4_private_text_replaces_every_category_and_records_warnings() -> None:
    from cfab_cli.engine.private_text import PrivateTextContext, scrub_text

    ctx = PrivateTextContext(
        project_id="inventory-service",
        project_root="/repos/inv",
        other_projects={"billing": "/repos/bill"},
        store_root="/home/pat/store",
        login_name="patterson",
        git_user_name="Pat Mercer",
        git_user_email="pat@acme.example",
        hostnames=["ws-pat.corp.internal", "ws-pat"],
        run_ids={"11111111-1111-4111-8111-111111111111"},
        sighting_finding_ids={"F-3", "B-1"},
        epic_features={"store-ops/stock-alerts"},
    )

    # (a) project-relative path
    out, warns = scrub_text("Look at /repos/inv/src/a.py please", ctx)
    assert out == "Look at src/a.py please"
    assert len(warns) == 1 and warns[0]["kind"] == "path"

    # (b) absolute paths, home, tmp, file://, Windows drive, store, other project root
    for raw in (
        "/home/patterson/notes/a.txt",
        "/Users/patterson/x",
        "/tmp/scratch/y",
        "~/secret",
        "file:///etc/hosts",
        r"C:\work\a.py",
        "/home/pat/store/planning/a.json",
        "/repos/bill/src/b.py",
    ):
        cleaned, w = scrub_text(f"See {raw} now", ctx)
        assert cleaned == "See [path] now", f"raw={raw!r} -> {cleaned!r}"
        assert w and w[0]["kind"] == "path"

    # (c) other project citation
    out, w = scrub_text("Calls billing:src/b.py directly", ctx)
    assert out == "Calls [other project] directly"
    assert w and w[0]["kind"] == "other_project"

    # (d) names and emails
    for raw in ("patterson", "Pat Mercer", "pat@acme.example", "other@example.org"):
        cleaned, w = scrub_text(f"Owner is {raw} here", ctx)
        assert cleaned == "Owner is [name] here", f"raw={raw!r} -> {cleaned!r}"
        assert w and w[0]["kind"] == "name"

    # (e) computer / user@host / private IPs
    for raw in ("ws-pat.corp.internal", "ws-pat", "patterson@ws-pat", "10.0.4.12", "192.168.1.5", "172.16.0.9"):
        cleaned, w = scrub_text(f"Host {raw} failed", ctx)
        assert cleaned == "Host [computer] failed", f"raw={raw!r} -> {cleaned!r}"
        assert w and w[0]["kind"] == "computer"

    # (f) UUIDs, run 8-char prefix, sighting finding IDs
    for raw in ("22222222-2222-4222-8222-222222222222", "11111111", "F-3", "B-1"):
        cleaned, w = scrub_text(f"Ref {raw} ok", ctx)
        assert cleaned == "Ref [id] ok", f"raw={raw!r} -> {cleaned!r}"
        assert w and w[0]["kind"] == "id"

    # (g) epic/feature plans
    for raw in ("store-ops/stock-alerts", "store-ops/stock-alerts/1-stock-alerts"):
        cleaned, w = scrub_text(f"Planned in {raw}.", ctx)
        assert cleaned == "Planned in [plan].", f"raw={raw!r} -> {cleaned!r}"
        assert w and w[0]["kind"] == "plan"


def test_R12_T7_private_text_word_boundaries_ordinary_logins_and_longest_match() -> None:
    from cfab_cli.engine.private_text import PrivateTextContext, scrub_text

    ctx_admin = PrivateTextContext(
        project_id="inventory-service",
        project_root="/repos/inv",
        login_name="admin",
    )
    # (a) ordinary word login, route, localhost, 127.0.0.1 untouched
    msg = "ask admin about /api/users on localhost and 127.0.0.1"
    cleaned, warns = scrub_text(msg, ctx_admin)
    assert cleaned == msg and warns == []

    # (b) ordinary login inside path and before @
    cleaned_b, warns_b = scrub_text("path /home/admin/doc.txt and admin@box.local", ctx_admin)
    assert cleaned_b == "path [path] and [name]"
    assert len(warns_b) == 2

    # (c) distinctive login respects word boundaries
    ctx_alix = PrivateTextContext(
        project_id="inventory-service",
        project_root="/repos/inv",
        login_name="alix",
        run_ids={"11111111-1111-4111-8111-111111111111"},
    )
    cleaned_c, warns_c = scrub_text("calixte is not alix", ctx_alix)
    assert cleaned_c == "calixte is not [name]"
    assert len(warns_c) == 1

    # (d) longest match wins (path containing login and run UUID -> single [path])
    cleaned_d, warns_d = scrub_text("Log: /home/alix/runs/11111111-1111-4111-8111-111111111111/out.log", ctx_alix)
    assert cleaned_d == "Log: [path]"
    assert len(warns_d) == 1 and warns_d[0]["kind"] == "path"

    # (e) identical token twice -> both replaced
    cleaned_e, warns_e = scrub_text("alix told alix", ctx_alix)
    assert cleaned_e == "[name] told [name]"
    assert len(warns_e) == 2


def test_R12_T8_private_text_runs_before_escaping_and_replaces_in_code_and_place() -> None:
    from cfab_cli.engine.backlog_markdown import render_backlog_markdown
    from cfab_cli.engine.private_text import PrivateTextContext

    ctx = PrivateTextContext(
        project_id="inventory-service",
        project_root="/repos/inv",
        login_name="pat_dev",
    )
    item = {
        "number": 1,
        "uid": "0b8e6d1f7a2c4c39a5d4e8f1b2c3d4e5",
        "title": "Leak by pat_dev",
        "type": "bug",
        "type_sure": True,
        "impact": "high",
        "state": "open",
        "description": "See pat_dev and `/home/pat_dev/notes_1.txt`.\n\n```\n/home/pat_dev/notes_1.txt\n```",
        "consequence": "Exposes pat_dev data.",
        "place": {"path": "/home/pat_dev/outside.py", "line": 4, "symbol": "run", "commit": None},
        "sightings": [],
        "history": [],
    }
    md, warnings = render_backlog_markdown(
        project_id="inventory-service",
        project_name="Inventory Service",
        items=[item],
        utc_date="2026-01-15",
        head_commit=None,
        private_ctx=ctx,
    )
    assert "pat_dev" not in md
    assert r"\[name\]" not in md
    assert "[name]" in md
    assert "`[path]`" in md
    assert "- Place: `[path]`, line 4, `run`" in md
    assert len(warnings) >= 3


def test_private_context_knows_the_runs_and_plans_of_the_store(tmp_path, monkeypatch) -> None:
    from cfab_cli.engine import private_context as pc

    feature = tmp_path / "planning" / "epics" / "shop-upkeep" / "features" / "export-fixes"
    (feature / "factory-runs" / "run-b").mkdir(parents=True)
    (tmp_path / "planning" / "epics" / "empty-epic").mkdir()
    (tmp_path / "planning" / "epics" / "index.json").write_text("{}")
    (feature.parent / "a-note.md").write_text("x")
    (tmp_path / "factory" / "runs" / "run-a").mkdir(parents=True)

    def nobody() -> str:
        raise OSError("no name")

    for name in ("USER", "LOGNAME"):
        monkeypatch.delenv(name, raising=False)
    monkeypatch.setattr(pc.getpass, "getuser", nobody)
    monkeypatch.setattr(pc.socket, "gethostname", lambda: "till.shop.example")
    context = pc.private_context(tmp_path, "shop-api")
    assert context.run_ids == {"run-a", "run-b"} and context.epic_features == {"shop-upkeep/export-fixes"}
    assert context.login_name is None and list(context.hostnames) == ["till.shop.example", "till"]
    monkeypatch.setattr(pc.socket, "gethostname", nobody)
    assert list(pc.private_context(tmp_path, "shop-api").hostnames) == []
