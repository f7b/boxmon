#!/usr/bin/env python3
"""Živý výpis meraní do terminálu, napríklad cez SSH.

  boxmon                živý výpis, ukončí ho Ctrl+C
  boxmon --raz          vypíše hodnoty raz a skončí
  boxmon --json         surové údaje pre ďalšie spracovanie

V živom výpise klávesy 1 až 5 alebo šípky prepnú fázu rastu, s ktorou sa VPD porovnáva.
Mení sa iba tento pohľad, displej a nastavenie ostanú.

Iba číta súbor, ktorý služba boxmon každé 2 sekundy zapisuje do pamäte. K stanici
ani k displeju nepristupuje, preto ho môže spustiť každý používateľ aj viackrát naraz.
"""
from __future__ import annotations

import argparse
import json
import math
import os
import select
import shutil
import signal
import sys
import termios
import time
import tty

STATE_FILE = "/run/boxmon/stav.json"
FRESH = 15  # po toľkých sekundách bez zápisu služba nebeží alebo zamrzla
COLORS = {"stanica": "38;5;223", "sonda": "38;5;123", "dim": "38;5;108",
          "ok": "38;5;150", "alert": "38;5;209", "bold": "1", "faint": "38;5;242",
          "up": "38;5;209", "down": "38;5;74", "nizko": "38;5;75", "dobre": "38;5;114",
          "vysoko": "38;5;209", "zvolena": "1;38;5;16;48;5;150", "nahlad": "1;38;5;16;48;5;223"}
STATES = (("nizko", "PRIVLHKO"), ("dobre", "AKURÁT"), ("vysoko", "PRISUCHO"))


def num(value: float | None, digits: int) -> str:
    if value is None:
        return "--"
    text = f"{value:.{digits}f}"
    return (text.lstrip("-") if float(text) == 0 else text).replace(".", ",")


def age_text(seconds: float) -> str:
    if seconds < 60:
        return f"{int(seconds)} s"
    return f"{int(seconds // 60)} min" if seconds < 3600 else f"{int(seconds // 3600)} h"


def tendency(change: float | None, digits: int) -> tuple[str, str, str]:
    """Šípka, zmena so znamienkom a farba. Rozhoduje to, čo je naozaj vidno."""
    if change is None:
        return " ", "--", "faint"
    shown = round(change, digits)
    if shown > 0:
        return "↗", "+" + num(change, digits), "up"
    return ("↘", num(change, digits), "down") if shown < 0 else ("→", num(0, digits), "dim")


def state_of(value: float, goal) -> int:
    """0 pod vhodným rozsahom, 1 v ňom, 2 nad ním."""
    return (value >= goal[0]) + (value > goal[1])


def saturation(t: float) -> float:
    """Tlak nasýtenej pary; tu ešte raz, aby výpis nemusel načítať celé kreslenie."""
    return 0.6108 * math.exp(17.27 * t / (t + 237.3))


def humidity_for(temp: float, vpd: float, leaf_drop: float) -> float:
    return 100 * (saturation(temp - leaf_drop) - vpd) / saturation(temp)


def good_humidity(temp: float, goal, leaf_drop: float) -> str:
    """Vlhkosť, ktorá má pri tejto teplote vzduchu vhodné VPD; na mraze nemusí existovať."""
    low, high = (humidity_for(temp, vpd, leaf_drop) for vpd in (goal[1], goal[0]))
    low, high = max(0, math.ceil(low)), min(100, math.floor(high))
    return f"{low} až {high} %" if low <= high else "--"


def leaf_text(temp: float, humidity: float, goal, leaf) -> str:
    """Kam až siaha VPD v rozmedzí teplôt listu a vlhkosť, pri ktorej je najbližšie k stredu."""
    low, high = (num(max(0, saturation(temp - drop) - saturation(temp) * humidity / 100), 2)
                 for drop in reversed(leaf))
    drop = " až ".join(f"{v:g}".replace(".", ",") for v in leaf)
    text = f"  list o {drop} °C chladnejší: VPD {low} až {high}"
    best = humidity_for(temp, sum(goal) / 2, sum(leaf) / 2)
    return text + (f", najlepšia vlhkosť {best:.0f} %" if 0 <= best <= 100 else "")


