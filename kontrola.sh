#!/usr/bin/env bash
# Kontrola ovládačov pre THB1S na Raspberry Pi 3 B.
#   ./kontrola.sh                 iba skontroluje, nič nemení
#   sudo ./kontrola.sh --opravit  doinštaluje a zapne, čo chýba
# Návratový kód: 0 v poriadku, 1 niečo chýba, 3 treba reštart
set -uo pipefail
PATH=$PATH:/usr/sbin:/sbin  # modprobe a rfkill bežný používateľ v ceste nemá

R=${KONTROLA_ROOT:-}   # iba pre testy, inak prázdne
FIX=0
case ${1:-} in
  "") ;;
  --opravit) FIX=1 ;;
  *) echo "Použitie: $0 [--opravit]" >&2; exit 2 ;;
esac
if ((FIX)) && [[ -z $R && $EUID -ne 0 ]]; then
  echo "Oprava potrebuje práva správcu: sudo $0 --opravit" >&2
  exit 2
fi

CONFIG=$R/boot/firmware/config.txt
[[ -f $CONFIG ]] || CONFIG=$R/boot/config.txt
STAMP=$(date +%Y%m%d-%H%M%S)
PACKAGES=(bluez rfkill python3-bleak python3-lgpio python3-spidev python3-pil)
problems=0 reboot=0

ok()   { echo "  [ OK ]  $*"; }
bad()  { echo "  [CHYBA] $*"; problems=$((problems + 1)); }
note() { echo "  [ i  ]  $*"; }
did()  { echo "  [OPRAVA] $*"; }

installed() { [[ $(dpkg-query -W -f '${Status}' "$1" 2>/dev/null) == "install ok installed" ]]; }
available() { apt-cache policy "$1" 2>/dev/null | grep -q 'Candidate: [^(]'; }
has_unit()  { systemctl cat "$1" &>/dev/null; }
adapters()  { compgen -G "$R/sys/class/bluetooth/hci*" | grep -v ':' ; }
config_has() { [[ -f $CONFIG ]] && grep -qE "^[[:space:]]*$1" "$CONFIG"; }
# Zakomentuje riadky a vedľa nechá zálohu
disable_lines() {
  cp -p "$2" "$2.boxmon-$STAMP" && sed -i -E "s/^([[:space:]]*($1).*)/# vypnuté pre boxmon: \1/" "$2"
}
lcd_framebuffer() {
  local name
  for name in "$R"/sys/class/graphics/fb[0-9]*/name; do
    [[ -r $name ]] && ! grep -qiE '^(vc4|bcm2708|bcm2835|simple)' "$name" && return 0
  done
  return 1
}

echo "== Doska a systém"
model=$({ tr -d '\0' < "$R/proc/device-tree/model"; } 2>/dev/null)
builtin=1
case $model in
  "Raspberry Pi 3"*|"Raspberry Pi 4"*|"Raspberry Pi 5"*|"Raspberry Pi 400"*|"Raspberry Pi 500"*|"Raspberry Pi Zero W"*|"Raspberry Pi Zero 2"*)
    ok "$model, Bluetooth je na doske" ;;
  "Raspberry Pi"*) builtin=0; note "$model nemá Bluetooth na doske, treba USB adaptér" ;;
  *) builtin=0; bad "toto nie je Raspberry Pi (${model:-model sa nedá zistiť})" ;;
esac
if python3 -c 'import sys; sys.exit(sys.version_info < (3, 11))' 2>/dev/null; then
  ok "systém je dosť nový"
else
  bad "systém je starý, treba Raspberry Pi OS Bookworm alebo novší"
fi
if [[ -d $R/lib/modules/$(uname -r) ]]; then
  ok "ovládače patria k bežiacemu jadru $(uname -r)"
else
  bad "k bežiacemu jadru $(uname -r) chýbajú ovládače, po aktualizácii zrejme nebol reštart"
  reboot=1
