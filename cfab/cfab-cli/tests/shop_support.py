"""A store with one shop, its repository, its epic and its backlog, for the tests of planning with backlogs."""

from __future__ import annotations

import json
import os
import re
import subprocess
from pathlib import Path
from typing import Any

from tests.backlog_support import commit_changes, init_git_repo, invoke, register_project_entry, seed_store

EPIC = "shop-upkeep"
FEATURE = "export-fixes"
RUN_A = "11111111-1111-4111-8111-111111111111"
RUN_B = "22222222-2222-4222-8222-222222222222"

FILES = {
    "src/export.py": "def export_orders(orders):\n    return orders[:1000]\n",
    "src/coupon.py": "def use_coupon(coupon):\n    apply(coupon)\n    coupon.used = True\n",
    "src/address.py": 'def save_address(form):\n    return {"street": form["street"], "city": form["city"]}\n',
    "src/search.py": "def search(items, words):\n    return [i for i in items for w in words if w in i.name]\n",
    "src/total.py": "def total(prices):\n    return round(sum(prices))\n",
    "src/rows.py": "def read_rows(lines):\n    rows = []\n    for line in lines:\n        if not line.strip():\n"
                   "            break\n        rows.append(line)\n    return rows\n",
}

SIX = [
    ("The order export stops after 1000 orders", "high", "src/export.py", 2, "export_orders",
     "export_orders cuts the list with a fixed limit of 1000.", "Shops with more orders lose the rest without a message."),
    ("A coupon can be used twice at the same moment", "high", "src/coupon.py", 2, "use_coupon",
     "use_coupon applies the coupon first and marks it as used afterwards.", "Two orders get the same discount."),
    ("The address form loses the country", "medium", "src/address.py", 2, "save_address",
     "save_address stores street and city only.", "Parcels abroad cannot be sent."),
    ("Search shows an article twice when two words fit", "medium", "src/search.py", 2, "search",
     "The inner loop gives one hit for each word.", "The list of hits is hard to read."),
    ("The total loses the cents", "critical", "src/total.py", 2, "total",
     "total rounds the sum to a whole number.", "Customers pay a wrong amount."),
    ("Reading stops at the first empty line", "low", "src/rows.py", 5, "read_rows",
     "read_rows leaves the loop at an empty line.", "Rows behind an empty line are lost."),
]


def six_entries() -> list[dict[str, Any]]:
    return [
        {"title": title, "type": "bug", "impact": impact, "description": text, "consequence": consequence,
         "place": {"path": path, "line": line, "symbol": symbol}}
        for title, impact, path, line, symbol, text, consequence in SIX
    ]