def scale(series: dict, value: float | None, width: int, goal=None) -> list[tuple[str, str]]:
    """Mierka od minima po maximum: bod je aktuálna hodnota, krížik priemer.

    S vhodným rozsahom goal je úsek v ňom hrubý a zelený, pod ním modrý, nad ním červený.
    """
    low, high = series["min"], series["max"]
    marks = {}
    if low is not None:
        for mark, at, color in (("┼", series["priemer"], "dim"), ("●", value, series["meno"])):
            if at is not None:
                part = (at - low) / (high - low) if high > low else 0.5
                marks[round(min(1, max(0, part)) * (width - 1))] = mark, color
    parts = [("├", "faint")]
    for x in range(width):
        part = marks.get(x, ("─", "faint"))
        if x not in marks and goal and low is not None:
            state = state_of(low + (high - low) * x / (width - 1), goal)
            part = "━" if state == 1 else "─", STATES[state][0]
        if parts[-1][1] == part[1]:  # rovnaká farba za sebou je jeden úsek
            parts[-1] = parts[-1][0] + part[0], part[1]
        else:
            parts.append(part)
    return [*parts, ("┤", "faint")]


def stage_tabs(state: dict, chosen: str, short: bool) -> list[tuple[str, str]]:
    """Prepínač fáz: zvolená je vyznačená, pri náhľade má nastavená hviezdičku."""
    current = state["ciel"]["faza"]
    names = [(str(i), name) for i, name in enumerate(state["fazy"], 1)]
    if current not in state["fazy"]:
        names.append(("0", current))
    parts = [("fáza  ", "faint")]
    for key, name in names:
        star = "*" if name == current != chosen else ""
        if name == chosen:
            parts.append((f"[{key} {name}]", "zvolena" if name == current else "nahlad"))
        else:
            parts.append((f" {key}{star} " if short else f" {key} {name}{star} ", "dim"))
    return parts


