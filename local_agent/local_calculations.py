"""Exact, bounded, non-persistent calculations. Never evaluate Python or invoke tools."""
from __future__ import annotations

from fractions import Fraction
from datetime import date, timedelta
import operator
import json
import re

from .text_policy import SECRET, safe_text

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
    return _date_clock(value) or _natural_schedule(value) or _data_list(value,text) or _field_projection(value,text)

# Explicit Gregorian dates, fixed clock durations and bounded data transforms.
_DATE = r"[0-9]{4}-[0-9]{2}-[0-9]{2}"
_DURATION = r"(?:[0-9]{1,4}[ 	]*(?:hours?|h)(?:[ 	]+[0-9]{1,2}[ 	]*(?:minutes?|mins?))?|[0-9]{1,4}[ 	]*(?:minutes?|mins?))"
_LABEL = r"[A-Za-z][A-Za-z0-9_-]{0,15}"
_LABELS = rf"{_LABEL}(?:[ 	]*,[ 	]*{_LABEL}){{1,19}}"
_ROW = rf"{_LABEL}[ 	]*:[ 	]*{_LABEL}"
_ROWS = rf"{_ROW}(?:[ 	]*,[ 	]*{_ROW}){{1,19}}"


def _date(text):
    result = date.fromisoformat(text)
    if not 1900 <= result.year <= 2100:
        raise ValueError("Date is outside the supported Gregorian year range 1900-2100")
    return result


def _date_offset(start, amount, unit):
    delta = amount * (7 if unit.lower().startswith("week") else 1)
    if abs(delta)>3660:
        raise ValueError("Date offset exceeds 3660 days")
    return _date((start+timedelta(days=delta)).isoformat()).isoformat()


def _duration(text):
    hours = re.fullmatch(r"([0-9]{1,4})[ 	]*(?:hours?|h)(?:[ 	]+([0-9]{1,2})[ 	]*(?:minutes?|mins?))?", text, re.I)
    if hours:
        h, m = int(hours[1]), int(hours[2] or 0)
        if m>=60:
            raise ValueError("Use fewer than 60 minutes with an hour component")
        value = 60*h+m
    else:
        m = re.fullmatch(r"([0-9]{1,4})[ 	]*(?:minutes?|mins?)",text,re.I)
        if not m:
            raise ValueError("Specify an explicit duration")
        value=int(m[1])
    if value>1440:
        raise ValueError("Duration exceeds one day")
    return value


_UTC_OFFSET = r"([+-])([01][0-9]|2[0-3]):([0-5][0-9])"
_ORDINALS = {"first":1,"second":2,"third":3,"fourth":4,"fifth":5,"sixth":6,"seventh":7,"eighth":8,"ninth":9,"tenth":10}
_ORDINAL = r"(?:first|second|third|fourth|fifth|sixth|seventh|eighth|ninth|tenth|[1-9][0-9]?[ \t]*(?:st|nd|rd|th))"


def _offset_clock(clock, sign, hours, minutes):
    offset=int(hours)*60+int(minutes)
    if offset>14*60:
        raise ValueError("UTC offset exceeds 14 hours")
    return _clock(_minutes(clock)+(offset if sign=="+" else -offset))


def _occurrence(clock, interval, ordinal):
    n=_ORDINALS.get(ordinal.lower())
    if n is None:
        match=re.fullmatch(r"([1-9][0-9]?)[ \t]*(st|nd|rd|th)",ordinal,re.I)
        if not match:
            raise ValueError("Invalid occurrence ordinal")
        n=int(match[1])
        suffix="th" if 11<=n%100<=13 else {1:"st",2:"nd",3:"rd"}.get(n%10,"th")
        if suffix!=match[2].lower():
            raise ValueError("Invalid occurrence ordinal suffix")
    delta=_duration(interval)
    if delta==0:
        raise ValueError("Occurrence interval must be positive")
    return _clock(_minutes(clock)+(n-1)*delta)


