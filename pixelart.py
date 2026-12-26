"""Pôvodná grafika boxmonu s väčšími bodmi, zapína sa cez grafika = pixelart.

Kreslí sa na plátno 240x160 (rozlíšenie Game Boy Advance) a zväčší sa presne
dvakrát na 480x320, takže každý bod je ostrý štvorček 2x2. Písmo, obrázky aj
krajina sú nakreslené tu v kóde, nepoužívajú sa žiadne cudzie súbory.
"""
from __future__ import annotations

import functools
import math
import time

from PIL import Image, ImageDraw

import obraz
from obraz import (AXIS, GOAL_COLOR, SCALE_TOP, STATES, TICK, Metric, axis, columns, daylight,
                   free_spot, labelled, leaf_band, net, num, pick_window, place_labels,
                   span_text, states, stats, time_marks)

W, H = 240, 160
SIZE = (W * 2, H * 2)

# --------------------------------------------------------------------------
# Farby
# --------------------------------------------------------------------------
PAL = {
    "k": (20, 22, 28), "w": (250, 246, 226), "s": (178, 186, 178),
    "g": (62, 142, 65), "G": (118, 194, 74), "l": (190, 226, 104), "d": (32, 84, 60),
    "r": (196, 62, 54), "R": (238, 120, 72), "p": (240, 150, 140),
    "y": (246, 208, 92), "Y": (252, 236, 168), "o": (222, 140, 50),
    "b": (44, 110, 164), "B": (100, 188, 220), "c": (190, 238, 240),
    "n": (94, 56, 38), "N": (146, 92, 52), "m": (190, 132, 76),
}
INK, STATION, PROBE = PAL["k"], (255, 240, 200), (126, 232, 244)
AVERAGE, ALERT, DIM = (196, 172, 76), (255, 128, 96), (150, 176, 150)
PANEL_TOP, PANEL_BOTTOM = (30, 62, 56), (18, 36, 40)
NIGHT, DAY = ((18, 24, 52), (38, 48, 88)), ((40, 96, 128), (70, 138, 146))
GRAPH_NIGHT, GRAPH_DAY = (8, 11, 24), (12, 25, 30)  # podklad grafov
# Krajiny dole: obloha (noc, deň) vždy zhora nadol
DESERT_SKY = ((34, 24, 62), (104, 54, 88)), ((226, 128, 82), (250, 206, 128))
STORM_SKY = ((14, 16, 32), (38, 44, 64)), ((58, 66, 86), (100, 112, 124))
BAYER = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))


def dither(x: int, y: int, amount: float) -> bool:
    """Usporiadaný raster: s rastúcim amount je zapnutých viac bodov."""
    return amount * 16 > BAYER[y & 3][x & 3] + 0.5


# --------------------------------------------------------------------------
# Písmo
# --------------------------------------------------------------------------
_SMALL = {
    "A": "010 101 111 101 101", "B": "110 101 110 101 110", "C": "011 100 100 100 011",
    "D": "110 101 101 101 110", "E": "111 100 110 100 111", "F": "111 100 110 100 100",
    "G": "0111 1000 1011 1001 0111", "H": "101 101 111 101 101", "I": "1 1 1 1 1",
    "J": "001 001 001 101 010", "K": "1001 1010 1100 1010 1001",
    "L": "100 100 100 100 111", "M": "10001 11011 10101 10001 10001",
    "N": "1001 1101 1011 1001 1001", "O": "0110 1001 1001 1001 0110",
    "P": "110 101 110 100 100", "Q": "0110 1001 1001 1010 0101",
    "R": "110 101 110 101 101", "S": "011 100 010 001 110", "T": "111 010 010 010 010",
    "U": "101 101 101 101 011", "V": "10001 10001 01010 01010 00100",
    "W": "10001 10001 10101 11011 10001", "X": "101 101 010 101 101",
    "Y": "101 101 010 010 010", "Z": "111 001 010 100 111",
    "k": "100 101 110 110 101", "a": "000 011 101 101 011",
    "0": "111 101 101 101 111", "1": "01 11 01 01 01", "2": "111 001 111 100 111",
    "3": "111 001 011 001 111", "4": "101 101 111 001 001", "5": "111 100 111 001 111",
    "6": "111 100 111 101 111", "7": "111 001 010 010 010", "8": "111 101 111 101 111",
    "9": "111 101 111 001 111",
    " ": "00 00 00 00 00", ",": "00 00 00 01 10", ".": "0 0 0 0 1", ":": "0 1 0 1 0",
    "-": "00 00 11 00 00", "!": "1 1 1 0 1", "?": "110 001 010 000 010",
    "%": "1001 0001 0110 1000 1001", "°": "11 11 00 00 00", "/": "001 001 010 100 100",
    "^": "00100 01110 11111 00000 00000", "_": "00000 00000 11111 01110 00100",
}
_BASE = {"Á": "A", "Ä": "A", "Č": "C", "Ď": "D", "É": "E", "Í": "I", "Ĺ": "L", "Ľ": "L",
         "Ň": "N", "Ó": "O", "Ô": "O", "Ŕ": "R", "Š": "S", "Ť": "T", "Ú": "U", "Ý": "Y",
         "Ž": "Z"}
