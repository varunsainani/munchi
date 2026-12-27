from datetime import datetime

import pytest

from munchi.rules import Unsure, read
from munchi.words import digits, likeness, when

PEOPLE = ["Rafay Khan", "Rafay Ahmed", "Sara", "Ali", "Supplier"]

SAID = [
    ("Open settings and change my desktop theme to light.", [("set_theme", {"mode": "light"})]),
    ("go to settings and change my desktop theme", [("set_theme", {"mode": "switch"})]),
    ("Turn on dark mode.", [("set_theme", {"mode": "dark"})]),
    ("Munchi, please switch to light mode", [("set_theme", {"mode": "light"})]),
    ("change the accent colour to purple", [("set_accent", {"colour": "purple"})]),
    ("change my wallpaper", [("change_wallpaper", {})]),
    ("Set the volume to fifty per cent.", [("set_volume", {"change": "set", "percent": 50})]),
    ("set the volume to 50%", [("set_volume", {"change": "set", "percent": 50})]),
    ("turn up the volume", [("set_volume", {"change": "up"})]),
    ("decrease the volume by 20", [("set_volume", {"change": "down", "percent": 20})]),
    ("increase the volume to 80 percent", [("set_volume", {"change": "set", "percent": 80})]),
    ("volume full", [("set_volume", {"change": "set", "percent": 100})]),
    ("mute", [("set_volume", {"change": "mute"})]),
    ("increase the brightness", [("set_brightness", {"change": "up"})]),
    ("Turn on do not disturb", [("switch", {"what": "do_not_disturb", "state": "on"})]),
    ("turn off my notifications", [("switch", {"what": "do_not_disturb", "state": "on"})]),
    ("turn the notifications on", [("switch", {"what": "do_not_disturb", "state": "off"})]),
    ("silence all notifications", [("switch", {"what": "do_not_disturb", "state": "on"})]),
    ("open settings and go to the sound page", [("open_settings", {"page": "sound"})]),
    ("open wi-fi settings", [("open_settings", {"page": "wifi"})]),
    ("click the compose button", [("click", {"name": "compose button"})]),
    ("write lofi music in the search box", [("fill_in", {"field": "search", "words": "lofi music", "enter": "yes"})]),
    ("what's on my screen", [("read_screen", {"question": "what's on my screen"})]),
    ("summarise this page", [("read_screen", {"question": "summarise this page"})]),
    ("turn bluetooth off", [("switch", {"what": "bluetooth", "state": "off"})]),
    ("turn off the wi-fi", [("switch", {"what": "wifi", "state": "off"})]),
    ("Open the calculator", [("open_app", {"name": "calculator"})]),
    ("open VS Code", [("open_app", {"name": "VS Code"})]),
    ("Open YouTube", [("open_website", {"site": "YouTube"})]),
    ("open youtube in firefox", [("open_website", {"site": "youtube", "browser": "firefox"})]),
    ("open youtube in chrome", [("open_website", {"site": "youtube", "browser": "chrome"})]),
    ("open YouTube in my Work profile", [("open_website", {"site": "YouTube", "profile": "work"})]),
    ("open github with the campus chrome profile", [("open_website", {"site": "github", "profile": "campus"})]),
    ("search google for flights in my work profile", [("search", {"query": "flights", "where": "google", "profile": "work"})]),
    ("play lofi music on youtube in my work profile", [("play_video", {"query": "lofi music", "profile": "work"})]),
    ("open my work profile", [("open_chrome_profile", {"profile": "work"})]),
    ("open chrome with my Bilal profile", [("open_chrome_profile", {"profile": "bilal"})]),
    ("open my resume pdf", [("open_file", {"name": "resume pdf"})]),
    ("open downloads folder", [("open_file", {"name": "downloads"})]),
    ("Open YouTube and play lofi music.", [("play_video", {"query": "lofi music"})]),
    ("play Atif Aslam songs on youtube", [("play_video", {"query": "Atif Aslam songs"})]),
    ("play One Direction", [("play_video", {"query": "One Direction"})]),
    ("open the letter three file", [("open_file", {"name": "letter three"})]),
    ("type Hello class, this is Munchi.", [("type_text", {"words": "Hello class, this is Munchi."})]),
    ("Search Google for the best laptops", [("search", {"query": "the best laptops", "where": "google"})]),
    ("search for Karachi weather", [("search", {"query": "Karachi weather", "where": "google"})]),
    ("Close this window", [("window", {"move": "close"})]),
    ("minimize chrome", [("window", {"move": "minimise", "name": "chrome"})]),
    ("move files to the left side", [("window", {"move": "left", "name": "files"})]),
    ("show the desktop", [("show_desktop", {})]),
    ("Take a screenshot.", [("take_screenshot", {})]),
    ("lock the screen", [("lock_screen", {})]),
    ("close tab", [("shortcut", {"what": "close_tab"})]),
    ("scroll down", [("shortcut", {"what": "scroll_down"})]),
    ("type Hello everyone, welcome to Munchi", [("type_text", {"words": "Hello everyone, welcome to Munchi"})]),
    ("go to youtube", [("open_website", {"site": "youtube"})]),
    ("switch to files", [("window", {"move": "focus", "name": "files"})]),
    ("search for how to cook and clean fish", [("search", {"query": "how to cook and clean fish", "where": "google"})]),
    ("Set an alarm for six thirty AM", [("set_alarm", {"kind": "alarm", "time": "for 6 30 am"})]),
    ("set a timer for ten minutes", [("set_alarm", {"kind": "timer", "time": "in for 10 minutes"})]),
    ("Remind me to call the supplier in ten minutes", [("set_alarm", {"kind": "reminder", "time": "in 10 minutes", "label": "call the supplier"})]),
    ("Add two thousand rupees udhaar for Ali", [("ledger_add", {"person": "ali", "amount": 2000, "way": "owes_me"})]),
    ("write down that Ali owes me 2,000 rupees", [("ledger_add", {"person": "ali", "amount": 2000, "way": "owes_me"})]),
    ("Ali paid me 500", [("ledger_add", {"person": "ali", "amount": 500, "way": "paid_me"})]),
    ("How much does Ali owe me?", [("ledger_read", {"person": "ali"})]),
    ("Who did I message today?", [("memory", {"day": "today", "only": "messages"})]),
    ("what did i do yesterday", [("memory", {"day": "yesterday"})]),
    ("undo that", [("undo_last", {})]),
    ("How much battery do I have?", [("tell", {"what": "battery"})]),
    ("what time is it", [("tell", {"what": "time"})]),
    ("open the calculator and turn up the volume", [("open_app", {"name": "calculator"}), ("set_volume", {"change": "up"})]),
    # Messages
    ("Send a WhatsApp message to Rafay saying we are getting late, where are you?",
     [("send_whatsapp", {"to": "Rafay", "message": "we are getting late, where are you?"})]),
    ('open WP and send msg to Rafay "hi rafay we are getting late where are you?"',
     [("send_whatsapp", {"to": "Rafay", "message": "hi rafay we are getting late where are you?"})]),
    ("Open WhatsApp and send a message to Rafay that the meeting is at 9 and bring the charger",
     [("send_whatsapp", {"to": "Rafay", "message": "the meeting is at 9 and bring the charger"})]),
    ("tell Sara I will call her later", [("send_whatsapp", {"to": "Sara", "message": "I will call her later"})]),
    ("message Ali on WhatsApp saying okay", [("send_whatsapp", {"to": "Ali", "message": "okay"})]),
    ("send Rafay a message saying hello", [("send_whatsapp", {"to": "Rafay", "message": "hello"})]),
    ("Send an email to Sarah saying I will be ten minutes late.", [("send_email", {"to": "Sarah", "message": "I will be ten minutes late"})]),
]


