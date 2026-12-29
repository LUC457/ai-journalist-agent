"""Compare passages the way a sub-editor would: exact words, forgiving about punctuation style."""

import re
from difflib import SequenceMatcher

from journalist_agent.schemas import CITATION

_FOLD = str.maketrans({"“": '"', "”": '"', "„": '"', "«": '"', "»": '"', "‘": "'", "’": "'",
                       "–": "-", "—": "-", "‑": "-", "\u00a0": " "})
_FIGURE = re.compile(
    r"(?<![\w.])(\d{1,3}(?:,\d{3})+|\d+)(\.\d+)?(?:\s*-?\s*(thousand|million|billion|trillion|bn|tn|[mk](?=\b)))?",
    re.IGNORECASE,
)
_SCALE = {"thousand": 1e3, "k": 1e3, "million": 1e6, "m": 1e6, "billion": 1e9, "bn": 1e9,
          "trillion": 1e12, "tn": 1e12}
_WORDS = ("zero one two three four five six seven eight nine ten eleven twelve thirteen fourteen "
          "fifteen sixteen seventeen eighteen nineteen twenty").split()
_QUOTATION = re.compile(r"[“\"]([^“”\"]{8,}?)[”\"]")
_ABBREVIATION = re.compile(
    r"(?:\b(?:Mr|Mrs|Ms|Dr|Prof|St|Gen|Sen|Rep|Gov|No|vs|etc|Inc|Ltd|Co|Corp|Jan|Feb|Mar|Apr|Aug|"
    r"Sept|Sep|Oct|Nov|Dec|e\.g|i\.e)|\b[A-Z])\.$"
)


def _normalise(text: str) -> tuple[str, list[int]]:
    """Lower-case, unify quotes and spaces, drop citations and emphasis. Keep original positions."""
    skip = [match.span() for match in CITATION.finditer(text)]
    out: list[str] = []
    positions: list[int] = []
    index = 0
    while index < len(text):
        if skip and index == skip[0][0]:
            index = skip.pop(0)[1]
            continue
        char = text[index].translate(_FOLD)
        if char == "*":
            index += 1
            continue
        if char.isspace():
            if out and out[-1] != " ":
                out.append(" ")
                positions.append(index)
        else:
            lowered = char.lower()
            out.append(lowered if len(lowered) == 1 else char)
            positions.append(index)
        index += 1
    return "".join(out), positions


def find_span(text: str, passage: str) -> tuple[int, int] | None:
    """Locate a passage in the original text, ignoring citations, quote style and spacing."""
    needle = _normalise(passage)[0].strip().rstrip(".")
    if len(needle) < 4:
        return None
    haystack, positions = _normalise(text)
    start = haystack.find(needle)
    if start < 0:
        return None
    end = positions[start + len(needle) - 1] + 1
    # Take in a citation and full stop that close the passage.
    trailing = re.match(r"(?:\s*\[S[\d,;\sS]+\])*[.!?]?", text[end:])
    return positions[start], end + (trailing.end() if trailing else 0)


def contains(source: str, quote: str) -> bool:
    """True when every part of the quote appears in the source, in order. "..." marks a cut."""
    haystack = _normalise(source)[0]
    parts = [_normalise(part)[0].strip(" .,;:\"'") for part in re.split(r"\[?(?:\.{3}|…)\]?", quote)]
    parts = [part for part in parts if part]
    if not parts:
        return False
    position = 0
    for part in parts:
        found = haystack.find(part, position)
        if found < 0:
            return False
        position = found + len(part)
    return True


def figures(text: str) -> dict[str, float]:
    """Numbers as written, with their value. "1.2 million" and "1,200,000" have equal values."""
    result = {}
    for match in _FIGURE.finditer(CITATION.sub("", text)):
        value = float(match.group(1).replace(",", "") + (match.group(2) or ""))
        scale = _SCALE.get((match.group(3) or "").lower(), 1)
        result[match.group(0).strip()] = value * scale
    return result


def missing_figures(claim: str, sources: list[str]) -> list[str]:
    """Figures in the claim that none of the sources contain."""
    known: set[float] = set()
    for source in sources:
        known.update(round(value, 6) for value in figures(source).values())
        lowered = source.lower()
        known.update(
            float(value) for value, word in enumerate(_WORDS) if re.search(rf"\b{word}\b", lowered)
        )
    return [shown for shown, value in figures(claim).items() if round(value, 6) not in known]


def quotations(text: str) -> list[str]:
    """Quoted passages of at least four words. Shorter ones are usually titles or terms."""
    clean = CITATION.sub("", text)
    return [q.strip() for q in _QUOTATION.findall(clean) if len(q.split()) >= 4]


def closest_quotation(quote: str, sources: list[str]) -> str | None:
    """The real quotation a misquote most resembles, if one is clearly similar."""
    best, score = None, 0.6
    for source in sources:
        for candidate in quotations(source):
            ratio = SequenceMatcher(None, quote.lower(), candidate.lower()).ratio()
            if ratio > score:
                best, score = candidate, ratio
    return best


def sentences(paragraph: str) -> list[str]:
    """Split into sentences without breaking on initials, abbreviations or citations."""
    result: list[str] = []
    start = 0
    for match in re.finditer(r"[.!?][”\"’')]*(?:\s*\[S[\d,;\sS]+\])*(?=\s+|$)", paragraph):
        head = paragraph[start : match.start() + 1]
        if _ABBREVIATION.search(head):
            continue
        sentence = paragraph[start : match.end()].strip()
        if sentence:
            result.append(sentence)
        start = match.end()
    tail = paragraph[start:].strip()
    if tail:
        result.append(tail)
    return result
