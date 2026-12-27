"""Messages in the user's own accounts. Better not sent than sent to the wrong person, and never twice."""

from urllib.parse import unquote

import pytest
from test_memory import Desk
from test_runner import last, munchi, until  # noqa: F401

from munchi import screen
from munchi.actions import apps, chat, web
from munchi.config import Contact
from munchi.desktop import Window
from munchi.screen import Item


class Slack(Desk):
    """A pretend Slack: a search that knows some people, a message box and what was sent."""

    def __init__(self):
        super().__init__()
        self.people = ["Nadia Khan (DM)", "Abdul Karim (DM)", "general (Channel)"]
        self.box, self.sent, self.clip, self.search, self.lost = "", [], "what the user copied", None, False
        self.window = self.add("Omar Malik (DM) - Team - Slack", "slack slack")

    def keys(self, *combos):
        for combo in combos:
            if combo == "ctrl+k":
                self.search = ""
            elif combo == "Escape":
                self.search = None
            elif combo == "Return" and self.search is not None:
                found = next((p for p in self.people if self.search.lower()[:3] in p.lower()), None)
                if found:
                    self.open[self.window.id] = Window(self.window.id, f"{found} - Team - Slack", "slack slack", 7)
                self.search = None
            elif combo == "Return" and self.box:
                self.sent.append((self.open[self.window.id].title.split(" (")[0], self.box))
                self.box = ""
            elif combo == "ctrl+c" and self.box:
                self.clip = self.box
            elif combo == "ctrl+v" and not self.lost:
                self.box += self.clip
            elif combo == "BackSpace":
                self.box = ""

    def type(self, words):
        self.search = words

    def copy(self, words, kind=""):
        self.clip = words

    def copied(self, kind=""):
        return self.clip

    def keep_copied(self):
        return "UTF8_STRING", self.clip

    def give_back(self, kept):
        self.clip = kept[1]


@pytest.fixture
def slack(munchi, monkeypatch):  # noqa: F811
    desk = munchi.desktop = Slack()

    async def found(ctx, name):
        return type("App", (), {"get_name": lambda self: "Slack"})()

    async def up(ctx, app):
        desk.front = desk.window.id
        return desk.window.id

    async def quick(self, seconds):
        import asyncio

        await asyncio.sleep(0.01 if seconds == 1 else 0)

    monkeypatch.setattr(apps, "find_app", found)
    monkeypatch.setattr(apps, "bring_up", up)
    monkeypatch.setattr("munchi.runner.Context.sleep", quick)
    munchi.do = lambda words, *calls: munchi.begin_calls(words, list(calls)).task
    munchi.desk = desk
    return munchi


def to(person, message="I am late", app="slack"):
    return "send_chat", {"app": app, "to": person, "message": message}


@pytest.mark.parametrize("said", ["Nadia", "nadia khan", "Nadya"])
async def test_sends_once_to_the_right_person(slack, said):
    await slack.do("tell Nadia on Slack I am late", to(said))
    assert slack.desk.sent == [("Nadia Khan", "I am late")] and last(slack, "result")["text"] == "Sent to Nadia Khan in Team on Slack"
    assert slack.desk.clip == "what the user copied" and last(slack, "card")["state"] == "sent"


async def test_shows_it_before_it_goes_and_stop_keeps_it_back(slack):
    slack.settings.values["SEND_DELAY"] = "15"
    job = slack.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: any("Sending to Nadia Khan" in e.get("text", "") for e in slack.events))
    assert last(slack, "card")["message"] == "I am late" and not slack.desk.sent
    slack.begin("stop")
    await job
    assert not slack.desk.sent and slack.desk.box == "" and slack.desk.clip == "what the user copied"


async def test_asks_when_slack_finds_somebody_else(slack):
    job = slack.do("tell Abdul Rahman I am late", to("Abdul Rahman"))
    await until(lambda: slack.asking)
    assert "Abdul Karim" in last(slack, "ask")["q"]
    slack.begin("no")
    await job
    assert not slack.desk.sent