def flat(found):
    return [(name, {k: v.lower() if isinstance(v, str) and k not in ("message", "words") else v for k, v in args.items()}) for name, args in found]


@pytest.mark.parametrize("said,wanted", SAID, ids=[s for s, _ in SAID])
def test_command(said, wanted):
    found = read(said, PEOPLE)
    assert isinstance(found, list), found
    clean = lambda rows: [(n, {k: v.strip(" .?") if isinstance(v, str) else v for k, v in a.items()}) for n, a in flat(rows)]  # noqa: E731
    assert clean(found) == clean(wanted)


@pytest.mark.parametrize("said", [
    "tell me a joke", "write a letter to my teacher asking for leave", "what is the capital of France", "make my laptop faster",
    "book a flight to Lahore", "send a message to Rafay in Tamil saying we are late", "tell Sara in Urdu that I will call her later",
    "Send a message to Rafay and Tamil saying, We are getting late. Where are you?",
    "send Rafay a message saying we are getting late in Roman Urdu", "send an Urdu message to Ali saying happy birthday", "open the thing that I was using last week for the project", "send a message", "",
])
def test_hard_ones_go_to_the_brain(said):
    assert read(said, PEOPLE) is None


def test_a_language_inside_the_message_stays_in_the_message():
    assert read("send a message to Sara saying I got full marks in Urdu and maths", PEOPLE) == [
        ("send_whatsapp", {"to": "Sara", "message": "I got full marks in Urdu and maths"})]


