#!/usr/bin/env python3
"""VIVOSUN AeroLab THB1S -> 3.5inch RPi LCD, lokálne a bez siete.

Aktuálne hodnoty berie z Bluetooth vysielania stanice. Ak je to povolené, na
chvíľu sa k nej aj pripojí: načíta uloženú históriu, a keď vysielanie nepočuť,
vypýta si hodnoty priamo. Hodnoty idú rovno na displej, sieť služba nepoužíva.

  boxmon.py scan               vypíše stanice v dosahu
  boxmon.py pripoj             vyskúša pripojenie k stanici
  boxmon.py otoc               otočí obraz o 180° a späť
  boxmon.py grafika [MENO]  prepne vzhľad displeja aj za behu služby
  boxmon.py zona [PASMO]       vypíše alebo zmení časové pásmo
  boxmon.py faza [FAZA [°C]]   vypíše alebo zmení fázu rastu a teplotu listu
  boxmon.py demo               ukáže na displeji skúšobné hodnoty
  boxmon.py nahlad out.png     uloží skúšobnú obrazovku do PNG
  boxmon.py import export.csv  doplní grafy z exportu aplikácie VIVOSUN
  boxmon.py run                ostrá prevádzka (spúšťa systemd)

Formát vysielania zdokumentoval projekt sormy/vivosun-thermo-hass (MIT).
"""
from __future__ import annotations

import argparse
import asyncio
import bisect
import configparser
import csv
import dataclasses
import glob
import itertools
import json
import logging
import math
import os
import re
import signal
import socket
import struct
import sys
import time
import zoneinfo
from dataclasses import dataclass
from typing import ClassVar, NamedTuple

from PIL import Image, ImageChops

sys.path.insert(0, os.path.dirname(os.path.realpath(__file__)))  # kvôli python3 -I
from obraz import MAX_GAP, WINDOWS, Dashboard, num, saturation  # noqa: E402

LOG = logging.getLogger("boxmon")
DEFAULT_CONFIG = "/etc/boxmon/config.ini"
LOOKS = {
    "modern": "všetky hodnoty a tri grafy, jemné body",
    "pixelart": "to isté, väčšie body",
    "vertical": "veľké čísla vedľa seba, krivka pod nimi, jemné body",
    "verticalpixel": "to isté, väčšie body",
    "wide": "veľké čísla pod sebou, krivka v nich ako hladina, jemné body",
    "widepixel": "to isté, väčšie body",
    "mapa": "teplota a vlhkosť na mape VPD so zónami, jemné body",
    "mapapixel": "to isté, väčšie body",
}
GRAPHICS = tuple(LOOKS)
# Mená z predošlých verzií, aby po aktualizácii platilo staršie nastavenie
OLD_NAMES = {"chalupka": "modern", "povodna": "pixelart", "velka": "vertical",
             "velka-povodna": "verticalpixel", "hladina": "wide", "hladina-povodna": "widepixel"}
DEFAULT_ZONE = "Europe/Prague"
# Vhodné VPD v kPa podľa fázy rastu. Pri „vlastna“ platí vpd_od a vpd_do z nastavenia.
STAGES = {"planta": (0.4, 0.8), "rast": (0.8, 1.2), "predkvet": (1.0, 1.2),
          "kvet": (1.0, 1.5), "zretie": (1.2, 1.6)}
OLD_STAGES = {"seedling": "planta", "vegetative": "rast", "earlyflower": "predkvet",
              "flowering": "kvet", "lateflower": "zretie"}
OWN_STAGE = "vlastna"
# O koľko °C býva list chladnejší než vzduch. Presne to nevieme, preto rozmedzie: hodnoty sa
# počítajú z jeho stredu a displej aj konzola ukážu, kam až VPD v ňom siaha.
LEAF_RANGE = (0.0, 2.0)
MAC_RE = re.compile(r"^([0-9A-F]{2}:){5}[0-9A-F]{2}$")


class ConfigError(Exception):
    """Chyba v nastavení, ktorú musí opraviť používateľ."""


# --------------------------------------------------------------------------
# Dekódovanie vysielania
# --------------------------------------------------------------------------
# Dáta za ID výrobcu, little-endian:
#   0  MAC odzadu (6 B)      6  batéria [mV], uint16
#   8  teplota stanice       10 vlhkosť stanice        int16 / 16
#   12 teplota sondy         14 vlhkosť sondy          int16 / 16, -1 = chýba
#   16 sekundy od zapnutia, uint32
MANUFACTURER_IDS = (0x0019, 0x8019)  # druhé ID nasleduje po stlačení tlačidla
FRAME = struct.Struct("<6sHhhhhI")


@dataclass(frozen=True)
class Probe:
    temp_c: float
    humidity: float
    leaf_drop: ClassVar[float] = 0.0  # o koľko °C je list chladnejší, pozri use_leaf

    @property
    def vpd_kpa(self) -> float:
        """Tlak nasýtenej pary pri teplote listu mínus skutočný tlak pary vo vzduchu."""
        air = saturation(self.temp_c) * self.humidity / 100
        return max(0.0, saturation(self.temp_c - self.leaf_drop) - air)


@dataclass(frozen=True)
class Reading:
    main: Probe
    external: Probe | None
    battery_v: float | None  # pozná ju iba vysielanie
    counter: int

    @property
    def battery_pct(self) -> int | None:
        if self.battery_v is None:
            return None
        # Hrubý odhad pre 3 alkalické AAA: 3,3 V prázdne, 4,8 V plné.
        return round(min(max((self.battery_v - 3.3) / 1.5, 0), 1) * 100)


class Sample(NamedTuple):
    t: float  # unixový čas
    main: Probe
    external: Probe | None


def _probe(raw_t: int, raw_h: int) -> Probe | None:
    if raw_t == -1 or raw_h == -1:
        return None
    temp, humidity = raw_t / 16, raw_h / 16
    if not (-40 <= temp <= 85 and 0 <= humidity <= 105):
        return None
    return Probe(temp, min(humidity, 100.0))


def decode(payload: bytes, mac: str) -> Reading | None:
    """Dekóduje a overí rámec. Cudzí, krátky alebo nezmyselný vráti None."""
    if not FRAME.size <= len(payload) <= 32:
        return None
    raw_mac, mv, t1, h1, t2, h2, counter = FRAME.unpack_from(payload)
    if raw_mac[::-1] != bytes.fromhex(mac.replace(":", "")):
        return None
    main = _probe(t1, h1)
    if main is None:
        return None
    return Reading(main, _probe(t2, h2), mv / 1000, counter)


