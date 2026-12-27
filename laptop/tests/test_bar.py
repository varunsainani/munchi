"""The bar's bookkeeping, without opening a window."""

import pytest

pytest.importorskip("gi")
bar_module = pytest.importorskip("munchi.ubuntu.bar")


@pytest.fixture
def bar(monkeypatch):
    made = bar_module.Bar()
    monkeypatch.setattr(made, "_wake", lambda: None)
    monkeypatch.setattr(made, "canvas", type("Canvas", (), {"queue_draw": lambda self: None})(), raising=False)
    clock = [100.0]
    monkeypatch.setattr(bar_module.time, "monotonic", lambda: clock[0])
    made._last = clock[0]

    def play(seconds):
        for _ in range(int(seconds / 0.05)):
            clock[0] += 0.05
            made._tick()

    made.play = play
    return made


def spoken(bar, job, words):
    bar._apply({"t": "state", "s": "listening"})
    bar._apply({"t": "partial", "text": words})
    bar._apply({"t": "state", "s": "thinking"})
    bar._apply({"t": "state", "s": "thinking", "heard": words, "j": job})
    bar._apply({"t": "state", "s": "working", "heard": words, "j": job})


def test_newest_job_is_big_and_the_other_becomes_a_strip(bar):
    spoken(bar, 1, "play lofi music")
    bar.play(0.5)
    spoken(bar, 2, "send hi to Sara")
    bar.play(0.5)
    assert bar.model.words == "send hi to Sara" and [s.words for s in bar.strips.values()] == ["play lofi music"]
    bar._apply({"t": "result", "ok": True, "text": "Playing lofi", "secs": 3, "j": 1})
    bar.play(0.5)
    assert bar.model.words == "send hi to Sara" and [(s.state, s.words) for s in bar.strips.values()] == [("done", "Playing lofi")]


def test_a_finished_big_job_gives_its_place_to_one_still_running(bar):
    spoken(bar, 1, "play lofi music")
    spoken(bar, 2, "what time is it")
    bar._apply({"t": "result", "ok": True, "text": "It's 6 PM", "secs": 0.1, "j": 2})
    bar.play(1)
    assert bar.model.words == "It's 6 PM" and bar.model.state == "done"
    bar.play(5)
    assert bar.model.words == "play lofi music" and bar._target == 1


def test_a_question_takes_the_big_bar_and_stays_while_answering(bar):
    spoken(bar, 1, "send hi to Zohaib")
    spoken(bar, 2, "open files")
    bar._apply({"t": "ask", "id": 1, "q": "Which Zohaib?", "options": ["Khan", "Ahmed"], "j": 1})
    assert bar.model.question == "Which Zohaib?" and bar.model.state == "asking"
    bar._apply({"t": "state", "s": "listening"})
    bar._apply({"t": "partial", "text": "the second"})
    assert bar.model.question == "Which Zohaib?" and bar.model.state == "asking"
    bar._apply({"t": "ask_done", "id": 1, "j": 1})
    assert bar.model.state == "working"


def test_everything_is_forgotten_after_it_hides(bar):
    spoken(bar, 1, "open files")
    bar._apply({"t": "result", "ok": True, "text": "Files is open", "secs": 1, "j": 1})
    bar.play(8)
    assert bar.model.shown <= 0.001 and set(bar.views) == {0} and not bar.strips and not bar.ended


def test_a_missed_command_does_not_hide_running_work(bar):
    spoken(bar, 1, "play lofi music")
    bar._apply({"t": "state", "s": "listening"})
    bar._apply({"t": "missed", "text": "I didn't hear anything."})
    bar.play(1)
    assert bar.model.state == "failed" and [s.words for s in bar.strips.values()] == ["play lofi music"]
    bar.play(8)
    assert bar.model.words == "play lofi music"


def test_only_a_few_strips_and_running_jobs_win(bar):
    for job in range(1, 6):
        spoken(bar, job, f"job {job}")
        if job != 1:
            bar._apply({"t": "result", "ok": True, "text": f"done {job}", "secs": 0.1, "j": job})
    spoken(bar, 6, "newest")
    bar.play(0.6)
    words = [s.words for s in bar.strips.values()]
    assert len(words) == 3 and "job 1" in words and bar.model.words == "newest"
