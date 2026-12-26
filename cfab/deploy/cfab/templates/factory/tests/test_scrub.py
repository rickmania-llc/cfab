"""scrub: credential values never reach the transcript. Every value here is made up."""

from __future__ import annotations

import base64
import html
import io
import json
import os
import re
import subprocess
import sys
from pathlib import Path
from urllib.parse import quote

import pytest

TEMPLATES_FACTORY_DIR = Path(__file__).resolve().parent.parent
PASSWORD = "Tr0ub4dor-x"
QUOTED = 'pa"ss\\word1'


def _scrub(tmp_path: Path, text, lines: list[str], env: dict[str, str]) -> subprocess.CompletedProcess:
    credentials = tmp_path / "credentials.env"
    credentials.write_text("\n".join(lines) + "\n", encoding="utf-8")
    return _pipe(credentials, text, env)


def _pipe(credentials: Path, text, env: dict[str, str]) -> subprocess.CompletedProcess:
    data = text if isinstance(text, bytes) else text.encode("utf-8")
    return subprocess.run(
        [sys.executable, "-m", "factory_bookkeeping", "scrub", "--credentials", str(credentials)],
        input=data, capture_output=True, timeout=60, cwd=TEMPLATES_FACTORY_DIR,
        env={"PATH": os.environ["PATH"], "HOME": str(credentials.parent), "CFAB_DIR": str(credentials.parent),
             "PYTHONPATH": str(TEMPLATES_FACTORY_DIR), "PYTHONDONTWRITEBYTECODE": "1", **env},
    )


def _out(result: subprocess.CompletedProcess) -> str:
    assert result.returncode == 0, result.stderr
    assert result.stderr == b""
    return result.stdout.decode("utf-8")


def _one(tmp_path: Path, text, value: str = PASSWORD, line: str | None = None) -> str:
    return _out(_scrub(tmp_path, text, [line or f"ADMIN_PASSWORD={value}"], {"ADMIN_PASSWORD": value}))


