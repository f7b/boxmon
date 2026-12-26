"""Mapa VPD: teplota a vlhkosť naraz, zóny ako pozadie a stopa posledných meraní.

  mapa       jemné body, 480x320
  mapapixel  to isté s dvakrát väčšími bodmi
Spodná lišta a žabka sú rovnaké ako vo vertical a wide.
"""
from __future__ import annotations

import math

from PIL import Image, ImageDraw

import kulisy as art
import obraz
import pismo
import pixelart as old
from kulisy import mix
from obraz import AXIS, GOAL_COLOR, LABEL, TICK, ZONES, net, saturation
from velka import OLD_FOOT, OUTLINE, Fine, Original, gauge, number

GOAL_LOW, SHADE = (134, 190, 108), (22, 38, 44)
HOURS = {1: "1 HODINA", 2: "2 HODINY", 3: "3 HODINY"}


class _Mapa:
    """Výpočty a rozloženie; body a písmo dodá jemná alebo pôvodná grafika."""
    MAP = (0, 0, 0, 0)      # poloha a rozmery mapy
    HUM, TEMP = 40, (16, 32)  # základný rozsah osí, pri extrémoch sa rozšíri

    def humidity_for(self, temp: float, vpd: float) -> float:
        """Vlhkosť, pri ktorej má vzduch s touto teplotou dané VPD."""
        return 100 * (saturation(temp - self.leaf_drop) - vpd) / saturation(temp)

    def _background(self, samples, now, both):
        self._samples = samples
        return super()._background(samples, now, both)

    def render(self, reading, age, stale_after, *args, **kw):
        self._live = None if reading is None or age > stale_after else reading
        return super().render(reading, age, stale_after, *args, **kw)

    def _spot(self, temp: float, humidity: float) -> tuple[int, int]:
        left, top, width, height = self.MAP
        x = (humidity - self._hum) / (100 - self._hum) * (width - 1)
        y = (self._temp[1] - temp) / (self._temp[1] - self._temp[0]) * (height - 1)
        edge = 2 * self.THICK
        return (left + min(width - 1 - edge, max(edge, round(x))),
                top + min(height - 1 - edge, max(edge, round(y))))

    def _panels(self, now: float) -> Image.Image:
        which = "external" if len(self.series[0]) > 1 else "main"
        trail = [getattr(s, which) for s in self._samples
                 if getattr(s, which) and 0 <= now - s.t <= self.window * 3600]
        temps = [p.temp_c for p in trail]
        self._temp = (min([self.TEMP[0], *(math.floor(t / 4) * 4 for t in temps)]),
                      max([self.TEMP[1], *(math.ceil(t / 4) * 4 for t in temps)]))
        self._hum = min([self.HUM, *(math.floor(p.humidity / 10) * 10 for p in trail)])
        img = self._frame().copy()
        left, top, width, height = self.MAP
        plot = Image.new("RGB", (width, height))
        self._zones(plot)
        step = 4 if self._temp[1] - self._temp[0] <= 24 else 8
        rows = [(self._spot(t, 100)[1] - top, t)
                for t in range(self._temp[0] + step // 2, self._temp[1], step)]
        lines = [(self._spot(0, h)[0] - left, h)
                 for h in range(self._hum + 10, 100, 10 if self._hum >= 40 else 20)]
        net(plot.load(), [y for y, _ in rows], [x for x, _ in lines], width, 0, height,
            self.NET[0], 0.3)
        img.paste(plot, (left, top))
        draw, thick = ImageDraw.Draw(img), self.THICK
        draw.rectangle((left + width, top, left + width + thick - 1, top + height), fill=AXIS)
        draw.rectangle((left, top + height, left + width, top + height), fill=AXIS)
        for y, t in rows:
            self._small(img, self.TEMP_X, top + y - self.HALF, f"{t}°", TICK, "r")
        for x, h in lines:
            self._small(img, left + x, top + height + self.HUM_Y, f"{h}%", TICK, "c")
        dots = [self._spot(p.temp_c, p.humidity) for p in trail[::max(1, len(trail) // 240)]]
        self._names(img, dots)
        for i, (x, y) in enumerate(dots):  # čím novšie, tým jasnejšie
            draw.rectangle((x, y, x + thick - 1, y + thick - 1),
                           fill=mix((104, 132, 136), (246, 255, 246), (i / len(dots)) ** 1.6))
        self._legend(img, which == "external")
        return img

    def _zones(self, plot) -> None:
        """Každý riadok má jednu teplotu, hranice zón sa v ňom dajú vypočítať priamo."""
        width, height = plot.size
        draw, (low, high) = ImageDraw.Draw(plot), self.vpd_range
        cuts = sorted({low, high, *(z[1] for z in ZONES)})
        before = {}
        for y in range(height):
            temp = self._temp[1] - y / (height - 1) * (self._temp[1] - self._temp[0])
            at = {v: round((self.humidity_for(temp, v) - self._hum) / (100 - self._hum)
                           * (width - 1)) for v in cuts}
            for a, b in zip(cuts, [*cuts[1:], None]):
                color = next(z[3] for z in reversed(ZONES) if a >= z[1])
                on = low <= a < high
                shade = 0.3 if on else 0.68
                start = 0 if b is None else at[b]
                end = width - 1 if a == 0 else at[a] - 1
                if end >= 0 and start < width and end >= start:
                    draw.line((max(0, start), y, end, y), fill=mix(color, SHADE, shade))
            for v in cuts[1:]:
                x, old_x = at[v], before.get(v, at[v])
                goal = v in (low, high)
                draw.line((min(x, old_x - (old_x > x)), y, max(x, old_x + (old_x < x)), y),
                          fill=GOAL_COLOR if goal else (24, 40, 44))
            before = at

    def _names(self, img, dots) -> None:
        """Názov zóny celý v jej strede, mimo stopy; kde sa nezmestí, tam nie je."""
        left, top, width, height = self.MAP
        names = [(self.stage, *self.vpd_range, 0.86, True)]
        chosen_low, chosen_high = self.vpd_range
        for (name, low, high, _), row in zip(ZONES, (0.92, 0.80, 0.68, 0.46, 0.22)):
            # Zo zóny, ktorú prekrýva zvolená fáza, ostane na názov iba voľná časť
            high = min(high, low + 0.9)
            parts = [(low, min(high, chosen_low)), (max(low, chosen_high), high)]
            low, high = max(parts, key=lambda p: p[1] - p[0])
            if high - low > 0.15:
                names.append((name, low, high, row, False))
        taken = []
        for name, low, high, wanted, chosen in names:
            half, best = self._width(name) // 2 + self.THICK, None
            for row in range(8, 96, 4):
                y = round(row / 100 * height)
                temp = self._temp[1] - row / 100 * (self._temp[1] - self._temp[0])
                x = round((self.humidity_for(temp, (low + high) / 2) - self._hum)
                          / (100 - self._hum) * (width - 1))
                if not half < x < width - half or any(
                        abs(x - a) < half + b and abs(y - c) < 4 * self.HALF for a, b, c in taken):
                    continue
                hits = sum(abs(left + x - a) < half + 2 and abs(top + y - b) < 2 * self.HALF
                           for a, b in dots)
                cost = abs(row / 100 - wanted) + (0.5 + hits / 100 if hits else 0)
                if best is None or cost < best[0]:
                    best = cost, x, y
            if best:
                _, x, y = best
                taken.append((x, half, y))
                self._small(img, left + x, top + y - self.HALF, name,
                            GOAL_COLOR if chosen else (176, 190, 178), "c")

    def _values(self, img, i, value, high, low, name, other) -> None:
        """Teplota a vlhkosť vpravo; druhá hodnota je zo stanice, bez sondy priemer."""
        y, right, sign = self.ROWS[i], self.SIDE[1], ("°", "%")[i]
        self._icon(img, i, self.SIDE[0], y - self.ICON_UP)
        x = self._big(img, self.BIG_X, y, value)
        if value != "--":
            self._small(img, x, y + self.SIGN_Y, sign, self.PROBE, "l")
        self._small(img, right, y + self.OTHER_Y, other if other == "--" else other + sign,
                    obraz.STATION, "r")
        if i:
            self._markers(img)

    def _markers(self, img) -> None:
        if self._live is None:
            return
        draw, r = ImageDraw.Draw(img), self.THICK
        main = self._live.external or self._live.main
        points = [(main, ((3 * r, OUTLINE), (3 * r - 1, (255, 255, 255)),
                          *(((r + 1, OUTLINE),) if r > 1 else ()), (r, self.PROBE)))]
        if self._live.external:
            points.insert(0, (self._live.main, ((2 * r, OUTLINE), (2 * r - 1, obraz.STATION))))
        for p, rings in points:
            x, y = self._spot(p.temp_c, p.humidity)
            for size, color in rings:
                cut = 1 if size > 1 else 0
                draw.rectangle((x - size, y - size + cut, x + size, y + size - cut), fill=color)
                draw.rectangle((x - size + cut, y - size, x + size - cut, y + size), fill=color)

    def _footer(self, img, vpd, tone, *rest) -> None:
        super()._footer(img, None, tone, *rest)
        colors = self.VPD[tone]
        a, b = colors if isinstance(colors[0], tuple) else (
            mix(colors, (255, 255, 255), 0.55), colors)
        edge = 3 if self.THICK == 2 else 1
        look = ((a, mix(a, b, 0.5), b), (250, 255, 240), mix(b, (20, 40, 40), 0.6), OUTLINE, edge)
        x0, x1 = self.SIDE
        digits, _ = number(vpd, self.VPD_H, x1 - x0 + 1, look)
        img.paste(digits, ((x0 + x1 - digits.width) // 2 + edge, self.VPD_Y), digits)
        draw = ImageDraw.Draw(img)
        gauge(draw, x0, x1, self.GAUGE_Y, self.THICK * 2 + (self.THICK > 1), vpd,
              self.vpd_range, self.THICK - 1, self._leaf)
        self._stage(img, x0, x1, self.STAGE_Y, GOAL_COLOR)
        # Pri tejto teplote má vhodné VPD takáto vlhkosť
        text = "--"
        if self._live is not None:
            temp = (self._live.external or self._live.main).temp_c
            low, high = (self.humidity_for(temp, v) for v in reversed(self.vpd_range))
            low, high = max(0, math.ceil(low)), min(100, math.floor(high))
            text = f"{low}-{high}" if low <= high else "--"
        self._small(img, x0, self.ADVICE_Y, "VHODNÁ VLHKOSŤ", self.TITLE, "l")
        x = self._big(img, x0, self.ADVICE_Y + self.ADVICE_GAP, text, True)
        if text != "--":
            self._small(img, x, self.ADVICE_Y + self.ADVICE_GAP + self.SIGN_Y, "%",
                        GOAL_COLOR, "l")

    def _legend(self, img, both: bool) -> None:
        hours = HOURS.get(self.window, f"{self.window} HODÍN")
        rows = [("SONDA", self.PROBE)] if both else []
        rows.append(("STANICA", obraz.STATION if both else self.PROBE))
        draw, (x, y, step, size) = ImageDraw.Draw(img), self.LEGEND
        for i, (name, color) in enumerate(rows):
            row = y + i * step
            draw.rectangle((x, row, x + size + 1, row + size + 1), fill=OUTLINE)
            draw.rectangle((x + 1, row + 1, x + size, row + size), fill=color)
            text = f"{name}, {hours}" if i == 0 else name
            self._small(img, x + size + 5, row - self.LEGEND_UP, text, TICK, "l")


class Mapa(_Mapa, Fine):
    BOXES = ((3, 3, 326, 229), (330, 3, 476, 229))
    MAP, TEMP_X, HUM_Y, HALF = (7, 7, 282, 203), 320, 4, 4
    SIDE, ROWS, BIG_X = (340, 466), (129, 153), 357
    ICON_UP, SIGN_Y, OTHER_Y = -1, 0, 5
    VPD_H, VPD_Y, GAUGE_Y, STAGE_Y, ADVICE_Y, ADVICE_GAP = 48, 28, 94, 107, 188, 15
    LEGEND, LEGEND_UP, TITLE, PROBE = (15, 240, 14, 5), 1, LABEL, obraz.PROBE

    @classmethod
    def _frame(cls):
        img = super()._frame().copy()
        img.paste(art.gradient(150, 28, ((33, 58, 60), (25, 45, 50))), (9, 237))
        art.put(img, art.icon("vpd"), 340, 9)
        pismo.put_text(img, 360, 14, "VPD kPa", LABEL)
        draw = ImageDraw.Draw(img)
        for y in (122, 180):
            draw.line((340, y, 466, y), fill=(18, 30, 34))
            draw.line((340, y + 1, 466, y + 1), fill=(62, 92, 88))
        return img

    @staticmethod
    def _icon(img, i, x, y):
        art.put(img, art.icon(obraz.METRICS[i].icon), x, y)

    @staticmethod
    def _big(img, x, y, text, goal=False):
        colors = (GOAL_COLOR, GOAL_LOW) if goal else (obraz.PROBE, obraz.PROBE_LOW)
        return pismo.put_big(img, x, y, text, *colors) + 1


class MapaPixel(_Mapa, Original):
    BOXES = ((0, 0, 163, 113), (164, 0, 239, 113))
    MAP, TEMP_X, HUM_Y, HALF = (3, 3, 142, 99), 160, 3, 2
    SIDE, ROWS, BIG_X = (168, 235), (61, 75), 179
    ICON_UP, SIGN_Y, OTHER_Y = 0, 0, 3
    VPD_H, VPD_Y, GAUGE_Y, STAGE_Y, ADVICE_Y, ADVICE_GAP = 25, 12, 43, 49, 92, 8
    LEGEND, LEGEND_UP, TITLE, PROBE = (5, 118, 7, 3), 0, old.DIM, old.PROBE

    @classmethod
    def _frame(cls):
        img = super()._frame().copy()
        old._panel(img, *OLD_FOOT[0])
        old.sprite(img, old.LEAF, 168, 3)
        old.put_text(img, 179, 5, "VPD kPa", old.DIM)
        draw = ImageDraw.Draw(img)
        for y in (57, 87):
            draw.line((168, y, 235, y), fill=old.INK)
            draw.line((168, y + 1, 235, y + 1), fill=(48, 84, 76))
        return img

    @staticmethod
    def _icon(img, i, x, y):
        old.sprite(img, old.METRICS[i].icon, x, y)

    @staticmethod
    def _big(img, x, y, text, goal=False):
        return old.put_big(img, x, y, text, GOAL_COLOR if goal else old.PROBE)