_ACUTE, _CARON, _HAT, _DOTS = ("01", "10"), ("101", "010"), ("010", "101"), ("000", "101")
_MARK = {**dict.fromkeys("ÁÉÍĹÓŔÚÝ", _ACUTE), **dict.fromkeys("ČĎŇŠŤŽ", _CARON),
         "Ô": _HAT, "Ä": _DOTS}

_BIG = {
    "0": ".#####. ##...## ##...## ##..### ##.#.## ###..## ##...## ##...## .#####.",
    "1": "..## .### #### ..## ..## ..## ..## ..## ..##",
    "2": ".#####. ##...## .....## ....### ..####. .###... ###.... ##..... #######",
    "3": "######. .....## .....## .....## .#####. .....## .....## .....## ######.",
    "4": "....### ...#### ..##.## .##..## ##...## ####### .....## .....## .....##",
    "5": "####### ##..... ##..... ######. .....## .....## .....## ##...## .#####.",
    "6": "..####. .##.... ##..... ######. ##...## ##...## ##...## ##...## .#####.",
    "7": "####### .....## ....##. ....##. ...##.. ...##.. ..##... ..##... ..##...",
    "8": ".#####. ##...## ##...## ##...## .#####. ##...## ##...## ##...## .#####.",
    "9": ".#####. ##...## ##...## ##...## .###### .....## .....## ....##. .####..",
    "-": "..... ..... ..... ..... ##### ##### ..... ..... .....",
    ",": "... ... ... ... ... ... .## .## ##.",
    ":": ".. .. ## ## .. ## ## .. ..",
}


def _width(char: str) -> int:
    return len(_SMALL[_BASE.get(char, char)].split(" ")[0])


def text_width(text: str) -> int:
    return sum(_width(c) + 1 for c in text) - 1


def put_text(img, x: int, y: int, text: str, color, align: str = "l", shadow=INK) -> int:
    """Malé verzálkové písmo vysoké 5 bodov; diakritika zaberá 2 body nad ním."""
    if align != "l":
        x -= text_width(text) // (1 if align == "r" else 2)
    points = []
    for char in text:
        for dy, row in enumerate(_SMALL[_BASE.get(char, char)].split(" ")):
            points += [(x + dx, y + dy) for dx, bit in enumerate(row) if bit == "1"]
        if char == "Ľ":
            points += [(x + 2, y), (x + 2, y + 1)]
        elif char in _MARK:
            mark = _MARK[char]
            left = x + (_width(char) - len(mark[0])) // 2
            points += [(left + dx, y - 3 + dy) for dy, row in enumerate(mark)
                       for dx, bit in enumerate(row) if bit == "1"]
        x += _width(char) + 1
    _points(img, points, color, shadow)
    return x


def put_big(img, x: int, y: int, text: str, color) -> int:
    """Veľké číslice s prechodom, aký mali hry na 16-bitových konzolách."""
    shade = tuple(int(c * 0.72) for c in color)
    light, dark = [], []
    for char in text:
        rows = _BIG[char].split(" ")
        for dy, row in enumerate(rows):
            for dx, bit in enumerate(row):
                if bit == "#":
                    low = dy > 5 or (dy == 5 and (x + dx) % 2)
                    (dark if low else light).append((x + dx, y + dy))
        x += len(rows[0]) + 1
    _points(img, light + dark, color, INK)
    _points(img, dark, shade, None)
    return x


def _points(img, points, color, shadow) -> None:
    draw = ImageDraw.Draw(img)
    if shadow:
        draw.point([(x + 1, y + 1) for x, y in points], fill=shadow)
    draw.point(points, fill=color)


# --------------------------------------------------------------------------
# Obrázky (bodka je priehľadná, písmená sú farby z PAL)
# --------------------------------------------------------------------------
def _mirror(rows):
    return [r + r[::-1] for r in rows]


