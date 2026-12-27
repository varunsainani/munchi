"""Turning spoken English into numbers, times and names."""

from __future__ import annotations

import re
from datetime import datetime, timedelta

from rapidfuzz import fuzz

ONES = {w: i for i, w in enumerate(
    "zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen fifteen sixteen seventeen eighteen nineteen".split())}
TENS = {w: i * 10 for i, w in enumerate("_ _ twenty thirty forty fifty sixty seventy eighty ninety".split()) if w != "_"}
BIG = {"hundred": 100, "thousand": 1000, "lakh": 100_000, "lac": 100_000}
NUMBER_WORD = r"(?:%s)" % "|".join([*ONES, *TENS, *BIG])


NOT_A_NUMBER = "another|this|that|next|last|the|which|other|different|new|old|same|first|second|third|previous|better|good|nice|every|any|some|no"

SCALE = {**BIG, "hundred": 100, "thousand": 1000, "lakh": 100_000, "lac": 100_000, "million": 1_000_000, "crore": 10_000_000}


def digits(text: str) -> str:
    """'fifty percent' becomes '50 percent' and '2,000' becomes '2000'."""
    text = re.sub(r"(?<=\d),(?=\d{2,3}\b)", "", text)
    # "3 lakh" and "2 thousand 5 hundred" from a recogniser that writes digits
    part = rf"(\d+(?:\.\d+)?)\s+({'|'.join(SCALE)})s?\b"
    text = re.sub(rf"\b{part}(?:\s+(?:and\s+)?{part})*".replace("(\\d", "(?:\\d"), lambda m: str(round(sum(float(n) * SCALE[big.lower()] for n, big in re.findall(part, m[0], re.I)))), text, flags=re.I)
    # In "another one" and "one more time" it is not a number.
    text = re.sub(rf"\b({NOT_A_NUMBER})\s+one\b(?!\s+(?:hundred|thousand|lakh|lac)\b)|\bone(?=\s+more\b)", lambda m: f"{m[1]} \0" if m[1] else "\0", text, flags=re.I)

    def swap(match: re.Match) -> str:
        total = current = 0
        before = []
        for word in re.split(r"[\s-]+", match[0].lower()):
            # "six thirty" and "nine fifteen" are times, not 36 and 24.
            if 1 <= current <= 12 and not total and (word in TENS or ONES.get(word, 0) >= 10):
                before, current = [*before, str(current)], 0
            if word in ONES:
                current += ONES[word]
            elif word in TENS:
                current += TENS[word]
            elif word == "hundred":
                current = max(current, 1) * 100
            elif word in BIG:
                total, current = total + max(current, 1) * BIG[word], 0
        return " ".join([*before, str(total + current)])

    text = re.sub(rf"\b{NUMBER_WORD}(?:(?:\s+and\s+|[\s-]+){NUMBER_WORD})*\b", swap, text, flags=re.I)
    return text.replace("\0", "one")


UNITS = {"second": 1, "sec": 1, "minute": 60, "min": 60, "hour": 3600, "hr": 3600}