class Shop:
    """The store of one test, with short words for what the tests do again and again."""

    def __init__(self, cfab_dir: Path, tmp_path: Path) -> None:
        self.dir = cfab_dir
        self.tmp = tmp_path
        self.repo = tmp_path / "shop-api"
        seed_store(cfab_dir)
        self.start = init_git_repo(self.repo, FILES)
        register_project_entry(cfab_dir, "shop-api", self.repo, name="Shop API")
        self.ok("create-epic", EPIC, "Shop upkeep")

    def run(self, *args: str, stdin: str | bytes | None = None, session: str | None = None) -> tuple[int, Any]:
        return invoke(self.dir, list(args), stdin, {"CFAB_SESSION_ID": session, "XDG_CONFIG_HOME": str(self.tmp / "xdg")})

    def ok(self, *args: str, stdin: str | bytes | None = None, session: str | None = None) -> dict[str, Any]:
        code, env = self.run(*args, stdin=stdin, session=session)
        assert code == 0 and env["ok"] is True, env
        return env["data"] if "data" in env else env["post_cascade"]

    def refused(self, *args: str, reason: str | None = None, code: str | None = None, stdin: str | bytes | None = None,
                session: str | None = None) -> dict[str, Any]:
        exit_code, env = self.run(*args, stdin=stdin, session=session)
        assert exit_code != 0 and isinstance(env, dict) and env["ok"] is False, env
        if reason is not None:
            assert env["error"]["details"].get("reason") == reason, env
        if code is not None:
            assert env["error"]["code"] == code, env
        return env["error"]

    def add(self, entries: list[dict[str, Any]], project: str = "shop-api") -> None:
        self.ok("backlog", "add", project, "--items-file", "-", "--as-new", stdin=json.dumps(entries))

    def add_six(self) -> None:
        self.add(six_entries())

    def second_project(self, project: str = "cart-web") -> Path:
        repo = self.tmp / project
        init_git_repo(repo, {"src/cart.py": "def cart():\n    return []\n"})
        register_project_entry(self.dir, project, repo)
        self.add([{"title": "The cart forgets its articles", "type": "bug", "impact": "medium",
                   "place": {"path": "src/cart.py", "line": 2}}], project)
        return repo

    def item_file(self, name: str) -> Path:
        project, number = name.rsplit("-", 1)
        return self.dir / "backlogs" / project / "items" / f"{number}.json"

    def item(self, name: str | int) -> dict[str, Any]:
        return json.loads(self.item_file(name if isinstance(name, str) else f"shop-api-{name}").read_text("utf-8"))

    def edit_item(self, name: str | int, **changes: Any) -> None:
        path = self.item_file(name if isinstance(name, str) else f"shop-api-{name}")
        path.write_text(json.dumps({**json.loads(path.read_text("utf-8")), **changes}, indent=2) + "\n", "utf-8")

    def states(self, *numbers: int) -> list[str]:
        return [self.item(n)["state"] for n in numbers]

    def note(self, name: str | int) -> str | None:
        return self.item(name)["history"][-1]["note"]

    def feature_dir(self, feature: str = FEATURE, epic: str = EPIC) -> Path:
        return self.dir / "planning" / "epics" / epic / "features" / feature

    def make_feature(self, *items: str, feature: str = FEATURE, name: str = "Export fixes", epic: str = EPIC,
                     frd: str | None = None) -> dict[str, Any]:
        args = ["create-feature", epic, feature, name, "--frd-file", "-"]
        if items:
            args += ["--backlog-items", ",".join(items)]
        return self.ok(*args, stdin=frd if frd is not None else frd_naming(*items))

    def plan(self, feature: str = FEATURE, *rds: str) -> None:
        # The CLI writes one document for each feature; older stores hold features with several.
        path = self.feature_dir(feature) / "feature.json"
        for rd in rds or ("1-export-fixes",):
            path.write_text(json.dumps({**json.loads(path.read_text("utf-8")), "status": "ready"}), "utf-8")
            self.ok("create-rd", EPIC, feature, rd, "Export fixes", "--body-file", "-", stdin="# RD\n")
        for rd in rds or ("1-export-fixes",):
            self.ok("create-plan", EPIC, feature, rd, "Export fixes", "--body-file", "-", stdin="# Plan\n")

    def git(self, *args: str) -> str:
        done = subprocess.run(["git", "-C", str(self.repo), "-c", "user.name=t", "-c", "user.email=t@example.com", *args],
                              check=True, capture_output=True, text=True)
        return done.stdout.strip()

    def commit(self, path: str, text: str, message: str = "change") -> str:
        target = self.repo / path
        target.parent.mkdir(parents=True, exist_ok=True)
        target.write_text(text, encoding="utf-8")
        return commit_changes(self.repo, message)

    def commit_on(self, branch: str, path: str, text: str) -> str:
        """Commit one file on *branch*, made from main when it is new, and go back to main."""
        exists = subprocess.run(["git", "-C", str(self.repo), "rev-parse", "-q", "--verify", f"refs/heads/{branch}"],
                                capture_output=True).returncode == 0
        self.git("checkout", "-q", *([] if exists else ["-b"]), branch)
        sha = self.commit(path, text)
        self.git("checkout", "-q", "main")
        return sha

    def run_dir(self, run_id: str = RUN_A) -> Path:
        return self.dir / "factory" / "runs" / run_id

    def start_run(self, run_id: str = RUN_A, branch: str | None = "dev-a", rd: str = "1-export-fixes",
                  cases: dict[str, str] | None = None) -> Path:
        folder = self.run_dir(run_id)
        folder.mkdir(parents=True, exist_ok=True)
        state = {"run_id": run_id, "status": "completed", "project_name": "shop-api", "project_root": str(self.repo),
                 "base_branch": "main", "epic_slug": EPIC, "feature_slug": FEATURE, "rd_slug": rd}
        if branch is not None:
            state["dev_branch"] = branch
        write_json(folder / "run-state.json", state)
        if cases:
            write_json(folder / "e2e-results.json", {"schema_version": 1, "cases": [
                {"id": case, "result": result} for case, result in cases.items()]})
        return folder

    def record_run(self, run_id: str = RUN_A, rd: str = "1-export-fixes", *extra: str) -> None:
        self.ok("record-factory-run", EPIC, FEATURE, rd, "--run-id", run_id, "--reports", str(self.run_dir(run_id)),
                "--source", "cli", *extra)

    def confirm_args(self, run_id: str = RUN_A) -> list[str]:
        return ["backlog", "confirm", run_id, "--checks-file", "-"]

    def confirm(self, *records: dict[str, Any], run_id: str = RUN_A) -> dict[str, Any]:
        return self.ok(*self.confirm_args(run_id), stdin=json.dumps(list(records)))

    def sign_args(self, outcome: str = "approved", *extra: str, run_id: str = RUN_A, rd: str = "1-export-fixes",
                  reports: bool = True) -> list[str]:
        args = ["record-sign-off", EPIC, FEATURE, rd, "--run-id", run_id, "--outcome", outcome, *extra]
        return [*args, "--reports", str(self.run_dir(run_id))] if reports and "--reports" not in extra else args

    def sign(self, outcome: str = "approved", *extra: str, stdin: str | None = None, **where: Any) -> dict[str, Any]:
        return self.ok(*self.sign_args(outcome, *extra, **where), stdin=stdin)["extra"]["backlog"]

    def feature(self) -> dict[str, Any]:
        return json.loads((self.feature_dir() / "feature.json").read_text("utf-8"))


    def compare(self, text: str | bytes, *extra: str, sender: str = "Lee", project: str = "shop-api",
                session: str | None = None) -> dict[str, Any]:
        """Compare a list and give the answer of the command."""
        return self.ok("backlog", "compare", project, "--from", sender, "--list-file", "-", *extra, stdin=text,
                       session=session)

    def proposal_files(self, project: str = "shop-api") -> list[Path]:
        return sorted((self.dir / "backlogs" / project / "proposals").glob("*.json"))

    def stored(self, proposal_id: str, project: str = "shop-api") -> dict[str, Any]:
        return json.loads((self.dir / "backlogs" / project / "proposals" / f"{proposal_id}.json").read_text("utf-8"))

    def shown(self, proposal_id: str, *extra: str, session: str | None = None) -> dict[str, Any]:
        return self.ok("backlog", "proposal", "shop-api", proposal_id, *extra, session=session)

    def propose(self, proposal_id: str, *verdicts: dict[str, Any], session: str | None = None) -> dict[str, Any]:
        return self.ok("backlog", "propose", "shop-api", proposal_id, "--input", "-",
                       stdin=json.dumps({"verdicts": list(verdicts)}), session=session)

    def decide(self, proposal_id: str, *decisions: dict[str, Any], session: str | None = None) -> dict[str, Any]:
        return self.ok("backlog", "decide", "shop-api", proposal_id, "--input", "-",
                       stdin=json.dumps({"decisions": list(decisions)}), session=session)

    def accept(self, proposal_id: str, *extra: str, session: str | None = None) -> dict[str, Any]:
        return self.ok("backlog", "accept", "shop-api", proposal_id, *extra, session=session)

    def their_item(self, number: int, *changes: tuple[str, str], ticked: bool = False) -> str:
        """The entry of one item in the list that CFAB writes, after somebody changed it."""
        text = re.search(rf"- \[ \] \*\*shop-api-{number}:.*?- Note:\n", self.markdown(), re.S).group(0)
        for old, new in changes:
            assert old in text, old
            text = text.replace(old, new)
        return text.replace("- [ ]", "- [x]", 1) if ticked else text

    def settle(self, proposal_id: str, **changes: Any) -> None:
        """Write a comparison as if an accept had carried out every row of it."""
        data = self.stored(proposal_id)
        data["done"] = {str(e["n"]): {"at": data["updated_at"], "did": "nothing"} for e in data["entries"]}
        write_json(self.dir / "backlogs" / "shop-api" / "proposals" / f"{proposal_id}.json", {**data, **changes})

    def markdown(self, project: str = "shop-api") -> str:
        out = self.tmp / f"{project}-list.md"
        self.ok("backlog", "markdown", project, "--state", "all", "--with-vulnerabilities", "--out", str(out), "--force")
        return out.read_text("utf-8")


