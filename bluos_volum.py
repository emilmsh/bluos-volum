"""BluOS-volum: husker volum per inngang på DALI Sound Hub (eller annen BluOS-spiller).

Lytter på spilleren via BluOS sitt lokale API (long-polling av /SyncStatus).
- Når du endrer volum, lagres det for inngangen som er aktiv.
- Når du bytter inngang, settes volumet tilbake til det som sist ble brukt der.
- Et valgfritt tak per inngang (f.eks. BluOS) hindrer at et bytte gir for høyt volum.
- Sound Hub-en kan selv ta tilbake forrige volum noen sekunder etter et bytte;
  det oppdages og rettes.

Alle volumtall er i DALI-skalaen (0-50), det samme som vises på anlegget.
API-et bruker 0-100 internt.

UI: http://127.0.0.1:8765 (bare tilgjengelig fra denne maskinen).
Kun standardbiblioteket. Kjør:  python bluos_volum.py   Stopp med Ctrl+C.
"""

import http.client
import json
import os
import shutil
import socket
import sys
import threading
import time
import urllib.request
import webbrowser
import xml.etree.ElementTree as ET
from collections import deque
from concurrent.futures import ThreadPoolExecutor
from http.server import BaseHTTPRequestHandler, ThreadingHTTPServer
from pathlib import Path

HERE = Path(__file__).resolve().parent
RES_DIR = Path(getattr(sys, "_MEIPASS", HERE))  # der ui.html ligger (inni .exe-en når den er bygget)
DATA_DIR = Path(os.environ.get("LOCALAPPDATA", Path.home())) / "BluOS-volum"
DATA_DIR.mkdir(parents=True, exist_ok=True)
for _name in ("innstillinger.json", "volumer.json"):  # flytt gamle filer fra programmappen
    if (HERE / _name).exists() and not (DATA_DIR / _name).exists():
        shutil.copy2(HERE / _name, DATA_DIR / _name)
CONFIG_FILE = DATA_DIR / "innstillinger.json"
STATE_FILE = DATA_DIR / "volumer.json"
UI_FILE = RES_DIR / "ui.html"
UI_PORT = 8765
GUARD_SECONDS = 30  # hvor lenge etter et bytte vi passer på at Sound Hub-en ikke tar tilbake gammelt volum
RESEND_AT = (2, 4, 6)  # sekunder etter bytte: send riktig volum på nytt (Sound Hub-en tar ellers tilbake ~8 s)
REVERT_CHECK_AT = 12   # når vi logger om tilbakehoppet kom
STEER_SECONDS = 40     # maks tid et inngangsbytte fra appen får bruke
STEP_WAIT = 4          # sekunder å vente på at huben melder neste inngang før vi sender steget på nytt

DEFAULT_CONFIG = {
    "ip": "",                   # tom = finn spilleren automatisk; huskes og finnes på nytt hvis den endres
    "port": 11000,
    "skala": 2,                 # API-volum = DALI-volum * skala
    "tak": {"BluOS": 25},       # maks volum (DALI-skala) som settes ved bytte TIL denne inngangen
    "ignorer": [],              # innganger som ikke skal få volumet sitt styrt
    "aktiv": True,              # av = bare lytt, ikke endre volum
}

lock = threading.RLock()
LOG = deque(maxlen=200)
STATE = {
    "connected": False, "player": None, "ip": None, "input": None,
    "volume": None, "inputs": [], "started": time.time(), "last_event": None,
}


LOG_FILE = DATA_DIR / "bluos_volum.log"


def log(msg):
    line = f"{time.strftime('%H:%M:%S')}  {msg}"
    with lock:
        LOG.append(line)
        try:
            if LOG_FILE.exists() and LOG_FILE.stat().st_size > 1_000_000:
                LOG_FILE.replace(LOG_FILE.with_suffix(".log.1"))
            with LOG_FILE.open("a", encoding="utf-8") as f:
                f.write(f"{time.strftime('%Y-%m-%d')} {line}\n")
        except OSError:
            pass
    if sys.stdout:  # None når appen kjører uten konsollvindu (pythonw)
        try:
            print(line, flush=True)
        except (OSError, ValueError):
            pass


