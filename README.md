# boxmon

![Osem vzhľadov a výpis do terminálu](docs/prehlad.png)

Zobrazuje teplotu, vlhkosť a VPD zo stanice VIVOSUN AeroLab THB1S a jej sondy na 3,5"
displeji 480x320 na Raspberry Pi 3, v štýle 16-bitovej hry. Raspberry Pi číta stanicu priamo
cez Bluetooth. Všetko beží lokálne, bez cloudu a účtu. Údaje na obrázku sú vymyslené.

**In English:** boxmon shows temperature, humidity and VPD from a VIVOSUN AeroLab THB1S
Bluetooth station on a 3.5" 480x320 SPI LCD attached to a Raspberry Pi 3. It reads the
station's BLE broadcasts directly: no cloud, no account, no open ports. It has six
switchable pixel-art looks, up to 7 days of charts and a live terminal view (`boxmon`, also
over SSH). Install with `sudo ./install.sh`, switch looks with `sudo boxmon grafika`, list
all commands with `boxmon help`. The interface and docs are in Slovak.

Toto je neoficiálny projekt. S firmami VIVOSUN, Waveshare ani Raspberry Pi nie je spojený,
ich názvy sú tu iba na označenie zariadení. / Unofficial project, not affiliated with VIVOSUN,
Waveshare or Raspberry Pi.

## Čo treba

- Raspberry Pi 3 Model B, na ňom je projekt vyskúšaný (Raspberry Pi OS Lite 32-bit, Trixie)
- Raspberry Pi OS Bookworm alebo novší
- stanica VIVOSUN AeroLab THB1S, sonda je voliteľná
- displej 3,5" 480x320 na GPIO, podporované typy sú nižšie v časti Displej

## Inštalácia

Stiahni repozitár na Raspberry Pi cez `git clone` alebo *Code → Download ZIP* a v jeho
priečinku spusti:

    sudo ./install.sh

Inštalátor skontroluje a doplní ovládače, vyskúša displej, nájde stanicu, nastaví ju
a spustí službu. Internet treba iba počas inštalácie. Ak si vyžiada reštart, po ňom ho
spusti znova. Aplikáciu VIVOSUN v telefóne počas hľadania zatvor.

Novú verziu nainštaluješ rovnako, po `git pull` alebo novom stiahnutí. Nastavenie aj
história ostanú. Od začiatku: `sudo ./install.sh --nanovo`.

## Výpis do konzoly

    boxmon                                   # živý výpis, ukončí ho Ctrl+C
    boxmon --raz                             # vypíše hodnoty raz
    boxmon --json                            # surové údaje pre skripty
    ssh -t meno@raspberrypi.local boxmon     # z iného počítača

Pri VPD je zvolená fáza rastu, stav a vlhkosť, ktorá je pri súčasnej teplote vhodná. Na mierke je
vhodný rozsah hrubý a zelený, pod ním je modrá, nad ním červená. Klávesy `1` až `5` alebo šípky
prepnú fázu, s ktorou sa VPD porovnáva, `0` sa vráti na nastavenú. Prepína sa iba tento výpis,
displej zmení až `sudo boxmon faza`.

Netreba naň práva správcu a môže bežať viackrát naraz. Číta iba `/run/boxmon/stav.json`,
ktorý služba obnovuje každé 2 sekundy. Mimo domácej siete sa na RPi pripájaj cez VPN,
port SSH na routeri do internetu neotváraj.

## Štart a výpadky

- **Reštart alebo výpadok prúdu:** služba sa spustí sama. Z grafu chýba čas, keď bolo RPi
  vypnuté, a pri náhlom výpadku najviac posledných 15 minút pred ním.
- **Výpadok siete:** merania, displej aj grafy bežia ďalej, sieť nepotrebujú. Hodiny idú
  z RPi a po obnovení siete sa dorovnajú. Po štarte bez siete budú oranžové.
- **Zamrznutie alebo chyba:** systemd službu sám reštartuje, aj keď sa zasekne iba Bluetooth.

## Kontrola ovládačov

    ./kontrola.sh                 # iba skontroluje, nič nemení
    sudo ./kontrola.sh --opravit  # doinštaluje a zapne, čo chýba

Kontroluje dosku, systém, napájanie, balíky, firmvér a ovládače Bluetooth, SPI a GPIO.
Inštalátor ju spúšťa sám v režime opravy. Pred každou zmenou `config.txt` alebo zákazu
ovládača uloží vedľa zálohu s príponou `.boxmon-DÁTUM`.

## Ovládanie

