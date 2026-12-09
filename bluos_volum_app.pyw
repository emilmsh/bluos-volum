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
import shutil
import socket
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
FROZEN = getattr(sys, "frozen", False)  # True når vi kjører som BluOS-volum.exe
ICO = svc.DATA_DIR / "bluos_volum.ico"
STARTUP_DIR = Path(os.environ["APPDATA"]) / "Microsoft/Windows/Start Menu/Programs/Startup"
SHORTCUT = STARTUP_DIR / "BluOS-volum.lnk"
START_MENU = STARTUP_DIR.parent / "BluOS-volum.lnk"  # Start-menyen: trykk Windows-tasten og skriv «BluOS»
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
    make_shortcut(SHORTCUT, "--skjult")


def make_shortcut(lnk, extra_args=""):
    """Lag en Windows-snarvei (.lnk) som starter appen."""
    if FROZEN:
        target, args = Path(sys.executable), extra_args
        icon_loc = f"{target},0"  # ikonet som er bakt inn i exe-en
    else:
        pythonw = Path(sys.executable).with_name("pythonw.exe")
        target = pythonw if pythonw.exists() else Path(sys.executable)
        args = f'"{Path(__file__).resolve()}" {extra_args}'.strip()
        icon_loc = f"{ICO},0"
    ps = (
        "$s=(New-Object -ComObject WScript.Shell).CreateShortcut($env:LNK);"
        "$s.TargetPath=$env:TGT;$s.Arguments=$env:ARGS;"
        "$s.WorkingDirectory=$env:DIR;$s.IconLocation=$env:ICO;$s.Description='BluOS-volum';$s.Save()"
    )
    env = {**os.environ, "LNK": str(lnk), "TGT": str(target), "ARGS": args,
           "DIR": str(target.parent), "ICO": icon_loc}
    subprocess.run(["powershell", "-NoProfile", "-NonInteractive", "-Command", ps],
                   env=env, check=True, creationflags=subprocess.CREATE_NO_WINDOW)


def ask_running_copy_to_show():
    try:
        urllib.request.urlopen(svc.UI_URL + "/api/show", data=b"", timeout=2)
    except Exception:
        pass


INSTALL_EXE = Path(os.environ["LOCALAPPDATA"]) / "Programs" / "BluOS-volum" / "BluOS-volum.exe"


def port_in_use():
    with socket.socket() as s:
        return s.connect_ex(("127.0.0.1", svc.UI_PORT)) == 0


def stop_running_copy():
    """Be en app som allerede kjører om å avslutte (eldre versjoner uten /api/quit stoppes direkte)."""
    if not port_in_use():
        return
    try:
        urllib.request.urlopen(svc.UI_URL + "/api/quit", data=b"", timeout=2)
    except Exception:
        pass
    for _ in range(20):
        if not port_in_use():
            return
        time.sleep(0.25)
    subprocess.run(["taskkill", "/F", "/IM", "BluOS-volum.exe", "/FI", f"PID ne {os.getpid()}"],
                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
    time.sleep(1)


def install_self():
    """Kjører exe-en fra et annet sted (f.eks. Nedlastinger)? Kopier den til Programs og start den derfra.

    Da peker Start-menyen og autostart alltid på samme sted, og en ny nedlasting oppdaterer appen.
    Returnerer True hvis denne prosessen skal avslutte.
    """
    me = Path(sys.executable).resolve()
    if not FROZEN or "--ikke-installer" in sys.argv or me == INSTALL_EXE.resolve():
        return False
    try:
        stop_running_copy()
        INSTALL_EXE.parent.mkdir(parents=True, exist_ok=True)
        for attempt in range(10):
            try:
                shutil.copyfile(me, INSTALL_EXE)
                break
            except PermissionError:  # den gamle exe-en er ikke helt avsluttet ennå
                time.sleep(0.5)
        else:
            raise PermissionError(f"{INSTALL_EXE} er i bruk")
        args = [a for a in sys.argv[1:] if a != "--ikke-installer"]
        subprocess.Popen([str(INSTALL_EXE), *args], cwd=str(INSTALL_EXE.parent), close_fds=True)
        return True
    except Exception as e:
        svc.log(f"Kunne ikke installere til {INSTALL_EXE}: {e}. Kjører herfra i stedet.")
        return False


def main():
    hidden = "--skjult" in sys.argv
    if install_self():
        return
    try:
        ctypes.windll.shell32.SetCurrentProcessExplicitAppUserModelID(APP_ID)  # eget ikon på oppgavelinja
    except Exception:
        pass
    try:
        write_ico(ICO)  # skrives hver gang, så snarveiene alltid har gjeldende ikon
    except OSError:
        pass

    try:
        svc.start_service()
    except OSError:
        ask_running_copy_to_show()  # en kopi kjører allerede: vis vinduet dens
        return
    try:  # hold snarveiene oppdatert (sti, ikon), og legg appen i Start-menyen
        if autostart_on():
            set_autostart(True)
        make_shortcut(START_MENU)
    except Exception as e:
        svc.log(f"Kunne ikke lage snarvei: {e}")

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
    svc.on_quit_request = lambda: quit_app(tray, None)  # en ny versjon ber oss avslutte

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
