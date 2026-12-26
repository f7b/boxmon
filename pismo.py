"""Pixelové písmo boxmonu, kreslené priamo v bodoch displeja.

Znaky sú zapísané ako ťahy hranatého pera. Zrezané rohy dostanú poltón, takže
hrany pôsobia jemnejšie, než je samotný rozostup bodov.
"""
from __future__ import annotations

import functools

from PIL import Image, ImageDraw

_SMALL = {  # pero 2x2, verzálky vysoké 10 bodov
    "A": [[(0, 8), (0, 2), (2, 0), (3, 0), (5, 2), (5, 8)], [(0, 5), (5, 5)]],
    "B": [[(0, 0), (4, 0), (5, 1), (5, 3), (4, 4), (5, 5), (5, 7), (4, 8), (0, 8), (0, 0)], [(0,
         4), (4, 4)]],
    "C": [[(5, 1), (4, 0), (1, 0), (0, 1), (0, 7), (1, 8), (4, 8), (5, 7)]],
    "D": [[(0, 0), (3, 0), (5, 2), (5, 6), (3, 8), (0, 8), (0, 0)]],
    "E": [[(4, 0), (0, 0), (0, 8), (4, 8)], [(0, 4), (3, 4)]],
    "F": [[(4, 0), (0, 0), (0, 8)], [(0, 4), (3, 4)]],
    "G": [[(5, 1), (4, 0), (1, 0), (0, 1), (0, 7), (1, 8), (4, 8), (5, 7), (5, 4), (3, 4)]],
    "H": [[(0, 0), (0, 8)], [(5, 0), (5, 8)], [(0, 4), (5, 4)]],
    "I": [[(0, 0), (0, 8)]],
    "J": [[(4, 0), (4, 7), (3, 8), (1, 8), (0, 7)]],
    "K": [[(0, 0), (0, 8)], [(5, 0), (1, 4), (5, 8)]],
    "L": [[(0, 0), (0, 8), (4, 8)]],
    "M": [[(0, 8), (0, 0), (3, 3), (4, 3), (7, 0), (7, 8)]],
    "N": [[(0, 8), (0, 0)], [(0, 1), (5, 7)], [(5, 0), (5, 8)]],
    "O": [[(1, 0), (4, 0), (5, 1), (5, 7), (4, 8), (1, 8), (0, 7), (0, 1), (1, 0)]],
    "P": [[(0, 8), (0, 0), (4, 0), (5, 1), (5, 4), (4, 5), (0, 5)]],
    "R": [[(0, 8), (0, 0), (4, 0), (5, 1), (5, 3), (4, 4), (0, 4)], [(2, 5), (5, 8)]],
    "S": [[(5, 1), (4, 0), (1, 0), (0, 1), (0, 3), (1, 4), (4, 4), (5, 5), (5, 7), (4, 8), (1, 8),
         (0, 7)]],
    "T": [[(0, 0), (6, 0)], [(3, 0), (3, 8)]],
    "U": [[(0, 0), (0, 7), (1, 8), (4, 8), (5, 7), (5, 0)]],
    "V": [[(0, 0), (0, 2), (3, 8), (6, 2), (6, 0)]],
    "X": [[(0, 0), (5, 8)], [(5, 0), (0, 8)]],
    "Y": [[(0, 0), (0, 2), (2, 4), (3, 4), (5, 2), (5, 0)], [(2.5, 4), (2.5, 8)]],
    "Z": [[(0, 0), (5, 0), (5, 1), (0, 7), (0, 8), (5, 8)]],
    "0": [[(1, 0), (4, 0), (5, 1), (5, 7), (4, 8), (1, 8), (0, 7), (0, 1), (1, 0)]],
    "1": [[(0, 2), (2, 0), (2, 8)], [(0, 8), (4, 8)]],
    "2": [[(0, 1), (1, 0), (4, 0), (5, 1), (5, 3), (0, 8), (5, 8)]],
    "3": [[(0, 0), (4, 0), (5, 1), (5, 3), (4, 4), (5, 5), (5, 7), (4, 8), (0, 8)], [(2, 4), (4,
         4)]],
    "4": [[(4, 8), (4, 0), (0, 5), (5, 5)]],
    "5": [[(5, 0), (0, 0), (0, 3), (4, 3), (5, 4), (5, 7), (4, 8), (0, 8)]],
    "6": [[(4, 0), (1, 0), (0, 1), (0, 7), (1, 8), (4, 8), (5, 7), (5, 4), (4, 3), (0, 3)]],
    "7": [[(0, 0), (5, 0), (5, 2), (2, 6), (2, 8)]],
    "9": [[(5, 5), (1, 5), (0, 4), (0, 1), (1, 0), (4, 0), (5, 1), (5, 7), (4, 8), (1, 8)]],
    ",": [[(1, 7), (1, 9), (0, 10)]],
    ".": [[(0, 8)]],
    ":": [[(0, 2)], [(0, 7)]],
    "-": [[(0, 4), (3, 4)]],
    "!": [[(0, 0), (0, 5)], [(0, 8)]],
    "%": [[(0, 0)], [(6, 8)], [(6, 0), (0, 8)]],
    "°": [],
    " ": [],
    "a": [[(1, 2), (4, 2), (5, 3), (5, 8), (1, 8), (0, 7), (0, 6), (1, 5), (5, 5)]],
    "k": [[(0, 0), (0, 8)], [(4, 2), (1, 5), (4, 8)]],
    "Q": [[(1, 0), (4, 0), (5, 1), (5, 7), (4, 8), (1, 8), (0, 7), (0, 1), (1, 0)], [(3, 6), (5,
         8)]],
    "W": [[(0, 0), (0, 8), (3, 5), (4, 5), (7, 8), (7, 0)]],
    "?": [[(0, 1), (1, 0), (4, 0), (5, 1), (5, 3), (3, 5)], [(3, 8)]],
    "/": [[(4, 0), (0, 8)]],
}
_BIG = {  # pero 3x3, číslice 12x20
    "0": [[(3, 0), (6, 0), (8, 1), (9, 3), (9, 14), (8, 16), (6, 17), (3, 17), (1, 16), (0, 14),
         (0, 3), (1, 1), (3, 0)]],
    "1": [[(0, 4), (4, 0), (4, 17)], [(0, 17), (8, 17)]],
    "2": [[(0, 4), (0, 3), (1, 1), (3, 0), (6, 0), (8, 1), (9, 3), (9, 6), (8, 8), (0, 15), (0,
         17), (9, 17)]],
    "3": [[(0, 2), (1, 1), (3, 0), (6, 0), (8, 1), (9, 3), (9, 5), (8, 7), (6, 8), (3, 8)], [(6,
         8), (8, 9), (9, 11), (9, 14), (8, 16), (6, 17), (3, 17), (1, 16), (0, 15)]],
    "4": [[(7, 17), (7, 0), (6, 0), (0, 10), (0, 12), (9, 12)]],
    "5": [[(9, 0), (0, 0), (0, 7), (6, 7), (8, 8), (9, 10), (9, 14), (8, 16), (6, 17), (3, 17),
         (1, 16), (0, 15)]],
    "6": [[(8, 0), (5, 0), (2, 2), (0, 6), (0, 14), (1, 16), (3, 17), (6, 17), (8, 16), (9, 14),
         (9, 10), (8, 8), (6, 7), (3, 7), (0, 9)]],
    "7": [[(0, 0), (9, 0), (9, 3), (4, 11), (4, 17)]],
    "8": [[(3, 0), (6, 0), (8, 1), (9, 3), (9, 5), (8, 7), (6, 8), (3, 8), (1, 7), (0, 5), (0, 3),
         (1, 1), (3, 0)], [(3, 8), (6, 8), (8, 9), (9, 11), (9, 14), (8, 16), (6, 17), (3, 17), (1,
         16), (0, 14), (0, 11), (1, 9), (3, 8)]],
    "9": [[(1, 17), (4, 17), (7, 15), (9, 11), (9, 3), (8, 1), (6, 0), (3, 0), (1, 1), (0, 3), (0,
         7), (1, 9), (3, 10), (6, 10), (9, 8)]],
    ",": [[(1, 16), (1, 17), (0, 19)]],
    ":": [[(0, 5)], [(0, 13)]],
    "-": [[(0, 9), (5, 9)]],
}
# Osmička má výraznejší pás, aby sa z diaľky nepomýlila s nulou
_EIGHT = (".#####.", "#######", "##...##", "##...##", ".#####.", ".#####.", "##...##", "##...##",
          "#######", ".#####.")
