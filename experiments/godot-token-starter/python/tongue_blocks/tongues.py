"""Six Sacred Tongues byte codec (SS1), re-stated for this starter.

The tables below are copied as data from Issac's SCBE-AETHERMOORE repo,
packages/sixtongues/sixtongues.py (MIT). The codec is the one in that file:
byte b -> f"{prefix[b >> 4]}'{suffix[b & 0xF]}", one tongue = 256 tokens.
Upstream notes that src/crypto/sacred_tongues.py uses the same byte<->token
codec (only the harmonic_frequency metadata differs), so either module is
interchangeable with this one for encoding.

Known property, checked in tests/test_tongues.py: tokens are unique WITHIN a
tongue but some strings appear in two tongues (e.g. "oath'ar" is both a
Runethic and a Draumric token). A mixed-tongue stream is therefore only
decodable when the tongue of each position is known. This starter always
fixes the tongue by position (the same rule as blend/unblend in
six-tongues-geoseal), so decoding stays exact.
"""
from __future__ import annotations

from dataclasses import dataclass
from typing import Dict, List, Tuple


@dataclass(frozen=True)
class Tongue:
    code: str
    name: str
    prefixes: Tuple[str, ...]
    suffixes: Tuple[str, ...]

    def __post_init__(self) -> None:
        if len(self.prefixes) != 16 or len(self.suffixes) != 16:
            raise ValueError(f"{self.code}: need 16 prefixes and 16 suffixes")


TONGUES: Dict[str, Tongue] = {
    "ko": Tongue("ko", "Kor'aelin",
                 ("sil", "kor", "vel", "zar", "keth", "thul", "nav", "ael",
                  "ra", "med", "gal", "lan", "joy", "good", "nex", "vara"),
                 ("a", "ae", "ei", "ia", "oa", "uu", "eth", "ar",
                  "or", "il", "an", "en", "un", "ir", "oth", "esh")),
    "av": Tongue("av", "Avali",
                 ("saina", "talan", "vessa", "maren", "oriel", "serin", "nurel", "lirea",
                  "kiva", "lumen", "calma", "ponte", "verin", "nava", "sela", "tide"),
                 ("a", "e", "i", "o", "u", "y", "la", "re",
                  "na", "sa", "to", "mi", "ve", "ri", "en", "ul")),
    "ru": Tongue("ru", "Runethic",
                 ("khar", "drath", "bront", "vael", "ur", "mem", "krak", "tharn",
                  "groth", "basalt", "rune", "sear", "oath", "gnarl", "rift", "iron"),
                 ("ak", "eth", "ik", "ul", "or", "ar", "um", "on",
                  "ir", "esh", "nul", "vek", "dra", "kh", "va", "th")),
    "ca": Tongue("ca", "Cassisivadan",
                 ("bip", "bop", "klik", "loopa", "ifta", "thena", "elsa", "spira",
                  "rythm", "quirk", "fizz", "gear", "pop", "zip", "mix", "chass"),
                 ("a", "e", "i", "o", "u", "y", "ta", "na",
                  "sa", "ra", "lo", "mi", "ki", "zi", "qwa", "sh")),
    "um": Tongue("um", "Umbroth",
                 ("veil", "zhur", "nar", "shul", "math", "hollow", "hush", "thorn",
                  "dusk", "echo", "ink", "wisp", "bind", "ache", "null", "shade"),
                 ("a", "e", "i", "o", "u", "ae", "sh", "th",
                  "ak", "ul", "or", "ir", "en", "on", "vek", "nul")),
    "dr": Tongue("dr", "Draumric",
                 ("anvil", "tharn", "mek", "grond", "draum", "ektal", "temper", "forge",
                  "stone", "steam", "oath", "seal", "frame", "pillar", "rivet", "ember"),
                 ("a", "e", "i", "o", "u", "ae", "rak", "mek",
                  "tharn", "grond", "vek", "ul", "or", "ar", "en", "on")),
}
TONGUE_ORDER: List[str] = ["ko", "av", "ru", "ca", "um", "dr"]

_B2T: Dict[str, List[str]] = {}
_T2B: Dict[str, Dict[str, int]] = {}
for _c, _t in TONGUES.items():
    _B2T[_c] = [f"{_t.prefixes[b >> 4]}'{_t.suffixes[b & 0xF]}" for b in range(256)]
    _T2B[_c] = {tok: b for b, tok in enumerate(_B2T[_c])}
    if len(_T2B[_c]) != 256:
        raise RuntimeError(f"tongue {_c} is not bijective")


def byte_to_token(b: int, tongue: str) -> str:
    return _B2T[tongue][b]


def token_to_byte(tok: str, tongue: str) -> int:
    try:
        return _T2B[tongue][tok]
    except KeyError:
        raise ValueError(f"{tok!r} is not a {tongue} token") from None


def cross_tongue_collisions() -> Dict[str, List[str]]:
    """Token strings that belong to more than one tongue."""
    owners: Dict[str, List[str]] = {}
    for c in TONGUE_ORDER:
        for tok in _B2T[c]:
            owners.setdefault(tok, []).append(c)
    return {t: cs for t, cs in owners.items() if len(cs) > 1}
