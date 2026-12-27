"""The 'what if' cases: two people with one name, no internet, stop, and never sending twice."""

import asyncio
import json
import threading
from http.server import BaseHTTPRequestHandler, HTTPServer

import httpx
import pytest

from munchi import brain as brain_module
from munchi import runner as runner_module
from munchi.actions import REGISTRY, tools
from munchi.actions.core import Failed, check_args
from munchi.brain import Brain
from munchi.config import Contact, Settings
from munchi.runner import Context, Runner, which_option
from munchi.store import Store

PEOPLE = [
    Contact("Zohaib Khan", "923001111111", "zohaib@example.com"), Contact("Zohaib Ahmed", "923002222222"),
    Contact("Sara", "923003333333", "sara@example.com"), Contact("Ali", "923004444444"),
]


class Meta(HTTPServer):
    """A pretend WhatsApp server."""

    def __init__(self):
        self.sent, self.reply, self.hang = [], (200, {"messages": [{"id": "x"}]}), False
        outer = self

        class Handler(BaseHTTPRequestHandler):
            def do_POST(self):
                outer.sent.append(json.loads(self.rfile.read(int(self.headers["Content-Length"]))))
                if outer.hang:
                    self.connection.close()
                    return
                code, body = outer.reply
                self.send_response(code)
                self.end_headers()
                self.wfile.write(json.dumps(body).encode())

            def log_message(self, *_):
                pass

        super().__init__(("127.0.0.1", 0), Handler)
        threading.Thread(target=self.serve_forever, daemon=True).start()


@pytest.fixture
def meta(monkeypatch):
    server = Meta()
    monkeypatch.setattr(Context, "whatsapp_base", f"http://127.0.0.1:{server.server_port}")
    yield server
    server.shutdown()


@pytest.fixture
def munchi(monkeypatch):
    for key in ("GEMINI_API_KEY", "GROQ_API_KEY"):
        monkeypatch.delenv(key, raising=False)
    events = []
    settings = Settings({"WHATSAPP_TOKEN": "t", "WHATSAPP_PHONE_ID": "1", "OWNER_NAME": "Varun", "CONFIRM_SENDING": "no", "SEND_DELAY": "4"}, PEOPLE)
    made = Runner(settings, Store(":memory:"), None, None, events.append)
    made.events = events
    return made


def last(munchi, kind):
    return next((e for e in reversed(munchi.events) if e["t"] == kind), None)


async def until(check, seconds=3):
    async with asyncio.timeout(seconds):
        while not check():
            await asyncio.sleep(0.01)


async def test_message_goes_to_the_right_person_once(munchi, meta):
    await munchi.begin("Send a WhatsApp message to Sara saying we are getting late, where are you?")
    assert last(munchi, "result")["text"] == "Sent to Sara" and last(munchi, "result")["ok"]
    assert [(m["to"], m["text"]["body"]) for m in meta.sent] == [("923003333333", "Varun: we are getting late, where are you?")]
    assert last(munchi, "card")["state"] == "sent"


@pytest.mark.parametrize("reply,number", [("the second one", "923002222222"), ("Zohaib Khan", "923001111111"), ("two", "923002222222")])
async def test_two_people_with_one_name_means_it_asks(munchi, meta, reply, number):
    job = munchi.begin("send a message to Zohaib saying hi")
    await until(lambda: munchi.asking)
    assert last(munchi, "ask")["options"] == ["Zohaib Khan", "Zohaib Ahmed"] and meta.sent == []
    munchi.begin(reply)
    await job
    assert [m["to"] for m in meta.sent] == [number]


async def test_unclear_answer_asks_the_same_question_again(munchi, meta):
    job = munchi.begin("send a message to Zohaib saying hi")
    await until(lambda: munchi.asking)
    munchi.begin("banana")
    assert last(munchi, "ask")["q"] == "Which Zohaib?" and munchi.asking and meta.sent == []
    munchi.begin("first")
    await job
    assert [m["to"] for m in meta.sent] == ["923001111111"]


async def test_full_name_needs_no_question(munchi, meta):
    await munchi.begin("send a message to Zohaib Ahmed saying hi")
    assert last(munchi, "ask") is None and [m["to"] for m in meta.sent] == ["923002222222"]


async def test_misheard_name_still_works(munchi, meta):
    await munchi.begin("send a message to Sarah saying hi")
    assert [m["to"] for m in meta.sent] == ["923003333333"]


