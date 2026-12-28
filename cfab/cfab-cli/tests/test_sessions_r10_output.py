"""The scanner over the agent's output, the answers to its questions and the status rules."""

from __future__ import annotations

import base64
import copy
import re

import pytest

from cfab_cli.sessionlib import questions, screen, typed
from cfab_cli.sessionlib.status import Status
from tests.terminal_model import Screen

ST = b"\x1b\\"
START_QUESTIONS = (b"\x1b]11;?\x1b\\\x1b]10;?\x1b\\\x1b[?u\x1b[>q\x1b]7501;?\x1b\\\x1b[?2026$p\x1b[c")
FACTS = {"background": "\x1b]11;rgb:1/2/3\x1b\\", "foreground": "\x1b]10;rgb:4/5/6\x1b\\",
         "attributes": "\x1b[?65;1;9c", "secondary": "\x1b[>41;330;0c", "version": "\x1bP>|term 1.2\x1b\\",
         "keyboard": True, "status": True, "modes": [2004, 2026]}
PASSED = {"cursor": (b"\x1b[6n", b"\x1b[3;7R"), "capability": (b"\x1bP+q544e\x1b\\", b"\x1bP1+r544e=78\x1b\\"),
          "palette": (b"\x1b]4;1;?\x1b\\", b"\x1b]4;1;rgb:1/1/1\x1b\\"),
          "graphics": (b"\x1b_Gi=31,s=1,v=1,a=q,t=d,f=24;AAAA\x1b\\", b"\x1b_Gi=31;OK\x1b\\"),
          "clipboard": (b"\x1b]52;c;?\x07", b"\x1b]52;c;aGk=\x07")}


class Line:
    """The scanner and the queue put together as the helper does, with everything they give out."""

    def __init__(self, facts=None, complete=False, window=False, size=(120, 40), pixels=(0, 0), limit=1024 * 1024):
        self.scanner = screen.Scanner(*size, pixels, limit)
        self.queue = questions.Queue()
        self.queue.set_facts(facts or {}, complete, 0)
        self.queue.set_window(window, 0)
        self.out = b""
        self.answers = b""
        self.asked = []
        self.reports = []
        self.clips = b""

    def feed(self, data, now=0.0):
        for event in self.scanner.feed(data):
            if event.kind == "ask":
                self.queue.ask(event.question, now)
            elif event.kind == "report":
                self.reports.append(event.data)
            elif event.kind == "control":
                self.clips += event.data
            else:
                self.out += event.data
        self.settle()
        return self

    def settle(self):
        self.answers += self.queue.take_answers()
        self.asked += self.queue.take_questions()

    def tick(self, now):
        self.queue.tick(now)
        self.settle()
        return self.answers

    def kept(self):
        """The finished lines and what still stands on the screen, as they would be sent."""
        if self.scanner.modes.second:
            return b""
        page = copy.deepcopy(self.scanner.page)
        for row in page.grid:
            page._finish(row)
        return b"\r\n".join(page.lines()).rstrip(b"\r\n")


def shown(restore: bytes, size=(120, 40)) -> Screen:
    fresh = Screen(*size)
    fresh.feed(restore.decode())
    return fresh


def test_R10_T1_output_passes_through():
    data = "plain \x1b[1;31mred\x1b[0m\x1b[3;4H \U0001f600 \x1b(B\x1bM\x1b[?25l".encode() + b"\xff\xfe\x9b broken \xe4\xb8"
    line = Line().feed(data)
    assert line.out == data and line.asked == [] and line.answers == b""


EVERYTHING = (b"a\x1b[?1049h\x1b[?1000;1006h" + START_QUESTIONS + b"\xe4\xb8\xad\x1b]0;title\x07"
              + b"\x1b[?1049l\x1b[?2004h\x1b[>1u\x1b=\x1b[2;10r\x1b[5 q\x1b]7501;state=working:msg=aGk=\x1b\\"
              + b"".join(asked for asked, _reply in PASSED.values()) + b"\x1b]52;c;aGk=\x07\x1b]8;;http://x\x07l\x1b]8;;\x07"
              + b"\x1b[14t\x1b[31mz\x1b[m\x1b7\x1b8\x1bP$qm\x1b\\\x1b]9;note\x07\x07" + "\U0001f600".encode() + b"end")


