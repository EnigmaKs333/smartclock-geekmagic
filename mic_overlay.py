"""mic_overlay.py – Mikrofon-Overlay für die SmartClock (240x240).

Zwei Auslöser (config "trigger"):
  "device" – Standard. Sobald ein Mikrofon angeschlossen wird, wird geprüft,
             ob es stumm ist. Kurzer Vollbild-Hinweis (AN grün / AUS rot),
             danach bleibt ein Banner stehen, solange das Mikro steckt
             (grün = an, rot = aus; mit banner_when_muted=false nur bei an).
  "usage"  – Overlay, solange irgendeine App das Mikro benutzt.
  "both"   – beides.

Erkennung: Windows-Registry, CapabilityAccessManager\\ConsentStore\\microphone.
Das ist dieselbe Quelle, aus der Windows das Mikrofon-Symbol in der Taskleiste
speist. Eine App benutzt das Mikro gerade, wenn LastUsedTimeStart > 0 und
LastUsedTimeStop == 0 ist. Es wird nur winreg gebraucht, kein COM. Damit gibt es
keinen Konflikt mit dem GSMTC/MTA-Fix (sys.coinit_flags = 0).

Config-Block (geekmagic_app_config.json):
    "mic_overlay": {
        "enabled": true,
        "trigger": "device",
        "devices": [],
        "ignore_devices": ["Webcam"],
        "notice_seconds": 6,
        "notice_on_start": true,
        "min_level": 0.0,
        "on_text": "MIC AN",
        "off_text": "MIC AUS",
        "on_color": "#2FA84F",
        "off_color": "#E0242B",
        "banner_when_muted": true,
        "style": "banner",          # banner | frame | full
        "position": "top",          # top | bottom (nur banner)
        "text": "MIC AN",
        "muted_text": "MIC STUMM",
        "show_app_name": true,
        "color": "#E0242B",
        "muted_color": "#8A8A8A",
        "poll_seconds": 1.5,
        "off_delay_seconds": 3,
        "ignore_apps": ["NVIDIA Broadcast", "voicemeeter"],
        "brightness_boost": 0
    }
"""

from __future__ import annotations

import os
import time

from PIL import Image, ImageDraw, ImageFont

try:
    import winreg  # nur unter Windows vorhanden
except ImportError:  # Linux/Test
    winreg = None

CONSENT_KEY = (r"Software\Microsoft\Windows\CurrentVersion"
               r"\CapabilityAccessManager\ConsentStore\microphone")

DEFAULTS = {
    "enabled": True,
    "trigger": "device",
    "devices": [],                # leer = alle; sonst Namensteile, z. B. ["Rode", "Yeti"]
    "ignore_devices": [],         # z. B. ["Webcam", "Realtek"]
    "ignore_virtual": True,       # virtuelle Treiber (Steam, Voicemeeter, NVIDIA Broadcast ...) ignorieren
    "notice_seconds": 6,
    "notice_on_start": True,      # beim Start schon eingesteckte Mikros prüfen
    "min_level": 0.0,             # Pegel <= min_level gilt als stumm (0..1)
    "on_text": "MIC AN",          # Mikro offen
    "off_text": "MIC AUS",        # Mikro stumm
    "on_color": "#2FA84F",        # grün = an
    "off_color": "#E0242B",       # rot  = aus
    "banner_when_muted": True,    # Banner auch bei stumm zeigen (rot)
    "style": "badge",           # badge | banner | frame | full  (badge seit 23.11. Standard)
    "position": "top",
    "text": "MIC AN",
    "muted_text": "MIC STUMM",
    "show_app_name": True,
    "color": "#E0242B",
    "muted_color": "#8A8A8A",
    "poll_seconds": 1.5,
    "off_delay_seconds": 3,
    "ignore_apps": [],
    "brightness_boost": 0,
}

# Bekannte Programmnamen hübscher anzeigen
PRETTY = {
    "discord": "Discord",
    "teams": "Teams",
    "ms-teams": "Teams",
    "zoom": "Zoom",
    "obs64": "OBS",
    "obs32": "OBS",
    "chrome": "Chrome",
    "msedge": "Edge",
    "firefox": "Firefox",
    "opera": "Opera",
    "brave": "Brave",
    "steam": "Steam",
    "steamwebhelper": "Steam",
    "skype": "Skype",
    "telegram": "Telegram",
    "whatsapp": "WhatsApp",
    "audacity": "Audacity",
    "windowssoundrecorder": "Rekorder",
    "nvidia broadcast": "NVIDIA Broadcast",
}