class TestForms:
    def test_R4_T1_a_value_is_replaced_by_its_bracketed_name(self, tmp_path: Path) -> None:
        assert _one(tmp_path, "login with Tr0ub4dor-x ok, retry Tr0ub4dor-x\n") == (
            "login with [ADMIN_PASSWORD] ok, retry [ADMIN_PASSWORD]\n")

    def test_R4_T2_the_json_escaped_form_is_replaced(self, tmp_path: Path) -> None:
        out = _one(tmp_path, json.dumps({"typed": QUOTED}), QUOTED, f"ADMIN_PASSWORD='{QUOTED}'")

        assert out == '{"typed": "[ADMIN_PASSWORD]"}'

    def test_R4_T3_the_url_encoded_form_is_replaced(self, tmp_path: Path) -> None:
        out = _one(tmp_path, "GET /login?p=p%40ss%20w0rd%2F1", "p@ss w0rd/1", "ADMIN_PASSWORD='p@ss w0rd/1'")

        assert out == "GET /login?p=[ADMIN_PASSWORD]"

    @pytest.mark.parametrize("encoded", ["p%40ss+w0rd%281%29", "p%40ss%20w0rd(1)", "p%40ss+w0rd(1)"])
    def test_fr11_other_url_encoders_leave_no_value(self, tmp_path: Path, encoded: str) -> None:
        assert _one(tmp_path, f"p={encoded}", "p@ss w0rd(1)", "ADMIN_PASSWORD='p@ss w0rd(1)'") == "p=[ADMIN_PASSWORD]"

    def test_fr11_a_non_ascii_value_is_replaced_in_both_json_spellings(self, tmp_path: Path) -> None:
        value = 'pä"ss-1'
        text = json.dumps(value) + json.dumps(value, ensure_ascii=False)

        assert _one(tmp_path, text, value, f"ADMIN_PASSWORD='{value}'") == '"[ADMIN_PASSWORD]""[ADMIN_PASSWORD]"'

    @pytest.mark.parametrize("encode", [
        lambda value: json.dumps(json.dumps(value)),
        lambda value: json.dumps(json.dumps(json.dumps(value))),
        lambda value: html.escape(value),
        lambda value: html.escape(value, quote=False),
        lambda value: "".join(f"&#{ord(char)};" for char in value),
        lambda value: value.replace("\\", "\\\\").replace("'", "\\'"),
        lambda value: quote(value).lower(),
        lambda value: quote(quote(value, safe=""), safe=""),
        lambda value: "".join(f"\\u{ord(char):04X}" for char in value),
    ])
    def test_fr11_an_escaped_value_is_replaced(self, tmp_path: Path, encode) -> None:
        value = "it's<4>&p\\\\w \"é"
        shell = "'" + value.replace("'", "'\\''") + "'"

        out = _one(tmp_path, f"a {encode(value)} b", value, f"ADMIN_PASSWORD={shell}")

        assert re.fullmatch(r'a [\\"]*\[ADMIN_PASSWORD\][\\"]* b', out)

    def test_fr11_a_value_outside_the_basic_plane_is_replaced(self, tmp_path: Path) -> None:
        value = "key-\U0001f511-1"

        assert _one(tmp_path, json.dumps(value) + value, value) == '"[ADMIN_PASSWORD]"[ADMIN_PASSWORD]'

    @pytest.mark.parametrize("user", ["", "a:", "ad:", "admin:"])
    @pytest.mark.parametrize("before", ["Basic ", "Basic%20", "token\\n", "x="])
    def test_fr11_a_value_inside_base64_is_replaced(self, tmp_path: Path, user: str, before: str) -> None:
        token = base64.b64encode((user + "Sup3rSecret!").encode()).decode()

        out = _one(tmp_path, f"authorization: {before}{token}\n", "Sup3rSecret!", "ADMIN_PASSWORD='Sup3rSecret!'")

        assert "[ADMIN_PASSWORD]\n" in out and token[4:] not in out

    @pytest.mark.parametrize("token", [
        base64.b64encode(b"123456789012345678").decode() + ".GaBcDe.hmac-Secret_Part-9f8e7d6c",
        "eyJhbGciOiJIUzI1NiJ9." + base64.b64encode(b'{"sub":"123456789012345678"}').decode().rstrip("=") + ".GaBc_hmac-1",
    ])
    def test_fr11_a_token_that_holds_another_value_in_base64_is_replaced_whole(self, tmp_path: Path, token) -> None:
        env = {"BOT_ID": "123456789012345678", "BOT_TOKEN": token}
        encoded = base64.b64encode(b"id:123456789012345678").decode()

        result = _scrub(tmp_path, f"fill {token} by {encoded} end", [f"{k}={v}" for k, v in env.items()], env)

        assert _out(result) == "fill [BOT_TOKEN] by [BOT_ID] end"

    def test_fr11_base64_without_a_value_is_unchanged(self, tmp_path: Path) -> None:
        text = f"{base64.b64encode(b'nothing to hide').decode()} aGVsbG8gd29ybGQ aaaaa aaaaaa aaaaaaa"

        assert _one(tmp_path, text) == text

    def test_fr11_many_backslashes_do_not_stall_the_filter(self, tmp_path: Path) -> None:
        value = "\\\\a" * 8 + "!"
        text = "\\" * 20000

        assert _one(tmp_path, text, value, f"ADMIN_PASSWORD='{value}'") == text

    def test_R4_T4_a_value_that_contains_another_is_replaced_whole(self, tmp_path: Path) -> None:
        env = {"USER_PASSWORD": "hunter22", "ADMIN_PASSWORD": "hunter22-admin"}

        result = _scrub(tmp_path, "hunter22-admin then hunter22", [f"{k}={v}" for k, v in env.items()], env)

        assert _out(result) == "[ADMIN_PASSWORD] then [USER_PASSWORD]"

    def test_R4_T5_a_value_the_shell_resolves_differently_is_replaced_in_both_forms(self, tmp_path: Path) -> None:
        out = _one(tmp_path, "typed pa$$w0rd from pa\\$\\$w0rd", "pa$$w0rd", 'ADMIN_PASSWORD="pa\\$\\$w0rd"')

        assert out == "typed [ADMIN_PASSWORD] from [ADMIN_PASSWORD]"

    def test_fr11_a_replacement_is_never_scrubbed_again(self, tmp_path: Path) -> None:
        env = {"ADMIN_PASSWORD": PASSWORD, "WORD": "PASSWORD"}

        result = _scrub(tmp_path, PASSWORD, [f"{k}={v}" for k, v in env.items()], env)

        assert _out(result) == "[ADMIN_PASSWORD]"