def _natural_schedule(value):
    m=re.fullmatch(rf"(?:event|meeting|session|task)[ \t]+at[ \t]+({_CLOCK})[ \t]+utc;[ \t]+(?:local|location)[ \t]+offset[ \t]+utc{_UTC_OFFSET}[.?!][ \t]+local[ \t]+time(?:[ \t]+hh:mm)?",value,re.I)
    if not m:
        m=re.fullmatch(rf"(?:(?:a|an|the)[ \t]+)?(?:meeting|event|session|task)[ \t]+at[ \t]+({_CLOCK})[ \t]+utc[ \t]+is[ \t]+in[ \t]+[A-Za-z]{{2,5}}[ \t]+\(utc{_UTC_OFFSET}\)[ \t]+at[ \t]+what[ \t]+time",value,re.I)
    if m:
        # The numeric offset is authoritative. No implicit abbreviation/DST lookup.
        return _offset_clock(m[1],m[2],m[3],m[4]),"clock-offset"
    m=re.fullmatch(rf"(?:(?:a|an|the)[ \t]+)?(?:reminder|event|task|job)[ \t]+every[ \t]+({_DURATION})[ \t]+first[ \t]+occurs[ \t]+({_CLOCK})[.?!][ \t]+({_ORDINAL})[ \t]+occurrence(?:[ \t]+hh:mm)?",value,re.I)
    if m:
        return _occurrence(m[2],m[1],m[3]),"clock-recurrence"
    m=re.fullmatch(rf"({_ORDINAL})[ \t]+occurrence[ \t]+starting[ \t]+({_CLOCK})[ \t]+every[ \t]+({_DURATION})",value,re.I)
    if m:
        return _occurrence(m[2],m[3],m[1]),"clock-recurrence"
    # Bounded sequential durations. No unspecified transition time is added.
    m=re.fullmatch(rf"finish[ \t]+time[ \t]+starting[ \t]+({_CLOCK})[ \t]+after[ \t]+(?:sequential[ \t]+)?durations[ \t]+({_DURATION}(?:[ \t]*,[ \t]*{_DURATION}){{1,7}})",value,re.I)
    if m:
        total=sum(_duration(p.strip()) for p in m[2].split(","))
        if total>1440:
            raise ValueError("Sequential plan exceeds one day")
        return _clock(_minutes(m[1])+total),"clock-sequential-finish"
    m=re.fullmatch(rf"overlap[ \t]+minutes[ \t]+between[ \t]+({_CLOCK})-({_CLOCK})[ \t]+and[ \t]+({_CLOCK})-({_CLOCK})",value,re.I)
    if m:
        a,b,c,d=map(_minutes,m.groups())
        if b<a or d<c:
            raise ValueError("Overlap requires two same-day intervals")
        return str(max(0,min(b,d)-max(a,c))),"clock-overlap"
    return None


