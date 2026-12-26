"""Obrázky a krajina boxmonu v plnom rozlíšení displeja.

Tvary sa nakreslia zväčšené a prevedú na celé body, takže majú hladký obrys,
no ostrú hranu ako ručne kreslená pixelová grafika. Každý obrázok sa kreslí iba
raz, potom sa už len vkladá.
"""
from __future__ import annotations

import functools
import math
import random

from PIL import Image, ImageChops, ImageDraw

W, SCENE_H = 480, 39
_B4 = ((0, 8, 2, 10), (12, 4, 14, 6), (3, 11, 1, 9), (15, 7, 13, 5))
BAYER = [[4 * _B4[y & 3][x & 3] + (0, 2, 3, 1)[(y >> 2 & 1) * 2 + (x >> 2 & 1)]
          for x in range(8)] for y in range(8)]


def dither(x: int, y: int, amount: float) -> bool:
    """Usporiadaný raster 8x8: s rastúcim amount je zapnutých viac bodov."""
    return amount * 64 > BAYER[y & 7][x & 7] + 0.5


def mix(a, b, amount: float) -> tuple[int, int, int]:
    return tuple(round(p + (q - p) * amount) for p, q in zip(a, b))


def gradient(width: int, height: int, colors, shift: int = 0) -> Image.Image:
    """Zvislý prechod s jemným rastrom; vzor sa vodorovne opakuje po 8 bodoch."""
    tile = Image.new("RGB", (8, height))
    px, last = tile.load(), len(colors) - 1
    shades = [mix(colors[i], colors[i + 1], k / 3) for i in range(last) for k in range(3)]
    shades.append(colors[-1])
    for y in range(height):
        t = y / max(1, height - 1) * (len(shades) - 1)
        i = min(len(shades) - 2, int(t))
        for x in range(8):
            px[x, y] = shades[i + dither(x, y + shift, t - i)]
    img = Image.new("RGB", (width, height))
    for x in range(0, width, 8):
        img.paste(tile, (x, 0))
    return img


class Pen:
    """Kreslí hladké tvary na celé body."""
    ZOOM = 6

    def __init__(self, img):
        self.img = img

    def _put(self, xs, ys, color, paint) -> None:
        z = self.ZOOM
        x0, y0 = math.floor(min(xs)) - 2, math.floor(min(ys)) - 2
        w, h = math.ceil(max(xs)) + 3 - x0, math.ceil(max(ys)) + 3 - y0
        mask = Image.new("L", (w * z, h * z))
        paint(ImageDraw.Draw(mask), lambda x, y: ((x - x0) * z, (y - y0) * z))
        mask = mask.resize((w, h), Image.BOX).point([255 * (v > 120) for v in range(256)])
        self.img.paste(color, (x0, y0), mask)

    def oval(self, x0, y0, x1, y1, color) -> None:
        self._put((x0, x1), (y0, y1), color,
                  lambda d, at: d.ellipse([*at(x0, y0), *at(x1, y1)], fill=255))

    def disc(self, x, y, r, color) -> None:
        self.oval(x - r, y - r, x + r, y + r, color)

    def shape(self, points, color) -> None:
        self._put([p[0] for p in points], [p[1] for p in points], color,
                  lambda d, at: d.polygon([at(*p) for p in points], fill=255))

    def line(self, points, width, color) -> None:
        def paint(d, at):
            path, r = [at(*p) for p in points], width * self.ZOOM / 2
            d.line(path, fill=255, width=round(2 * r), joint="curve")
            for x, y in path:
                d.ellipse((x - r, y - r, x + r, y + r), fill=255)
        xs, ys = [p[0] for p in points], [p[1] for p in points]
        self._put([min(xs) - width, max(xs) + width], [min(ys) - width, max(ys) + width],
                  color, paint)

    def box(self, x0, y0, x1, y1, r, color) -> None:
        self._put((x0, x1), (y0, y1), color, lambda d, at: d.rounded_rectangle(
            [*at(x0, y0), *at(x1, y1)], r * self.ZOOM, fill=255))


def arc(cx, cy, rx, ry, start, end, steps: int = 14):
    return [(cx + rx * math.cos(math.radians(start + (end - start) * i / steps)),
             cy + ry * math.sin(math.radians(start + (end - start) * i / steps)))
            for i in range(steps + 1)]


