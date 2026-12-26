"""kontrola.sh nad napodobeným systémom: falošný koreň a falošné príkazy."""
import os
import platform
import shutil
import subprocess
from pathlib import Path

import pytest

SCRIPT = Path(__file__).resolve().parent.parent / "kontrola.sh"
PI3 = "Raspberry Pi 3 Model B Rev 1.2"
ALL = "bluez rfkill python3-bleak python3-lgpio python3-spidev python3-pil bluez-firmware pi-bluetooth chrony"
STUBS = {
    "dpkg-query": 'grep -qx "${@: -1}" $S/pkgs && printf "install ok installed"',
    "apt-cache": 'grep -qx "$2" $S/repo && echo "  Candidate: 1.0" || echo "  Candidate: (none)"',
    "apt-get": '''echo "apt-get $*" >> $S/log; [ "$1" = install ] || exit 0
for p; do case $p in install|-*) ;; *) echo $p >> $S/pkgs
 [ $p = bluez-firmware ] && mkdir -p $R/lib/firmware/brcm && touch $R/lib/firmware/brcm/BCM43430A1.hcd;; esac; done; true''',
    "systemctl": '''echo "systemctl $*" >> $S/log
case "$1 $2" in "cat hciuart.service") [ -e $S/hciuart ];;
 "restart hciuart.service") [ -e $S/chip ] && mkdir -p $R/sys/class/bluetooth/hci0;;
 "enable --now") touch $S/bt-on;; is-*) [ -e $S/bt-on ];; esac''',
    "bluetoothctl": '[ "$1" = show ] && [ -e $R/sys/class/bluetooth/hci0 ] && echo "Powered: yes"; true',
    "chronyc": 'printf "Reference ID    : C0A80101 (192.168.1.1)\\nLeap status     : %s\\n" "$(cat $S/leap)"',
    "modprobe": "true", "rfkill": "true", "vcgencmd": "cat $S/power",
    "raspi-config": 'echo "raspi-config $*" >> $S/log; [ -e $S/spi-live ] && touch $R/dev/spidev0.0; true',
}


@pytest.fixture
def pi(tmp_path):
    if not shutil.which("bash"):
        pytest.skip("treba bash")
    root, state, stubs = tmp_path / "root", tmp_path / "state", tmp_path / "bin"
    for d in ("proc/device-tree", "boot/firmware", "etc/modprobe.d", "dev", "sys/class/graphics/fb0",
              "sys/class/bluetooth/hci0", "lib/firmware/brcm", f"lib/modules/{platform.release()}"):
        (root / d).mkdir(parents=True)
    state.mkdir()
    stubs.mkdir()
    for name, body in STUBS.items():
        (stubs / name).write_text(f"#!/bin/bash\nR={root}; S={state}\n{body}\n")
        (stubs / name).chmod(0o755)
    (root / "proc/device-tree/model").write_bytes(PI3.encode() + b"\0")
    (root / "boot/firmware/config.txt").write_text("dtparam=audio=on\ndtparam=spi=on\n")
    (root / "sys/class/graphics/fb0/name").write_text("vc4drmfb\n")
    (root / "lib/firmware/brcm/BCM43430A1.hcd").touch()
    for f in ("dev/spidev0.0", "dev/gpiochip0"):
        (root / f).touch()
    for f in ("pkgs", "repo"):
        (state / f).write_text(ALL.replace(" ", "\n") + "\n")
    (state / "leap").write_text("Normal")
    (state / "power").write_text("throttled=0x0\n")
    for f in ("log", "bt-on", "hciuart", "chip", "spi-live"):
        (state / f).touch()

    def run(*args):
        result = subprocess.run(["bash", str(SCRIPT), *args], capture_output=True, text=True, env={
            "PATH": f"{stubs}:{os.environ['PATH']}", "KONTROLA_ROOT": str(root),
            "KONTROLA_SLEEP": "0", "LANG": "C.UTF-8"})
        assert not result.stderr, result.stderr
        return result.returncode, result.stdout

    run.root, run.state = root, state
    run.log = lambda: (state / "log").read_text()
    run.config = root / "boot/firmware/config.txt"
    return run


def test_healthy_pi3(pi):
    for args in ((), ("--opravit",)):
        code, out = pi(*args)
        assert code == 0 and "CHYBA" not in out and "OPRAVA" not in out, out
    assert "apt-get" not in pi.log() and "raspi-config" not in pi.log()


def test_check_never_changes_anything(pi):
    (pi.state / "pkgs").write_text("bluez\n")
    (pi.state / "bt-on").unlink()
    (pi.root / "dev/spidev0.0").unlink()
    pi.config.write_text("dtoverlay=disable-bt\n")
    code, out = pi()
    assert code == 1 and "python3-bleak" in out and "SPI je vypnuté" in out
    assert pi.config.read_text() == "dtoverlay=disable-bt\n"
    assert not any(w in pi.log() for w in ("apt-get", "raspi-config", "enable", "restart"))


