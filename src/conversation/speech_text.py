# SPDX-License-Identifier: AGPL-3.0-or-later
# Copyright (C) 2026 Samed KIZILHAN — Praevidio AI (https://github.com/SamedKizilhan/Praevidio-AI)
"""
Praevidio AI — text as it should be SPOKEN
==========================================
The screen and the transcript keep numbers as digits ("yüzde 0,27", "10.000 kişiden 27"). A text-to-speech
model reads Turkish digits unreliably, above all decimals with a comma, so the text sent to it has every
number written out in words:

    "yüzde 0,27"          -> "yüzde sıfır virgül yirmi yedi"
    "10.000 kişiden 27"   -> "on bin kişiden yirmi yedi"
    "50–80 yaş"           -> "elli ile seksen yaş"

Only the audio changes; `speakable()` is applied where audio is synthesised (Channel in voice_agent.py).
Digits that are part of a name (PM2.5, NG12) are left to the speech model.
"""
import re

_ONES = ["", "bir", "iki", "üç", "dört", "beş", "altı", "yedi", "sekiz", "dokuz"]
_TENS = ["", "on", "yirmi", "otuz", "kırk", "elli", "altmış", "yetmiş", "seksen", "doksan"]
_SCALES = [(1_000_000_000, "milyar"), (1_000_000, "milyon"), (1_000, "bin")]
_LETTER = "A-Za-zÇĞİÖŞÜçğıöşü"


def _below_thousand(n: int) -> str:
    parts = []
    if n >= 100:
        if n // 100 > 1:
            parts.append(_ONES[n // 100])
        parts.append("yüz")
        n %= 100
    if n >= 10:
        parts.append(_TENS[n // 10])
        n %= 10
    if n:
        parts.append(_ONES[n])
    return " ".join(parts)


def number_to_words(n: int) -> str:
    """0 -> "sıfır", 1000 -> "bin" (not "bir bin"), 10000 -> "on bin", 1250 -> "bin iki yüz elli"."""
    if n == 0:
        return "sıfır"
    parts = []
    for value, name in _SCALES:
        if n >= value:
            count, n = divmod(n, value)
            parts.append(name if (value == 1_000 and count == 1) else f"{_below_thousand(count)} {name}")
    if n:
        parts.append(_below_thousand(n))
    return " ".join(parts)


def _decimals_to_words(digits: str) -> str:
    """"27" -> "yirmi yedi", "05" -> "sıfır beş", "5" -> "beş"."""
    zeros = len(digits) - len(digits.lstrip("0"))
    rest = digits[zeros:]
    return " ".join(["sıfır"] * zeros + ([number_to_words(int(rest))] if rest else []))


def _number(match) -> str:
    whole, sep, frac = match.group("whole"), match.group("sep"), match.group("frac")
    words = number_to_words(int(whole.replace(".", "")))
    if frac:
        words += (" virgül " if sep == "," else " nokta ") + _decimals_to_words(frac)
    return words


# a number: optional thousands dots ("10.000"), optional decimals after a comma ("0,27") or a dot ("2.5");
# not when glued to a letter on either side (PM2.5, NG12, 3D)
_NUMBER = re.compile(
    rf"(?<![{_LETTER}\d.,])(?P<whole>\d{{1,3}}(?:\.\d{{3}})+|\d+)(?:(?P<sep>[,.])(?P<frac>\d+))?(?![{_LETTER}\d])")


def speakable(text: str) -> str:
    """The same sentence with every number written out in Turkish words."""
    if not text or not re.search(r"\d", text):
        return text
    t = re.sub(r"(\d)\s*[–—-]\s*(?=\d)", r"\1 ile ", text)          # "50–80" -> "50 ile 80"
    t = re.sub(r"%\s*(?=\d)", "yüzde ", t)                          # "%1,5" -> "yüzde 1,5"
    t = re.sub(r"×\s*(?=\d)", "çarpı ", t)
    return _NUMBER.sub(_number, t)
