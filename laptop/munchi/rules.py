"""Common commands, understood instantly on the laptop with no internet brain."""

from __future__ import annotations

import re
from dataclasses import dataclass

from .actions.system import ACCENTS, PAGES
from .actions.web import FINDS, address_for
from .maths import as_sum
from .recent import HIM, IT
from .words import digits, likeness

Call = tuple[str, dict]


@dataclass
class Unsure:
    """The words can be read in two ways. The user is asked which one is right."""

    question: str
    options: list[tuple[str, list[Call]]]


POLITE = re.compile(
    r"^(?:(?:hey|hi|ok|okay|hello)\s+)?(?:munchi|munchie|munshi|monkey)?[\s,.!]*"
    r"(?:(?:please|kindly|now|so|um+|uh+|and|also|then|okay|ok|alright|well|can you|could you|will you|would you|i want you to|i want to|i need you to)[\s,]+)*", re.I)
VERBS = (r"(?:open|launch|start|close|play|pause|set|turn|switch|change|search|google|send|write|make|take|lock|mute|unmute|"
         r"remind|show|tell me|check|click|press|bring|put|move|read|resume|go|increase|decrease|raise|lower|minimi[sz]e|maximi[sz]e|type|scroll|save|add|undo|shift|place|drag|slide)")
NEXT_TASK = re.compile(rf"[\s,.]+(?:and\s+then|and\s+also|then|and|also)\s+(?={VERBS}\b)", re.I)
APP = r"(?:whats\s?app|wp|watsapp)"
SAYING = r"(?:\s*[,:]?\s*(?:saying|that says|that said|to say|telling (?:him|her|them)|tell (?:him|her|them)|and say|say|that|with(?: the)? (?:message|text))\b[\s,:]*(?:that\s+)?|\s*[:,]\s*)"


# What the recognisers write when someone here says "that Chrome tab too". Only next to words that make it certain.
HEARD_WRONG = [
    (re.compile(r"\b(?:date|dat|debt|their|dead)(?=,? (?:google |chrome |youtube |browser )?(?:chrome|tab|tabs|tape|tapes|window|profile|page|video|song|one|website)\b)", re.I), "that"),
    (re.compile(r"\b(chrome|google|browser|youtube|new|another|other|this|that|the|close|switch|last|first|second|next|previous) (?:tape|tap|type|tip|top|tub|tabe|tapp)\b", re.I), r"\1 tab"),
    (re.compile(r"\b(chrome|google|browser|youtube|new|another|other|these|those|all|the|all the) (?:tapes|taps|types|tips)\b", re.I), r"\1 tabs"),
    (re.compile(r"\bopen another (?:group|grew|croup)\b", re.I), "open another tab"),
    (re.compile(r"\b(tab|tabs|window|page|one|video) (?:2|two|to)$", re.I), r"\1 too"),
    (re.compile(r"\b(?:ship|chef|shipped|sift|sheft) (?=(?:it|that|this|the)\b.*\b(?:left|right)\b)", re.I), "shift "),
]


def mend(text: str) -> str:
    for pattern, right in HEARD_WRONG:
        text = pattern.sub(right, text)
    return text


# A sentence that stops here is not over yet: the speaker is thinking.
HANGS = re.compile(
    r"(?:^|\b)(?:and|or|then|but|so|also|because|if|when|while|than|the|a|an|my|your|this|its|his|her|their|to|in|on|at|for|with|of|from|that|which|who|about|into|by|as|is|are|was|"
    r"another|next|new|first|second|open|search|play|close|click|type|write|show|find|look|go|put|move|shift|switch|turn|set|make|send|tell|remind|call|add|"
    r"uh|um|umm|hmm|like|please|hey|munchi|okay|ok)$|"
    r"^(?:(?:in|on|to|at|from|into) )?(?:the |my |a |an |another |this |that |same |new )*(?:left|right|same|new|other|chrome|google|youtube|work)*\s*(?:tab|window|side|profile|page|side of the screen)$|"
    r"^(?:write|make|take|add) (?:a |me a )?note(?: that)?$|^remind me(?: (?:in|at|to|on))?(?: \w+){0,3}$(?<!to \w)|^(?:send|write) (?:a |an )?(?:message|email|mail|whatsapp)(?: to \w+)?$|"
    r"^(?:open|go to) \w+ and (?:play|search|open|find|look for|write)$", re.I)


# Words that are a whole command by themselves. Any other lone word is a scrap of a sentence or a noise.
ALONE = re.compile(
    r"(?:stop|yes|yeah|no|nope|okay|back|next|previous|pause|resume|play|undo|redo|save|enter|escape|copy|paste|cut|refresh|reload|mute|unmute|louder|quieter|brighter|darker|dimmer|"
    r"screenshot|cancel|again|repeat|retry|first|second|third|fourth|fifth|last|one|two|three|four|five|time|date|battery|lock|bye|goodbye|minimi[sz]e|maximi[sz]e|fullscreen|scroll|help)", re.I)


def only_a_scrap(words: str) -> bool:
    said = re.findall(r"[\w']+", words)
    return len(said) < 2 and not (said and ALONE.fullmatch(said[0]))


def unfinished(words: str) -> bool:
    """'Close the' and 'In another tab' want to go on. 'Close the tab' doesn't."""
    said = re.sub(r"[\s.,!?…-]+$", "", words.strip())
    if re.fullmatch(r"(?:stop|yes|no|back|next|pause|play|undo|save|enter|close it|play it|stop it)|.*\b(?:turn|switch|put|get) (?:it|that|this|the [\w ]+|[\w-]+) (?:on|off)|"
                    r".*\b(?:turn|switch) on|.*\b(?:log|sign|zoom) in|(?:.*\b)?(?:what|who|how much|where)(?: is|'s) (?:this|that)", said, re.I):
        return False
    return only_a_scrap(said) or not ALONE.fullmatch(said) and bool(HANGS.search(said))


KEEP_BACK = re.compile(
    r"(?:(?:no|oh|hey|wait|munchi|please|okay)[\s,.!]+)*(?:stop|cancel|halt|wait|(?:do not|don'?t|dont) (?:send|do|write)|never ?mind|leave it|not (?:that|this|him|her)|wrong(?: person| one)?)"
    r"(?:[\s,.!]+(?:stop|cancel|it|that|this|now|please|munchi|the message|the email|sending|sending it|wait|no))*", re.I)