def art(width: int, height: int):
    """Funkcia nakreslí obrázok na priehľadné plátno, výsledok sa zapamätá."""
    def wrap(paint):
        @functools.lru_cache(maxsize=16)
        def cached(*args):
            img = Image.new("RGBA", (width, height))
            paint(Pen(img), *args)
            return img
        return cached
    return wrap


def put(img, sprite, x: int, y: int) -> None:
    img.paste(sprite, (x, y), sprite)


# --------------------------------------------------------------------------
# Ikony
# --------------------------------------------------------------------------
_EDGE = (24, 40, 42)


@art(18, 22)
def icon(pen, kind: str) -> None:
    white = (248, 242, 226)
    if kind == "temperature":
        for e, color in ((1, _EDGE), (0, white)):
            pen.line([(8, 4), (8, 13)], 4 + 2 * e, color)
            pen.disc(8, 15, 4 + e, color)
        pen.line([(8, 8), (8, 14)], 2, (226, 112, 96))
        pen.disc(8, 15, 2.9, (226, 112, 96))
        pen.disc(7, 14, 0.8, (255, 214, 200))
    elif kind == "humidity":
        for e, color in ((1, _EDGE), (0, (112, 182, 216))):
            pen.shape([(8, 2 - e), (12 + e, 10), (4 - e, 10)], color)
            pen.disc(8, 13, 4.7 + e, color)
        pen.line(arc(8, 13, 2.8, 2.8, 110, 180), 1.2, white)
    else:
        for e, color in ((1, _EDGE), (0, (134, 190, 108))):
            pen.shape(arc(4, 4, 11 + e, 11 + e, 0, 90) + arc(15, 15, 11.5 + e, 11.5 + e, 180, 270),
                      color)
        pen.line([(3, 18), (12, 7)], 1.1, _EDGE)


@art(14, 13)
def heart(pen, full: bool) -> None:
    for e, color in ((1, (52, 32, 32)), (0, (232, 110, 104) if full else (92, 64, 56))):
        pen.disc(4.2, 4.3, 2.7 + e, color)
        pen.disc(8.8, 4.3, 2.7 + e, color)
        pen.shape([(1.8 - e, 5.5), (11.2 + e, 5.5), (6.5, 10.5 + e)], color)
    if full:
        ImageDraw.Draw(pen.img).point([(3, 4), (4, 3)], fill=(255, 206, 196))


@art(9, 8)
def arrow(pen, up: bool) -> None:
    if up:
        pen.shape([(1, 6), (4.5, 1), (8, 6)], (236, 146, 118))
    else:
        pen.shape([(1, 2), (8, 2), (4.5, 7)], (126, 184, 214))


# --------------------------------------------------------------------------
# Žabka a jej výbava
# --------------------------------------------------------------------------
FROG_X, FROG_Y = 4, 4  # kde na plátne žabka začína


@art(50, 42)
def frog(pen, pose: str) -> None:
    edge, green, light, back = (44, 92, 70), (108, 176, 104), (158, 212, 128), (76, 142, 92)
    x, y, jump = FROG_X, FROG_Y, pose == "jump"
    legs = ([(-1, 16, 11, 34), (29, 16, 41, 34)] if jump else [(-1, 18, 13, 30), (27, 18, 41, 30)])
    parts = [*legs, (4, 9, 36, 30), (2, 5, 38, 23), (4, 0, 17, 13), (23, 0, 36, 13)]
    for a, b, c, d in parts:
        pen.oval(x + a - 1, y + b - 1, x + c + 1, y + d + 1, edge)
    for i, (a, b, c, d) in enumerate(parts):
        pen.oval(x + a, y + b, x + c, y + d, back if i < 2 else green)
    pen.oval(x + 11, y + 17, x + 29, y + 31, (248, 236, 196))
    pen.oval(x + 3, y + 7, x + 37, y + 22.5, green)
    pen.oval(x + 8, y + 8, x + 32, y + 13, light)
    pen.oval(x + 9, y + 9.5, x + 31, y + 16, green)
    for eye, look in ((10.5, 0.6), (29.5, -0.6)):
        if pose == "blink":
            pen.line(arc(x + eye, y + 5, 3.6, 3, 20, 160), 1.3, edge)
            continue
        pen.disc(x + eye, y + 6.5, 4.6, (255, 252, 240))
        pen.disc(x + eye + look, y + 7, 2.9, (40, 44, 54))
        pen.disc(x + eye - 1, y + 5.6, 1, (255, 252, 240))
    if jump:
        pen.oval(x + 15, y + 15, x + 25, y + 20.5, edge)
        pen.oval(x + 16.5, y + 17, x + 23.5, y + 20, (232, 130, 120))
    else:
        pen.line(arc(x + 20, y + 13, 9, 5.6, 25, 155), 1.2, edge)
    for a in (6.5, 33.5):
        pen.oval(x + a - 2, y + 15, x + a + 2.4, y + 17.6, (244, 164, 156))
    for a in (3, 37) if jump else (3, 10, 30, 37):
        down = 4 if jump else 0
        pen.oval(x + a - 3, y + 27.5 + down, x + a + 3, y + 31.2 + down, edge)
        pen.oval(x + a - 2, y + 28 + down, x + a + 2, y + 30.2 + down, light)


