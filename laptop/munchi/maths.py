"""Sums, worked out on the laptop in no time."""

from __future__ import annotations

import ast
import math
import operator
import re

from .words import digits

SPOKEN = [
    (r"\bmultiplied by\b|\btimes\b|\binto\b|(?<=\d)\s*[x×]\s*(?=\d)", " * "), (r"\bdivided by\b|\bover\b|÷", " / "), (r"\bplus\b|\badded to\b", " + "),
    (r"\bminus\b|\bless\b|−", " - "), (r"\bto the power(?: of)?\b|\braised to\b|\^", " ** "), (r"\bsquared\b", " ** 2"), (r"\bcubed\b", " ** 3"),
    (r"(\d+(?:\.\d+)?)\s*(?:percent|%)\s*of\s*", r"\1 / 100 * "), (r"\b(?:the )?square root of\s*(\d+(?:\.\d+)?)", r"sqrt(\1)"), (r"\broot of\s*(\d+(?:\.\d+)?)", r"sqrt(\1)"),
    (r"\bhalf of\s*", "0.5 * "), (r"\bdouble\s*", "2 * "), (r"(\d+)\s+point\s+(\d+)", r"\1.\2"),
]
ASKED = re.compile(r"^(?:(?:what(?:'s| is)|how much is|calculate|compute|work out|solve|tell me|find)\s+)?(?P<sum>.+?)(?:\s*(?:equals?|is|=)(?: what| how much)?)?\s*\??$", re.I)
DOES = {ast.Add: operator.add, ast.Sub: operator.sub, ast.Mult: operator.mul, ast.Div: operator.truediv, ast.Pow: operator.pow, ast.USub: operator.neg}


def as_sum(said: str) -> str | None:
    """'what is 45 times 12' becomes '45 * 12'. None if it is not a sum."""
    text = digits(said.lower().replace("per cent", "percent").strip(" .?!"))
    found = ASKED.match(text)
    text = found["sum"] if found else text
    for pattern, sign in SPOKEN:
        text = re.sub(pattern, sign, text)
    text = re.sub(r"\s+", " ", text).strip()
    if not re.fullmatch(r"(?:sqrt|[\d\s.+\-*/()])+", text) or not re.search(r"\d", text) or not re.search(r"[+\-*/]|sqrt", text):
        return None
    try:
        work_out(text)
    except (ValueError, SyntaxError, ZeroDivisionError, OverflowError):
        return None
    return text


def work_out(text: str) -> float:
    def walk(node):
        if isinstance(node, ast.Constant) and isinstance(node.value, (int, float)):
            return node.value
        if isinstance(node, ast.BinOp) and type(node.op) in DOES:
            left, right = walk(node.left), walk(node.right)
            if isinstance(node.op, ast.Pow) and (abs(right) > 64 or abs(left) > 1e6):
                raise ValueError("too big")
            return DOES[type(node.op)](left, right)
        if isinstance(node, ast.UnaryOp) and type(node.op) in DOES:
            return DOES[type(node.op)](walk(node.operand))
        if isinstance(node, ast.Call) and getattr(node.func, "id", "") == "sqrt" and len(node.args) == 1:
            return math.sqrt(walk(node.args[0]))
        raise ValueError("not a sum")

    return walk(ast.parse(text, mode="eval").body)


def nice(value: float) -> str:
    return f"{round(value):,}" if abs(value - round(value)) < 1e-9 else f"{value:,.4f}".rstrip("0").rstrip(".")


def written(text: str) -> str:
    """The way people write it: 45 × 12."""
    text = re.sub(r"(\d+(?:\.\d+)?) / 100 \* ", r"\1% of ", text)
    return re.sub(r"\s*\*\*\s*", "^", text).replace("*", "×").replace("/", "÷").replace("sqrt(", "√(")
