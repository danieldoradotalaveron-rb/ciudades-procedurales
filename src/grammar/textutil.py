"""Text helpers shared by the lexicon finder and the prompt parser: accent folding that keeps indices, and phrase regexes that
accept Spanish/English gender and number endings."""
from __future__ import annotations

import re
import unicodedata


def fold(text: str) -> str:
    """Lowercase, accents removed, SAME LENGTH as the input (so spans index the original text)."""
    out = []
    for ch in text:
        d = unicodedata.normalize("NFKD", ch.lower())
        base = "".join(c for c in d if not unicodedata.combining(c))
        out.append(base[0] if base else " ")
    return "".join(out)


def inflect(word: str) -> str:
    """Regex of a word with endings: dorado -> dorad[oa]s?, ruina -> ruin[oa]s?, cable -> cable(?:s|es)?."""
    if len(word) < 4 or word.endswith("s") or not word.isalpha():
        return re.escape(word)
    if word[-1] in "oa":
        return re.escape(word[:-1]) + "[oa]s?"
    return re.escape(word) + "(?:s|es)?"


def phrase_regex(phrase: str) -> re.Pattern:
    words = fold(phrase).split()
    # "*" stands for up to two words ("campo * de ruinas" reads "campo abierto de ruinas")
    body = r"\s+".join([r"(?:[a-z]+\s+){0,2}[a-z]+" if w == "*" else re.escape(w) for w in words[:-1]] + [inflect(words[-1])])
    return re.compile(r"(?<![a-z0-9])" + body + r"(?![a-z0-9])")