def load_json(path, default):
    try:
        return json.loads(path.read_text(encoding="utf-8-sig"))  # tåler BOM fra Notisblokk/PowerShell
    except FileNotFoundError:
        return default
    except (OSError, json.JSONDecodeError) as e:
        log(f"Kunne ikke lese {path.name} ({e}); bruker standard.")
        return default


def save_json(path, data):
    tmp = path.with_suffix(".tmp")
    tmp.write_text(json.dumps(data, indent=2, ensure_ascii=False), encoding="utf-8")
    tmp.replace(path)


cfg = {**DEFAULT_CONFIG, **load_json(CONFIG_FILE, {})}
volumes = load_json(STATE_FILE, {})


class Player:
    def __init__(self, ip, port):
        self.ip, self.port = ip, port
        self._cmd = None                  # gjenbrukt forbindelse for kommandoer (sparer oppkobling)
        self._cmd_lock = threading.Lock()

    def get(self, path, timeout=5):
        url = f"http://{self.ip}:{self.port}{path}"
        with urllib.request.urlopen(url, timeout=timeout) as r:
            return ET.fromstring(r.read())

    def command(self, path):
        """Send en kommando over en åpen forbindelse; kobler opp på nytt én gang hvis den er lukket."""
        with self._cmd_lock:
            for attempt in (1, 2):
                try:
                    if self._cmd is None or self._cmd.host != self.ip:
                        self._cmd = http.client.HTTPConnection(self.ip, self.port, timeout=5)
                    self._cmd.request("GET", path)
                    return ET.fromstring(self._cmd.getresponse().read())
                except (OSError, http.client.HTTPException):
                    if self._cmd:
                        self._cmd.close()
                    self._cmd = None
                    if attempt == 2:
                        raise

    def warm_up(self):
        """Hold kommandoforbindelsen åpen, så et volumbytte slipper å vente på oppkobling."""
        try:
            self.command("/Volume")
        except Exception:
            pass

    def status(self, etag=None, wait=30):
        path = f"/Status?timeout={wait}" + (f"&etag={etag}" if etag else "")
        root = self.get(path, timeout=wait + 10)
        txt = lambda tag: (root.findtext(tag) or "").strip()
        vol = txt("volume")
        return {"etag": root.get("etag"), "title2": txt("title2"), "stream": txt("streamUrl"),
                "volume": int(vol) if vol.lstrip("-").isdigit() else -1}

    def sync_status(self, etag=None, wait=30):
        path = f"/SyncStatus?timeout={wait}" + (f"&etag={etag}" if etag else "")
        root = self.get(path, timeout=wait + 10)
        src = root.find("externalSource")
        items = src.findall("item") if src is not None else []
        return {
            "etag": root.get("etag"),
            "input": src.get("name") if src is not None else None,
            "inputs": [i.get("name") for i in items],
            "bluos_input": next((i.get("name") for i in items if i.get("isBluos") == "true"), None),
            "volume": int(root.get("volume", "-1")),
            "name": root.get("name"),
        }

    def set_volume(self, api_level):
        return int(self.command(f"/Volume?level={api_level}&tell_slaves=1").text)


def probe(ip, port):
    try:
        with socket.create_connection((ip, port), timeout=0.5):
            pass
        return Player(ip, port).sync_status(wait=0)
    except Exception:
        return None


def local_prefixes():
    """/24-nettene denne maskinen er koblet til (f.eks. '192.168.1')."""
    try:
        addrs = {a[4][0] for a in socket.getaddrinfo(socket.gethostname(), None, socket.AF_INET)}
    except OSError:
        addrs = set()
    return [".".join(a.split(".")[:3]) for a in sorted(addrs)
            if not a.startswith(("127.", "169.254."))]


def rediscover(last_ip, port, want_name=None):
    """Skann nettet til sist kjente IP og maskinens egne /24-nett etter en BluOS-spiller."""
    prefixes = ([".".join(last_ip.split(".")[:3])] if last_ip else []) + local_prefixes()
    prefixes = list(dict.fromkeys(prefixes))
    log(f"Leter etter BluOS-spiller på {', '.join(p + '.x' for p in prefixes) or 'ingen nett'} ...")
    ips = [f"{p}.{i}" for p in prefixes for i in range(1, 255)]
    with ThreadPoolExecutor(max_workers=64) as ex:
        found = [(ip, st) for ip, st in zip(ips, ex.map(lambda ip: probe(ip, port), ips)) if st]
    if want_name:
        found = [f for f in found if f[1]["name"] == want_name] or found
    if found:
        log(f"Fant {found[0][1]['name']} på {found[0][0]}")
        return found[0][0]
    return None


