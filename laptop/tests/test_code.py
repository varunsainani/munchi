"""Writing code: the right file, shown in the editor, never over somebody's own work, and never started."""

import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer
from pathlib import Path

import pytest

from munchi import host
from munchi.actions import apps, code
from munchi.actions.code import file_name
from munchi.actions.core import Failed
from munchi.brain import Brain, only_code
from munchi.config import Settings
from munchi.rules import not_ours
from munchi.runner import as_meant
from test_memory import Desk
from test_runner import last, munchi  # noqa: F401

EDITOR = "code code"


@pytest.fixture
def studio(munchi, monkeypatch, tmp_path):  # noqa: F811
    """A pretend VS Code. A title says which file is on show, and a dot in front that it isn't saved."""
    monkeypatch.setattr(Path, "home", lambda: tmp_path)
    desk = munchi.desktop = Desk()
    desk.framed = desk.answers = lambda wid: True
    desk.activate = lambda wid: setattr(desk, "front", wid)
    munchi.started, munchi.asked, munchi.typed = [], [], {}
    munchi.writes = ["print('hello')\n"]

    def launch(*command):
        munchi.started.append(command)
        name = Path(command[-1]).name
        if "--reuse-window" in command:
            desk.open[desk.front] = type(desk.open[desk.front])(desk.front, f"{name} - Visual Studio Code", EDITOR, 5)
        else:
            desk.add(f"{name} - Visual Studio Code", EDITOR if "code" in command[0] else "chrome", 5)

    def keys(which):
        if which == "ctrl+s":
            for path, words in munchi.typed.items():
                path.write_text(words)
            desk.open[desk.front] = type(desk.open[desk.front])(desk.front, desk.open[desk.front].title.lstrip("● "), EDITOR, 5)
        munchi.started.append(which)

    desk.keys = keys

    async def write(task, file, old="", on_text=lambda text: None):
        munchi.asked.append((task, file, old))
        answer = munchi.writes.pop(0)
        if isinstance(answer, Exception):
            raise answer
        on_text(answer[: len(answer) // 2])
        return answer

    monkeypatch.setattr(munchi.brain, "code", write)
    monkeypatch.setattr(code, "launch", launch)
    monkeypatch.setattr(apps, "launch", launch)
    monkeypatch.setattr(host, "editor", lambda: ("VS Code", ["code", "--new-window"], ["code", "--reuse-window"]))
    munchi.folder = tmp_path / "Documents/Munchi/code"
    return munchi


async def do(munchi, words, *calls):  # noqa: F811
    await munchi.begin_calls(words, list(calls)).task
    return last(munchi, "result")["text"]


WRITE = ("write_code", {"task": "a program that says hello", "file": "hello.py"})


async def test_writes_a_file_and_shows_it(studio):
    assert await do(studio, "write a Python program that says hello", WRITE) == "hello.py is ready in VS Code, 2 lines"
    assert (studio.folder / "hello.py").read_text() == "print('hello')\n" and studio.started == [("code", "--new-window", str(studio.folder / "hello.py"))]


async def test_never_writes_over_an_older_file(studio):
    studio.writes += ["print('second')\n"]
    await do(studio, "write a program that says hello", WRITE)
    await do(studio, "write another program that says hello", WRITE)
    assert (studio.folder / "hello.py").read_text() == "print('hello')\n" and (studio.folder / "hello_2.py").read_text() == "print('second')\n"
    assert len(studio.desktop.open) == 1  # a second tab in the same window


async def test_the_users_own_file_with_the_same_name_is_not_ours(studio):
    theirs = studio.desktop.add("● hello.py - homework - Visual Studio Code", EDITOR)
    await do(studio, "write a program that says hello", WRITE)
    assert studio.started[0][1] == "--new-window" and studio.desktop.active().id != theirs.id
    studio.writes += ["print('bye')\n"]
    await do(studio, "make it say bye", ("change_code", {"change": "say bye"}))
    assert "ctrl+s" not in studio.started and studio.desktop.open[theirs.id].title.startswith("●")


async def test_changes_it_and_takes_it_back(studio):
    studio.writes += ["print('hello')\nprint('bye')\n"]
    await do(studio, "write a program that says hello", WRITE)
    assert await do(studio, "now also say bye", ("change_code", {"change": "also say bye"})) == "hello.py is changed, now 3 lines"
    assert studio.asked[-1] == ("also say bye", "hello.py", "print('hello')\n")
    await do(studio, "undo that", ("undo_last", {}))
    assert (studio.folder / "hello.py").read_text() == "print('hello')\n"


async def test_undo_leaves_what_the_user_typed_since(studio):
    studio.writes += ["print('bye')\n"]
    await do(studio, "write a program that says hello", WRITE)
    await do(studio, "say bye", ("change_code", {"change": "say bye"}))
    (studio.folder / "hello.py").write_text("print('mine')\n")
    assert "left it alone" in await do(studio, "undo that", ("undo_last", {}))
    assert (studio.folder / "hello.py").read_text() == "print('mine')\n"


async def test_what_the_user_typed_is_kept_when_munchi_changes_it(studio):
    studio.writes += ["both\n"]
    await do(studio, "write a program that says hello", WRITE)
    window = studio.desktop.active()
    studio.desktop.open[window.id] = type(window)(window.id, "● hello.py - Visual Studio Code", EDITOR, 5)
    studio.typed[studio.folder / "hello.py"] = "print('hello')\n# mine\n"
    await do(studio, "add a comment", ("change_code", {"change": "add a comment"}))
    assert studio.asked[-1][2] == "print('hello')\n# mine\n" and (studio.folder / "hello.py").read_text() == "both\n"


async def test_nothing_to_change_yet(studio):
    assert await do(studio, "add a button", ("change_code", {"change": "add a button"})) == "I only change code that I wrote myself. Tell me what to write first."
    assert studio.asked == []


async def test_no_empty_file_stays_when_the_brain_is_away(studio):
    studio.writes = [Failed("My brain isn't answering right now. Say “try again” in a moment.")]
    assert "isn't answering" in await do(studio, "write a program that says hello", WRITE)
    assert list(studio.folder.iterdir()) == []


async def test_programs_are_not_started_but_pages_are_shown(studio):
    studio.writes += ["<h1>Tea</h1>\n"]
    await do(studio, "write a program that says hello", WRITE)
    assert "don't start them" in await do(studio, "run it", ("run_code", {}))
    await do(studio, "write a web page about tea", ("write_code", {"task": "a page about tea", "file": "tea.html"}))
    assert await do(studio, "show it in Chrome", ("run_code", {})) == "tea.html is open in Chrome"
    assert studio.started[-1][-1] == (studio.folder / "tea.html").as_uri() and "google-chrome" in studio.started[-1][0]


@pytest.mark.parametrize("name", ["virus.bat", "clean.ps1", "hello.py", "setup.cmd", "go.sh", "page.js"])
def test_a_script_opens_in_the_editor_because_windows_would_start_it(studio, tmp_path, name):
    (tmp_path / name).write_text("x")
    apps.open_path(tmp_path / name)
    assert studio.started == [("code", "--new-window", str(tmp_path / name))]


@pytest.mark.parametrize("asked,task,name", [
    ("calculator.py", "", "calculator.py"), ("", "write a python program for a calculator", "calculator.py"), ("../../.bashrc", "", "bashrc.py"), (r"C:\Windows\x.bat", "", "x.bat"), ("index", "a landing page", "index.html"),
    ("", "a C++ program that sorts numbers", "sorts_numbers.cpp"), ("My App.html", "", "My_App.html"), ("notes.exe", "a list in java", "notes_exe.java"), ("", "write a program in c that adds", "adds.c"), ("", "", "code.py"),
])
def test_file_names_are_safe_and_fit(asked, task, name):
    assert file_name(asked, task) == name


def test_code_never_lands_in_a_letter():
    document = ("write_document", {"title": "Calculator", "body": "def add(x, y):"})
    opened = ("open_app", {"name": "VS Code"})
    assert as_meant([opened, document], "Open VS Code and write a Python program for a calculator") == [("write_code", {"task": "Open VS Code and write a Python program for a calculator"})]
    assert as_meant([opened, WRITE], "open VS Code and write a program") == [WRITE]
    letter = [("write_document", {"title": "Leave", "body": "Dear Sir"})]
    for words in ("write a letter for the exchange program", "write an application to join the Python course", "write a report about Java"):
        assert as_meant(letter, words) == letter
    assert as_meant([("open_app", {"name": "Word"}), *letter], "open Word and write a leave application") == letter
    assert as_meant([("open_app", {"name": "Slack"}), *letter], "open Slack and write a letter") == [("open_app", {"name": "Slack"}), *letter]


def test_parts_of_code_may_go_but_files_may_not():
    assert not not_ours("delete the second function") and not not_ours("remove the blue button") and not_ours("delete my downloads folder")


def test_marks_around_code_disappear():
    assert only_code("```python\nprint(1)\n```\n") == "print(1)\n" and only_code("print(1)\n") == "print(1)\n" and only_code("```html\n<p>half") == "<p>half"


class Google(HTTPServer):
    """A pretend Google that writes its answer piece by piece."""

    def __init__(self, plans):
        self.asked = []
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                body = json.loads(self.rfile.read(int(self.headers["Content-Length"])))
                outer.asked.append(body["model"])
                status, pieces, ends = plans[body["model"]]
                self.send_response(status)
                self.end_headers()
                for piece in pieces:
                    self.wfile.write(f"data: {json.dumps({'event_type': 'step.delta', 'delta': {'type': 'text', 'text': piece}})}\n\n".encode())
                if ends:
                    self.wfile.write(b'data: {"event_type": "interaction.completed"}\n\ndata: [DONE]\n\n')

            def log_message(self, *_):
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


async def ask(plans, **more):
    server = Google(plans)
    brain = Brain(Settings({"GEMINI_API_KEY": "k"}, []))
    brain.gemini_url, seen = f"http://127.0.0.1:{server.server_port}", []
    try:
        return await brain.code("say hello", "hello.py", on_text=seen.append, **more), seen, server.asked
    finally:
        server.shutdown()
        await brain.client.aclose()


FIRST, SECOND, THIRD = "gemini-3.5-flash-lite", "gemini-3.1-flash-lite", "gemini-2.5-flash-lite"


async def test_the_code_grows_while_it_is_written():
    made, seen, _ = await ask({FIRST: (200, ["```python\nprint(", "'hello')", "\n```"], True)})
    assert made == "print('hello')\n" and seen[0] == "print(" and seen[1] == "print('hello')"


async def test_half_a_program_is_never_the_answer():
    made, _, asked = await ask({FIRST: (200, ["print('hel"], False), SECOND: (200, ["print('hello')"], True)})
    assert made == "print('hello')\n" and asked == [FIRST, SECOND]


async def test_the_next_brain_writes_when_one_is_busy():
    made, _, asked = await ask({FIRST: (429, [], False), SECOND: (503, [], False), THIRD: (200, ["x = 1"], True)})
    assert made == "x = 1\n" and asked == [FIRST, SECOND, THIRD]


async def test_harmful_code_is_refused_in_plain_words():
    with pytest.raises(Failed, match="That would delete your files."):
        await ask({FIRST: (200, ["CANNOT: That would ", "delete your files."], True)})