def _result(pieces):
    line = Line(FACTS, True, False, pixels=(1200, 800))
    status = Status(0)
    for piece in pieces:
        line.feed(piece)
    for report in line.reports:
        status.report(screen.report_body(report), 1)
    line.out += b"".join(event.data for event in line.scanner.finish())
    return (line.out, line.answers, line.clips, line.scanner.modes.restore(), status.current, line.kept())


def test_R10_T2_the_result_does_not_depend_on_the_cuts():
    whole = _result([EVERYTHING])
    assert whole[0].endswith(b"end") and whole[4]["state"] == "working"
    for cut in range(1, len(EVERYTHING)):
        assert _result([EVERYTHING[:cut], EVERYTHING[cut:]]) == whole, cut
    assert _result([bytes([byte]) for byte in EVERYTHING]) == whole


def test_R10_T3_every_mode_is_followed():
    line = Line().feed(b"\x1b[?1049h\x1b[?1000h\x1b[?1006h\x1b[?2004h\x1b[?1004h\x1b=\x1b[?2026h\x1b[?2031h\x1b[?25l"
                       b"\x1b[?7l\x1b[2;10r\x1b[6 q\x1b[>1u\x1b]11;rgb:0/0/0\x1b\\\x1b]0;T\x07")
    fresh = shown(line.scanner.modes.restore())
    assert fresh.left_on() == {"second screen", "mouse reports", "mouse form", "paste", "focus reports", "keypad",
                               "synchronised output", "light and dark reports", "cursor off", "wrapping off",
                               "scroll region", "cursor shape", "keyboard flags", "changed colours"}
    assert (fresh.region, fresh.cursor_shape, fresh.keyboard[True], fresh.title) == ((1, 9), "6", [0, 1], "T")
    assert fresh.colours == {"11"}


def test_R10_T4_a_mode_switched_off_is_not_restored():
    line = Line().feed(b"\x1b[?2004h\x1b[?1049h\x1b[?1049l\x1b[?2004l")
    assert line.scanner.modes.restore() == b""


def test_R10_T5_a_full_reset():
    line = Line().feed(b"\x1b[?1000h\x1b[?25l\x1bc")
    fresh = shown(line.scanner.modes.restore())
    assert fresh.left_on() == set()


def test_R10_T5_a_soft_reset_shows_the_cursor_and_keeps_the_mouse():
    line = Line().feed(b"\x1b[?1000h\x1b[?25l\x1b[?7l\x1b=\x1b[2;5r\x1b[!p")
    assert shown(line.scanner.modes.restore()).left_on() == {"mouse reports"}


def test_R10_T6_keyboard_flags_are_a_stack():
    modes = Line().feed(b"\x1b[>1u\x1b[>5u\x1b[<u").scanner.modes
    assert modes.flags() == 1
    line = Line().feed(b"\x1b[=3u\x1b[=4;2u\x1b[=1;3u")
    assert line.scanner.modes.flags() == 6


def test_R10_T7_the_kept_output_has_a_limit():
    data = b"".join(b"\x1b[3%dm%08d text\x1b[0m\r\n" % (number % 8, number) for number in range(140000))
    assert len(data) > 3 * 1024 * 1024
    line = Line()
    for start in range(0, len(data), 60000):
        line.feed(data[start:start + 60000])
        assert line.scanner.page.size <= 1048576
    kept = b"\r\n".join(line.scanner.history())
    assert 1048576 - 64 < len(kept) <= 1048576
    first, last = (int(re.search(rb"m(\d{8}) text", each)[1]) for each in (line.scanner.history()[0], line.scanner.history()[-1]))
    assert last == 140000 - 40 and len(line.scanner.history()) == last - first + 1


@pytest.mark.parametrize("start, rest", [("\U0001f600".encode(), b"tail"), (b"\x1b[1;31m", b"tail"),
                                         (b"\x1b]8;;http://x\x07", b"tail"), (b"\x1b]8;;http://x\x1b\\", b"tail")])
def test_R10_T8_history_starts_with_a_whole_line(start, rest):
    text = b"first " + start + rest + b"\r\n" + start + rest + b"\r\n"
    whole = Line(size=(120, 1)).feed(text).scanner.history()
    for limit in range(len(whole[1]) + 2, len(whole[0]) + len(whole[1]) + 4):
        assert Line(size=(120, 1), limit=limit).feed(text).scanner.history() == whole[1:], limit
    assert Line(size=(120, 1), limit=len(whole[1]) + 1).feed(text).scanner.history() == []