class Decoder:
    """Vyberá čerstvé rámce jednej stanice.

    BlueZ drží posledný rámec každého ID, takže popri novom posiela aj starý.
    Platí ten, ktorý sa zmenil. Nezmenené dáta sa nepovažujú za nové meranie.
    """

    def __init__(self, mac: str):
        self.mac = mac
        self._seen: dict[int, bytes] = {}

    def feed(self, address: str, manufacturer_data: dict[int, bytes]) -> Reading | None:
        if address.upper() != self.mac:
            return None
        fresh = []
        for mid in MANUFACTURER_IDS:
            payload = manufacturer_data.get(mid)
            if payload is None or self._seen.get(mid) == payload:
                continue
            self._seen[mid] = bytes(payload)
            reading = decode(payload, self.mac)
            if reading:
                fresh.append(reading)
        return max(fresh, key=lambda r: r.counter, default=None)


# --------------------------------------------------------------------------
# Pripojenie k stanici
# --------------------------------------------------------------------------
# Protokol zdokumentoval sormy/vivosun-thermo. Posielajú sa iba tieto tri
# príkazy a všetky len čítajú. Stanica pustí iba zariadenie, ktoré sa k nej
# prvýkrát pripojilo v režime párovania.
CHAR_COMMAND = "0000fff5-0000-1000-8000-00805f9b34fb"
CHAR_RESULT = "0000fff3-0000-1000-8000-00805f9b34fb"
CMD_STATUS, CMD_MAIN, CMD_EXTERNAL = b"\x0d", b"\x11\x00", b"\x11\x01"
RECORD = struct.Struct("<2sHhh12b")
RECORD_INTERVAL = 60  # potvrdil to aj export z aplikácie VIVOSUN


def decode_status(data: bytes) -> Reading | None:
    if not 11 <= len(data) <= 32 or data[:1] != CMD_STATUS:
        return None
    t1, h1, _, t2, h2 = struct.unpack_from("<hhhhh", data, 1)
    main = _probe(t1, h1)
    return Reading(main, _probe(t2, h2), None, 0) if main else None


def decode_records(packets, command: bytes) -> dict[int, Probe]:
    """Paket histórie: číslo záznamu, prvé meranie a šesť rozdielov k ďalším."""
    result: dict[int, Probe] = {}
    for data in packets:
        if len(data) < RECORD.size or data[:2] != command:
            continue
        _, index, temp, hum, *deltas = RECORD.unpack_from(data)
        if temp == -1 or hum == -1:
            continue
        for i in range(7):
            if i:
                temp += deltas[2 * i - 2]
                hum += deltas[2 * i - 1]
            probe = _probe(temp, hum)
            if probe is None:
                break
            result[index + i] = probe
    return result