@art(50, 24)
def glasses(pen) -> None:
    dark, x = (36, 34, 46), FROG_X
    pen.line([(x + 3, 9), (x + 37, 9)], 1.8, dark)
    for eye in (10.5, 29.5):
        pen.box(x + eye - 6.5, 7, x + eye + 6.5, 16, 3.5, dark)
        pen.line([(x + eye - 3, 13), (x + eye + 1, 9)], 1.3, (124, 168, 190))


@art(10, 12)
def sweat(pen) -> None:
    for e, color in ((1, (52, 96, 130)), (0, (164, 220, 240))):
        pen.shape([(5, 1.5 - e), (7.4 + e, 6), (2.6 - e, 6)], color)
        pen.disc(5, 7, 2.6 + e, color)


@art(58, 18)
def umbrella(pen) -> None:
    edge = (40, 84, 60)
    for e, color in ((1, edge), (0, (112, 180, 98))):
        pen.shape(arc(29, 15, 26 + e, 12.5 + e, 180, 360) + [(55 + e, 16 + e), (3 - e, 16 + e)],
                  color)
    pen.shape(arc(29, 12, 20, 8, 180, 360), (146, 206, 118))
    for x in (12, 21, 29, 37, 46):
        pen.line([(29, 3), (x, 15)], 1, (84, 148, 84))
    pen.line([(29, 3), (32, 0.6)], 1.8, edge)
    draw = ImageDraw.Draw(pen.img)
    for x in range(6, 54, 8):  # zúbkovaný okraj
        draw.polygon([(x, 18), (x + 4, 15), (x + 8, 18)], fill=(0, 0, 0, 0))


@art(20, 20)
def tumbleweed(pen, turn: int) -> None:
    pen.disc(10, 10, 8.4, (112, 76, 52))
    pen.disc(10, 10, 7.2, (186, 136, 82))
    for i in range(5):
        a = turn * 0.35 + i * 1.257
        pen.line([(10 + 6.4 * math.cos(a), 10 + 6.4 * math.sin(a)),
                  (10 + 2 * math.cos(a + 1.5), 10 + 2 * math.sin(a + 1.5)),
                  (10 + 6.4 * math.cos(a + 2.4), 10 + 6.4 * math.sin(a + 2.4))], 1.2,
                 (132, 90, 58) if i % 2 else (222, 178, 116))


@art(48, 22)
def cloud(pen) -> None:
    for drop, color in ((1.6, (196, 216, 208)), (0, (244, 248, 236))):
        for x, y, r in ((9, 11, 6), (18, 8, 7.5), (28, 10, 6.5), (36, 13, 4)):
            pen.disc(x, y + drop, r, color)


# --------------------------------------------------------------------------
# Krajiny
# --------------------------------------------------------------------------
def _hill(img, height, color, edge) -> None:
    draw = ImageDraw.Draw(img)
    for x in range(W):
        top = round(height(x))
        draw.line((x, top, x, SCENE_H), fill=color)
        draw.point((x, top), fill=edge)


def _grass(img, colors, seed: int, count: int = 280, tallest: int = 7) -> None:
    rng, draw = random.Random(seed), ImageDraw.Draw(img)
    for _ in range(count):
        x, h = rng.randrange(W), rng.randint(3, tallest)
        draw.line((x, SCENE_H - 1, x + rng.choice((-1, 0, 0, 1)), SCENE_H - 1 - h),
                  fill=rng.choice(colors))


def _fern(pen, x, height, dark, light) -> None:
    for i in range(5):
        a = (i - 2) * 0.4
        tip = x + math.sin(a) * height * 0.8, SCENE_H - math.cos(a) * height
        bend = x + (tip[0] - x) * 0.35, SCENE_H - (SCENE_H - tip[1]) * 0.65
        pen.line([(x, SCENE_H), bend, tip], 1.5, dark if i % 2 else light)


