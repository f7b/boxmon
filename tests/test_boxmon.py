"""Testy bez hardvéru: python3 -m pytest tests"""
import asyncio
import json
import math
import re
import time
import os
import signal
import struct
import sys
import types
from pathlib import Path

import pytest
from PIL import Image

ROOT = Path(__file__).resolve().parent.parent
sys.path.insert(0, str(ROOT))
import obraz as ui  # noqa: E402
import boxmon as app  # noqa: E402
import konzola  # noqa: E402
import kulisy  # noqa: E402
import pismo  # noqa: E402

MAC = "AA:BB:CC:DD:EE:FF"


def frame(t1=390, h1=928, t2=346, h2=1008, mv=4500, counter=100, mac=MAC):
    return bytes.fromhex(mac.replace(":", ""))[::-1] + struct.pack(
        "<HhhhhI", mv, t1, h1, t2, h2, counter)


def test_decode():
    r = app.decode(frame(), MAC)
    assert (r.main.temp_c, r.main.humidity) == (24.375, 58)
    assert (r.external.temp_c, r.external.humidity) == (21.625, 63)
    assert (r.battery_v, r.battery_pct, r.counter) == (4.5, 80, 100)
    assert r.main.vpd_kpa == pytest.approx(1.28, abs=0.01)


def test_negative_and_missing_probe():
    r = app.decode(frame(t1=-198, t2=-1, h2=-1), MAC)
    assert r.main.temp_c == -12.375 and r.external is None


@pytest.mark.parametrize("bad", [
    b"", frame()[:-1], frame() + bytes(20), frame(mac="11:22:33:44:55:66"),
    frame(t1=32767), frame(h1=2000), frame(t1=-1), os.urandom(22)])
def test_rejects_bad_frames(bad):
    assert app.decode(bad, MAC) is None


def test_decoder_picks_changed_frame():
    d = app.Decoder(MAC)
    assert d.feed("11:22:33:44:55:66", {0x19: frame()}) is None
    old_button = frame(counter=50)
    assert d.feed(MAC, {0x19: frame(counter=100), 0x8019: old_button}).counter == 100
    assert d.feed(MAC, {0x19: frame(counter=100), 0x8019: old_button}) is None
    # po výmene batérií počítadlo začína znova
    assert d.feed(MAC, {0x19: frame(counter=3), 0x8019: old_button}).counter == 3


NOW = 1_800_000_000.0


def samples(minutes, ext=True):
    return [app.Sample(NOW - 60 * m, app.Probe(20 + m / 100, 50),
                       app.Probe(18, 60) if ext else None) for m in minutes]


def draw(reading, age, data, **kw):
    return app.Dashboard(24).render(reading, age, 300, data, NOW, **kw)


def test_stale_values_are_hidden():
    a, b = app.decode(frame(), MAC), app.decode(frame(t1=100, h1=300), MAC)
    data = samples(range(60, -1, -1))
    assert draw(a, 1, data).size == (480, 320)
    assert draw(a, 1, data).tobytes() != draw(b, 1, data).tobytes()
    assert draw(a, 400, data).tobytes() == draw(b, 400, data).tobytes()


def test_values_left_charts_right():
    r = app.decode(frame(), MAC)
    empty, full = draw(r, 1, []), draw(r, 1, samples(range(60, -1, -1)))
    top, bottom, split = ui.HEAD, ui.SCENE_Y, ui.PLOT_X - 1
    changed = app.ImageChops.difference(empty, full).crop((split, top, 480, bottom))
    assert changed.getbbox() and full.size == (480, 320)


def test_full_resolution():
    img = draw(app.decode(frame(), MAC), 1, samples(range(60, -1, -1)))
    assert img.size == (480, 320) and img.mode == "RGB"
    doubled = img.resize((240, 160), Image.NEAREST).resize((480, 320), Image.NEAREST)
    assert doubled.tobytes() != img.tobytes()


def test_stats_cover_only_visible_window():
    temp = ui.METRICS[0]
    data = samples([90, 60, 30, 0])  # 20,9  20,6  20,3  20,0 °C
    assert ui.stats(data, "main", temp, NOW, 1) == pytest.approx((20.0, 20.6, 20.3))
    assert ui.stats(samples([0], ext=False), "external", temp, NOW, 1) is None


def test_current_value_counts_into_extremes(monkeypatch):
    texts, original = [], ui.put_text
    monkeypatch.setattr(ui, "put_text", lambda img, x, y, text, *a, **kw: (
        texts.append(text), original(img, x, y, text, *a, **kw))[1])
    draw(app.decode(frame(t1=480), MAC), 1, samples([2, 1, 0]))
    assert texts[texts.index("ZATIAĽ BEZ MERANÍ") if "ZATIAĽ BEZ MERANÍ" in texts
                 else texts.index("NAŽIVO") + 1] == "30,0"


def test_font_is_well_formed():
    for char in "ABCDEFGHIJKLMNOPQRSTUVWXYZÁÄČĎÉÍĹĽŇÓÔŔŠŤÚÝŽka0123456789,.:-!?/%°":
        points, width = pismo._glyph(char)
        assert min(x for x, _ in points) >= -1 and max(x for x, _ in points) == width - 1, char
        assert -3 <= min(y for _, y in points) and max(y for _, y in points) <= 11, char
    shapes = [pismo._glyph(c)[0] for c in "ABCDEFGHIJKLMNOPQRSTUVWXYZ0123456789"]
    assert len(set(shapes)) >= len(shapes) - 1  # rovnaké smú byť iba O a nula
    for char in "0123456789":
        assert pismo._big_image(char, (255, 0, 0), (9, 9, 9), (0, 0, 0)).size == (
            pismo.big_width(char) + 5, pismo.BIG_H + 6)


def test_all_states_have_glyphs_and_fit():
    good, probe = app.decode(frame(), MAC), app.Probe
    states = [(good, 1, {}), (good, 130, {}), (good, 9000, {}), (None, 0, {}),
              (good, 1, {"ble_error": True}), (good, 1, {"demo": True}),
              (app.Reading(probe(-39.9, 100), probe(-39.9, 100), 3.3, 1), 1, {}),
              (app.Reading(probe(84.9, 0), None, None, 1), 1, {})]
    for reading, age, kw in states:
        for beat in (0, 1, 10, 20, 46, 47, 200, 383):
            draw(reading, age, [], beat=beat, **kw)


def test_net_is_regular():
    """Bodky sú na riadkoch osi a na stĺpcoch s časom, inde nič."""
    img = Image.new("RGB", (ui.PLOT_W, ui.PLOT_H))
    ui.net(img.load(), [6, 30], [100], ui.PLOT_W, 3, 50)
    px = img.load()
    lit = {(x, y) for x in range(img.width) for y in range(img.height) if px[x, y] != (0, 0, 0)}
    assert lit == ({(x, y) for y in (6, 30) for x in range(0, ui.PLOT_W, 4)}
                   | {(100, y) for y in range(3, 50, 4)})


def test_axis_labels_are_evenly_spaced():
    assert ui.labelled([80, 64, 48, 32], 12) == 1
    assert ui.labelled([38, 31, 25, 18], 7) == 2  # vynechá sa každé druhé, nie náhodné
    assert ui.labelled([], 12) == ui.labelled([20], 12) == 1


def test_left_panel_columns_do_not_touch():
    for temp in range(-399, 850):  # -39,9 až 84,9 °C
        text = ui.num(temp / 10, 1)
        assert ui.VALUE_X + pismo.big_width(text) < ui.arrow_x(text)
        assert ui.SMALL_RIGHT - ui.text_width(text) >= ui.arrow_x(text) + 9


def test_frog_mood():
    d = ui.Dashboard(24, (0.4, 1.6))
    def mood(t, h): return d.mood(app.Reading(app.Probe(20, 50), app.Probe(t, h), 4, 1), False)[0]
    assert (mood(22, 95), mood(22, 70), mood(30, 40)) == ("wet", "fine", "dry")
    assert d.mood(None, False)[0] == d.mood(None, True)[0] == "sleep"


def humid(vpd):
    p = app.Probe(25, 100 * (1 - vpd / app.Probe(25, 0).vpd_kpa))
    return app.Reading(app.Probe(22, 50), p, 4.5, 1)


def test_weather_follows_vpd():
    d = ui.Dashboard(2, (0.4, 1.6))
    assert d.weather(1.0) == 0 and d.weather(0.1) == -1 and d.weather(2.5) == 1
    assert d.weather(0.4) == pytest.approx(-0.5) and d.weather(1.6) == pytest.approx(0.5)
    line = [d.weather(v / 100) for v in range(0, 300)]
    assert line == sorted(line) and max(b - a for a, b in zip(line, line[1:])) < 0.05


def test_weather_changes_smoothly():
    d, beat, path = ui.Dashboard(2), 0, []
    for vpd, count in ((0.1, 3), (2.5, 130), (1.0, 70)):
        for _ in range(count):
            d.render(humid(vpd), 1, 300, [], NOW, beat=beat)
            path.append(d.climate)
            beat += 1
    assert path[0] == -1 and max(path) == 1 and path[-1] == 0 and not d.lively
    assert max(abs(b - a) for a, b in zip(path, path[1:])) <= 1 / 60 + 1e-9
    for a, b in zip(range(0, 64), range(1, 65)):  # maska len pribúda, nič nepreblikne
        old, new = kulisy.front(a).tobytes(), kulisy.front(b).tobytes()
        assert all(x & ~y & 255 == 0 for x, y in zip(old, new))
    assert not kulisy.front(0).getbbox() and kulisy.front(64).getextrema() == (255, 255)