def test_R10_T9_history_has_no_effects():
    line = Line().feed(b"a\x07\x1b]9;note\x1b\\\x1b]52;c;aGk=\x07\x1b]0;t\x07\x1b]9;4;1;50\x07"
                       b"\x1b]7501;state=idle\x1b\\\x1b[3Jb")
    assert line.kept() == b"ab"


def test_R10_T10_a_hyperlink_stays_whole():
    link = b"\x1b]8;;http://x\x07link\x1b]8;;\x07"
    assert Line().feed(link).kept() == link


def test_R10_T11_output_of_a_wider_session_is_there_whole():
    line = Line()
    wide = [b"%03d " % number + b"wide " * 20 for number in range(100)]
    line.feed(b"\r\n".join(wide) + b"\r\n")
    line.scanner.resize(80, 40)
    line.feed(b"".join(b"narrow %d\r\n" % number for number in range(80)))
    assert line.scanner.history()[:100] == [each.rstrip() for each in wide]


def test_R10_T12_no_history_on_the_second_screen():
    line = Line().feed(b"before\x1b[?1049hdrawn")
    assert line.kept() == b""
    assert line.feed(b"\x1b[?1049lafter").kept() == b"beforeafter"


@pytest.mark.parametrize("piece", [4095, 65536, 3 * 1024 * 1024])
def test_R10_T13_an_endless_string_passes(piece):
    data = b"\x1b]1337;File=" + b"QUJD" * (512 * 1024) + b"\x1b\\after"
    line = Line()
    for start in range(0, len(data), piece):
        line.feed(data[start:start + piece])
    assert line.out == data
    assert line.kept() == b"after"


def test_R10_T13_a_long_clipboard_write_goes_to_the_window_in_control():
    data = b"\x1b]52;c;" + b"QUJD" * 5000 + b"\x07"
    line = Line().feed(data[:7000]).feed(data[7000:] + b"after")
    assert line.clips == data and line.out == b"after"


def test_R10_T14_the_terminals_own_replies():
    line = Line(FACTS, True).feed(b"\x1b[c\x1b[>c\x1b[>q\x1b[0c")
    assert line.answers == b"\x1b[?65;1;9c\x1b[>41;330;0c\x1bP>|term 1.2\x1b\\\x1b[?65;1;9c"


def test_R10_T15_only_the_primary_attributes_have_a_default():
    assert Line({}, True).feed(b"\x1b[>c\x1b[>q\x1b[c").answers == b"\x1b[?62;22c"


@pytest.mark.parametrize("end", [ST, b"\x07"])
def test_R10_T16_colours(end):
    line = Line(FACTS, True).feed(b"\x1b]10;?" + end + b"\x1b]11;?" + end + b"\x1b]12;?" + end)
    assert line.answers.decode() == FACTS["foreground"] + FACTS["background"]


def test_R10_T17_keyboard_flags():
    assert Line(FACTS, True).feed(b"\x1b[?u\x1b[>1u\x1b[?u").answers == b"\x1b[?0u\x1b[?1u"


def test_R10_T18_no_keyboard_protocol():
    assert Line({}, True).feed(b"\x1b[?u\x1b[5n").answers == b"\x1b[0n"


def test_R10_T19_modes():
    line = Line(FACTS, True).feed(b"\x1b[?2004h\x1b[?2004$p\x1b[?2026$p\x1b[?2031$p")
    assert line.answers == b"\x1b[?2004;1$y\x1b[?2026;2$y\x1b[?2031;0$y"


def test_R10_T20_status_support():
    assert Line().feed(b"\x1b]7501;?\x1b\\").answers == (
        b"\x1b]7501;?:states=idle,working,done,blocked,error:kinds=permission,question,auth\x1b\\")


def test_R10_T21_sizes():
    line = Line(FACTS, True, pixels=(1200, 800)).feed(b"\x1b[14t\x1b[16t\x1b[18t")
    assert line.answers == b"\x1b[4;800;1200t\x1b[6;20;10t\x1b[8;40;120t"


