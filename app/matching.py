"""Turns text lines read from a photo into units. Ordinary code, not AI.

Safety rule: when in doubt, leave it unread. A wrong match is far worse than none.
"""
import calendar
import re
from dataclasses import dataclass, replace
from datetime import date
from difflib import SequenceMatcher

from .config import Config


@dataclass
class Line:
    text: str
    x0: float
    y0: float
    x1: float
    y1: float

    @property
    def cy(self) -> float:
        return (self.y0 + self.y1) / 2

    @property
    def height(self) -> float:
        return self.y1 - self.y0


MONTHS = {m: i for i, m in enumerate(
    "JAN FEB MAR APR MAY JUN JUL AUG SEP OCT NOV DEC".split(), start=1)}

DATE_PATTERNS = (  # tried in order; each match is removed before the next
    (re.compile(r"(?<!\d)(\d{4})-(\d{2})-(\d{2})(?!\d)"), ("y", "m", "d")),
    (re.compile(r"(?<!\d)(\d{1,2})/(\d{1,2})/(\d{4})(?!\d)"), ("d", "m", "y")),
    (re.compile(r"(?<![\d/])(\d{1,2})/(\d{4})(?!\d)"), ("m", "y")),
    (re.compile(r"(?:(?<![A-Z\d])|(?<=EXP))(\d{1,2})(?:ST|ND|RD|TH)?[ .\-/]*(%s)[A-Z]*[ .\-/]*"
                r"(\d{4})(?!\d)" % "|".join(MONTHS)), ("d", "mon", "y")),
    # A number just before the month may be a day we failed to read: then do not guess.
    (re.compile(r"(\d[ .\-/]*)?(%s)[A-Z]*[ .\-]*(\d{4})(?!\d)" % "|".join(MONTHS)),
     ("unsure", "mon", "y")),
)
LOT = re.compile(r"\b(?:LOT|BATCH)(?:\s*NO\b)?\s*[:.#]?\s*([A-Z0-9][A-Z0-9\-]*)")
STRENGTH = re.compile(
    r"(\d+(?:\.\d+)?)\s*(?:(%)|(MCG|MG|G|MMOL)(?:\s*/\s*(\d+(?:\.\d+)?)?\s*(M[LI1]))?)(?![A-Z])")
# 1:1000 or 1 in 10,000: grams per millilitres, so 1:1000 is 1 mg/mL.
RATIO = re.compile(r"(?<![\d.:])1\s*(?::|IN)\s*(\d{1,3}(?:,\d{3})+|\d+00)(?!\d)")
IN_MG = {"MCG": 0.001, "MG": 1, "G": 1000}
HEADER = re.compile(r"NOT\s*A\s*MEDICINE|DRAWER|MARKER|TROLISIAGA")  # the sheet, not a label
# Whole words only (Propofol is a drug), or PROP run onto the end of another line.
STAMP = re.compile(r"\bPROP\b|\bDEMO\b|PROP\s*$", re.IGNORECASE)
MAX_LINES_BELOW = 5  # lot and expiry further than this many name-heights are not attached


def parse_dates(text: str) -> list[date]:
    """2027-03-31, 31/03/2027, 03/2027, MAR 2027. Month only means its last day."""
    rest = text.upper()
    found = []
    for pattern, parts in DATE_PATTERNS:
        for match in pattern.finditer(rest):
            value = dict(zip(parts, match.groups()))
            if value.get("unsure"):
                continue
            year = int(value["y"])
            month = MONTHS[value["mon"]] if "mon" in value else int(value["m"])
            try:
                day = int(value["d"]) if "d" in value else calendar.monthrange(year, month)[1]
                found.append(date(year, month, day))
            except (ValueError, calendar.IllegalMonthError):
                pass  # not a real date: leave it unread
        rest = pattern.sub(" ", rest)
    return found


def parse_strengths(text: str) -> set[tuple]:
    """(amount, unit, per mL), with weights in mg so that equal strengths compare equal."""
    text = text.upper()
    # "\u039c" is what a micro sign becomes in upper case.
    text = re.sub(r"(?<=\d)\s*(?:\u039cG|UG|MICROGRAMS?)(?![A-Z])", " MCG", text)
    text = re.sub(r"(?<=[A-Z])\s+PER\s+(?=\d|M)", "/", text)
    result = {(round(1000 / int(n.replace(",", "")), 6), "MG", 1.0) for n in RATIO.findall(text)}
    for value, percent, unit, per, per_unit in STRENGTH.findall(text):
        if percent:
            result.add((float(value), "%", None))
        else:
            weight = unit in IN_MG
            result.add((round(float(value) * IN_MG.get(unit, 1), 6), "MG" if weight else unit,
                        float(per or 1) if per_unit else None))
    return result