# Virtuelle Aufnahmegeräte, die Programme installieren. Sie sind immer
# "angeschlossen" und meist nie stumm, sind aber kein echtes Mikrofon.
VIRTUAL_DEVICES = [
    "steam streaming",            # Steam Remote Play
    "voicemeeter", "vb-audio", "cable output", "virtual cable",
    "nvidia broadcast", "nvidia rtx voice",
    "stereomix", "stereo mix", "what u hear", "wave out mix",
    "obs", "virtual", "camo", "droidcam", "iriun", "krisp",
    "discord stream", "elgato wave link", "wave link", "sonar",
]


def is_virtual_device(name: str) -> bool:
    n = name.lower()
    return any(v in n for v in VIRTUAL_DEVICES)


def get_cfg(config: dict | None) -> dict:
    cfg = dict(DEFAULTS)
    if config:
        cfg.update((config.get("mic_overlay") or {}))
    return cfg


# ---------------------------------------------------------------- Erkennung

def _pretty_name(raw: str) -> str:
    """'C:#Program Files#Discord#app-1.0#Discord.exe' -> 'Discord',
    'Microsoft.WindowsSoundRecorder_8wekyb3d8bbwe' -> 'Rekorder'."""
    name = raw.replace("#", "\\")
    if "\\" in name:
        name = os.path.splitext(name.rsplit("\\", 1)[-1])[0]
    else:
        name = name.split("_", 1)[0]          # Paket-Hash abschneiden
        name = name.rsplit(".", 1)[-1]        # Herausgeber abschneiden
    key = name.lower()
    return PRETTY.get(key, name)


def _in_use(key) -> bool:
    try:
        start, _ = winreg.QueryValueEx(key, "LastUsedTimeStart")
        stop, _ = winreg.QueryValueEx(key, "LastUsedTimeStop")
    except OSError:
        return False
    return bool(start) and stop == 0


def _scan(root, path: str, out: list[str]) -> None:
    try:
        base = winreg.OpenKey(root, path)
    except OSError:
        return
    with base:
        i = 0
        while True:
            try:
                sub = winreg.EnumKey(base, i)
            except OSError:
                break
            i += 1
            try:
                with winreg.OpenKey(base, sub) as k:
                    if sub == "NonPackaged":
                        _scan(root, path + "\\NonPackaged", out)
                    elif _in_use(k):
                        out.append(_pretty_name(sub))
            except OSError:
                continue


def mic_apps_in_use(ignore: list[str] | None = None) -> list[str]:
    """Liste der Apps, die gerade ein Mikrofon benutzen (leer = keins)."""
    if winreg is None:
        return []
    found: list[str] = []
    for root in (winreg.HKEY_CURRENT_USER, winreg.HKEY_LOCAL_MACHINE):
        _scan(root, CONSENT_KEY, found)
    ign = [s.lower() for s in (ignore or [])]
    result = []
    for app in found:
        if any(s in app.lower() for s in ign):
            continue
        if app not in result:
            result.append(app)
    return result


# Alle COM-Aufrufe (pycaw/comtypes) laufen in EINEM festen Thread, der als MTA
# initialisiert ist. Dort werden die COM-Objekte auch wieder freigegeben
# (del + gc.collect). Grund: Gibt der Garbage Collector comtypes-Objekte in
# einem anderen Thread frei, stürzt Python mit "access violation" ab
# (so im smartclock_crash.log vom 21./22.11. zu sehen).
_COM = {"thread": None, "q": None}
_PKEY_NAME = "{a45c254e-df1c-4efd-8020-67d146a850e0},2"      # z. B. "Mikrofon"
_PKEY_ADAPTER = "{b3f8fa53-0004-438e-9003-51a46e139bfc},6"   # z. B. "RODE NT-USB"
_MMDEV_CAPTURE = r"SOFTWARE\Microsoft\Windows\CurrentVersion\MMDevices\Audio\Capture"


def _com_worker(q):
    import gc
    try:
        import comtypes
        comtypes.CoInitializeEx(comtypes.COINIT_MULTITHREADED)
    except Exception:
        pass
    while True:
        fn, box, ev = q.get()
        try:
            box["res"] = fn()
        except Exception as exc:
            box["err"] = exc
        finally:
            fn = None
            gc.collect(1)              # COM-Reste hier im COM-Thread freigeben
            ev.set()


