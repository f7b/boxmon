# Prevzaté časti / Third-party notices

## Protokol stanice THB1S

Formát vysielania, príkazy na čítanie a ukážkové pakety v `tests/test_boxmon.py` vychádzajú
z dokumentácie projektov [sormy/vivosun-thermo](https://github.com/sormy/vivosun-thermo)
a [sormy/vivosun-thermo-hass](https://github.com/sormy/vivosun-thermo-hass), licencia MIT:

```
Copyright 2025 Artem Butusov <art.sormy@gmail.com>

Permission is hereby granted, free of charge, to any person obtaining a copy of this software and
associated documentation files (the “Software”), to deal in the Software without restriction,
including without limitation the rights to use, copy, modify, merge, publish, distribute,
sublicense, and/or sell copies of the Software, and to permit persons to whom the Software is
furnished to do so, subject to the following conditions:

The above copyright notice and this permission notice shall be included in all copies or substantial
portions of the Software.

THE SOFTWARE IS PROVIDED “AS IS”, WITHOUT WARRANTY OF ANY KIND, EXPRESS OR IMPLIED, INCLUDING BUT
NOT LIMITED TO THE WARRANTIES OF MERCHANTABILITY, FITNESS FOR A PARTICULAR PURPOSE AND
NONINFRINGEMENT. IN NO EVENT SHALL THE AUTHORS OR COPYRIGHT HOLDERS BE LIABLE FOR ANY CLAIM, DAMAGES
OR OTHER LIABILITY, WHETHER IN AN ACTION OF CONTRACT, TORT OR OTHERWISE, ARISING FROM, OUT OF OR IN
CONNECTION WITH THE SOFTWARE OR THE USE OR OTHER DEALINGS IN THE SOFTWARE.
```

## Inicializácia displejov

Hodnoty registrov `INIT_A`, `INIT_B` a `INIT_C` v `boxmon.py` sú podľa ovládačov výrobcu
v repozitári [waveshare/LCD-show](https://github.com/waveshare/LCD-show). Ten v čase vzniku
projektu neuvádzal licenciu. Licencia MIT tohto projektu sa na tieto hodnoty nevzťahuje.
Programový kód ovládača displeja je vlastný.

## Knižnice

Inštalujú sa zo systémových balíkov a nie sú súčasťou repozitára: Python, Pillow, bleak,
spidev, lgpio, BlueZ a chrony. Každá má vlastnú licenciu.