THERMOMETER = """
...kkk...
..kwwsk..
..kwrsk..
..kwrsk..
..kwrsk..
..kwrsk..
.kwrrrsk.
.krRrrrk.
.krRrrrk.
.kkrrrkk.
...kkk...""".split()
DROP = """
....k....
...kBk...
...kBk...
..kcBBk..
..kcBBk..
.kcBBBbk.
.kcBBBbk.
.kBBBBbk.
.kBBBbbk.
..kbbbk..
...kkk...""".split()
LEAF = """
......kkk
....kkGGk
...kGGlGk
..kGGlGGk
.kGGlGgGk
.kGlGggk.
.klGgggk.
.kGgggk..
.kkkkk...
kNk......
kk.......""".split()
FROG = _mirror("""
..kkkk...
.kGwwGk..
.kGwkGkkk
.kGwkGGGG
.kGGGGGGG
kGGGGGGGG
kGpGGGGGG
kGGkkkkkk
.kgGGGGGG
.kkgYYYYY
kGGkYYYYY
kGgGkYYYY
kgggkgYYY
.kkkkkkkk""".split())
FROG_BLINK = _mirror("""
.........
..kkkk...
.kGGGGkkk
.kGkkGGGG
.kGGGGGGG
kGGGGGGGG
kGpGGGGGG
kGGkkkkkk
.kgGGGGGG
.kkgYYYYY
kGGkYYYYY
kGgGkYYYY
kgggkgYYY
.kkkkkkkk""".split())
FROG_JUMP = _mirror("""
..kkkk...
.kGwwGk..
.kGwkGkkk
.kGwkGGGG
.kGGGGGGG
kGGGGGGGG
kGpGGkkkk
kGGGGkrrr
.kgGGGkkk
.kkgYYYYY
kGgkYYYYY
kgk.kgggg
kgk..kkkk
.k.......""".split())
UMBRELLA = _mirror("""
.......kk
....kkklG
..kklGGlG
.klGGGlGG
kGGGglGGg
kgkkgkkgg
.k..k..kk""".split())
SWEAT = "..k..|.kck.|kcBBk|kcBbk|.kkk.".split("|")
FERN = "l...l...l|.G.gGg.G.|..GgGgG..|...gGg...|.G..g..G.|..Ggggg..|....g....".split("|")
MUSHROOM = "..kkk..|.krrwk.|krwrrrk|krrrrwk|.kkkkk.|..kYk..|..kYk..".split("|")
FLOWER = ".y.y.|yYoYy|.yoy.|..g..|Gg.g.|.ggG.|..g..".split("|")
CLOUD = "....sss.....|..sswwwss...|.swwwwwwwss.|swwwwwwwwwws|.ssssssssss.".split("|")
SUN = "..yyy..|.yYYYy.|yYYYYYy|yYYYYYy|yYYYYYy|.yYYYy.|..yyy..".split("|")
MOON = "..YYY..|.YY....|YY.....|YY.....|YY.....|.YY...Y|..YYYY.".split("|")
HEART = ".rr.rr.|rpRrrRr|rRRRRRr|.rRRRr.|..rRr..|...r...".split("|")
HEART_EMPTY = ".kk.kk.|k..k..k|k.....k|.k...k.|..k.k..|...k...".split("|")
SEEDLING = "G..l.|gG.Gl|.g.g.|..g..|..g..".split("|")


CACTUS = "...kk...|..kGgk..|kk.Gg.kk|kGkGgkGk|kGkGgkGk|kGGGggGk|.kkGgkk.|...Gg...|...Gg...|...Gg...".split("|")
CACTUS_SMALL = "..G..|G.G.G|GGGgg|..G..|..G..".split("|")
SKULL = ".www.|wkwkw|wwwww|.wsw.".split("|")
TUMBLEWEED = ("..mNm..|.mNmNm.|mNm.mNm|NmNmNmN|mNm.mNm|.mNmNm.|..mNm..".split("|"),
              "..NmN..|.NmNmN.|Nm.N.mN|mNmNmNm|Nm.N.mN|.NmNmN.|..NmN..".split("|"))
GLASSES = _mirror(".kkkkkkkk|.kkBkk...|..kkk....".split("|"))


def sprite(img, rows, x: int, y: int) -> None:
    pixels = {}
    for dy, row in enumerate(rows):
        for dx, char in enumerate(row):
            if char != ".":
                pixels.setdefault(char, []).append((x + dx, y + dy))
    draw = ImageDraw.Draw(img)
    for char, points in pixels.items():
        draw.point(points, fill=PAL[char])


# Rovnaké veličiny ako v obraz.py, iba s vlastnými ikonami a farbami
METRICS = (
    Metric("TEPLOTA °C", 1, lambda p: p.temp_c, 2, -math.inf, math.inf, THERMOMETER,
           ((250, 176, 84), (202, 88, 58), (112, 42, 58))),
    Metric("VLHKOSŤ %", 0, lambda p: p.humidity, 8, 0, 100, DROP,
           ((140, 214, 232), (44, 120, 172), (26, 62, 116))),
    Metric("VPD kPa", 2, lambda p: p.vpd_kpa, 0.2, 0, math.inf, LEAF,
           ((176, 218, 92), (62, 136, 66), (84, 54, 42))),
)


# --------------------------------------------------------------------------
# Skladanie obrazovky
# --------------------------------------------------------------------------
HEAD, ROW_H = 11, 36
BOTTOM = 132                         # koniec posledných panelov, v nich je aj čas
LEFT_W = 67                          # presne na hodnotu ako -12,4 a jej min/max
PLOT_X, PLOT_W, PLOT_H = LEFT_W + 4, 146, 30
PLOT_TALL = BOTTOM - 1 - HEAD - 2 * ROW_H - 3  # posledný graf aj s časom
AXIS_RIGHT, LEGEND_X = W - 5, 87
CLOCK_Y, SCENE_Y = 119, 140
CLOCK_DATE_X = 40
POND = (0, 134, 239, 159)            # rám so žabkou