fi
if power=$(vcgencmd get_throttled 2>/dev/null) && [[ $power == *=0x* ]]; then
  if (( ${power#*=} & 0x5 )); then
    note "zdroj práve teraz nestíha (podpätie). Použi zdroj 5 V / 2,5 A a krátky hrubší kábel"
  elif (( ${power#*=} & 0x50000 )); then
    note "od štartu už bolo podpätie. Ak sa vráti aj po reštarte, vymeň zdroj alebo kábel (5 V / 2,5 A)"
  else
    ok "napájanie je v poriadku"
  fi
fi

echo "== Balíky"
want=("${PACKAGES[@]}")
if ((builtin)); then
  # Firmvér čipu a na starších systémoch aj služba, ktorá ho zavedie
  for extra in bluez-firmware pi-bluetooth; do
    if installed "$extra" || available "$extra"; then want+=("$extra"); fi
  done
fi
# Čas drží miestny NTP server. Ak už beží iný než chrony, ostane.
ntp=chrony
for other in ntpsec ntp openntpd; do installed "$other" && ntp=$other; done
want+=("$ntp")
missing=()
for package in "${want[@]}"; do installed "$package" || missing+=("$package"); done
if ((${#missing[@]} && FIX)); then
  if apt-get update -q && apt-get install -y --no-install-recommends "${missing[@]}"; then
    did "nainštalované: ${missing[*]}"
    missing=()
  fi
fi
if ((${#missing[@]})); then bad "chýbajú balíky: ${missing[*]}"; else ok "všetky sú nainštalované"; fi

echo "== Bluetooth"
if ((builtin)); then
  if config_has 'dtoverlay=(pi3-)?disable-bt|^[[:space:]]*dtparam=krnbt=off'; then
    if ((FIX)); then
      disable_lines 'dtoverlay=(pi3-)?disable-bt|dtparam=krnbt=off' "$CONFIG"
      did "Bluetooth bol vypnutý v $CONFIG, zapnutý (záloha: ${CONFIG##*/}.boxmon-$STAMP)"
      reboot=1
    else
      bad "Bluetooth je vypnutý v $CONFIG (disable-bt alebo krnbt=off)"
    fi
  else
    ok "v ${CONFIG#"$R"} nie je vypnutý"
  fi

  chip=""
  case $model in
    "Raspberry Pi 3 Model B Plus"*|"Raspberry Pi 3 Model A Plus"*) chip=BCM4345C0 ;;
    "Raspberry Pi 3"*) chip=BCM43430A1 ;;
  esac
  firmware() {
    compgen -G "$R/lib/firmware/brcm/$chip*.hcd*" || compgen -G "$R/lib/firmware/$chip*.hcd*" \
      || compgen -G "$R/etc/firmware/$chip*.hcd*"
  }
  if [[ -n $chip ]]; then
    if ! firmware >/dev/null && ((FIX)) && installed bluez-firmware; then
      apt-get install -y --reinstall bluez-firmware && did "firmvér čipu nainštalovaný znova"
      reboot=1
    fi
    if firmware >/dev/null; then ok "firmvér čipu $chip"; else bad "chýba firmvér čipu $chip (balík bluez-firmware)"; fi
  fi
fi

blocked=$(grep -lE '^[[:space:]]*blacklist[[:space:]]+(bluetooth|btbcm|hci_uart|btusb|spidev|spi[-_]bcm2835)([[:space:]]|$)' \
  "$R"/etc/modprobe.d/*.conf 2>/dev/null)
if [[ -n $blocked ]]; then
  if ((FIX)); then
    while read -r file; do
      disable_lines 'blacklist[[:space:]]+(bluetooth|btbcm|hci_uart|btusb|spidev|spi[-_]bcm2835)([[:space:]]|$)' "$file"
      # modprobe číta iba *.conf, záloha preto nič neovplyvní
      did "odblokované ovládače v $file"
    done <<< "$blocked"
    reboot=1
  else
    bad "ovládače sú zakázané v: ${blocked//$'\n'/, }"
  fi
fi

if ((builtin)); then modules=(bluetooth hci_uart btbcm); else modules=(bluetooth btusb); fi
absent=()
for module in "${modules[@]}"; do modprobe -n -q "$module" || absent+=("$module"); done
if ((${#absent[@]})); then bad "jadro nemá ovládače: ${absent[*]}"; else ok "jadro má ovládače ${modules[*]}"; fi

if ((FIX)); then
  rfkill unblock bluetooth 2>/dev/null
  if [[ -z $(adapters) ]] && ((builtin && !reboot)); then
    if has_unit hciuart.service; then
      systemctl enable hciuart.service &>/dev/null
      systemctl restart hciuart.service &>/dev/null && did "spustená služba hciuart"
    fi
    for _ in 1 2 3 4 5; do [[ -n $(adapters) ]] && break; sleep "${KONTROLA_SLEEP:-1}"; done
    if [[ -z $(adapters) ]]; then
      # Novšie systémy zavádzajú čip priamo z jadra
      if [[ -f $CONFIG ]] && ! has_unit hciuart.service && ! config_has 'dtparam=krnbt=on'; then
        cp -p "$CONFIG" "$CONFIG.boxmon-$STAMP"
        printf '\n[all]\ndtparam=krnbt=on\n' >> "$CONFIG"
        did "zapnuté zavádzanie Bluetooth z jadra (krnbt=on)"
        reboot=1
      elif ((${#missing[@]} == 0)) && [[ -n $(find "$R/var/lib/dpkg/info/bluez-firmware.list" -mmin -10 2>/dev/null) ]]; then
        reboot=1  # firmvér práve pribudol, čip ho načíta pri štarte
      fi
    fi
  fi
  if ! systemctl is-active -q bluetooth || ! systemctl is-enabled -q bluetooth; then
    systemctl enable --now bluetooth &>/dev/null && did "zapnutá služba bluetooth"
  fi
  [[ -n $(adapters) ]] && timeout 10 bluetoothctl power on &>/dev/null
fi

if systemctl is-active -q bluetooth 2>/dev/null; then ok "služba bluetooth beží"; else bad "služba bluetooth nebeží"; fi
if [[ -n $(adapters) ]]; then
  ok "adaptér nájdený: $(adapters | xargs -n1 basename | paste -sd' ')"
  if rfkill list bluetooth 2>/dev/null | grep -q 'blocked: yes'; then bad "Bluetooth je blokovaný (rfkill)"; fi
  if timeout 10 bluetoothctl show 2>/dev/null | grep -q 'Powered: yes'; then
    ok "adaptér je zapnutý"
  else
    bad "adaptér sa nezapol, skús: bluetoothctl power on"
  fi
elif ((reboot)); then
  note "adaptér sa ukáže až po reštarte"
elif ((builtin)); then
  bad "systém nevidí Bluetooth adaptér"
  config_has 'dtoverlay=(pi3-)?disable-wifi' \
    && note "v config.txt je vypnutá WiFi (disable-wifi), na niektorých doskách to vypne aj Bluetooth"
  note "podrobnosti: sudo dmesg | grep -i -E 'bluetooth|hci|brcm'"
else
  bad "systém nevidí Bluetooth adaptér, zapoj USB adaptér s podporou BLE"
fi

echo "== Čas"
if ((FIX)) && ! { systemctl is-active -q "$ntp" && systemctl is-enabled -q "$ntp"; } 2>/dev/null; then
  systemctl enable --now "$ntp" &>/dev/null && did "zapnutá služba $ntp"
fi
if systemctl is-active -q "$ntp" 2>/dev/null; then ok "NTP server $ntp beží"; else bad "NTP server $ntp nebeží"; fi
if [[ $ntp == chrony ]] && command -v chronyc >/dev/null; then
  # Po prvom spustení chvíľu trvá, kým odpovedia servery
  ((FIX)) && timeout 40 chronyc waitsync 15 0 0 2 &>/dev/null
  if tracking=$(timeout 5 chronyc -n tracking 2>/dev/null) && grep -q 'Leap status *: Normal' <<< "$tracking"; then
    ok "hodiny sú zosynchronizované s $(sed -n 's/^Reference ID.*(\(.*\)).*/\1/p' <<< "$tracking")"
  else
    note "hodiny zatiaľ nie sú zosynchronizované, over internet a povolený port UDP 123"
  fi
fi
note "teraz je $(date '+%d.%m.%Y %H:%M'), pásmo $(cat "$R/etc/timezone" 2>/dev/null || date +%Z). Pásmo displeja mení: sudo boxmon zona"

echo "== Displej"
if lcd_framebuffer; then
  ok "LCD už obsluhuje systém, SPI pre službu netreba"
elif [[ -e $R/dev/spidev0.0 ]]; then
  ok "SPI je zapnuté"
else
  overlay=$(grep -E '^[[:space:]]*dtoverlay=[^,:]*(waveshare|tft35|tft9341|mhs|mis35|mpi35|piscreen|ili9|fbtft|pitft)' "$CONFIG" 2>/dev/null | head -1)
  if [[ -n $overlay ]]; then
    bad "displej si drží riadok „$overlay“ v ${CONFIG#"$R"}, ale obraz nebeží. Zakomentuj ho a reštartuj"
  elif ((FIX)); then
    raspi-config nonint do_spi 0 && did "zapnuté SPI"
    sleep "${KONTROLA_SLEEP:-1}"
    if [[ -e $R/dev/spidev0.0 ]]; then ok "SPI je zapnuté"; else note "SPI bude po reštarte"; reboot=1; fi
  else
    bad "SPI je vypnuté"
  fi
fi
if [[ -e $R/dev/gpiochip0 ]]; then ok "GPIO"; else bad "chýba /dev/gpiochip0"; fi

echo
if ((reboot)); then
  ((problems)) && echo "Zostáva problémov: $problems. Po reštarte sa ukáže, či pretrvávajú."
  echo "Treba reštart: sudo reboot. Potom spusti kontrolu alebo inštaláciu znova."
  exit 3
elif ((problems)); then
  ((FIX)) && echo "Nájdené problémy: $problems. Tieto sa automaticky opraviť nedajú." \
    || echo "Nájdené problémy: $problems. Oprava: sudo $0 --opravit"
  exit 1
fi
echo "Všetko je pripravené."