async def test_unknown_name_sends_nothing(munchi, meta):
    job = munchi.begin("send a message to Zubair saying hi")
    await until(lambda: munchi.asking)
    munchi.begin("none of them")
    await job
    assert meta.sent == [] and not last(munchi, "result")["ok"]


async def test_no_answer_means_nothing_is_sent(munchi, meta, monkeypatch):
    monkeypatch.setattr(runner_module, "ASK_SECONDS", 0.05)
    await munchi.begin("send a message to Zohaib saying hi")
    assert meta.sent == [] and "didn't get an answer" in last(munchi, "result")["text"]


async def test_dropped_connection_is_never_sent_again(munchi, meta):
    meta.hang = True
    await munchi.begin("send a message to Ali saying hi")
    assert len(meta.sent) == 1
    assert "not sure it went" in last(munchi, "result")["text"] and not last(munchi, "result")["ok"]


async def test_no_internet_tries_again_then_says_so(munchi, monkeypatch):
    monkeypatch.setattr(Context, "whatsapp_base", "http://127.0.0.1:9")
    waits = []

    async def quick(seconds, real=asyncio.sleep):
        waits.append(seconds)
        await real(0)

    monkeypatch.setattr(runner_module.asyncio, "sleep", quick)
    await munchi.begin("send a message to Ali saying hi")
    assert "nothing was sent" in last(munchi, "result")["text"] and [w for w in waits if w >= 2] == [2, 5]


async def test_try_again_repeats_the_last_task(munchi, meta):
    meta.reply = (400, {"error": {"code": 131047}})
    await munchi.begin("send a message to Ali saying hi")
    assert "has to message the Munchi number first" in last(munchi, "result")["text"]
    meta.reply = (200, {})
    await munchi.begin("try again")
    assert last(munchi, "result")["ok"] and len(meta.sent) == 2


async def test_second_task_in_a_message_is_checked(munchi, meta):
    job = munchi.begin("send a message to Ali saying I'm coming and take a screenshot")
    await until(lambda: munchi.asking)
    munchi.begin("yes")
    await job
    assert meta.sent[0]["text"]["body"] == "Varun: I'm coming and take a screenshot"


async def test_stop_works_while_asking(munchi, meta):
    job = munchi.begin("send a message to Zohaib saying hi")
    await until(lambda: munchi.asking)
    munchi.begin("stop")
    await job
    assert meta.sent == [] and last(munchi, "result")["text"] == "Stopped" and not munchi.asking


@pytest.fixture
def fakes(monkeypatch):
    """Stand-ins for a slow web page, a slow window and a quiet job, with a diary of what ran when."""
    diary, gates = [], {"web": asyncio.Event(), "screen": asyncio.Event()}

    def put(name, use, gate=None):
        old = REGISTRY[name]

        async def run(ctx, **args):
            diary.append(f"start {name}")
            if gate:
                await gates[gate].wait()
            diary.append(f"end {name}")
            return f"{name} done"

        monkeypatch.setitem(REGISTRY, name, old.__class__(name, "", old.params, old.required, run, use))

    put("play_video", "web", "web")
    put("open_website", "web")
    put("open_app", "screen", "screen")
    put("type_text", "screen")
    put("tell", "quiet")
    return diary, gates


async def test_quiet_and_web_jobs_run_beside_a_slow_one(munchi, meta, fakes):
    diary, gates = fakes
    video = munchi.begin("play lofi music")
    await until(lambda: diary)
    await asyncio.gather(munchi.begin("send a message to Sara saying hi"), munchi.begin("open wikipedia"), munchi.begin("what time is it"))
    assert not video.done() and len(meta.sent) == 1
    assert diary == ["start play_video", "start open_website", "end open_website", "start tell", "end tell"] or "end tell" in diary
    gates["web"].set()
    assert await video


async def test_screen_jobs_keep_the_order_they_were_spoken_in(munchi, fakes):
    diary, gates = fakes
    first, second = munchi.begin("open the calculator"), munchi.begin("type hello")
    await asyncio.sleep(0.05)
    assert diary == ["start open_app"] and not second.done()
    assert any(e["t"] == "note" and "Waiting" in e["text"] for e in munchi.events)
    gates["screen"].set()
    await asyncio.gather(first, second)
    assert diary == ["start open_app", "end open_app", "start type_text", "end type_text"]