def keep_back(words: str) -> bool:
    """'Stop', 'no, don't send it', 'wait wait': whatever is running has to end now."""
    return bool(KEEP_BACK.fullmatch(re.sub(r"[\s.,!?…-]+$", "", words.strip())))


QUICK, UNFINISHED = 0.6, 3.0  # seconds of silence


def patience(words: str, usual: float = 1.5, answering: bool = False) -> float:
    """How long to stay silent before acting. People stop to think, and often go on with "and then ..."."""
    said = re.sub(r"[\s.,!?…-]+$", "", words.strip())
    if answering or keep_back(said) or ALONE.fullmatch(said) or re.fullmatch(r"(?:stop|pause|resume|cancel|undo|close|mute) (?:it|that|this|the (?:music|song|video))|stop listening", said, re.I):
        return QUICK
    return max(UNFINISHED, usual) if unfinished(words) else usual


def tidy(text: str, ends: str = " ,.!?") -> str:
    text = mend(text.replace("’", "'").replace("“", '"').replace("”", '"').strip())
    return POLITE.sub("", text, count=1).strip(ends) if text else ""


# Things Munchi never does, whoever asks and whatever any brain thinks of it.
NOT_OURS = [
    (re.compile(r"^(?:permanently )?(?:delete|erase|wipe|trash|destroy|format)\b(?!.*\b(?:text|word|line|lines|sentence|that|function|button|comments?|class|variable|heading|section|part)\b$)", re.I), "I don't delete things. That stays in your hands."),
    (re.compile(r"^(?:transfer|wire)\b.*\d|^(?:send|pay|give)\b.*\b(?:\d+|rupees|rs|dollars|money)\b.*\b(?:to|for)\b(?!.*\b(?:message|saying|that)\b)|^pay\b.*\b(?:bill|fee|fees|rent)\b", re.I),
     "I don't move money. That stays in your hands."),
    (re.compile(r"^(?:buy|purchase|order|place an order)\b", re.I), "I don't buy things. I can open the shop's page for you."),
    (re.compile(r"^(?:shut ?down|power off|restart|reboot|turn off)(?: (?:the|my|this))? ?(?:laptop|computer|pc|system)?$", re.I), "I don't switch the laptop off, because then I'd be gone too."),
]


def not_ours(text: str) -> str:
    said = digits(tidy(text))
    return next((why for pattern, why in NOT_OURS if pattern.search(said)), "")


SITE = "|".join(sorted((re.escape(name) for name in FINDS), key=len, reverse=True))
ABOUT = r"(?:(?:the |a |an |some )?(?:page|article|video|videos|results|information|info|something)s? )?(?:about |on |of |for |called |named )?(?:the city of |(?-i:the |a |an |some ))?"  # "The Message" keeps its The
SITE_SEARCH = [
    re.compile(rf"^(?:open|go to|launch|visit) (?:the )?(?P<site>{SITE})(?: website| site)?[\s,]+(?:and |then |to )*(?:search|look|find|show me|get|check|type|write)(?: me)?(?: up| for)? ?{ABOUT}(?P<q>.+)$", re.I),
    re.compile(rf"^(?:search|look|find|show me|look up)(?: up| for)? ?{ABOUT}(?P<q>.+?) (?:on|in|from|at) (?:the )?(?P<site>{SITE})(?: website| site)?$", re.I),
    re.compile(rf"^(?:search|check) (?:the )?(?P<site>{SITE}) for {ABOUT}(?P<q>.+)$", re.I),
]


NEARLY_SITE = [
    re.compile(r"^(?P<a>(?:search|check) (?:the )?)(?P<site>[\w']{3,14})(?P<b> for .+)$", re.I), re.compile(r"^(?P<a>(?:open|go to|visit) (?:the )?)(?P<site>[\w']{3,14})(?P<b>(?: website| site)?[\s,]+(?:and|then) (?:search|look|find|show|check).+)$", re.I),
    re.compile(r"^(?P<a>(?:search|look|find|show me).+ (?:on|in|from) (?:the )?)(?P<site>[\w']{3,14})(?P<b>)$", re.I),
]


def _mend_site(said: str) -> str:
    """'Search Daris for a cover' means Daraz. Only the word in the website's place is mended."""
    for pattern in NEARLY_SITE:
        if found := pattern.match(said):
            heard = found["site"].replace("'", "")
            best = max(FINDS, key=lambda name: likeness(heard, name))
            if best != heard.lower() and likeness(heard, best) >= 78:
                return found["a"] + best + found["b"]
    return said


def _site_search(said: str) -> Call | None:
    said = _mend_site(said)
    for pattern in SITE_SEARCH:
        if found := pattern.match(said):
            query = found["q"].strip(" ,.")
            if not query or NEXT_TASK.search(query):
                return None
            site = found["site"].lower()
            if site in ("youtube", "google", "maps", "google maps"):
                return "search", {"query": query, "where": "maps" if "maps" in site else site}
            return "search_site", {"site": found["site"], "query": query}
    return None


def _sum(said: str) -> Call | None:
    shown = re.match(r"^(?:open|use|start) (?:the |my )?calculator[\s,]+(?:and |then |to )*(?P<rest>.+)$", said, re.I)
    if found := as_sum(shown["rest"] if shown else said):
        return "calculate", {"expression": found, **({"show": "yes"} if shown else {})}
    return None


def _reminds(said: str) -> bool:
    return bool(re.match(r"^(?:remind me|set a reminder)\b", said, re.I))


def _more_than_a_reminder(said: str, people: list[str]) -> list[Call] | None:
    """'Remind me in a minute to drink water and make the screen brighter' is a reminder and a task for the laptop."""
    if not _reminds(said) or not (split := NEXT_TASK.search(said)):
        return None
    first, rest = _one(said[: split.start()].strip(" ,.")), read(said[split.end():], people)
    plain = ("open_app", "open_website", "open_file", "search", "search_site", "note", "add_note")  # "and open the door" may be part of the reminder
    if first and first[0] == "set_alarm" and isinstance(rest, list) and not any(name in plain for name, _ in rest):
        return [first, *rest]
    return None