def _flower(pen, x, height, petal) -> None:
    y, stem = SCENE_H - 1, (62, 118, 84)
    pen.line([(x, y), (x + 0.5, y - height)], 1.1, stem)
    pen.line([(x, y - height * 0.35), (x + 3, y - height * 0.6)], 1.6, stem)
    for a in range(-90, 270, 72):
        pen.disc(x + 0.5 + 2.5 * math.cos(math.radians(a)),
                 y - height + 2.5 * math.sin(math.radians(a)), 1.7, petal)
    pen.disc(x + 0.5, y - height, 1.5, (255, 246, 214))


def _mushroom(pen, x) -> None:
    y, edge = SCENE_H, (94, 60, 56)
    pen.line([(x, y - 2), (x, y - 7)], 5.5, edge)
    pen.line([(x, y - 2), (x, y - 7)], 4, (244, 226, 196))
    pen.shape(arc(x, y - 6, 9, 8.5, 180, 360), edge)
    pen.shape(arc(x, y - 7, 7.6, 6.8, 180, 360), (214, 100, 92))
    for a, b, r in ((-3, -10, 1.3), (2, -11.4, 1.1), (4, -8.6, 1)):
        pen.disc(x + a, y + b, r, (255, 240, 224))


def _cactus(pen, x, height) -> None:
    y = SCENE_H
    for e, body in ((1, (48, 88, 68)), (0, (106, 164, 98))):
        pen.line([(x, y), (x, y - height + 3)], 6 + 2 * e, body)
        if height > 14:
            pen.line([(x, y - 8), (x - 7, y - 10), (x - 7, y - 15)], 3.4 + 2 * e, body)
            pen.line([(x, y - 11), (x + 7, y - 13), (x + 7, y - 19)], 3.4 + 2 * e, body)
    pen.line([(x - 1.2, y), (x - 1.2, y - height + 4)], 1, (156, 206, 126))
    if height > 14:
        pen.disc(x, y - height, 1.8, (244, 160, 160))


def _meadow(img) -> None:
    pen = Pen(img)
    _hill(img, lambda x: 22 - 6 * math.sin(x / 52 + .6) - 3 * math.sin(x / 23),
          (108, 166, 132), (140, 190, 146))
    _hill(img, lambda x: 29 - 3 * math.sin(x / 38 + 2), (80, 142, 98), (120, 178, 112))
    _grass(img, ((62, 118, 84), (104, 166, 100), (140, 192, 116)), 1)
    for x, h in ((8, 14), (462, 15), (436, 11)):
        _fern(pen, x, h, (62, 118, 84), (132, 186, 112))
    _mushroom(pen, 418)
    for x, h, color in ((384, 11, (244, 206, 120)), (396, 13, (240, 170, 176)),
                        (474, 11, (244, 206, 120)), (356, 9, (206, 188, 232))):
        _flower(pen, x, h, color)


def _desert(img) -> None:
    pen, draw = Pen(img), ImageDraw.Draw(img)
    for left, right, top in ((262, 316, 13), (330, 356, 18), (420, 468, 14)):  # stolové hory
        pen.shape([(left, top), (right, top), (right + 9, 39), (left - 9, 39)], (186, 104, 84))
        for y in range(top + 5, 34, 6):
            draw.line((left - 4, y, right + 4, y), fill=(160, 84, 76))
        draw.line((left + 1, top, right - 1, top), fill=(226, 146, 108))
    _hill(img, lambda x: 25 - 5 * math.sin(x / 54 + 1) - 2 * math.sin(x / 22),
          (212, 150, 98), (236, 186, 126))
    _hill(img, lambda x: 31 - 3 * math.sin(x / 36 + 3), (234, 184, 118), (252, 218, 154))
    for x in range(W):  # vlnky v piesku
        if (x + round(4 * math.sin(x / 18))) % 13 < 7:
            draw.point((x, 36 - round(1.4 * math.sin(x / 9))), fill=(212, 154, 98))
    for x, h in ((9, 13), (440, 24), (468, 12), (392, 10)):
        _cactus(pen, x, h)


