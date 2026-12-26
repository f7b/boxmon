"""Obrazovka boxmonu v plnom rozlíšení displeja, 480x320.

Písmo je v pismo.py, obrázky a krajina v kulisy.py. Všetko sa kreslí tu v kóde,
nepoužívajú sa žiadne cudzie súbory. Drevený rám sa nakreslí raz, grafy raz za
minútu, medzi tým sa mení iba to, čo sa hýbe.
"""
from __future__ import annotations

import functools
import math
import random
import time
from dataclasses import dataclass
from typing import NamedTuple

from PIL import Image, ImageDraw

import kulisy as art
from kulisy import dither, mix
from pismo import put_big, put_text, text_width

W, H = SIZE = (480, 320)

# --------------------------------------------------------------------------
# Farby
# --------------------------------------------------------------------------
INK, CREAM = (30, 26, 30), (255, 246, 222)
STATION, STATION_LOW = (255, 236, 206), (222, 176, 130)
PROBE, PROBE_LOW = (156, 222, 220), (84, 168, 184)
AVERAGE, ALERT, DIM = (208, 184, 112), (255, 150, 118), (158, 176, 156)
GOOD, WAIT = (190, 218, 142), (246, 214, 120)
LABEL, LINE_SHADOW = (172, 190, 168), (18, 30, 34)
PANEL = ((38, 70, 68), (28, 50, 54), (22, 38, 44))
GRAPH_NIGHT = ((30, 40, 72), (22, 30, 56), (18, 24, 44))
AXIS = (134, 154, 138)

# --------------------------------------------------------------------------
# Výpočty pre grafy
# --------------------------------------------------------------------------
MAX_GAP = 720  # dlhšia medzera v sekundách preruší čiaru
WINDOWS = {1: 900, 2: 1800, 3: 3600, 6: 7200, 12: 10800, 24: 21600, 48: 43200,
           72: 86400, 168: 86400}  # rozsah v hodinách -> krok popisov v sekundách


@dataclass(frozen=True)
class Metric:
    title: str
    digits: int
    get: object
    min_span: float   # menší rozsah osi by zo šumu robil veľké výkyvy
    floor: float
    ceil: float
    icon: str
    ground: tuple     # prechod výplne pod čiarou zhora nadol
    hue: tuple = ()   # tmavý odtieň, do ktorého sa výplň stmaví


METRICS = (
    Metric("TEPLOTA °C", 1, lambda p: p.temp_c, 2, -math.inf, math.inf, "temperature",
           ((250, 186, 130), (228, 120, 92), (190, 82, 80)), (92, 44, 40)),
    Metric("VLHKOSŤ %", 0, lambda p: p.humidity, 8, 0, 100, "humidity",
           ((156, 222, 232), (84, 158, 206), (52, 106, 166)), (20, 54, 88)),
    Metric("VPD kPa", 2, lambda p: p.vpd_kpa, 0.2, 0, math.inf, "vpd",
           ((190, 222, 140), (110, 170, 100), (66, 116, 84)), (30, 66, 42)),
)


def num(value: float, digits: int) -> str:
    text = f"{value:.{digits}f}"
    return (text.lstrip("-") if float(text) == 0 else text).replace(".", ",")


def axis(low: float, high: float, metric: Metric) -> tuple[float, float, float]:
    """Vráti spodok, vrch a krok osi s okrúhlymi číslami."""
    if high - low < metric.min_span:
        middle = (low + high) / 2
        low, high = middle - metric.min_span / 2, middle + metric.min_span / 2
        if high > metric.ceil:
            low, high = metric.ceil - metric.min_span, metric.ceil
        if low < metric.floor:
            low, high = metric.floor, metric.floor + metric.min_span
    rough = (high - low) / 3
    unit = 10 ** math.floor(math.log10(rough))
    step = next(m * unit for m in (1, 2, 5, 10) if m * unit >= rough * 0.999)
    bottom = math.floor(low / step + 1e-6) * step
    top = math.ceil(high / step - 1e-6) * step
    return max(bottom, metric.floor), min(top, metric.ceil), step


def pick_window(samples, now: float, limit: int) -> int:
    """Kým je meraní málo, graf ukazuje kratší úsek, aby nebol prázdny."""
    span = (now - samples[0].t) / 3600 if samples else 0
    return next((w for w in WINDOWS if span <= w <= limit), limit)


class Stats(NamedTuple):
    low: float
    high: float
    mean: float


def stats(samples, which: str, metric: Metric, now: float, window: int) -> Stats | None:
    """Minimum, maximum a priemer za úsek, ktorý ukazuje graf."""
    values = [metric.get(getattr(s, which)) for s in samples
              if getattr(s, which) is not None and 0 <= now - s.t <= window * 3600]
    if not values:
        return None
    return Stats(min(values), max(values), sum(values) / len(values))