def screen(state: dict | None, now: float, width: int, height: int, color: bool,
           preview: str | None = None) -> list[str]:
    def paint(text: str, name: str) -> str:
        return f"\x1b[{COLORS[name]}m{text}\x1b[0m" if color else text

    if state and state.get("pasmo") and state["pasmo"] != os.environ.get("TZ"):
        os.environ["TZ"] = state["pasmo"]  # rovnaký čas ako na displeji
        time.tzset()
    if state is None:
        return [paint("Služba boxmon nebeží.", "alert"),
                "Stav: systemctl status boxmon   Štart: sudo systemctl start boxmon"]
    current = state.get("ciel") if state.get("fazy") else None
    stage = preview if current and preview in state["fazy"] else current and current["faza"]
    goal, leaf = None, state.get("list", 0)
    leaf = tuple(leaf) if isinstance(leaf, (list, tuple)) else (leaf, leaf)
    if current:
        goal = state["fazy"].get(stage) or (current["od"], current["do"])
    frozen = now - state["cas"]
    clock = time.strftime("%d.%m.%y %H:%M:%S", time.localtime(now))
    if state["ntp"] is False:
        clock += " (bez NTP)"
    age = state["vek"]
    if abs(frozen) > FRESH:
        status, tone = f"služba neodpovedá {age_text(abs(frozen))}", "alert"
    else:
        status, tone = {
            "ok": (f"naživo, pred {age_text(age or 0)}", "ok"),
            "hladam": ("hľadám stanicu", "alert"),
            "bluetooth": ("Bluetooth nedostupný", "alert"),
        }.get(state["stav"], (f"bez signálu {age_text(age or 0)}", "alert"))
    lines = [f"{paint('boxmon', 'bold')}  {clock}", paint(status, tone) + (
        "" if state["bateria"] is None else f"   batéria {state['bateria']} %"), ""]

    # Mierka potrebuje široké okno. V užšom ostanú čísla, v telefóne iba šípka zmeny.
    bar = min(80, width - 60) if width >= 80 else 0
    small, hours = width < 56, f"posledných {state['hodin']} h"
    if bar:
        head = f"{'':11}{'teraz':>7}   zmena/h{'min':>9}  {hours:^{bar}}  {'max':<5}{'priemer':>9}"
    elif small:
        head = f"{'':9}{'teraz':>6}  {'min':>6}{'max':>6}{'ø':>6}"
    else:
        head = f"{'':11}{'teraz':>7}   zmena/h{'min':>9}{'max':>8}{'priemer':>9}"
    lines.append(paint(head, "faint"))
    for i, metric in enumerate(state["veliciny"]):
        if i and height >= 24:
            lines.append("")
        limits = goal if metric["nazov"].startswith("VPD") else None
        title = paint(metric["nazov"], "bold")
        if limits:
            title += paint(f"  {stage} {num(goal[0], 1)} až {num(goal[1], 1)}", "dobre")
            # Rovnako ako žabka: rozhoduje sonda, bez nej stanica
            vpd, temp = (None if abs(frozen) > FRESH else m["rady"][-1]["teraz"]
                         for m in (metric, state["veliciny"][0]))
            advice = []
            if vpd is not None:
                tone, word = STATES[state_of(vpd, goal)]
                humidity = good_humidity(temp, goal, sum(leaf) / 2)
                advice = [paint(word, tone), paint(f"vhodná vlhkosť {humidity}", "dim")]
            if width >= 72:
                title = "  ".join([title, *advice])
            elif advice:
                title += "\n  " + "  ".join(advice)
        lines += title.split("\n")
        for series in metric["rady"]:
            digits, name = metric["miest"], series["meno"]
            late = abs(frozen) > FRESH
            value = None if late else series["teraz"]
            arrow, change, tone = tendency(None if late else series.get("zmena"), digits)
            low, high, mean = (num(series[k], digits) for k in ("min", "max", "priemer"))
            if small:
                lines.append(paint(f"  {name:7}", name) + paint(f"{num(value, digits):>6}", "bold")
                             + paint(f" {arrow}", tone) + f"{low:>6}{high:>6}{mean:>6}")
                continue
            text = (paint(f"  {name:9}", name) + paint(f"{num(value, digits):>7}", "bold")
                    + paint(f"   {arrow} {change:<6}", tone) + f"{low:>8}")
            if bar:
                text += " " + "".join(paint(part, color) for part, color
                                      in scale(series, value, bar, limits) if part)
                text += f" {high:<5}" + paint(f"{mean:>9}", "dim")
            else:
                text += f"{high:>8}" + paint(f"{mean:>9}", "dim")
            lines.append(text)
        if limits and vpd is not None and leaf[0] < leaf[1] and width >= 80 and height >= 24:
            wet = state["veliciny"][1]["rady"][-1]["teraz"]
            lines.append(paint(leaf_text(temp, wet, goal, leaf), "dim"))
    gap = [""] if height >= 22 else []
    if goal:
        tabs = stage_tabs(state, stage, width < 72)
        if color:  # zvolenú fázu vyznačí podklad, zátvorky sú iba pre výpis bez farieb
            tabs = [(text.replace("[", " ").replace("]", " "), name) for text, name in tabs]
        lines += [*gap, "".join(paint(*part) for part in tabs)]
    if goal and stage != current["faza"]:
        command = paint(f"sudo boxmon faza {stage}", "bold")
        lines += [*gap, f"Displej ostáva na fáze {current['faza']}. Zmení to: {command}"
                  if width >= 72 else f"Nastaví ju: {command}"]
    else:
        lines += [*gap, paint("@..@ ", "ok") + state["sprava"]]
    return lines


