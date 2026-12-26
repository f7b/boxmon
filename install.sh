#!/usr/bin/env bash
# Inštalácia: sudo ./install.sh [--displej TYP] [--mac AA:BB:CC:DD:EE:FF]
# Aktualizácia: to isté, nastavenie displeja a stanice ostane. Od začiatku: --nanovo
# Odstránenie: sudo ./install.sh --odinstalovat
set -euo pipefail

APP=/opt/boxmon
ETC=/etc/boxmon
STATE=/var/lib/boxmon
UNIT=/etc/systemd/system/boxmon.service
BIN=/usr/local/bin/boxmon
SVC=boxmon
OLD=thb1s-lcd   # názov služby v starších verziách
TYPES=(3.5-c 3.5-a 3.5-b framebuffer)

die() { echo "CHYBA: $*" >&2; exit 1; }

[[ $EUID -eq 0 ]] || die "spusti cez sudo"
cd "$(dirname "$(readlink -f "$0")")"

# Staršie verzie sa volali thb1s-lcd, jedna mala aj web (thb1s-web)
remove_old() {
  local name
  for name in thb1s-web "$OLD"; do
    systemctl disable --now "$name" 2>/dev/null || true
    rm -rf "/etc/systemd/system/$name.service" "/etc/$name" "/opt/$name" "/var/lib/$name" \
      "/usr/local/bin/$name"
    userdel "$name" 2>/dev/null || true
  done
}

mac="" panel="" fresh=0 keep=0
while (($#)); do
  case $1 in
    --mac) mac=${2:-}; shift 2 || die "chýba MAC adresa" ;;
    --displej) panel=${2:-}; shift 2 || die "chýba typ displeja" ;;
    --nanovo) fresh=1; shift ;;
    --odinstalovat)
      remove_old
      systemctl disable --now "$SVC" 2>/dev/null || true
      rm -rf "$APP" "$ETC" "$UNIT" "$BIN" "$STATE"
      systemctl daemon-reload
      userdel "$SVC" 2>/dev/null || true
      echo "Odstránené. Balíky z apt a zapnuté SPI zostali."
      exit 0 ;;
    *) die "neznáma voľba $1" ;;
  esac
done

[[ -z $panel || " ${TYPES[*]} " == *" $panel "* ]] \
  || die "neznámy displej $panel, možnosti: ${TYPES[*]}"

# Pri aktualizácii sa funkčné nastavenie preberie
source=$ETC/config.ini
[[ -f $source ]] || source=/etc/$OLD/config.ini
if ((!fresh)) && [[ -f $source ]]; then
  old_mac=$(sed -n 's/^mac *= *//p' "$source")
  old_panel=$(sed -n 's/^typ *= *//p' "$source")
  if [[ ${old_mac^^} =~ ^([0-9A-F]{2}:){5}[0-9A-F]{2}$ && " ${TYPES[*]} " == *" $old_panel "* ]]; then
    keep=1 mac=${mac:-$old_mac} panel=${panel:-$old_panel}
    echo "Aktualizujem, displej ($panel) a stanica ($mac) ostávajú. Od začiatku: --nanovo"
  fi
fi

# Balíky, ovládače Bluetooth a SPI
result=0
./kontrola.sh --opravit || result=$?
case $result in
  0) ;;
  3) echo "Po reštarte spusti znova: sudo ./install.sh"; exit 3 ;;
  *) die "najprv treba vyriešiť problémy vyššie" ;;
esac

echo "== Používateľ a súbory"
systemctl stop "$SVC" 2>/dev/null || true
systemctl disable --now "$OLD" 2>/dev/null || true  # drží displej a pri vypnutí uloží históriu
id "$SVC" &>/dev/null || useradd --system --user-group --no-create-home --home-dir /nonexistent \
  --shell /usr/sbin/nologin "$SVC"
for group in bluetooth spi gpio video; do
  getent group "$group" >/dev/null || die "chýba skupina $group, je toto Raspberry Pi OS?"
  usermod -aG "$group" "$SVC"
done
install -d -o root -g root -m 0755 "$APP"
install -o root -g root -m 0644 boxmon.py obraz.py kulisy.py pismo.py pixelart.py velka.py \
  mapa.py konzola.py "$APP/"
rm -f "$APP/povodna.py"  # starší názov
install -o root -g root -m 0644 boxmon.service "$UNIT"
install -d -o root -g "$SVC" -m 0750 "$ETC"
if [[ ! -f $ETC/config.ini ]]; then
  if [[ -f /etc/$OLD/config.ini ]]; then
    install -o root -g "$SVC" -m 0640 "/etc/$OLD/config.ini" "$ETC/config.ini"
    sed -i "s/$OLD/$SVC/g" "$ETC/config.ini"
    echo "Prevzaté nastavenie z $OLD"
  else
    install -o root -g "$SVC" -m 0640 config.ini "$ETC/config.ini"
  fi