def test_fix_installs_missing_and_starts_chip(pi):
    (pi.state / "pkgs").write_text("bluez\n")
    (pi.state / "bt-on").unlink()
    (pi.root / "dev/spidev0.0").unlink()
    (pi.root / "lib/firmware/brcm/BCM43430A1.hcd").unlink()
    (pi.root / "sys/class/bluetooth/hci0").rmdir()
    code, out = pi("--opravit")
    assert code == 0, out
    assert "pi-bluetooth" in pi.log() and "restart hciuart" in pi.log()
    assert pi()[0] == 0


@pytest.mark.parametrize("line", ["dtoverlay=disable-bt", "dtoverlay=pi3-disable-bt", "dtparam=krnbt=off"])
def test_disabled_bluetooth_is_enabled_with_backup(pi, line):
    before = f"dtparam=audio=on\n{line}\n#dtoverlay=disable-bt\ndtparam=spi=on\n"
    pi.config.write_text(before)
    (pi.root / "sys/class/bluetooth/hci0").rmdir()
    code, out = pi("--opravit")
    assert code == 3 and "sudo reboot" in out
    lines = pi.config.read_text().splitlines()
    assert line not in lines and "dtparam=spi=on" in lines and "#dtoverlay=disable-bt" in lines
    backup, = pi.config.parent.glob("config.txt.boxmon-*")
    assert backup.read_text() == before


def test_new_system_without_hciuart_uses_kernel(pi):
    (pi.state / "hciuart").unlink()
    (pi.state / "repo").write_text(ALL.replace(" pi-bluetooth", "").replace(" ", "\n") + "\n")
    (pi.state / "pkgs").write_text((pi.state / "repo").read_text())
    (pi.root / "sys/class/bluetooth/hci0").rmdir()
    assert pi("--opravit")[0] == 3
    assert pi.config.read_text().endswith("[all]\ndtparam=krnbt=on\n")
    code, out = pi("--opravit")  # po reštarte stále nič: nesmie pridávať riadky dookola
    assert code == 1 and "nevidí Bluetooth" in out and pi.config.read_text().count("krnbt") == 1


def test_blacklisted_driver(pi):
    f = pi.root / "etc/modprobe.d/moj.conf"
    f.write_text("blacklist hci_uart\nblacklist pcspkr\n")
    assert pi()[0] == 1
    assert pi("--opravit")[0] == 3
    assert "\nblacklist pcspkr" in f.read_text() and not f.read_text().startswith("blacklist")


def test_pi2_needs_usb_adapter(pi):
    (pi.root / "proc/device-tree/model").write_bytes(b"Raspberry Pi 2 Model B Rev 1.1\0")
    assert pi()[0] == 0  # adaptér hci0 je zapojený
    (pi.root / "sys/class/bluetooth/hci0").rmdir()
    code, out = pi("--opravit")
    assert code == 1 and "USB adaptér" in out and "krnbt" not in pi.config.read_text()


def test_lcd_overlay_is_reported_not_touched(pi):
    (pi.root / "dev/spidev0.0").unlink()
    pi.config.write_text("dtoverlay=waveshare35a\n")
    code, out = pi("--opravit")
    assert code == 1 and "waveshare35a" in out and pi.config.read_text() == "dtoverlay=waveshare35a\n"
    (pi.root / "sys/class/graphics/fb0/name").write_text("fb_ili9486\n")
    assert pi()[0] == 0


def test_undervoltage_and_spi_after_reboot(pi):
    (pi.state / "power").write_text("throttled=0x50000\n")
    assert "podpätie" in pi()[1]
    (pi.root / "dev/spidev0.0").unlink()
    (pi.state / "spi-live").unlink()
    assert pi("--opravit")[0] == 3


def test_time_server(pi):
    assert "zosynchronizované s 192.168.1.1" in pi()[1]
    (pi.state / "leap").write_text("Not synchronised")
    code, out = pi()
    assert code == 0 and "zatiaľ nie sú zosynchronizované" in out  # bez internetu to nie je chyba
    (pi.state / "pkgs").write_text(ALL.replace(" chrony", "").replace(" ", "\n") + "\n")
    assert pi()[0] == 1 and "chrony" in pi()[1]
    assert pi("--opravit")[0] == 0 and "chrony" in pi.log()


def test_other_time_server_is_kept(pi):
    (pi.state / "pkgs").write_text(ALL.replace("chrony", "ntpsec").replace(" ", "\n") + "\n")
    code, out = pi("--opravit")
    assert code == 0 and "ntpsec beží" in out and "apt-get" not in pi.log()