_RING = [(1, 0), (2, 0), (3, 0), (0, 1), (0, 2), (0, 3), (4, 1), (4, 2), (4, 3), (1, 4), (2, 4),
         (3, 4)]  # znak stupňa
_BASE = {"Á": "A", "Ä": "A", "Č": "C", "Ď": "D", "É": "E", "Í": "I", "Ĺ": "L", "Ľ": "L",
         "Ň": "N", "Ó": "O", "Ô": "O", "Ŕ": "R", "Š": "S", "Ť": "T", "Ú": "U", "Ý": "Y",
         "Ž": "Z"}
_ACUTE = ((1, -3), (2, -3), (0, -2), (1, -2))
_CARON = ((-1, -3), (0, -3), (2, -3), (3, -3), (0, -2), (1, -2), (2, -2))
_HAT = ((0, -3), (1, -3), (2, -3), (-1, -2), (0, -2), (2, -2), (3, -2))
_DOTS = ((-1, -3), (0, -3), (-1, -2), (0, -2), (2, -3), (3, -3), (2, -2), (3, -2))
_MARK = {**dict.fromkeys("ÁÉÍĹÓŔÚÝ", _ACUTE), **dict.fromkeys("ČĎŇŠŤŽ", _CARON),
         "Ô": _HAT, "Ä": _DOTS}
BIG_H = 20
_TOP, _SMALL_H = 5, 19  # miesto nad verzálkou a výška celej masky
SOFT = 110              # poltón v zrezaných rohoch, 0 až 255