def remember(inp, vol, why):
    if inp in cfg["ignorer"] or volumes.get(inp) == vol:
        return
    volumes[inp] = vol
    save_json(STATE_FILE, volumes)
    log(f"Husker {inp} = {vol}{why}")


class Brain:
    """Tar imot meldinger fra begge lyttekanalene og reagerer på den som kommer først."""

    def __init__(self, player):
        self.player = player
        self.lock = threading.Lock()
        self.current = None       # aktiv inngang slik vi kjenner den
        self.inputs = []
        self.bluos_input = None
        self.guard = None
        self.pending = None       # {"input", "t", "via"}: bytte vi har reagert på, venter bekreftelse fra andre kanal
        self.last_vol = None      # sist kjente volum (DALI-skala)
        self.steer = None         # {"target", "vol", "prev_vol", "until"}: bytte appen selv styrer

    def switch_to(self, name):
        """Bytt inngang fra appen: sett volumet for den nye inngangen FØRST, og gå deretter steg for steg
        dit med /ExternalSource?id=+ / id=- (det DALI Sound Hub forstår; samme som BluOS Controller)."""
        with self.lock:
            if name not in self.inputs:
                raise RuntimeError(f"ukjent inngang: {name}")
            if self.steer:
                raise RuntimeError(f"holder allerede på å bytte til {self.steer['target']}")
            if self.current == name:
                return f"{name} er allerede aktiv"
            target = volumes.get(name, self.last_vol)
            cap = cfg["tak"].get(name)
            if target is not None and cap is not None and target > cap:
                target = cap
            prev_vol = self.last_vol
            if cfg["aktiv"] and target is not None and target != self.last_vol:
                self.player.set_volume(target * cfg["skala"])
                self.last_vol = target
            self.steer = {"target": name, "vol": target, "prev_vol": prev_vol,
                          "until": time.time() + STEER_SECONDS}
            log(f"Bytter til {name} fra appen (volum {target} satt først)")
        threading.Thread(target=self._steer_loop, args=(self.steer,), daemon=True).start()
        return "ok"

    def _steer_loop(self, s):
        steps = 0
        while time.time() < s["until"]:
            with self.lock:
                if self.steer is not s:
                    return
                cur = self.current
                if cur == s["target"]:
                    return
                if cur not in self.inputs:
                    break
                d = "%2B" if self.inputs.index(s["target"]) > self.inputs.index(cur) else "-"
            try:
                self.player.command(f"/ExternalSource?id={d}")
                steps += 1
            except Exception as e:
                log(f"  Bytte-kommando feilet: {e}")
            t_end = time.time() + STEP_WAIT
            while time.time() < t_end:  # vent til huben melder ny inngang (ellers send på nytt)
                time.sleep(0.1)
                with self.lock:
                    if self.current != cur or self.steer is not s:
                        break
        with self.lock:
            if self.steer is s:
                self.steer = None
                log(f"  Kom ikke fram til {s['target']} (står på {self.current} etter {steps} steg)")

    def _steer_report(self, inp):
        """Kalles med låsen holdt når en inngang meldes mens appen styrer et bytte. True = håndtert."""
        s = self.steer
        if not s:
            return False
        if time.time() > s["until"]:
            self.steer = None
            return False
        if inp == s["target"]:
            self.steer = None
            return False  # framme: vanlig byttelogikk tar over (volumet er allerede riktig)
        if inp != self.current:
            log(f"  passerer {inp}")
            self.current = inp
        return True  # mellomsteg: ikke sett eller husk volum

    def reset(self):
        with self.lock:
            self.current = None

    def report(self, via, inp, api_vol, info=None):
        """via = 'Status' eller 'SyncStatus'. inp = inngang (None hvis kanalen ikke vet)."""
        t = time.perf_counter()
        scale = cfg["skala"]
        if api_vol < 0:
            return
        vol = round(api_vol / scale)
        with self.lock:
            if info:  # fra SyncStatus: fullt bilde
                self.inputs, self.bluos_input = info["inputs"], info["bluos_input"]
                with lock:
                    STATE.update(connected=True, player=info["name"], ip=self.player.ip,
                                 inputs=info["inputs"], bluos_input=info["bluos_input"],
                                 last_event=time.time())
            if self.current is None:
                if via != "SyncStatus" or inp is None:
                    return  # start alltid fra SyncStatus, som kjenner alle innganger
                log(f"Tilkoblet {info['name']} på {self.player.ip}. Inngang: {inp}, volum {vol}")
                self.current, self.last_vol = inp, vol
                with lock:
                    STATE.update(input=inp, volume=vol)
                remember(inp, vol, " (nåværende nivå ved oppstart)")
                return
            inp = inp or self.current
            with lock:
                STATE.update(input=inp, volume=vol, last_event=time.time())

            p = self.pending
            if p and inp == p["input"] and via != p["via"]:
                log(f"  ({via} meldte samme bytte {(t - p['t']) * 1000:.0f} ms senere enn {p['via']})")
                self.pending = None
                return  # denne meldingen kan ha volumet fra før vi rettet det; ikke tolk den

            s = self.steer
            if self._steer_report(inp):
                return
            self.last_vol = vol
            if inp != self.current:
                self._switch(via, inp, vol, t, steered=s)
                return

            # Sound Hub-en tok tilbake volumet fra forrige inngang rett etter byttet: sett riktig igjen.
            g = self.guard
            if (g and cfg["aktiv"] and time.time() < g["until"] and vol == g["old"]
                    and g["left"] > 0 and abs(vol - g["target"]) > 1):
                g["left"] -= 1
                g["reverts"] += 1
                got = self.player.set_volume(g["target"] * scale)
                self.last_vol = g["target"]
                log(f"  Sound Hub tok tilbake {vol}; satte {inp} til {g['target']} igjen "
                    f"(bekrefter {round(got / scale)}, meldt av {via})")
                return
            if g and vol == g["target"]:
                return  # vårt eget volum som kommer tilbake på den andre kanalen
            remember(inp, vol, "")

    def _follow_up(self, g):
        """Send riktig volum på nytt mens byttet pågår, så Sound Hub-en forhåpentlig ikke tar tilbake
        det gamle etter ~8 s. Stopper hvis du endrer volumet selv eller bytter igjen."""
        start = time.time()
        sent = 0
        for at in RESEND_AT:
            time.sleep(max(0, start + at - time.time()))
            with self.lock:
                if self.guard is not g or self.current != g["input"]:
                    return  # nytt bytte: ingenting å rapportere om dette
                if self.last_vol != g["target"]:
                    return  # du har endret volumet selv; ikke overstyr
                try:
                    self.player.set_volume(g["target"] * cfg["skala"])
                    sent += 1
                except Exception:
                    pass
        time.sleep(max(0, start + REVERT_CHECK_AT - time.time()))
        with self.lock:
            if self.guard is g:
                result = ("kom likevel" if g["reverts"] else "uteble")
                log(f"  Tilbakehopp etter byttet til {g['input']} {result} "
                    f"(volumet sendt på nytt {sent} ganger)")

    def _switch(self, via, inp, vol, t_seen, steered=None):
        scale = cfg["skala"]
        if steered and steered["target"] == inp and steered["vol"] is not None and vol != steered["vol"]:
            # Huben tok tilbake det gamle volumet mens vi byttet: rett det som ved et vanlig bytte.
            steered = None
        if steered and steered["target"] == inp:
            prev = self.current
            self.current, self.pending = inp, {"input": inp, "t": t_seen, "via": via}
            self.guard = None
            pv = steered["prev_vol"]
            if pv is not None and pv != vol and cfg["aktiv"]:
                # Sound Hub-en kan ta tilbake forrige volum ~8 s etter byttet; pass på som ellers.
                self.guard = {"until": time.time() + GUARD_SECONDS, "old": pv, "target": vol, "left": 3,
                              "reverts": 0, "input": inp}
            log(f"Bytte: {prev} -> {inp} (fra appen). Volum {vol} var satt før byttet")
            return
        prev, self.current, self.guard = self.current, inp, None
        self.pending = {"input": inp, "t": t_seen, "via": via}
        if inp in cfg["ignorer"] or not cfg["aktiv"]:
            log(f"Bytte: {prev} -> {inp} (meldt av {via}; ikke styrt)")
            return
        target = volumes.get(inp, vol)
        cap = cfg["tak"].get(inp)
        capped = cap is not None and target > cap
        if capped:
            target = cap
        if target != vol:
            got = self.player.set_volume(target * scale)
            ms = (time.perf_counter() - t_seen) * 1000
            self.last_vol = target
            g = {"until": time.time() + GUARD_SECONDS, "old": vol, "target": target, "left": 3,
                 "reverts": 0, "input": inp}
            self.guard = g
            log(f"Bytte: {prev} -> {inp} (meldt av {via}). Satte volum {vol} -> {target}"
                f"{' (tak)' if capped else ''} på {ms:.0f} ms, spiller bekrefter {round(got / scale)}")
            threading.Thread(target=self._follow_up, args=(g,), daemon=True).start()
        else:
            log(f"Bytte: {prev} -> {inp} (meldt av {via}). Volum {vol} er allerede riktig")
        remember(inp, target, "")