def _storm(img) -> None:
    pen, draw = Pen(img), ImageDraw.Draw(img)
    _hill(img, lambda x: 22 - 6 * math.sin(x / 52 + .6) - 3 * math.sin(x / 23),
          (66, 104, 104), (86, 126, 120))
    _hill(img, lambda x: 29 - 3 * math.sin(x / 38 + 2), (50, 94, 84), (78, 124, 100))
    _grass(img, ((38, 76, 70), (68, 116, 90), (92, 142, 104)), 1)
    for a, b in ((190, 234), (300, 330), (366, 406)):  # kaluže
        pen.oval(a, 33, b, 38, (108, 146, 168))
        draw.line((a + 8, 35, b - 12, 35), fill=(166, 200, 214))
    for x, h in ((8, 14), (462, 15), (436, 11)):
        _fern(pen, x, h, (38, 76, 70), (84, 134, 98))


def _clouds(img) -> None:
    pen, rng = Pen(img), random.Random(3)
    for drop, color in ((3, (58, 66, 88)), (0, (92, 102, 124)), (-4, (122, 134, 152))):
        for x in range(-10, W + 20, 22):
            pen.disc(x + rng.randint(-5, 5), rng.randint(-3, 1) + drop, rng.randint(9, 12), color)


SKY = {"meadow": (((86, 146, 162), (150, 196, 188), (214, 224, 190)),
                  ((20, 26, 52), (38, 48, 84), (62, 76, 112))),
       "desert": (((224, 140, 104), (246, 190, 130), (254, 226, 168)),
                  ((36, 26, 62), (72, 44, 86), (122, 70, 98))),
       "storm": (((92, 104, 122), (118, 132, 144), (146, 160, 164)),
                 ((22, 24, 40), (38, 44, 64), (56, 66, 86)))}


@functools.lru_cache(maxsize=6)
def _land(kind: str, day: bool) -> Image.Image:
    img = gradient(W, SCENE_H, SKY[kind][not day])
    pen, draw = Pen(img), ImageDraw.Draw(img)
    if kind != "storm":
        if day:
            pen.disc(20, 12, 8, (250, 226, 150))
            pen.disc(20, 12, 6, (255, 244, 200))
        else:
            rng = random.Random(9)
            for _ in range(46):
                draw.point((rng.randrange(W), rng.randrange(18)),
                           fill=rng.choice([(150, 156, 190), (110, 118, 160), (236, 232, 214)]))
            moon = Image.new("RGBA", (W, SCENE_H))
            Pen(moon).disc(20, 12, 8, (250, 236, 196))
            Pen(moon).disc(24, 10, 7, (0, 0, 0, 0))
            put(img, moon, 0, 0)
    ground = Image.new("RGBA", (W, SCENE_H))
    {"meadow": _meadow, "desert": _desert, "storm": _storm}[kind](ground)
    if not day:
        shade = Image.new("RGB", ground.size, (104, 116, 176))
        dark = ImageChops.multiply(ground.convert("RGB"), shade)
        dark.putalpha(ground.getchannel("A"))
        ground = dark
    img.paste(ground, (0, 0), ground)
    if kind == "storm":
        cover = Image.new("RGBA", (W, SCENE_H))
        _clouds(cover)
        if not day:
            alpha = cover.getchannel("A")
            cover = ImageChops.multiply(cover.convert("RGB"),
                                        Image.new("RGB", cover.size, (120, 126, 170)))
            cover.putalpha(alpha)
        img.paste(cover, (0, 0), cover)
    return img


@functools.lru_cache(maxsize=6)
def scenery(kind: str, level: int) -> Image.Image:
    """Krajina pre svetlo 0 (noc) až 16 (deň)."""
    if level in (0, 16):
        return _land(kind, level == 16)
    return Image.blend(_land(kind, False), _land(kind, True), level / 16)


@functools.lru_cache(maxsize=1)
def _front_field() -> Image.Image:
    field = Image.new("L", (W, SCENE_H))
    px = field.load()
    for y in range(SCENE_H):
        for x in range(W):
            fine = (BAYER[y & 7][x & 7] * 0.7 + BAYER[y >> 3 & 7][x >> 3 & 7] * 0.3) / 64
            px[x, y] = min(63, int(64 * (fine + 0.8 * (1 - x / W)) / 1.8))
    return field


@functools.lru_cache(maxsize=4)
def front(level: int) -> Image.Image:
    """Maska prelínania 0 až 64: nové počasie sa rozplýva sprava doľava."""
    return _front_field().point([255 * (v < level) for v in range(256)])