def switch(state: dict | None, preview: str | None, keys: bytes) -> str | None:
    """Fáza po stlačení kláves: číslo ju vyberie, šípky posunú, 0 vráti nastavenú."""
    if not state or not state.get("fazy"):
        return preview
    names = list(state["fazy"])
    keys = keys.replace(b"\x1bO", b"\x1b[")
    while keys:
        if keys[:3] in (b"\x1b[C", b"\x1b[D"):
            now = preview or state["ciel"]["faza"]
            step = 1 if keys[2:3] == b"C" else -1
            at = names.index(now) if now in names else (-1 if step == 1 else 0)
            preview, keys = names[(at + step) % len(names)], keys[3:]
            continue
        if keys[:1] == b"\x1b":  # iná špeciálna klávesa, jej číslice nie sú voľba fázy
            break
        if keys[:1] == b"0":
            preview = None
        elif keys[:1].isdigit() and int(keys[:1]) <= len(names):
            preview = names[int(keys[:1]) - 1]
        keys = keys[1:]
    return None if preview == state["ciel"]["faza"] else preview


def load(path: str) -> dict | None:
    try:
        with open(path, encoding="utf-8") as f:
            return json.load(f)
    except (OSError, ValueError):
        return None


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="boxmon", description="Merania v termináli")
    parser.add_argument("--raz", action="store_true", help="vypíše hodnoty raz a skončí")
    parser.add_argument("--json", action="store_true", help="surové údaje")
    parser.add_argument("--subor", default=STATE_FILE, help=argparse.SUPPRESS)
    args = parser.parse_args(argv)
    if hasattr(sys.stdout, "reconfigure"):
        sys.stdout.reconfigure(encoding="utf-8", errors="replace")
    live = sys.stdout.isatty() and not (args.raz or args.json)
    color = sys.stdout.isatty() and "NO_COLOR" not in os.environ

    if not live:
        state = load(args.subor)
        if args.json:
            print(json.dumps(state, ensure_ascii=False))
        else:
            size = shutil.get_terminal_size((100, 24))
            print("\n".join(screen(state, time.time(), size.columns, size.lines, color)))
        return 0 if state and abs(time.time() - state["cas"]) <= FRESH else 1

    def stop(*_) -> None:
        raise KeyboardInterrupt

    signal.signal(signal.SIGTERM, stop)
    signal.signal(signal.SIGHUP, stop)
    preview, before = None, None
    keyboard = sys.stdin is not None and sys.stdin.isatty()
    try:
        if keyboard:  # klávesy prídu hneď a nevypisujú sa, Ctrl+C funguje ďalej
            before = termios.tcgetattr(sys.stdin)
            tty.setcbreak(sys.stdin)
        sys.stdout.write("\x1b[?1049h\x1b[?25l\x1b[?7l")  # vedľajšia obrazovka bez kurzora
        while True:
            state, size = load(args.subor), shutil.get_terminal_size()
            lines = screen(state, time.time(), size.columns, size.lines, color, preview)
            hint = "Ctrl+C koniec"
            if keyboard and state and state.get("fazy"):
                hint = ("1 až 5 alebo ← → prepne fázu   0 späť   " if size.columns >= 56
                        else "1-5 fáza  0 späť  ") + hint
            lines += ["", hint]
            sys.stdout.write("\x1b[H" + "".join(line + "\x1b[K\n" for line in
                                                lines[:size.lines - 1]) + "\x1b[J")
            sys.stdout.flush()
            if not keyboard:
                time.sleep(1)
            elif select.select([sys.stdin], [], [], 1)[0]:
                keys = os.read(sys.stdin.fileno(), 64)
                keyboard = bool(keys)  # prázdne znamená zavretý vstup
                preview = switch(state, preview, keys)
    except KeyboardInterrupt:
        return 0
    finally:
        if before:
            try:
                termios.tcsetattr(sys.stdin, termios.TCSADRAIN, before)
            except (OSError, termios.error):
                pass
        try:
            sys.stdout.write("\x1b[?7h\x1b[?25h\x1b[?1049l")
            sys.stdout.flush()
        except OSError:
            pass  # spojenie SSH medzitým spadlo


if __name__ == "__main__":
    sys.exit(main())