def _date_clock(value):
    m = re.fullmatch(rf"(add|subtract)[ 	]+([0-9]{{1,4}})[ 	]+(days?|weeks?)[ 	]+(to|from)[ 	]+({_DATE})",value,re.I)
    if m:
        sign=1 if m[1].lower()=="add" else -1
        if m[4].lower()!=("to" if sign==1 else "from"):
            raise ValueError("Use add to or subtract from")
        return _date_offset(_date(m[5]),sign*int(m[2]),m[3]),"date-offset"
    m = re.fullmatch(rf"([0-9]{{1,4}})[ 	]+(days?|weeks?)[ 	]+(after|before)[ 	]+({_DATE})",value,re.I)
    if m:
        sign=1 if m[3].lower()=="after" else -1
        return _date_offset(_date(m[4]),sign*int(m[1]),m[2]),"date-offset"
    m = re.fullmatch(rf"(?:calendar[ 	]+)?days[ 	]+between[ 	]+({_DATE})[ 	]+and[ 	]+({_DATE})",value,re.I)
    if m:
        return str(abs((_date(m[2])-_date(m[1])).days)),"date-difference"
    m = re.fullmatch(rf"(?:weekday|day[ 	]+of[ 	]+the[ 	]+week)[ 	]+(?:of|for)[ 	]+({_DATE})",value,re.I)
    if m:
        return ("Monday","Tuesday","Wednesday","Thursday","Friday","Saturday","Sunday")[_date(m[1]).weekday()],"date-weekday"
    # Same-day or deliberately specified next-day clock interval. Earlier
    # end without the explicit rollover is ambiguous and refused.
    m = re.fullmatch(rf"(?:minutes[ 	]+between|duration[ 	]+from)[ 	]+({_CLOCK})[ 	]+(?:and|to)[ 	]+({_CLOCK})(?:[ 	]+(next[ 	]+day|same[ 	]+day))?",value,re.I)
    if m:
        delta=_minutes(m[2])-_minutes(m[1])
        next_day=m[3] and re.fullmatch(r"next[ 	]+day",m[3],re.I)
        if next_day:
            delta+=1440
        if delta<0 or delta>1440:
            raise ValueError("Ambiguous or over-one-day interval; explicitly specify the next day")
        return str(delta),"clock-elapsed-minutes"
    m = re.fullmatch(rf"(add|subtract)[ 	]+({_DURATION})[ 	]+(to|from)[ 	]+({_CLOCK})",value,re.I)
    if m:
        sign=1 if m[1].lower()=="add" else -1
        if m[3].lower()!=("to" if sign==1 else "from"):
            raise ValueError("Use add to or subtract from")
        return _clock(_minutes(m[4])+sign*_duration(m[2])),"clock-duration"
    # Natural, explicitly parameterized schedule questions: no free-text task
    # names or implied calendar writes. A single start and duration.
    m = re.fullmatch(rf"(?:(?:a|an|the)[ 	]+)?(?:task|job|meeting|session|shift|event)[ 	]+(?:starts|begins)[ 	]+at[ 	]+({_CLOCK})[ 	]+and[ 	]+(?:takes|lasts)[ 	]+({_DURATION})(?:[.?!][ 	]+(?:end|finish)[ 	]+time(?:[ 	]+hh:mm)?)",value,re.I)
    if m:
        return _clock(_minutes(m[1])+_duration(m[2])),"clock-finish"
    m = re.fullmatch(rf"latest[ 	]+start[ 	]+for[ 	]+(?:a[ 	]+)?({_CLOCK})[ 	]+deadline[ 	]+with[ 	]+({_DURATION})(?:[ 	]+of[ 	]+(?:preparation|work|travel|setup))?",value,re.I)
    if not m:
        m = re.fullmatch(rf"deadline[ 	]+is[ 	]+({_CLOCK}),[ 	]+(?:preparation|work|travel|setup)[ 	]+takes[ 	]+({_DURATION})[.?!][ 	]+latest[ 	]+start(?:[ 	]+hh:mm)?",value,re.I)
    if m:
        return _clock(_minutes(m[1])-_duration(m[2])),"clock-latest-start"
    return None


def _numbers(items):
    return [_number(item.strip()) for item in items.split(",")]


def _field_projection(value,original):
    m=re.fullmatch(rf"extract[ \t]+field[ \t]+({_LABEL})[ \t]+from[ \t]+json[ \t]+(\{{[^{{}}\r\n]{{1,240}}\}})",value,re.I)
    if m:
        key,raw=m[1],m[2]
    else:
        m=re.fullmatch(rf"record[ \t]+(\{{[^{{}}\r\n]{{1,240}}\}})[.?!][ \t]+return[ \t]+json[ \t]+with[ \t]+only[ \t]+({_LABEL})[ \t]+key,[ \t]+compact",value,re.I)
        if not m:
            return None
        key,raw=m[2],m[1]
    safe_text(original)
    safe_text(original.replace("_"," ").replace("-"," "))
    if "\\" in raw:
        raise ValueError("JSON escape sequences are not supported")
    def unique(pairs):
        if len(pairs)>12 or len({name for name,_ in pairs})!=len(pairs):
            raise ValueError("Duplicate or excessive JSON keys")
        return dict(pairs)
    def invalid_constant(_):
        raise ValueError("Non-finite JSON number")
    item=json.loads(raw,object_pairs_hook=unique,parse_constant=invalid_constant)
    if not isinstance(item,dict) or key not in item:
        raise ValueError("Requested JSON field is absent")
    for name,field in item.items():
        if not re.fullmatch(_LABEL,name) or type(field) not in (str,int,bool,type(None)):
            raise ValueError("Only flat bounded JSON objects are supported")
        if isinstance(field,str) and (len(field)>40 or any(ord(c)<32 or ord(c)==127 for c in field)):
            raise ValueError("Invalid JSON string field")
        if type(field) is int and abs(field)>=10000:
            raise ValueError("JSON integer exceeds display-only field bound")
    return json.dumps({key:item[key]},ensure_ascii=True,separators=(",",":")),"json-field"


