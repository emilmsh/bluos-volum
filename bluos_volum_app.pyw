"""BluOS-volum som liten Windows-app i systemstatusfeltet (ved klokka).

Start med dobbeltklikk, eller:  pythonw bluos_volum_app.pyw
Krever:  pip install pystray   (Pillow følger med som avhengighet)

Ikonet er grønt når tjenesten styrer volumet, gult når den bare lytter eller
mangler kontakt med anlegget. Klikk på ikonet for å åpne innstillingene.
"""

import os
import subprocess
import sys
import threading
import time
import webbrowser
from pathlib import Path

import pystray
from PIL import Image, ImageDraw

import bluos_volum as svc

STARTUP_DIR = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
SHORTCUT = STARTUP_DIR / "BluOS-volum.lnk"
COLORS = {"ok": (76, 175, 125), "warn": (224, 168, 58), "bad": (217, 83, 79)}


def make_icon(color):
    """Høyttalerikon med lydbølger, tegnet i ønsket farge."""
    s = 64
    img = Image.new("RGBA", (s, s), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((2, 2, s - 2, s - 2), radius=14, fill=(26, 29, 32, 255))
    d.polygon([(14, 26), (22, 26), (32, 16), (32, 48), (22, 38), (14, 38)], fill=color)
    d.arc((26, 20, 44, 44), start=-50, end=50, fill=color, width=4)
    d.arc((26, 12, 54, 52), start=-50, end=50, fill=color, width=4)
    return img


ICONS = {k: make_icon(c) for k, c in COLORS.items()}


def status():
    with svc.lock:
        st = dict(svc.STATE)
        active = svc.cfg["aktiv"]
    if not st["connected"]:
        return "warn", "Ingen kontakt med anlegget"
    text = f"{st['input']} · volum {st['volume']}"
    return ("ok", text) if active else ("warn", f"Bare lytter · {text}")


def autostart_on():
    return SHORTCUT.exists()


def set_autostart(on):
    if not on:
        SHORTCUT.unlink(missing_ok=True)
        return
    pythonw = Path(sys.executable).with_name("pythonw.exe")
    target = pythonw if pythonw.exists() else Path(sys.executable)
    script = Path(__file__).resolve()
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
        "$s.TargetPath=$env:TGT;$s.Arguments='\"'+$env:SCR+'\"';"
        "$s.WorkingDirectory=$env:DIR;$s.Description='BluOS-volum';$s.Save()"
    )
    env = {**os.environ, "LNK": str(SHORTCUT), "TGT": str(target), "SCR": str(script), "DIR": str(script.parent)}
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   env=env, check=True, creationflags=subprocess.CREATE_NO_WINDOW)


def main():
    try:
        svc.start_service()
    except OSError:
        webbrowser.open(svc.UI_URL)  # en kopi kjører allerede: bare vis den
        return

    def open_ui(icon=None, item=None):
        webbrowser.open(svc.UI_URL)

    def toggle_active(icon, item):
        svc.set_active(not svc.cfg["aktiv"])

    def toggle_autostart(icon, item):
        try:
            set_autostart(not autostart_on())
        except Exception as e:
            svc.log(f"Kunne ikke endre autostart: {e}")

    def quit_app(icon, item):
        svc.log("Avsluttet fra systemstatusfeltet")
        icon.stop()

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: status()[1], None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Åpne innstillinger", open_ui, default=True),
        pystray.MenuItem("Styr volumet automatisk", toggle_active, checked=lambda item: svc.cfg["aktiv"]),
        pystray.MenuItem("Start når jeg logger inn", toggle_autostart, checked=lambda item: autostart_on()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Avslutt", quit_app),
    )
    icon = pystray.Icon("bluos_volum", ICONS["warn"], "BluOS-volum", menu)

    def refresh():
        last = None
        while True:
            kind, text = status()
            if (kind, text) != last:
                icon.icon = ICONS[kind]
                icon.title = f"BluOS-volum – {text}"
                icon.update_menu()
                last = (kind, text)
            time.sleep(1)

    threading.Thread(target=refresh, daemon=True).start()
    icon.run()


if __name__ == "__main__":
    main()