def status_input(st, brain):
    """Hvilken inngang /Status peker på, eller None hvis den ikke sier det sikkert."""
    if not brain.inputs:
        return None
    if st["stream"].startswith("Capture:") and st["title2"] in brain.inputs:
        return st["title2"]
    if st["stream"] and not st["stream"].startswith("Capture:"):
        return brain.bluos_input  # strømming (Spotify, radio …) går via BluOS-inngangen
    return None


def status_loop(player, brain):
    etag = None
    while True:
        if not player.ip:
            time.sleep(1)
            continue
        try:
            st = player.status(etag)
        except Exception:
            etag = None
            time.sleep(2)
            continue
        if st["etag"] == etag:
            continue
        etag = st["etag"]
        try:
            brain.report("Status", status_input(st, brain), st["volume"])
        except Exception as e:
            log(f"Feil ved behandling av /Status: {e}")


def warm_loop(player):
    while True:
        time.sleep(20)
        if player.ip:
            player.warm_up()


BRAIN = None  # settes av watch_loop; brukes av UI-et for bytte fra appen


def watch_loop():
    global BRAIN
    player = Player(cfg["ip"], cfg["port"])
    brain = BRAIN = Brain(player)
    etag, name = None, None
    log(f"Starter. Lagrede volumer: {volumes or 'ingen ennå'}. Tak: {cfg['tak'] or 'ingen'}")
    threading.Thread(target=status_loop, args=(player, brain), daemon=True).start()
    threading.Thread(target=warm_loop, args=(player,), daemon=True).start()

    while True:
        if not player.ip:
            found = rediscover("", player.port)
            if not found:
                log("Fant ingen BluOS-spiller. Prøver igjen om 30 s.")
                time.sleep(30)
                continue
            player.ip = cfg["ip"] = found
            save_json(CONFIG_FILE, cfg)
        try:
            st = player.sync_status(etag)
        except Exception as e:
            with lock:
                STATE["connected"] = False
            log(f"Mistet kontakt med {player.ip} ({e.__class__.__name__}).")
            time.sleep(3)
            if not probe(player.ip, player.port):
                new_ip = rediscover(player.ip, player.port, name)
                if new_ip and new_ip != player.ip:
                    player.ip = cfg["ip"] = new_ip
                    save_json(CONFIG_FILE, cfg)
                elif not new_ip:
                    log("Fant ingen spiller. Prøver igjen om 30 s.")
                    time.sleep(30)
            etag = None
            brain.reset()
            continue

        if st["etag"] == etag:
            continue  # tidsavbrudd uten endring
        etag = st["etag"]
        name = name or st["name"]
        if st["input"] is None:
            continue
        try:
            brain.report("SyncStatus", st["input"], st["volume"], info=st)
        except Exception as e:
            log(f"Feil ved behandling av /SyncStatus: {e}")