def test_R10_T22_no_pixels():
    assert Line(FACTS, True).feed(b"\x1b[14t\x1b[16t\x1b[5n").answers == b"\x1b[0n"


def test_R10_T23_the_whole_set_in_order():
    expected = "".join([FACTS["background"], FACTS["foreground"], "\x1b[?0u", FACTS["version"],
                        questions.STATUS_ANSWER.decode(), "\x1b[?2026;2$y", FACTS["attributes"]]).encode()
    for cut in range(len(START_QUESTIONS) + 1):
        line = Line(FACTS, True).feed(START_QUESTIONS[:cut]).feed(START_QUESTIONS[cut:])
        assert line.answers == expected and line.out == b""


def test_R10_T24_a_late_fact_holds_back_answers_only():
    line = Line().feed(b"\x1b]11;?\x1b\\text\x1b[5n")
    assert line.out == b"text" and line.answers == b""
    line.queue.set_facts({"background": FACTS["background"]}, False, 0.4)
    line.settle()
    assert line.answers.decode() == FACTS["background"] + "\x1b[0n"


def test_R10_T25_a_fact_that_never_comes():
    line = Line().feed(b"\x1b]11;?\x1b\\\x1b[c", now=0.0)
    assert line.queue.deadline() == 1.0
    assert line.tick(0.99) == b""
    assert line.tick(1.0) == b"\x1b[?62;22c"
    assert line.queue.deadline() is None


@pytest.mark.parametrize("kind", PASSED)
def test_R10_T26_a_passed_on_question_waits_its_turn(kind):
    asked, reply = PASSED[kind]
    line = Line({}, True, window=True).feed(asked + b"\x1b[5n")
    line.tick(0.3)
    assert [(question.kind, question.text) for question in line.asked] == [(kind, asked)]
    assert line.answers == b"" and line.out == b""
    line.queue.reply(reply, 0.3)
    line.settle()
    assert line.answers == reply + b"\x1b[0n"
    assert len(line.asked) == 1


def test_R10_T27_a_passed_on_question_without_a_reply():
    line = Line({}, True, window=True).feed(PASSED["palette"][0] + b"\x1b[5n")
    assert line.tick(0.99) == b""
    assert line.tick(1.0) == b"\x1b[0n"


def test_R10_T28_a_reply_after_the_wait_is_dropped():
    line = Line({}, True, window=True).feed(PASSED["palette"][0] + b"\x1b[5n")
    line.tick(1.0)
    line.queue.reply(PASSED["palette"][1], 1.1)
    line.settle()
    assert line.answers == b"\x1b[0n"


def test_R10_T29_no_window():
    line = Line({}, True).feed(b"\x1b[6n" + PASSED["palette"][0] + b"\x1b[5n")
    assert line.answers == b"\x1b[1;1R\x1b[0n" and line.asked == []


def test_R10_T29_a_window_that_leaves_is_not_waited_for():
    line = Line({}, True, window=True).feed(b"\x1b[6n\x1b[5n")
    line.queue.set_window(False, 0.1)
    line.settle()
    assert line.answers == b"\x1b[1;1R\x1b[0n"


def test_R10_T30_no_question_gets_through():
    table = START_QUESTIONS + b"\x1b[>c\x1b]12;?\x07\x1b[5n\x1b[14t\x1b[16t\x1b[18t" + b"".join(
        asked for asked, _reply in PASSED.values())
    line = Line().feed(b"a" + table + b"z")
    assert line.out == b"az" == line.kept()


REPLY_BYTES = "".join([FACTS["background"], FACTS["foreground"], "\x1b]12;rgb:0/0/0\x07", "\x1b[?0u", FACTS["version"],
                       FACTS["secondary"], "\x1b]7501;?:states=idle\x1b\\", "\x1b[?2004;2$y", "\x1b[?2026;2$y",
                       "\x1b[?2031;0$y", FACTS["attributes"]]).encode()


def _collect(pieces, now=0.0):
    reader, facts, keys = typed.Reader(), questions.Facts(0), b""
    reader.expected = set(questions.REPLIES) - questions.PASSED_ON
    for piece in pieces:
        for each in reader.feed(piece, now):
            if each.kind == "reply":
                facts.take(each.answers, each.data)
            else:
                assert each.kind == "key"
                keys += each.data
    return keys, facts


