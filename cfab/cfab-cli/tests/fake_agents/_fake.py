"""An agent to test with: at the terminal it behaves like the real ones, and it writes down what it saw.

Everything it can be told lies in $HOME/.fake-agent.json, everything it saw in $HOME/fake-log/<pid>.jsonl, with the
raw bytes it read and wrote beside it in <pid>.in and <pid>.out. Standard library only.
"""

import base64
import errno
import fcntl
import json
import os
import re
import resource
import select
import signal
import struct
import subprocess
import sys
import termios
import time
import tty
import unicodedata
import uuid

QUESTIONS = [
    ("background", b"\x1b]11;?\x1b\\"),
    ("foreground", b"\x1b]10;?\x1b\\"),
    ("keyboard", b"\x1b[?u"),
    ("version", b"\x1b[>q"),
    ("status", b"\x1b]7501;?\x1b\\"),
    ("synchronised", b"\x1b[?2026$p"),
    ("attributes", b"\x1b[c"),
]
REPLIES = [
    ("background", re.compile(rb"\x1b\]11;[^\x07\x1b]*(\x07|\x1b\\)")),
    ("foreground", re.compile(rb"\x1b\]10;[^\x07\x1b]*(\x07|\x1b\\)")),
    ("status", re.compile(rb"\x1b\]7501;[^\x07\x1b]*(\x07|\x1b\\)")),
    ("version", re.compile(rb"\x1bP>\|[^\x1b]*\x1b\\")),
    ("keyboard", re.compile(rb"\x1b\[\?\d+u")),
    ("synchronised", re.compile(rb"\x1b\[\?2026;\d\$y")),
    ("attributes", re.compile(rb"\x1b\[\?[\d;]*c")),
]
MODES_ON = b"\x1b[?2004h\x1b[?1004h\x1b[?1000h\x1b[?1006h\x1b[>1u\x1b[?25l"
MODES_OFF = b"\x1b[?25h\x1b[<u\x1b[?1006l\x1b[?1000l\x1b[?1004l\x1b[?2004l"
KEY = re.compile(
    rb"\x1b\[200~.*?\x1b\[201~|\x1b\[<[\d;]*[Mm]|\x1b\[[0-9;:?]*[ -/]*[@-~]|\x1bO.|\x1b[^\[O]|[^\x1b]", re.S)