on_show_request = None  # settes av Windows-appen
on_quit_request = None  # settes av Windows-appen


class UI(BaseHTTPRequestHandler):
    def log_message(self, *a):
        pass

    def send(self, code, body, ctype="application/json; charset=utf-8"):
        data = body.encode("utf-8") if isinstance(body, str) else body
        self.send_response(code)
        self.send_header("Content-Type", ctype)
        self.send_header("Cache-Control", "no-store")
        self.send_header("Content-Length", str(len(data)))
        self.end_headers()
        self.wfile.write(data)

    def do_GET(self):
        if self.path in ("/", "/index.html"):
            return self.send(200, UI_FILE.read_bytes(), "text/html; charset=utf-8")
        if self.path == "/api/state":
            with lock:
                body = {**STATE, "volumes": volumes, "tak": cfg["tak"], "ignorer": cfg["ignorer"],
                        "aktiv": cfg["aktiv"], "log": list(LOG)[-40:], "now": time.time()}
            return self.send(200, json.dumps(body, ensure_ascii=False))
        self.send(404, "{}")

    def do_POST(self):
        # Bare samme opphav (siden selv) får endre innstillinger.
        origin = self.headers.get("Origin")
        if origin and origin not in (f"http://127.0.0.1:{UI_PORT}", f"http://localhost:{UI_PORT}"):
            return self.send(403, "{}")
        if self.path == "/api/show":  # en ny start av appen ber den som kjører om å vise vinduet
            if on_show_request:
                on_show_request()
            return self.send(200, '{"ok": true}')
        if self.path == "/api/switch":
            try:
                if BRAIN is None:
                    raise RuntimeError("ikke koblet til ennå")
                n = int(self.headers.get("Content-Length", 0))
                name = json.loads(self.rfile.read(n) or b"{}").get("input")
                return self.send(200, json.dumps({"ok": True, "melding": BRAIN.switch_to(name)}, ensure_ascii=False))
            except Exception as e:
                log(f"Kunne ikke bytte inngang: {e}")
                return self.send(500, json.dumps({"error": str(e)}, ensure_ascii=False))
        if self.path == "/api/quit":  # en ny versjon ber den gamle om å avslutte før oppdatering
            self.send(200, '{"ok": true}')
            if on_quit_request:
                threading.Thread(target=on_quit_request, daemon=True).start()
            return
        if self.path != "/api/settings":
            return self.send(404, "{}")
        try:
            data = json.loads(self.rfile.read(int(self.headers.get("Content-Length", 0))) or b"{}")
            clean = lambda d: {str(k): int(v) for k, v in d.items() if v is not None and 0 <= int(v) <= 50}
            with lock:
                if "volumes" in data:
                    volumes.clear()
                    volumes.update(clean(data["volumes"]))
                    save_json(STATE_FILE, volumes)
                if "tak" in data:
                    cfg["tak"] = clean(data["tak"])
                if "aktiv" in data:
                    cfg["aktiv"] = bool(data["aktiv"])
                save_json(CONFIG_FILE, cfg)
            log(f"Innstillinger endret i UI: nivåer {volumes}, tak {cfg['tak']}, aktiv={cfg['aktiv']}")
            self.send(200, '{"ok": true}')
        except (ValueError, TypeError, AttributeError) as e:
            self.send(400, json.dumps({"error": str(e)}))