class TestCredentialsFile:
    def test_R4_T6_an_export_prefix_is_read(self, tmp_path: Path) -> None:
        result = _scrub(tmp_path, "Bearer tok-12345", ["export API_TOKEN=tok-12345"], {"API_TOKEN": "tok-12345"})

        assert _out(result) == "Bearer [API_TOKEN]"

    def test_R4_T7_comments_and_blank_lines_name_nothing(self, tmp_path: Path) -> None:
        lines = ["", "# OLD_PASSWORD=retired-1", f"ADMIN_PASSWORD={PASSWORD}"]

        result = _scrub(tmp_path, f"retired-1 {PASSWORD}", lines, {"ADMIN_PASSWORD": PASSWORD})

        assert _out(result) == "retired-1 [ADMIN_PASSWORD]"

    def test_R4_T8_equals_signs_and_spaces_are_read_whole(self, tmp_path: Path) -> None:
        result = _scrub(tmp_path, "abc=def== / correct horse battery",
                        ["API_TOKEN=abc=def==", 'PASSPHRASE="correct horse battery"'],
                        {"API_TOKEN": "abc=def==", "PASSPHRASE": "correct horse battery"})

        assert _out(result) == "[API_TOKEN] / [PASSPHRASE]"

    def test_fr11_a_byte_order_mark_and_windows_line_ends_hide_no_name(self, tmp_path: Path) -> None:
        credentials = tmp_path / "credentials.env"
        credentials.write_bytes(b"\xef\xbb\xbfADMIN_PASSWORD=Tr0ub4dor-x\r\n")

        assert _out(_pipe(credentials, f"typed {PASSWORD}", {"ADMIN_PASSWORD": PASSWORD + "\r"})) == (
            "typed [ADMIN_PASSWORD]")


    @pytest.mark.parametrize("line", [
        "export USERNAME=admin ADMIN_PASSWORD=Tr0ub4dor-x", "USERNAME=admin; ADMIN_PASSWORD='Tr0ub4dor-x' # note",
        "USERNAME=admin;ADMIN_PASSWORD=Tr0ub4dor-x;", "USERNAME=a#b ADMIN_PASSWORD=$'Tr0ub4dor\\x2dx'",
    ])
    def test_fr11_every_assignment_on_a_line_is_read(self, tmp_path: Path, line: str) -> None:
        env = {"USERNAME": "admin", "ADMIN_PASSWORD": PASSWORD}

        assert _out(_scrub(tmp_path, f"typed {PASSWORD}", [line], env)) == "typed [ADMIN_PASSWORD]"

    def test_fr11_the_filter_reads_a_file_as_the_shell_does(self, tmp_path: Path) -> None:
        credentials = tmp_path / "credentials.env"
        credentials.write_text("A='it is'\\''s' B=\"q\\\"uo te\"\nexport C=one\\ two\nD='top\nend-line'\n", encoding="utf-8")
        command = (f"set -a; . '{credentials}'; set +a; printf '%s|%s|%s|%s' \"$A\" \"$B\" \"$C\" \"$D\" | "
                   f"'{sys.executable}' -m factory_bookkeeping scrub --credentials '{credentials}'")

        result = subprocess.run(["bash", "-c", command], capture_output=True, timeout=60, cwd=TEMPLATES_FACTORY_DIR,
                                env={"PATH": os.environ["PATH"], "PYTHONPATH": str(TEMPLATES_FACTORY_DIR),
                                     "PYTHONDONTWRITEBYTECODE": "1"})

        assert _out(result) == "[A]|[B]|[C]|[D]"


