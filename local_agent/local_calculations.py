"""Exact, bounded, non-persistent calculations. Never evaluate Python or invoke tools."""
from __future__ import annotations

from fractions import Fraction
import re

from .text_policy import SECRET

# No implicit identifiers, scientific notation, grouping ambiguity or unbounded integers.
_NUM = r"(?:[0-9]{1,8}(?:\.[0-9]{1,4})?)"
_SIGNED = rf"[+-]?{_NUM}"
_LIST = rf"{_SIGNED}(?:[ \t]*,[ \t]*{_SIGNED}){{1,19}}"
_CLOCK = r"(?:[01]?[0-9]|2[0-3]):[0-5][0-9]"
_MAX = 100_000_000
_LIMIT = 512


def _checked(value):
    if abs(value) >= _MAX or value.denominator >= _MAX:
        raise ValueError("Calculation exceeds local numeric bounds")
    return value


def _number(text):
    return _checked(Fraction(text))


def _format(value):
    value = _checked(value)
    if value.denominator == 1:
        return str(value.numerator)
    # Only produce exact decimals; non-terminating fractions remain exact.
    scale = value.denominator
    for places in range(1, 9):
        if 10 ** places % scale == 0:
            scaled = abs(value.numerator) * (10 ** places // scale)
            whole, part = divmod(scaled, 10 ** places)
            return ("-" if value < 0 else "") + f"{whole}.{part:0{places}d}".rstrip("0")
    return f"{value.numerator}/{value.denominator}"


def _expression(text):
    # Grammar is a tiny handwritten arithmetic parser, not eval, AST execution,
    # shell, code generation or model invocation; all intermediates are bounded.
    tokens = re.findall(rf"{_NUM}|[()+*/-]", text)
    if "".join(tokens) != re.sub(r"[ \t]+", "", text) or len(tokens) > 40:
        raise ValueError("Use a bounded arithmetic expression")
    index = 0

    def atom(depth):
        nonlocal index
        if depth > 6 or index >= len(tokens):
            raise ValueError("Invalid or overly nested arithmetic expression")
        token = tokens[index]
        index += 1
        if token in ("+", "-"):
            return _checked(atom(depth+1) * (-1 if token == "-" else 1))
        if token == "(":
            value = add(depth+1)
            if index >= len(tokens) or tokens[index] != ")":
                raise ValueError("Unclosed arithmetic group")
            index += 1
            return value
        if not re.fullmatch(_NUM, token):
            raise ValueError("Invalid arithmetic operand")
        return _number(token)

    def multiply(depth):
        nonlocal index
        value = atom(depth)
        while index < len(tokens) and tokens[index] in ("*", "/"):
            op = tokens[index]
            index += 1
            right = atom(depth)
            if op == "/" and not right:
                raise ValueError("Division by zero")
            value = _checked(value*right if op == "*" else value/right)
        return value

    def add(depth):
        nonlocal index
        value = multiply(depth)
        while index < len(tokens) and tokens[index] in ("+", "-"):
            op = tokens[index]
            index += 1
            right = multiply(depth)
            value = _checked(value+right if op == "+" else value-right)
        return value

    result = add(0)
    if index != len(tokens):
        raise ValueError("Invalid arithmetic expression")
    # Refuse bare values even if the caller labels them a calculation.
    if sum(re.fullmatch(_NUM, t) is not None for t in tokens) < 2:
        raise ValueError("Specify a calculation with at least two operands")
    return result


def _minutes(clock):
    hours, minutes = map(int, clock.split(":"))
    return hours*60 + minutes


def _clock(value):
    h, m = divmod(value % 1440, 60)
    return f"{h:02}:{m:02}"


def calculate(text, context_chars):
    """Return (result, operation) only for a fully matched calculation request.

    Allow supplied amounts with four+ digits only on this grammar-specific path.
    Secret keywords, long account-like digit sequences and invalid characters
    still veto every route. The caller must require zero persisted storage.
    """
    if not isinstance(text, str) or not text.isascii() or len(text)>min(_LIMIT, context_chars):
        return None
    if any(ord(c)<32 and c!="\t" or ord(c)==127 for c in text) or SECRET.search(text):
        return None
    value = text.strip()
    # Exact response-format suffixes are permitted, never additional instructions.
    value = re.sub(r"(?:[.?!][ \t]*)?(?:integer digits only|digits only|hh:mm(?: 24-hour)? only)\.?$",
                   "", value, flags=re.I).strip().rstrip("?.")
    value = value.strip()
    prefix = r"(?:please[ \t]+)?(?:calculate|compute|what is)[ \t]+"
    m = re.fullmatch(prefix + rf"({_NUM})[ \t]*%[ \t]+of[ \t]+({_SIGNED})", value, re.I)
    if m:
        return _format(_number(m[1])*_number(m[2])/100), "percentage"
    m = re.fullmatch(prefix+r"([0-9.()+*/ \t-]+)", value, re.I)
    if m:
        return _format(_expression(m[1])), "arithmetic"
    m = re.fullmatch(rf"(?:(?:calculate|compute)[ \t]+)?(sum|mean|average|median|min|max)[ \t]+of[ \t]+({_LIST})", value, re.I)
    if not m:
        # A common list-query form with no open-ended text or unknown columns.
        reversed_form = re.fullmatch(rf"values[ \t]+({_LIST})\.[ \t]+(sum|mean|average|median|min|max)", value, re.I)
        if reversed_form:
            name, items = reversed_form[2], reversed_form[1]
        else:
            name = items = None
    else:
        name, items = m[1],m[2]
    if name:
        values = [_number(x.strip()) for x in items.split(",")]
        name = name.lower()
        if name in ("sum", "mean", "average"):
            result = sum(values)/len(values) if name != "sum" else sum(values)
        elif name == "median":
            values.sort()
            n = len(values)
            result = values[n//2] if n%2 else (values[n//2-1]+values[n//2])/2
        else:
            result = min(values) if name=="min" else max(values)
        return _format(result), "list-"+name
    # Time offsets/durations use explicit 24-hour clocks, no inferred locale/date.
    m = re.fullmatch(rf"(?:add|subtract)[ \t]+([0-9]{{1,4}})[ \t]+(?:min|minutes)[ \t]+(?:to|from)[ \t]+({_CLOCK})", value, re.I)
    if m:
        delta = int(m[1])
        if delta>1440:
            raise ValueError("Duration exceeds one day")
        if value.lower().startswith("subtract"):
            if " from " not in value.lower():
                return None
            delta=-delta
        elif " to " not in value.lower():
            return None
        return _clock(_minutes(m[2])+delta), "clock-duration"
    m = re.fullmatch(rf"convert[ \t]+({_CLOCK})[ \t]+utc[ \t]+to[ \t]+utc([+-])([01][0-9]|2[0-3]):([0-5][0-9])", value, re.I)
    if m:
        offset=int(m[3])*60+int(m[4])
        if offset>14*60:
            raise ValueError("UTC offset exceeds 14 hours")
        return _clock(_minutes(m[1])+(offset if m[2]=="+" else -offset)), "clock-offset"
    return None