def test_R10_T31_replies_are_told_apart_from_keys():
    data = b"a" + REPLY_BYTES + b"b"
    for cut in range(len(data) + 1):
        keys, facts = _collect([data[:cut], data[cut:]])
        assert keys == b"ab" and facts.complete
        assert facts.known == {**FACTS, "cursor_colour": "\x1b]12;rgb:0/0/0\x07"}


def test_R10_T31_facts_from_a_message_are_checked():
    clean = questions.clean_facts({**FACTS, "version": "no reply", "extra": 1, "modes": [2004, "x"], "keyboard": 1})
    assert clean == {key: value for key, value in {**FACTS, "modes": [2004]}.items()
                     if key not in ("version", "keyboard")}
    assert questions.clean_facts([1]) == {}


def test_R10_T32_a_cursor_report_or_shift_f3():
    reader = typed.Reader()
    assert reader.feed(b"\x1b[1;2R", 0) == [typed.Typed("key", b"\x1b[1;2R")]
    reader.expected = {"cursor"}
    assert reader.feed(b"\x1b[1;2R", 0) == [typed.Typed("reply", b"\x1b[1;2R", "cursor")]


def test_R10_T33_the_attributes_end_the_facts():
    _keys, facts = _collect([(FACTS["background"] + FACTS["attributes"]).encode()])
    assert facts.complete
    assert set(facts.known) == {"background", "attributes"}
    late = questions.Facts(0)
    assert not late.late(0.99) and late.late(1.0) and late.complete and not late.late(1.1)


def test_R10_T34_R10_T35_a_change_of_light_and_dark():
    assert typed.Reader().feed(b"\x1b[?997;1n", 0) == [typed.Typed("passive", b"\x1b[?997;1n")]


def test_R10_T34_light_and_dark_is_passed_on_when_asked_for():
    modes = Line().feed(b"\x1b[?2031h").scanner.modes
    assert questions.wanted_by(modes, b"\x1b[?997;1n")


def test_R10_T35_light_and_dark_is_not_passed_on_otherwise():
    assert not questions.wanted_by(Line().scanner.modes, b"\x1b[?997;1n")


def _after(*bodies):
    status = Status(0)
    for number, body in enumerate(bodies, 1):
        status.report(body, number)
    return status.current


@pytest.mark.parametrize("body, word, state, kind", [
    (b"state=working", "working", "working", None), (b"state=blocked:kind=permission", "blocked", "waiting", "permission"),
    (b"state=blocked:kind=auth", "blocked", "waiting", "auth"), (b"state=idle", "idle", "idle", None),
    (b"state=done", "done", "idle", None), (b"state=error", "error", "idle", None),
    (b"state=clear", "clear", "idle", None)])
def test_R10_T36_status_words(body, word, state, kind):
    found = _after(body)
    assert (found["report"], found["state"], found["kind"], found["source"]) == (word, state, kind, "agent")


@pytest.mark.parametrize("body", [b"state=blocked", b"state=blocked:kind=coffee"])
def test_R10_T37_blocked_without_a_known_kind(body):
    assert (_after(body)["state"], _after(body)["kind"]) == ("waiting", "question")


@pytest.mark.parametrize("body", [b"state=working:id=c1", b"state", b"=working", b"state=flying", b""])
def test_R10_T38_reports_that_change_nothing(body):
    status = Status(0)
    status.report(b"state=blocked:kind=permission", 1)
    before = status.current
    assert status.report(body, 2) is False
    assert status.current is before and before["since"] == 1


def test_R10_T39_since():
    status, since = Status(0), []
    status.report(b"state=working", 5)
    for now, body in ((10, b"state=idle"), (20, b"state=done"), (30, b"state=blocked:kind=permission"),
                      (40, b"state=blocked:kind=question"), (50, b"state=blocked:kind=question")):
        status.report(body, now)
        since.append(status.current["since"])
        if now == 20:
            assert status.current["report"] == "done"
    assert since == [10, 10, 30, 40, 40]


def test_R10_T40_a_reports_text_is_kept_nowhere():
    hidden = base64.b64encode(b"MARKER")
    line = Line().feed(b"\x1b]7501;state=working:msg=" + hidden + b":title=" + hidden + b"\x1b\\")
    status = Status(0)
    assert status.report(screen.report_body(line.reports[0]), 1)
    for place in (repr(status.as_record()).encode(), line.kept()):
        assert b"MARKER" not in place and hidden not in place


