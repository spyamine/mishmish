"""The mishmish flower logo as terminal pixel art (drawn from docs/logo.png, see docs/logo-animated.svg).

Each letter is a brand color and "." is see-through, so the logo sits on whatever background your terminal has. Two pixel
rows share one text row using the half blocks "▀" and "▄", so the bouquet keeps the logo's shape and colors. The outline is
a warm mid-brown rather than the logo's dark ink, so it stays visible on dark terminals and still looks right on light ones.
"""

from __future__ import annotations

PIXELS = {
    ".": None,  # see-through
    "K": (0x7A, 0x62, 0x5A),  # outline
    "B": (0x1B, 0x9B, 0xD8),  # sky
    "O": (0xF7, 0xA2, 0x1B),  # marigold
    "Y": (0xFF, 0xC4, 0x14),  # sunflower
    "R": (0xEF, 0x4B, 0x2C),  # poppy
    "G": (0x2C, 0x9F, 0x4B),  # leaf
}

LOGO = [
    ".............KKK..............",
    ".............BBBK.............",
    "............KBBBBK............",
    ".........KKKKBBBBKKKK.........",
    "........KBBBKBBBKBBBBK........",
    "........BBBBBKOOKBBBBK........",
    "........KBBBKOOOOBBBBK........",
    ".........KBBKOOOOKBBK.........",
    "..........KKBKOOKBKK..........",
    "..........BBBBKKBBBK...KKK....",
    "....KKK..KBBBBKBBBBB...GGG....",
    "...KYYYK..BBBBKKBBBB..KGGK....",
    "...YYYYK..KKBKK.KBKK..KGG.....",
    "...YYYYKYYK........KKKKGKKKGKK",
    ".KKYYKKYYYY.......KRRKKKKGGGGK",
    "KYYYKRRKYYY.KK....KRRKYKGGGGK.",
    "KYYYKRRKYYY.KK..KK..KKYKKKK...",
    "KYYYYKKYYKK.....KK..KKKKGGK...",
    ".KYYYYYYKK.....K...KKRRKKGGK..",
    "..KKKYYYK.K..KK...K.KRRK.KGK..",
    ".....KKK...K..K..K...KK...KK..",
    "...........KK...K.............",
    "....KKKKK....KKKK...KKKKKK....",
    "....KGGGGGK...KK...KGGGGGK....",
    "....KGGGKGGK..KK.KGGGKGGG.....",
    ".....KGGGKKGK.K..KGKGGGGK.....",
    "......KKGGGKGK..KGKGGGK.......",
    "........KKGGKKK.KKGGKK........",
    "...........KKKKKKK............",
    "..............KK..............",
]

WIDTH = len(LOGO[0])
HEIGHT = len(LOGO) // 2  # text rows


def _cell(top: str, bottom: str) -> tuple[str, str]:
    """(escape codes, character) for two stacked pixels; see-through ones leave the terminal's own background alone."""
    t, b = PIXELS[top], PIXELS[bottom]
    if t is None and b is None:
        return "\033[0m", " "
    if t is None:  # only the lower half is drawn
        return f"\033[0;38;2;{b[0]};{b[1]};{b[2]}m", "▄"
    if b is None:  # only the upper half is drawn
        return f"\033[0;38;2;{t[0]};{t[1]};{t[2]}m", "▀"
    return f"\033[0;38;2;{t[0]};{t[1]};{t[2]};48;2;{b[0]};{b[1]};{b[2]}m", "▀"


def render() -> list[str]:
    """The logo as truecolor text rows, each exactly WIDTH cells wide (a color code only where the look changes)."""
    lines = []
    for top, bottom in zip(LOGO[::2], LOGO[1::2]):
        out, last = [], None
        for t, b in zip(top, bottom):
            code, char = _cell(t, b)
            if code != last:
                out.append(code)
                last = code
            out.append(char)
        lines.append("".join(out) + "\033[0m")
    return lines