def read(text: str, people: list[str]) -> list[Call] | Unsure | None:
    """None means these rules can't tell, and the brain should decide."""
    said = tidy(text)
    if not said:
        return None
    message = _message(tidy(text, ' ,.'), people)  # a message keeps its question mark
    if message and TRANSLATE.search(said):
        return None  # writing it in another language needs the brain
    if message:
        name, args = message
        body = args["message"]
        if split := NEXT_TASK.search(body):
            rest = read(body[split.end():], people)
            if isinstance(rest, list):
                short = {**args, "message": body[: split.start()].strip(" ,.")}
                return Unsure(
                    f"Is “{body[split.start():].strip(' ,.')}” part of the message?",
                    [("No, it's another task", [(name, short), *rest]), ("Yes, send it all", [(name, args)])])
        return [(name, args)]
    if typed := re.match(r"type (?:in |the words? )?(?!.+ (?:in|into) the .+ (?:field|box|bar)$)(.+)$", tidy(text, " "), re.I | re.S):
        return [("type_text", {"words": typed[1]})]  # exactly as said, with its full stop
    if split := _more_than_a_reminder(said, people):
        return split
    if _reminds(said) and (more := NEXT_TASK.search(said)) and not re.search(rf"{TIME}$", said[more.end():], re.I):
        return None  # "remind me at 5 to call Ali and open the door": only the brain can tell what belongs to it
    if whole := _sum(said) or _in_another(said) or _in_profile(said) or _site_search(said) or _one(said):
        return [whole]
    parts = [p for p in NEXT_TASK.split(said) if p.strip()]
    if len(parts) > 1:
        calls: list[Call] = []
        for part in parts:
            found = read(part, people)
            if not isinstance(found, list):
                return None
            calls += found
        return _merge(calls)
    return None


PROFILE = re.compile(r"^(?P<task>.+)\s+(?:in|on|with|using|from|by)\s+(?:my |the )?(?P<who>[\w.' ]{2,30}?)(?:\s+chrome)?\s+(?:profile|account)$", re.I)
ONLY_PROFILE = re.compile(
    r"^(?:open|launch|start|switch to|go to)\s+(?:up\s+)?(?:(?:google )?chrome\s+(?:in |with |using |on )?)?(?:my |the )?"
    r"(?P<who>[\w.' ]{2,30}?)(?:\s+chrome)?\s+(?:profile|account)(?:\s+(?:in|on|of)\s+(?:google )?chrome)?$", re.I)


ALWAYS = re.compile(
    r"^(?:(?:from now on|always)[\s,]+)?(?:always )?(?:use|open everything in|do everything in|work in) (?:my |the )?(?P<who>.{2,30}?)(?: chrome)?(?: profile| account)?"
    r"(?P<tail> from now on| by default| always| for everything)?$", re.I)


WEB_TASKS = ("open_website", "search", "search_site", "play_video")
SITE_THEN_TASK = re.compile(
    rf"^(?P<site>(?:open|go to|launch|visit) (?:the )?(?:{SITE})(?: website| site)?) (?:in|on|with|using) (?:my |the )?(?P<who>[\w.' ]{{2,30}}?)(?: chrome)? (?:profile|account)"
    r"(?P<task>[\s,]+(?:and |then |to )*(?:search|look|find|show me|get|check|type|write)\b.+)$", re.I)
PROFILE_THEN_TASK = re.compile(
    r"^(?:open|use|go to|switch to|in) (?:my |the )?(?P<who>[\w.' ]{2,30}?)(?: chrome)? (?:profile|account)[\s,]+(?:and |then |to )*(?P<task>.+)$", re.I)


IN_ANOTHER = re.compile(r"^(?P<task>.+?),? (?:in|on|into) (?:another|a new|a second|a different|a separate) (?:chrome |browser )?(?P<what>tab|window)$|^(?:in|on) (?:another|a new|a second) (?P<what2>tab|window),? (?P<task2>.+)$", re.I)


def _in_another(said: str) -> Call | None:
    """'Open GitHub in another tab' and 'in another tab open GitHub'."""
    if found := IN_ANOTHER.match(said):
        task, what = found["task"] or found["task2"], found["what"] or found["what2"]
        call = _in_profile(task) or _site_search(task) or _one(task)
        if call and call[0] in WEB_TASKS:
            return call[0], {**call[1], "another": "window" if what.lower() == "window" else "yes"}
    return None


def _in_profile(said: str) -> Call | None:
    """'Open YouTube in my work profile' means the user's own Chrome, not Munchi's."""
    if (found := ALWAYS.match(said)) and (re.search(r"profile|account|own chrome", said, re.I) or found["tail"]) and not NEXT_TASK.search(said):
        who = found["who"]
        return "use_profile", {"profile": "munchi" if re.match(r"(?:your|munchi)", who, re.I) else who}
    if found := re.match(rf"^(?:open|play|show|start) (?P<it>{IT}|the (?:video|song|music|website|page))(?: again)? (?:in|on|with) (?:my |the )?(?P<who>[\w.' ]{{2,30}}?)(?: chrome)? (?:profile|account)$", said, re.I):
        return "open_again", {"profile": found["who"]}
    if found := SITE_THEN_TASK.match(said):  # "open GitHub in my work profile and search for robots"
        said = f"{found['site']}{found['task']} in my {found['who']} profile"
    elif (found := PROFILE_THEN_TASK.match(said)) and (_site_search(found["task"]) or (_one(found["task"]) or [""])[0] in WEB_TASKS):
        said = f"{found['task']} in my {found['who']} profile"
    if (found := PROFILE.match(said)) and (call := _site_search(found["task"]) or _one(found["task"])):
        name, args = call
        if name in WEB_TASKS:
            return name, {k: v for k, v in args.items() if k != "browser"} | {"profile": found["who"]}
        if name == "open_app" and re.fullmatch(r"(?:google )?chrome|browser", args["name"], re.I):
            return "open_chrome_profile", {"profile": found["who"]}
    if found := ONLY_PROFILE.match(said):
        return "open_chrome_profile", {"profile": found["who"]}
    return None