def _letters(text: str) -> str:
    return re.sub(r"[^a-z]", "", text.lower())


def _name_part(text: str) -> str:
    """The words before the first number, lot or expiry marker."""
    return _letters(re.split(r"\d|\bLOT\b|\bBATCH\b|\bEXP", text, flags=re.IGNORECASE)[0])


def match_name(text: str, cfg: Config) -> str | None:
    """The checklist item this text names, or None."""
    read = _name_part(text)
    if not read:
        return None
    # Another spelling listed in MOR counts only when it is read exactly.
    for key, item in cfg.items.items():
        if read in {_letters(a) for a in item.get("aliases", [])}:
            return key
    candidates = [(_letters(item["name"]), key) for key, item in cfg.items.items()]
    candidates += [(_letters(name), None) for name in cfg.other_names]
    # Accept the British/American spelling of sulfate.
    candidates += [(n.replace("sulfate", "sulphate"), k) for n, k in candidates if "sulfate" in n]
    best: dict = {}
    for name, key in candidates:
        identity = key or name
        score = SequenceMatcher(None, read, name, autojunk=False).ratio()
        if score > best.get(identity, (0, 0, None))[0]:
            best[identity] = (score, len(name), key)
    ranked = sorted(best.values(), key=lambda v: v[0], reverse=True)
    score, length, key = ranked[0]
    runner_up = ranked[1][0] if len(ranked) > 1 else 0
    if (key is None
            or score < cfg.settings["name_similarity_min"]
            or score - runner_up < cfg.settings["name_similarity_margin"]
            or len(read) - length >= 2):  # extra letters make a different word (nor-...)
        return None
    return key


def _is_detail(text: str) -> bool:
    """A lot, expiry or strength line, as opposed to a possible name."""
    upper = text.upper().strip()
    if upper.startswith(("LOT", "BATCH", "EXP", "USE BY")):
        return True
    return len(_name_part(text)) < 4


def read_units(lines: list[Line], cfg: Config) -> dict:
    """One name read is one unit. Lot, expiry and strength go to the nearest name above."""
    lines = [replace(l, text=STAMP.sub("", l.text).strip()) for l in lines
             if not HEADER.search(l.text.upper())]
    lines = [l for l in lines if l.text]
    # Unrecognised names stay as anchors so their lot and date are not given to a neighbour.
    anchors = [(l, [l]) for l in lines if not _is_detail(l.text)]
    for line in lines:
        if not _is_detail(line.text):
            continue
        above = [
            (line.cy - name.cy, i) for i, (name, _) in enumerate(anchors)
            if 0 < line.cy - name.cy <= MAX_LINES_BELOW * name.height
            and min(line.x1, name.x1) > max(line.x0, name.x0)
        ]
        if above:
            anchors[min(above)[1]][1].append(line)

    units, unread = [], []
    for name, block in sorted(anchors, key=lambda a: (a[0].y0, a[0].x0)):
        item = match_name(name.text, cfg)
        if not item:
            unread.append({"text": name.text, "reason": "name not recognised"})
            continue
        expected = parse_strengths(cfg.items[item]["strength"])
        strengths = set().union(*(parse_strengths(l.text) for l in block))
        if strengths - expected:
            unread.append({"text": " ".join(l.text for l in block),
                           "reason": f"strength differs from {cfg.items[item]['strength']}"})
            continue
        lots = {m.group(1) for l in block for m in LOT.finditer(l.text.upper())
                if any(c.isdigit() for c in m.group(1))}
        dates = {d for l in block if "MF" not in l.text.upper() for d in parse_dates(l.text)}
        units.append({
            "item": item,
            # Two different values for one unit: trust neither.
            "lot": lots.pop() if len(lots) == 1 else None,
            "expiry": dates.pop().isoformat() if len(dates) == 1 else None,
            "strength_read": bool(strengths),
        })
    return {"units": units, "unread": unread}