class TestMultiLineValues:
    LINES = ("first-secret", "c2VjcmV0MTIz==", "last secret")
    VALUE = "\n".join(LINES)

    @pytest.mark.parametrize("quote", ['"', "'"])
    def test_fr11_each_line_is_replaced_where_it_is_printed_alone(self, tmp_path: Path, quote: str) -> None:
        text = "".join(f"  log | {line}\r\n" for line in self.LINES)

        assert _one(tmp_path, text, self.VALUE, f"ADMIN_PASSWORD={quote}{self.VALUE}{quote}") == (
            "  log | [ADMIN_PASSWORD]\r\n" * 3)

    @pytest.mark.parametrize("quote", ['"', "'"])
    def test_fr11_the_whole_value_is_replaced_once(self, tmp_path: Path, quote: str) -> None:
        text = self.VALUE + " " + json.dumps(self.VALUE)

        assert _one(tmp_path, text, self.VALUE, f"ADMIN_PASSWORD={quote}{self.VALUE}{quote}") == (
            '[ADMIN_PASSWORD] "[ADMIN_PASSWORD]"')


class TestBoundaries:
    def test_R4_T9_three_characters_are_left_alone(self, tmp_path: Path) -> None:
        assert _one(tmp_path, "123 rows, pin 123", "123") == "123 rows, pin 123"

    def test_R4_T10_four_characters_are_replaced(self, tmp_path: Path) -> None:
        assert _out(_scrub(tmp_path, "pin 1234", ["PIN=1234"], {"PIN": "1234"})) == "pin [PIN]"

    def test_R4_T11_an_empty_value_changes_nothing(self, tmp_path: Path) -> None:
        assert _out(_scrub(tmp_path, "abc", ["EMPTY="], {"EMPTY": ""})) == "abc"

    def test_R4_T12_a_value_is_matched_literally(self, tmp_path: Path) -> None:
        assert _one(tmp_path, "abccd1 a.c*d(1)", "a.c*d(1)") == "abccd1 [ADMIN_PASSWORD]"

    def test_R4_T13_output_without_a_credential_is_unchanged(self, tmp_path: Path) -> None:
        data = b"\xff\xfe\x00\r\nok"

        result = _scrub(tmp_path, data, [f"ADMIN_PASSWORD={PASSWORD}"], {"ADMIN_PASSWORD": PASSWORD})

        assert result.returncode == 0 and result.stdout == data

    def test_R4_T14_a_value_beside_undecodable_bytes_is_replaced(self, tmp_path: Path) -> None:
        result = _scrub(tmp_path, b"\xffTr0ub4dor-x\xfe", [f"ADMIN_PASSWORD={PASSWORD}"], {"ADMIN_PASSWORD": PASSWORD})

        assert result.returncode == 0 and result.stdout == b"\xff[ADMIN_PASSWORD]\xfe"

    def test_R4_T15_a_value_deep_in_a_large_stream_is_replaced(self, tmp_path: Path) -> None:
        assert _one(tmp_path, "a" * 65530 + PASSWORD + "b" * 65530) == (
            "a" * 65530 + "[ADMIN_PASSWORD]" + "b" * 65530)

    def test_R4_T16_empty_input_gives_empty_output(self, tmp_path: Path) -> None:
        assert _one(tmp_path, "") == ""