def test_R10_T41_status_from_the_output():
    status = Status(0)
    seen = []
    status.output(0)
    status.output(2)
    for now in (2, 4.9, 5):
        status.tick(now)
        seen.append((status.current["state"], status.current["source"]))
    assert seen == [("working", "screen"), ("working", "screen"), ("idle", "screen")]
    assert status.current["since"] == 5 and status.deadline() is None


def test_R10_T42_the_helpers_own_redraw():
    status = Status(0)
    status.output(0)
    status.tick(3)
    before = status.current
    status.redraw_asked(10)
    assert status.output(10.1) is False
    assert status.current is before and status.deadline() is None


def test_R10_T43_waiting_is_never_guessed():
    status, seen = Status(0), set()
    status.output(0)
    for second in range(61):
        status.tick(second)
        seen.add(status.current["state"])
    assert seen == {"working", "idle"} and status.current["state"] == "idle"


def test_R10_T44_the_first_report_ends_the_guessing():
    status = Status(0)
    status.output(0)
    status.report(b"state=idle", 1)
    for second in range(2, 12):
        assert status.output(second) is False
        status.tick(second)
    assert (status.current["state"], status.current["source"]) == ("idle", "agent")


def keys(data, reader=None, now=0.0):
    return (reader or typed.Reader()).feed(data, now)


def test_input_a_lone_escape_is_held_for_a_moment():
    reader = typed.Reader()
    assert keys(b"\x1b", reader) == [] and reader.deadline() == pytest.approx(0.02)
    assert reader.tick(0.01) == []
    assert reader.tick(0.02) == [typed.Typed("key", b"\x1b")]
    assert keys(b"\x1b", reader, 1) + keys(b"[A", reader, 1.01) == [typed.Typed("key", b"\x1b[A")]
    assert keys(b"\x1bx\x1b\x1b[Aab") == [typed.Typed("key", b"\x1bx\x1b\x1b[Aab")]


def test_input_movement_and_the_wheel_are_no_act():
    for data in (b"\x1b[<35;10;5M", b"\x1b[<64;1;1M", b"\x1b[<32;1;1M", b"\x1b[M\x43!!", b"\x1b[67;2;2M"):
        assert [each.kind for each in keys(data)] == ["passive"], data
    for data in (b"\x1b[<0;10;5M", b"\x1b[<0;10;5m", b"\x1b[M !!"):
        assert [each.kind for each in keys(data)] == ["key"], data
    assert [each.kind for each in keys(b"\x1b[I\x1b[O")] == ["focus", "focus"]


def test_input_replies_nobody_waits_for_are_dropped():
    late = REPLY_BYTES + b"\x1b[4;10;10t\x1b_Gi=1;OK\x1b\\"
    assert keys(b"a" + late + b"b") == [typed.Typed("key", b"ab")]


@pytest.mark.parametrize("text", [b"\x1b[?%sh", b"\x1b[>%su", b"\x1b[=1;%su", b"\x1b[<%su", b"\x1b[?%s$p", b"\x1b[%s$p"])
def test_a_number_no_terminal_knows_passes_by(text):
    line = Line(window=True)
    for size in (10, 5000):
        line.feed(b"a" + text % (b"1" * size) + b"b")
    assert line.out.replace(text % (b"1" * 10), b"").replace(text % (b"1" * 5000), b"") == b"abab"
    assert line.scanner.modes.private == {}


@pytest.mark.parametrize("text", [b"\x1b[%su", b"\x1b[93;%su", b"\x1b[27;%s;93~", b"\x1b[27;5;%s~", b"\x1b[%s~", b"\x1b[1;%sP",
                                  b"\x1b[<%s;1;1M", b"\x1b[%s;1;1M", b"\x1b[?%s;1$y"])
def test_a_terminal_that_sends_such_a_number(text):
    for key in ("ctrl+]", "f5"):
        typed.Reader(key).feed(text % (b"1" * 5000), 0)


def test_R10_a_redraw_does_not_keep_a_session_working():
    status = Status(0.0)
    assert status.output(1.0)
    status.redraw_asked(3.5)
    assert not status.output(3.6)
    assert status.tick(4.0) and status.current["state"] == "idle"
