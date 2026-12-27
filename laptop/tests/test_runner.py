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
    Contact("Rafay Khan", "923001111111", "rafay@example.com"), Contact("Rafay Ahmed", "923002222222"),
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
    settings = Settings({"WHATSAPP_TOKEN": "t", "WHATSAPP_PHONE_ID": "1", "OWNER_NAME": "Varun"}, PEOPLE)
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


@pytest.mark.parametrize("reply,number", [("the second one", "923002222222"), ("Rafay Khan", "923001111111"), ("two", "923002222222")])
async def test_two_rafays_means_it_asks(munchi, meta, reply, number):
    job = munchi.begin("send a message to Rafay saying hi")
    await until(lambda: munchi.asking)
    assert last(munchi, "ask")["options"] == ["Rafay Khan", "Rafay Ahmed"] and meta.sent == []
    munchi.begin(reply)
    await job
    assert [m["to"] for m in meta.sent] == [number]


async def test_unclear_answer_asks_the_same_question_again(munchi, meta):
    job = munchi.begin("send a message to Rafay saying hi")
    await until(lambda: munchi.asking)
    munchi.begin("banana")
    assert last(munchi, "ask")["q"] == "Which Rafay?" and munchi.asking and meta.sent == []
    munchi.begin("first")
    await job
    assert [m["to"] for m in meta.sent] == ["923001111111"]


async def test_full_name_needs_no_question(munchi, meta):
    await munchi.begin("send a message to Rafay Ahmed saying hi")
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
    await munchi.begin("send a message to Rafay saying hi")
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
    job = munchi.begin("send a message to Rafay saying hi")
    await until(lambda: munchi.asking)
    munchi.begin("stop")
    await job
    assert meta.sent == [] and last(munchi, "result")["text"] == "Stopped" and not munchi.asking


async def test_new_command_waits_for_the_running_one(munchi, monkeypatch):
    gate = asyncio.Event()

    async def slow(ctx, what):
        await gate.wait()
        return "done"

    monkeypatch.setitem(REGISTRY, "tell", REGISTRY["tell"].__class__("tell", "", REGISTRY["tell"].params, ("what",), slow))
    job = munchi.begin("what time is it")
    await asyncio.sleep(0.01)
    assert munchi.begin("what day is it") is None
    assert "still on the last one" in last(munchi, "note")["text"]
    gate.set()
    await job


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
    assert ["google" in host for host in seen] == [True, True, False], "the careful brain gets two chances first"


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
    assert last(munchi, "result")["text"] == "from quick\nline two" and asked == ["slow", "slow", "quick"]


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


async def test_no_brain_says_what_to_do(munchi):
    await munchi.begin("tell me a joke")
    assert "Add a Gemini key" in last(munchi, "result")["text"]


def test_spoken_choices():
    options = ["Rafay Khan", "Rafay Ahmed", "None of these"]
    assert which_option("first one", options) == 0
    assert which_option("number two", options) == 1
    assert which_option("Ahmed", options) == 1
    assert which_option("none of these", options) == 2
    assert which_option("banana", options) is None