def columns(samples, which: str, metric: Metric, now: float, window: int,
            width: int | None = None) -> dict[int, float]:
    """Priemer pre každý stĺpec grafu. Krátke medzery sa vyplnia, dlhé ostanú."""
    width = width or PLOT_W
    per_px = window * 3600 / (width - 1)
    bins: dict[int, list[float]] = {}
    for s in samples:
        probe = getattr(s, which)
        x = width - 1 - (now - s.t) / per_px
        if probe is not None and -0.5 <= x <= width - 0.5:
            bins.setdefault(min(width - 1, max(0, round(x))), []).append(metric.get(probe))
    result = {x: sum(v) / len(v) for x, v in bins.items()}
    known = sorted(result)
    for a, b in zip(known, known[1:]):
        if 1 < b - a <= max(2, math.ceil(MAX_GAP / per_px)):
            for x in range(a + 1, b):
                result[x] = result[a] + (result[b] - result[a]) * (x - a) / (b - a)
    return result


# --------------------------------------------------------------------------
# Skladanie obrazovky
# --------------------------------------------------------------------------
HEAD, ROW_H, PANEL_H = 22, 71, 69
BOTTOM = 269                         # koniec posledných panelov, v nich je aj čas
LEFT, LEFT_W = 3, 136                # ľavý panel s hodnotami
VALUE_X, SMALL_RIGHT = 11, 131       # veľká hodnota a pravý okraj min/max
PLOT_X, PLOT_W, PLOT_H = 144, 290, 62
PLOT_TALL = PLOT_H + BOTTOM - HEAD - 2 * ROW_H - PANEL_H  # posledný graf aj s časom
AXIS_RIGHT, LEGEND_X = W - 13, 177
DIVIDER_Y, CLOCK_Y, SCENE_Y = 238, 243, 281
CLOCK_DATE_X = 70
POND = (3, 271, 476, 318)            # rám so žabkou, vnútri je presne výška krajiny
GRID = (226, 232, 214)
GOAL_COLOR = (222, 246, 176)         # názov zvolenej fázy a jej hranice
TICK = (196, 208, 190)               # hodnoty a časy na osiach


# Zóny VPD v kPa a ich farby. Predkvet a kvet sa so susednými prekrývajú, preto tu nie sú.
ZONES = (("PRIVLHKO", 0.0, 0.4, (74, 112, 196)), ("PLANTA", 0.4, 0.8, (70, 168, 176)),
         ("RAST", 0.8, 1.2, (112, 184, 92)), ("ZRETIE", 1.2, 1.6, (232, 176, 84)),
         ("PRISUCHO", 1.6, 9.9, (214, 92, 76)))
SCALE_TOP = 2.0                      # vyššie VPD už stupnica ani os nemusia ukázať
STATES = ((74, 112, 196), (110, 176, 98), (222, 116, 76))  # privlhko, akurát, prisucho


def saturation(t: float) -> float:
    """Tlak nasýtenej vodnej pary v kPa pri teplote t v °C."""
    return 0.6108 * math.exp(17.27 * t / (t + 237.3))


def vpd_at(temp: float, humidity: float, drop: float) -> float:
    """VPD listu, ktorý je o drop °C chladnejší než vzduch."""
    return max(0.0, saturation(temp - drop) - saturation(temp) * humidity / 100)


def leaf_band(line, temps, leaf) -> dict[int, tuple[float, float]]:
    """Kam až siaha VPD v rozmedzí teplôt listu; line je počítaná z jeho stredu."""
    low, high = leaf
    if low == high:
        return {}
    middle, band = (low + high) / 2, {}
    for x, value in line.items():
        if x in temps:
            base = saturation(temps[x] - middle)
            band[x] = tuple(max(0.0, value + saturation(temps[x] - drop) - base)
                            for drop in (high, low))
    return band


def states(line: dict[int, float], goal) -> dict[int, int]:
    """Stav VPD v každom stĺpci: 0 pod rozsahom, 1 v ňom, 2 nad ním.

    Zmení sa až kúsok za hranicou, inak by farba okolo nej blikala.
    """
    result, now = {}, None
    for x in sorted(line):
        value = line[x]
        new = (value >= goal[0]) + (value > goal[1])
        if now is None or min(abs(value - edge) for edge in goal) > 0.025:
            now = new
        result[x] = now
    return result


def free_spot(lines, width: int, height: int, places) -> tuple[int, int]:
    """Miesto pre názov fázy, kde ho krivky pretínajú najmenej."""
    def crossings(place) -> int:
        left, top = place
        return sum(top - 3 <= y <= top + height + 1 and left - 4 <= x <= left + width + 4
                   for line in lines for x, y in line.items())
    return min(places, key=crossings)


