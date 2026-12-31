"""Why the AI's provider gave no answer, fit to leave Home Assistant: a kind the page has a sentence for in the person's
language, or else the provider's own words, short and with nothing in them that is a key, an address or belongs to the
account. The whole text is in Home Assistant's log, without keys.  @req HA-185
"""

from __future__ import annotations

import re

MOST = 120

KINDS = {
    "key": r"authenticat|authentifizierung|unauthori[sz]ed|permission.?denied|(invalid|incorrect|wrong).{0,12}api.?key|"
    r"api.?key.{0,20}(invalid|not valid|expired)|error code: 40[13]\b",
    "credit": r"credit balance|insufficient.{0,10}(funds|quota|credit|balance)|billing|\bquota\b|error code: 402\b",
    "busy": r"rate.?limit|too many requests|overloaded|resource.?exhausted|error code: (429|529)\b",
    "away": r"connection|cannot connect|connect call failed|timed? ?out|problem talking to|name resolution|unreachable|"
    r"unavailable|error code: 50[0234]\b",
}
KINDS = {kind: re.compile(words, re.IGNORECASE) for kind, words in KINDS.items()}

MESSAGE = re.compile(r"""["']message["']\s*:\s*(["'])((?:\\.|(?!\1).)+)\1""", re.DOTALL)
WRAPPING = re.compile(r"\{.*\}|<[^>]*>", re.DOTALL)
HEAD = re.compile(r"^.*?\berror code: ?\d+", re.IGNORECASE | re.DOTALL)
OWNER = r"(organi[sz]ation|account|user|project|workspace|team|e-?mail|request|req|tenant|deployment|resource)"
PRIVATE = [
    re.compile(p, re.IGNORECASE)
    for p in (
        r"\b[a-z][a-z0-9+.-]*://\S+|\bwww\.\S+",
        r"[^\s@\"'<(]+@[^\s@\"'>)]+",
        r"\b(bearer|basic)\s+\S+",
        r"\b(api[-_ ]?key|access[-_ ]?token|token|authorization|secret|password)\b[\"']?\s*[:=]\s*[\"']?\S+",
        r"\b(sk|pk|rk|org|req|proj|user|usr|acct|key|msg|wrkspc|resp|chatcmpl)[-_][\w*.-]+",
        r"\bAIza[\w-]+",
        r"\b\d{1,3}(\.\d{1,3}){3}(:\d+)?\b",
        r"\[?\b(?=[0-9a-f:]*:[0-9a-f:]*:)[0-9a-f:]{4,}\b\]?(:\d+)?",
        r"\b([\w-]+\.)+[a-z]{2,}\b(:\d+)?(/\S*)?",
        r"\blocalhost\b(:\d+)?",
        r"(?<!\w)/(\w[\w.-]*/)+[\w.-]*",
        r"\b(?=[\w*-]*\d)[\w*-]{10,}",
        r"\b[\w*-]{32,}",
        r"\S*\*{3,}\S*",
    )
]
NAMED = re.compile(
    rf"\b{OWNER}((?:\s+(?:id|name))?)\s*[:=#]?\s*(?:[\"'`(][^\"'`)]*[\"'`)]|(?=\S*\d)\S+)", re.IGNORECASE
)


def why(text: str) -> str | None:
    """The kind of refusal, where the words say it. A provider that names both at once leaves open which it was."""
    for private in PRIVATE:  # an address may hold such a word, too
        text = private.sub("…", text)
    found = {kind for kind, words in KINDS.items() if words.search(text)}
    if {"credit", "busy"} <= found:
        return "limited"
    return next((kind for kind in KINDS if kind in found), None)


def reason(text: str) -> str:
    """The provider's own words, cleaned and short, or nothing where none are left."""
    said = MESSAGE.search(text)
    text = said[2] if said else HEAD.sub("", WRAPPING.sub(" ", text))
    text = NAMED.sub(r"\1", text)
    for private in PRIVATE:
        text = private.sub("…", text)
    text = re.sub(r"\\[nrt]", " ", text)
    text = re.sub(r"[\"'`{}\[\]\\]", "", text)
    text = re.sub(r"(?:\s*…[\s:,]*)+", " … ", text)
    text = re.sub(r"\s+", " ", text).strip(" …:,.-")
    if len(text) > MOST:
        text = text[:MOST].rsplit(" ", 1)[0].rstrip(" …:,.-") + " …"
    return text if re.search(r"[^\W\d_]{3}", text) else ""


def refusal(text: str) -> dict[str, str]:
    """What the page is told: the kind alone where it is known, else the cleaned words, else nothing."""
    if kind := why(text):
        return {"why": kind}
    return {"reason": left} if (left := reason(text)) else {}