class TestRefusals:
    def test_R4_T17_an_unreadable_file_passes_nothing_through(self, tmp_path: Path) -> None:
        result = _pipe(tmp_path / "absent.env", "secret-looking text", {})

        printed = (result.stdout + result.stderr).decode("utf-8")
        assert result.returncode == 1
        assert len(printed.splitlines()) == 1 and "cannot be read" in printed
        assert "secret-looking" not in printed

    def _unsourced(self, tmp_path: Path) -> subprocess.CompletedProcess:
        return _scrub(tmp_path, "Tr0ub4dor-x tok-12345", [f"ADMIN_PASSWORD={PASSWORD}", "API_TOKEN=tok-12345"],
                      {"API_TOKEN": "tok-12345"})

    def test_R4_T18_a_name_missing_from_the_environment_passes_nothing_through(self, tmp_path: Path) -> None:
        result = self._unsourced(tmp_path)

        printed = (result.stdout + result.stderr).decode("utf-8")
        assert result.returncode == 1 and result.stdout == b""
        assert len(printed.splitlines()) == 1 and "not in the environment" in printed
        assert "Tr0ub" not in printed and "tok-" not in printed

    def test_R4_T19_an_error_never_holds_a_value(self, tmp_path: Path) -> None:
        result = self._unsourced(tmp_path)

        assert result.returncode == 1
        for stream in (result.stdout, result.stderr):
            assert b"Tr0ub4dor-x" not in stream and b"tok-12345" not in stream

    @pytest.mark.parametrize("lines", [
        ["export USERNAME=admin; echo ok"],
        ["declare -x ADMIN_PASSWORD=Tr0ub4dor-x"],
        [". other.env"],
        ["USERNAME=admin", "", "export ADMIN_PASSWORD"],
        ["ADMIN_PASSWORD+=Tr0ub4dor-x"],
        ["USERNAME=admin | tee log"],
        ["USERNAME='admin"],
        ['{"ADMIN_PASSWORD": "Tr0ub4dor-x"}'],
        ["# ADMIN_PASSWORD=Tr0ub4dor-x", ""],
        [""],
    ])
    def test_fr11_a_file_that_is_not_only_assignments_passes_nothing_through(self, tmp_path: Path, lines) -> None:
        result = _scrub(tmp_path, f"typed {PASSWORD}", lines, {"ADMIN_PASSWORD": PASSWORD, "USERNAME": "admin"})

        printed = (result.stdout + result.stderr).decode("utf-8")
        assert result.returncode == 1 and result.stdout == b""
        assert len(printed.splitlines()) == 1 and "nothing was passed through" in printed
        assert "Tr0ub" not in printed

    def test_fr11_a_refused_line_is_named_by_its_number(self, tmp_path: Path) -> None:
        result = _scrub(tmp_path, "x", ["KEY='first", "second'", "# note", ". other.env"], {"KEY": "first\nsecond"})

        assert result.returncode == 1 and b"line 4 of" in result.stderr

    def test_fr11_the_command_survives_an_unexpected_error(self, bookkeeping_modules, monkeypatch, capsys) -> None:
        def boom(*_args, **_kwargs):
            raise RuntimeError(PASSWORD)

        monkeypatch.setattr(bookkeeping_modules.scrub, "scrub_stream", boom)

        rc = bookkeeping_modules.main.main(["scrub", "--credentials", "x"])

        captured = capsys.readouterr()
        assert rc == 1 and captured.out == ""
        assert "RuntimeError" in captured.err and PASSWORD not in captured.err

    def test_fr11_the_stream_function_reports_its_exit_code(self, bookkeeping_modules, tmp_path: Path) -> None:
        credentials = tmp_path / "credentials.env"
        credentials.write_text(f"ADMIN_PASSWORD={PASSWORD}\n", encoding="utf-8")
        out, err = io.BytesIO(), io.StringIO()
        scrub_stream = bookkeeping_modules.scrub.scrub_stream

        assert scrub_stream(credentials, io.BytesIO(b"a Tr0ub4dor-x"), out, err, {b"ADMIN_PASSWORD": b"Tr0ub4dor-x"}) == 0
        assert out.getvalue() == b"a [ADMIN_PASSWORD]"
        assert scrub_stream(credentials, io.BytesIO(b"a Tr0ub4dor-x"), out, err, {}) == 1
        assert scrub_stream(tmp_path, io.BytesIO(b"a"), out, err, {}) == 1
        assert out.getvalue() == b"a [ADMIN_PASSWORD]"
        assert len(err.getvalue().splitlines()) == 2


class TestRunnerShapes:
    def test_R4_T20_a_fill_log_line(self, tmp_path: Path) -> None:
        assert _one(tmp_path, '  - fill("Tr0ub4dor-x") on getByLabel(\'Password\')') == (
            '  - fill("[ADMIN_PASSWORD]") on getByLabel(\'Password\')')

    def test_R4_T21_a_json_report_line_stays_valid_json(self, tmp_path: Path) -> None:
        line = json.dumps({"message": f'fill("{QUOTED}") failed'})

        out = _one(tmp_path, line, QUOTED, f"ADMIN_PASSWORD='{QUOTED}'")

        assert json.loads(out) == {"message": 'fill("[ADMIN_PASSWORD]") failed'}

    def test_R4_T22_a_page_snapshot_line(self, tmp_path: Path) -> None:
        assert _one(tmp_path, '- textbox "Password" [ref=e12]: Tr0ub4dor-x') == (
            '- textbox "Password" [ref=e12]: [ADMIN_PASSWORD]')