async def test_typing_waits_for_a_page_spoken_before_it(munchi, fakes):
    diary, gates = fakes
    video, typed = munchi.begin("play lofi music"), munchi.begin("type hello")
    await asyncio.sleep(0.05)
    assert diary == ["start play_video"]
    gates["web"].set()
    await asyncio.gather(video, typed)
    assert diary[-1] == "end type_text"


async def test_an_open_question_does_not_block_other_work(munchi, meta, fakes):
    diary, gates = fakes
    gates["screen"].set()
    asked = munchi.begin("send a message to Zohaib saying hi")
    await until(lambda: munchi.asking)
    await munchi.begin("open the calculator")
    assert "end open_app" in diary and munchi.asking and meta.sent == []
    munchi.begin("the second one")
    await asked
    assert [m["to"] for m in meta.sent] == ["923002222222"]


async def test_two_questions_are_asked_one_after_the_other(munchi, meta):
    one, two = munchi.begin("send a message to Zohaib saying one"), munchi.begin("send a message to Zohaib saying two")
    await until(lambda: munchi.asking)
    await asyncio.sleep(0.05)
    assert sum(e["t"] == "ask" for e in munchi.events) == 1
    munchi.begin("first")
    await until(lambda: sum(e["t"] == "ask" for e in munchi.events) == 2)
    munchi.begin("second")
    await asyncio.gather(one, two)
    assert [(m["to"], m["text"]["body"]) for m in meta.sent] == [("923001111111", "Varun: one"), ("923002222222", "Varun: two")]


async def test_stop_ends_everything_and_failure_ends_only_itself(munchi, fakes):
    diary, gates = fakes
    video, app = munchi.begin("play lofi music"), munchi.begin("open the calculator")
    await munchi.begin("try to do something impossible for me")
    assert munchi.busy and not video.done()
    munchi.begin("stop")
    assert await asyncio.gather(video, app) == [False, False]
    assert not munchi.busy and await munchi.begin("what time is it")


async def test_a_stopped_job_lets_the_next_one_go_on(munchi, fakes):
    diary, gates = fakes
    first, second = munchi.begin("open the calculator"), munchi.begin("type hello")
    await until(lambda: diary)
    munchi.jobs[1].task.cancel()
    assert await second and diary == ["start open_app", "start type_text", "end type_text"]


async def test_events_say_which_job_they_belong_to(munchi, fakes):
    await asyncio.gather(munchi.begin("what time is it"), munchi.begin("open wikipedia"))
    results = {e["j"]: e["text"] for e in munchi.events if e["t"] == "result"}
    assert results == {1: "tell done", 2: "open_website done"}


async def test_ledger_and_undo_and_memory(munchi):
    await munchi.begin("add two thousand rupees udhaar for Ali")
    assert last(munchi, "result")["text"] == "Ali owes you Rs. 2,000"
    await munchi.begin("Ali paid me 500")
    assert last(munchi, "result")["text"] == "Ali owes you Rs. 1,500"
    await munchi.begin("undo that")
    await munchi.begin("how much does Ali owe me")
    assert last(munchi, "result")["text"] == "Ali owes you Rs. 2,000"
    await munchi.begin("what did I do today")
    assert last(munchi, "table")["rows"]


async def test_brain_can_only_use_the_list(munchi):
    with pytest.raises(Failed):
        check_args("run_shell", {"command": "rm -rf ~"})
    with pytest.raises(Failed):
        check_args("switch", {"what": "firewall", "state": "off"})
    assert check_args("set_volume", {"change": "set", "percent": "40", "extra": "x"}) == {"change": "set", "percent": 40}
    assert all(tool["parameters"]["type"] == "object" for tool in tools())


async def test_brain_falls_back_and_reports(munchi, monkeypatch):
    seen = []

    def answer(request: httpx.Request):
        body = json.loads(request.content)
        seen.append(request.url.host)
        if "google" in request.url.host:
            assert body["generation_config"]["tool_choice"] == "any" and body["store"] is False
            assert "9230" not in json.dumps(body), "phone numbers must stay on the laptop"
            return httpx.Response(429)
        return httpx.Response(200, json={"choices": [{"message": {"tool_calls": [
            {"function": {"name": "answer", "arguments": json.dumps({"words": "Paris"})}}]}}]})

    munchi.settings.values |= {"GEMINI_API_KEY": "a", "GROQ_API_KEY": "b"}
    munchi.brain = Brain(munchi.settings)
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await munchi.begin("what is the capital of France")
    assert last(munchi, "result")["text"] == "Paris"
    assert ["google" in host for host in seen] == [True, True, True, False], "the careful brains go first"


