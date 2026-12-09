"""BluOS-volum som Windows-app: eget vindu + ikon i systemstatusfeltet.

Start med dobbeltklikk, eller:  pythonw bluos_volum_app.pyw
  --skjult   start uten å vise vinduet (brukes ved autostart)
Krever:  pip install pystray pywebview

- Vinduet viser status, volum per inngang, tak og logg.
- Lukker du vinduet, fortsetter appen i systemstatusfeltet (ved klokka).
- Ikonet er grønt når appen styrer volumet, gult når den bare lytter eller
  mangler kontakt med anlegget. Avslutt fra ikonets meny.
"""

import ctypes
import os
import subprocess
import sys
import threading
import time
import urllib.request
from pathlib import Path

import pystray
import webview

import bluos_volum as svc
from ikon import make_icon, write_ico

APP_ID = "emilmsh.bluos-volum"
HERE = Path(__file__).resolve().parent
ICO = HERE / "bluos_volum.ico"
STARTUP_DIR = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
SHORTCUT = STARTUP_DIR / "BluOS-volum.lnk"
ICONS = {k: make_icon(k, 64) for k in ("ok", "warn", "bad")}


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
        "$s.TargetPath=$env:TGT;$s.Arguments='\"'+$env:SCR+'\" --skjult';"
        "$s.WorkingDirectory=$env:DIR;$s.IconLocation=$env:ICO;$s.Description='BluOS-volum';$s.Save()"
    )
    env = {**os.environ, "LNK": str(SHORTCUT), "TGT": str(target), "SCR": str(script),
           "DIR": str(script.parent), "ICO": str(ICO)}
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   env=env, check=True, creationflags=subprocess.CREATE_NO_WINDOW)


def ask_running_copy_to_show():
    try:
        urllib.request.urlopen(svc.UI_URL + "/api/show", data=b"", timeout=2)
    except Exception:
        pass


def main():
    hidden = "--skjult" in sys.argv
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # eget ikon på oppgavelinja
    except Exception:
        pass
    if not ICO.exists():
        write_ico(ICO)

    try:
        svc.start_service()
    except OSError:
        ask_running_copy_to_show()  # en kopi kjører allerede: vis vinduet dens
        return
    if autostart_on():
        try:
            set_autostart(True)  # hold snarveien oppdatert (sti, ikon, --skjult)
        except Exception:
            pass

    state = {"quitting": False}
    window = webview.create_window(
        "BluOS-volum", svc.UI_URL, width=540, height=590, min_size=(420, 400),
        hidden=hidden, background_color="#111315",
    )

    def show(*_):
        window.show()
        try:
            window.restore()
        except Exception:
            pass

    svc.on_show_request = show

    def on_closing():
        if state["quitting"]:
            return True
        window.hide()  # lukk = fortsett i systemstatusfeltet
        return False

    window.events.closing += on_closing

    def set_window_icon():
        # Via Win32 med PostMessage, fra egen tråd: å røre WinForms-vinduet direkte herfra låser det.
        u32 = ctypes.windll.user32
        u32.FindWindowW.restype = ctypes.c_void_p
        u32.LoadImageW.restype = ctypes.c_void_p
        u32.PostMessageW.argtypes = [ctypes.c_void_p, ctypes.c_uint, ctypes.c_size_t, ctypes.c_void_p]
        for _ in range(20):
            hwnd = u32.FindWindowW(None, "BluOS-volum")
            if hwnd:
                break
            time.sleep(0.25)
        else:
            return
        for which, px in ((1, 32), (0, 16)):  # ICON_BIG, ICON_SMALL
            hicon = u32.LoadImageW(None, str(ICO), 1, px, px, 0x10)  # IMAGE_ICON, LR_LOADFROMFILE
            if hicon:
                u32.PostMessageW(hwnd, 0x0080, which, hicon)  # WM_SETICON

    window.events.shown += lambda: threading.Thread(target=set_window_icon, daemon=True).start()

    def toggle_active(icon, item):
        svc.set_active(not svc.cfg["aktiv"])

    def toggle_autostart(icon, item):
        try:
            set_autostart(not autostart_on())
        except Exception as e:
            svc.log(f"Kunne ikke endre autostart: {e}")

    def quit_app(icon, item):
        svc.log("Avsluttet")
        state["quitting"] = True
        icon.stop()
        window.destroy()

    menu = pystray.Menu(
        pystray.MenuItem(lambda item: status()[1], None, enabled=False),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Åpne BluOS-volum", show, default=True),
        pystray.MenuItem("Styr volumet automatisk", toggle_active, checked=lambda item: svc.cfg["aktiv"]),
        pystray.MenuItem("Start når jeg logger inn", toggle_autostart, checked=lambda item: autostart_on()),
        pystray.Menu.SEPARATOR,
        pystray.MenuItem("Avslutt", quit_app),
    )
    tray = pystray.Icon("bluos_volum", ICONS["warn"], "BluOS-volum", menu)

    def refresh():
        last = None
        while not state["quitting"]:
            kind, text = status()
            if (kind, text) != last:
                tray.icon = ICONS[kind]
                tray.title = f"BluOS-volum – {text}"
                tray.update_menu()
                last = (kind, text)
            time.sleep(1)

    tray.run_detached()
    threading.Thread(target=refresh, daemon=True).start()
    webview.start()  # blokkerer til vinduet ødelegges (Avslutt)
    state["quitting"] = True
    tray.stop()


if __name__ == "__main__":
    main()