def _run_in_com(fn, timeout=5.0):
    import queue
    import threading
    if _COM["thread"] is None or not _COM["thread"].is_alive():
        _COM["q"] = queue.Queue()
        _COM["thread"] = threading.Thread(target=_com_worker, args=(_COM["q"],),
                                          name="mic-com", daemon=True)
        _COM["thread"].start()
    box, ev = {}, threading.Event()
    _COM["q"].put((fn, box, ev))
    if not ev.wait(timeout):
        _COM["thread"] = None          # hängt: beim nächsten Mal neuer Thread
        raise TimeoutError("Mikrofon-Abfrage antwortet nicht")
    if "err" in box:
        raise box["err"]
    return box["res"]


def _device_name(dev_id: str) -> str:
    """Name aus der Registry statt über COM-Property-Store (weniger COM-Objekte)."""
    if winreg is None or "{" not in dev_id:
        return "Mikrofon"
    guid = dev_id[dev_id.rfind("{"):]
    try:
        with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, _MMDEV_CAPTURE + "\\" + guid + "\\Properties") as k:
            def val(name):
                try:
                    return str(winreg.QueryValueEx(k, name)[0] or "").strip()
                except OSError:
                    return ""
            name, adapter = val(_PKEY_NAME) or "Mikrofon", val(_PKEY_ADAPTER)
    except OSError:
        return "Mikrofon"
    return f"{name} ({adapter})" if adapter else name


def _enum_capture_devices() -> list[dict]:
    import comtypes
    from ctypes import cast, POINTER
    from pycaw.pycaw import IAudioEndpointVolume, IMMDeviceEnumerator
    try:
        from pycaw.constants import CLSID_MMDeviceEnumerator
    except ImportError:
        from pycaw.pycaw import CLSID_MMDeviceEnumerator
    E_CAPTURE, STATE_ACTIVE = 1, 1
    result = []
    enum = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator,
                                     comtypes.CLSCTX_INPROC_SERVER)
    coll = enum.EnumAudioEndpoints(E_CAPTURE, STATE_ACTIVE)
    for i in range(coll.GetCount()):
        dev = coll.Item(i)
        dev_id = dev.GetId()
        muted, level = False, 1.0
        iface = vol = None
        try:
            iface = dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
            vol = cast(iface, POINTER(IAudioEndpointVolume))
            muted = bool(vol.GetMute())
            level = float(vol.GetMasterVolumeLevelScalar())
        except Exception:
            pass
        del vol, iface, dev
        result.append({"id": dev_id, "name": _device_name(dev_id), "muted": muted, "level": level})
    del coll, enum
    return result


def list_capture_devices() -> list[dict]:
    """Alle aktiven (eingesteckten) Aufnahmegeräte mit Stumm-Status und Pegel."""
    return _run_in_com(_enum_capture_devices)


def _set_mute_devices(muted: bool, cfg: dict) -> int:
    import comtypes
    from ctypes import cast, POINTER
    from pycaw.pycaw import IAudioEndpointVolume, IMMDeviceEnumerator
    try:
        from pycaw.constants import CLSID_MMDeviceEnumerator
    except ImportError:
        from pycaw.pycaw import CLSID_MMDeviceEnumerator
    E_CAPTURE, STATE_ACTIVE = 1, 1
    matcher = MicWatcher(device_func=lambda: [], usage_func=lambda _i=None: [])
    done = 0
    enum = comtypes.CoCreateInstance(CLSID_MMDeviceEnumerator, IMMDeviceEnumerator,
                                     comtypes.CLSCTX_INPROC_SERVER)
    coll = enum.EnumAudioEndpoints(E_CAPTURE, STATE_ACTIVE)
    for i in range(coll.GetCount()):
        dev = coll.Item(i)
        dev_id = dev.GetId()
        iface = vol = None
        try:
            if matcher._match({"name": _device_name(dev_id)}, cfg):
                iface = dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
                vol = cast(iface, POINTER(IAudioEndpointVolume))
                vol.SetMute(1 if muted else 0, None)
                done += 1
        except Exception:
            pass
        del vol, iface, dev
    del coll, enum
    return done


def set_mute(muted: bool, config: dict | None = None) -> int:
    """Alle passenden Mikros stumm/an schalten (z. B. Klick im Desktop-Widget).
    Laeuft im COM-Thread. -> Anzahl geschalteter Geraete."""
    cfg = get_cfg(config)
    return _run_in_com(lambda: _set_mute_devices(bool(muted), cfg))