def record_is_latest(last_index: int, counter: int) -> bool:
    """Číslo posledného záznamu musí sedieť s vekom stanice (posledný paket
    nemusí byť plný, preto rezerva). Inak radšej nič než zle umiestnený graf.
    """
    diff = (counter // RECORD_INTERVAL - last_index) % 65536
    return min(diff, 65536 - diff) <= 8


def place_records(main: dict[int, Probe], external: dict[int, Probe],
                  counter: int, now: float) -> list[Sample]:
    if not main:
        return []
    last = max(main)
    if not record_is_latest(last, counter):
        LOG.warning("Históriu zo stanice neviem spoľahlivo časovo zaradiť "
                    "(záznam %d, vek stanice %d s), skús import CSV", last, counter)
        return []
    return [Sample(now - (last - i) * RECORD_INTERVAL, probe, external.get(i))
            for i, probe in sorted(main.items())]


async def ask(client, command: bytes, quiet: float, limit: int) -> list[bytes]:
    """Pošle príkaz a zbiera odpovede, kým stanica na chvíľu nestíchne."""
    queue: asyncio.Queue = asyncio.Queue()
    packets: list[bytes] = []
    await client.start_notify(CHAR_RESULT, lambda _, data: queue.put_nowait(bytes(data)))
    try:
        char = client.services.get_characteristic(CHAR_COMMAND)
        if char is None:
            raise RuntimeError("zariadenie nemá očakávané rozhranie THB1S")
        await client.write_gatt_char(char, bytearray(command),
                                     response="write" in char.properties)
        wait = 5.0
        while len(packets) < limit:
            try:
                packets.append(await asyncio.wait_for(queue.get(), wait))
            except asyncio.TimeoutError:
                return packets
            wait = quiet
        if limit > 1:
            raise RuntimeError("história je nečakane dlhá")
        return packets
    finally:
        await client.stop_notify(CHAR_RESULT)


async def station(mac: str, adapter: str, history: bool):
    """Pripojí sa, prečíta hodnoty (a históriu) a hneď sa odpojí."""
    from bleak import BleakClient

    options = {"adapter": adapter} if adapter else {}
    result = None
    try:
        async with BleakClient(mac, timeout=30, **options) as client:
            result = await read_station(client, history)
    except Exception as err:
        # Staršie verzie bleak občas hlásia EOFError až pri odpojení, údaje sú už celé.
        if result is None:
            raise
        LOG.debug("Odpojenie od stanice: %s: %s", type(err).__name__, err)
    return result


async def read_station(client, history: bool):
    reply = await ask(client, CMD_STATUS, 1, 1)
    reading = decode_status(reply[0]) if reply else None
    if reading is None:
        raise RuntimeError("stanica neodpovedala; treba ju raz pripojiť v režime párovania")
    if not history:
        return reading, {}, {}
    main = decode_records(await ask(client, CMD_MAIN, 2, 20000), CMD_MAIN)
    external = {}
    if reading.external:
        external = decode_records(await ask(client, CMD_EXTERNAL, 2, 20000), CMD_EXTERNAL)
    return reading, main, external


# --------------------------------------------------------------------------
# História pre grafy
# --------------------------------------------------------------------------
class History:
    """Jedna vzorka v každej minúte, uchováva sa 7 dní bez ohľadu na rozsah grafu.

    Raspberry Pi 3 nemá zálohované hodiny. Po štarte môže čas meškať a potom
    skočiť, preto sa pri skoku posunú vzorky z tohto behu; uložené majú čas dobrý.
    Medzery dopĺňa história načítaná zo stanice.
    """

    INTERVAL = 60
    SAVE_EVERY = 900

    def __init__(self, path: str | None, mac: str, hours: int = 168):
        self.path, self.mac, self.keep = path, mac, hours * 3600
        self.stored: list[Sample] = self._load() if path else []
        self.own: list[Sample] = []  # vzorky z tohto behu
        self.version = 0  # mení sa s každou úpravou
        self._offset = time.time() - time.monotonic()
        self._minute = -1  # posledná uložená minúta
        self._saved = time.monotonic()

    def _load(self) -> list[Sample]:
        def probe(t: str, h: str) -> Probe | None:
            if not t:
                return None
            p = Probe(float(t), float(h))
            if not (-40 <= p.temp_c <= 85 and 0 <= p.humidity <= 100):
                raise ValueError("hodnota mimo rozsahu")
            return p

        result: list[Sample] = []
        try:
            with open(self.path, encoding="ascii") as f:
                if f.readline().strip() != self.mac:
                    return []  # história patrí inej stanici
                for line in itertools.islice(f, self.keep // self.INTERVAL + 10):
                    try:
                        t, t1, h1, t2, h2 = line.strip().split(";")
                        main = probe(t1, h1)
                        if main and math.isfinite(float(t)):
                            result.append(Sample(float(t), main, probe(t2, h2)))
                    except ValueError:
                        continue  # poškodený riadok
        except FileNotFoundError:
            pass
        except (OSError, ValueError) as err:
            LOG.warning("História sa nedá načítať: %s", err)
        return sorted(result, key=lambda s: s.t)

    def add(self, reading: Reading) -> None:
        # Podľa hodín, nie odstupom od poslednej vzorky, inak by minúty vypadávali.
        minute = int(time.time() // self.INTERVAL)
        if minute != self._minute:
            self._minute = minute
            self.own.append(Sample(time.time(), reading.main, reading.external))
            self.version += 1

    def merge(self, records: list[Sample]) -> int:
        """Pridá merania zo stanice tam, kde vlastné chýbajú."""
        known = sorted(s.t for s in self.stored + self.own)
        limit = time.time() - self.keep

        def free(t: float) -> bool:
            i = bisect.bisect_left(known, t - 90)
            return t >= limit and (i == len(known) or known[i] > t + 90)

        new = [s for s in records if free(s.t)]
        self.own += new
        self.version += bool(new)
        return len(new)

    def tick(self) -> None:
        offset = time.time() - time.monotonic()
        jump = offset - self._offset
        if abs(jump) > 5:
            LOG.info("Systémový čas sa posunul o %.0f s, upravujem graf", jump)
            self.own = [s._replace(t=s.t + jump) for s in self.own]
            self.version += 1
        self._offset = offset
        limit = time.time() - self.keep
        if self.stored and self.stored[0].t < limit:
            self.stored = [s for s in self.stored if s.t >= limit]
        self.own = [s for s in self.own if s.t >= limit]
        if time.monotonic() - self._saved >= self.SAVE_EVERY:
            self.save()

    def visible(self, hours: int = 168) -> list[Sample]:
        """Vzorky do teraz. Kým sa čas nezosynchronizuje, uložené môžu byť „v budúcnosti“."""
        now = time.time()
        return sorted((s for s in self.stored + self.own
                       if now - hours * 3600 <= s.t <= now + 1),
                      key=lambda s: s.t)

    def save(self) -> bool:
        self._saved = time.monotonic()
        if not self.path:
            return True

        def cell(p: Probe | None) -> str:
            return f"{p.temp_c:.4f};{p.humidity:.4f}" if p else ";"

        temp = self.path + ".tmp"
        try:
            with open(temp, "w", encoding="ascii") as f:
                f.write(self.mac + "\n")
                f.writelines(f"{s.t:.0f};{cell(s.main)};{cell(s.external)}\n"
                             for s in sorted(self.stored + self.own, key=lambda s: s.t))
                f.flush()
                os.fsync(f.fileno())
            os.replace(temp, self.path)
        except OSError as err:
            LOG.warning("História sa nedá uložiť: %s", err)
            return False
        return True


# --------------------------------------------------------------------------
# Displeje
# --------------------------------------------------------------------------
# Inicializácia je prevzatá z ovládačov výrobcu (waveshare35a/35b-v2/35c). Všetky
# revízie majú radič kompatibilný s ILI9486, DC na GPIO 24 a RST na GPIO 25.
WAIT = -1  # (WAIT, milisekundy)
INIT_A = (
    (0xB0, 0x00),
    (0x11,),
    (WAIT, 255),
    (0x3A, 0x55),
    (0x36, 0x28),
    (0xC2, 0x44),
    (0xC5, 0x00, 0x00, 0x00, 0x00),
    (0xE0, 0x0F, 0x1F, 0x1C, 0x0C, 0x0F, 0x08, 0x48, 0x98, 0x37, 0x0A, 0x13, 0x04, 0x11,
     0x0D, 0x00),
    (0xE1, 0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75, 0x37, 0x06, 0x10, 0x03, 0x24,
     0x20, 0x00),
    (0xE2, 0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75, 0x37, 0x06, 0x10, 0x03, 0x24,
     0x20, 0x00),
    (0x36, 0x28),
    (0x11,),
    (0x29,),
)
INIT_B = (
    (0xB0, 0x00),
    (0x11,),
    (WAIT, 255),
    (0x21,),
    (0x3A, 0x55),
    (0xC2, 0x33),
    (0xC5, 0x00, 0x1E, 0x80),
    (0x36, 0x28),
    (0xB1, 0xB0),
    (0xE0, 0x00, 0x13, 0x18, 0x04, 0x0F, 0x06, 0x3A, 0x56, 0x4D, 0x03, 0x0A, 0x06, 0x30,
     0x3E, 0x0F),
    (0xE1, 0x00, 0x13, 0x18, 0x01, 0x11, 0x06, 0x38, 0x34, 0x4D, 0x06, 0x0D, 0x0B, 0x31,
     0x37, 0x0F),
    (0x11,),
    (WAIT, 255),
    (0x29,),
)
INIT_C = (
    (0xF1, 0x36, 0x04, 0x00, 0x3C, 0x0F, 0x8F),
    (0xF2, 0x18, 0xA3, 0x12, 0x02, 0xB2, 0x12, 0xFF, 0x10, 0x00),
    (0xF8, 0x21, 0x04),
    (0xF9, 0x00, 0x08),
    (0x36, 0x08),
    (0xB4, 0x00),
    (0xC1, 0x41),
    (0xC5, 0x00, 0x91, 0x80, 0x00),
    (0xE0, 0x0F, 0x1F, 0x1C, 0x0C, 0x0F, 0x08, 0x48, 0x98, 0x37, 0x0A, 0x13, 0x04, 0x11,
     0x0D, 0x00),
    (0xE1, 0x0F, 0x32, 0x2E, 0x0B, 0x0D, 0x05, 0x47, 0x75, 0x37, 0x06, 0x10, 0x03, 0x24,
     0x20, 0x00),
    (0x3A, 0x55),
    (0x11,),
    (0x36, 0x28),
    (WAIT, 255),
    (0x29,),
)
PANELS = {"3.5-a": INIT_A, "3.5-b": INIT_B, "3.5-c": INIT_C}


class SpiPanel:
    """3.5inch RPi LCD na SPI0. Podsvietenie svieti stále, nemá riadiaci pin."""

    size = (480, 320)
    DC, RST = 24, 25

    def __init__(self, init, hz: int = 16_000_000, invert: bool | None = None):
        import lgpio
        import spidev

        self._gpio = lgpio
        self._chip = lgpio.gpiochip_open(0)
        lgpio.gpio_claim_output(self._chip, self.DC, 0)
        lgpio.gpio_claim_output(self._chip, self.RST, 1)
        self._spi = spidev.SpiDev()
        self._spi.open(0, 0)
        self._spi.max_speed_hz = hz
        self._spi.mode = 0
        for level in (1, 0, 1):
            lgpio.gpio_write(self._chip, self.RST, level)
            time.sleep(0.12)
        for command, *data in init:
            if command == WAIT:
                time.sleep(data[0] / 1000)
                continue
            if command == 0x29:  # pred zapnutím zmaže náhodný obsah pamäte
                self.show(Image.new("RGB", self.size))
            self._cmd(command, *data)
        if invert is not None:
            self._cmd(0x21 if invert else 0x20)

    def _cmd(self, command: int, *data: int) -> None:
        # Displej má posuvný register, každý bajt preto ide ako 16-bitové slovo.
        self._gpio.gpio_write(self._chip, self.DC, 0)
        self._spi.writebytes([0, command])
        if data:
            self._gpio.gpio_write(self._chip, self.DC, 1)
            self._spi.writebytes([b for value in data for b in (0, value)])

    def show(self, img: Image.Image, rows: tuple[int, int] | None = None) -> None:
        """Pošle celý obraz alebo iba riadky od-do, aby animácia bola lacná."""
        w, h = self.size
        top, bottom = rows or (0, h)
        if rows:
            img = img.crop((0, top, w, bottom))
        self._cmd(0x2A, 0, 0, (w - 1) >> 8, (w - 1) & 255)
        self._cmd(0x2B, top >> 8, top & 255, (bottom - 1) >> 8, (bottom - 1) & 255)
        self._cmd(0x2C)
        self._gpio.gpio_write(self._chip, self.DC, 1)
        self._spi.writebytes2(rgb565(img, big_endian=True))

    def close(self) -> None:
        try:
            self.show(Image.new("RGB", self.size))
            self._cmd(0x28)
        finally:
            self._spi.close()
            self._gpio.gpiochip_close(self._chip)


class Framebuffer:
    """Displej, ktorý už obsluhuje jadro (cez dtoverlay)."""

    HDMI = ("vc4", "bcm2708", "simple", "bcm2835")

    def __init__(self, device: str):
        if device == "auto":
            device = self._find()
        if not re.fullmatch(r"/dev/fb\d+", device):
            raise ConfigError(f"Neplatný framebuffer: {device}")
        sysfs = f"/sys/class/graphics/{os.path.basename(device)}/"
        self._open(device, *(self._read(sysfs + name) for name in
                             ("virtual_size", "bits_per_pixel", "stride")))

    def _open(self, device: str, size: str, bpp: str, stride: str) -> None:
        w, h = size.split(",")
        self.size, self._bpp, self._stride = (int(w), int(h)), int(bpp), int(stride)
        if self._bpp not in (16, 32):
            raise ConfigError(f"{device}: nepodporovaných {bpp} bitov na pixel")
        self._file = open(device, "r+b", buffering=0)

    @staticmethod
    def _read(path: str) -> str:
        with open(path, encoding="ascii") as f:
            return f.read().strip()

    @classmethod
    def _find(cls) -> str:
        for path in sorted(glob.glob("/sys/class/graphics/fb[0-9]*")):
            if not cls._read(path + "/name").lower().startswith(cls.HDMI):
                return "/dev/" + os.path.basename(path)
        raise ConfigError("Nenašiel sa LCD framebuffer. Je zapnutý dtoverlay displeja?")

    def show(self, img: Image.Image, rows: tuple[int, int] | None = None) -> None:
        data = (rgb565(img, big_endian=False) if self._bpp == 16
                else img.tobytes("raw", "BGRX"))
        row = self.size[0] * self._bpp // 8
        pad = bytes(self._stride - row)
        if pad:
            data = b"".join(data[i:i + row] + pad for i in range(0, len(data), row))
        self._file.seek(0)
        view = memoryview(data)
        while view:
            view = view[self._file.write(view):]

    def close(self) -> None:
        self.show(Image.new("RGB", self.size))
        self._file.close()


def rgb565(img: Image.Image, big_endian: bool) -> bytes:
    # Vlastný prevod: Pillow 13 už formát BGR;16 nepodporuje.
    r, g, b = img.split()
    high = ImageChops.add(r.point([v & 0xF8 for v in range(256)]),
                          g.point([v >> 5 for v in range(256)]))
    low = ImageChops.add(g.point([v << 3 & 0xE0 for v in range(256)]),
                         b.point([v >> 3 for v in range(256)]))
    return Image.merge("LA", (high, low) if big_endian else (low, high)).tobytes()


# --------------------------------------------------------------------------
# Nastavenie
# --------------------------------------------------------------------------
@dataclass
class Config:
    mac: str
    adapter: str
    stale_after: float
    panel: str
    rotation: int
    spi_hz: int
    invert: bool | None
    framebuffer: str
    hours: int
    connect: bool
    vpd_range: tuple[float, float]
    graphics: str = GRAPHICS[0]
    zone: str = DEFAULT_ZONE
    stage: str = OWN_STAGE
    leaf_range: tuple[float, float] = LEAF_RANGE

    @property
    def leaf_drop(self) -> float:
        return sum(self.leaf_range) / 2


def check_zone(name: str) -> str:
    """Overí názov časového pásma, preklep by inak potichu znamenal UTC."""
    try:
        zoneinfo.ZoneInfo(name)
    except (zoneinfo.ZoneInfoNotFoundError, ValueError, OSError) as err:
        raise ConfigError(f"Časové pásmo „{name}“ neexistuje, má mať tvar Europe/Prague. "
                          "Zoznam: timedatectl list-timezones") from err
    return name


def use_zone(name: str) -> None:
    """Nastaví pásmo iba pre tento proces, systémové ostane bez zmeny."""
    os.environ["TZ"] = name
    time.tzset()


def parse_leaf(text: str) -> tuple[float, float]:
    """Rozdiel teploty listu: jedno číslo alebo rozmedzie ako 0-2."""
    number = r"(-?\d+(?:[.,]\d+)?)"
    match = re.fullmatch(rf"\s*{number}(?:\s*(?:-|–|až)\s*{number})?\s*", text)
    values = [float(v.replace(",", ".")) for v in match.groups() if v] if match else []
    if not values or not -5 <= values[0] <= values[-1] <= 10:
        raise ConfigError(f"Rozdiel teploty listu „{text}“ musí byť číslo alebo rozmedzie "
                          "ako 0-2, najmenej -5 a najviac 10 °C")
    return values[0], values[-1]


def use_leaf(drop: float) -> None:
    """Nastaví teplotu listu pre všetky výpočty VPD, aj pre už uložené merania."""
    Probe.leaf_drop = drop


def load_config(path: str, need_mac: bool = True) -> Config:
    parser = configparser.ConfigParser(interpolation=None)
    try:
        with open(path, encoding="utf-8") as f:
            parser.read_file(f)
        sensor, lcd = parser["senzor"], parser["displej"]
        mac = sensor.get("mac", "").strip().upper()
        if need_mac and not MAC_RE.match(mac):
            raise ConfigError(f"{path}: v časti [senzor] chýba platná MAC adresa")
        adapter = sensor.get("adapter", "").strip()
        if adapter and not re.fullmatch(r"hci\d+", adapter):
            raise ConfigError(f"{path}: adapter má mať tvar hci0")
        panel = lcd.get("typ", "").strip().lower()
        if panel != "framebuffer" and panel not in PANELS:
            raise ConfigError(f"{path}: typ displeja musí byť jeden z: "
                              + ", ".join([*PANELS, "framebuffer"]))
        rotation = lcd.getint("otocenie", 0)
        if rotation not in (0, 180):
            raise ConfigError(f"{path}: otocenie musí byť 0 alebo 180")
        hours = lcd.getint("graf_hodin", 2)
        if hours not in WINDOWS:
            raise ConfigError(f"{path}: graf_hodin musí byť jedno z: "
                              + ", ".join(map(str, WINDOWS)))
        graphics = lcd.get("grafika", GRAPHICS[0]).strip().lower()
        graphics = OLD_NAMES.get(graphics, graphics)
        if graphics not in GRAPHICS:
            raise ConfigError(f"{path}: grafika musí byť jedno z: " + ", ".join(GRAPHICS))
        zone = check_zone(lcd.get("casove_pasmo", DEFAULT_ZONE).strip())
        vpd_range = (lcd.getfloat("vpd_od", 0.4), lcd.getfloat("vpd_do", 1.6))
        if not 0 <= vpd_range[0] < vpd_range[1] <= 10:
            raise ConfigError(f"{path}: vpd_od musí byť menšie než vpd_do")
        stage = lcd.get("faza", OWN_STAGE).strip().lower()
        stage = OLD_STAGES.get(stage, stage)
        if stage != OWN_STAGE and stage not in STAGES:
            raise ConfigError(f"{path}: faza musí byť jedno z: "
                              + ", ".join([*STAGES, OWN_STAGE]))
        vpd_range = STAGES.get(stage, vpd_range)
        leaf_range = parse_leaf(lcd["list_rozdiel"]) if "list_rozdiel" in lcd else LEAF_RANGE
        hz = lcd.getint("spi_hz", 16_000_000)
        if not 1_000_000 <= hz <= 125_000_000:
            raise ConfigError(f"{path}: spi_hz musí byť 1000000 až 125000000")
        stale = sensor.getfloat("bez_signalu_po", 300)
        if not 30 <= stale <= 86400:
            raise ConfigError(f"{path}: bez_signalu_po musí byť 30 až 86400 sekúnd")
        return Config(mac, adapter, stale, panel, rotation, hz,
                      lcd.getboolean("inverzia") if "inverzia" in lcd else None,
                      lcd.get("framebuffer", "auto").strip(), hours,
                      sensor.getboolean("pripajat", False), vpd_range, graphics, zone,
                      stage, leaf_range)
    except ConfigError:
        raise
    except (OSError, KeyError, ValueError, configparser.Error) as err:
        raise ConfigError(f"Nastavenie {path} sa nedá načítať: {err}") from err


def dashboard(graphics: str, hours: int, vpd_range=(0.4, 1.6), stage: str = OWN_STAGE,
              leaf_range: tuple[float, float] = (0.0, 0.0)) -> Dashboard:
    """Obrazovka vo zvolenom vzhľade. Ostatné sa načítajú, iba keď ich treba."""
    options = (hours, vpd_range, "VLASTNÁ" if stage == OWN_STAGE else stage.upper(),
               leaf_range)
    if graphics == "modern":
        return Dashboard(*options)
    if graphics == "pixelart":
        import pixelart
        return pixelart.Dashboard(*options)
    if graphics.startswith("mapa"):
        import mapa
        return (mapa.Mapa if graphics == "mapa" else mapa.MapaPixel)(*options)
    import velka
    look = {"vertical": velka.Fine, "verticalpixel": velka.Original,
            "wide": velka.FineLevel, "widepixel": velka.OriginalLevel}[graphics]
    return look(*options)


class Screen:
    """Displej s otočením; posiela iba riadky, ktoré sa zmenili."""

    REFRESH = 60  # občas celý obraz, aby nezostala chyba prenosu alebo text konzoly

    def __init__(self, device, rotation: int = 0):
        self.device, self.rotation = device, rotation
        self._last: Image.Image | None = None
        self._full_at = 0.0

    def show(self, img: Image.Image) -> None:
        if self.rotation:
            img = img.rotate(self.rotation)
        if img.size != self.device.size:
            if self.device.size[0] < self.device.size[1]:
                img = img.rotate(90, expand=True)  # framebuffer na výšku
            img = img.resize(self.device.size, Image.NEAREST)
        now = time.monotonic()
        if self._last is None or now >= self._full_at:
            self.device.show(img)
            self._full_at = now + self.REFRESH
        else:
            box = ImageChops.difference(self._last, img).getbbox()
            if box:
                self.device.show(img, (box[1], box[3]))
        self._last = img

    def close(self) -> None:
        self.device.close()


def open_screen(cfg: Config) -> Screen:
    if cfg.panel == "framebuffer":
        return Screen(Framebuffer(cfg.framebuffer), cfg.rotation)
    return Screen(SpiPanel(PANELS[cfg.panel], cfg.spi_hz, cfg.invert), cfg.rotation)


# --------------------------------------------------------------------------
# Služba
# --------------------------------------------------------------------------
def sd_notify(message: str) -> None:
    address = os.environ.get("NOTIFY_SOCKET")
    if not address:
        return
    if address[0] == "@":
        address = "\0" + address[1:]
    with socket.socket(socket.AF_UNIX, socket.SOCK_DGRAM) as sock:
        try:
            sock.sendto(message.encode(), address)
        except OSError as err:
            LOG.debug("sd_notify: %s", err)


def clock_synced() -> bool | None:
    """Spýta sa jadra, či sú hodiny zosynchronizované (chrony alebo iný NTP klient).

    Volanie iba číta: prvé pole štruktúry (čo meniť) je nula. None = nedá sa zistiť.
    """
    try:
        import ctypes

        state = ctypes.CDLL(None).adjtimex(ctypes.create_string_buffer(512))
    except Exception:  # hodiny sú len doplnok, nesmú zhodiť displej
        return None
    return None if state < 0 else state != 5  # 5 = TIME_ERROR


def publish(directory: str | None, data: dict) -> None:
    """Zapíše stav do /run (pamäť, nie karta), odkiaľ ho číta konzola.py."""
    if not directory:
        return
    path = os.path.join(directory, "stav.json")
    try:
        with open(path + ".tmp", "w", encoding="utf-8") as f:
            os.fchmod(f.fileno(), 0o644)
            json.dump(data, f, ensure_ascii=False, separators=(",", ":"))
        os.replace(path + ".tmp", path)
    except OSError as err:  # výpis je doplnok, displej musí bežať ďalej
        LOG.debug("Stav sa nedá zapísať: %s", err)


class Service:
    SILENCE_RESTART = 120  # po toľkých sekundách ticha sa skenovanie obnoví
    RETRY_DELAY = 10
    MAX_FAILURES = 6
    CONNECT_PAUSE = 600    # najkratší odstup medzi neúspešnými pokusmi
    CONNECT_LIMIT = 180    # dlhšie sa stanica neblokuje
    BLUEZ_LIMIT = 30       # dlhšie sa na odpoveď systému nečaká

    def __init__(self, cfg: Config, screen: Screen, history: History,
                 config_path: str | None = None):
        self.cfg, self.screen, self.history = cfg, screen, history
        self.config_path, self.config_stamp = config_path, None
        self.config_stamp = self.stamp()
        self.dashboard = dashboard(cfg.graphics, cfg.hours, cfg.vpd_range, cfg.stage,
                                   cfg.leaf_range)
        self.decoder = Decoder(cfg.mac)
        self.reading: Reading | None = None
        self.last_seen = 0.0
        self.ble_error = False
        self.history_due = cfg.connect
        self.next_connect = 0.0

    def on_advertisement(self, device, adv) -> None:
        reading = self.decoder.feed(device.address, adv.manufacturer_data)
        if reading:
            if self.reading is None:
                LOG.info("Stanica nájdená, prijímam merania")
            self.accept(reading)

    def accept(self, reading: Reading) -> None:
        now = time.monotonic()
        if self.reading and now - self.last_seen > MAX_GAP:
            self.history_due = self.cfg.connect  # doplní výpadok zo stanice
        self.reading, self.last_seen = reading, now
        self.history.add(reading)

    def should_load_history(self) -> bool:
        # Počítadlo vo vysielaní treba na časové zaradenie záznamov.
        return (self.history_due and self.reading is not None
                and self.reading.counter > 0 and time.monotonic() >= self.next_connect)

    async def connect(self) -> None:
        """Krátke pripojenie. Neúspech nevadí, vysielanie funguje aj bez neho."""
        with_history = self.should_load_history()
        if not self.cfg.connect or time.monotonic() < self.next_connect:
            return
        before, seen = self.reading, self.last_seen
        try:
            reading, main, external = await asyncio.wait_for(
                station(self.cfg.mac, self.cfg.adapter, with_history), self.CONNECT_LIMIT)
        except Exception as err:
            self.next_connect = time.monotonic() + self.CONNECT_PAUSE
            LOG.warning("Pripojenie k stanici sa nepodarilo: %s: %s",
                        type(err).__name__, err)
            return
        if with_history:
            counter = before.counter + int(time.monotonic() - seen)
            count = self.history.merge(place_records(main, external, counter, time.time()))
            self.history_due = False
            LOG.info("Zo stanice doplnených %d meraní", count)
        self.accept(dataclasses.replace(
            reading, battery_v=before.battery_v if before else None))

    async def scan(self) -> None:
        from bleak import BleakScanner

        options = {"adapter": self.cfg.adapter} if self.cfg.adapter else {}
        failures = 0
        while True:
            try:
                scanner = BleakScanner(self.on_advertisement, **options)
                # Bez limitu by zaseknutý BlueZ zastavil merania, no displej by šiel ďalej.
                await asyncio.wait_for(scanner.start(), self.BLUEZ_LIMIT)
                try:
                    self.ble_error = False
                    started = time.monotonic()
                    while (time.monotonic() - max(started, self.last_seen)
                           < self.SILENCE_RESTART) and not self.should_load_history():
                        await asyncio.sleep(1)
                finally:
                    await asyncio.wait_for(scanner.stop(), self.BLUEZ_LIMIT)
                failures = 0
                # Skenovanie je zastavené, súbežne s ním sa pripájať nedá spoľahlivo.
                await self.connect()
            except Exception as err:  # bleak a D-Bus hádžu rôzne typy výnimiek
                failures += 1
                self.ble_error = True
                LOG.warning("Bluetooth zlyhal (%d/%d): %s: %s", failures,
                            self.MAX_FAILURES, type(err).__name__, err)
                if failures >= self.MAX_FAILURES:
                    raise  # systemd spustí čistý proces
                await asyncio.sleep(self.RETRY_DELAY)

    def stamp(self) -> tuple[int, int] | None:
        """Čas a veľkosť súboru s nastavením, podľa nich sa spozná zmena."""
        try:
            info = os.stat(self.config_path) if self.config_path else None
        except OSError:
            return self.config_stamp
        return info and (info.st_mtime_ns, info.st_size)

    def reload(self) -> None:
        """Po zmene nastavenia prepne vzhľad bez reštartu služby.

        Za behu sa menia iba voľby kreslenia, displej a stanica ostávajú otvorené.
        """
        stamp = self.stamp()
        if stamp == self.config_stamp:
            return
        self.config_stamp = stamp
        try:
            new = load_config(self.config_path)
            look = dashboard(new.graphics, new.hours, new.vpd_range, new.stage, new.leaf_range)
        except (ConfigError, ImportError) as err:
            LOG.warning("Zmena nastavenia sa nepoužila: %s", err)
            return
        live = ("graphics", "hours", "vpd_range", "zone", "stage", "leaf_range")
        if any(getattr(new, name) != getattr(self.cfg, name) for name in live):
            self.cfg = dataclasses.replace(self.cfg, **{n: getattr(new, n) for n in live})
            use_zone(new.zone)
            use_leaf(new.leaf_drop)
            self.dashboard = look
            LOG.info("Grafika: %s, graf %d h, pásmo %s, fáza %s", new.graphics, new.hours,
                     new.zone, new.stage)

    def stage_state(self) -> dict:
        """Zvolená fáza, všetky ostatné na porovnanie a teplota listu pre konzolu."""
        low, high = self.cfg.vpd_range
        return {"ciel": {"faza": self.cfg.stage, "od": low, "do": high}, "fazy": STAGES,
                "list": self.cfg.leaf_range}

    async def draw(self) -> None:
        samples: list[Sample] = []
        beat, refresh_at, synced = 0, 0.0, None
        while True:
            now = time.monotonic()
            refresh = now >= refresh_at
            if refresh:
                refresh_at = now + 2
                self.reload()
                self.history.tick()
                synced = clock_synced()
                samples = self.history.visible(self.cfg.hours)
            self.screen.show(self.dashboard.render(
                self.reading, now - self.last_seen, self.cfg.stale_after,
                samples, time.time(), self.ble_error, beat=beat, synced=synced))
            if refresh:
                publish(os.environ.get("STATUS_DIR"), self.dashboard.snapshot(
                    self.reading, now - self.last_seen, self.cfg.stale_after,
                    time.time(), self.ble_error, synced, samples)
                    | {"pasmo": self.cfg.zone} | self.stage_state())
            sd_notify("WATCHDOG=1")
            # Na pokojnej lúke stačia 2 snímky za sekundu, v daždi a púšti 4
            pause = 1 if self.dashboard.lively else 2
            beat += pause
            await asyncio.sleep(pause / 4)

    async def run(self) -> None:
        stop = asyncio.Event()
        loop = asyncio.get_running_loop()
        for sig in (signal.SIGTERM, signal.SIGINT):
            loop.add_signal_handler(sig, stop.set)
        tasks = [asyncio.create_task(c) for c in (self.scan(), self.draw(), stop.wait())]
        sd_notify("READY=1")
        done, pending = await asyncio.wait(tasks, return_when=asyncio.FIRST_COMPLETED)
        sd_notify("STOPPING=1")
        for task in pending:
            task.cancel()
        await asyncio.gather(*pending, return_exceptions=True)
        self.history.save()
        for task in done:
            task.result()  # prípadná chyba musí ukončiť proces s nenulovým kódom


# --------------------------------------------------------------------------
# Príkazy
# --------------------------------------------------------------------------
def read_export(path: str) -> list[Sample]:
    """Prečíta CSV z aplikácie VIVOSUN (čas je miestny, teplota v °C alebo °F)."""
    result: list[Sample] = []
    try:
        if os.path.getsize(path) > 50_000_000:
            raise ConfigError(f"{path}: súbor je príliš veľký")
        with open(path, encoding="utf-8-sig", newline="") as f:
            reader = csv.reader(f)
            head = next(reader, [])

            def column(*words: str) -> int | None:
                return next((i for i, name in enumerate(head)
                             if all(w in name.lower() for w in words)), None)

            when = column("timestamp")
            pairs = [(column(who, "temperature"), column(who, "humidity"))
                     for who in ("built-in", "probe")]
            if when is None or None in pairs[0]:
                raise ConfigError(f"{path}: toto nevyzerá ako export z aplikácie VIVOSUN")

            def probe(row: list[str], pair) -> Probe | None:
                if None in pair or not row[pair[0]].strip() or not row[pair[1]].strip():
                    return None
                temp, hum = float(row[pair[0]]), float(row[pair[1]])
                if "℉" in head[pair[0]] or "°F" in head[pair[0]]:
                    temp = (temp - 32) / 1.8
                return Probe(temp, hum) if -40 <= temp <= 85 and 0 <= hum <= 100 else None

            for row in reader:
                try:
                    t = time.mktime(time.strptime(row[when].strip(), "%Y/%m/%d %H:%M:%S"))
                    main = probe(row, pairs[0])
                    if main:
                        result.append(Sample(t, main, probe(row, pairs[1])))
                except (ValueError, IndexError, OverflowError):
                    continue  # prázdny alebo poškodený riadok
    except (OSError, UnicodeDecodeError, csv.Error) as err:
        raise ConfigError(f"{path}: súbor sa nedá prečítať: {err}") from err
    if not result:
        raise ConfigError(f"{path}: v súbore nie sú žiadne merania")
    return sorted(result, key=lambda s: s.t)


def drop_root(directory: str) -> None:
    """Natrvalo prejde na vlastníka priečinka, ak program beží ako root."""
    if os.geteuid() != 0:
        return
    owner = os.stat(directory)
    os.setgroups([])
    os.setgid(owner.st_gid)
    os.setuid(owner.st_uid)
    os.umask(0o077)


def cmd_import(cfg: Config, path: str, state: str) -> int:
    records = read_export(path)  # export môže smieť čítať iba root
    # Do priečinka služby sa ako root nezapisuje: odkaz v ňom by mohol viesť kamkoľvek.
    try:
        drop_root(state)
    except OSError as err:
        raise ConfigError(f"{state}: priečinok s históriou nie je dostupný: {err}") from err
    history = History(os.path.join(state, "historia.csv"), cfg.mac)
    count = history.merge(records)
    if not history.save():
        print("Import sa nepodaril, história ostala bez zmeny.", file=sys.stderr)
        return 1
    print(f"V súbore je {len(records)} meraní, do histórie pribudlo {count}.")
    if not count:
        print("Všetky už v nej sú, alebo sú staršie než 7 dní.")
    return 0


def demo_image(export: str | None = None, graphics: str = GRAPHICS[0]) -> Image.Image:
    """Obrazovka z CSV exportu alebo z vymysleného dňa."""
    if export:
        samples = read_export(export)
        now = samples[-1].t
        samples = [s for s in samples if s.t >= now - 7200]
        reading = Reading(samples[-1].main, samples[-1].external, None, 1)
        return dashboard(graphics, 2).render(reading, 0, 300, samples, now)
    now = time.time()
    samples = []
    for minute in range(1440, -1, -1):
        wave = math.sin((1440 - minute) / 1440 * 2 * math.pi - 1.2)
        ripple = 0.25 * math.sin(minute / 17) + 0.15 * math.sin(minute / 5)
        samples.append(Sample(now - minute * 60,
                              Probe(23.5 + 2.6 * wave + ripple, 58 - 7 * wave + ripple * 3),
                              Probe(21 + 1.7 * wave + ripple / 2, 65 - 5 * wave - ripple * 2)))
    reading = Reading(samples[-1].main, samples[-1].external, 4.5, 1)
    return dashboard(graphics, 2).render(reading, 0, 300, samples[-121:], now, demo=True)


async def cmd_scan(seconds: float, only_mac: bool) -> int:
    from bleak import BleakScanner

    found: dict[str, tuple[Reading, int]] = {}
    decoders: dict[str, Decoder] = {}

    def callback(device, adv) -> None:
        mac = device.address.upper()
        if not MAC_RE.match(mac):
            return
        reading = decoders.setdefault(mac, Decoder(mac)).feed(mac, adv.manufacturer_data)
        if reading:
            found[mac] = (reading, adv.rssi)

    async with BleakScanner(callback):
        await asyncio.sleep(seconds)
    for mac, (r, rssi) in sorted(found.items(), key=lambda i: -i[1][1]):
        if only_mac:
            print(mac)
            continue
        line = f"{mac}  stanica {num(r.main.temp_c, 1)} °C {num(r.main.humidity, 0)} %"
        if r.external:
            line += f"  sonda {num(r.external.temp_c, 1)} °C {num(r.external.humidity, 0)} %"
        print(f"{line}  signál {rssi} dBm")
    if not found:
        print("Žiadna THB1S v dosahu.", file=sys.stderr)
    return 0 if found else 1


CONNECT_RETRY_PAUSE = 3


async def cmd_connect(cfg: Config) -> int:
    print("Pripájam sa k stanici, tri pokusy môžu trvať niekoľko minút…")
    for attempt in range(1, 4):
        try:
            reading, main, _ = await asyncio.wait_for(
                station(cfg.mac, cfg.adapter, True), Service.CONNECT_LIMIT)
        except Exception as err:
            why = ("stanica neodpovedala včas" if isinstance(err, asyncio.TimeoutError)
                   else f"{type(err).__name__}: {err}")
            print(f"Pokus {attempt} z 3 sa nepodaril: {why}", file=sys.stderr)
            await asyncio.sleep(CONNECT_RETRY_PAUSE)
            continue
        print(f"Pripojenie funguje. Stanica: {num(reading.main.temp_c, 1)} °C, "
              f"{num(reading.main.humidity, 0)} %, záznamov v pamäti: {len(main)}")
        return 0
    print("Skontroluj, či je stanica v režime párovania, telefón má vypnutý Bluetooth "
          "a zdroj dáva dosť prúdu (./kontrola.sh). Merania fungujú aj bez pripojenia.",
          file=sys.stderr)
    return 1


def set_option(path: str, name: str, value: object) -> None:
    """Zmení jednu voľbu v časti [displej], komentáre a ostatné hodnoty ostanú."""
    line = f"{name} = {value}"
    try:
        with open(path, "r+", encoding="utf-8") as f:
            text, count = re.subn(rf"(?mi)^{name}[ \t]*[=:].*$", line, f.read())
            if not count:  # staršie nastavenie voľbu ešte nemá
                text = re.sub(r"(?m)^\[displej\].*$", lambda m: f"{m[0]}\n{line}", text)
            f.seek(0)
            f.write(text)
            f.truncate()
    except OSError as err:
        raise ConfigError(f"{path} sa nedá zmeniť (treba sudo): {err}") from err


def cmd_rotate(path: str) -> int:
    """Prepne otočenie 0/180."""
    rotation = 0 if load_config(path, need_mac=False).rotation else 180
    set_option(path, "otocenie", rotation)
    print(f"Obraz je otočený o {rotation}°.")
    return 0


def cmd_graphics(path: str, wanted: str | None) -> int:
    """Nastaví vzhľad, bez mena prepne na ďalší. Bežiaca služba si zmenu všimne sama."""
    current = load_config(path, need_mac=False).graphics
    wanted = wanted or GRAPHICS[(GRAPHICS.index(current) + 1) % len(GRAPHICS)]
    set_option(path, "grafika", wanted)
    print(f"Grafika: {wanted}   (všetky možnosti: boxmon help)")
    return 0


def cmd_zone(path: str, wanted: str | None) -> int:
    """Nastaví časové pásmo, bez mena vypíše súčasné."""
    zone = load_config(path, need_mac=False).zone
    if wanted:
        zone = check_zone(wanted)
        set_option(path, "casove_pasmo", zone)
    use_zone(zone)
    print(f"Časové pásmo: {zone}, teraz je {time.strftime('%d.%m.%y %H:%M')}")
    return 0


def cmd_stage(path: str, wanted: str | None, leaf: str | None) -> int:
    """Nastaví fázu rastu a prípadne rozdiel teploty listu, bez mena vypíše súčasné."""
    before = load_config(path, need_mac=False)
    if leaf is not None:
        values = dict.fromkeys(parse_leaf(leaf))  # jedno číslo sa nezapíše dvakrát
        set_option(path, "list_rozdiel", "-".join(f"{v:g}" for v in values))
    if wanted and wanted != before.stage:
        set_option(path, "faza", wanted)
    cfg = load_config(path, need_mac=False)
    low, high = cfg.leaf_range
    drop = " až ".join(num(v, 1).removesuffix(",0") for v in dict.fromkeys(
        (low, high) if high > 0 else (-high, -low)))
    text = ("VPD vzduchu" if low == high == 0 else
            f"VPD listu, ktorý je o {drop} °C " + ("chladnejší" if high > 0 else "teplejší"))
    print(f"Fáza: {cfg.stage}, vhodné VPD {num(cfg.vpd_range[0], 1)} až "
          f"{num(cfg.vpd_range[1], 1)} kPa, počíta sa {text}")
    return 0


def cmd_demo(cfg: Config) -> int:
    screen = open_screen(cfg)
    try:
        screen.show(demo_image())  # vždy modern, otázka sa pýta na jej farby
        print("Na displeji má byť pixelová hra: hnedý drevený rám, zelená žabka "
              "a červené srdiečka.")
        return 0 if input("Je obraz v poriadku? [a/n] ").strip().lower() == "a" else 1
    finally:
        screen.close()


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="THB1S na 3.5inch RPi LCD")
    parser.add_argument("-c", "--config", default=DEFAULT_CONFIG)
    parser.add_argument("-v", "--verbose", action="store_true")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("run")
    sub.add_parser("pripoj")
    sub.add_parser("otoc")
    look = sub.add_parser("grafika")
    look.add_argument("vzhlad", nargs="?", choices=GRAPHICS, help="bez neho sa prepne na ďalší")
    zone = sub.add_parser("zona")
    zone.add_argument("pasmo", nargs="?", help="napríklad Europe/Prague")
    stage = sub.add_parser("faza")
    stage.add_argument("faza", nargs="?", choices=[*STAGES, OWN_STAGE],
                       type=lambda name: OLD_STAGES.get(name.lower(), name.lower()))
    stage.add_argument("list", nargs="?",
                       help="o koľko °C je list chladnejší než vzduch, napríklad 0-2 alebo 1")
    demo = sub.add_parser("demo")
    demo.add_argument("--typ", choices=[*PANELS, "framebuffer"])
    scan = sub.add_parser("scan")
    scan.add_argument("--sekundy", type=float, default=20)
    scan.add_argument("--iba-mac", action="store_true")
    preview = sub.add_parser("nahlad")
    preview.add_argument("subor")
    preview.add_argument("--csv", help="export z aplikácie VIVOSUN")
    preview.add_argument("--grafika", choices=GRAPHICS, default=GRAPHICS[0])
    load = sub.add_parser("import")
    load.add_argument("subor")
    load.add_argument("--priecinok", default="/var/lib/boxmon")
    args = parser.parse_args(argv)
    logging.basicConfig(level=logging.INFO, format="%(levelname)s %(message)s")
    LOG.setLevel(logging.DEBUG if args.verbose else logging.INFO)

    try:
        if args.command == "scan":
            return asyncio.run(cmd_scan(args.sekundy, args.iba_mac))
        if args.command == "otoc":
            return cmd_rotate(args.config)
        if args.command == "grafika":
            return cmd_graphics(args.config, args.vzhlad)
        if args.command == "zona":
            return cmd_zone(args.config, args.pasmo)
        if args.command == "faza":
            return cmd_stage(args.config, args.faza, args.list)
        if args.command == "nahlad":
            demo_image(args.csv, args.grafika).save(args.subor)
            return 0
        if args.command == "demo":
            cfg = load_config(args.config, need_mac=False)
            cfg.panel = args.typ or cfg.panel
            return cmd_demo(cfg)
        cfg = load_config(args.config)
        use_leaf(cfg.leaf_drop)
        use_zone(cfg.zone)  # aj časy v exporte z aplikácie sú miestne
        if args.command == "import":
            return cmd_import(cfg, args.subor, args.priecinok)
        if args.command == "pripoj":
            return asyncio.run(cmd_connect(cfg))
        state = os.environ.get("STATE_DIRECTORY")
        history = History(state and os.path.join(state, "historia.csv"), cfg.mac)
        screen = open_screen(cfg)
        try:
            asyncio.run(Service(cfg, screen, history, args.config).run())
        finally:
            screen.close()
        return 0
    except ConfigError as err:
        LOG.error("%s", err)
        return 78  # EX_CONFIG: systemd službu pri tejto chybe nereštartuje


if __name__ == "__main__":
    sys.exit(main())