def span_text(goal) -> str:
    return "-".join(num(value, 1) for value in goal)


def daylight(t: float) -> float:
    """0 v noci, 1 cez deň, medzi 6 až 8 a 18 až 20 hodinou plynulý prechod."""
    c = time.localtime(t)
    hour = c.tm_hour + c.tm_min / 60
    return max(0.0, min(1.0, (hour - 6) / 2, (20 - hour) / 2))


def arrow_x(text: str) -> int:
    """Šípka min/max stojí v stĺpci, dlhému číslu ustúpi doľava."""
    return min(86, SMALL_RIGHT - text_width(text) - 11)


def _panel(img, x0: int, y0: int, x1: int, y1: int) -> None:
    """Drevený rám s vyrezaným oknom."""
    pen = art.Pen(img)
    for i, color in enumerate(((46, 30, 30), (158, 112, 78), (122, 82, 60), (36, 30, 34))):
        pen.box(x0 + i, y0 + i, x1 - i, y1 - i, 6 - i, color)
    mask = Image.new("L", img.size)
    art.Pen(mask).box(x0 + 4, y0 + 4, x1 - 4, y1 - 4, 3, 255)
    fill = Image.new("RGB", img.size)
    fill.paste(art.gradient(W, y1 - y0 - 7, PANEL), (0, y0 + 4))
    img.paste(fill, (0, 0), mask)


@functools.lru_cache(maxsize=1)
def _frame() -> Image.Image:
    """Drevo, rámy, ikony a nadpisy, teda to, čo sa nikdy nemení."""
    img = Image.new("RGB", SIZE, (74, 50, 42))
    draw, rng = ImageDraw.Draw(img), random.Random(4)
    for y in range(0, H, 13):
        draw.line((0, y, W, y), fill=(58, 38, 34))
        draw.line((0, y + 1, W, y + 1), fill=(96, 66, 52))
        for _ in range(9):
            x, grain = rng.randrange(W), y + rng.randint(4, 10)
            draw.line((x, grain, x + rng.randint(8, 30), grain), fill=(66, 44, 38))
    for i, metric in enumerate(METRICS):
        top = HEAD + i * ROW_H
        end = BOTTOM if i == 2 else top + PANEL_H
        _panel(img, LEFT, top, LEFT_W, end)
        _panel(img, LEFT_W + 4, top, W - 4, end)
        art.put(img, art.icon(metric.icon), VALUE_X - 1, top + 2)
        put_text(img, VALUE_X + 20, top + 7, metric.title, LABEL)
    # Hodiny sú v tom istom paneli ako VPD, delí ich zapustená lišta
    draw.line((LEFT + 7, DIVIDER_Y, LEFT_W - 7, DIVIDER_Y), fill=(18, 30, 34))
    draw.line((LEFT + 7, DIVIDER_Y + 1, LEFT_W - 7, DIVIDER_Y + 1), fill=(62, 92, 88))
    _panel(img, *POND)
    return img


@functools.lru_cache(maxsize=16)
def shades(colors, hue) -> tuple:
    """Farby výplne pod krivkou stmavené tak, aby čísla a sieť ostali čitateľné."""
    return tuple(mix(mix(c, hue, 0.35), PANEL[1], 0.5) for c in colors)


def labelled(rows, room: int) -> int:
    """Koľká každá hodnota osi dostane číslo, aby medzi číslami bolo aspoň room bodov."""
    gap = min((abs(a - b) for a, b in zip(rows, rows[1:])), default=room)
    return max(1, math.ceil(room / max(1, gap)))


def net(px, rows, columns_, width: int, top: int, bottom: int, step: int = 4,
        glow: float = 0.44) -> None:
    """Bodkovaná sieť: vodorovne hodnoty na osi, zvisle časy."""
    for y in rows:
        for x in range(0, width, step):
            px[x, y] = mix(px[x, y], GRID, glow)
    for x in columns_:
        for y in range(top, bottom, step):
            px[x, y] = mix(px[x, y], GRID, glow)


@functools.lru_cache(maxsize=17)
def _light_mask(level: int) -> Image.Image:
    tile = Image.new("1", (8, 8))
    tile.putdata([255 * dither(x, y, level / 16) for y in range(8) for x in range(8)])
    mask = Image.new("1", (PLOT_W, PLOT_TALL))
    for y in range(0, PLOT_TALL, 8):
        for x in range(0, PLOT_W, 8):
            mask.paste(tile, (x, y))
    return mask