fi
# Vzhľady majú od tejto verzie nové mená
for pair in chalupka:modern povodna:pixelart velka:vertical velka-povodna:verticalpixel \
            hladina:wide hladina-povodna:widepixel; do
  sed -i "s/^\(grafika *= *\)${pair%%:*} *\$/\1${pair##*:}/" "$ETC/config.ini"
done
# Predvolený rozdiel teploty listu bol 0 alebo 2, teraz je to rozmedzie 0-2. Pozná sa to podľa
# pôvodného komentára nad ním; hodnota, ktorú si niekto zmenil, ostane.
sed -i -e '/^; o koľko °C je list chladnejší než vzduch, 0 = VPD vzduchu$/{n;s/^list_rozdiel = 0$/list_rozdiel = 0-2/}' \
  -e '/^; mení to aj číslo za fázou: sudo boxmon faza planta 1.5$/{n;s/^list_rozdiel = 2$/list_rozdiel = 0-2/}' \
  "$ETC/config.ini"
install -d -o "$SVC" -g "$SVC" -m 0700 "$STATE"
if [[ -f /var/lib/$OLD/historia.csv && ! -f $STATE/historia.csv ]]; then
  install -o "$SVC" -g "$SVC" -m 0600 "/var/lib/$OLD/historia.csv" "$STATE/historia.csv"
  echo "Prevzatá história grafov z $OLD"
fi
cat > "$BIN" <<'WRAP'
#!/bin/sh
export LG_WD=/run
run() { /usr/bin/python3 -I /opt/boxmon/boxmon.py "$@"; }
case ${1:-konzola} in
  konzola)
    [ $# -gt 0 ] && shift
    exec /usr/bin/python3 -I /opt/boxmon/konzola.py "$@" ;;
  --raz|--json)
    exec /usr/bin/python3 -I /opt/boxmon/konzola.py "$@" ;;
  help|-h|--help|pomoc)
    cat <<'HELP'
boxmon                      živý výpis meraní, ukončí ho Ctrl+C
boxmon --raz                vypíše hodnoty raz
boxmon --json               surové údaje pre skripty
sudo boxmon scan            stanice v dosahu
sudo boxmon pripoj          vyskúša pripojenie k stanici
sudo boxmon otoc            otočí obraz o 180° a späť
sudo boxmon import SUBOR    doplní grafy z exportu aplikácie VIVOSUN
sudo boxmon demo            skúška displeja

Vzhľad displeja, mení sa za behu služby:
sudo boxmon grafika                  prepne na ďalší v poradí
sudo boxmon grafika modern           všetky hodnoty a tri grafy, jemné body
sudo boxmon grafika pixelart         to isté, väčšie body
sudo boxmon grafika vertical         veľké čísla vedľa seba, krivka pod nimi, jemné body
sudo boxmon grafika verticalpixel    to isté, väčšie body
sudo boxmon grafika wide             veľké čísla pod sebou, krivka v nich ako hladina, jemné body
sudo boxmon grafika widepixel        to isté, väčšie body
sudo boxmon grafika mapa             teplota a vlhkosť na mape VPD so zónami, jemné body
sudo boxmon grafika mapapixel        to isté, väčšie body

Časové pásmo, mení sa za behu služby:
sudo boxmon zona                     vypíše súčasné
sudo boxmon zona Europe/Prague       nastaví pásmo, zoznam: timedatectl list-timezones

Fáza rastu a vhodné VPD, mení sa za behu služby:
sudo boxmon faza                     vypíše súčasnú
sudo boxmon faza planta              0,4 až 0,8 kPa
sudo boxmon faza rast                0,8 až 1,2 kPa
sudo boxmon faza predkvet            1,0 až 1,2 kPa
sudo boxmon faza kvet                1,0 až 1,5 kPa
sudo boxmon faza zretie              1,2 až 1,6 kPa
sudo boxmon faza vlastna             podľa vpd_od a vpd_do v nastavení
sudo boxmon faza planta 0-2          list je o 0 až 2 °C chladnejší než vzduch, tak je to na začiatku
sudo boxmon faza planta 1.5          list je presne o 1,5 °C chladnejší
sudo boxmon faza planta 0            bez rozdielu, teda VPD vzduchu
HELP
    exit ;;
  import|otoc|grafika|zona|faza|scan|demo|pripoj)
    if [ "$(id -u)" -ne 0 ]; then
      echo "Tento príkaz potrebuje práva správcu: sudo boxmon $*" >&2
      exit 1
    fi ;;