| Čo | Príkaz |
| --- | --- |
| Stav | `systemctl status boxmon` |
| Záznam | `journalctl -u boxmon -f` |
| Nastavenie | `sudo nano /etc/boxmon/config.ini`, potom `sudo systemctl restart boxmon` |
| Stanice v dosahu | `sudo boxmon scan` |
| Import staršej histórie | `sudo boxmon import export.csv` |
| Otočenie obrazu o 180° | `sudo boxmon otoc`, rovnakým príkazom sa vráti späť |
| Zmena grafiky | `sudo boxmon grafika` prepne na ďalší vzhľad, `sudo boxmon grafika vertical` na konkrétny |
| Časové pásmo | `sudo boxmon zona` ho vypíše, `sudo boxmon zona Europe/Prague` zmení. Platí pre displej, konzolu a import, systémové pásmo RPi sa nemení |
| Fáza rastu | `sudo boxmon faza` ju vypíše, `sudo boxmon faza planta` zmení, viac v časti VPD a fáza rastu |
| Všetky príkazy | `boxmon help` |
| Skúška displeja | `sudo boxmon demo`, službu na ten čas zastaví |
| Pripojenie k stanici | `sudo boxmon pripoj` |
| Odstránenie | `sudo ./install.sh --odinstalovat` |

## Obrazovka

Na výber je osem vzhľadov s rovnakými údajmi:

| Meno | Čo ukazuje |
|---|---|
| `modern` | všetky hodnoty, tri grafy a žabka, v plnom rozlíšení displeja |
| `pixelart` | to isté s dvakrát väčšími bodmi |
| `vertical` | veľká teplota vedľa vlhkosti, graf pod nimi a žabka, v plnom rozlíšení displeja |
| `verticalpixel` | to isté s dvakrát väčšími bodmi |
| `wide` | veľká teplota nad vlhkosťou, krivka prechádza číslicami ako hladina |
| `widepixel` | to isté s dvakrát väčšími bodmi |
| `mapa` | teplota a vlhkosť naraz na mape so zónami VPD, veľké VPD a vhodná vlhkosť |
| `mapapixel` | to isté s dvakrát väčšími bodmi |

Príkazy:

    sudo boxmon grafika                  # ďalší v poradí
    sudo boxmon grafika modern
    sudo boxmon grafika pixelart
    sudo boxmon grafika vertical
    sudo boxmon grafika verticalpixel
    sudo boxmon grafika wide
    sudo boxmon grafika widepixel
    sudo boxmon grafika mapa
    sudo boxmon grafika mapapixel

Prepínajú sa za behu, služba si zmenu všimne do 2 sekúnd. Rovnako sa za behu použije zmena
`graf_hodin`, `faza`, `list_rozdiel`, `vpd_od`, `vpd_do` a `casove_pasmo` v nastavení, ostatné voľby až po reštarte služby.

Vo veľkých vzhľadoch (`vertical`, `wide` a ich verzie `pixel`) patrí hlavné číslo aj graf sonde,
teplomer je teplota a kvapka vlhkosť. V hornom riadku je maximum, minimum a hodnota stanice.
Bez sondy je hlavné číslo zo stanice a namiesto nej je v riadku priemer. VPD je oranžové, keď je
príliš sucho, a modré, keď je príliš vlhko. Pod ním je stupnica zón, jasná časť je vhodný rozsah
a biela značka súčasná hodnota. Vpravo dole je fáza rastu a jej rozsah.

Spoločné pre všetky vzhľady:

- **Sieť** v grafe: vodorovné riadky sú hodnoty z osi vpravo, zvislé čiary časy dole.
  Keď je málo miesta, niektoré čísla sa vynechajú, čiara ostane.
- **Čiary** v `modern` a `pixelart`: krémová je stanica, tyrkysová sonda, bodkovaná žltá priemer.
- **Výplň** pod čiarou patrí sonde: oranžová je teplota, modrá vlhkosť. Pri VPD ukazuje stav:
  zelená je vo vhodnom rozsahu, modrá príliš vlhko, červená príliš sucho. Prerušované zelené
  čiary sú hranice rozsahu zvolenej fázy. Priemer má iba teplota a vlhkosť.
- **Podklad** grafov v `modern` a `pixelart` je v noci (20:00 až 6:00) tmavomodrý, cez deň
  zelenkastý.
- **Šípky** hore a dole sú maximum a minimum za úsek, ktorý graf ukazuje.
- **Srdiečka** sú batéria stanice.
- **Hodiny a dátum** (DD.MM.YY) sú pod hodnotami. Ak zoranžovejú a dátum sa strieda
  s nápisom „BEZ NTP“, čas nie je zosynchronizovaný a nemusí sedieť.