def _master_volume(delta=None):
    from ctypes import cast, POINTER
    import comtypes
    from pycaw.pycaw import AudioUtilities, IAudioEndpointVolume
    dev = AudioUtilities.GetSpeakers()
    vol = getattr(dev, "EndpointVolume", None)
    iface = None
    if vol is None:
        iface = dev.Activate(IAudioEndpointVolume._iid_, comtypes.CLSCTX_ALL, None)
        vol = cast(iface, POINTER(IAudioEndpointVolume))
    v = float(vol.GetMasterVolumeLevelScalar())
    if delta:
        v = max(0.0, min(1.0, v + delta))
        vol.SetMasterVolumeLevelScalar(v, None)
        if v > 0 and vol.GetMute():
            vol.SetMute(0, None)
    del vol, iface, dev
    return v


def master_volume(delta=None) -> float:
    """Windows-Gesamtlautstaerke 0..1 lesen bzw. um delta aendern (Mausrad im Desktop-Widget). COM-Thread."""
    return _run_in_com(lambda: _master_volume(delta))


def _short_dev(name: str) -> str:
    """'Mikrofon (RODE NT-USB)' -> 'RODE NT-USB'."""
    if "(" in name and name.endswith(")"):
        return name[name.index("(") + 1:-1]
    return name


class MicWatcher:
    """Fragt höchstens alle poll_seconds ab und liefert einen Zustand für
    apply_overlay(). Neu eingesteckte Mikros lösen einen kurzen Hinweis aus.
    device_func/usage_func lassen sich für Tests ersetzen."""

    def __init__(self, muted_func=None, device_func=None, usage_func=None):
        self.muted_func = muted_func
        self.device_func = device_func or list_capture_devices
        self.usage_func = usage_func or mic_apps_in_use
        self._known = None              # IDs beim letzten Durchlauf
        self._last_poll = 0.0
        self._last_seen = 0.0
        self._notice_until = 0.0
        self._notice = None
        self.state = self._empty()
        self.last_error = ""

    @staticmethod
    def _empty():
        return {"active": False, "apps": [], "muted": False,
                "reason": "", "notice": None}

    def _match(self, dev, cfg) -> bool:
        n = dev["name"].lower()
        want = cfg.get("devices") or []
        if want:                       # ausdrücklich gewählt -> zählt immer
            return any(s.lower() in n for s in want)
        if any(s.lower() in n for s in cfg.get("ignore_devices") or []):
            return False
        if cfg.get("ignore_virtual", True) and is_virtual_device(dev["name"]):
            return False
        return True

    def poll(self, config: dict | None, force: bool = False) -> dict:
        cfg = get_cfg(config)
        now = time.time()
        if not cfg["enabled"]:
            self.state = self._empty()
            return self.state
        if not force and now - self._last_poll < float(cfg["poll_seconds"]):
            # Hinweis ablaufen lassen, auch ohne neue Abfrage
            if self.state["notice"] and now >= self._notice_until:
                self.state = dict(self.state, notice=None)
            return self.state
        self._last_poll = now
        trig = cfg.get("trigger", "device")
        st = self._empty()

        # --- Auslöser 1: angeschlossenes Mikro offen?
        if trig in ("device", "both"):
            try:
                devs = [d for d in self.device_func() if self._match(d, cfg)]
                self.last_error = ""
            except Exception as exc:          # pycaw fehlt o. Ä.
                devs, self.last_error = [], str(exc)
            ids = {d["id"] for d in devs}
            first = self._known is None
            new = [d for d in devs if (first and cfg["notice_on_start"])
                   or (not first and d["id"] not in self._known)]
            self._known = ids
            minl = float(cfg.get("min_level", 0.0))
            for d in devs:
                d["open"] = not d["muted"] and d["level"] > minl
            if new:
                d = new[-1]
                self._notice = {"open": d["open"], "device": _short_dev(d["name"])}
                self._notice_until = now + float(cfg["notice_seconds"])
            open_devs = [_short_dev(d["name"]) for d in devs if d["open"]]
            muted_devs = [_short_dev(d["name"]) for d in devs if not d["open"]]
            if open_devs:
                st.update(active=True, apps=open_devs, muted=False, reason="device")
            elif muted_devs and cfg.get("banner_when_muted", True):
                st.update(active=True, apps=muted_devs, muted=True, reason="device")

        # --- Auslöser 2: benutzt eine App das Mikro?
        if trig in ("usage", "both") and not st["active"]:
            try:
                apps = self.usage_func(cfg.get("ignore_apps"))
            except Exception:
                apps = []
            if apps:
                muted = False
                try:
                    devs_u = [d for d in self.device_func() if self._match(d, cfg)]
                    muted = bool(devs_u) and all(d["muted"] for d in devs_u)
                except Exception:
                    if self.muted_func:
                        try:
                            muted = bool(self.muted_func())
                        except Exception:
                            pass
                st.update(active=True, apps=apps, muted=muted, reason="usage")

        # Ausschaltverzögerung gegen Flackern
        if st["active"]:
            self._last_seen = now
        elif self.state["active"] and now - self._last_seen < float(cfg["off_delay_seconds"]):
            st = dict(self.state)

        st["notice"] = self._notice if now < self._notice_until else None
        self.state = st
        return st

    def key(self) -> tuple:
        """Kurzer Schlüssel für 'hat sich etwas geändert?'"""
        s, n = self.state, self.state.get("notice")
        return (s["active"], s["muted"], tuple(s["apps"]),
                (n["open"], n["device"]) if n else None)