UI_URL = f"http://127.0.0.1:{UI_PORT}"


def set_active(on):
    with lock:
        cfg["aktiv"] = bool(on)
        save_json(CONFIG_FILE, cfg)
    log(f"Automatikk {'på' if on else 'av'}")


def start_service():
    """Start lytter og UI-server i bakgrunnstråder. Kaster OSError hvis en annen kopi allerede kjører."""
    class Server(ThreadingHTTPServer):
        allow_reuse_address = False  # på Windows ville SO_REUSEADDR latt to kopier dele porten
    server = Server(("127.0.0.1", UI_PORT), UI)
    if not CONFIG_FILE.exists():
        save_json(CONFIG_FILE, cfg)
    threading.Thread(target=watch_loop, daemon=True).start()
    threading.Thread(target=server.serve_forever, daemon=True).start()
    log(f"UI: {UI_URL}")
    return server


def main():
    try:
        start_service()
    except OSError:
        print(f"Kjører allerede. Åpner {UI_URL}")
        webbrowser.open(UI_URL)
        return
    if "--no-browser" not in sys.argv:
        webbrowser.open(UI_URL)
    while True:
        time.sleep(3600)


if __name__ == "__main__":
    try:
        main()
    except KeyboardInterrupt:
        log("Stoppet.")