async def test_somebody_who_is_not_there_gets_nothing_and_neither_does_the_open_chat(slack):
    await slack.do("tell Zubair I am late", to("Zubair"))
    assert not slack.desk.sent and "can't find Zubair" in last(slack, "result")["text"]


async def test_an_unfinished_message_of_the_user_is_left_alone(slack):
    slack.desk.box = "my own words, not finished"
    await slack.do("tell Nadia I am late", to("Nadia"))
    assert not slack.desk.sent and slack.desk.box == "my own words, not finished" and "unfinished" in last(slack, "result")["text"]


async def test_nothing_is_sent_if_the_words_did_not_arrive(slack):
    slack.desk.lost = True
    await slack.do("tell Nadia I am late", to("Nadia"))
    assert not slack.desk.sent and not last(slack, "result")["ok"]


async def test_nothing_is_sent_if_another_window_comes_in_front(slack):
    slack.settings.values["SEND_DELAY"] = "10"
    job = slack.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: any("Sending to" in e.get("text", "") for e in slack.events))
    slack.desk.add("Pop-up", "something")
    await job
    assert not slack.desk.sent and "Another window" in last(slack, "result")["text"]


async def test_asks_for_the_words_instead_of_making_them_up(slack):
    await slack.do("send Nadia a message on Slack", ("send_chat", {"app": "slack", "to": "Nadia"}))
    assert not slack.desk.sent and "What should I write" in last(slack, "result")["text"]


async def test_tell_him_too(slack):
    await slack.do("tell Nadia I am late", to("Nadia"))
    await slack.do("tell her to start without me", to("her", "Start without me"))
    assert slack.desk.sent[-1] == ("Nadia Khan", "Start without me")


# Gmail in Chrome


@pytest.fixture
def mail(slack, monkeypatch):
    """A pretend Gmail page with a Send button."""
    slack.opened, slack.pressed, slack.gone = [], [], False

    async def page(ctx, url, chosen, another="no"):
        slack.opened.append(url)
        return slack.desk.add("Gmail - Google Chrome", "google-chrome google-chrome"), None

    def look(pid, title, size, whole=False):
        if "contacts.google" in slack.opened[-1]:
            return [], "Sara Malik\nsara.m@example.com\nsara.work@example.com"
        if slack.gone:
            return [], "Message sent"
        return [Item("button", "Send \u202a(Ctrl-Enter)\u202c", (1, 1, 9, 9)), Item("button", "More send options", (1, 1, 9, 9))], "to: " + unquote(slack.opened[-1])

    def press(item):
        slack.pressed.append(item.name)
        slack.gone = True
        return True

    async def closed(ctx, thing):
        return True

    monkeypatch.setattr(chat, "show_page", page)
    monkeypatch.setattr(chat, "close_page", closed)
    monkeypatch.setattr(chat, "save_contact", lambda contact: slack.opened.append(contact))
    monkeypatch.setattr(web, "profiles", lambda: [])
    monkeypatch.setattr(screen, "look", look)
    monkeypatch.setattr(screen, "press", press)
    monkeypatch.setattr(screen, "tab_names", lambda pid, title: ([title], 0))
    return slack


async def test_mail_to_a_saved_contact(mail):
    await mail.do("email Sara that the report is ready", ("send_email", {"to": "Sara", "message": "The report is ready.", "subject": "Report"}))
    assert last(mail, "result")["text"] == "Email sent to Sara" and mail.pressed == ["Send \u202a(Ctrl-Enter)\u202c"]
    assert "to=sara%40example.com&su=Report&body=The%20report%20is%20ready." in mail.opened[0]


async def test_mail_to_an_address_said_aloud(mail):
    await mail.do("write an email to omar dot malik at gmail dot com saying hello Omar", ("send_email", {"to": "omar dot malik at gmail dot com", "message": "Hello Omar"}))
    assert "to=omar.malik%40gmail.com" in mail.opened[0] and len(mail.pressed) == 1