class Fake:
    def __init__(self, program, *, clears_history, reports_clear, stop_code, resume_options, conversation_env, native):
        self.program = program
        self.clears_history = clears_history
        self.reports_clear = reports_clear
        self.stop_code = stop_code
        self.resume_options = resume_options
        self.conversation_env = conversation_env
        self.native = native
        self.home = os.environ["HOME"]
        self.argv = sys.argv[1:]
        self.config = self.read_json(os.path.join(self.home, ".fake-agent.json")) or {}
        logs = os.path.join(self.home, "fake-log")
        os.makedirs(logs, exist_ok=True)
        base = os.path.join(logs, str(os.getpid()))
        self.log_file = open(base + ".jsonl", "ab", buffering=0)
        self.in_file = open(base + ".in", "ab", buffering=0)
        self.out_file = open(base + ".out", "ab", buffering=0)
        self.conversation = str(uuid.uuid4())
        self.lines = []
        self.typed = ""
        self.pending = b""
        self.turns = 0
        self.given = {}
        self.asked = False
        # The tool call whose prompt stands in the terminal, and the hooks that are still running for such calls.
        self.request = None
        self.asking = []
        self.card = None
        self.prompts = []
        self.reporting = False
        self.interrupts = {b"\x03": 0, b"\x04": 0}
        self.frame = 0
        self.last_text = ""
        self.alternate = bool(self.config.get("alternate")) or "--fullscreen" in self.argv
        self.original = None

    @staticmethod
    def read_json(path):
        try:
            with open(path, encoding="utf-8") as handle:
                return json.load(handle)
        except (OSError, ValueError):
            return None

    def log(self, event, **facts):
        self.log_file.write((json.dumps({"event": event, "at": time.time(), **facts}) + "\n").encode())

    def write(self, data):
        if isinstance(data, str):
            data = data.encode("utf-8", "surrogateescape")
        self.out_file.write(data)
        while data:
            try:
                data = data[os.write(1, data):]
            except OSError as exc:
                if exc.errno != errno.EINTR:
                    raise

    def size(self):
        rows, cols, xpixel, ypixel = struct.unpack("HHHH", fcntl.ioctl(0, termios.TIOCGWINSZ, b"\0" * 8))
        return cols, rows, xpixel, ypixel

    def main(self):
        self.log("start", argv=self.argv, cwd=os.getcwd(), pid=os.getpid(), parent=os.getppid(),
                 env=self.first_environment(), umask=self.umask(), size=self.size(),
                 limits={name: resource.getrlimit(getattr(resource, name))
                         for name in ("RLIMIT_NOFILE", "RLIMIT_CORE", "RLIMIT_CPU")},
                 nice=os.getpriority(os.PRIO_PROCESS, 0), files=self.open_files(), session=os.getsid(0),
                 group=os.getpgrp(), foreground=os.tcgetpgrp(0), ignored=self.ignored_signals(),
                 settings=self.settings_text())
        self.original = termios.tcgetattr(0)
        self.read_conversation()
        for name in self.config.get("ignore", []):
            signal.signal(getattr(signal, name), signal.SIG_IGN)
        if "SIGTERM" not in self.config.get("ignore", []):
            signal.signal(signal.SIGTERM, self.on_stop)
        if self.config.get("note_hangup"):
            signal.signal(signal.SIGHUP, self.on_hangup)
        signal.signal(signal.SIGWINCH, lambda *_: None)
        self.wake_read, self.wake_write = os.pipe()
        os.set_blocking(self.wake_write, False)
        signal.set_wakeup_fd(self.wake_write, warn_on_full_buffer=False)
        self.raw()
        self.write(b"".join(question for _name, question in QUESTIONS))
        self.take_replies()
        self.modes_on()
        self.keep_session_file()
        self.run_hooks("SessionStart", source="startup")
        self.redraw(first=True)
        self.report("idle")
        self.log("ready")
        self.loop()

    @staticmethod
    def first_environment():
        with open("/proc/self/environ", "rb") as handle:
            pairs = [part.split(b"=", 1) for part in handle.read().split(b"\0") if b"=" in part]
        return {os.fsdecode(name): os.fsdecode(value) for name, value in pairs}

    @staticmethod
    def umask():
        old = os.umask(0)
        os.umask(old)
        return old

    @staticmethod
    def open_files():
        found = {}
        for name in os.listdir("/proc/self/fd"):
            try:
                found[name] = os.readlink("/proc/self/fd/" + name)
            except OSError:
                pass
        return {name: target for name, target in found.items() if "/fake-log/" not in target and "/proc/" not in target}

    @staticmethod
    def ignored_signals():
        with open("/proc/self/status", encoding="ascii", errors="replace") as handle:
            line = next(each for each in handle if each.startswith("SigIgn:"))
        mask = int(line.split()[1], 16)
        return [number for number in range(1, 32) if mask >> (number - 1) & 1]

    @staticmethod
    def settings_text():
        found = termios.tcgetattr(0)
        return repr(found[:6] + [[bytes(c) if isinstance(c, bytes) else c for c in found[6]]])

    def read_conversation(self):
        for index, part in enumerate(self.argv):
            name, equals, value = part.partition("=")
            if name not in self.resume_options:
                continue
            wanted = value if equals else (self.argv[index + 1:] or [None])[0]
            if not wanted or wanted.startswith("-"):
                continue
            kept = self.read_json(self.conversation_path(wanted))
            if kept is None:
                self.write(f"No conversation found with session ID: {wanted}\r\n")
                self.log("exit", code=1)
                sys.exit(1)
            self.lines = kept
            if "--fork-session" not in self.argv:
                self.conversation = wanted
        self.save_conversation()

    def conversation_path(self, name):
        folder = os.path.join(self.home, "fake-conversations", self.program)
        os.makedirs(folder, exist_ok=True)
        return os.path.join(folder, name + ".json")

    def save_conversation(self):
        with open(self.conversation_path(self.conversation), "w", encoding="utf-8") as handle:
            json.dump(self.lines, handle)

    def keep_session_file(self, remove=False):
        if not self.reports_clear:
            return
        folder = os.path.join(self.home, ".claude", "sessions")
        path = os.path.join(folder, f"{os.getpid()}.json")
        if remove:
            if os.path.exists(path):
                os.unlink(path)
            return
        os.makedirs(folder, exist_ok=True)
        with open(path, "w", encoding="utf-8") as handle:
            json.dump({"pid": os.getpid(), "sessionId": self.conversation, "cwd": os.getcwd(), **self.given}, handle)

    def raw(self):
        tty.setraw(0, termios.TCSANOW)

    def modes_on(self):
        wanted = MODES_ON.replace(b"\x1b[?1004h", b"") if self.config.get("never_asks_focus") else MODES_ON
        self.write(b"\x1b[?1049h" * self.alternate + wanted)

    def modes_off(self):
        self.write(MODES_OFF + b"\x1b[?1049l" * self.alternate)

    def take_replies(self):
        """Match replies until the one to the last question; what is no reply is typed text."""
        end = time.monotonic() + self.config.get("patience", 5)
        rest = b""
        while time.monotonic() < end:
            data = self.read(0.05)
            if data is None:
                continue
            rest += data
            while rest:
                name, match = next(((name, found) for name, form in REPLIES if (found := form.match(rest))),
                                   (None, None))
                if name is None:
                    index = rest.find(b"\x1b", 1)
                    if rest[0] == 0x1b and index < 0:
                        break
                    index = len(rest) if index < 0 else index
                    self.pending += rest[:index]
                    rest = rest[index:]
                    continue
                self.log("reply", question=name, data=match.group().hex())
                rest = rest[match.end():]
                if name == "status":
                    # The real agents take no other form for a yes.
                    self.reporting = match.group().startswith(b"\x1b]7501;?:states=")
                if name == "attributes":
                    self.pending += rest
                    return
        self.pending += rest
        self.log("no_end_marker")

    def read(self, timeout=None):
        """What was typed, None when nothing came in time; an empty wait also ends on a signal."""
        ready, _, _ = select.select([0, self.wake_read, *(each["out"] for each in self.asking)], [], [], timeout)
        for each in [each for each in self.asking if each["out"] in ready]:
            self.hook_said(each)
        if self.wake_read in ready and signal.SIGWINCH in os.read(self.wake_read, 100) and self.frame:
            self.redraw()
        if 0 not in ready:
            return None
        try:
            data = os.read(0, 65536)
        except OSError:
            data = b""
        if not data:
            self.log("exit", code=1, why="end of input")
            os._exit(1)
        self.in_file.write(data)
        return data

    def frame_lines(self):
        cols, rows, _, _ = self.size()
        return [f"[{cols}x{rows}]"[:cols], ("> " + (self.typed or self.config.get("suggestion", "")))[:max(1, cols - 1)]]

    @property
    def in_place(self):
        """Whether it draws as Claude Code does, which leaves the cursor below the prompt."""
        return not (self.clears_history or self.alternate or self.config.get("clears_screen"))

    def prompt(self):
        return "\r\n".join(self.frame_lines()) + "\r\n" * self.in_place

    def visible(self):
        cols, rows, _, _ = self.size()
        folded = [line[start:start + cols] for line in self.lines for start in range(0, max(1, len(line)), cols)]
        return folded[-max(0, rows - 2):] if rows > 2 else []

    def redraw(self, first=False):
        """A complete picture for the present size, as the agents make it after a resize."""
        self.frame += 1
        frame = self.frame_lines()
        cols, rows, _, _ = self.size()
        if first and not self.alternate:
            self.write("".join(line + "\r\n" for line in self.lines) + self.prompt())
        elif self.clears_history and not self.alternate:
            self.write("\x1b[2J\x1b[3J\x1b[H" + "".join(line + "\r\n" for line in self.lines) + "\r\n".join(frame))
        elif not self.in_place:
            self.write("\x1b[H\x1b[2J" + "\x1b[m" * (self.config.get("picture", 0) // 3)
                       + "\r\n".join([*self.visible(), *frame]))
        else:
            self.redraw_in_place(rows, [*self.visible(), *frame])
        self.log("drawn", cols=cols, rows=rows)

    def redraw_in_place(self, rows, lines):
        """Every row is erased on its own, and nothing may scroll, so one row is left for the last line end."""
        drawn = "".join(line + "\r\r\n" for line in lines[-(rows - 1):]) if rows > 1 else lines[-1]
        self.write("\x1b[H" + "\x1b[2K\x1b[1B" * rows + "\x1b[H" + drawn)

    def show(self, *added):
        """Print lines above the prompt, or only the prompt again."""
        self.lines += added
        if self.alternate:
            self.write("\x1b[H\x1b[2J" + "\r\n".join([*self.visible(), *self.frame_lines()]))
        else:
            up = "\x1b[A" * (2 if self.in_place else 1)
            self.write("\r" + up + "\x1b[J" + "".join(line + "\r\n" for line in added) + self.prompt())
        if added:
            self.save_conversation()

    def report(self, state, extra=""):
        if self.reporting and not self.config.get("mute"):
            self.write(f"\x1b]7501;state={state}{extra}\x1b\\")

    def manifests(self, tool=None):
        """The hook commands of every plugin, each with the folder it runs in and the format of its input."""
        if self.reports_clear:
            root = os.path.join(self.home, ".claude", "skills")
            for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
                folder = os.path.join(root, name)
                if os.path.exists(os.path.join(folder, ".claude-plugin", "plugin.json")):
                    found = self.read_json(os.path.join(folder, "hooks", "hooks.json")) or {}
                    for event, groups in found.get("hooks", {}).items():
                        for group in groups:
                            if group.get("matcher") and not re.fullmatch(group["matcher"], tool or ""):
                                continue
                            for hook in group["hooks"]:
                                yield event, hook, folder, "claude"
            return
        config = os.environ.get("GEMINI_CONFIG_DIR") or os.path.join(self.home, ".gemini", "config")
        root = os.path.join(config, "plugins")
        for name in sorted(os.listdir(root)) if os.path.isdir(root) else []:
            folder = os.path.join(root, name)
            plugin = self.read_json(os.path.join(folder, "plugin.json"))
            found = self.read_json(os.path.join(folder, "hooks.json"))
            if plugin is None or found is None:
                continue
            if "agent-plugins" in plugin.get("$schema", ""):
                for event, hooks in found["hooks"].items():
                    for hook in hooks:
                        yield event, hook, folder, "1.1"
            else:
                for group in found.values():
                    for event, entries in group.items():
                        for entry in entries if isinstance(entries, list) else []:
                            if entry.get("matcher") and not re.fullmatch(entry["matcher"], tool or ""):
                                continue
                            # Only the events around a tool have a matcher, and their hooks one level deeper.
                            for hook in entry.get("hooks", [] if "matcher" in entry else [entry]):
                                yield event, hook, folder, "native"

    def run_hooks(self, event, prompt=None, source=None, number=0):
        """Run what the deployed manifests name for *event*; the text of a refusal, or None."""
        refused = None
        for name, hook, folder, form in self.manifests():
            if name != event or form in self.config.get("no_hooks", []):
                continue
            if form == "native":
                given = {"hookEventName": event, "conversationId": self.conversation, "cwd": os.getcwd(),
                         "workspacePaths": [os.getcwd()], "invocationNum": number, "lastUserInput": prompt or ""}
            else:
                given = {"hook_event_name": event, "session_id": self.conversation, "cwd": os.getcwd()}
                if prompt is not None:
                    given["prompt"] = prompt
                if source is not None:
                    given["reason" if event == "SessionEnd" else "source"] = source
            command = self.command_of(hook, folder)
            whole = " ".join(command) if form == "claude" and "args" not in hook else command
            started = time.monotonic()
            try:
                done = subprocess.run(whole, shell=isinstance(whole, str), input=json.dumps(given).encode(),
                                      capture_output=True, timeout=hook.get("timeout", 5), cwd=folder,
                                      env={**os.environ, self.conversation_env: self.conversation})
            except (OSError, subprocess.TimeoutExpired) as exc:
                self.log("hook", name=event, form=form, error=str(exc))
                continue
            out = done.stdout.decode("utf-8", "replace")
            self.log("hook", name=event, form=form, code=done.returncode, out=out,
                     err=done.stderr.decode("utf-8", "replace"), took=time.monotonic() - started)
            refused = self.refusal(out, form) or refused
        return refused

    @staticmethod
    def command_of(hook, folder):
        command = [*(hook["command"].split(" ") if hook["command"].startswith("./") else [hook["command"]]),
                   *hook.get("args", [])]
        if command[0].startswith("./"):
            command[0] = os.path.join(folder, command[0])
        return command

    @staticmethod
    def refusal(out, form):
        try:
            answer = json.loads(out)
        except ValueError:
            return None
        if form == "claude" and answer.get("decision") == "block":
            return answer.get("reason") or ""
        if form == "1.1" and answer.get("decision") == "deny":
            return answer.get("reason") or ""
        if form == "native" and answer.get("terminationBehavior") == "terminate":
            return " ".join(step["errorMessage"]["userMessage"] for step in answer.get("injectSteps", [])
                            if "errorMessage" in step)
        return None

    def loop(self):
        while True:
            data, self.pending = self.pending, b""
            if not data:
                data = self.read(max(0, self.later[0] - time.monotonic()) if self.later else None)
                if data is None:
                    if self.later and time.monotonic() >= self.later[0]:
                        line, self.later = self.later[1], None
                        self.enter(line)
                    continue
            position = 0
            while position < len(data):
                if data.startswith(b"\x1b[200~", position) and b"\x1b[201~" not in data[position:]:
                    break
                match = KEY.match(data, position)
                if match is None:
                    break
                self.key(match.group())
                position = match.end()
            rest = data[position:]
            if rest:
                more = self.read(0.05 if not rest.startswith(b"\x1b[200~") else 5)
                if more is None:
                    self.key(rest)
                else:
                    self.pending = rest + more

    def key(self, data):
        if self.card is not None:
            if data[:1] != b"\x1b" or data == b"\x1b":
                self.card.key(data)
            return
        if self.request is not None:
            self.prompt_key(data)
            return
        if self.asked:
            if data.startswith((b"\x1b[I", b"\x1b[O", b"\x1b[<")):
                return
            self.asked = False
            self.log("answer", key=data.hex())
            self.report("working")
            self.show(f"answered with {data.hex()}")
            self.report("idle")
            return
        if data.startswith(b"\x1b[200~"):
            text = data[6:-6].decode("utf-8", "replace")
            self.log("paste", length=len(text))
            self.typed += text if len(text) < 200 and "\n" not in text else f"[{len(text)} pasted]"
            self.show()
        elif data in self.interrupts:
            self.interrupts[data] += 1
            if self.interrupts[data] > 1:
                self.leave(0)
        elif data in (b"\r", b"\n"):
            text, self.typed = self.typed, ""
            self.interrupts = dict.fromkeys(self.interrupts, 0)
            self.enter(text)
        elif data == b"\x7f":
            self.typed = self.typed[:-1]
            self.show()
        elif data == b"\x1a":
            self.suspend()
        elif data == b"\x15":
            self.typed = ""
            self.show()
        elif len(data) == 1 and data[0] >= 0x80:
            self.typed += data.decode("latin-1")
            self.show()
        elif len(data) == 1 and data >= b" ":
            self.typed += data.decode()
            self.show()
            if data == b"x" and self.config.get("asks_on_x"):
                cols, rows, _, _ = self.size()
                self.log("asks", cols=cols, rows=rows)
                self.write(b"\x1b]11;?\x1b\\")
        else:
            self.log("sequence", key=data.hex())

    def enter(self, text):
        self.log("line", text=text)
        word, _, rest = text.partition(" ")
        known = getattr(self, "do_" + word.lstrip("/"), None) if word in (
            "/clear", "/exit", "/rename", "/guess", "ask", "run", "flood", "suspend", "split", "crash", "raw", "again", "mute", "lines", "later",
            "permission", "event", "call") else None
        if known:
            known(rest)
            return
        self.last_text = text
        self.turn(text)

    def turn(self, text):
        """One turn, unless a hook stops the message before it."""
        refused = self.run_hooks("UserPromptSubmit", prompt=text)
        if refused is None and self.native:
            refused = self.run_hooks("PreInvocation", prompt=text)
        if refused is not None:
            self.log("refused", text=refused)
            self.show(refused)
            return
        self.turns += 1
        self.typed = self.config.get("left_in_prompt", "")
        self.log("turn", number=self.turns, text=text)
        self.report("working")
        self.show(f"you: {text}", f"answer {self.turns}: {text[::-1]}")
        if self.native:
            self.run_hooks("PreInvocation", prompt=text, number=1)
        self.report("done")
        self.report("idle")

    def do_again(self, _rest):
        """A turn the agent starts by itself, which repeats the last message to the native hooks."""
        self.run_hooks("PreInvocation", prompt=self.last_text)
        self.turns += 1
        self.log("turn", number=self.turns, text="")
        self.show("went on by itself")

    def do_mute(self, _rest):
        self.config["mute"] = True

    def do_clear(self, _rest):
        self.run_hooks("SessionEnd", source="clear")
        self.conversation = str(uuid.uuid4())
        self.lines = []
        self.save_conversation()
        self.keep_session_file()
        self.run_hooks("SessionStart", source="clear")
        self.write("\x1b[H\x1b[2J\x1b[3J" + self.prompt())
        self.log("cleared", conversation=self.conversation)

    def do_rename(self, name, source="user"):
        self.given = {"name": name, "nameSource": source} if name else {}
        self.keep_session_file()
        self.log("renamed", name=name)
        self.show(f"renamed to {name}")

    def do_guess(self, name):
        """The name Claude makes up from the conversation when the user gave none."""
        self.do_rename(name, "auto")

    def do_exit(self, _rest):
        self.leave(0)

    def do_ask(self, _rest):
        self.asked = True
        self.report("blocked", ":kind=permission")
        self.show("Do you want to allow this? (y/n)")
        self.log("asked")

    def do_event(self, path):
        """Run the hooks for an event read from a file, with the common fields filled in."""
        given = {"session_id": self.conversation, "cwd": os.getcwd(), **self.read_json(path)}
        codes = []
        for name, hook, folder, _form in self.manifests(given.get("tool_name") or given.get("toolCall", {}).get("name")):
            if name == (given.get("hook_event_name") or given.get("hookEventName")):
                begun = time.monotonic()
                done = subprocess.run(self.command_of(hook, folder), input=json.dumps(given).encode(), cwd=folder,
                                      capture_output=True, env={**os.environ, self.conversation_env: self.conversation})
                codes.append([done.returncode, done.stdout.decode(), done.stderr.decode(), time.monotonic() - begun])
        self.log("told", name=given.get("hook_event_name") or given["hookEventName"], codes=codes)

    def do_call(self, path):
        """A tool call of an agent that shows a card and takes keys only: its hook, then its report and the card."""
        self.card = Card(self, self.read_json(path))
        self.card.begin()

    def do_permission(self, path):
        """A tool call that needs the user, read from a file: its prompt and its hook at the same time, as measured.

        A helper agent in the background shows and reports nothing while its hook runs.
        """
        call = self.read_json(path)
        if call.get("more", {}).get("agent_id"):
            self.start_asking({"session_id": self.conversation, "cwd": os.getcwd(),
                               "hook_event_name": "PermissionRequest", "tool_name": call["tool"],
                               "tool_input": call["input"], **call["more"]})
            self.asking[-1]["prompt_after"] = call.get("prompt_after", 0.2)
            return
        kind = "question" if call["tool"] == "AskUserQuestion" else "permission"
        given = {"session_id": self.conversation, "transcript_path": os.path.join(self.home, "none.jsonl"),
                 "cwd": os.getcwd(), "permission_mode": "default", "hook_event_name": "PermissionRequest",
                 "tool_name": call["tool"], "tool_input": call["input"], **call.get("more", {})}
        self.report("working")
        if call.get("report_first"):
            self.report("blocked", ":kind=" + kind)
            time.sleep(call.get("gap", 0))
        self.start_asking(given)
        self.show(f"Do you want this? {call['tool']}", "1. Yes", "2. No")
        self.request = given
        if not call.get("report_first"):
            time.sleep(call.get("gap", 0))
            if not call.get("mute"):
                self.report("blocked", ":kind=" + kind)
        self.log("asked", tool=call["tool"])

    def start_asking(self, given):
        for name, hook, folder, _form in self.manifests():
            if name != given["hook_event_name"]:
                continue
            process = subprocess.Popen([hook["command"], *hook["args"]], stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                       stderr=subprocess.PIPE, cwd=folder,
                                       env={**os.environ, self.conversation_env: self.conversation})
            process.stdin.write(json.dumps(given).encode())
            process.stdin.close()
            self.asking.append({"process": process, "out": process.stdout, "said": b"", "given": given})
            self.log("asking", pid=process.pid)

    def hook_said(self, each):
        """The hook of a request printed something or ended. Its decision counts only while the prompt stands."""
        data = os.read(each["out"].fileno(), 65536)
        each["said"] += data
        if data:
            return
        self.asking.remove(each)
        out = each["said"].decode()
        self.log("hook ended", pid=each["process"].pid, out=out, code=each["process"].wait(),
                 err=each["process"].stderr.read().decode())
        if "prompt_after" in each:
            if out:
                self.log("settled", by="hook", agent=each["given"]["agent_id"],
                         behavior=json.loads(out)["hookSpecificOutput"]["decision"]["behavior"])
            elif each["prompt_after"] is not None:
                time.sleep(each["prompt_after"])
                self.prompts.append(each["given"])
                self.next_prompt()
        elif out and self.request is each["given"]:
            self.settle("hook", json.loads(out)["hookSpecificOutput"]["decision"]["behavior"])

    def next_prompt(self):
        if self.prompts and self.request is None:
            self.request = self.prompts.pop(0)
            self.show(f"Do you want this? {self.request['agent_id']}", "1. Yes", "2. No")
            self.report("blocked", ":kind=permission")

    def prompt_key(self, data):
        if data == b"\x1b":
            self.request = None
            self.log("interrupted")
            self.show("Interrupted")
            self.report("idle")
        elif data in (b"1", b"2"):
            self.settle("key", "allow" if data == b"1" else "deny")

    def settle(self, by, behavior):
        agent, self.request = self.request.get("agent_id"), None
        self.log("settled", by=by, behavior=behavior, agent=agent)
        self.report("working")
        if agent:
            self.next_prompt()
            return
        self.show(f"{behavior} by {by}")
        self.report("done")
        self.report("idle")

    def do_run(self, command):
        done = subprocess.run(command, shell=True, stdin=subprocess.DEVNULL, capture_output=True,
                              env={**os.environ, self.conversation_env: self.conversation})
        out = done.stdout.decode("utf-8", "replace")
        self.log("ran", command=command, code=done.returncode, out=out, err=done.stderr.decode("utf-8", "replace"))
        self.show(f"ran it: {done.returncode}")

    def do_flood(self, count):
        """Numbered lines of 64 bytes, so a test can tell what is missing."""
        lines = int(count) // 64
        self.report("working")
        for start in range(0, lines, 256):
            self.write("".join(f"{number:010d} {'x' * 51}\r\n" for number in range(start, min(lines, start + 256))))
        self.show("the flood is over")
        self.report("idle")
        self.log("flooded", lines=lines)

    later = None

    def do_later(self, rest):
        """Act on a line some seconds from now, when the window it was typed in may be gone."""
        seconds, line = rest.split(" ", 1)
        self.later = time.monotonic() + float(seconds), line
        self.log("later")

    def do_lines(self, rest):
        """Numbered lines of the conversation, which a redraw brings back like every other."""
        first, last = map(int, rest.split())
        self.show(*(f"line {number:04d}" + self.config.get("line_text", "") for number in range(first, last + 1)))
        self.log("wrote", data=rest)

    def do_suspend(self, _rest):
        self.suspend()

    def suspend(self):
        self.modes_off()
        termios.tcsetattr(0, termios.TCSANOW, self.original)
        self.log("suspending")
        signal.signal(signal.SIGTSTP, signal.SIG_DFL)
        os.kill(os.getpid(), signal.SIGTSTP)
        self.log("continued")
        self.raw()
        self.modes_on()
        self.redraw()

    def do_split(self, _rest):
        """Colour, a title and a wide character, one byte at a time."""
        for byte in "\x1b[31mred\x1b[0m\x1b]0;a title\x07\u4e2d\r\n".encode():
            self.write(bytes([byte]))
            time.sleep(0.001)
        self.show("split it")

    def do_raw(self, rest):
        self.write(bytes.fromhex(rest))
        self.log("wrote", data=rest)

    def do_crash(self, code):
        self.leave(int(code or 1), hooks=False)

    def on_stop(self, *_):
        self.log("told to stop")
        self.leave(self.stop_code)

    def on_hangup(self, *_):
        self.log("hung up")
        os._exit(129)

    def leave(self, code, hooks=True):
        if hooks:
            self.run_hooks("SessionEnd", source="prompt_input_exit")
        self.keep_session_file(remove=True)
        if not self.config.get("leaves_modes"):
            self.modes_off()
        self.write(f"\r\n{self.config.get('last_words', 'bye')}\r\n")
        termios.tcsetattr(0, termios.TCSANOW, self.original)
        self.log("exit", code=code)
        os._exit(code)


class Card:
    """The card of a tool call as it was measured. *how* changes it: what it shows, and what it does with a key."""

    def __init__(self, fake, how):
        self.fake, self.how = fake, how
        self.name, self.args = how["name"], how["args"]
        self.questions = self.args.get("questions", [])
        self.at, self.ticked, self.own, self.answers = 0, set(), None, []
        self.submitting = False

    def begin(self):
        fake, how = self.fake, self.how
        if how.get("working", True):
            fake.report("working")
        kind = "question" if self.questions else "permission"
        message = how.get("msg") or (self.questions[0]["question"] if self.questions
                                     else "Approve Bash: " + self.args.get("CommandLine", ""))
        report = lambda: fake.report("blocked", f":kind={kind}:app=antigravity:msg="  # noqa: E731
                                     + base64.b64encode(message.encode()).decode())
        given = {"hookEventName": "PreToolUse", "conversationId": fake.conversation,
                 "rootConversationId": fake.conversation, "cwd": os.getcwd(), "workspacePaths": [os.getcwd()],
                 "toolCall": {"id": "call_1", "name": self.name, "args": self.args}}
        if how.get("report_first"):
            report()
            time.sleep(0.2)
        for _event, hook, folder, _form in (each for each in fake.manifests(self.name) if each[0] == "PreToolUse"):
            done = subprocess.run(fake.command_of(hook, folder), input=json.dumps(given).encode(), cwd=folder,
                                  capture_output=True)
            fake.log("called", out=done.stdout.decode(), err=done.stderr.decode(), code=done.returncode)
        self.draw()
        if not how.get("report_first"):
            report()
        fake.log("asked", tool=self.name)
        if how.get("gone"):
            # The card stands there still, but no key reaches it any more.
            fake.card = None

    def lines(self):
        """The card without a frame, one entry for each line before it is broken."""
        if not self.questions:
            return ["Command", "Requesting permission for:", "   " + self.args.get("CommandLine", ""),
                    "Run this command?", "> 1. Yes, run command", "  2. Yes, and always allow in this conversation",
                    "  3. Yes, and always allow", "  4. No, cancel", "  tab Amend"]
        if self.submitting:
            return ["Review your answers", "> Submit"]
        asked = self.questions[self.at]
        found = [f"Question {self.at + 1}/{len(self.questions)}: {asked['question']}"]
        for number, option in enumerate(self.how.get("shown", asked["options"]), 1):
            tick = f"[{'x' if number in self.ticked else ' '}] " if asked.get("is_multi_select") else ""
            found.append(f"{'>' if number == 1 else ' '} {number}. {tick}{option}")
        found.append(f"  {len(asked['options']) + 1}. Write-in...")
        return found + (["Your answer:", self.own, "enter Submit"] if self.own is not None else ["enter Select"])

    def draw(self):
        cols, rows, _x, _y = self.fake.size()
        frame, inner = self.how.get("frame", ""), cols - 1 - 4 * bool(self.how.get("frame"))
        broken = []
        for line in self.lines():
            part = ""
            for char in line:
                if width(part + char) > inner:
                    broken.append(part)
                    part = ""
                part += char
            broken.append(part)
        if frame:
            broken = [f"{frame} {line}{' ' * (inner - width(line))} {frame}" for line in broken]
        self.fake.write("\x1b[H\x1b[2J" + "\r\n".join(broken[-rows:]))
        self.fake.log("card", at=self.at, ticked=sorted(self.ticked), own=self.own)

    def key(self, data):
        fake = self.fake
        text = data.decode("utf-8", "replace")
        if self.how.get("frozen"):
            fake.log("ignored", key=data.hex())
        elif data == b"\x1b":
            self.end("denied")
        elif not self.questions:
            if text in "14":
                self.end("allowed" if text == "1" else "denied")
        elif self.submitting:
            if text == "\r":
                self.end("answered")
        elif self.own is not None:
            if text == "\r":
                self.next(self.own)
            else:
                # Every byte of a character comes as a key of its own here.
                self.typed = getattr(self, "typed", b"") + data
                self.own = self.typed.decode("utf-8", "ignore")
                self.draw()
        else:
            self.choose(text)

    def choose(self, text):
        asked = self.questions[self.at]
        several, last = asked.get("is_multi_select"), len(asked["options"]) + 1
        if text == "\r":
            self.next([asked["options"][number - 1] for number in sorted(self.ticked)])
        elif not text.isdigit() or not 0 < int(text) <= last:
            return
        elif int(text) == last:
            self.own = ""
            self.draw()
        elif self.how.get("other_after"):
            self.questions = [{"question": self.how["other_after"], "options": ["Yes", "No"]}]
            self.draw()
        elif several:
            self.ticked ^= {int(text)}
            self.draw()
        else:
            self.next(asked["options"][int(text) - 1])

    def next(self, answer):
        self.answers.append(answer)
        self.at, self.ticked, self.own, self.typed = self.at + 1, set(), None, b""
        if self.at == len(self.questions):
            if self.how.get("submit"):
                self.submitting = True
                self.draw()
            else:
                self.end("answered")
        else:
            self.draw()

    def end(self, how):
        fake, fake.card = self.fake, None
        fake.log("card ended", how=how, answers=self.answers)
        fake.report("working")
        fake.redraw()
        fake.report("idle")


def width(text):
    return sum(2 if unicodedata.east_asian_width(char) in "WF" else 1 for char in text)


def print_version(program):
    logs = os.path.join(os.environ["HOME"], "fake-log")
    os.makedirs(logs, exist_ok=True)
    with open(os.path.join(logs, f"{os.getpid()}.jsonl"), "w", encoding="utf-8") as handle:
        handle.write(json.dumps({"event": "start", "at": time.time(), "argv": sys.argv[1:], "pid": os.getpid(),
                                 "parent": os.getppid(), "env": Fake.first_environment()}) + "\n")
    print(f"2.1.278 (fake {program})")


def run(**facts):
    if "--version" in sys.argv[1:]:
        print_version(facts["program"])
        return
    if any(part in ("-p", "--print") for part in sys.argv[1:]) or not os.isatty(0):
        # Print mode: one answer, no terminal, and a command can still be run from it.
        logs = os.path.join(os.environ["HOME"], "fake-log")
        os.makedirs(logs, exist_ok=True)
        asked = next((part for part in sys.argv[1:] if part.startswith("run ")), None)
        with open(os.path.join(logs, f"{os.getpid()}.jsonl"), "w", encoding="utf-8") as handle:
            handle.write(json.dumps({"event": "printed", "argv": sys.argv[1:], "env": Fake.first_environment(),
                                     "pid": os.getpid(), "parent": os.getppid()}) + "\n")
        if asked:
            sys.exit(subprocess.run(asked[4:], shell=True, env={**os.environ, facts["conversation_env"]: "printed"})
                     .returncode)
        print("printed", *sys.argv[1:])
        return
    Fake(**facts).main()