# ---------------------------------------------------------------- Zeichnen

def _font(size: int, bold: bool = True):
    names = (["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"])
    for n in names:
        for path in (n, os.path.join(os.environ.get("WINDIR", r"C:\Windows"), "Fonts", n),
                     os.path.join("/usr/share/fonts/truetype/dejavu", n)):
            try:
                return ImageFont.truetype(path, size)
            except OSError:
                continue
    return ImageFont.load_default()


def _rgb(hexcol: str):
    h = hexcol.lstrip("#")
    return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))


def _draw_mic(d: ImageDraw.ImageDraw, cx: int, cy: int, h: int, col, muted: bool):
    """Kleines Mikrofon-Symbol, Höhe h, Mittelpunkt cx/cy."""
    w = max(6, h // 2)
    top = cy - h // 2
    d.rounded_rectangle([cx - w // 2, top, cx + w // 2, top + int(h * 0.62)],
                        radius=w // 2, fill=col)
    lw = max(2, h // 10)
    d.arc([cx - w, top + int(h * 0.25), cx + w, top + int(h * 0.8)],
          start=0, end=180, fill=col, width=lw)
    d.line([cx, top + int(h * 0.8), cx, top + h], fill=col, width=lw)
    d.line([cx - w // 2, top + h, cx + w // 2, top + h], fill=col, width=lw)
    if muted:
        d.line([cx - w, top, cx + w, top + h], fill=col, width=lw + 1)


def _fit(d, text, font_size, max_w, bold=True):
    size = font_size
    while size > 9:
        f = _font(size, bold)
        if d.textlength(text, font=f) <= max_w:
            return text, f
        size -= 1
    f = _font(size, bold)
    while text and d.textlength(text + "…", font=f) > max_w:
        text = text[:-1]
    return text + "…", f


def _badge(img: Image.Image, state: dict, cfg: dict, where: str = "center") -> Image.Image:
    """Kompaktes Abzeichen statt Banner: an = Kreis mit Rand, stumm = gefuellter roter Kreis (seit 24.11. auch rechts
    keine breite Pille mehr - zu viel Platz auf 240x240).
    where='center': oben mittig zwischen Uhrzeit und Seitentitel (normale Seiten),
    where='right': oben rechts (Now Gaming, dort liegt das Cover),
    where='bottom_right': unten rechts (Seiten ohne Platz in der Kopfzeile, z. B. Wochenbilanz),
    where='below_band': rechts unter dem farbigen Band (Unwetterwarnung)."""
    out = img.convert("RGB").copy()
    d = ImageDraw.Draw(out, "RGBA")
    W = out.size[0]
    muted = bool(state.get("muted"))
    if state.get("reason") == "device":
        col = _rgb(cfg["off_color"] if muted else cfg["on_color"])
    else:
        col = _rgb(cfg["muted_color"] if muted else cfg["color"])
    H = out.size[1]
    r = 12
    cx, cy = {"right": (W - 7 - r, 7 + r), "bottom_right": (W - 4 - r, H - 4 - r),
              "below_band": (W - 7 - r, 104)}.get(where, (W // 2, 7 + r))
    if muted:                           # gefuellter roter Kreis
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col + (255,))
        _draw_mic(d, cx, cy, 14, (255, 255, 255), True)
    else:
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=(0, 0, 0, 175), outline=col + (255,), width=2)
        _draw_mic(d, cx, cy, 14, col, False)
    return out


def apply_overlay(img: Image.Image, state: dict, config: dict | None = None,
                  compact: bool = False, where: str | None = None) -> Image.Image:
    """Gibt eine Kopie von img mit Overlay zurück (oder img unverändert).
    compact=True (Gaming-Seiten): kleines Abzeichen oben rechts statt Banner/Rahmen."""
    cfg = get_cfg(config)
    if not cfg["enabled"]:
        return img
    W, H = img.size
    notice = state.get("notice")
    if notice:                                    # gerade eingesteckt
        if notice["open"]:
            return _full_page(W, H, _rgb(cfg["on_color"]), cfg["on_text"],
                              notice["device"], False)
        return _full_page(W, H, _rgb(cfg["off_color"]), cfg["off_text"],
                          notice["device"], True)
    if not state.get("active"):
        return img
    if compact or cfg.get("style") == "badge":
        return _badge(img, state, cfg, where or ("right" if compact else "center"))
    out = img.convert("RGB").copy()
    muted = state.get("muted")
    if state.get("reason") == "device":
        col = _rgb(cfg["off_color"] if muted else cfg["on_color"])
        label = cfg["off_text"] if muted else cfg["on_text"]
    else:
        col = _rgb(cfg["muted_color"] if muted else cfg["color"])
        label = cfg["muted_text"] if muted else cfg["text"]
    apps = state.get("apps") or []
    app_txt = ", ".join(apps) if cfg["show_app_name"] else ""
    style = cfg["style"]

    if style == "full":
        return _full_page(W, H, col, label, app_txt, muted)

    d = ImageDraw.Draw(out, "RGBA")

    if style == "frame":
        b = 6
        d.rectangle([0, 0, W - 1, H - 1], outline=col, width=b)
        # kleines Abzeichen oben mittig
        f = _font(15)
        tw = d.textlength(label, font=f)
        bw, bh = int(tw + 34), 24
        x0 = (W - bw) // 2
        d.rounded_rectangle([x0, 0, x0 + bw, bh], radius=8, fill=col)
        _draw_mic(d, x0 + 13, bh // 2, 14, (255, 255, 255), muted)
        d.text((x0 + 24, bh // 2), label, font=f, fill=(255, 255, 255), anchor="lm")
        return out

    # style == "banner"
    bh = 40 if app_txt else 30
    y0 = 0 if cfg["position"] != "bottom" else H - bh
    d.rectangle([0, y0, W, y0 + bh], fill=col + (255,))
    _draw_mic(d, 20, y0 + bh // 2, 22, (255, 255, 255), muted)
    text_x = 38
    if app_txt:
        t1, f1 = _fit(d, label, 18, W - text_x - 8)
        t2, f2 = _fit(d, app_txt, 13, W - text_x - 8, bold=False)
        d.text((text_x, y0 + 5), t1, font=f1, fill=(255, 255, 255))
        d.text((text_x, y0 + 24), t2, font=f2, fill=(255, 235, 235))
    else:
        t1, f1 = _fit(d, label, 18, W - text_x - 8)
        d.text((text_x, y0 + bh // 2), t1, font=f1, fill=(255, 255, 255), anchor="lm")
    return out


def _full_page(W, H, col, label, app_txt, muted):
    img = Image.new("RGB", (W, H), (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle([8, 8, W - 9, H - 9], radius=18, outline=col, width=5)
    _draw_mic(d, W // 2, 86, 74, col, muted)
    t, f = _fit(d, label, 38, W - 30)
    d.text((W // 2, 158), t, font=f, fill=col, anchor="mm")
    if app_txt:
        t2, f2 = _fit(d, app_txt, 18, W - 40, bold=False)
        d.text((W // 2, 194), t2, font=f2, fill=(220, 220, 220), anchor="mm")
    return img


if __name__ == "__main__":
    # Schnelltest unter Windows: zeigt, welche Apps gerade das Mikro benutzen.
    print("Mikro in Benutzung durch:", mic_apps_in_use() or "niemand")
    try:
        for d in list_capture_devices():
            tag = "  (virtuell, wird ignoriert)" if is_virtual_device(d["name"]) else ""
            print(f"  {d['name']}: {'STUMM' if d['muted'] else 'OFFEN'}, Pegel {d['level']:.0%}{tag}")
    except Exception as exc:
        print("Geräteabfrage fehlgeschlagen:", exc)
    try:
        input("\nEnter zum Beenden ...")
    except EOFError:
        pass