async def test_an_unknown_name_is_looked_up_and_remembered(mail):
    mail.settings.contacts = [Contact("Ali", "923004444444")]
    job = mail.do("email Sara", ("send_email", {"to": "Sara", "message": "Hello"}))
    await until(lambda: mail.asking)
    assert last(mail, "ask")["options"] == ["sara.m@example.com", "sara.work@example.com", "None of these"]
    mail.begin("the second one")
    await job
    assert "to=sara.work%40example.com" in mail.opened[-1] and mail.settings.contacts[-1].email == "sara.work@example.com"


async def test_stop_keeps_the_mail_back(mail):
    mail.settings.values["SEND_DELAY"] = "15"
    job = mail.do("email Sara", ("send_email", {"to": "Sara", "message": "Hello"}))
    await until(lambda: any("Sending to Sara" in e.get("text", "") for e in mail.events))
    mail.begin("stop")
    await job
    assert not mail.pressed


async def test_nothing_is_sent_while_somebody_is_speaking(slack):
    slack.settings.values["SEND_DELAY"] = "2"
    slack.somebody_speaks = True
    job = slack.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: any("Sending to" in e.get("text", "") for e in slack.events))
    import asyncio

    await asyncio.sleep(0.2)
    assert not slack.desk.sent
    slack.somebody_speaks = False
    await job
    assert len(slack.desk.sent) == 1


# The question before sending


@pytest.fixture
def asks(slack):
    slack.settings.values["CONFIRM_SENDING"] = "yes"
    return slack


@pytest.mark.parametrize("answer", ["yes", "Yes, send it.", "send it", "okay send", "Okay.", "send", "haan bhej do", "go ahead", "yeah that's right", "the first one"])
async def test_a_spoken_yes_sends_it(asks, answer):
    job = asks.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: asks.asking)
    question = last(asks, "ask")["q"]
    assert "Nadia Khan" in question and "I am late" in question and question.endswith("Shall I send this?") and not asks.desk.sent
    asks.begin(answer)
    await job
    assert asks.desk.sent == [("Nadia Khan", "I am late")]


@pytest.mark.parametrize("answer", ["no", "No, don't send it", "stop", "cancel", "the second one"])
async def test_anything_like_no_does_not(asks, answer):
    job = asks.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: asks.asking)
    asks.begin(answer)
    await job
    assert not asks.desk.sent and asks.desk.box == ""


@pytest.mark.parametrize("echo", ["Shall I send this?", "send this", "I send this", "to Nadia Khan by Slack"])
async def test_the_phone_cannot_answer_its_own_question(asks, echo):
    job = asks.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: asks.asking)
    assert not asks.choose(echo) and asks.asking and not asks.desk.sent
    asks.begin("no")
    await job


async def test_silence_is_not_a_yes(asks, monkeypatch):
    monkeypatch.setattr("munchi.runner.ASK_SECONDS", 0.2)
    await asks.do("tell Nadia I am late", to("Nadia"))
    assert not asks.desk.sent and asks.desk.box == "" and "didn't get an answer" in last(asks, "result")["text"]


async def test_changing_the_words_replaces_the_message(asks):
    first = asks.do("tell Nadia I am late", to("Nadia"))
    await until(lambda: asks.asking)
    await asks.drop_question()
    assert first.done() and asks.desk.box == ""
    second = asks.do("no, tell her I come at six", to("Nadia", "I come at six"))
    await until(lambda: asks.asking)
    asks.begin("yes")
    await second
    assert asks.desk.sent == [("Nadia Khan", "I come at six")]


async def test_email_asks_too(mail):
    mail.settings.values["CONFIRM_SENDING"] = "yes"
    job = mail.do("email Sara that the report is ready", ("send_email", {"to": "Sara", "message": "The report is ready.", "subject": "Report"}))
    await until(lambda: mail.asking)
    assert not mail.pressed and "by email" in last(mail, "ask")["q"]
    mail.begin("yes")
    await job
    assert len(mail.pressed) == 1