- **Žabka a počasie** sledujú VPD pri sonde. Vo vhodnom rozsahu je pokojná lúka.
  Keď VPD klesá k spodnej hranici, sprava sa prižene búrka a žabka si vezme list ako
  dáždnik. Keď stúpa k hornej, lúka sa mení na púšť a žabka si nasadí okuliare.
  Zmena začne tesne pred hranicou, na nej je v polovici a trvá najmenej 15 sekúnd.
  Bez signálu žabka spí na lúke.

## VPD a fáza rastu

Každá fáza má iné vhodné VPD. Podľa zvolenej sa riadi žabka, počasie, farba VPD aj zvýraznené
pásmo v grafe, na stupnici a na mape:

| Príkaz | Vhodné VPD |
|---|---|
| `sudo boxmon faza planta` | 0,4 až 0,8 kPa |
| `sudo boxmon faza rast` | 0,8 až 1,2 kPa |
| `sudo boxmon faza predkvet` | 1,0 až 1,2 kPa |
| `sudo boxmon faza kvet` | 1,0 až 1,5 kPa |
| `sudo boxmon faza zretie` | 1,2 až 1,6 kPa |
| `sudo boxmon faza vlastna` | `vpd_od` až `vpd_do` z nastavenia, na začiatku 0,4 až 1,6 kPa |