def _panel(img, x0: int, y0: int, x1: int, y1: int, fill: bool = True) -> None:
    """Drevený rám s vyrezaným oknom."""
    draw = ImageDraw.Draw(img)
    draw.rectangle((x0, y0, x1, y1), fill=PAL["N"], outline=PAL["n"])
    draw.line((x0 + 1, y0 + 1, x1 - 1, y0 + 1), fill=PAL["m"])
    draw.line((x0 + 1, y0 + 1, x0 + 1, y1 - 1), fill=PAL["m"])
    draw.rectangle((x0 + 2, y0 + 2, x1 - 2, y1 - 2), fill=INK)
    if fill:
        for y in range(y0 + 3, y1 - 1):
            amount = (y - y0) / (y1 - y0)
            for x in range(x0 + 3, x1 - 1):
                img.putpixel((x, y), PANEL_BOTTOM if dither(x, y, amount) else PANEL_TOP)
    for x, y in ((x0 + 1, y0 + 1), (x1 - 1, y0 + 1), (x0 + 1, y1 - 1), (x1 - 1, y1 - 1)):
        img.putpixel((x, y), PAL["y"])


def _mix(a, b, amount: float) -> tuple[int, int, int]:
    return tuple(round(p + (q - p) * amount) for p, q in zip(a, b))


def shades(ground) -> tuple:
    """Telo a hĺbka výplne stmavené tak, aby čísla a sieť ostali čitateľné."""
    _, body, deep = ground
    return (_mix(_mix(body, INK, 0.35), PANEL_BOTTOM, 0.25),
            _mix(_mix(deep, INK, 0.35), PANEL_BOTTOM, 0.15))