def _data_list(value, original):
    m = re.fullmatch(rf"sort[ 	]+(ascending|descending)[ 	]+(?:values[ 	]+)?({_LIST})",value,re.I)
    if not m:
        reversed_form = re.fullmatch(rf"sort[ 	]+(?:values[ 	]+)?({_LIST})[ 	]+(ascending|descending)",value,re.I)
        parts=(reversed_form[2],reversed_form[1]) if reversed_form else None
    else:
        parts=(m[1],m[2])
    if parts:
        numbers=sorted(_numbers(parts[1]),reverse=parts[0].lower()=="descending")
        return ",".join(_format(n) for n in numbers),"numeric-sort"
    m = re.fullmatch(rf"(unique|count|count[ 	]+distinct|range)[ 	]+values[ 	]+({_LIST})",value,re.I)
    if m:
        values=_numbers(m[2])
        ordered=list(dict.fromkeys(values))
        name=re.sub(r"[ 	]+"," ",m[1].lower())
        if name=="unique":
            return ",".join(_format(n) for n in ordered),"numeric-unique"
        if name=="count":
            return str(len(values)),"numeric-count"
        if name=="count distinct":
            return str(len(ordered)),"numeric-distinct-count"
        return _format(max(values)-min(values)),"numeric-range"
    m = re.fullmatch(rf"filter[ 	]+values[ 	]+({_LIST})[ 	]+where[ 	]+value[ 	]*(<=|>=|!=|=|<|>)[ 	]*({_SIGNED})",value,re.I)
    if m:
        comparisons = {"<":operator.lt,"<=":operator.le,"=":operator.eq,"!=":operator.ne,">=":operator.ge,">":operator.gt}
        threshold=_number(m[3])
        selected=[n for n in _numbers(m[1]) if comparisons[m[2]](n,threshold)]
        return ",".join(_format(n) for n in selected) if selected else "EMPTY","numeric-filter"
    # Text labels/IDs never receive the numeric-specific sensitivity exception.
    # Every label is short, cannot contain punctuation/instructions other than
    # hyphen/underscore, and the ordinary text guard must also accept it.
    m = re.fullmatch(rf"(unique|sort[ 	]+ascending|sort[ 	]+descending|count[ 	]+distinct)[ 	]+labels[ 	]+({_LABELS})",value,re.I)
    if m:
        safe_text(original)
        safe_text(original.replace('_',' ').replace('-',' '))
        labels=m[2].replace(" ","").replace("	","").split(",")
        name=re.sub(r"[ 	]+"," ",m[1].lower())
        if name=="count distinct":
            return str(len(set(labels))),"label-distinct-count"
        if name=="unique":
            return ",".join(dict.fromkeys(labels)),"label-unique"
        return ",".join(sorted(labels,reverse=name.endswith("descending"))),"label-sort"
    m = re.fullmatch(rf"select[ 	]+ids[ 	]+(?:with[ 	]+status|where[ 	]+status[ 	]+is)[ 	]+({_LABEL})[ 	]+from[ 	]+({_ROWS})",value,re.I)
    if m:
        safe_text(original)
        safe_text(original.replace('_',' ').replace('-',' '))
        pairs=[tuple(part.strip() for part in row.split(":")) for row in m[2].split(",")]
        # Duplicate IDs can have conflicting status; refuse ambiguity instead of guessing.
        if len({ident.casefold() for ident,_ in pairs})!=len(pairs):
            raise ValueError("Duplicate row IDs are ambiguous")
        selected=[ident for ident,status in pairs if status.casefold()==m[1].casefold()]
        return ",".join(selected) if selected else "EMPTY","status-id-filter"
    return None