def _stroke(paths, pen: int) -> set[tuple[int, int]]:
    points = set()
    for path in paths:
        for (x0, y0), (x1, y1) in zip(path, path[1:] or path):
            steps = max(1, 2 * round(max(abs(x1 - x0), abs(y1 - y0))))
            for k in range(steps + 1):
                x = round(x0 + (x1 - x0) * k / steps + 1e-6)
                y = round(y0 + (y1 - y0) * k / steps + 1e-6)
                points |= {(x + i, y + j) for i in range(pen) for j in range(pen)}
    return points


def _corners(points) -> set[tuple[int, int]]:
    """Prázdne body v schodoch šikmých hrán. Pravé uhly ostanú ostré."""
    result = set()
    for x, y in points:
        for dx in (-1, 1):
            for dy in (-1, 1):  # (x, y) je sused vo zvislom smere od rohu
                ex, ey = x, y - dy
                if ((ex, ey) not in points and (ex + dx, ey) in points
                        and (ex + dx, ey - dy) not in points and (ex - dx, y) not in points):
                    result.add((ex, ey))
    return result


@functools.lru_cache(maxsize=128)
def _glyph(char: str) -> tuple[frozenset, int]:
    if char == " ":
        return frozenset(), 4
    if char == "°":
        return frozenset(_RING), 5
    if char == "8":
        return frozenset((x, y) for y, row in enumerate(_EIGHT)
                         for x, bit in enumerate(row) if bit == "#"), 7
    points = _stroke(_SMALL[_BASE.get(char, char)], 2)
    width = max(x for x, _ in points) + 1
    if char == "Ľ":
        points |= {(4, 0), (5, 0), (4, 1), (5, 1), (4, 2)}
    elif char in _MARK:
        left = (width - 3) // 2
        points |= {(left + x, y) for x, y in _MARK[char]}
    return frozenset(points), width


def text_width(text: str) -> int:
    return sum(_glyph(c)[1] + 2 for c in text) - 2


@functools.lru_cache(maxsize=256)
def _text_mask(text: str) -> Image.Image:
    mask = Image.new("L", (text_width(text) + 4, _SMALL_H))
    draw, x = ImageDraw.Draw(mask), 1
    for char in text:
        points, width = _glyph(char)
        if points:
            soft = _corners(points) if char not in "°8" else ()
            draw.point([(x + a, _TOP + b) for a, b in soft], fill=SOFT)
            draw.point([(x + a, _TOP + b) for a, b in points], fill=255)
        x += width + 2
    return mask


def put_text(img, x: int, y: int, text: str, color, align: str = "l",
             shadow=(30, 26, 30)) -> int:
    """Malé písmo; y je horná hrana verzálok, diakritika je nad ňou."""
    if align != "l":
        x -= text_width(text) // (1 if align == "r" else 2)
    mask = _text_mask(text)
    if shadow:
        img.paste(shadow, (x, y - _TOP + 1), mask)
    img.paste(color, (x - 1, y - _TOP), mask)
    return x + text_width(text) + 2


def _mix(a, b, amount: float) -> tuple[int, int, int]:
    return tuple(round(p + (q - p) * amount) for p, q in zip(a, b))


def big_width(text: str) -> int:
    return sum(max(x for x, _ in _stroke(_BIG[c], 3)) + 3 for c in text) - 2


@functools.lru_cache(maxsize=64)
def _big_image(text: str, color, low, outline) -> Image.Image:
    """Číslice s obrysom, svetlou hornou hranou a jemným prechodom nadol."""
    img = Image.new("RGBA", (big_width(text) + 5, BIG_H + 6))
    draw, x, points = ImageDraw.Draw(img), 1, set()
    for char in text:
        glyph = _stroke(_BIG[char], 3)
        points |= {(x + a, 1 + b) for a, b in glyph}
        x += max(a for a, _ in glyph) + 3
    around = {(a + i, b + j) for a, b in points for i in (-1, 0, 1) for j in (-1, 0, 1)}
    around |= {(a + 2, b + 2) for a, b in points}
    draw.point(list(around), fill=(*outline, 255))
    bright, dark = _mix(color, (255, 255, 255), 0.6), _mix(low, (50, 34, 60), 0.28)
    raster = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))

    def tone(a: int, b: int) -> tuple[int, int, int]:
        amount = min(1, max(0, (b - 5) / 13)) * 4  # štyri odtiene, medzi nimi raster
        step = int(amount)
        return _mix(color, low, min(4, step + (amount - step > raster[b % 4][a % 4] / 16)) / 4)

    for a, b in _corners(points):
        draw.point((a, b), fill=(*_mix(outline, tone(a, b), 0.5), 255))
    for a, b in points:
        if (a, b - 1) not in points and b < 16:
            shade = bright
        elif (a, b + 1) not in points or ((a + 1, b) not in points and b > 9):
            shade = _mix(tone(a, b), dark, 0.6)
        else:
            shade = tone(a, b)
        draw.point((a, b), fill=(*shade, 255))
    return img


def put_big(img, x: int, y: int, text: str, color, low, outline=(18, 30, 34)) -> int:
    art = _big_image(text, color, low, outline)
    img.paste(art, (x - 1, y - 1), art)
    return x + big_width(text) + 2