Rozsahy sú orientačné a platia pre VPD listu. Rovnaké používa [kalkulačka LoopString](https://loopstring.io/tools/vpd-calculator).

List býva chladnejší než vzduch, stanica však jeho teplotu nemeria. Boxmon preto počíta
s rozmedzím: list je o **0 až 2 °C** chladnejší.

- **VPD, graf, žabka aj vhodná vlhkosť** sa počítajú zo stredu rozmedzia, teda z 1 °C. VPD je
  preto o niečo nižšie než v aplikácii VIVOSUN, ktorá ukazuje VPD vzduchu.
- **Celé rozpätie** od 2 °C po 0 °C ukazuje svetlý pás okolo sondy v grafe VPD, biela čiara na
  stupnici a riadok `list o 0 až 2 °C chladnejší` v termináli.
- **Najlepšia vlhkosť** v termináli mieri na stred vhodného rozsahu. Pri nej sa pri bežných
  teplotách zmestí do rozsahu fázy celé rozpätie. Predkvet má rozsah iba 0,2 kPa, tam sa celé
  nezmestí a najlepšia vlhkosť drží odchýlku na oboch stranách rovnakú.

| Príkaz | Rozdiel |
|---|---|
| `sudo boxmon faza planta 0-2` | list je o 0 až 2 °C chladnejší, takto je to na začiatku |
| `sudo boxmon faza planta 1.5` | list je presne o 1,5 °C chladnejší |
| `sudo boxmon faza planta 0` | bez rozdielu, rovnaké VPD ako v aplikácii VIVOSUN |
| `sudo boxmon faza planta -1` | list je o 1 °C teplejší |

Prepočítajú sa aj staršie merania a rozdiel ostáva pri zmene fázy. Ak si teplotu listu odmeriaš,
napríklad infračerveným teplomerom, nastav jedno číslo.

### Mapa

Vzhľad `mapa` ukazuje teplotu zvislo a vlhkosť vodorovne. Farebné pásy sú zóny VPD, jasný pás so
svetlým okrajom je zvolená fáza. Väčšia značka je sonda, menšia stanica a bodky sú stopa sondy za
úsek `graf_hodin`, čím novšie, tým jasnejšie. Vpravo je vhodná vlhkosť, teda rozsah, ktorý pri
súčasnej teplote dáva vhodné VPD. Pri mraze sa nemusí dať dosiahnuť, vtedy je tam „--“.
Predkvet a kvet sa so susednými zónami prekrývajú, preto ich mapa ukáže, iba keď sú zvolené.

## Grafy

- Hodnoty sa menia hneď, ako ich stanica odvysiela. Do grafu pribudne jedna vzorka
  každú minútu. Prerušená čiara znamená výpadok meraní.
- Graf ukazuje posledné 2 hodiny a v `modern` má každá minúta vlastný stĺpec. Rozsah mení
  `graf_hodin` (1, 2, 3, 6, 12, 24, 48, 72 alebo 168). Graf má v `modern` 290 stĺpcov, takže nad
  3 hodiny sa susedné minúty priemerujú, pri 24 hodinách približne po 5. V užších grafoch sa
  priemeruje skôr: `pixelart` nad 2 hodiny, `verticalpixel` nad 1 hodinu.
- Uchováva sa vždy 7 dní, prepnutím rozsahu sa nič nestratí.
- História sa ukladá každých 15 minút a pri vypnutí služby do `/var/lib/boxmon`.
  Pri náhlom výpadku prúdu sa stratí najviac posledných 15 minút.
- Chýbajúce merania sa doplnia z pamäte stanice, ak sa k nej dá pripojiť, alebo z CSV
  exportu aplikácie VIVOSUN. Import pridá merania z posledných 7 dní.

## Čas

Na Raspberry Pi beží NTP server `chrony`, ktorý drží systémové hodiny podľa serverov na
internete. Displej aj konzola ho ukazujú v pásme nastavenom pre boxmon. RPi 3 nemá hodiny so záložnou batériou, preto po
zapnutí bez internetu čas chvíľu mešká.

    chronyc tracking                     # stav synchronizácie
    sudo boxmon zona Europe/Prague       # pásmo boxmonu, zoznam: timedatectl list-timezones

Server predvolene obsluhuje iba samotné Raspberry Pi. Pre ostatné zariadenia v domácej
sieti ho sprístupníš takto (rozsah uprav podľa svojej siete):

    echo "allow 192.168.1.0/24" | sudo tee /etc/chrony/conf.d/lan.conf
    sudo systemctl restart chrony

## Pripojenie k stanici

Aktuálne hodnoty chodia z vysielania stanice. Pripojenie je navyše:

- po štarte a po výpadku dlhšom než 12 minút doplní graf z pamäte stanice,
- keď vysielanie nepočuť 2 minúty, vypýta si hodnoty priamo.

Prvé pripojenie musí prebehnúť v režime párovania stanice. Stanica zvládne naraz jedno
spojenie, preto sa služba hneď odpojí. Počas sťahovania sa telefón nemusí vedieť
pripojiť. Vypína sa cez `pripajat = no`.

Záznam sa použije iba vtedy, keď jeho číslo sedí s vekom stanice. Inak ho služba
preskočí, napíše to do záznamu a históriu doplníš importom CSV.

## Displej

Displej ovláda služba priamo cez SPI, ovládač od výrobcu netreba.

| typ | Displej |
| --- | --- |
| `3.5-c` | Waveshare 3.5inch RPi LCD (C) a model predávaný ako „3.5inch RPi Display“ |
| `3.5-a` | Waveshare 3.5inch RPi LCD (A) |
| `3.5-b` | Waveshare 3.5inch RPi LCD (B) V2, IPS |
| `framebuffer` | ľubovoľný LCD, na ktorom už beží obraz systému |

Verzie (F) a (G) majú iný radič a podporované nie sú. Dotyk sa nepoužíva.

## Zabezpečenie

- Služba nemá prístup k sieti, takže nemá otvorený port ani cestu na internet. WiFi na
  Raspberry Pi pokojne používaj, napríklad na SSH a aktualizácie.
- Stanici posiela iba tri príkazy na čítanie, nastavenia nemení.
- Beží ako vlastný používateľ bez práv správcu. Zapisovať smie iba históriu grafov, zo
  zariadení vidí len SPI, GPIO a framebuffer.
- Knižnice sú podpísané balíky z apt, aktualizujú sa so systémom.

**Čo zabezpečiť nejde:** stanica vysiela merania nešifrovane a bez podpisu.
Kto je v dosahu, vie ich čítať a s istou námahou aj podvrhnúť. Na zobrazenie to
stačí, na spínanie kúrenia či ventilácie sa na tieto dáta nespoliehaj.

## Keď niečo nefunguje

- **Nejde Bluetooth alebo SPI:** spusti `./kontrola.sh`.
- **Displej je biely alebo čierny:** over `ls /dev/spidev0.0`. Ak súbor chýba, zapni SPI
  cez `sudo raspi-config` a reštartuj. Potom skús iný `typ`.
- **Farby sú ako negatív:** nastav `inverzia` na `yes` alebo `no`.
- **Obraz je rozsypaný:** nastav `spi_hz = 8000000`.
- **Obraz je hore nohami:** spusti `sudo boxmon otoc`.
- **Bez signálu:** zatvor aplikáciu v telefóne, skontroluj batérie, prisuň stanicu.

Percento batérie je hrubý odhad pre alkalické články, pri nabíjateľných ukáže menej.

## Vývoj

    sudo apt install python3-pytest python3-pil
    python3 -m pytest tests
    python3 boxmon.py nahlad ukazka.png --grafika wide

Testy nepotrebujú displej ani Bluetooth. Pred nahlásením chyby odstráň z výpisov MAC adresu
stanice, svoje meno a IP adresy.

## Licencia

[MIT](LICENSE) © 2026 f7b. Pôvod prevzatých častí je v [THIRD_PARTY.md](THIRD_PARTY.md).