def test_lightning_is_rare():
    d, flashes = ui.Dashboard(2), []
    for beat in range(200):
        img = d.render(humid(0.05), 1, 300, [], NOW, beat=beat)
        strip = img.crop((0, ui.SCENE_Y, 480, 320)).convert("L")
        flashes.append(sum(strip.resize((1, 1), Image.BOX).tobytes()))
    base = sorted(flashes)[100]
    assert 1 <= sum(v > base + 20 for v in flashes) <= 5  # za 50 sekúnd


def test_clock_and_sync_state(monkeypatch):
    shown = []
    for name in ("put_text", "put_big"):
        original = getattr(ui, name)
        monkeypatch.setattr(ui, name, lambda img, x, y, text, *a, _f=original, **kw: (
            shown.append(text), _f(img, x, y, text, *a, **kw))[1])
    noon = app.time.mktime((2026, 1, 15, 18, 5, 0, 0, 0, -1))
    for synced, beat, expected in ((True, 16, "15.01.26"), (None, 16, "15.01.26"),
                                   (False, 0, "15.01.26"), (False, 16, "BEZ NTP")):
        shown.clear()
        ui.Dashboard(2).render(None, 0, 300, [], noon, synced=synced, beat=beat)
        assert "18" in shown and "05" in shown and expected in shown


def test_date_fits_next_to_clock():
    widest = max(ui.text_width(f"{d:02d}.{m:02d}.{y:02d}") for d in range(1, 32)
                 for m in range(1, 13) for y in range(100))
    assert ui.CLOCK_DATE_X + widest <= ui.LEFT_W - 4
    assert ui.CLOCK_DATE_X >= 8 + pismo.big_width("20:00") + 2


def test_clock_synced_reads_kernel(monkeypatch):
    assert app.clock_synced() in (True, False, None)
    import ctypes
    for state, expected in ((0, True), (5, False), (-1, None)):
        monkeypatch.setattr(ctypes, "CDLL", lambda _, s=state: types.SimpleNamespace(
            adjtimex=lambda buffer: s))
        assert app.clock_synced() is expected


def test_animation_changes_only_scene():
    d, r = ui.Dashboard(24), app.decode(frame(), MAC)
    data = samples(range(60, -1, -1))
    a, b = (d.render(r, 1, 300, data, NOW, beat=n) for n in (18, 20))
    box = app.ImageChops.difference(a, b).getbbox()
    assert box and box[1] >= ui.CLOCK_Y  # hodiny a krajina


@pytest.mark.parametrize("low,high,metric", [
    (21, 26, 0), (24, 24, 0), (-12.4, -5.6, 0), (99, 100, 1), (0, 100, 1), (0, 0.01, 2)])
def test_axis(low, high, metric):
    bottom, top, step = ui.axis(low, high, ui.METRICS[metric])
    assert bottom <= low and top >= high
    assert ui.METRICS[metric].floor <= bottom and top <= ui.METRICS[metric].ceil
    assert 1 <= round((top - bottom) / step) <= 5


def test_every_minute_has_its_own_column():
    data = [app.Sample(NOW - 60 * m, app.Probe(20 + m % 2, 50), None) for m in range(120, -1, -1)]
    line = ui.columns(data, "main", ui.METRICS[0], NOW, 2)
    assert sum(v in (20, 21) for v in line.values()) >= 121  # nič sa nespriemerovalo