LANGUAGE = (r"(?:roman urdu|urdu|hindi|tamil|punjabi|sindhi|pashto|balochi|saraiki|arabic|persian|farsi|turkish|french|german|spanish|"
            r"italian|chinese|japanese|korean|russian|portuguese|bengali|bangla|telugu|english)")
TRANSLATE = re.compile(
    # "in Tamil" is often heard as "and Tamil"
    rf"\b(?:in|and|an|into|on) {LANGUAGE}\b\s*(?:saying|that|say|telling|to say|and say|:|,)|\bin {LANGUAGE}\W*$|\btranslate\b|\b{LANGUAGE} (?:message|msg|text|email|mail)\b", re.I)


def _merge(calls: list[Call]) -> list[Call]:
    """'Open settings and change the theme' is one job, because changing the theme opens Settings."""
    merged = []
    for i, call in enumerate(calls):
        later = {name for name, _ in calls[i + 1:]}
        if call[0] == "open_settings" and later & {"set_theme", "set_accent"}:
            continue
        if call[0] == "open_website" and call[1]["site"].lower() == "youtube" and "play_video" in later:
            continue
        if call[0] == "open_app" and re.fullmatch(r"(?:google )?chrome|browser", call[1]["name"], re.I) and later & {*WEB_TASKS}:
            continue  # the page opens Chrome by itself
        merged.append(call)
    return merged


# Messages come first, because their text can contain any other command.

def _message(said: str, people: list[str]) -> Call | None:
    same = re.match(
        rf"(?:send|forward) (?:{IT}|the same (?:message|msg|text)|that (?:message|msg|text))(?: message)? to (?P<who>[\w' ]{{2,30}}?)(?: too| also| as well)?$", said, re.I)
    if same:
        return "send_whatsapp", {"to": same["who"], "message": "{same message}"}
    found = re.match(
        rf"(?:(?:open|go to|start)\s+{APP}\s*[,.]?\s*(?:and\s+)?(?:then\s+)?)?"
        rf"(?:(?:send|write|drop)\s+(?:an?\s+|the\s+)?(?P<kind>{APP}\s+(?:message|msg|text)|{APP}|message|msg|text|e-?mail|mail)"
        rf"(?:\s+on\s+(?P<on>{APP}))?\s+(?:to|for)\s+|(?P<verb>message|msg|text|tell|whats\s?app|e-?mail)\s+(?:to\s+)?)(?P<rest>.+)$", said, re.I | re.S)
    if not found:
        # "send Zohaib a message saying hello"
        found = re.match(
            rf"(?:(?:open|go to)\s+{APP}\s*[,.]?\s*(?:and\s+)?(?:then\s+)?)?send\s+(?P<who>[\w' ]{{2,30}}?)\s+(?:an?\s+)?"
            rf"(?P<kind>(?:{APP}\s+)?(?:message|msg|text)|e-?mail|mail){SAYING}(?P<body>.+)$", said, re.I | re.S)
        if not found:
            return None
        kind, who, body = found["kind"], found["who"], found["body"]
    else:
        kind = found["kind"] or found["verb"]
        who, body = _who_and_what(found["rest"], people)
        if not who or not body:
            return None
        if (found["verb"] or "").lower() == "tell" and not re.fullmatch(HIM, who, re.I) and max((likeness(who, p) for p in people), default=0) < 74:
            return None  # "tell me a joke" is not a message
    email = bool(re.match(r"e-?mail|mail", kind, re.I))
    who = re.sub(rf"\s+(?:on|in|through|via|by)\s+{APP}$", "", who.strip(" ,."), flags=re.I)
    body = body.strip(' "\n')
    if email:
        return "send_email", {"to": who, "message": body[:1].upper() + body[1:]}
    return "send_whatsapp", {"to": who, "message": body}


def _who_and_what(rest: str, people: list[str]) -> tuple[str, str]:
    marked = re.match(rf"(?P<who>[\w'. ]{{1,40}}?)(?:\s+(?:on|via)\s+{APP})?{SAYING}(?P<body>.+)$", rest, re.I | re.S)
    if marked and len(marked["who"].split()) <= 4:
        return marked["who"], marked["body"]
    words = rest.split()
    if len(words) > 1 and re.fullmatch(HIM, words[0], re.I):
        return words[0], " ".join(words[2:] if words[1].lower() == "that" and len(words) > 2 else words[1:])
    for count in (3, 2, 1):
        who = " ".join(words[:count]).strip(",.:")
        if len(words) > count and max((likeness(who, p) for p in people), default=0) >= 90:
            return who, " ".join(words[count:])
    return "", ""


def _one(said: str) -> Call | None:
    plain = re.sub(r"\s+", " ", re.sub(r"\bper cent\b|%", " percent", said.lower())).strip(" .,!?")
    low = re.sub(r"\s+", " ", digits(plain)).strip()
    for pattern, build in RULES:
        if found := re.fullmatch(pattern, low):
            call = build(found)
            if call and call[1].keys() & FREE_TEXT and (as_said := re.fullmatch(pattern, plain)):
                call = build(as_said) or call  # "One Direction" must not become "1 Direction"
            if call:
                # Keep the user's own capitals and spelling for free text.
                name, args = call
                return name, {k: _as_said(v, said) if isinstance(v, str) else v for k, v in args.items()}
    return None


FREE_TEXT = {"name", "query", "site", "about", "words", "field"}


def _as_said(value: str, said: str) -> str:
    at = said.lower().find(value.lower())
    return said[at: at + len(value)] if at >= 0 and len(value) > 3 and value not in _FIXED else value


_FIXED = {"dark", "light", "switch", "down", "mute", "unmute", "wifi", "bluetooth", "close", "focus", "left", "right",
          "play", "pause", "next", "previous", "chrome", "firefox", "time", "date", "battery", "today", "yesterday", "same", "another", "alarm", "timer", "reminder"}


