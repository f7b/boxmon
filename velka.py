"""Veľké čísla teploty a vlhkosti s krivkou a žabkou, v jemnej aj pôvodnej grafike.

Dve usporiadania, každé v oboch grafikách:
  vertical, verticalpixel  dve okná vedľa seba, krivka je pod číslom
  wide, widepixel          pod sebou, krivka prechádza číslicami ako hladina vody
Údaje sú tie isté ako v ostatných vzhľadoch, veľká hodnota je zo sondy, bez nej
zo stanice.
"""
from __future__ import annotations

import functools
import math
import random
import time

from PIL import Image, ImageChops, ImageDraw, ImageFilter

import kulisy as art
import obraz
import pismo
import pixelart as old
from kulisy import mix
from obraz import (ALERT, AXIS, DIM, GOOD, LABEL, METRICS, SCALE_TOP, TICK, WAIT, ZONES, axis,
                   columns, labelled, net, num, pick_window, place_labels, span_text, stats,
                   time_marks, vpd_at)


# --------------------------------------------------------------------------
# Veľké číslice
# --------------------------------------------------------------------------
def digits(text: str, height: int) -> Image.Image:
    """Maska číslic: ťahy z pismo.py prepočítané na ľubovoľnú výšku."""
    k = height / pismo.BIG_H
    pen, gap = round(3.1 * k), round(1.7 * k)
    parts, cut, end = [], max(1, pen // 5), pen - 1
    for char in text:
        points = set()
        for path in pismo._BIG[char]:
            for (x0, y0), (x1, y1) in zip(path, path[1:] or path):
                steps = max(1, int(max(abs(x1 - x0), abs(y1 - y0)) * k * 1.5))
                points |= {(round((x0 + (x1 - x0) * i / steps) * k),
                            round((y0 + (y1 - y0) * i / steps) * k)) for i in range(steps + 1)}
        mask = Image.new("L", (max(x for x, _ in points) + pen, round(24 * k)))
        draw = ImageDraw.Draw(mask)
        for x, y in points:
            draw.polygon([(x + cut, y), (x + end - cut, y), (x + end, y + cut),
                          (x + end, y + end - cut), (x + end - cut, y + end), (x + cut, y + end),
                          (x, y + end - cut), (x, y + cut)], fill=255)
        parts.append(mask)
    result = Image.new("L", (sum(p.width for p in parts) + gap * (len(parts) - 1),
                             parts[0].height))
    x = 0
    for part in parts:
        result.paste(part, (x, 0))
        x += part.width + gap
    return result


@functools.lru_cache(maxsize=32)
def number(text: str, height: int, width: int, look: tuple, water: tuple = (),
           level: tuple = ()) -> tuple[Image.Image, int]:
    """Hotové číslo s obrysom a jeho posun nadol; dlhé sa zmenší na šírku width.

    Level je výška hladiny v každom stĺpci čísla, pod ňou má číslo farby water.
    """
    full = height
    mask = digits(text, height)
    while mask.width > width:
        height -= 2
        mask = digits(text, height)
    colors, high, low, outline, edge = look
    img = Image.new("RGBA", (mask.width + 2 * edge + 4, mask.height + 2 * edge + 4))
    around = Image.new("L", img.size)
    around.paste(mask, (edge, edge))
    around = around.filter(ImageFilter.MaxFilter(2 * edge + 1))
    shadow = around.crop((0, 0, img.width - edge, img.height - edge - 1))
    img.paste(outline, (edge, edge + 1), shadow)
    img.paste(outline, (0, 0), around)
    face = art.gradient(mask.width, mask.height, colors)
    if water:
        wet, draw = art.gradient(mask.width, mask.height, water), ImageDraw.Draw(face)
        before = None
        for x, y in enumerate(level[:mask.width]):
            if y is None:  # v tom čase merania chýbajú
                before = None
                continue
            y = min(mask.height, max(0, y - (full - height) // 2))
            face.paste(wet.crop((x, 0, x + 1, mask.height - y)), (x, y))
            last = y if before is None else before
            top, bottom = min(y, last + (y > last)), max(y, last - (y < last))
            draw.line((x, top, x, bottom + edge // 2), fill=low)
            before = y
    img.paste(face, (edge, edge), mask)
    # Svetlá horná a tmavá dolná hrana
    for step, color in ((max(1, edge - 1), high), (-edge, low)):
        moved = Image.new("L", mask.size)
        moved.paste(mask, (0, step))
        img.paste(color, (edge, edge), ImageChops.subtract(mask, moved))
    return img, (full - height) // 2


@functools.lru_cache(maxsize=8)
def unit(rows: tuple, look: tuple) -> Image.Image:
    """Značka °C alebo % v štýle veľkého čísla: jeho svetlé farby, hrana a obrys."""
    colors, _, low, outline, edge = look
    mask = Image.new("L", (len(rows[0]), len(rows)))
    mask.putdata([255 * (bit == "#") for row in rows for bit in row])
    img = Image.new("RGBA", (mask.width + 2 * edge, mask.height + 2 * edge + 1))
    around = Image.new("L", img.size)
    around.paste(mask, (edge, edge))
    around.paste(255, (edge, edge + 1), mask)
    around = around.filter(ImageFilter.MaxFilter(2 * edge + 1))
    img.paste(outline, (0, 0), around)
    img.paste(low, (edge, edge + 1), mask)
    img.paste(art.gradient(mask.width, mask.height, colors[:2]), (edge, edge), mask)
    return img


# --------------------------------------------------------------------------
# Stupnica VPD
# --------------------------------------------------------------------------
OUTLINE = (16, 28, 32)


def gauge(draw, x0: int, x1: int, y: int, height: int, vpd: str, goal, edge: int,
          leaf=None) -> None:
    """Stupnica VPD od 0 do 2 kPa so zónami; vhodný rozsah je jasný, značka je teraz."""
    def at(value: float) -> int:
        return round(x0 + min(SCALE_TOP, max(0.0, value)) / SCALE_TOP * (x1 - x0))

    bottom = y + height - 1
    draw.rectangle((x0 - edge, y - edge, x1 + edge, bottom + edge), fill=OUTLINE)
    cuts = sorted(c for c in {0.0, SCALE_TOP, *goal, *(z[1] for z in ZONES)} if c <= SCALE_TOP)
    for a, b in zip(cuts, cuts[1:]):
        color = next(z[3] for z in reversed(ZONES) if a >= z[1])
        if not goal[0] <= a < goal[1]:
            color = mix(color, (22, 38, 44), 0.62)
        draw.rectangle((at(a) + (a > 0), y, at(b), bottom), fill=color)
    for value in cuts[1:-1]:
        draw.line((at(value), y, at(value), bottom), fill=OUTLINE)
    if leaf and leaf[0] < leaf[1]:  # kam až VPD siaha v rozmedzí teplôt listu
        draw.line((at(leaf[0]), y, at(leaf[1]), y), fill=(255, 250, 232))
    if vpd != "--":
        x = at(float(vpd.replace(",", ".")))
        draw.rectangle((x - 1 - edge, y - 1 - 2 * edge, x + 1 + 2 * edge, bottom + edge),
                       fill=OUTLINE)
        draw.rectangle((x, y - 1 - edge, x + edge, bottom), fill=(255, 250, 232))


# --------------------------------------------------------------------------
# Spoločný základ všetkých vzhľadov s veľkými číslami
# --------------------------------------------------------------------------
class Big(obraz.Dashboard):
    """Pripraví údaje a rozloženie; čím sa kreslí, určujú triedy nižšie.

    V každom paneli je hore riadok s ikonou, min/max a stanicou, pod ním graf so
    sieťou. Os s hodnotami je vpravo, časy dole a výplň siaha až po rám.
    """
    ORIGINS = ((0, 0), (0, 0))  # ľavý horný roh vnútra oboch panelov
    FULL, HEIGHT = 0, 0         # vnútro panela, WIDTH je z neho iba graf
    BAND, TIME_Y = (0, 0), 0    # výškový pás krivky a riadok s časmi
    TIME_LEFT = 0               # vľavo od neho by časy zakrylo veľké číslo
    DIGITS = (0, 0, 0, 0)       # poloha čísla v paneli, jeho výška a najväčšia šírka
    UNITS: tuple = ()           # značky °C a % pri pravom hornom rohu čísla
    COLUMN, OTHER_W = 0, 0      # pevné stĺpce min/max a hodnoty stanice
    LARGE = True                # hodnota stanice väčším písmom
    WATER: tuple = ()           # farby číslic pod krivkou, prázdne = jednofarebné

    def _background(self, samples, now: float, both: bool) -> Image.Image:
        key = (len(samples), samples[0].t if samples else 0,
               samples[-1].t if samples else 0, int(now // 60), both)
        if key != self._key:
            window = pick_window(samples, now, self.hours)
            self.window, self.stats, self.series = window, [], []
            which = ("main", "external") if both else ("main",)
            for metric in METRICS:
                self.series.append([columns(samples, w, metric, now, window, self.WIDTH)
                                    for w in which])
                self.stats.append([stats(samples, w, metric, now, window) for w in which])
            self._key, self._base = key, self._panels(now)
        return self._base.copy()

    def _scale(self, i: int):
        """Hodnoty na osi a prevod hodnoty na výšku v paneli."""
        line, (top, bottom) = self.series[i][-1], self.BAND
        if not line:
            return [], None
        low, high, step = axis(min(line.values()), max(line.values()), METRICS[i])

        def to_y(value: float) -> int:
            return round(bottom - (value - low) / (high - low) * (bottom - top))

        ticks = [low + k * step for k in range(round((high - low) / step) + 1)]
        sign = "°" if i == 0 and low >= 0 else ""
        decimals = max(0, -math.floor(math.log10(step) + 1e-9))
        return [(to_y(v), num(v, decimals) + sign) for v in ticks], to_y

    def _panels(self, now: float) -> Image.Image:
        img, self._curves = self._frame().copy(), []
        for i, (left, top) in enumerate(self.ORIGINS):
            box = (left, top, left + self.FULL, top + self.HEIGHT)
            panel, (ticks, to_y) = img.crop(box), self._scale(i)
            curve = {x: to_y(v) for x, v in self.series[i][-1].items()}
            self._curves.append(curve)
            self._fill(panel, i, curve)
            times = [(x, label) for x, label in time_marks(now, self.window, self.WIDTH)
                     if 2 < x < self.WIDTH - 2]
            net(panel.load(), [y for y, _ in ticks], [x for x, _ in times], self.WIDTH,
                self.BAND[0] - 3, self.TIME_Y - 3, *self.NET)
            draw = ImageDraw.Draw(panel)
            for x, a, b in self._steps(curve):
                draw.line((x, a, x, b + self.THICK - 1), fill=self.LINE[i])
            self._now_dot(draw, i, curve)
            self._axis(panel, draw, ticks)
            for x, label in place_labels(times, self._width, self.TIME_LEFT, self.WIDTH - 2,
                                         self.THICK * 3):
                self._small(panel, x, self.TIME_Y, label, TICK, "c")
            img.paste(panel, box[:2])
        return img

    @staticmethod
    def _steps(curve):
        """Zvislé úseky, z ktorých je krivka bez medzier: stĺpec, hore, dole."""
        for x, y in curve.items():
            before = curve.get(x - 1, y)
            yield x, min(y, before + (y > before)), max(y, before - (y < before))

    def _values(self, img, i, value, high, low, name, other) -> None:
        left, top = self.ORIGINS[i]
        x, y, height, width = self.DIGITS
        curve, look = self._curves[i], self.LOOK[i]
        edge, mark = look[4], unit(self.UNITS[i], look)
        if self.WATER:
            level = tuple(curve[c] - y if c in curve else None for c in range(x, x + width))
            sprite, drop = number(value, height, width, look, self.WATER[i], level)
        else:
            sprite, drop = number(value, height, width, look)
        end = sprite.width - 2 * edge - 4 + self.THICK + 1  # značka hneď za číslom
        known = value != "--"
        if not self.WATER:  # číslo je nad grafom, so značkou v strede panela
            total = end + mark.width - 2 * edge if known else sprite.width - 2 * edge - 4
            x = (self.FULL - total) // 2
        img.paste(sprite, (left + x - edge, top + y + drop - edge), sprite)
        start = 0
        if known:
            img.paste(mark, (left + x + end - edge, top + y + drop - edge), mark)
        if self.WATER:
            start = x + (end + mark.width - edge if known else sprite.width - 2 * edge)
        self._header(img, i, left, top, start, high, low, name, other)

    def _stage(self, img, left: int, right: int, y: int, color) -> None:
        """Fáza vľavo a jej rozsah vpravo."""
        self._small(img, left, y, self.stage, color, "l")
        self._small(img, right, y, span_text(self.vpd_range), TICK, "r")

    def _header(self, img, i, left, top, start, high, low, name, other) -> None:
        """Ikona, min/max a stanica v jednom riadku; čo sa nezmestí, to sa zjednoduší."""
        gap, icon_w, mark, right = self.GAP, self.ICON_W, self.MARK_W, self.FULL - self.EDGE
        extremes = 2 * mark + self._width(high) + self._width(low) + gap
        for large, named in ((self.LARGE, True), (False, True), (False, False)):
            value_w = self._wide(other) if large else self._width(other)
            label_w = self._width(name) + gap if named else 0
            free = right - start - icon_w - extremes - label_w - value_w
            if free >= 2 * gap:
                break
        column_w = self.OTHER_W if large else value_w
        x = self.COLUMN
        fixed = (value_w <= column_w and x - icon_w >= start
                 and x + extremes + gap <= right - column_w - label_w)
        if not fixed:
            column_w = value_w
            x = right - value_w - label_w - max(gap // 2, min(2 * gap, free // 2)) - extremes
        self._other(img, left + right, top, other, large)
        if named:
            self._small(img, left + right - column_w - gap, top + self.TEXT_Y, name, TICK, "r")
        self._icon(img, i, left + max(start, x - icon_w), top)
        for up, text in ((True, high), (False, low)):
            self._mark(img, left + x, top + self.TEXT_Y, up)
            self._small(img, left + x + mark, top + self.TEXT_Y, text, self.SMALL[i], "l")
            x += mark + self._width(text) + gap

    def render(self, reading, age: float, stale_after: float, samples, now: float,
               ble_error: bool = False, demo: bool = False, beat: int = 0,
               synced: bool | None = None) -> Image.Image:
        both = (reading is not None and reading.external is not None) or any(
            s.external is not None for s in samples)
        img = self._background(samples, now, both)
        stale = reading is None or age > stale_after

        minutes = f"{int(age // 60)} MIN" if age < 3600 else f"{int(age // 3600)} H"
        if demo:
            status = "SKÚŠOBNÉ ÚDAJE", ALERT
        elif ble_error:
            status = "BLUETOOTH NEJDE", ALERT
        elif reading is None:
            status = "HĽADÁM STANICU", WAIT
        elif stale:  # celé sa nezmestí, preto sa strieda po 4 sekundách
            status = (f"UŽ {minutes}" if beat // 16 % 2 else "BEZ SIGNÁLU"), ALERT
        else:
            status = ("NAŽIVO" if age < 60 else f"PRED {minutes}"), GOOD
        hearts = None
        if not (demo or stale or ble_error) and reading.battery_pct is not None:
            full = math.ceil(reading.battery_pct / 100 * 3)
            blink = reading.battery_pct <= 10 and beat // 2 % 2 == 1
            hearts = [i < full or blink for i in range(3)]

        def show(metric, probe) -> str:
            return "--" if probe is None else num(metric.get(probe), metric.digits)

        station = None if stale else reading.main
        main = None if stale else (reading.external if both else reading.main)
        for i, metric in enumerate(METRICS[:2]):
            extremes, mean = self._extremes(i, int(both), main), self.stats[i][0]
            high, low = (num(pick(extremes), metric.digits) if extremes else "--"
                         for pick in (max, min))
            if both:
                other = "STANICA", show(metric, station)
            else:
                other = "PRIEMER", num(mean.mean, metric.digits) if mean else "--"
            self._values(img, i, show(metric, main), high, low, *other)

        self._leaf = None if main is None else tuple(
            vpd_at(main.temp_c, main.humidity, drop) for drop in reversed(self.leaf))
        tone = 0
        if main is not None:  # mimo rozsahu vpd_od až vpd_do sa VPD zafarbí
            tone = (main.vpd_kpa > self.vpd_range[1]) - (main.vpd_kpa < self.vpd_range[0])
        c, wrong = time.localtime(now), synced is False
        date = "BEZ NTP" if wrong and beat // 16 % 2 else time.strftime("%d.%m.%y", c)
        colon = beat // 4 % 2 == 0
        self._footer(img, show(METRICS[2], main), tone, c, colon, date, wrong, status, hearts)
        self._pond(img, None if stale else reading, ble_error, now, beat)
        return self._finish(img)


# --------------------------------------------------------------------------
# Jemná grafika, 480x320
# --------------------------------------------------------------------------
FOOT = ((3, 232, 167, 269), (171, 232, 328, 269), (332, 232, 476, 269))
UNITS = (
    ("..####......#######.",
     ".######....#########",
     "##....##..###.....##",
     "##....##..###.......",
     "##....##..###.......",
     "##....##..###.......",
     ".######...###.......",
     "..####....###.......",
     "..........###.......",
     "..........###.......",
     "..........###.......",
     "..........###.......",
     "..........###.....##",
     "...........#########",
     "............#######."),
    (".####......###..",
     "######....###...",
     "##..##....###...",
     "##..##...###....",
     "######..###.....",
     ".####...###.....",
     ".......###......",
     "......###.......",
     "......###.......",
     ".....###...####.",
     ".....###..######",
     "....###...##..##",
     "...###....##..##",
     "...###....######",
     "..###......####."),
)


class Fine(Big):
    """vertical: teplota a vlhkosť vedľa seba, krivka pod číslom."""
    ORIGINS, BOXES = ((7, 7), (245, 7)), ((3, 3, 238, 229), (241, 3, 476, 229))
    FULL, HEIGHT, WIDTH = 227, 218, 188
    BAND, TIME_Y, TIME_LEFT = (124, 186), 204, 2
    DIGITS, UNITS = (0, 29, 70, 194), UNITS
    COLUMN, OTHER_W, LARGE = 26, 28, False
    CONSOLE_STEP = 2
    NET, THICK, GAP, EDGE, ICON_W, MARK_W, TEXT_Y = (4, 0.44), 2, 6, 6, 18, 12, 8
    # číslo: prechod, svetlá a tmavá hrana, obrys a jeho hrúbka
    LOOK = ((((255, 232, 200), (246, 190, 140), (226, 138, 100)), (255, 250, 232),
             (150, 78, 66), OUTLINE, 3),
            (((226, 250, 246), (156, 222, 226), (92, 176, 206)), (248, 255, 252),
             (40, 92, 126), OUTLINE, 3))
    LINE = ((198, 118, 96), (86, 156, 190))
    SMALL = ((250, 206, 166), obraz.PROBE)
    VPD = {0: ((214, 236, 170), (134, 190, 108)), 1: ((255, 206, 160), (236, 120, 84)),
           -1: ((200, 236, 252), (96, 168, 220))}
    _width = staticmethod(pismo.text_width)
    _wide = staticmethod(pismo.big_width)
    _small = staticmethod(pismo.put_text)

    @classmethod
    @functools.lru_cache(maxsize=2)
    def _frame(cls) -> Image.Image:
        img = Image.new("RGB", obraz.SIZE, (74, 50, 42))
        draw, rng = ImageDraw.Draw(img), random.Random(4)
        for y in range(0, obraz.H, 13):
            draw.line((0, y, obraz.W, y), fill=(58, 38, 34))
            draw.line((0, y + 1, obraz.W, y + 1), fill=(96, 66, 52))
            for _ in range(9):
                x, grain = rng.randrange(obraz.W), y + rng.randint(4, 10)
                draw.line((x, grain, x + rng.randint(8, 30), grain), fill=(66, 44, 38))
        for box in (*cls.BOXES, *FOOT, obraz.POND):
            obraz._panel(img, *box)
        art.put(img, art.icon("vpd"), 12, 236)
        pismo.put_text(img, 32, 241, "VPD", LABEL)
        return img

    def _fill(self, panel, i: int, curve) -> None:
        metric = METRICS[i]
        fill = art.gradient(self.WIDTH, self.HEIGHT, obraz.shades(metric.ground, metric.hue))
        for x, y in curve.items():
            panel.paste(fill.crop((x, 0, x + 1, self.HEIGHT - y)), (x, y))

    def _axis(self, panel, draw, ticks) -> None:
        top, bottom = self.BAND
        draw.rectangle((self.WIDTH, top - 4, self.WIDTH + 1, bottom + 4), fill=AXIS)
        every = labelled([y for y, _ in ticks], 12)
        for k, (y, label) in enumerate(ticks):
            draw.line((self.WIDTH + 2, y, self.WIDTH + 4, y), fill=AXIS)
            if k % every == 0:
                pismo.put_text(panel, self.FULL - self.EDGE, y - 4, label, TICK, "r")

    def _now_dot(self, draw, i: int, curve) -> None:
        """Bod na poslednej hodnote."""
        if curve and max(curve) > self.WIDTH - 12:
            x, y = self.WIDTH - 3, curve[max(curve)] + 1
            for r, color in ((3, OUTLINE), (2, self.LOOK[i][1])):
                draw.rectangle((x - r, y - r + 1, x + r, y + r - 1), fill=color)
                draw.rectangle((x - r + 1, y - r, x + r - 1, y + r), fill=color)

    @staticmethod
    def _icon(img, i: int, x: int, y: int) -> None:
        art.put(img, art.icon(METRICS[i].icon), x, y + 3)

    @staticmethod
    def _mark(img, x: int, y: int, up: bool) -> None:
        art.put(img, art.arrow(up), x, y + 1)

    @staticmethod
    def _other(img, right: int, top: int, text: str, large: bool) -> None:
        if large:
            pismo.put_big(img, right - pismo.big_width(text), top + 3, text, obraz.STATION,
                          obraz.STATION_LOW)
        else:
            pismo.put_text(img, right, top + 8, text, obraz.STATION, "r")

    def _footer(self, img, vpd, tone, c, colon, date, wrong, status, hearts) -> None:
        if vpd is not None:  # mapa má VPD vo vlastnom okne
            x = pismo.put_big(img, 65, 236, vpd, *self.VPD[tone])
            pismo.put_text(img, x + 3, 245, "kPa", DIM)
            gauge(ImageDraw.Draw(img), 11, 159, 260, 4, vpd, self.vpd_range, 1,
                  self._leaf)
        colors = (ALERT, (214, 96, 80)) if wrong else (obraz.STATION, obraz.STATION_LOW)
        x = pismo.put_big(img, 184, 240, f"{c.tm_hour:02d}", *colors)
        if colon:
            pismo.put_big(img, x, 240, ":", *colors)
        pismo.put_big(img, x + 5, 240, f"{c.tm_min:02d}", *colors)
        pismo.put_text(img, 254, 245, date, ALERT if wrong else DIM)
        pismo.put_text(img, 339, 239, *status)
        for k, full in enumerate(hearts or ()):
            art.put(img, art.heart(full), 426 + k * 15, 238)
        self._stage(img, 339, 469, 253, DIM)

    @staticmethod
    def _finish(img):
        return img


class FineLevel(Fine):
    """wide: pod sebou, krivka prechádza číslicami ako hladina vody."""
    ORIGINS, BOXES = ((7, 7), (7, 121)), ((3, 3, 476, 114), (3, 117, 476, 229))
    FULL, HEIGHT, WIDTH = 465, 103, 426
    BAND, TIME_Y, TIME_LEFT = (32, 80), 89, 236
    DIGITS = (11, 9, 74, 220)
    COLUMN, OTHER_W, LARGE = 244, 48, True
    CONSOLE_STEP = 3
    # nad hladinou bledé číslice, pod ňou sýte
    LOOK = ((((255, 238, 212), (246, 224, 194)), *Fine.LOOK[0][1:]),
            (((232, 251, 248), (206, 236, 238)), *Fine.LOOK[1][1:]))
    WATER = tuple(metric.ground for metric in METRICS[:2])


# --------------------------------------------------------------------------
# Pôvodná grafika, 240x160 a zväčšené dvakrát
# --------------------------------------------------------------------------
OLD_UNITS = (
    (".##...###.",
     "#..#.##.##",
     "#..#.##...",
     ".##..##...",
     ".....##...",
     ".....##.##",
     "......###."),
    (".##....#.",
     "#..#..##.",
     "#..#.##..",
     ".##.##...",
     "...##.##.",
     "..##.#..#",
     ".##..#..#",
     ".#....##."),
)
OLD_FOOT = ((0, 114, 81, 133), (82, 114, 165, 133), (166, 114, 239, 133))


def _old_wide(text: str) -> int:
    return sum(len(old._BIG[c].split(" ")[0]) + 1 for c in text) - 1


class Original(Big):
    """verticalpixel: to isté ako vertical s dvakrát väčšími bodmi."""
    ORIGINS, BOXES = ((3, 3), (123, 3)), ((0, 0, 119, 113), (120, 0, 239, 113))
    FULL, HEIGHT, WIDTH = 114, 108, 94
    BAND, TIME_Y, TIME_LEFT = (62, 92), 100, 1
    DIGITS, UNITS = (0, 14, 35, 97), OLD_UNITS
    COLUMN, OTHER_W, LARGE = 13, 15, False
    CONSOLE_STEP = 1
    NET, THICK, GAP, EDGE, ICON_W, MARK_W, TEXT_Y = (3, 0.4), 1, 4, 2, 12, 7, 5
    LOOK = ((((255, 240, 200), (250, 190, 100), (222, 112, 64)), (255, 252, 236),
             (140, 56, 48), old.INK, 1),
            (((226, 252, 250), (126, 226, 242), (62, 152, 204)), (250, 255, 255),
             (30, 84, 134), old.INK, 1))
    LINE = ((214, 130, 70), (84, 168, 200))
    SMALL = ((255, 214, 150), old.PROBE)
    VPD = {0: old.PAL["l"], 1: old.PAL["R"], -1: old.PAL["B"]}
    _width = staticmethod(old.text_width)
    _wide = staticmethod(_old_wide)
    _small = staticmethod(old.put_text)

    @classmethod
    @functools.lru_cache(maxsize=2)
    def _frame(cls) -> Image.Image:
        img = Image.new("RGB", (old.W, old.H), old.INK)
        for box in (*cls.BOXES, *OLD_FOOT, old.POND):
            old._panel(img, *box)
        old.sprite(img, old.LEAF, 5, 116)
        old.put_text(img, 16, 119, "VPD", old.DIM)
        return img

    def _fill(self, panel, i: int, curve) -> None:
        px, (body, deep) = panel.load(), old.shades(old.METRICS[i].ground)
        for x, top in curve.items():
            for y in range(top, self.HEIGHT):
                px[x, y] = deep if old.dither(x, y, (y - top) / 40) else body

    def _axis(self, panel, draw, ticks) -> None:
        top, bottom = self.BAND
        draw.line((self.WIDTH, top - 2, self.WIDTH, bottom + 2), fill=AXIS)
        every = labelled([y for y, _ in ticks], 7)
        for k, (y, label) in enumerate(ticks):
            draw.point((self.WIDTH + 1, y), fill=AXIS)
            if k % every == 0:
                old.put_text(panel, self.FULL - self.EDGE, y - 2, label.rstrip("°"), TICK, "r")

    def _now_dot(self, draw, i: int, curve) -> None:
        if curve and max(curve) > self.WIDTH - 7:
            x, y = self.WIDTH - 3, curve[max(curve)]
            draw.rectangle((x - 2, y - 2, x + 2, y + 2), fill=old.INK)
            draw.rectangle((x - 1, y - 1, x + 1, y + 1), fill=self.LOOK[i][1])

    @staticmethod
    def _icon(img, i: int, x: int, y: int) -> None:
        old.sprite(img, old.METRICS[i].icon, x, y + 2)

    @staticmethod
    def _mark(img, x: int, y: int, up: bool) -> None:
        old.put_text(img, x, y, "^" if up else "_", old.PAL["R" if up else "B"])

    @staticmethod
    def _other(img, right: int, top: int, text: str, large: bool) -> None:
        if large:
            old.put_big(img, right - _old_wide(text), top + 1, text, old.STATION)
        else:
            old.put_text(img, right, top + 5, text, old.STATION, "r")

    def _footer(self, img, vpd, tone, c, colon, date, wrong, status, hearts) -> None:
        if vpd is not None:
            x = old.put_big(img, 32, 117, vpd, self.VPD[tone])
            gauge(ImageDraw.Draw(img), 5, 76, 128, 2, vpd, self.vpd_range, 0,
                  self._leaf)
            old.put_text(img, x + 1, 121, "kPa", old.DIM)
        color = old.ALERT if wrong else old.STATION
        x = old.put_big(img, 88, 119, f"{c.tm_hour:02d}", color)
        if colon:
            old.put_big(img, x, 119, ":", color)
        old.put_big(img, x + 3, 119, f"{c.tm_min:02d}", color)
        old.put_text(img, 127, 121, date, old.ALERT if wrong else old.DIM)
        old.put_text(img, 170, 118, *status)
        self._stage(img, 170, 236, 125, old.DIM)
        for i, full in enumerate(hearts or ()):
            old.sprite(img, old.HEART if full else old.HEART_EMPTY, 212 + i * 8, 117)

    _heat = staticmethod(old.Dashboard._heat)
    _pond = old.Dashboard._pond

    @staticmethod
    def _finish(img):
        return img.resize(obraz.SIZE, Image.NEAREST)


class OriginalLevel(Original):
    """widepixel: to isté ako wide s dvakrát väčšími bodmi."""
    ORIGINS, BOXES = ((3, 3), (3, 60)), ((0, 0, 239, 56), (0, 57, 239, 113))
    FULL, HEIGHT, WIDTH = 234, 51, 214
    BAND, TIME_Y, TIME_LEFT = (18, 38), 44, 118
    DIGITS = (6, 4, 36, 112)
    COLUMN, OTHER_W, LARGE = 124, 26, True
    CONSOLE_STEP = 2
    LOOK = ((((255, 244, 210), (250, 226, 176)), *Original.LOOK[0][1:]),
            (((232, 254, 250), (196, 242, 244)), *Original.LOOK[1][1:]))
    WATER = (((250, 176, 84), (226, 104, 60), (170, 56, 58)),
             ((126, 214, 238), (56, 142, 200), (34, 84, 156)))
