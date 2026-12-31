"""Why the AI's provider gave no answer, fit to leave Home Assistant: a kind the page has a sentence for in the
person's language, or else one of the plain phrases below, or nothing. The provider's own words never leave: a name, an
address or an id in a form nobody thought of would stay in them. The log has the start of them, without keys.
@req HA-185
"""

from __future__ import annotations

import re

# Characters of the provider's words. An error may repeat a whole picture: the patterns would hold up Home Assistant.
READ = 2000

KINDS = {
    "key": r"authenticat|authentifizierung|unauthori[sz]ed|(invalid|incorrect|wrong).{0,12}api.?key|"
    r"api.?key.{0,20}(invalid|not valid|expired)|error code: 401\b",
    "credit": r"credit balance|insufficient.{0,10}(funds|quota|credit|balance)|billing|\bquota\b|error code: 402\b",
    "busy": r"rate.?limit|too many requests|overloaded|resource.?exhausted|error code: (429|529)\b",
    "away": r"connection|cannot connect|connect call failed|timed? ?out|problem talking to|name resolution|unreachable|"
    r"unavailable|error code: 50[0234]\b",
}
KINDS = {kind: re.compile(words, re.IGNORECASE) for kind, words in KINDS.items()}

SAYS = {
    "model not found": r"\bmodel\b.{0,80}(not found|not exist|unknown|not available|no longer)|not_found_error|"
    r"unknown model",
    "the request is too long": r"(prompt|context|input|request).{0,40}(too (long|large)|exceed)|context.{0,10}length",
    "it cannot read pictures": r"(image|vision).{0,40}(not supported|unsupported)|not support.{0,30}(image|vision)",
    "it does not support this kind of answer": r"(json|schema|format|structured|tool)s?\b.{0,40}not supported|"
    r"not support.{0,30}(json|schema|format|structured|tool)",
    "this account may not do that": r"permission.?denied|permission_error|forbidden|error code: 403\b",
    "blocked by its safety rules": r"safety|content.?(policy|filter|management)|moderation",
    "a fault at the provider": r"internal.?server.?error|\bapi_error\b|error code: 500\b",
}
SAYS = {phrase: re.compile(words, re.IGNORECASE) for phrase, words in SAYS.items()}


def start_of(text: str) -> str:
    """As much of the provider's words as is read, without addresses: one may hold a word that tells a kind."""
    return " ".join(word for word in text[:READ].split() if "/" not in word and "@" not in word)


def refusal(text: str) -> dict[str, str]:
    """What the page is told. A provider that names both the credit and the rate leaves open which it was."""
    text = start_of(text)
    found = [kind for kind, words in KINDS.items() if words.search(text)]
    if {"credit", "busy"} <= set(found):
        return {"why": "limited"}
    if found:
        return {"why": found[0]}
    return next(({"reason": phrase} for phrase, words in SAYS.items() if words.search(text)), {})