@functools.lru_cache(maxsize=3)
def _state_fill(state: int) -> Image.Image:
    """Výplň grafu VPD podľa toho, či je hodnota vo vhodnom rozsahu."""
    colors = [mix(mix(STATES[state], PANEL[1], k), (20, 24, 30), 0.12) for k in (0.3, 0.42, 0.54)]
    return art.gradient(PLOT_W, PLOT_TALL, colors)


@functools.lru_cache(maxsize=2)
def _backdrop(day: bool) -> Image.Image:
    return art.gradient(PLOT_W, PLOT_TALL, PANEL if day else GRAPH_NIGHT)


def _chart(img, top: int, metric: Metric, data, means, now: float, window: int,
           stage: str, goal, band) -> None:
    left, y0, per_px = PLOT_X, top + 4, window * 3600 / (PLOT_W - 1)
    last = metric is METRICS[-1]
    height = PLOT_TALL if last else PLOT_H
    axis_h = PLOT_TALL - 14 if last else PLOT_H  # pod osou VPD je ešte riadok s časmi
    plot = _backdrop(True).crop((0, 0, PLOT_W, height))
    # Podklad: v noci tmavomodrý, cez deň zelenkastý, podľa času stĺpca
    night, start = _backdrop(False), 0
    levels = [round(16 * daylight(now - (PLOT_W - 1 - x) * per_px)) for x in range(PLOT_W)]
    for x in range(1, PLOT_W + 1):
        if x == PLOT_W or levels[x] != levels[start]:
            box = (start, 0, x, height)
            part = night.crop(box)
            part.paste(plot.crop(box), (0, 0), _light_mask(levels[start]).crop(box))
            plot.paste(part, box)
            start = x
    draw, pen = ImageDraw.Draw(plot), ImageDraw.Draw(img)
    times = [(x, label) for x, label in time_marks(now, window, PLOT_W) if 3 < x < PLOT_W - 2]
    values = [v for line in data for v in line.values()]
    pen.rectangle((left + PLOT_W, y0 + 2, left + PLOT_W + 1, y0 + axis_h - 2), fill=AXIS)
    if not values:
        net(plot.load(), [round(6 + i * (axis_h - 13) / 3) for i in range(4)],
            [x for x, _ in times], PLOT_W, 3, axis_h - 2)
        img.paste(plot, (left, y0))
        put_text(img, left + PLOT_W // 2, y0 + 26, "ZATIAĽ BEZ MERANÍ", STATION, "c")
        if last:
            _time_labels(img, times, y0 + height - 14)
        return
    if last:  # hranice vhodného rozsahu majú byť na osi vidno
        values += [min(value, SCALE_TOP) for value in goal]
    low, high, step = axis(min(values), max(values), metric)
    digits = max(0, -math.floor(math.log10(step) + 1e-9))

    def to_y(value: float) -> int:
        return round(axis_h - 7 - (value - low) / (high - low) * (axis_h - 13))

    # Výplň pod čiarou sondy (bez sondy pod čiarou stanice)
    fill = art.gradient(PLOT_W, height, shades(metric.ground, metric.hue))
    state = states(data[-1], goal) if last else {}
    for x, value in data[-1].items():
        y, source = to_y(value), _state_fill(state[x]) if last else fill
        plot.paste(source.crop((x, 0, x + 1, height - y)), (x, y))
    if last:
        upper, lower = (to_y(min(high, value)) for value in (goal[1], goal[0]))
        area = plot.crop((0, upper, PLOT_W, lower))
        tint = Image.new("RGB", area.size, (190, 230, 140))
        plot.paste(Image.blend(area, tint, 0.13), (0, upper))
        for y in (to_y(value) for value in goal if value <= high):  # vyššie sú mimo osi
            for x in range(0, PLOT_W, 8):
                draw.line((x, y, x + 5, y), fill=(172, 206, 128))
        # Svetlejší pás okolo sondy: list môže mať hociktorú teplotu z rozmedzia
        for x, (bottom, top_) in band.items():
            box = (x, max(0, to_y(top_)), x + 1, min(axis_h, to_y(bottom)) + 1)
            strip = plot.crop(box)
            plot.paste(Image.blend(strip, Image.new("RGB", strip.size, PROBE), 0.24), box)
    ticks = round((high - low) / step)
    rows = [to_y(low + i * step) for i in range(ticks + 1)]
    net(plot.load(), rows, [x for x, _ in times],
        PLOT_W, 3, height - 16 if last else PLOT_H - 2)
    every = labelled(rows, 12)  # pri hustej osi sa čísla rovnomerne vynechajú
    for i, y in enumerate(rows):
        pen.line((left + PLOT_W + 2, y0 + y, left + PLOT_W + 4, y0 + y), fill=AXIS)
        if i % every == 0:
            put_text(img, AXIS_RIGHT, y0 + y - 4, num(low + i * step, digits), TICK, "r")
    # Priemer: tlmená žltá, pre sondu redšie bodky
    for i, mean in enumerate(() if last else means):  # pri VPD by sa plietol s hranicami
        if mean is not None:
            y, (dash, gap) = to_y(mean.mean), ((5, 8) if i == 0 else (2, 6))
            for x in range(0, PLOT_W, gap):
                draw.line((x, y, x + dash - 1, y), fill=AVERAGE)
    # Čiary hrubé dva body, pod nimi tmavý tieň
    for line, color in reversed(list(zip(data, (STATION, PROBE)))):
        cells = []
        for x, value in line.items():
            y = to_y(value)
            old = to_y(line[x - 1]) if x - 1 in line else y
            cells.append((x, min(y, old + (y > old)), max(y, old - (y < old))))
        for drop, shade in ((2, LINE_SHADOW), (1, color), (0, color)):
            for x, a, b in cells:
                draw.line((x, a + drop, x, b + drop), fill=shade)
    img.paste(plot, (left, y0))
    if last:
        _time_labels(img, times, y0 + height - 14)
        words = f"{stage} {span_text(goal)}"
        lines = [{x: to_y(value) for x, value in line.items()} for line in data]
        x, y = free_spot(lines, text_width(words), 9,
                         [(x, y) for y in (4, (upper + lower) // 2 - 4, 18) for x in (6, 85, 160)])
        put_text(img, left + x, y0 + y, words, GOAL_COLOR)


def _time_labels(img, times, y: int) -> None:
    for x, label in place_labels(times, text_width, 2, PLOT_W - 4, 6):
        put_text(img, PLOT_X + x, y, label, TICK, "c")


@functools.lru_cache(maxsize=12)
def _bubble(words: str) -> Image.Image:
    width = text_width(words) + 20
    img = Image.new("RGBA", (width + 12, 25))
    pen, edge = art.Pen(img), (94, 70, 60)
    pen.box(9, 0, width + 11, 22, 7, edge)
    pen.shape([(11, 9), (1, 16), (11, 17)], edge)
    pen.box(10, 1, width + 10, 21, 6, CREAM)
    pen.shape([(12, 10.5), (4, 15), (12, 15.6)], CREAM)
    put_text(img, 20, 6, words, (70, 54, 54), shadow=None)
    return img


@functools.lru_cache(maxsize=1)
def _window() -> Image.Image:
    mask = Image.new("L", (466, art.SCENE_H))
    art.Pen(mask).box(0, 0, 465, art.SCENE_H, 3, 255)
    return mask


def _times(now: float, window: int):
    """Časy popisov na osi od najnovšieho, zarovnané na polnoc."""
    step, span = WINDOWS[window], window * 3600
    c = time.localtime(now)
    midnight = time.mktime((c.tm_year, c.tm_mon, c.tm_mday, 0, 0, 0, 0, 0, -1))
    t = midnight + math.floor((now - midnight) / step) * step
    while t >= now - span:
        yield t
        t -= step


def time_marks(now: float, window: int, width: int):
    """Stĺpce a popisy časov na osi, od najnovšieho."""
    for t in _times(now, window):
        c = time.localtime(t)
        yield (round((width - 1) * (1 - (now - t) / (window * 3600))),
               f"{c.tm_mday}.{c.tm_mon}." if WINDOWS[window] >= 86400
               else f"{c.tm_hour}:{c.tm_min:02d}")


def place_labels(times, measure, left: int, right: int, gap: int):
    """Popisy, ktoré sa zmestia medzi left a right a navzájom sa neprekryjú."""
    limit = right
    for x, label in times:
        half = measure(label) // 2 + 1
        x = min(x, right - half)
        if x + half <= limit and x - half >= left:
            yield x, label
            limit = x - half - gap


class Dashboard:
    """Hodnoty vľavo, ku každej v tom istom riadku jej graf vpravo."""
    CONSOLE_STEP = 2  # do konzoly stačí každý druhý stĺpec grafu
    WIDTH = PLOT_W

    def __init__(self, hours: int, vpd_range: tuple[float, float] = (0.4, 1.6),
                 stage: str = "VLASTNÁ", leaf: tuple[float, float] = (0.0, 0.0)):
        self.hours, self.vpd_range = hours, vpd_range
        self.stage, self.leaf, self.leaf_drop = stage, leaf, sum(leaf) / 2
        self._key = None
        self._base: Image.Image | None = None
        self.window = 1
        self.stats: list[list[Stats | None]] = []
        self.series: list[list[dict[int, float]]] = []
        self.climate: float | None = None  # -1 búrka, 0 lúka, 1 púšť
        self._target = 0.0
        self._beat = 0

    @property
    def lively(self) -> bool:
        """Pri zmene počasia, daždi a piesku treba kresliť častejšie."""
        return bool(self.climate) or self._target != 0

    # -- grafy, prekresľujú sa najviac raz za minútu --
    def _background(self, samples, now: float, both: bool) -> Image.Image:
        key = (len(samples), samples[0].t if samples else 0,
               samples[-1].t if samples else 0, int(now // 60), both)
        if key == self._key:
            return self._base.copy()
        window = pick_window(samples, now, self.hours)
        img = _frame().copy()
        self.window, self.stats, self.series = window, [], []
        for i, metric in enumerate(METRICS):
            which = ("main", "external") if both else ("main",)
            data = [columns(samples, w, metric, now, window) for w in which]
            self.series.append(data)
            self.stats.append([stats(samples, w, metric, now, window) for w in which])
            _chart(img, HEAD + i * ROW_H, metric, data, self.stats[-1], now, window,
                   self.stage, self.vpd_range,
                   leaf_band(data[-1], self.series[0][-1], self.leaf) if i == 2 else {})
        self._legend(img, both)
        self._key, self._base = key, img
        return img.copy()

    @staticmethod
    def _legend(img, both: bool) -> None:
        draw, x = ImageDraw.Draw(img), LEGEND_X
        for name, color in [("STANICA", STATION), ("SONDA", PROBE)][:2 if both else 1]:
            draw.rectangle((x, 10, x + 9, 11), fill=color)
            x = put_text(img, x + 13, 6, name, color) + 8
        for dash in (0, 7):
            draw.rectangle((x + dash, 10, x + dash + 4, 11), fill=AVERAGE)
        put_text(img, x + 15, 6, "PRIEMER", AVERAGE)

    # -- to, čo sa mení --
    @staticmethod
    def _clock(img, now: float, synced: bool | None, beat: int) -> None:
        """Hodiny a dátum pod hodnotami. Bez NTP sú oranžové, čas nemusí sedieť."""
        c, wrong = time.localtime(now), synced is False
        colors = (ALERT, (214, 96, 80)) if wrong else (STATION, STATION_LOW)
        x = put_big(img, 8, CLOCK_Y, f"{c.tm_hour:02d}", *colors)
        if beat // 4 % 2 == 0:  # dvojbodka bliká po sekunde
            put_big(img, x, CLOCK_Y, ":", *colors)
        put_big(img, x + 5, CLOCK_Y, f"{c.tm_min:02d}", *colors)
        text = time.strftime("%d.%m.%y", c)
        if wrong and beat // 16 % 2:  # strieda sa s dátumom po 4 sekundách
            text = "BEZ NTP"
        put_text(img, CLOCK_DATE_X, CLOCK_Y + 7, text, ALERT if wrong else DIM)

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
            status, color = "HĽADÁM STANICU", WAIT
        elif stale:
            status, color = f"BEZ SIGNÁLU {minutes}", ALERT
        else:
            status, color = "NAŽIVO" if age < 60 else f"PRED {minutes}", GOOD
        put_text(img, 9, 6, status, color)
        if not stale and not ble_error and reading.battery_pct is not None:
            full = math.ceil(reading.battery_pct / 100 * 3)
            for i in range(3):
                warn = reading.battery_pct <= 10 and beat // 2 % 2 == 1
                art.put(img, art.heart(i < full or warn), W - 57 + i * 17, 5)

        rows = [((STATION, STATION_LOW), None if stale else reading.main)]
        if both:
            rows.append(((PROBE, PROBE_LOW), None if stale else reading.external))
        for i, metric in enumerate(METRICS):
            for j, (colors, probe) in enumerate(rows):
                y = HEAD + i * ROW_H + (20 + 23 * j if both else 31)
                value = "--" if probe is None else num(metric.get(probe), metric.digits)
                put_big(img, VALUE_X, y, value, *colors)
                # Graf dostáva vzorku raz za minútu, rekord však platí hneď.
                extremes = self._extremes(i, j, probe)
                for up, pick, dy in ((True, max, -1), (False, min, 11)):
                    text = num(pick(extremes), metric.digits) if extremes else "--"
                    x = arrow_x(text)
                    art.put(img, art.arrow(up), x, y + dy + 1)
                    put_text(img, SMALL_RIGHT, y + dy, text, colors[0], "r")
        self._clock(img, now, synced, beat)
        self._pond(img, None if stale else reading, ble_error, now, beat)
        return img

    def _pond(self, img, reading, ble_error: bool, now: float, beat: int) -> None:
        """Krajina so žabkou zarezaná do vlastného rámu."""
        full = Image.new("RGB", SIZE)
        Dashboard._scene(self, full, reading, ble_error, now, beat)
        img.paste(full.crop((7, SCENE_Y, 473, H)), (7, 275), _window())

    def _extremes(self, i: int, j: int, probe) -> list[float]:
        stat = self.stats[i][j]
        return [*(stat[:2] if stat else ()), *([METRICS[i].get(probe)] if probe else ())]

    def snapshot(self, reading, age: float, stale_after: float, now: float,
                 ble_error: bool, synced: bool | None, samples=()) -> dict:
        """To isté, čo ukazuje naposledy vykreslený displej, pre výpis do konzoly."""
        stale = reading is None or age > stale_after
        # Meranie najbližšie k času pred hodinou, z neho je zmena za hodinu
        past = min(samples, key=lambda s: abs(s.t - now + 3600), default=None)
        if past and abs(past.t - now + 3600) > MAX_GAP:
            past = None
        metrics = []
        for i, metric in enumerate(METRICS):
            rows = []
            for j, which in enumerate(("main", "external")[:len(self.stats[i])]):
                probe = None if stale else getattr(reading, which)
                extremes, stat = self._extremes(i, j, probe), self.stats[i][j]
                line = self.series[i][j]
                before = getattr(past, which) if past else None
                change = metric.get(probe) - metric.get(before) if probe and before else None
                rows.append({
                    "meno": ("stanica", "sonda")[j],
                    "teraz": round(metric.get(probe), 6) if probe else None,
                    "zmena": None if change is None else round(change, 6),
                    "min": round(min(extremes), 6) if extremes else None,
                    "max": round(max(extremes), 6) if extremes else None,
                    "priemer": round(stat.mean, 6) if stat else None,
                    "graf": [round(line[x], 3) if x in line else None
                             for x in range(0, self.WIDTH, self.CONSOLE_STEP)]})
            metrics.append({"nazov": metric.title, "miest": metric.digits,
                            "rozpatie": metric.min_span, "rady": rows})
        return {"cas": round(now, 1), "ntp": synced, "vek": None if reading is None else int(age),
                "stav": ("bluetooth" if ble_error else "hladam" if reading is None
                         else "bez_signalu" if stale else "ok"),
                "bateria": None if stale else reading.battery_pct, "hodin": self.window,
                "sprava": self.mood(None if stale else reading, ble_error)[1],
                "veliciny": metrics}

    def mood(self, reading, ble_error: bool) -> tuple[str, str]:
        """Nálada žabky podľa VPD pri sonde, bez nej pri stanici."""
        if ble_error:
            return "sleep", "BLUETOOTH SPÍ. AJ JA."
        if reading is None:
            return "sleep", "STANICU NEPOČUŤ..."
        vpd = (reading.external or reading.main).vpd_kpa
        if vpd < self.vpd_range[0]:
            return "wet", "PRIVLHKO! TREBA VETRAŤ"
        if vpd > self.vpd_range[1]:
            return "dry", "PRISUCHO! TREBA ROSIŤ"
        trend = self.weather(vpd)
        if trend < -0.1:
            return "fine", "ZAŤAHUJE SA... VLHNE"
        if trend > 0.1:
            return "fine", "PRIPEKÁ... VZDUCH SCHNE"
        return "fine", "KVAK! VZDUCH JE AKURÁT"

    def weather(self, vpd: float) -> float:
        """Počasie podľa VPD: začne sa meniť pred hranicou, na nej je v polovici."""
        low, high = self.vpd_range
        zone = min(max(0.05, (high - low) * 0.1), (high - low) / 4)  # úzky rozsah by blikal
        wet, dry = (low + zone - vpd) / (2 * zone), (vpd - high + zone) / (2 * zone)
        return min(1.0, max(0.0, dry)) - min(1.0, max(0.0, wet))

    def _drift(self, reading, beat: int) -> float:
        """Posúva počasie k cieľu, celá zmena trvá najmenej 15 sekúnd."""
        self._target = 0.0 if reading is None else self.weather(
            (reading.external or reading.main).vpd_kpa)
        if self.climate is None:
            self.climate = self._target
        step = max(0, min(8, beat - self._beat)) / 60
        self.climate += max(-step, min(step, self._target - self.climate))
        self._beat = beat
        return self.climate

    def _scene(self, img, reading, ble_error: bool, now: float, beat: int) -> None:
        """Beat je štvrťsekunda. Kreslí sa do pásu, ktorý sa nakoniec vloží dole."""
        climate = self._drift(reading, beat)
        light, power, slow = daylight(now), abs(climate), beat // 2
        level, sun = round(power * 64), round(light * 16)
        kind, height = "storm" if climate < 0 else "desert", art.SCENE_H
        scene = art.scenery("meadow", sun).copy()
        mask = art.front(level).load() if level else None
        if level < 64:
            draw = ImageDraw.Draw(scene)
            if light < 0.5:
                for i in range(12):  # blikajúce hviezdy
                    if (i + slow // 2) % 5:
                        draw.point((40 + i * 109 % (W - 50), 2 + i * 5 % 13), fill=(255, 240, 200))
                for i in range(5):  # svetlušky
                    if reading is not None and (slow + i) % 5:
                        x = round(300 + 130 * math.sin(slow / 14 + i * 1.7))
                        y = round(22 + 9 * math.sin(slow / 6 + i))
                        draw.line((x - 1, y, x + 1, y), fill=(150, 150, 96))
                        draw.line((x, y - 1, x, y + 1), fill=(150, 150, 96))
                        draw.point((x, y), fill=(255, 242, 170))
            else:
                for start, y in ((40, 0), (290, 3)):
                    x = (start + slow // 3) % (W + 48) - 48
                    art.put(scene, art.cloud(), x, y)
        if level:
            other = art.scenery(kind, sun)
            if kind == "desert" and sun:
                other = self._heat(other, slow)
            elif kind == "storm" and power > 0.6 and beat % 41 == 0:
                # Najviac jeden slabý záblesk za 10 sekúnd
                other = Image.blend(other, Image.new("RGB", other.size, (214, 222, 250)), 0.35)
                x = 240 + beat * 7 % 200
                ImageDraw.Draw(other).line([(x, 11), (x - 5, 19), (x + 2, 21), (x - 5, 34)],
                                           fill=(255, 250, 206), width=2)
            scene.paste(other, (0, 0), art.front(level))
        draw = ImageDraw.Draw(scene)

        def here(x: int, y: int) -> bool:
            return 0 <= x < W and 0 <= y < height and mask is not None and bool(mask[x, y])

        if kind == "desert" and level:
            for i in range(round(24 * power)):  # piesok vo vetre
                x, y = (i * 97 - beat * (4 + i % 4)) % W, 12 + i * 7 % 24
                if here(x, y):
                    draw.line((x, y, x + 3 + i % 3, y), fill=(255, 232, 178))
            if power > 0.7:
                x = W + 10 - beat * 4 % (W + 400)
                hop = abs(math.sin(beat / 3)) * 8
                art.put(scene, art.tumbleweed(beat // 2 % 6), x, round(height - 19 - hop))

        state, words = self.mood(reading, ble_error)
        step, spot = slow % 48, slow // 48 % 8
        path = (44, 68, 92, 116, 140, 116, 92, 68)
        pose, x, y = "open", path[spot] if state == "fine" else 76, height - 31
        if state == "sleep":
            pose = "blink"
        elif step in (10, 30):
            pose = "blink"
        elif state == "fine" and step >= 46:
            pose, x, y = "jump", (x + path[(spot + 1) % 8]) // 2, y - 6
        if state == "wet":
            y += 5  # pod listom sa prikrčí
        art.put(scene, art.frog(pose), x - art.FROG_X, y - art.FROG_Y)
        if state == "sleep":
            for i in range(1 + slow // 2 % 3):
                put_text(scene, x + 40 + i * 9, 20 - i * 7, "Z", (190, 226, 232))
        elif state == "dry":
            art.put(scene, art.glasses(), x - art.FROG_X, y - art.FROG_Y)
            art.put(scene, art.sweat(), x + 38, y + 4 + slow % 4)
        elif state == "wet":
            art.put(scene, art.umbrella(), x - 9, y - 12)
        if kind == "storm" and level:  # dážď padá aj pred žabkou, list ju chráni
            for i in range(round(90 * power)):
                rx = (i * 67 - beat * 5) % W
                ry = (i * 29 + beat * (11 + i % 3)) % (height + 8) - 4
                dry_spot = state == "wet" and x - 8 <= rx <= x + 47 and ry > 1
                if here(rx, max(0, min(height - 3, ry))) and not dry_spot:
                    if ry > height - 6:  # špliechanec
                        draw.point([(rx - 2, height - 4), (rx + 2, height - 4),
                                    (rx, height - 3)], fill=(196, 220, 236))
                    else:
                        draw.line((rx, max(0, ry), rx - 2, ry + 5), fill=(160, 194, 220))
        if slow % 40 < 27:  # bublina občas zmizne, aby bolo vidno krajinu
            art.put(scene, _bubble(words), x + (70 if state == "sleep" else 45), 6)
        img.paste(scene, (0, SCENE_Y))

    @staticmethod
    def _heat(scene: Image.Image, slow: int) -> Image.Image:
        """Horúci vzduch: riadky nad obzorom sa jemne vlnia."""
        result = scene.copy()
        for y in range(14, 27):
            shift = round(1.4 * math.sin(slow / 2 + y * 0.8))
            if shift:
                result.paste(scene.crop((0, y, W, y + 1)), (shift, y))
        return result