def cfab_list(*entries: str, head: str = "<!-- cfab-backlog 1 -->") -> str:
    return "\n".join([head, "", *entries])


def tree_bytes(folder: Path) -> dict[str, bytes]:
    return {str(p.relative_to(folder)): p.read_bytes() for p in sorted(folder.rglob("*"))
            if p.is_file() and p.suffix != ".lock"}


def write_json(path: Path, data: Any) -> None:
    path.write_text(json.dumps(data, indent=2) + "\n", encoding="utf-8")


def gone(item: str | int, commit: str, ref: str = "src/export.py:2", **more: Any) -> dict[str, Any]:
    """A check record that says the problem is gone."""
    name = item if isinstance(item, str) else f"shop-api-{item}"
    return {"item": name, "result": "gone", "commit": commit, "evidence": [{"ref": ref, "note": "the new line"}],
            "note": "It is repaired.", **more}


def frd_naming(*names: str, requirements: list[str] | None = None, criteria: list[str] | None = None) -> str:
    """An FRD that names the items in both sections, or other ones where a test says so."""
    wanted = [f"- Fix {name}." for name in (names if requirements is None else requirements)]
    shown = [f"- {name} is gone." for name in (names if criteria is None else criteria)]
    return "\n".join(["# Export fixes", "", "## Requirements", "", *wanted, "", "## Acceptance Criteria", "", *shown, ""])


def fail_rename(monkeypatch, target: Path) -> None:
    """Make the one rename onto *target* fail; the rollback's own renames still work."""
    real = os.replace

    def failing(src, dst, *args, **kwargs):
        if str(src).endswith(".tmp") and os.fspath(dst) == str(target):
            raise OSError("disk full")
        return real(src, dst, *args, **kwargs)

    monkeypatch.setattr(os, "replace", failing)