def when(text: str, now: datetime | None = None) -> datetime | None:
    """Reads 'in 10 minutes', 'tomorrow at 9 am', '6:30' or 'half past 5 pm'."""
    now = now or datetime.now()
    text = digits(text.lower()).replace(".", "")
    text = re.sub(r"\bhalf an hour\b", "30 minutes", text)
    text = re.sub(r"\ban? (hour|minute)\b", r"1 \1", text)

    span = re.findall(r"(\d+)\s*(second|sec|minute|min|hour|hr)s?\b", text)
    if span and re.search(r"\b(in|after|for|timer|of)\b|^\s*\d", text):
        return now + timedelta(seconds=sum(int(n) * UNITS[u] for n, u in span))

    day = now + timedelta(days=1 if "tomorrow" in text else 0)
    if re.search(r"\bnoon\b", text):
        hour, minute, half = 12, 0, "pm"
    elif re.search(r"\bmidnight\b", text):
        hour, minute, half, day = 12, 0, "am", now + timedelta(days=1)
    elif found := re.search(r"\b(half|quarter) past (\d{1,2})\s*(am|pm|a m|p m)?", text):
        hour, minute, half = int(found[2]), 30 if found[1] == "half" else 15, found[3]
    elif found := re.search(r"\b(\d{1,2})(?::|\s)?(\d{2})?\s*(am|pm|a m|p m|o'?clock)?\b", text):
        hour, minute, half = int(found[1]), int(found[2] or 0), found[3]
    else:
        return None
    half = (half or "").replace(" ", "")
    if hour > 23 or minute > 59:
        return None
    if half not in ("am", "pm"):
        if re.search(r"\bmorning\b", text):
            half = "am"
        elif re.search(r"\b(evening|night|afternoon)\b", text):
            half = "pm"
    if half == "pm" and hour < 12:
        hour += 12
    elif half == "am" and hour == 12:
        hour = 0
    at = day.replace(hour=hour, minute=minute, second=0, microsecond=0)
    if at <= now and "tomorrow" not in text:
        # "6" said at 3 pm means 6 pm. "6 am" said at 3 pm means tomorrow morning.
        if not half and hour < 12 and at + timedelta(hours=12) > now:
            return at + timedelta(hours=12)
        return at + timedelta(days=1)
    return at


def skeleton(name: str) -> str:
    """Consonants only, so 'Zohaaib', 'Zohaib' and 'Zohab' look alike. V, W and B sound the same in many accents here."""
    name = re.sub(r"[^a-z ]", "", name.lower())
    for a, b in (("ph", "f"), ("ck", "k"), ("q", "k"), ("c", "k"), ("z", "s"), ("w", "v"), ("b", "v"), ("sh", "s"), ("th", "t")):
        name = name.replace(a, b)
    name = re.sub(r"(?<=\w)[aeiouyh]", "", name)
    return re.sub(r"(.)\1+", r"\1", name)


def plain_title(text: str) -> str:
    """A window or tab title without what Chrome adds to it, such as "Audio playing" or its own name."""
    text = re.sub(r"\s+-\s+(?:Audio (?:playing|muted)|Camera(?: or microphone)? recording|Microphone recording|(?:High )?memory usage[^-]*|Network error|Tab content shared|[^-]* sharing [^-]*)(?=\s+-\s|$)", "", text, flags=re.I)
    return re.sub(r"^\(\d+\)\s*", "", text).strip()


def same_title(name: str, title: str) -> bool:
    name, title = plain_title(name), plain_title(title)
    return bool(name) and bool(title) and (name == title or title.startswith(name) or name.startswith(title))


def first_sentence(text: str) -> str:
    """'It is Rs. 679. Another costs more.' gives 'It is Rs. 679.'"""
    return re.split(r"(?<=[.!?])(?<!\bRs\.)(?<!\bDr\.)(?<!\bMr\.)(?<!\bMs\.)(?<!\bSt\.)(?<!\bNo\.)(?<!\bMrs\.)\s+(?=[\"“(]?[A-Z])", text.strip())[0]


def likeness(said: str, name: str) -> float:
    """0 to 100. How likely it is that the spoken word means this name."""
    said, name = said.lower().strip(), name.lower().strip()
    if not said or not name:
        return 0
    if said == name:
        return 100
    said_parts, name_parts = said.split(), name.split()
    if all(part in name_parts for part in said_parts):
        return 96
    whole = fuzz.ratio(said, name)
    first = max(fuzz.ratio(said, part) for part in name_parts) if len(said_parts) == 1 else 0
    sound = 0.0
    if len(said_parts) == 1:
        sound = max(
            (fuzz.ratio(skeleton(said), skeleton(part)) * 0.6 + fuzz.ratio(said, part) * 0.4
             for part in name_parts if skeleton(part) and skeleton(said)[:1] == skeleton(part)[:1]), default=0)
    return max(whole, first, sound)


def nice_time(at: datetime, now: datetime | None = None) -> str:
    now = now or datetime.now()
    clock = at.strftime("%I:%M %p").lstrip("0")
    days = (at.date() - now.date()).days
    return clock if days == 0 else f"{clock} tomorrow" if days == 1 else f"{clock} on {at:%A %d %B}"


def rupees(amount: int) -> str:
    return f"Rs. {amount:,}"