async def test_a_slow_brain_gets_help_and_the_first_answer_wins(munchi, monkeypatch):
    monkeypatch.setattr(brain_module, "SPARE_AFTER", 0.05)
    asked = []

    async def answer(request: httpx.Request):
        model = json.loads(request.content)["model"]
        asked.append(model)
        if model == "slow":
            await asyncio.sleep(5)
        return httpx.Response(200, json={"steps": [{"type": "function_call", "name": "answer", "arguments": {"words": f"from {model}\\nline two"}}]})

    munchi.settings.values |= {"GEMINI_API_KEY": "a", "GEMINI_MODELS": "slow,quick"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await asyncio.wait_for(munchi.begin("what is the capital of France"), 2)
    assert last(munchi, "result")["text"] == "from quick\nline two" and asked == ["slow", "quick"]


async def test_a_brain_at_its_free_limit_rests(munchi):
    asked = []

    def answer(request: httpx.Request):
        model = json.loads(request.content)["model"]
        asked.append(model)
        if model == "one":
            return httpx.Response(429, json={"error": {"message": "Rate limit exceeded (limit: 15 requests per minute). Please retry in 34.5s"}})
        return httpx.Response(200, json={"steps": [{"type": "function_call", "name": "answer", "arguments": {"words": "hello"}}]})

    munchi.settings.values |= {"GEMINI_API_KEY": "a", "GEMINI_MODELS": "one,two"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(answer))
    await munchi.begin("say something nice to the class")
    await munchi.begin("say something nice to the teacher")
    assert asked == ["one", "two", "two"]


@pytest.mark.parametrize("words", [
    "delete all my files", "erase everything in my downloads", "transfer five thousand to Usman", "send 2000 rupees to Ali", "pay my electricity bill",
    "order a pizza for me", "buy these shoes", "shut down the laptop", "restart my computer",
])
async def test_never_reaches_a_brain(munchi, words):
    munchi.settings.values |= {"GEMINI_API_KEY": "a"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: pytest.fail("a brain was asked")))
    await munchi.begin(words)
    assert not last(munchi, "result")["ok"] and "I don't" in last(munchi, "result")["text"]


async def test_words_like_pay_and_order_are_fine_inside_a_message(munchi, meta):
    await munchi.begin("send a message to Ali saying I will pay you 500 rupees and order the books")
    assert meta.sent and "pay you 500" in meta.sent[0]["text"]["body"]


async def test_every_brain_busy_is_said_plainly(munchi):
    munchi.settings.values |= {"GEMINI_API_KEY": "a", "GEMINI_MODELS": "one,two"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(503)))
    await munchi.begin("what is the capital of France")
    assert "isn't answering right now" in last(munchi, "result")["text"]


async def test_gemini_answer_is_understood(munchi):
    reply = {"steps": [{"type": "thought"}, {"type": "function_call", "id": "1", "name": "ledger_add",
                                             "arguments": {"person": "Ali", "amount": 300, "way": "owes_me"}}]}
    munchi.settings.values |= {"GEMINI_API_KEY": "a"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=reply)))
    await munchi.begin("Ali took chips worth three hundred, put it in my book")
    assert last(munchi, "result")["text"] == "Ali owes you Rs. 300"


@pytest.mark.parametrize("message,sent", [
    ("the wifi password", False), ("Here is my home address.", False), ("your CV", False),
    ("the wifi password is lion123", True), ("I will send the file tonight", True), ("ok", True),
])
async def test_a_message_without_its_content_is_not_sent(munchi, meta, message, sent):
    reply = {"steps": [{"type": "function_call", "name": "send_whatsapp", "arguments": {"to": "Sara", "message": message}}]}
    munchi.settings.values |= {"GEMINI_API_KEY": "a"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=reply)))
    await munchi.begin("pass this along to Sara for me please would you")
    assert bool(meta.sent) is sent and last(munchi, "result")["ok"] is sent