def test_second_task_after_a_message_is_never_sent_by_mistake():
    found = read("send a message to Rafay saying I'm on my way and open YouTube", PEOPLE)
    assert isinstance(found, Unsure)
    assert found.options[0][1] == [("send_whatsapp", {"to": "Rafay", "message": "I'm on my way"}), ("open_website", {"site": "YouTube"})]
    assert found.options[1][1] == [("send_whatsapp", {"to": "Rafay", "message": "I'm on my way and open YouTube"})]


NOON = datetime(2026, 12, 27, 15, 0)


@pytest.mark.parametrize("said,wanted", [
    ("for 6 30 am", datetime(2026, 12, 28, 6, 30)), ("at 6", datetime(2026, 12, 27, 18, 0)), ("6 am", datetime(2026, 12, 28, 6, 0)),
    ("in ten minutes", datetime(2026, 12, 27, 15, 10)), ("tomorrow at 9 am", datetime(2026, 12, 28, 9, 0)),
    ("in for 10 minutes", datetime(2026, 12, 27, 15, 10)), ("half past 5", datetime(2026, 12, 27, 17, 30)),
    ("in half an hour", datetime(2026, 12, 27, 15, 30)), ("6:30.", datetime(2026, 12, 27, 18, 30)), ("in an hour", datetime(2026, 12, 27, 16, 0)),
    ("at 25", None), ("soon", None), ("tomorrow morning at 8", datetime(2026, 12, 28, 8, 0)), ("noon", datetime(2026, 12, 28, 12, 0)),
])
def test_when(said, wanted):
    assert when(said, NOON) == wanted


def test_numbers():
    assert digits("two thousand five hundred rupees") == "2500 rupees"
    assert digits("2,000 for ali") == "2000 for ali"
    assert digits("twenty-five percent") == "25 percent"
    assert digits("fifty thousand") == "50000"
    assert digits("one lakh") == "100000"
    assert digits("six thirty") == "6 30"
    assert digits("nine fifteen am") == "9 15 am"
    assert digits("one hundred twenty") == "120"
    assert digits("play another one") == "play another one" and digits("one more time") == "one more time"
    assert digits("at one") == "at 1" and digits("one thousand") == "1000" and digits("the one hundred rupees") == "the 100 rupees"


def test_names_that_sound_alike():
    for heard in ("Rafay", "Rafi", "Rafae", "Raffay", "Rafai"):
        assert likeness(heard, "Rafay Khan") >= 74, heard
        assert likeness(heard, "Sara") < 60, heard
    assert likeness("Sarah", "Sara") >= 74
    assert likeness("baran", "Varun") >= 78 and likeness("Baroon", "Varun") >= 78 and likeness("Bilal", "Varun") < 60
    assert likeness("directly", "Rafay Khan") < 60