def _chart(img, top: int, metric: Metric, data, means, now: float, window: int,
           stage: str, goal, band) -> None:
    last = metric is METRICS[-1]
    y0, height = top + 3, PLOT_TALL if last else PLOT_H
    axis_h = PLOT_TALL - 8 if last else PLOT_H  # pod osou VPD je ešte riadok s časmi
    plot = Image.new("RGB", (PLOT_W, height))
    px, per_px = plot.load(), window * 3600 / (PLOT_W - 1)
    # Podklad: v noci tmavomodrý, cez deň zelenkastý, podľa času stĺpca
    for x in range(PLOT_W):
        light = daylight(now - (PLOT_W - 1 - x) * per_px)
        for y in range(height):
            px[x, y] = GRAPH_DAY if dither(x + 1, y + 2, light) else GRAPH_NIGHT
    pen = ImageDraw.Draw(img)
    pen.line((PLOT_X + PLOT_W, y0 + 1, PLOT_X + PLOT_W, y0 + axis_h - 2), fill=AXIS)
    times = [(x, label) for x, label in time_marks(now, window, PLOT_W) if 2 < x < PLOT_W - 1]
    values = [v for line in data for v in line.values()]

    def finish() -> None:
        img.paste(plot, (PLOT_X, y0))
        if last:
            for x, label in place_labels(times, text_width, 1, PLOT_W - 1, 4):
                put_text(img, PLOT_X + x, y0 + height - 8, label, TICK, "c")

    if not values:
        net(px, [round(3 + i * (axis_h - 6) / 3) for i in range(4)], [x for x, _ in times],
            PLOT_W, 1, axis_h, 3, 0.4)
        finish()
        put_text(img, PLOT_X + PLOT_W // 2, y0 + 12, "ZATIAĽ BEZ MERANÍ", STATION, "c")
        return
    if last:  # hranice vhodného rozsahu majú byť na osi vidno
        values += [min(value, SCALE_TOP) for value in goal]
    low, high, step = axis(min(values), max(values), metric)
    digits = max(0, -math.floor(math.log10(step) + 1e-9))

    def to_y(value: float) -> int:
        return round(axis_h - 4 - (value - low) / (high - low) * (axis_h - 7))

    # Výplň pod čiarou sondy (bez sondy pod čiarou stanice)
    colors = [shades(metric.ground)]
    if last:  # pri VPD farba ukazuje, či je vo vhodnom rozsahu
        colors = [(_mix(c, PANEL_BOTTOM, 0.42), _mix(c, INK, 0.6)) for c in STATES]
    state = states(data[-1], goal) if last else {}
    for x, value in data[-1].items():
        start, (body, deep) = to_y(value), colors[state.get(x, 0)]
        for y in range(start, height):
            px[x, y] = deep if dither(x, y, (y - start) / 34) else body
    if last:
        upper, lower = (to_y(min(high, value)) for value in (goal[1], goal[0]))
        for y in (to_y(value) for value in goal if value <= high):  # vyššie sú mimo osi
            for x in range(PLOT_W):
                if x % 4 < 3:
                    px[x, y] = (176, 214, 120)
        for x, (bottom, top_) in band.items():  # rozmedzie teplôt listu
            for y in range(max(0, to_y(top_)), min(axis_h, to_y(bottom)) + 1):
                px[x, y] = _mix(px[x, y], PROBE, 0.24)
    ticks = round((high - low) / step)
    rows = [to_y(low + i * step) for i in range(ticks + 1)]
    net(px, rows, [x for x, _ in times], PLOT_W, 1, height - 9 if last else PLOT_H, 3, 0.4)
    every = labelled(rows, 7)  # pri hustej osi sa čísla rovnomerne vynechajú
    for i, y in enumerate(rows):
        pen.point((PLOT_X + PLOT_W + 1, y0 + y), fill=AXIS)
        if i % every == 0:
            put_text(img, AXIS_RIGHT, y0 + y - 2, num(low + i * step, digits), TICK, "r")
    # Priemer: tlmená žltá, pre sondu redšie bodky
    for i, mean in enumerate(() if last else means):  # pri VPD by sa plietol s hranicami
        if mean is not None:
            for x in range(0, PLOT_W):
                if (x % 4 < 3) if i == 0 else (x % 4 == 1):
                    px[x, to_y(mean.mean)] = AVERAGE
    # Čiary: najprv tmavý tieň, potom farba
    for line, color in reversed(list(zip(data, (STATION, PROBE)))):
        cells = []
        for x, value in line.items():
            y = to_y(value)
            old = to_y(line[x - 1]) if x - 1 in line else y
            cells += [(x, k) for k in range(min(y, old + (y > old)), max(y, old - (y < old)) + 1)]
        for x, y in cells:
            px[x, y + 1] = INK
        for x, y in cells:
            px[x, y] = color
    finish()
    if last:
        words = f"{stage} {span_text(goal)}"
        lines = [{x: to_y(value) for x, value in line.items()} for line in data]
        x, y = free_spot(lines, text_width(words), 5,
                         [(x, y) for y in (2, (upper + lower) // 2 - 2, 9) for x in (3, 42, 80)])
        put_text(img, PLOT_X + x, y0 + y, words, GOAL_COLOR)


# --------------------------------------------------------------------------
# Krajina so žabkou: lúka, púšť a búrka
# --------------------------------------------------------------------------
SCENE_H = H - SCENE_Y


def _sky(img, colors, light: float) -> None:
    px = img.load()
    for y in range(SCENE_H):
        for x in range(W):
            px[x, y] = colors[dither(x, y, light)][dither(x, y, y / 20)]


@functools.lru_cache(maxsize=6)
def _scenery(kind: str, minute: int) -> Image.Image:
    img = Image.new("RGB", (W, SCENE_H))
    {"meadow": _meadow, "desert": _desert, "storm": _storm}[kind](
        img, daylight(minute * 60))
    return img


def _meadow(img, light: float) -> None:
    _sky(img, (NIGHT, DAY), light)
    _ground(img, PAL["d"], PAL["g"], PAL["G"])
    sprite(img, SUN if light >= 0.5 else MOON, 8, 1)
    for art, x in ((FERN, 2), (MUSHROOM, 206), (SEEDLING, 196), (FERN, 226), (FLOWER, 217)):
        sprite(img, art, x, SCENE_H - 3 - len(art))


def _ground(img, hills, grass, tips) -> None:
    draw = ImageDraw.Draw(img)
    for x in range(W):
        hill = SCENE_H - 9 - round(3 * math.sin(x / 19) + 2 * math.sin(x / 7.3))
        draw.line((x, hill, x, SCENE_H), fill=hills)
        top = SCENE_H - 5 - (x * 7 % 5 == 0) - (x * 3 % 7 == 0)
        draw.line((x, top, x, SCENE_H), fill=grass)
        draw.point((x, top), fill=tips)
        if x * 5 % 9 < 4:
            draw.point((x, SCENE_H - 1), fill=hills)


def _desert(img, light: float) -> None:
    _sky(img, DESERT_SKY, light)
    draw = ImageDraw.Draw(img)
    if light >= 0.5:
        draw.ellipse((5, 0, 17, 12), fill=(252, 226, 150))
        draw.ellipse((7, 2, 15, 10), fill=(255, 246, 206))
    for left, right, top in ((128, 158, 6), (162, 176, 9), (206, 236, 7)):  # stolové hory
        for y in range(top, SCENE_H):
            slope = (y - top) // 3
            draw.line((left - slope, y, right + slope, y),
                      fill=(150, 68, 60) if (y - top) % 4 < 3 else (122, 52, 54))
        draw.line((left, top, right, top), fill=(206, 110, 76))
    sand, ridge, shade = (222, 160, 88), (250, 206, 126), (188, 118, 70)
    for x in range(W):
        far = SCENE_H - 8 - round(3 * math.sin(x / 27 + 1) + math.sin(x / 11))
        draw.line((x, far, x, SCENE_H), fill=shade)
        draw.point((x, far), fill=sand)
        near = SCENE_H - 5 - round(1.6 * math.sin(x / 17 + 3))
        draw.line((x, near, x, SCENE_H), fill=sand)
        draw.point((x, near), fill=ridge)
        if (x + round(2 * math.sin(x / 9))) % 6 < 3:
            draw.point((x, SCENE_H - 2), fill=shade)
    if light < 1:  # v noci púšť vychladne do modra
        img.paste(Image.blend(img, Image.new("RGB", img.size, (34, 26, 84)),
                              0.5 * (1 - light)))
        if light < 0.5:
            sprite(img, MOON, 8, 1)
    for art, x in ((CACTUS_SMALL, 3), (CACTUS, 214), (SKULL, 198), (CACTUS_SMALL, 229)):
        sprite(img, art, x, SCENE_H - 3 - len(art))


def _storm(img, light: float) -> None:
    _sky(img, STORM_SKY, light)
    _ground(img, (24, 52, 52), (36, 88, 66), (64, 126, 84))
    draw = ImageDraw.Draw(img)
    for x in range(W):  # ťažké mraky
        base = 5 + round(2 * abs(math.sin(x / 13)) + 2 * abs(math.sin(x / 6 + 2)))
        draw.line((x, 0, x, base), fill=(40, 46, 62))
        draw.point((x, base), fill=(24, 28, 42))
        top = round(2 * abs(math.sin(x / 9 + 1)))
        draw.line((x, 0, x, top), fill=(82, 92, 110))
    for left, right in ((96, 116), (150, 162), (186, 210)):  # kaluže
        draw.line((left, SCENE_H - 3, right, SCENE_H - 3), fill=(120, 160, 186))
        draw.line((left + 2, SCENE_H - 2, right - 2, SCENE_H - 2), fill=(70, 108, 142))
    for art, x in ((FERN, 2), (MUSHROOM, 217), (FERN, 226)):
        sprite(img, art, x, SCENE_H - 3 - len(art))


@functools.lru_cache(maxsize=8)
def _front(level: int) -> Image.Image:
    """Maska prelínania 0 až 64: nové počasie sa rozplýva sprava doľava."""
    mask = Image.new("1", (W, SCENE_H))
    px = mask.load()
    for y in range(SCENE_H):
        for x in range(W):
            fine = (BAYER[y & 3][x & 3] * 4 + BAYER[y >> 2 & 3][x >> 2 & 3] / 4) / 64
            px[x, y] = 255 * (level / 64 * 1.8 - 0.8 * (1 - x / W) > fine)
    return mask


class Dashboard(obraz.Dashboard):
    """Stav, počasie a výpis do konzoly sú spoločné, kreslenie je vlastné."""
    CONSOLE_STEP = 1
    WIDTH = PLOT_W

    # -- nemenné pozadie, prekresľuje sa najviac raz za minútu --
    def _background(self, samples, now: float, both: bool) -> Image.Image:
        key = (len(samples), samples[0].t if samples else 0,
               samples[-1].t if samples else 0, int(now // 60), both)
        if key == self._key:
            return self._base.copy()
        window = pick_window(samples, now, self.hours)
        img = Image.new("RGB", (W, H), INK)
        draw = ImageDraw.Draw(img)
        # Drevená lišta hore
        draw.rectangle((0, 0, W, HEAD - 1), fill=PAL["n"])
        for y, color in ((0, PAL["m"]), (1, PAL["N"]), (HEAD - 2, INK)):
            draw.line((0, y, W, y), fill=color)
        for x in range(3, W, 17):
            draw.line((x, 3 + x % 5, x + 5 + x % 4, 3 + x % 5), fill=(80, 46, 32))
        self.window, self.stats, self.series = window, [], []
        for i, metric in enumerate(METRICS):
            top = HEAD + i * ROW_H
            end = BOTTOM if i == 2 else top + ROW_H - 1
            _panel(img, 0, top, LEFT_W, end)
            sprite(img, metric.icon, 5, top + 2)
            put_text(img, 17, top + 4, metric.title, DIM)
            _panel(img, LEFT_W + 1, top, W - 1, end)
            which = ("main", "external") if both else ("main",)
            data = [columns(samples, w, metric, now, window, PLOT_W) for w in which]
            self.series.append(data)
            self.stats.append([stats(samples, w, metric, now, window) for w in which])
            _chart(img, top, metric, data, self.stats[-1], now, window, self.stage,
                   self.vpd_range,
                   leaf_band(data[-1], self.series[0][-1], self.leaf) if i == 2 else {})
        _panel(img, *POND)
        draw.line((5, CLOCK_Y - 3, LEFT_W - 5, CLOCK_Y - 3), fill=INK)
        draw.line((5, CLOCK_Y - 2, LEFT_W - 5, CLOCK_Y - 2), fill=(48, 84, 76))
        self._key, self._base = key, img
        return img.copy()

    # -- to, čo sa mení --
    @staticmethod
    def _clock(img, now: float, synced: bool | None, beat: int) -> None:
        """Hodiny a dátum pod hodnotami. Bez NTP sú oranžové, čas nemusí sedieť."""
        c, y = time.localtime(now), CLOCK_Y
        color = ALERT if synced is False else STATION
        x = put_big(img, 4, y, f"{c.tm_hour:02d}", color)
        if beat // 4 % 2 == 0:  # dvojbodka bliká po sekunde
            put_big(img, x, y, ":", color)
        put_big(img, x + 3, y, f"{c.tm_min:02d}", color)
        text = time.strftime("%d.%m.%y", c)
        if synced is False and beat // 16 % 2:  # strieda sa s dátumom po 4 sekundách
            text = "BEZ NTP"
        put_text(img, CLOCK_DATE_X, y + 2, text, ALERT if synced is False else DIM)

    def render(self, reading, age: float, stale_after: float, samples, now: float,
               ble_error: bool = False, demo: bool = False, beat: int = 0,
               synced: bool | None = None) -> Image.Image:
        both = (reading is not None and reading.external is not None) or any(
            s.external is not None for s in samples)
        img = self._background(samples, now, both)
        stale = reading is None or age > stale_after

        minutes = f"{int(age // 60)} MIN" if age < 3600 else f"{int(age // 3600)} H"
        if demo:
            status, color = "SKÚŠOBNÉ ÚDAJE", ALERT
        elif ble_error:
            status, color = "BLUETOOTH NEJDE", ALERT
        elif reading is None:
            status, color = "HĽADÁM STANICU", PAL["y"]
        elif stale:
            status, color = f"BEZ SIGNÁLU {minutes}", ALERT
        else:
            status, color = "NAŽIVO" if age < 60 else f"PRED {minutes}", PAL["l"]
        put_text(img, 4, 4, status, color)
        draw = ImageDraw.Draw(img)
        x = LEGEND_X - 6
        for name, c in [("STANICA", STATION), ("SONDA", PROBE)][:2 if both else 1]:
            draw.rectangle((x, 5, x + 4, 7), fill=c, outline=INK)
            x = put_text(img, x + 7, 4, name, c) + 4
        draw.line((x, 6, x + 2, 6), fill=AVERAGE)
        draw.line((x + 4, 6, x + 6, 6), fill=AVERAGE)
        put_text(img, x + 9, 4, "PRIEMER", AVERAGE)
        if not stale and not ble_error and reading.battery_pct is not None:
            full = math.ceil(reading.battery_pct / 100 * 3)
            for i in range(3):
                if i < full or (reading.battery_pct <= 10 and beat // 2 % 2):
                    sprite(img, HEART, W - 26 + i * 8, 2)
                else:
                    sprite(img, HEART_EMPTY, W - 26 + i * 8, 2)

        rows = [(STATION, None if stale else reading.main)]
        if both:
            rows.append((PROBE, None if stale else reading.external))
        for i, metric in enumerate(METRICS):
            for j, (c, probe) in enumerate(rows):
                y = HEAD + i * ROW_H + (11 + 11 * j if both else 16)
                value = "--" if probe is None else num(metric.get(probe), metric.digits)
                put_big(img, 5, y, value, c)
                # Graf dostáva vzorku raz za minútu, rekord však platí hneď.
                extremes = self._extremes(i, j, probe)
                tiny = HEAD + i * ROW_H + (10 + 12 * j if both else 15)
                for mark, pick, dy, mark_color in (("^", max, 0, PAL["R"]),
                                                   ("_", min, 6, PAL["B"])):
                    text = num(pick(extremes), metric.digits) if extremes else "--"
                    put_text(img, LEFT_W - 27, tiny + dy, mark, mark_color)
                    put_text(img, LEFT_W - 3, tiny + dy, text, c, "r")
        self._clock(img, now, synced, beat)
        self._pond(img, None if stale else reading, ble_error, now, beat)
        return img.resize(SIZE, Image.NEAREST)

    def _pond(self, img, reading, ble_error: bool, now: float, beat: int) -> None:
        """Krajina so žabkou zarezaná do vlastného rámu."""
        full = Image.new("RGB", (W, H))
        Dashboard._scene(self, full, reading, ble_error, now, beat)
        img.paste(full.crop((3, SCENE_Y, 237, H)), (3, 137))

    def _scene(self, img, reading, ble_error: bool, now: float, beat: int) -> None:
        """Beat je štvrťsekunda. Kreslí sa do pásu, ktorý sa nakoniec vloží dole."""
        climate, minute = self._drift(reading, beat), int(now // 60)
        light, power, slow = daylight(now), abs(climate), beat // 2
        level = round(power * 64)
        kind = "storm" if climate < 0 else "desert"
        scene = _scenery("meadow", minute).copy()
        mask = _front(level).load() if level else None
        if level < 64:
            px = scene.load()
            if light < 0.5:
                for i in range(14):
                    if (i + slow // 2) % 5:
                        px[20 + i * 53 % (W - 20), 1 + i * 5 % 7] = PAL["Y"]
                for i in range(3):  # svetlušky
                    if reading is not None and (slow + i) % 4:
                        px[int(150 + 60 * math.sin(slow / 9 + i * 2.1)),
                           int(9 + 5 * math.sin(slow / 5 + i))] = PAL["y"]
            else:
                sprite(scene, CLOUD, 20 + slow // 4 % (W - 32), 1)
        if level:
            other = _scenery(kind, minute)
            if kind == "desert":
                other = self._heat(other, slow)
            elif power > 0.6 and beat % 41 == 0:  # najviac jeden slabý záblesk za 10 s
                other = Image.blend(other, Image.new("RGB", other.size, (214, 222, 250)), 0.35)
                x = 120 + beat * 7 % 100
                ImageDraw.Draw(other).line(
                    [(x, 6), (x - 3, 10), (x + 1, 11), (x - 3, 17)], fill=(255, 250, 200))
            scene.paste(other, (0, 0), _front(level))
        img.paste(scene, (0, SCENE_Y))
        draw = ImageDraw.Draw(img)

        def here(x: int, y: int) -> bool:
            return 0 <= x < W and 0 <= y < SCENE_H and mask is not None and bool(mask[x, y])

        if kind == "desert" and level:
            for i in range(round(16 * power)):  # piesok vo vetre
                x, y = (i * 47 - beat * (2 + i % 3)) % W, 7 + i * 5 % 11
                if here(x, y):
                    draw.line((x, SCENE_Y + y, x + 2, SCENE_Y + y), fill=(255, 224, 160))
            if power > 0.7:
                x = W + 10 - beat * 2 % (W + 200)
                hop = abs(math.sin(beat / 3)) * 4
                sprite(img, TUMBLEWEED[beat // 2 % 2], x, round(H - 10 - hop))

        state, words = self.mood(reading, ble_error)
        step, spot = slow % 48, slow // 48 % 8
        path = (22, 34, 46, 58, 70, 58, 46, 34)
        frog, x, y = FROG, path[spot] if state == "fine" else 38, H - 17
        if state == "sleep":
            frog = FROG_BLINK
            for i in range(1 + slow // 2 % 3):
                put_text(img, x + 19 + i * 5, y + 2 - i * 3, "Z", PAL["c"])
        elif step in (10, 30):
            frog = FROG_BLINK
        elif state == "fine" and step >= 46:
            frog, x, y = FROG_JUMP, (x + path[(spot + 1) % 8]) // 2, y - 4
        if state == "wet":
            y += 2  # pod listom sa prikrčí
        sprite(img, frog, x, y)
        if state == "dry":
            sprite(img, GLASSES, x, y + 2)
            sprite(img, SWEAT, x + 18, y + 1 + slow % 3)
        if state == "wet":
            sprite(img, UMBRELLA, x, y - 6)
        if kind == "storm" and level:  # dážď padá aj pred žabkou, dáždnik ju chráni
            for i in range(round(60 * power)):
                rx, ry = (i * 37 - beat * 3) % W, (i * 23 + beat * (6 + i % 2)) % (SCENE_H + 4) - 2
                dry_spot = state == "wet" and x - 1 <= rx <= x + 18 and ry > 1
                if here(rx, max(0, min(SCENE_H - 3, ry))) and not dry_spot:
                    if ry > SCENE_H - 5:  # špliechanec
                        draw.point([(rx - 1, H - 4), (rx + 1, H - 4)], fill=(190, 214, 232))
                    else:
                        draw.line((rx, SCENE_Y + max(0, ry), rx - 1, SCENE_Y + ry + 2),
                                  fill=(150, 184, 214))

        # Bublina, občas zmizne, aby bolo vidno krajinu
        if slow % 40 >= 27:
            return
        width = text_width(words)
        bx, by = x + (38 if state == "sleep" else 26), SCENE_Y + 3
        draw.rectangle((bx, by + 1, bx + width + 7, by + 10), fill=STATION)
        draw.rectangle((bx + 1, by, bx + width + 6, by + 11), fill=STATION)
        draw.line((bx + 1, by + 12, bx + width + 7, by + 12), fill=INK)
        for i in range(4):
            draw.line((bx - 4 + i, by + 7, bx - 4 + i, by + 7 + i // 2), fill=STATION)
        put_text(img, bx + 4, by + 4, words, INK, shadow=None)

    @staticmethod
    def _heat(scene: Image.Image, slow: int) -> Image.Image:
        """Horúci vzduch: riadky nad obzorom sa jemne vlnia."""
        result = scene.copy()
        for y in range(6, 14):
            shift = round(math.sin(slow / 2 + y * 1.3))
            if shift:
                result.paste(scene.crop((0, y, W, y + 1)), (shift, y))
        return result