esac
case $1 in
  import|pripoj|demo)
    # Služba by prepísala históriu, rušila pripojenie alebo držala displej.
    # Po skončení, aj cez Ctrl+C, sa zapne znova, ak predtým bežala.
    state=$(systemctl is-active boxmon)
    if [ "$state" != inactive ] && [ "$state" != failed ]; then
      trap 'systemctl start boxmon' EXIT
      trap 'exit 130' INT
      trap 'exit 143' TERM HUP
      systemctl stop boxmon
    fi
    run "$@"
    exit $? ;;
  otoc) run "$@" && systemctl restart boxmon ;;
  *) run "$@" ;;
esac
WRAP
chmod 0755 "$BIN"

echo "== Displej"
if [[ -z $panel ]]; then
  # Ak LCD už obsluhuje systém, kreslí sa cezeň. Inak služba ovláda displej priamo.
  for name in /sys/class/graphics/fb[0-9]*/name; do
    [[ -r $name ]] || continue
    grep -qiE '^(vc4|bcm2708|bcm2835|simple)' "$name" || panel=framebuffer
  done
fi
if [[ -z $panel ]]; then
  echo "Displej má viac revízií, vyskúšam ich postupne."
  echo "Ak je obraz biely, čierny, s inými farbami alebo rozsypaný, odpovedz n."
  for try in 3.5-c 3.5-a 3.5-b; do
    if "$BIN" demo --typ "$try"; then panel=$try; break; fi
  done
  [[ -n $panel ]] || die "žiadna revízia nefunguje; skontroluj nasadenie displeja na pinoch"
fi
sed -i "s|^typ *=.*|typ = $panel|" "$ETC/config.ini"

echo "== Stanica"
if [[ -z $mac ]]; then
  current=$(sed -n 's/^mac *= *//p' "$ETC/config.ini")
  echo "Hľadám stanice, 20 sekúnd. Zatvor aplikáciu VIVOSUN v telefóne."
  "$BIN" scan || true
  read -rp "MAC adresa tvojej stanice (hodnoty porovnaj s jej displejom)${current:+ [$current]}: " mac
  mac=${mac:-$current}
fi
mac=${mac^^}
[[ $mac =~ ^([0-9A-F]{2}:){5}[0-9A-F]{2}$ ]] || die "neplatná MAC adresa; po náprave spusti inštaláciu znova"
sed -i "s|^mac *=.*|mac = $mac|" "$ETC/config.ini"

# Staršie nastavenie túto voľbu nemá. Bez overenia sa pripájanie nezapína.
grep -q '^pripajat' "$ETC/config.ini" || sed -i '/^mac *=/a pripajat = no' "$ETC/config.ini"

if ((!keep)); then
  echo "== Pripojenie k stanici"
  echo "Kvôli histórii sa Raspberry Pi k stanici raz pripojí v režime párovania."
  echo "Zapni ho na stanici tak ako pri pridávaní do aplikácie VIVOSUN."
  connected=0
  while read -rp "Enter = pripojiť, p = preskočiť: " answer && [[ $answer != p ]]; do
    if "$BIN" pripoj; then connected=1; break; fi
  done
  if ((connected)); then value=yes; else value=no; echo "Preskočené, stačí vysielanie stanice."
    echo "Neskôr to skúsiš cez: sudo ./install.sh --nanovo"; fi
  sed -i "s|^pripajat *=.*|pripajat = $value|" "$ETC/config.ini"
fi

systemctl daemon-reload
systemctl enable "$SVC"
if systemctl restart "$SVC"; then
  remove_old  # až keď nová služba naozaj beží
  systemctl daemon-reload
  echo "Služba $SVC beží a spustí sa po každom štarte."
  echo "Výpis do konzoly:        boxmon"
  echo "Z iného počítača:        ssh -t ${SUDO_USER:-meno}@$(hostname).local boxmon"
  echo "Otočenie obrazu o 180°:  sudo boxmon otoc"
  echo "Zmena grafiky:           sudo boxmon grafika"
  echo "Fáza rastu a VPD:        sudo boxmon faza planta"
  echo "Všetky príkazy:          boxmon help"
  echo "Import starších dát:     sudo boxmon import export.csv"
else
  journalctl -u "$SVC" -n 20 --no-pager
  die "služba sa nespustila, dôvod je vyššie"
fi