def test_no_minute_is_skipped(monkeypatch):
    clock, h = Clock(monkeypatch), app.History(None, MAC)
    r = app.decode(frame(), MAC)
    for _ in range(1000):  # stanica vysiela nepravidelne voči minútam
        h.add(r)
        clock.go(7.3)
    minutes = [int(s.t // 60) for s in h.own]
    assert minutes == list(range(minutes[0], minutes[-1] + 1)) and len(minutes) > 120


def test_window_grows_and_gap_breaks_line():
    assert ui.pick_window([], NOW, 24) == 1
    assert ui.pick_window(samples([90, 0]), NOW, 24) == 2
    assert ui.pick_window(samples([150, 0]), NOW, 24) == 3
    assert ui.pick_window(samples([5000, 0]), NOW, 24) == 24
    line = ui.columns(samples([*range(600, 400, -1), *range(100, -1, -1)]),
                      "main", ui.METRICS[0], NOW, 24)
    holes = [x for x in range(min(line), max(line)) if x not in line]
    assert holes and holes == list(range(holes[0], holes[-1] + 1))
    short = ui.columns(samples([30, 20, 10, 0]), "main", ui.METRICS[0], NOW, 1)
    assert sorted(short) == list(range(min(short), ui.PLOT_W))


@pytest.mark.parametrize("w", ui.WINDOWS)
def test_all_windows_render(w):
    ui.Dashboard(w).render(None, 0, 300, samples(range(w * 60, -1, -7)), NOW)


EXPORT = """\ufeffTimestamp(1 min),Built-in Temperature(℃),Built-in Humidity(%),Built-in VPD(kPa),Probe Temperature(℃),Probe Humidity(%),Probe VPD(kPa)
2026/01/15 00:00:00,25,50,1.58,20,70,0.7
2026/01/15 00:01:00,25,50,1.58,,,
nezmysel,1,2,3,4,5,6
2026/01/15 00:02:00,999,50,1.58,20,70,0.7
"""


def test_read_export(tmp_path):
    path = tmp_path / "e.csv"
    path.write_text(EXPORT, encoding="utf-8")
    a, b = app.read_export(str(path))
    assert (a.main, a.external, b.external) == (app.Probe(25, 50), app.Probe(20, 70), None)
    assert b.t - a.t == 60 and app.time.localtime(a.t)[:5] == (2026, 1, 15, 0, 0)
    path.write_text(EXPORT.replace("℃", "℉").replace(",25,", ",77,"), encoding="utf-8")
    assert app.read_export(str(path))[0].main.temp_c == pytest.approx(25)
    path.write_text("a,b\n1,2\n", encoding="utf-8")
    with pytest.raises(app.ConfigError):
        app.read_export(str(path))


def test_import_command(tmp_path, capsys):
    now = app.time.time()
    lines = [EXPORT.splitlines()[0]] + [
        app.time.strftime("%Y/%m/%d %H:%M:00", app.time.localtime(now - 60 * m))
        + ",25,50,1.58,20,70,0.7" for m in range(2000, 0, -1)]
    (tmp_path / "e.csv").write_text("\n".join(lines), encoding="utf-8")
    config = tmp_path / "c.ini"
    config.write_text((ROOT / "config.ini").read_text(encoding="utf-8")
                      .replace("mac =", "mac = " + MAC), encoding="utf-8")
    command = ["-c", str(config), "import", str(tmp_path / "e.csv"), "--priecinok", str(tmp_path)]
    assert app.main(command) == 0
    assert len(app.History(str(tmp_path / "historia.csv"), MAC).stored) == 2000
    assert app.main(command) == 0  # druhý import nič nezdvojí
    assert "pribudlo 0" in capsys.readouterr().out


class Clock:
    def __init__(self, monkeypatch):
        self.mono, self.wall = 1000.0, NOW
        monkeypatch.setattr(app, "time", types.SimpleNamespace(
            time=lambda: self.wall, monotonic=lambda: self.mono, tzset=time.tzset))

    def go(self, seconds):
        self.mono += seconds
        self.wall += seconds


def test_history_saves_loads_and_trims(monkeypatch, tmp_path):
    clock, path = Clock(monkeypatch), str(tmp_path / "h.csv")
    h = app.History(path, MAC, 1)
    r = app.decode(frame(t2=-1, h2=-1), MAC)
    for _ in range(180):
        h.add(r)
        clock.go(30)
        h.tick()
    assert len(h.own) == 60
    h.save()
    with open(path, "a") as f:
        f.write("nezmysel\nnan;1;2;;\n1;999;5;;\n")
    again = app.History(path, MAC, 1)
    assert len(again.stored) == 60 and again.stored[0].external is None
    assert app.History(path, "11:22:33:44:55:66", 1).stored == []


def test_history_survives_clock_jump(monkeypatch, tmp_path):
    clock, path = Clock(monkeypatch), str(tmp_path / "h.csv")
    r = app.decode(frame(), MAC)
    first = app.History(path, MAC, 24)
    first.add(r)
    first.save()
    # reštart po hodine, hodiny však meškajú a až neskôr sa zosynchronizujú
    clock.go(10)
    h = app.History(path, MAC, 24)
    h.add(r)
    clock.go(60)
    clock.wall += 3600
    h.tick()
    old, new = h.visible()
    assert old.t == NOW and new.t == pytest.approx(NOW + 3610)


@pytest.fixture
def hw(monkeypatch):
    log = []
    pins = {}
    gpio = types.SimpleNamespace(
        gpiochip_open=lambda n: 7, gpiochip_close=lambda h: log.append("chip closed"),
        gpio_claim_output=lambda h, p, v: pins.__setitem__(p, v),
        gpio_write=lambda h, p, v: pins.__setitem__(p, v))

    class Spi:
        def open(self, bus, cs): log.append(("open", bus, cs))
        def writebytes(self, d): log.append((pins[24], bytes(d)))
        writebytes2 = writebytes
        def close(self): log.append("spi closed")

    monkeypatch.setitem(sys.modules, "lgpio", gpio)
    monkeypatch.setitem(sys.modules, "spidev", types.SimpleNamespace(SpiDev=Spi))
    return log, pins


@pytest.mark.parametrize("name", app.PANELS)
def test_spi_panels(hw, name, monkeypatch):
    log, pins = hw
    monkeypatch.setattr(app.time, "sleep", lambda s: None)
    panel = app.SpiPanel(app.PANELS[name])
    assert pins[25] == 1 and (0, b"\x00\x29") in log
    log.clear()
    panel.show(Image.new("RGB", panel.size, (255, 0, 0)))
    assert log == [(0, b"\0\x2a"), (1, b"\0\0\0\0\0\x01\0\xdf"),
                   (0, b"\0\x2b"), (1, b"\0\0\0\0\0\x01\0\x3f"),
                   (0, b"\0\x2c"), (1, b"\xf8\0" * 480 * 320)]
    log.clear()
    panel.show(Image.new("RGB", panel.size, (255, 0, 0)), (300, 320))
    assert log[3] == (1, b"\0\x01\0\x2c\0\x01\0\x3f") and len(log[5][1]) == 480 * 20 * 2
    panel.close()
    assert log[-1] == "chip closed"


@pytest.mark.parametrize("bpp,pixel", [(16, b"\x00\xf8"), (32, b"\x00\x00\xff")])
def test_framebuffer(tmp_path, bpp, pixel):
    f = tmp_path / "fb"
    f.write_bytes(bytes(40 * 5))
    fb = app.Framebuffer.__new__(app.Framebuffer)
    fb._open(str(f), "8,5", str(bpp), "40")
    fb.show(Image.new("RGB", (8, 5), (255, 0, 0)))
    data = f.read_bytes()
    assert len(data) == 200 and data[:len(pixel)] == data[40:40 + len(pixel)] == pixel
    fb.close()


def test_rgb565_all_channels():
    colors = [(255, 255, 255), (0, 255, 0), (0, 0, 255), (18, 52, 86), (200, 7, 9)]
    img = Image.new("RGB", (5, 1))
    img.putdata(colors)
    words = [(r >> 3) << 11 | (g >> 2) << 5 | b >> 3 for r, g, b in colors]
    assert app.rgb565(img, True) == struct.pack(">5H", *words)
    assert app.rgb565(img, False) == struct.pack("<5H", *words)


def test_config(tmp_path):
    path = tmp_path / "c.ini"
    text = (ROOT / "config.ini").read_text(encoding="utf-8")
    path.write_text(text, encoding="utf-8")
    with pytest.raises(app.ConfigError):
        app.load_config(str(path))
    good = text.replace("mac =", "mac = " + MAC.lower())
    path.write_text(good, encoding="utf-8")
    cfg = app.load_config(str(path))
    assert (cfg.mac, cfg.panel, cfg.hours, cfg.invert) == (MAC, "3.5-c", 2, None)
    path.write_text(good.replace("; inverzia", "inverzia"), encoding="utf-8")
    assert app.load_config(str(path)).invert is True
    for old, new in (("typ = 3.5-c", "typ = nieco"), ("graf_hodin = 2\n", "graf_hodin = 5\n"),
                     ("otocenie = 0", "otocenie = 90")):
        path.write_text(good.replace(old, new), encoding="utf-8")
        assert app.main(["-c", str(path), "run"]) == 78


def test_rotate_command(tmp_path, capsys):
    path = tmp_path / "c.ini"
    original = (ROOT / "config.ini").read_text(encoding="utf-8").replace("mac =", "mac = " + MAC)
    path.write_text(original, encoding="utf-8")
    assert app.main(["-c", str(path), "otoc"]) == 0
    assert app.load_config(str(path)).rotation == 180 and "180°" in capsys.readouterr().out
    assert app.main(["-c", str(path), "otoc"]) == 0
    assert path.read_text(encoding="utf-8") == original  # nič iné sa nezmenilo
    path.write_text(original.replace("otocenie = 0\n", ""), encoding="utf-8")
    assert app.main(["-c", str(path), "otoc"]) == 0
    assert app.load_config(str(path)).rotation == 180


@pytest.mark.parametrize("rotation", (0, 180))
def test_partial_updates_match_full_image(rotation):
    """Pamäť displeja skladaná z pásov musí byť vždy rovnaká ako celý obraz."""
    class Memory:
        size, img, partial = (480, 320), Image.new("RGB", (480, 320)), 0

        def show(self, img, rows=None):
            top, bottom = rows or (0, 320)
            self.partial += bool(rows)
            self.img.paste(img.crop((0, top, 480, bottom)), (0, top))

    lcd, d = Memory(), ui.Dashboard(2)
    screen = app.Screen(lcd, rotation)
    for beat in range(0, 200, 3):
        img = d.render(humid(0.1 if beat < 100 else 2.5), 1, 300, [], NOW + beat, beat=beat)
        screen.show(img)
        assert lcd.img.tobytes() == img.rotate(rotation).tobytes()
    assert lcd.partial > 50


class FakeLcd:
    size = (480, 320)

    def __init__(self): self.frames = []
    def show(self, img, rows=None): self.frames.append(rows)


def service(monkeypatch, scanner, client=None, connect=False):
    monkeypatch.setitem(sys.modules, "bleak", types.SimpleNamespace(
        BleakScanner=scanner, BleakClient=client))
    cfg = app.Config(MAC, "", 300, "3.5-c", 0, 16_000_000, None, "auto", 24, connect, (0.4, 1.6))
    lcd = FakeLcd()
    return app.Service(cfg, app.Screen(lcd), app.History(None, MAC, 24)), lcd


def test_service_run_and_sigterm(monkeypatch):
    class Scanner:
        def __init__(self, cb): self.cb = cb
        async def start(self):
            self.cb(types.SimpleNamespace(address=MAC),
                    types.SimpleNamespace(manufacturer_data={0x19: frame()}))
        async def stop(self): pass

    svc, lcd = service(monkeypatch, Scanner)

    async def go():
        asyncio.get_running_loop().call_later(
            2.5, os.kill, os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(svc.run(), 10)

    asyncio.run(go())
    assert svc.reading.main.temp_c == 24.375 and lcd.frames[0] is None
    # animácia posiela iba spodný pás; grafy sa smú prekresliť raz, na hranici minúty
    charts = [rows for rows in lcd.frames[1:] if rows and rows[0] < ui.CLOCK_Y]
    assert len(charts) <= 1
    assert len(svc.history.visible()) == 1


def test_service_gives_up_after_repeated_failures(monkeypatch):
    class Scanner:
        def __init__(self, cb): pass
        async def start(self): raise OSError("bez adaptera")
        async def stop(self): pass

    svc, _ = service(monkeypatch, Scanner)
    svc.RETRY_DELAY = 0
    with pytest.raises(OSError):
        asyncio.run(svc.run())
    assert svc.ble_error


# --- pripojenie k stanici ---------------------------------------------------
# Pakety z dokumentácie projektu sormy/vivosun-thermo
PACKETS = [bytes.fromhex(p) for p in (
    "1100BC055C019402000300050003010000000000",
    "1100C3055D019F0200FF00020001000000000100",
    "1100CA055D01A102000100010000000200000001")]
STATUS = bytes.fromhex("0D8101A802AC005E01BF02930000000000000000")
LAST = 0x05CA + 6


def test_decode_status_and_records():
    r = app.decode_status(STATUS)
    assert (r.main.temp_c, r.main.humidity, r.external.temp_c) == (24.0625, 42.5, 21.875)
    assert r.battery_pct is None and app.decode_status(STATUS[:9]) is None
    records = app.decode_records(PACKETS, app.CMD_MAIN)
    assert sorted(records) == list(range(0x05BC, LAST + 1))
    assert records[0x05BC + 6].humidity == records[0x05C3].humidity == 0x29F / 16
    assert app.decode_records(PACKETS, app.CMD_EXTERNAL) == {}


def test_record_is_latest():
    assert app.record_is_latest(LAST, LAST * 60 + 30)
    assert app.record_is_latest(5, (65536 + 7) * 60)      # číslo záznamu pretieklo
    assert not app.record_is_latest(LAST, LAST * 60 * 2)  # neúplná alebo iná história


class FakeClient:
    history = PACKETS
    log = []

    def __init__(self, mac, timeout): assert mac == MAC
    async def __aenter__(self): return self
    async def __aexit__(self, *a): self.log.append("odpojené")

    class services:
        @staticmethod
        def get_characteristic(uuid):
            return types.SimpleNamespace(uuid=uuid, properties=["write"])

    async def start_notify(self, uuid, cb): self.cb = cb
    async def stop_notify(self, uuid): pass

    async def write_gatt_char(self, char, data, response):
        assert char.uuid == app.CHAR_COMMAND and response
        self.log.append(bytes(data))
        for p in {b"\x0d": [STATUS], b"\x11\0": self.history}.get(bytes(data), []):
            self.cb(None, bytearray(p))


def test_station_history_fills_charts(monkeypatch):
    class Scanner:
        def __init__(self, cb): self.cb = cb
        async def start(self):
            self.cb(types.SimpleNamespace(address=MAC), types.SimpleNamespace(
                manufacturer_data={0x19: frame(counter=LAST * 60)}))
        async def stop(self): FakeClient.log.append("sken stop")

    FakeClient.log.clear()
    svc, _ = service(monkeypatch, Scanner, FakeClient, True)

    async def go():
        asyncio.get_running_loop().call_later(11, os.kill, os.getpid(), signal.SIGTERM)
        await asyncio.wait_for(svc.run(), 20)

    asyncio.run(go())
    assert FakeClient.log[:5] == ["sken stop", b"\x0d", b"\x11\0", b"\x11\1", "odpojené"]
    assert FakeClient.log.count(b"\x0d") == 1 and not svc.history_due
    seen = svc.history.visible()
    assert len(seen) >= 19 and seen[-1].t - seen[0].t == pytest.approx(20 * 60, abs=15)


def test_connect_command_retries_and_explains(monkeypatch, capsys):
    calls = []

    async def flaky(mac, adapter, history):
        calls.append(mac)
        if len(calls) < 3:
            raise asyncio.TimeoutError
        return app.decode_status(STATUS), {1: app.Probe(20, 50)}, {}

    async def dead(mac, adapter, history):
        raise asyncio.TimeoutError

    cfg = app.Config(MAC, "", 300, "3.5-c", 0, 16_000_000, None, "auto", 2, True, (0.4, 1.6))
    monkeypatch.setattr(app, "CONNECT_RETRY_PAUSE", 0)
    monkeypatch.setattr(app, "station", flaky)
    assert asyncio.run(app.cmd_connect(cfg)) == 0 and len(calls) == 3
    monkeypatch.setattr(app, "station", dead)
    assert asyncio.run(app.cmd_connect(cfg)) == 1
    assert "neodpovedala včas" in capsys.readouterr().err


def test_failed_connection_keeps_service_running(monkeypatch):
    class Broken(FakeClient):
        async def __aenter__(self): raise OSError("odmietnuté")

    svc, _ = service(monkeypatch, None, Broken, True)
    svc.accept(app.decode(frame(), MAC))
    asyncio.run(svc.connect())
    assert svc.reading.main.temp_c == 24.375 and not svc.should_load_history()


def test_merge_only_fills_gaps(monkeypatch):
    clock = Clock(monkeypatch)
    h = app.History(None, MAC, 1)
    h.add(app.decode(frame(), MAC))
    p = app.Probe(20, 50)
    records = [app.Sample(clock.wall - 60 * m, p, None) for m in range(0, 100)]
    assert h.merge(records) == 59 and h.merge(records) == 0


@pytest.fixture(autouse=True)
def keep_zone():
    before = os.environ.get("TZ")
    yield
    if before is None:
        os.environ.pop("TZ", None)
    else:
        os.environ["TZ"] = before
    time.tzset()


# --- výpis do konzoly ---------------------------------------------------------
def snapshot(reading, age=1, data=(), **kw):
    d = ui.Dashboard(2)
    data = list(data) or samples(range(60, -1, -1))
    d.render(reading, age, 300, data, NOW)
    return json.loads(json.dumps(d.snapshot(reading, age, 300, NOW, kw.get("ble", False),
                                            kw.get("synced", True), data)))


def staged(state, stage="planta", drop=0.0, own=(0.4, 1.6)):
    """Stav doplnený o fázu tak, ako ho zapisuje služba."""
    low, high = app.STAGES.get(stage, own)
    return state | {"ciel": {"faza": stage, "od": low, "do": high}, "list": drop,
                    "fazy": {name: list(goal) for name, goal in app.STAGES.items()}}


def text(state, now=NOW + 1, width=100, height=24):
    return "\n".join(konzola.screen(state, now, width, height, False))


def test_console_shows_values():
    out = text(snapshot(app.decode(frame(), MAC)))
    assert "naživo" in out and "batéria 80 %" in out and "posledných 1 h" in out
    row = next(line for line in out.splitlines() if "stanica" in line)
    assert row.split()[1:5] == ["24,4", "↗", "+3,8", "20,0"] and row.count("●") == 1
    assert row.split("┤")[1].split()[0] == "24,4" and row.index("┼") < row.index("●")
    lines = out.splitlines()
    for name in ("VLHKOSŤ %", "VPD kPa"):  # skupiny sú oddelené
        assert lines[lines.index(name) - 1] == ""


def test_console_hides_old_values():
    r = app.decode(frame(), MAC)
    for out in (text(snapshot(r, age=900)), text(snapshot(r), now=NOW + 60)):
        assert "24,4 " not in next(x for x in out.splitlines() if "stanica" in x)[:20]
    assert "bez signálu 15 min" in text(snapshot(r, age=900))
    assert "neodpovedá" in text(snapshot(r), now=NOW + 60)
    assert "nebeží" in text(None) and "hľadám" in text(snapshot(None))
    assert "nedostupný" in text(snapshot(r, ble=True)) and "bez NTP" in text(snapshot(r, synced=False))


@pytest.mark.parametrize("width", (56, 60, 79, 80, 120, 200))
@pytest.mark.parametrize("height", (20, 24, 40))
def test_console_fits(width, height):
    state = snapshot(app.decode(frame(t1=-198), MAC))
    for full in (state, staged(state), staged(state, "vlastna")):
        for preview in (None, "predkvet"):
            lines = konzola.screen(full, NOW, width, height, False, preview)
            assert max(map(len, lines)) <= width and len(lines) < height - 2


def test_console_change_and_scale():
    assert konzola.tendency(0.12, 1) == ("↗", "+0,1", "up")
    assert konzola.tendency(-2, 0) == ("↘", "-2", "down")
    assert konzola.tendency(-0.04, 1)[:2] == ("→", "0,0") and konzola.tendency(None, 1)[1] == "--"

    def bar(low, high, mean, value):
        row = {"min": low, "max": high, "priemer": mean, "meno": "sonda"}
        return "".join(part for part, _ in konzola.scale(row, value, 11))

    assert bar(0, 10, 5, 10) == "├─────┼─────●┤".replace("┼─────●", "┼────●")
    assert bar(0, 10, 5, 0) == "├●────┼─────┤" and bar(0, 10, 5, 5) == "├─────●─────┤"
    assert bar(3, 3, 3, 3) == "├─────●─────┤" and bar(0, 10, 5, None) == "├─────┼─────┤"
    assert bar(None, None, None, None) == "├───────────┤"


def test_change_needs_a_sample_from_an_hour_ago():
    r = app.decode(frame(), MAC)
    rows = snapshot(r, data=samples(range(20, -1, -1)))["veliciny"][0]["rady"]
    assert all(row["zmena"] is None for row in rows)
    rows = snapshot(r, data=samples(range(180, -1, -1)))["veliciny"][0]["rady"]
    assert all(row["zmena"] is not None for row in rows)
    assert snapshot(r, age=900)["veliciny"][0]["rady"][0]["zmena"] is None


def test_published_file_and_command(tmp_path, capsys):
    path = tmp_path / "stav.json"
    state = snapshot(app.decode(frame(), MAC))
    state["cas"] = app.time.time()
    app.publish(str(tmp_path), state)
    assert path.stat().st_mode & 0o777 == 0o644
    assert konzola.main(["--subor", str(path), "--raz"]) == 0
    assert "TEPLOTA" in capsys.readouterr().out
    assert konzola.main(["--subor", str(path), "--json"]) == 0
    assert json.loads(capsys.readouterr().out) == state
    assert konzola.main(["--subor", str(tmp_path / "nie"), "--raz"]) == 1
    app.publish(str(tmp_path / "chyba"), state)  # nesmie zhodiť službu


# --- opravy z kontroly kódu ---------------------------------------------------
@pytest.mark.parametrize("stuck", ("start", "stop"))
def test_stuck_bluetooth_ends_process(monkeypatch, stuck):
    class Scanner:
        def __init__(self, cb): pass
        async def start(self): await asyncio.sleep(99 if stuck == "start" else 0)
        async def stop(self): await asyncio.sleep(99 if stuck == "stop" else 0)

    s, _ = service(monkeypatch, Scanner)
    s.BLUEZ_LIMIT, s.SILENCE_RESTART, s.RETRY_DELAY, s.MAX_FAILURES = 0.05, 0, 0.01, 3
    with pytest.raises(asyncio.TimeoutError):
        asyncio.run(asyncio.wait_for(s.scan(), 10))
    assert s.ble_error


def test_data_survive_error_on_disconnect(monkeypatch):
    class Client(FakeClient):
        async def __aexit__(self, *a): raise EOFError

    monkeypatch.setitem(sys.modules, "bleak", types.SimpleNamespace(BleakClient=Client))
    reading, main, _ = asyncio.run(app.station(MAC, "", True))
    assert reading.main and main

    class Broken(FakeClient):
        async def __aenter__(self): raise EOFError

    monkeypatch.setitem(sys.modules, "bleak", types.SimpleNamespace(BleakClient=Broken))
    with pytest.raises(EOFError):
        asyncio.run(app.station(MAC, "", True))


def export_file(path):
    t = time.strftime("%Y/%m/%d %H:%M:%S", time.localtime(time.time() - 600))
    path.write_text("Timestamp,Built-in Temperature(℃),Built-in Humidity(%)\n" f"{t},22.5,50\n",
                    encoding="utf-8")
    return str(path)


def test_import_reports_failed_write(tmp_path, capsys):
    (tmp_path / "historia.csv.tmp").mkdir()
    cfg = types.SimpleNamespace(mac=MAC)
    assert app.cmd_import(cfg, export_file(tmp_path / "e.csv"), str(tmp_path)) == 1
    assert "nepodaril" in capsys.readouterr().err


@pytest.mark.skipif(os.geteuid() != 0, reason="treba root")
def test_import_does_not_write_as_root(tmp_path_factory):
    base = tmp_path_factory.mktemp("import")
    for part in (base, *base.parents):
        if str(part).startswith("/tmp/"):
            part.chmod(0o755)
    victim, state = base / "obet", base / "stav"
    victim.write_text("root")
    victim.chmod(0o600)
    state.mkdir()
    os.chown(state, 65534, 65534)
    (state / "historia.csv.tmp").symlink_to(victim)
    source = export_file(base / "e.csv")
    pid = os.fork()
    if pid == 0:
        os._exit(app.cmd_import(types.SimpleNamespace(mac=MAC), source, str(state)))
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 1
    assert victim.read_text() == "root" and victim.stat().st_uid == 0
    (state / "historia.csv.tmp").unlink()
    pid = os.fork()
    if pid == 0:
        os._exit(app.cmd_import(types.SimpleNamespace(mac=MAC), source, str(state)))
    assert os.waitstatus_to_exitcode(os.waitpid(pid, 0)[1]) == 0
    saved = (state / "historia.csv").stat()
    assert saved.st_uid == 65534 and saved.st_mode & 0o777 == 0o600


def test_console_on_phone():
    lines = konzola.screen(snapshot(app.decode(frame(t1=-198), MAC)), NOW, 36, 24, False)
    table = lines[3:-2]
    assert max(map(len, table)) <= 36 and "-12,4" in "\n".join(table)


# --- výber grafiky ------------------------------------------------------------
@pytest.mark.parametrize("beat", (0, 20, 47, 200))
def test_original_graphics(beat):
    d, r = app.dashboard("pixelart", 2), app.decode(frame(), MAC)
    data = samples(range(60, -1, -1))
    img = d.render(r, 1, 300, data, NOW, beat=beat)
    small = img.resize((240, 160), Image.NEAREST)
    assert img.size == (480, 320)
    assert small.resize((480, 320), Image.NEAREST).tobytes() == img.tobytes()
    new = app.dashboard("modern", 2)
    new.render(r, 1, 300, data, NOW, beat=beat)
    a, b = (x.snapshot(r, 1, 300, NOW, False, True) for x in (d, new))
    for x, y in zip(a["veliciny"], b["veliciny"]):
        assert x["nazov"] == y["nazov"]
        for p, q in zip(x["rady"], y["rady"]):
            assert {**p, "graf": 0} == {**q, "graf": 0} and len(p["graf"]) >= 140


@pytest.mark.parametrize("vpd,age,ble", [(0.1, 1, False), (2.5, 1, False), (1, 999, False),
                                         (1, 1, True)])
def test_original_graphics_states(vpd, age, ble):
    d = app.dashboard("pixelart", 24)
    for beat in (0, 16, 41, 90):
        d.render(humid(vpd), age, 300, [], NOW, ble_error=ble, synced=False, beat=beat)
    assert text(json.loads(json.dumps(d.snapshot(humid(vpd), age, 300, NOW, ble, False))))


def test_graphics_command(tmp_path, capsys):
    path = tmp_path / "c.ini"
    config = (ROOT / "config.ini").read_text(encoding="utf-8")
    for text_ in (config, config.replace("grafika = modern\n", "")):  # aj staršie nastavenie
        path.write_text(text_, encoding="utf-8")
        assert app.load_config(str(path), need_mac=False).graphics == "modern"
        steps = [([], name) for name in (*app.GRAPHICS[1:], app.GRAPHICS[0])]
        for args, expected in (*steps, (["vertical"], "vertical"), (["vertical"], "vertical")):
            assert app.main(["-c", str(path), "grafika", *args]) == 0
            cfg = app.load_config(str(path), need_mac=False)
            assert (cfg.graphics, cfg.rotation, cfg.hours) == (expected, 0, 2)
    path.write_text(config.replace("grafika = modern", "grafika = ina"), encoding="utf-8")
    assert app.main(["-c", str(path), "grafika"]) == 78


def test_switching_while_running(monkeypatch, tmp_path):
    """Skutočná slučka kreslenia prejde všetky vzhľady bez reštartu."""
    path = tmp_path / "c.ini"
    text_ = (ROOT / "config.ini").read_text(encoding="utf-8")
    path.write_text(re.sub(r"(?m)^mac *=.*$", f"mac = {MAC}", text_), encoding="utf-8")
    monkeypatch.setenv("STATUS_DIR", str(tmp_path))
    clock = Clock(monkeypatch)
    shown = []
    screen = types.SimpleNamespace(show=lambda img: shown.append(img.tobytes()))
    s = app.Service(app.load_config(str(path)), screen, app.History(None, MAC), str(path))
    s.accept(app.decode(frame(), MAC))
    pictures = []

    async def go():
        async def fast(seconds):
            clock.go(3)
            await real(0)

        real = asyncio.sleep
        monkeypatch.setattr(app.asyncio, "sleep", fast)
        task = asyncio.create_task(s.draw())
        for name in (*app.GRAPHICS, "modern"):
            app.set_option(str(path), "grafika", name)
            for _ in range(6):
                await real(0)
            assert s.cfg.graphics == name and not task.done()
            pictures.append(shown[-1])
            assert json.loads((tmp_path / "stav.json").read_text(encoding="utf-8"))["veliciny"]
        app.set_option(str(path), "casove_pasmo", "Asia/Tokyo")
        for _ in range(6):
            await real(0)
        assert s.cfg.zone == "Asia/Tokyo" and os.environ["TZ"] == "Asia/Tokyo"
        assert json.loads((tmp_path / "stav.json").read_text())["pasmo"] == "Asia/Tokyo"
        for bad in ("neexistuje", "[["):  # chybná zmena nesmie službu zhodiť
            app.set_option(str(path), "grafika", bad)
            for _ in range(6):
                await real(0)
            assert s.cfg.graphics == "modern" and not task.done()
        path.unlink()
        for _ in range(6):
            await real(0)
        assert not task.done()
        task.cancel()

    asyncio.run(go())
    assert len(set(pictures[:6])) == 6


@pytest.mark.parametrize("look", app.GRAPHICS[2:])
def test_big_look(look):
    d, data = app.dashboard(look, 2), samples(range(120, -1, -1))
    cases = [(app.decode(frame(), MAC), {}), (humid(0.1), {}), (humid(2.5), {"synced": False}),
             (app.decode(frame(t1=-198), MAC), {}), (None, {}), (humid(1), {"ble_error": True}),
             (app.Reading(app.Probe(-39.9, 100), app.Probe(-39.9, 100), 2.0, 1), {})]
    for r, options in cases:
        for age in (1, 200, 3500, 90000):
            for beat in (0, 2, 16):
                for q in (data, []):
                    img = d.render(r, age, 300, q, NOW, beat=beat, **options)
                    assert img.size == (480, 320)
        assert text(json.loads(json.dumps(d.snapshot(r, 1, 300, NOW, False, True))))
    if look.endswith("pixel"):
        small = img.resize((240, 160), Image.NEAREST)
        assert small.resize((480, 320), Image.NEAREST).tobytes() == img.tobytes()


def test_big_look_texts_fit():
    import pixelart
    import velka
    for cls in (velka.Fine, velka.FineLevel, velka.Original, velka.OriginalLevel):
        x, _, height, limit = cls.DIGITS
        for i, values in enumerate(([ui.num(t / 10, 1) for t in range(-399, 850, 7)],
                                    [str(h) for h in range(101)])):
            look = cls.LOOK[i]
            mark = velka.unit(cls.UNITS[i], look).width
            for value in values:  # číslo so značkou °C alebo % ostane v rámčeku
                width = velka.number(value, height, limit, look)[0].width
                assert x + width + mark <= cls.FULL + 3 * look[4], (cls.__name__, value)
    warnings = ("SKÚŠOBNÉ ÚDAJE", "BLUETOOTH NEJDE", "HĽADÁM STANICU", "BEZ SIGNÁLU", "UŽ 59 MIN")
    for words, fine, original in [(w, 473, 237) for w in warnings] + [("PRED 4 MIN", 426, 212)]:
        assert 339 + pismo.text_width(words) <= fine, words
        assert 171 + pixelart.text_width(words) <= original, words


@pytest.mark.parametrize("look", app.GRAPHICS[2:6])
def test_header_items_do_not_overlap(look, monkeypatch):
    """Číslo so značkou, ikona, min/max a stanica sa v riadku nikdy neprekryjú."""
    d = app.dashboard(look, 2)
    cls, items = type(d), []
    monkeypatch.setattr(cls, "_icon", staticmethod(
        lambda img, i, x, top: items.append((x, x + cls.ICON_W - cls.GAP // 2))))
    monkeypatch.setattr(cls, "_mark", staticmethod(
        lambda img, x, y, up: items.append((x, x + cls.MARK_W - 2))))
    monkeypatch.setattr(cls, "_small", staticmethod(
        lambda img, x, y, text, color, align: items.append(
            (x - cls._width(text), x) if align == "r" else (x, x + cls._width(text)))))
    monkeypatch.setattr(cls, "_other", staticmethod(
        lambda img, right, top, text, large: items.append(
            (right - (cls._wide(text) if large else cls._width(text)), right))))
    img = Image.new("RGB", (480, 320))
    d._curves = [{}, {}]
    cases = [("23,1", "26,1", "22,1", "24,6"), ("-10,4", "-7,4", "-11,4", "-8,8"),
             ("-39,9", "-38,8", "-39,9", "-38,8"), ("--", "--", "--", "--"),
             ("63", "65", "47", "52"), ("100", "100", "100", "100")]
    for value, high, low, other in cases:
        for name in ("STANICA", "PRIEMER"):
            items.clear()
            d._values(img, 1 if "," not in value else 0, value, high, low, name, other)
            left = cls.ORIGINS[1 if "," not in value else 0][0]
            row = sorted(items)
            assert row[0][0] >= left and row[-1][1] <= left + cls.FULL, (value, row)
            assert all(a[1] < b[0] for a, b in zip(row, row[1:])), (value, row)
            if cls.WATER and value != "--":
                look_, i = cls.LOOK[0], 1 if "," not in value else 0
                x, _, height, limit = cls.DIGITS
                number = velka_width(cls, value, i, height, limit)
                assert row[0][0] >= left + x + number, (value, row, look_[4])


def velka_width(cls, value, i, height, limit) -> int:
    import velka
    edge = cls.LOOK[i][4]
    return (velka.number(value, height, limit, cls.LOOK[i])[0].width - 3 * edge - 4
            + velka.unit(cls.UNITS[i], cls.LOOK[i]).width)


@pytest.mark.parametrize("look,box", [("vertical", (7, 275, 473, 314)),
                                      ("wide", (7, 275, 473, 314)),
                                      ("verticalpixel", (6, 274, 474, 314)),
                                      ("widepixel", (6, 274, 474, 314)),
                                      ("mapa", (7, 275, 473, 314)),
                                      ("mapapixel", (6, 274, 474, 314))])
def test_big_look_has_the_same_frog(look, box):
    """Rám so žabkou je v základnom aj vo veľkom vzhľade bod po bode rovnaký."""
    base = app.dashboard("pixelart" if "pixel" in look else "modern", 2)
    big = app.dashboard(look, 2)
    for r, beat in ((humid(1), 0), (humid(0.1), 60), (humid(2.5), 40), (None, 8)):
        a, b = (d.render(r, 1, 300, [], NOW, beat=beat) for d in (base, big))
        assert a.crop(box).tobytes() == b.crop(box).tobytes()
        assert base.lively == big.lively


def test_all_looks_are_in_help_only(tmp_path, capsys):
    """Úplný zoznam je v pomocníkovi, prepnutie vypíše iba jeden riadok."""
    path = tmp_path / "c.ini"
    path.write_text((ROOT / "config.ini").read_text(encoding="utf-8"), encoding="utf-8")
    app.main(["-c", str(path), "grafika", "wide"])
    assert capsys.readouterr().out == "Grafika: wide   (všetky možnosti: boxmon help)\n"
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    helped = script.split("<<'HELP'")[1].split("\nHELP\n")[0]
    for name, about in app.LOOKS.items():
        assert f"sudo boxmon grafika {name:16} {about}" in helped
        assert f"sudo boxmon grafika {name}\n" in (ROOT / "README.md").read_text(encoding="utf-8")
        assert name in (ROOT / "config.ini").read_text(encoding="utf-8")
    assert "sudo boxmon zona" in helped


def test_old_names_still_work(tmp_path):
    path = tmp_path / "c.ini"
    config = (ROOT / "config.ini").read_text(encoding="utf-8")
    for old, new in app.OLD_NAMES.items():
        path.write_text(config.replace("grafika = modern", f"grafika = {old}"), encoding="utf-8")
        assert app.load_config(str(path), need_mac=False).graphics == new
    assert set(app.OLD_NAMES.values()) <= set(app.GRAPHICS)


def test_zone(tmp_path, capsys):
    path = tmp_path / "c.ini"
    config = (ROOT / "config.ini").read_text(encoding="utf-8")
    for text_ in (config, config.replace("casove_pasmo = Europe/Prague\n", "")):
        path.write_text(text_, encoding="utf-8")
        assert app.load_config(str(path), need_mac=False).zone == "Europe/Prague"
        assert app.main(["-c", str(path), "zona"]) == 0
        assert "Europe/Prague" in capsys.readouterr().out
        assert app.main(["-c", str(path), "zona", "Asia/Tokyo"]) == 0
        assert app.load_config(str(path), need_mac=False).zone == "Asia/Tokyo"
        assert time.localtime(NOW).tm_gmtoff == 9 * 3600
        for bad in ("Europe/Praha", "../etc/passwd", "Europe", "/etc/passwd", "a b"):
            assert app.main(["-c", str(path), "zona", bad]) == 78
        assert app.load_config(str(path), need_mac=False).zone == "Asia/Tokyo"


def test_console_uses_zone_of_the_service():
    state = snapshot(app.decode(frame(), MAC))
    clocks = []
    for zone in ("Europe/Prague", "Asia/Tokyo", "Europe/Prague"):
        state["pasmo"] = zone
        clocks.append(text(state).splitlines()[0])
    assert clocks[0] == clocks[2] != clocks[1]


def test_level_colours_digits_under_the_curve():
    import velka
    look, water = velka.FineLevel.LOOK[0], ((0, 0, 255), (0, 0, 255))
    full, _ = velka.number("8", 70, 200, look, water, tuple([30] * 60))
    dry, _ = velka.number("8", 70, 200, look, water, tuple([None] * 60))
    blue = [y for y in range(full.height) for x in range(full.width)
            if full.getpixel((x, y))[:3] == (0, 0, 255)]
    assert min(blue) >= 30 and max(blue) > 60
    assert not any(dry.getpixel((x, y))[:3] == (0, 0, 255)
                   for y in range(dry.height) for x in range(dry.width))


def test_console_rounds_like_the_display():
    """0,6347 je na displeji 0,63; medzivýsledok 0,635 by v konzole dal 0,64."""
    probe = types.SimpleNamespace(temp_c=22.0, humidity=76.0, vpd_kpa=0.6347)
    r = types.SimpleNamespace(main=probe, external=probe, battery_pct=80)
    d = ui.Dashboard(2)
    d.render(r, 1, 300, [], NOW)
    row = d.snapshot(r, 1, 300, NOW, False, True)["veliciny"][2]["rady"][1]
    assert konzola.num(row["teraz"], 2) == ui.num(0.6347, 2) == "0,63"


@pytest.fixture(autouse=True)
def leaf():
    app.use_leaf(0)  # príkazy v testoch menia nastavenie celého procesu
    yield app.use_leaf
    app.use_leaf(0)


def test_leaf_vpd_like_the_calculator(leaf):
    """LoopString pri 78 °F, 55 % a liste o 4 °F chladnejšom ukazuje 1,07 a 1,47 kPa."""
    p = app.Probe((78 - 32) / 1.8, 55)
    assert round(p.vpd_kpa, 2) == 1.47
    leaf(4 / 1.8)
    assert round(p.vpd_kpa, 2) == 1.07


def test_leaf_vpd(leaf):
    """Pri 25 °C a 60 % je VPD vzduchu 1,27, list o 2,2 °C chladnejší má 0,88 kPa."""
    p = app.Probe(25, 60)
    assert p.vpd_kpa == pytest.approx(1.267, abs=0.002)
    leaf(2.2)
    assert p.vpd_kpa == pytest.approx(0.876, abs=0.002)
    assert app.Probe(20, 95).vpd_kpa == 0  # na liste sa zráža voda, nie záporný tlak
    leaf(-1)
    assert p.vpd_kpa > 1.267


def test_stage_command(tmp_path, capsys):
    path = tmp_path / "c.ini"
    config = (ROOT / "config.ini").read_text(encoding="utf-8")
    older = config.replace("faza = vlastna\n", "").replace("list_rozdiel = 0-2\n", "")
    for text_ in (config, older):  # staršie nastavenie voľby ešte nemá
        path.write_text(text_, encoding="utf-8")
        run = lambda *a: app.main(["-c", str(path), "faza", *a])  # noqa: E731
        cfg = app.load_config(str(path), need_mac=False)
        assert (cfg.stage, cfg.vpd_range, cfg.leaf_range) == ("vlastna", (0.4, 1.6), (0, 2))
        capsys.readouterr()
        assert run("planta") == 0
        assert capsys.readouterr().out == ("Fáza: planta, vhodné VPD 0,4 až 0,8 kPa, "
                                           "počíta sa VPD listu, ktorý je o 0 až 2 °C chladnejší\n")
        assert run("rast", "2,2") == run("kvet") == run() == 0
        cfg = app.load_config(str(path), need_mac=False)
        assert (cfg.stage, cfg.vpd_range, cfg.leaf_drop) == ("kvet", (1.0, 1.5), 2.2)
        assert "o 2,2 °C chladnejší" in capsys.readouterr().out
        assert run("kvet", "-1") == 0
        assert "o 1 °C teplejší" in capsys.readouterr().out
        for bad in ("abc", "50", "nan"):
            assert run("planta", bad) == 78
        assert app.load_config(str(path), need_mac=False).stage == "kvet"
        capsys.readouterr()
        assert run("vlastna", "0") == 0
        assert "VPD vzduchu" in capsys.readouterr().out
        assert app.load_config(str(path), need_mac=False).vpd_range == (0.4, 1.6)
    for old, new in app.OLD_STAGES.items():  # názvy z predošlého balíka
        path.write_text(config.replace("faza = vlastna", f"faza = {old}"), encoding="utf-8")
        assert app.load_config(str(path), need_mac=False).stage == new
        assert run("vlastna") == run(old) == 0
        assert f"faza = {new}\n" in path.read_text(encoding="utf-8")
    path.write_text(config.replace("faza = vlastna", "faza = ina"), encoding="utf-8")
    assert run() == 78


def test_stages_are_documented():
    helped = (ROOT / "install.sh").read_text(encoding="utf-8")
    readme = (ROOT / "README.md").read_text(encoding="utf-8")
    for name, (low, high) in app.STAGES.items():
        span = f"{ui.num(low, 1)} až {ui.num(high, 1)} kPa"
        assert f"sudo boxmon faza {name:19} {span}" in helped
        assert f"| `sudo boxmon faza {name}` | {span} |" in readme


def test_every_stage_has_calm_weather_inside():
    for low, high in app.STAGES.values():
        d = ui.Dashboard(2, (low, high))
        assert d.weather((low + high) / 2) == 0
        assert (d.weather(low), d.weather(high)) == pytest.approx((-0.5, 0.5))
        assert (d.mood(humid(low - 0.02), False)[0], d.mood(humid(high + 0.02), False)[0]) == (
            "wet", "dry")


def test_stage_changes_while_running(tmp_path, monkeypatch, leaf):
    """Zmena fázy a listu sa za behu prejaví na hodnotách, grafe aj v konzole."""
    path = tmp_path / "c.ini"
    config = (ROOT / "config.ini").read_text(encoding="utf-8")
    path.write_text(re.sub(r"(?m)^mac *=.*$", f"mac = {MAC}", config), encoding="utf-8")
    s = app.Service(app.load_config(str(path)), None, app.History(None, MAC), str(path))
    r, data = humid(1.0), samples(range(60, -1, -1))

    def show():
        s.dashboard.render(r, 1, 300, data, NOW)
        return s.dashboard.snapshot(r, 1, 300, NOW, False, True)["veliciny"][2]["rady"][1]
    before = show()
    assert s.dashboard.mood(r, False)[0] == "fine"
    app.main(["-c", str(path), "faza", "planta", "2"])
    s.reload()
    after = show()
    assert s.dashboard.vpd_range == (0.4, 0.8)
    assert after["teraz"] < before["teraz"] and after["graf"][-1] < before["graf"][-1]


def test_console_shows_stage():
    state = staged(snapshot(humid(1.28)))
    out = text(state)
    assert "VPD kPa  planta 0,4 až 0,8  PRISUCHO  vhodná vlhkosť" in out
    assert "[1 planta] 2 rast  3 predkvet  4 kvet  5 zretie" in out and "@..@" in out
    out = "\n".join(konzola.screen(state, NOW, 100, 24, False, "kvet"))
    assert "kvet 1,0 až 1,5  AKURÁT" in out and "1 planta*  2 rast" in out and "[4 kvet]" in out
    assert "Displej ostáva na fáze planta. Zmení to: sudo boxmon faza kvet" in out
    assert "@..@" not in out  # žabka hovorí o nastavenej fáze
    assert "[" not in re.sub(r"\x1b\[[0-9;]*m", "", "".join(konzola.screen(state, NOW, 100, 24, True)))
    own = text(staged(state, "vlastna"))
    assert "vlastna 0,4 až 1,6  AKURÁT" in own and "[0 vlastna]" in own
    phone = konzola.screen(state, NOW, 36, 24, False, "predkvet")
    assert max(map(len, phone)) <= 40 and "[3 predkvet]" in "\n".join(phone)
    late = konzola.screen(state, NOW + 60, 100, 24, False)
    assert not any("PRISUCHO" in line for line in late)
    for older in ({}, {"ciel": None}, {"ciel": {"faza": "planta", "od": 0.4, "do": 0.8}}):
        assert "VPD kPa\n" in text(snapshot(None) | older)  # služba z predošlej verzie


def test_console_scale_marks_the_goal():
    series = {"min": 0.0, "max": 2.0, "priemer": None, "meno": "sonda"}
    parts = konzola.scale(series, None, 101, (0.4, 0.8))
    assert "".join(p for p, _ in parts) == "├" + "─" * 20 + "━" * 21 + "─" * 60 + "┤"
    assert [c for _, c in parts] == ["faint", "nizko", "dobre", "vysoko", "faint"]
    flat = series | {"max": 0.0, "priemer": 0.0}
    assert len("".join(p for p, _ in konzola.scale(flat, 0.0, 20, (0.4, 0.8)))) == 22


def test_console_switch():
    state = staged({})
    def press(keys, preview=None): return konzola.switch(state, preview, keys)
    assert press(b"2") == "rast" and press(b"1") is None and press(b"0", "kvet") is None
    assert press(b"\x1b[C") == "rast" and press(b"\x1b[D") == "zretie"
    assert press(b"\x1bOC", "zretie") is None  # dookola späť na nastavenú
    assert press(b"\x1b[C\x1b[C") == "predkvet"
    for other in (b"x", b"9", b"\x1b", b"\x1b[15~", b"\xc5\xbe"):
        assert press(other, "kvet") == "kvet"
    assert konzola.switch(None, None, b"2") is None and konzola.switch({}, None, b"2") is None
    assert konzola.switch(staged({}, "vlastna"), None, b"\x1b[C") == "planta"
    assert konzola.switch(staged({}, "vlastna"), None, b"\x1b[D") == "zretie"


@pytest.mark.parametrize("drop", (0, 2, 2.2))
def test_console_advice_matches_the_map(drop):
    """Vlhkosť z terminálu má naozaj vhodné VPD a je tá istá ako na mape."""
    d = app.dashboard("mapa", 2, (0.4, 0.8), "planta", (drop, drop))
    for temp in (12, 21.4, 30):
        words = konzola.good_humidity(temp, (0.4, 0.8), drop)
        assert words == (f"{math.ceil(d.humidity_for(temp, 0.8))} až "
                         f"{math.floor(d.humidity_for(temp, 0.4))} %")
    assert konzola.good_humidity(-20, (0.4, 0.8), 2) == "--"


def test_console_in_a_real_terminal(tmp_path):
    """V skutočnom termináli klávesa prepne fázu a Ctrl+C vráti pôvodné nastavenie."""
    import pty
    import select
    import subprocess
    import termios
    path = tmp_path / "stav.json"
    path.write_text(json.dumps(staged(snapshot(app.decode(frame(), MAC)))
                               | {"cas": time.time()}), encoding="utf-8")
    ours, theirs = pty.openpty()
    termios.tcsetwinsize(ours, (30, 110))
    before = termios.tcgetattr(theirs)
    run = subprocess.Popen([sys.executable, str(ROOT / "konzola.py"), "--subor", str(path)],
                           stdin=theirs, stdout=theirs, stderr=theirs, start_new_session=True,
                           preexec_fn=lambda: __import__("fcntl").ioctl(0, termios.TIOCSCTTY, 0))

    def wait_for(words: str) -> str:
        seen, until = b"", time.monotonic() + 10
        while time.monotonic() < until:
            if select.select([ours], [], [], 0.2)[0]:
                seen += os.read(ours, 65536)
                if words in seen.decode("utf-8", "ignore"):
                    return seen.decode("utf-8", "ignore")
        raise AssertionError(words)
    try:
        assert "prepne fázu" in wait_for("Ctrl+C koniec")
        os.write(ours, b"4")
        wait_for("sudo boxmon faza kvet")
        os.write(ours, b"0")
        wait_for("@..@")
        os.write(ours, b"\x03")
        assert run.wait(5) == 0
        assert termios.tcgetattr(theirs) == before
    finally:
        run.kill()
        os.close(ours)
        os.close(theirs)


def test_service_publishes_stages():
    cfg = types.SimpleNamespace(stage="rast", vpd_range=(0.8, 1.2), leaf_range=(0, 2))
    state = json.loads(json.dumps(app.Service.stage_state(types.SimpleNamespace(cfg=cfg))))
    assert state == {key: staged({}, "rast", [0, 2])[key] for key in ("ciel", "fazy", "list")}


def test_leaf_default_is_a_range(tmp_path):
    """0 až 2 °C v dodanom nastavení aj v staršom, ktoré voľbu ešte nemá; dá sa zmeniť."""
    config = (ROOT / "config.ini").read_text(encoding="utf-8")
    assert "\nlist_rozdiel = 0-2\n" in config and app.LEAF_RANGE == (0, 2)
    path = tmp_path / "c.ini"
    for value, expected in (("0-2", (0, 2)), (None, (0, 2)), ("0", (0, 0)), ("1,5", (1.5, 1.5)),
                            ("-1", (-1, -1)), ("0,5 – 2.5", (0.5, 2.5)), ("0 až 3", (0, 3)),
                            ("-1-2", (-1, 2)), ("2.2", (2.2, 2.2))):
        line = "" if value is None else f"list_rozdiel = {value}\n"
        path.write_text(config.replace("list_rozdiel = 0-2\n", line), encoding="utf-8")
        cfg = app.load_config(str(path), need_mac=False)
        assert cfg.leaf_range == expected and cfg.leaf_drop == pytest.approx(sum(expected) / 2)
    for bad in ("2-0", "0-11", "-6", "x", "", "0-", "1-2-3", "nan"):
        path.write_text(config.replace("= 0-2", f"= {bad}"), encoding="utf-8")
        with pytest.raises(app.ConfigError):
            app.load_config(str(path), need_mac=False)


def test_leaf_range_command(tmp_path, capsys):
    path = tmp_path / "c.ini"
    path.write_text((ROOT / "config.ini").read_text(encoding="utf-8"), encoding="utf-8")
    for args, words, saved in (
            (["planta"], "o 0 až 2 °C chladnejší", "0-2"), (["rast", "0-1.5"], "o 0 až 1,5 °C", "0-1.5"),
            (["kvet", "2"], "o 2 °C chladnejší", "2"), (["kvet", "0"], "VPD vzduchu", "0"),
            (["kvet", "0-2"], "o 0 až 2 °C chladnejší", "0-2")):
        assert app.main(["-c", str(path), "faza", *args]) == 0
        assert words in capsys.readouterr().out
        assert f"list_rozdiel = {saved}\n" in path.read_text(encoding="utf-8")


def test_leaf_band_matches_exact_vpd():
    """Pás v grafe a čiara na stupnici sú VPD na okrajoch rozmedzia, stred je hlavná hodnota."""
    temp, wet = 23.8, 78.5
    middle = ui.vpd_at(temp, wet, 1)
    low, high = ui.leaf_band({5: middle}, {5: temp}, (0, 2))[5]
    assert (low, high) == pytest.approx((ui.vpd_at(temp, wet, 2), ui.vpd_at(temp, wet, 0)))
    assert low < middle < high == pytest.approx(app.Probe(temp, wet).vpd_kpa)
    assert ui.leaf_band({5: middle}, {5: temp}, (1, 1)) == {} == ui.leaf_band({5: 1.0}, {}, (0, 2))
    d = app.dashboard("vertical", 2, (0.4, 0.8), "planta", (0, 2))
    p = app.Probe(temp, wet)
    d.render(app.Reading(p, p, 4.0, 1), 1, 300, [], NOW)
    assert d._leaf == pytest.approx((low, high))


@pytest.mark.parametrize("look", app.GRAPHICS)
def test_leaf_range_is_visible(look, leaf):
    p = app.Probe(23.8, 78.5)
    data = [app.Sample(NOW - 60 * m, p, p) for m in range(90, -1, -1)]
    leaf(1)
    one, many = (app.dashboard(look, 2, (0.4, 0.8), "planta", span).render(
        app.Reading(p, p, 4.0, 1), 1, 300, data, NOW) for span in ((1, 1), (0, 2)))
    assert one.tobytes() != many.tobytes()


def test_console_leaf_range(leaf):
    leaf(1)
    r = app.Reading(app.Probe(25.2, 65.5), app.Probe(23.8, 78.5), 4.5, 1)
    state = staged(snapshot(r), "planta", [0, 2])
    out = text(state)
    assert "planta 0,4 až 0,8  AKURÁT  vhodná vlhkosť 68 až 80 %" in out
    assert "  list o 0 až 2 °C chladnejší: VPD 0,30 až 0,63, najlepšia vlhkosť 74 %" in out
    assert "list o" not in text(staged(snapshot(r), "planta", 1)) + text(state, width=79)
    for height in (24, 40):
        lines = konzola.screen(state, NOW, 80, height, False)
        assert max(map(len, lines)) <= 80 and len(lines) < height - 2


def test_best_humidity_keeps_the_whole_range_inside():
    """Pri najlepšej vlhkosti je VPD vhodné pre list o 0 aj o 2 °C chladnejší."""
    for name, goal in app.STAGES.items():
        for temp in (20, 24, 26):
            best = konzola.humidity_for(temp, sum(goal) / 2, 1)
            low, high = (ui.vpd_at(temp, best, drop) for drop in (2, 0))
            if name != "predkvet":  # jeho rozsah 0,2 kPa je užší než rozpätie
                assert goal[0] <= low < high <= goal[1], (name, temp)
            assert goal[0] - low == pytest.approx(high - goal[1], abs=0.02)


def test_installer_moves_old_leaf_defaults(tmp_path):
    """Pôvodná predvolená hodnota sa zmení na rozmedzie, vlastná ostane."""
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    start = script.index("sed -i -e '/^; o koľko °C je list")
    command = script[start:script.index('"$ETC/config.ini"', start)]
    first = "; o koľko °C je list chladnejší než vzduch, 0 = VPD vzduchu\nlist_rozdiel = {}\n"
    second = "; mení to aj číslo za fázou: sudo boxmon faza planta 1.5\nlist_rozdiel = {}\n"
    path = tmp_path / "c.ini"
    for old, value, expected in ((first, "0", "0-2"), (first, "2.2", "2.2"), (second, "2", "0-2"),
                                 (second, "0", "0"), (second, "1.5", "1.5")):
        path.write_text(old.format(value), encoding="utf-8")
        import subprocess
        subprocess.run(["bash", "-c", command + f" {path}"], check=True)
        assert path.read_text(encoding="utf-8") == old.format(expected)


STAGE_NAMES = [name.upper() for name in app.STAGES] + ["VLASTNÁ"]


def test_stage_names_fit():
    """Fáza a rozsah sa vojdú vedľa seba do najužších miest, jemným aj väčším bodom."""
    import pixelart
    for name, goal in zip(STAGE_NAMES, [*app.STAGES.values(), (0.4, 1.6)]):
        for width, room in ((pismo.text_width, 126), (pixelart.text_width, 66)):
            assert width(name) + width(ui.span_text(goal)) + 2 <= room, name


def test_zones_match_stages():
    """Zóny na seba nadväzujú a tie s názvom fázy majú aj jej rozsah."""
    assert [z[2] for z in ui.ZONES[:-1]] == [z[1] for z in ui.ZONES[1:]] and ui.ZONES[0][1] == 0
    named = {name: (low, high) for name, low, high, _ in ui.ZONES}
    assert {n: named[n.upper()] for n in ("planta", "rast", "zretie")} == {
        n: app.STAGES[n] for n in ("planta", "rast", "zretie")}


def test_state_does_not_flicker():
    line = dict(enumerate([0.6, 0.79, 0.805, 0.79, 0.81, 0.9, 0.81, 0.79, 0.7, 0.2]))
    assert list(ui.states(line, (0.4, 0.8)).values()) == [1, 1, 1, 1, 1, 2, 2, 2, 1, 0]
    assert ui.states({}, (0.4, 0.8)) == {}


def test_free_spot_avoids_lines():
    line = {x: 10 for x in range(200)}
    assert ui.free_spot([line], 40, 9, [(6, 4), (6, 40)]) == (6, 40)


@pytest.mark.parametrize("look", app.GRAPHICS)
def test_every_stage_in_every_look(look):
    """Každá fáza, aj krajné vlastné rozsahy, a merania na okrajoch sa dajú nakresliť."""
    goals = [(name, goal) for name, goal in app.STAGES.items()] + [
        (app.OWN_STAGE, goal) for goal in ((0.4, 1.6), (0, 0.1), (1.9, 10), (3, 9))]
    pictures = set()
    for stage, goal in goals:
        for t, h in ((25, 60), (-39.9, 100), (84.9, 0)):
            p = app.Probe(t, h)
            data = [app.Sample(NOW - 60 * m, p, p) for m in range(90, -1, -1)]
            d = app.dashboard(look, 2, goal, stage, (0.2, 4.2))
            img = d.render(app.Reading(p, p, 4.0, 1), 1, 300, data, NOW)
            assert img.size == (480, 320)
            if t == 25:
                pictures.add(img.tobytes())
    assert len(pictures) == len(goals)


@pytest.mark.parametrize("look", ("mapa", "mapapixel"))
def test_map(look, leaf):
    """Poloha na mape, hranice zón a odporúčaná vlhkosť vychádzajú z toho istého VPD."""
    for drop in (0, 2.2):
        leaf(drop)
        d = app.dashboard(look, 2, (0.4, 0.8), "planta", (drop, drop))
        p = app.Probe(24, 70)
        data = [app.Sample(NOW - 60 * m, p, p) for m in range(60, -1, -1)]
        d.render(app.Reading(p, p, 4.0, 1), 1, 300, data, NOW)
        for temp in (17, 24, 31):
            for vpd in (0.1, 0.4, 0.8, 1.2):
                assert app.Probe(temp, d.humidity_for(temp, vpd)).vpd_kpa == pytest.approx(vpd)
        left, top, width, height = d.MAP
        plot = Image.new("RGB", (width, height))
        d._zones(plot)
        inside = d._spot(24, d.humidity_for(24, 0.6))
        outside = d._spot(24, d.humidity_for(24, 1.4))
        x, y = inside[0] - left, inside[1] - top
        assert plot.getpixel((x, y)) == kulisy.mix(ui.ZONES[1][3], (22, 38, 44), 0.3)
        assert plot.getpixel((outside[0] - left, y)) == kulisy.mix(
            ui.ZONES[3][3], (22, 38, 44), 0.68)


def test_map_grows_with_extremes():
    p, warm = app.Probe(-12, 20), app.Probe(41, 95)
    d = app.dashboard("mapa", 2)
    d.render(app.Reading(warm, warm, 4.0, 1), 1, 300,
             [app.Sample(NOW - 120, p, p), app.Sample(NOW - 60, warm, warm)], NOW)
    assert d._temp[0] <= -12 and d._temp[1] >= 41 and d._hum <= 20
    assert d._spot(-12, 20) != d._spot(41, 95)


@pytest.mark.parametrize("hour", ("20:40", "08:48", "22:22", "00:00"))
def test_clock_does_not_touch_the_date(hour):
    import pixelart
    assert 4 + sum(len(pixelart._BIG[c].split(" ")[0]) + 1
                   for c in hour) - 1 < pixelart.CLOCK_DATE_X
    assert pixelart.CLOCK_DATE_X + pixelart.text_width("28.08.26") <= pixelart.LEFT_W + 1


def test_installer_copies_every_module():
    script = (ROOT / "install.sh").read_text(encoding="utf-8")
    line = script.split("install -o root -g root -m 0644 boxmon.py")[1].split('"$APP/"')[0]
    assert {p.name for p in ROOT.glob("*.py")} == {"boxmon.py", *line.replace("\\", " ").split()}