def _level(kind: str):
    def build(m):
        words, n = m[0], re.search(r"\d+", m[0])
        if re.search(r"\b(?:and|then)\b", words):
            return None  # there is a second task in there
        percent = {"percent": int(n[0])} if n else {}
        if re.search(r"\b(full|maximum|max)\b", words):
            return kind, {"change": "set", "percent": 100}
        by = re.search(r"\bby\b", words)
        if re.search(r"\b(up|increase|raise|louder|brighter|more)\b", words):
            return kind, {"change": "up" if by or not n else "set", **percent}
        if re.search(r"\b(down|decrease|reduce|lower|quieter|dimmer|less)\b", words):
            return kind, {"change": "down" if by or not n else "set", **percent}
        return (kind, {"change": "set", **percent}) if n else None

    return build


SWITCH = {"wi-fi": "wifi", "wifi": "wifi", "wi fi": "wifi", "bluetooth": "bluetooth", "do not disturb": "do_not_disturb",
          "don't disturb": "do_not_disturb", "night light": "night_light", "night mode": "night_light"}
THING = r"(?P<what>wi-?\s?fi|bluetooth|do not disturb|don't disturb|night light|night mode)"
GET = r"(?:set|turn|make|change|put|increase|decrease|raise|reduce|lower)"
KEYS = {"copy": "copy", "copy it": "copy", "copy that": "copy", "paste": "paste", "paste it": "paste", "cut": "cut", "save": "save",
        "save it": "save", "save this": "save", "save the file": "save", "save this file": "save", "redo": "redo",
        "select all": "select_all", "select everything": "select_all", "press enter": "enter", "enter": "enter",
        "new tab": "new_tab", "open a new tab": "new_tab", "open new tab": "new_tab", "close tab": "close_tab",
        "close this tab": "close_tab", "close the tab": "close_tab", "next tab": "next_tab", "refresh": "refresh",
        "refresh the page": "refresh", "reload": "refresh", "go back": "back", "full screen": "full_screen",
        "zoom in": "zoom_in", "zoom out": "zoom_out", "scroll down": "scroll_down", "scroll up": "scroll_up", "print": "print"}


def _settings(name: str) -> Call | None:
    name = re.sub(r"wi-?\s?fi", "wifi", name).strip()
    page = {"notification": "notifications", "volume": "sound", "audio": "sound", "screen": "display", "displays": "display", "battery": "power",
            "theme": "appearance", "wallpaper": "background", "internet": "network"}.get(name, name)
    return ("open_settings", {"page": page}) if page in PAGES else None


def _which(name: str) -> dict:
    """'This window' is the one in front. 'It' and 'that' are the last thing Munchi opened."""
    name = re.sub(r"^the ", "", name.strip())
    return {} if name in ("this", "window", "current", "current one") else {"name": name}


NEW_ONE = re.compile(r"(?:the |an? )?(?:new|another|second|blank|empty|fresh)(?: (?:blank|empty|new))?(?: (?P<a>(?!tab\b|window\b|document\b)[\w ]+?))?(?: (?:window|document|presentation|spreadsheet|sheet|workbook))?(?: (?:in|of|with) (?P<b>[\w ]+))?", re.I)


def _open(m):
    if NEXT_TASK.search(m["name"]):
        return None
    if (new := NEW_ONE.fullmatch(m["name"].strip())) and (re.search(r"window|document|presentation|sheet|workbook", m["name"]) or not address_for(new["a"] or "")):
        page = re.search(r"\b(document|presentation|spreadsheet|sheet|workbook)\b", m["name"])
        usual = {"document": "word", "presentation": "powerpoint"}.get(page[1], "excel") if page else "this"
        app = re.sub(r"^(?:the|my) ", "", (new["b"] or (new["a"] if new["a"] not in ("presentation", "spreadsheet", "sheet", "workbook") else "") or usual).strip())
        if not re.search(r"\b(?:tab|page|website|video|song|file|folder|chat|message|email|mail|note)\b", app) and not address_for(app):
            return "open_app", {"name": app, "new": "yes"}
    name = re.sub(r"^(?:the|my|a|an)\s+|\s+(?:app|application|website|site)$", "", m["name"]).strip()
    if re.search(r"\b(?:file|folder|document|pdf)\b", m["name"]) and name not in ("files", "file manager"):
        return "open_file", {"name": re.sub(r"\b(?:file|folder|document|called|named)\b", "", name).strip() or name}
    browser = re.search(r"^(.*?)\s+(?:in|on|with)\s+(?:my\s+(?:own\s+)?)?(firefox|chrome|google chrome)$", name)
    if browser and address_for(browser[1]):
        return "open_website", {"site": browser[1], "browser": "firefox" if browser[2] == "firefox" else "chrome"}
    if address_for(name):
        return "open_website", {"site": name}
    return ("open_app", {"name": name}) if len(name.split()) <= 4 else None


def _alarm(m):
    group = m.groupdict()
    kind = group.get("kind") or ("reminder" if "remind" in m[0] else "alarm")
    time = (group.get("time") or "").strip()
    if kind == "timer" and not time.startswith("in "):
        time = f"in {time}"
    label = (group.get("label") or "").strip()
    return "set_alarm", {"kind": kind, "time": time, **({"label": label} if label else {})}


TIME = (r"(?:(?:at|for|in|after)\s+)?(?:tomorrow\s+(?:morning\s+)?(?:at\s+)?)?(?:half past |quarter past )?"
        r"(?:\d{1,4}(?:[: ]\d{2})?\s*(?:a\.?\s?m\.?|p\.?\s?m\.?|o'?clock|seconds?|minutes?|mins?|hours?)?|noon|midnight|half an hour|an hour)"
        r"(?:\s+(?:and\s+)?\d+\s+(?:minutes?|seconds?))?(?:\s+(?:tomorrow|today|in the morning|in the evening|at night|from now))*")
WHO = r"(?P<who>[a-z][a-z' ]{1,30}?)"
RS = r"(?:rs\.?\s*|rupees?\s*)?(?P<n>\d+)(?:\s*(?:rs|rupees?))?"
CREDIT = r"(?:udhaar|udhar|udhaar|udar|credit|loan|debt)"

BIT = r"(?:a (?:little|bit|little bit|tad) |slightly |much |even )?(?:more )?"
IT_IS = r"(?:the |my |this )?(?:screen|laptop|display|it|it's|sound|music|volume|video|song)?(?:'s| is|s)? ?(?:way |a bit |a little |far )?too"