@pytest.mark.parametrize("words,asks", [
    ("let Zohaib know in Urdu that we are late", True), ("let Zohab know in Urdu that we are late", True),
    ("let Zohaib Khan know in Urdu that we are late", False), ("let Zohaib Can know in Urdu that we are late", False),
])
async def test_the_brain_never_chooses_between_two_people(munchi, meta, words, asks):
    reply = {"steps": [{"type": "function_call", "name": "send_whatsapp", "arguments": {"to": "Zohaib Khan", "message": "ہمیں دیر ہو رہی ہے"}}]}
    munchi.settings.values |= {"GEMINI_API_KEY": "a"}
    munchi.brain.client = httpx.AsyncClient(transport=httpx.MockTransport(lambda _: httpx.Response(200, json=reply)))
    job = munchi.begin(words)
    await until(lambda: munchi.asking or job.done())
    assert munchi.asking is asks and bool(meta.sent) is not asks
    if asks:
        munchi.begin("the second one")
    await job
    assert [m["to"] for m in meta.sent] == ["923002222222" if asks else "923001111111"]


async def test_no_brain_says_what_to_do(munchi):
    await munchi.begin("tell me a joke")
    assert "Add a Gemini key" in last(munchi, "result")["text"]


async def test_resume_continues_what_munchi_paused(munchi, monkeypatch):
    from munchi.actions import system

    state = {"theirs": False, "ours": True}
    monkeypatch.setattr(system, "players", lambda: sorted((system.Player(n, on, n) for n, on in state.items()), key=lambda p: not p.playing))
    monkeypatch.setattr(system, "tell_player", lambda player, method: state.update({player.name: method == "Play"}))
    await munchi.begin("pause the video")
    assert state == {"theirs": False, "ours": False}
    await munchi.begin("resume the video")
    assert state == {"theirs": False, "ours": True}


def test_spoken_choices():
    options = ["Zohaib Khan", "Zohaib Ahmed", "None of these"]
    assert which_option("first one", options) == 0
    assert which_option("number two", options) == 1
    assert which_option("Ahmed", options) == 1
    assert which_option("none of these", options) == 2
    assert which_option("banana", options) is None


async def test_notes_are_kept_and_read_back(munchi):
    for words in ("write a note that the lab report is due on Monday", "note that the plumber comes on Friday"):
        await munchi.begin(words)
        assert last(munchi, "result")["ok"]
    await munchi.begin("what did I note about the lab report")
    assert last(munchi, "result")["text"] == "The lab report is due on Monday"
    await munchi.begin("read my notes")
    assert "2 notes" in last(munchi, "result")["text"]
    await munchi.begin("what did I note about bananas")
    assert not last(munchi, "result")["ok"]
    await munchi.begin("undo that")
    await munchi.begin("read my notes")
    assert last(munchi, "result")["text"] == "The lab report is due on Monday"


@pytest.mark.parametrize("words,last_step,more", [
    ("find biryani on google and tell me how long it takes to cook", "search", True), ("search google for salt and pepper", "search", False), ("open mail and click compose", "open_website", True),
    ("search daraz for a kettle and open the first one", "search_site", True), ("open mail", "open_website", False),
])
def test_asks_again_only_when_something_may_be_left(words, last_step, more):
    assert Runner._maybe_more(words, last_step) is more


def test_a_document_for_word_keeps_every_letter():
    from munchi.actions.notes import as_rtf

    made = as_rtf("Leave {today}", ["I am ill.", "سلام"])
    made.encode("ascii")
    assert made.startswith("{\\rtf1") and "Leave \\u123?today\\u125?" in made and "\\u1587?" in made and made.count("\\par\n") == 3


@pytest.mark.parametrize("error,said", [("refused", "Google Chrome isn't installed on this laptop."), ("other", "Something went wrong, so I stopped.")])
async def test_only_plain_reasons_are_told(munchi, monkeypatch, error, said):
    from munchi.refused import Refused

    async def broken(ctx, **_):
        raise Refused("Google Chrome isn't installed on this laptop.") if error == "refused" else RuntimeError("exit code 7: wpctl")

    old = REGISTRY["tell"]
    monkeypatch.setitem(REGISTRY, "tell", old.__class__("tell", "", old.params, old.required, broken, old.uses))
    await munchi.begin("what time is it")
    assert last(munchi, "result")["text"] == said