def bare(query: str) -> str:
    """'the Karachi weather' is about Karachi weather, but "The Message" is a film."""
    return re.sub(r"^(?:the|a|an|some) ", "", query)


RULES: list[tuple[str, object]] = [
    (r"(?:move|put|shift|switch|place|drag|slide|bring|set|take)(?P<n>(?: (?!to\b|on\b|in\b|into\b)[\w,']+){1,5}?),?(?: to| on| onto| in| into| at)?(?: the| my)? (?P<s>left|right)(?:[- ]?hand)?(?: side| half)?(?: of the screen)?(?: too| also| as well)?",
     lambda m: ("window", {"move": m["s"].lower(), **_which(m["n"].strip(" ,"))})),
    (r"close (?P<n>(?:that|the)(?: (?:chrome|google|youtube|browser|last|other))? (?:tab|page|one|profile)|that(?: (?:chrome|google|youtube|browser|last|other))? window)(?: too| also| as well)?", lambda m: ("window", {"move": "close", "name": m["n"].lower()})),
    # "Close" is often heard as "post", "pose" or "clothes". Nothing else makes sense in front of these words.
    (r"(?:now |then )?(?:close|shut|post|pose|clothes|cloths|cause|chose|closed|hose|goes|quit) (?:down )?(?:everything|all|all|(?:all )?(?:the |those |these )?(?:chrome )?(?:windows|things|pages|tabs|tapes|profiles|profile|apps|websites)|every (?:window|tab|profile|thing))(?: that)? (?:you(?:'ve| have)?|munchi) (?:just )?open(?:ed)?",
     lambda m: ("close_opened", {})),
    (r"(?:write|make|take|add|save|leave|keep) (?:me )?(?:a |the )?(?:quick |short |small )?note (?:that|saying|to self|about the fact that|:)[\s:,]*(?P<x>.+)", lambda m: ("note", {"words": m["x"]})),
    (r"(?:please )?(?:note|note down|remember)(?: down)? that (?P<x>.+)", lambda m: ("note", {"words": m["x"]})),
    (r"(?:what did i (?:note|write down|ask you to (?:note|remember))|what (?:is|are|was) (?:in )?my notes?|(?:read|show|tell)(?: me)?(?: all)? my notes?)(?: down)?(?: (?:about|on|for|regarding) (?P<x>.+))?",
     lambda m: ("read_notes", {"about": m["x"]} if m["x"] else {})),
    # Complaints mean the opposite of the word in them
    (rf"{IT_IS} (?:dark|dim)", lambda m: ("set_brightness", {"change": "up"})), (rf"{IT_IS} bright", lambda m: ("set_brightness", {"change": "down"})),
    (rf"{IT_IS} (?:loud|noisy|high)", lambda m: ("set_volume", {"change": "down"})), (rf"{IT_IS} (?:quiet|low|soft|silent)", lambda m: ("set_volume", {"change": "up"})),
    (rf"(?:make|turn) (?:it|the (?:screen|display|laptop)) {BIT}(?:brighter|up in brightness)", lambda m: ("set_brightness", {"change": "up"})),
    (rf"(?:make|turn) (?:it|the (?:screen|display|laptop)) {BIT}(?:dimmer|darker)", lambda m: ("set_brightness", {"change": "down"})),
    (rf"(?:make|turn) (?:it|the (?:sound|music|volume|song|video)) {BIT}(?:louder)", lambda m: ("set_volume", {"change": "up"})),
    (rf"(?:make|turn) (?:it|the (?:sound|music|volume|song|video)) {BIT}(?:quieter|softer)", lambda m: ("set_volume", {"change": "down"})),
    # Theme and looks
    (r"(?:.*\b)?(?:theme|mode|desktop|appearance|laptop|screen)\b.*\b(?P<m>dark|light|black|white)\b(?: (?:mode|theme|one))?",
     lambda m: ("set_theme", {"mode": {"black": "dark", "white": "light"}.get(m["m"], m["m"])})),
    (r"(?:(?:turn on|switch to|set|enable|use|go to|make it|change to) )?(?:the )?(?P<m>dark|light) (?:mode|theme)(?: on)?",
     lambda m: ("set_theme", {"mode": m["m"]})),
    (r"turn off (?:the )?(?P<m>dark|light) (?:mode|theme)", lambda m: ("set_theme", {"mode": "light" if m["m"] == "dark" else "dark"})),
    (rf"(?:change|set|make|turn|switch) (?:the |my )?(?:desktop )?(?:accent|theme|desktop)? ?(?:colou?r)? ?(?:to )?(?P<c>{'|'.join(ACCENTS)})(?: colou?r)?",
     lambda m: ("set_accent", {"colour": m["c"]})),
    (r"(?:change|switch|toggle) (?:the |my )?(?:desktop |laptop )?theme", lambda m: ("set_theme", {"mode": "switch"})),
    (r"(?:change|switch|set) (?:the |my )?(?:desktop )?(?:wallpaper|background)(?: to (?P<a>.+))?",
     lambda m: ("change_wallpaper", {"about": m["a"]} if m["a"] else {})),
    # Sound and brightness
    (r"(?P<x>mute|unmute)(?: (?:the |my )?(?:sound|volume|laptop|audio|it))?", lambda m: ("set_volume", {"change": m["x"]})),
    (r"turn (?:the )?(?:sound|volume|audio) (?P<x>on|off)|turn (?P<y>on|off) (?:the )?(?:sound|volume|audio)",
     lambda m: ("set_volume", {"change": "unmute" if (m["x"] or m["y"]) == "on" else "mute"})),
    (rf"(?:{GET} )?(?:it |up |down )?(?:the |my )?(?:sound|volume)\b.*|(?:make it |a bit )?(?:louder|quieter)", _level("set_volume")),
    (rf"(?:{GET} )?(?:up |down )?(?:the |my )?(?:screen )?brightness\b.*|(?:make (?:it|the screen) )?(?:brighter|dimmer)", _level("set_brightness")),
    # Switches
    (rf"(?:turn|switch) (?P<s>on|off) (?:the |my )?{THING}(?: mode)?|(?:turn|switch) (?:the |my )?{THING.replace('what', 'what2')} (?P<s2>on|off)",
     lambda m: ("switch", {"what": SWITCH[re.sub(r'wi.?fi', 'wifi', m["what"] or m["what2"])], "state": m["s"] or m["s2"]})),
    # Turning notifications off means turning do not disturb on.
    (r"(?:turn|switch) (?P<s>on|off) (?:all )?(?:the |my )?notifications|(?:turn|switch) (?:all )?(?:the |my )?notifications (?P<s2>on|off)|(?P<m>mute|silence|stop|hide) (?:all )?(?:the |my )?notifications",
     lambda m: ("switch", {"what": "do_not_disturb", "state": "off" if (m["s"] or m["s2"]) == "on" else "on"})),
    (rf"(?P<s>enable|disable) (?:the )?{THING}",
     lambda m: ("switch", {"what": SWITCH[re.sub(r'wi.?fi', 'wifi', m["what"])], "state": "on" if m["s"] == "enable" else "off"})),
    # The laptop
    (r"(?:open |go to |show )?(?:the |my )?settings", lambda m: ("open_settings", {})),
    (r"(?:(?:open |go to |show )(?:the |my )?)?settings (?:and |then |, ?)*(?:go to|open|show)(?: me)? (?:the |my )?(?P<p2>[\w -]+?)(?: page| section| settings| part)?|"
     r"(?:open |go to |show )(?:the |my )?(?P<p>[\w-]+) (?:settings|page (?:in|of) (?:the )?settings)", lambda m: _settings(m["p"] or m["p2"])),
    (r"lock (?:the |my )?(?:screen|laptop|computer)", lambda m: ("lock_screen", {})),
    (r"(?:take|capture) (?:a |the )?screen ?shot(?: of .*)?|screen ?shot", lambda m: ("take_screenshot", {})),
    (r"(?:what(?:'s| is) the time|what time is it|tell me the time)(?: now)?", lambda m: ("tell", {"what": "time"})),
    (r"what(?:'s| is) (?:the |today's )?(?:date|day)(?: today)?|what day is it(?: today)?", lambda m: ("tell", {"what": "date"})),
    (r"(?:(?:how much|what(?:'s| is)|check|tell me|show me)(?: the| my| about the)? )?battery(?: level| percentage| status| left| life)?(?: is| do i have| have i got)?(?: left| now| at)?", lambda m: ("tell", {"what": "battery"})),
    (r"(?:show|go to) (?:the |my )?desktop|(?:hide|minimi[sz]e) (?:all(?: the)?|everything|all windows|all the windows)", lambda m: ("show_desktop", {})),
    (r"undo (?:that|it|the last (?:one|change|thing|setting))|(?:put|change) it back", lambda m: ("undo_last", {})),
    # Windows
    (r"close (?:both|all|everything|them|them all|all windows|both windows|the windows)(?: of (?:them|these|those))?(?: (?:that |which )?you(?:'ve| have)? open(?:ed)?)?(?: windows)?", lambda m: ("close_opened", {})),
    (r"(?P<v>close|minimi[sz]e|maximi[sz]e) (?:the |my )?(?P<n>.+?)(?: window| app)?",
     lambda m: ("window", {"move": m["v"].replace("z", "s"), **_which(m["n"])})
     if m["n"] not in ("tab", "this tab") and len(m["n"].split()) <= 4 else None),
    (r"(?:(?:put|move|place|snap) )?(?:the |my )?(?P<n>.+?)(?: window)? (?:on|to|onto) (?:the )?(?P<s>left|right)(?: side| half)?(?: of the screen)?",
     lambda m: ("window", {"move": m["s"], **_which(m["n"])}) if len(m["n"].split()) <= 4 else None),
    (rf"(?:bring|show)(?: me)? (?P<n>{IT}|the (?:video|music|song|page|website|app|document))(?: back| again| to the front| up| here)*|(?:go|switch) back to (?P<n2>{IT})",
     lambda m: ("window", {"move": "focus", **_which(m["n"] or m["n2"])})),
    (rf"make (?P<n>{IT}|the (?:video|page|window|app)) (?:full ?screen|bigger|big|fill the screen|larger)", lambda m: ("window", {"move": "maximise", **_which(m["n"])})),
    (r"(?:switch|go back) to (?:the |my )?(?P<n>[\w ]+?)(?: window| app)?",
     lambda m: ("window", {"move": "focus", "name": m["n"]}) if len(m["n"].split()) <= 3 else None),
    # Shortcuts in the open app
    (rf"(?:press )?(?P<k>{'|'.join(sorted(map(re.escape, KEYS), key=len, reverse=True))})", lambda m: ("shortcut", {"what": KEYS[m["k"]]})),
    (r"undo", lambda m: ("shortcut", {"what": "undo"})),
    (r"type (?:in |the words? )?(?P<w>.+)", lambda m: ("type_text", {"words": m["w"]})),
    # Anything on the screen, by its name
    (r"(?:click|press|tap|hit|push)(?: on)? (?:the )?(?P<n>.+)", lambda m: ("click", {"name": m["n"]}) if not re.search(r"^(?:enter|escape|key|first|second|third|last)\b", m["n"]) else None),
    (r"(?:write|type|put|enter) (?P<w>.+?) (?:in|into|in to) the (?P<f>.+?)(?: field| box| bar)", lambda m: ("fill_in", {"field": m["f"], "words": m["w"], "enter": "yes" if "search" in m["f"] else "no"})),
    (r"(?:what(?:'s| is| do you see)? (?:on|in) (?:my |the |this )?(?:screen|window|page)|read (?:this|the|my)(?: page| screen| window| email| article)?(?: (?:to me|out loud|aloud))?|(?:summari[sz]e|explain) (?:this|the)(?: page| screen| window| email| article)?)(?: for me)?",
     lambda m: ("read_screen", {"question": m[0]})),
    # Media and web
    (rf"(?:play|start|repeat) (?P<n>{IT}|(?:the|that|this) (?:same )?(?:video|song|music))(?: once| one)?(?: more| again)(?: time)?|(?:play|start) (?:it|that) from the (?:start|beginning)|replay(?: .*)?",
     lambda m: ("play_more", {"which": "same"})),
    (r"(?:play |put on |give me )?(?:another|a different|some other|one more)(?: (?:one|song|video|music|track))?|(?:play )?something else|(?:skip|change) (?:this|the|that) (?:song|video|music|one)|next one|play the next one|i don't like (?:this|that|it)(?: song| one| video)?",
     lambda m: ("play_more", {"which": "another"})),
    (rf"(?:open|reopen|start|show me) (?P<n>{IT}|the (?P<w>video|music|song|website|page|app|file|document|letter))(?: again| back up| once more)|reopen (?:the |my )?(?P<w2>.+)",
     lambda m: ("open_again", {"what": m["w"] or m["w2"]} if m["w"] or m["w2"] else {})),
    (r"(?P<x>pause|resume|continue)(?: (?:the |this |that )?(?:music|video|song|track|lofi|it|that|playing))?|play (?:the )?(?:music|video)|(?:play|start|un ?pause) (?:it|that)|stop (?:the )?(?:music|video|song)",
     lambda m: ("media", {"what": "pause" if m["x"] == "pause" or m[0].startswith("stop") else "play"})),
    (r"(?P<x>next|previous|skip)(?: (?:the |this )?(?:song|video|track))", lambda m: ("media", {"what": "previous" if m["x"] == "previous" else "next"})),
    (r"(?:open youtube and )?(?:search|find|look up|look for)(?: for)? (?P<q>.+?) on (?P<w>youtube|google|maps|google maps)",
     lambda m: ("search", {"query": bare(m["q"]), "where": m["w"].split()[-1]})),
    (r"(?:search|look)(?: (?P<w>youtube|google maps|google|maps|the web|the internet|online))?(?: for| up)? (?P<q>.+)",
     lambda m: ("search", {"query": bare(m["q"]), "where": m["w"].split()[-1] if m["w"] in ("youtube", "google", "maps", "google maps") else "google"})),
    (r"google (?P<q>(?!chrome|maps|drive|calendar|docs).+)", lambda m: ("search", {"query": bare(m["q"]), "where": "google"})),
    (r"(?:pause|stop) (?:the )?(?!(?:it|that|this)$).{2,40}", lambda m: ("media", {"what": "pause"})),
    (r"(?:play|open|click|press|start|watch) (?:on )?(?:the )?(?P<n>(?:first|1st|second|2nd|third|3rd|fourth|fifth|last|top|next) (?:video|one|result|link|song|item|option)|one at the top)(?: (?:there|here|for me|now|please|on (?:the|this) page))*",
     lambda m: ("click", {"name": f"the {m['n']}"})),
    (r"(?:open youtube and )?play (?P<q>.+?)(?: on youtube| in youtube| from youtube)?", lambda m: None if NEXT_TASK.search(m["q"]) else ("play_video", {"query": m["q"]})),
    # Alarms
    (rf"(?:set|put|make|start|create)(?: up)? (?:me )?(?:an? |the )?(?P<kind>alarm|timer) (?P<time>{TIME})", _alarm),
    (rf"wake me up (?P<time>{TIME})", _alarm),
    (r"(?:set|start|put) (?:an? |the )?(?P<time>\d+ (?:seconds?|minutes?|hours?)) (?P<kind>timer)", _alarm),
    (rf"remind me (?P<time>{TIME}) (?:to|that|about) (?P<label>.+)", _alarm),
    (rf"(?:remind me|set a reminder) (?:to |that |about |for )?(?P<label>.+?) (?P<time>{TIME})", _alarm),
    # Ledger
    (rf"(?:write|note|add|put|save)(?: down)?(?: that)? {RS} (?:of )?{CREDIT} (?:for|to|of|from|against|in) {WHO}(?:'s (?:name|account|ledger))?",
     lambda m: ("ledger_add", {"person": m["who"], "amount": int(m["n"]), "way": "owes_me"})),
    (rf"(?:write|note|add|put|save)(?: down)? {WHO}'s? {CREDIT} (?:of )?{RS}",
     lambda m: ("ledger_add", {"person": m["who"], "amount": int(m["n"]), "way": "owes_me"})),
    (rf"(?:(?:write|note|add)(?: down)?(?: that)? )?{WHO} (?:owes me|took|borrowed) {RS}(?: (?:from me|on credit))?",
     lambda m: ("ledger_add", {"person": m["who"], "amount": int(m["n"]), "way": "owes_me"})),
    (rf"(?:(?:write|note|add)(?: down)?(?: that)? )?{WHO} (?:paid me|paid|returned|gave back|gave me)(?: back)? {RS}(?: back)?",
     lambda m: ("ledger_add", {"person": m["who"], "amount": int(m["n"]), "way": "paid_me"})),
    (rf"(?:(?:write|note|add)(?: down)?(?: that)? )?i owe {WHO} {RS}",
     lambda m: ("ledger_add", {"person": m["who"], "amount": int(m["n"]), "way": "i_owe"})),
    (rf"how much does {WHO} owe(?: me)?|what(?:'s| is) {WHO.replace('who', 'who2')}'s (?:{CREDIT}|balance)",
     lambda m: ("ledger_read", {"person": m["who"] or m["who2"]})),
    (rf"(?:show|open|read)(?: me)? (?:the |my )?(?:{CREDIT}|ledger|hisaab|hisab)(?: ledger| list)?|who owes me(?: money)?", lambda m: ("ledger_read", {})),
    # Daily memory
    (r"who did i (?:message|text|email|talk to|contact|write to|speak to)(?: (?P<d>today|yesterday))?",
     lambda m: ("memory", {"day": m["d"] or "today", "only": "messages"})),
    (r"what did i do(?: (?P<d>today|yesterday))?|(?:show|read)(?: me)? (?:my |today's |the )?(?:daily )?(?:memory|history|day)",
     lambda m: ("memory", {"day": m["d"] or "today"})),
    # Opening things. Last, because it matches almost anything.
    (r"(?:open|launch|start|run|go to|show me|visit)(?: up)? (?P<name>.+)", _open),
]
