# -*- coding: utf-8 -*-
"""
notify_overlay.py - Benachrichtigungen (Instagram, WhatsApp ...) auf der SmartClock.

Quelle ist das Windows-Benachrichtigungscenter. iPhone-Meldungen kommen ueber
Smartphone-Link (Phone Link) dorthin. Kein Instagram-Login, kein Token.

Zwei Lese-Wege (Config notify.backend):
  "db"        - liest wpndatabase.db (SQLite) nur lesend aus einer Kopie.
                Braucht keine Berechtigung, ist aber undokumentiert.
  "listener"  - offizielle WinRT-API UserNotificationListener (winsdk).
                Wird bei normalen Python-Skripten oft verweigert.
  "auto"      - erst listener, bei Fehler/Verweigerung db (Standard).

Schnelltest: Doppelklick auf diese Datei -> diag_benachrichtigungen.txt

Einbau ins Hauptskript (analog mic_overlay):
  import notify_overlay
  notify_overlay.tick(cfg_notify)            -> True, wenn sich etwas geaendert hat
  img = notify_overlay.draw_overlay(img, cfg_notify)   (nach apply_theme)
  notify_overlay.signature()                 -> in den Upload-Hash aufnehmen
"""

import os
import sys
import time
import json
import shutil
import sqlite3
import tempfile
import threading
import xml.etree.ElementTree as ET

try:
    from PIL import Image, ImageDraw, ImageFont
except ImportError:  # nur fuer reinen Diagnose-Lauf ohne Pillow
    Image = ImageDraw = ImageFont = None


# ---------------------------------------------------------------------------
# Standard-Config (wird mit notify.* aus geekmagic_app_config.json gemischt)
# ---------------------------------------------------------------------------
DEFAULT_NOTIFY = {
    "enabled": True,
    "backend": "auto",            # auto | db | listener
    "poll_seconds": 5,
    "privacy": "count",           # count | sender | full
    "show_notice": True,          # Vollbild-Hinweis bei neuer Meldung
    "notice_seconds": 6,
    "page": False,                # eigene Seite "Nachrichten" in der Rotation
    "page_seconds": 10,
    "banner": True,               # zusaetzlich Anzeige ueber jeder Seite
    "banner_style": "numbers",    # numbers = nur farbige Zahlen in der Datumszeile | circles | frame | badges | bar
    "number_size": 22,
    "frame_width": 6,
    "badge_x": 80,                # linke Kante der Plaketten (Datumszeile, frei auf allen Seiten)
    "badge_y": 31,
    "badge_height": 17,
    "banner_position": "bottom",  # nur bar: top | bottom
    "banner_height": 30,
    "banner_opacity": 0.55,       # nur bar: 0 = durchsichtig, 1 = deckend
    "max_age_hours": 12,          # aeltere Meldungen zaehlen nicht mehr
    "text_color": "#FFFFFF",
    "apps": [
        {"name": "Instagram", "label": "INSTAGRAM", "short": "IG",
         "match": ["instagram"], "color": "#DD2A7B", "enabled": True},
        {"name": "WhatsApp", "label": "WHATSAPP", "short": "WA",
         "match": ["whatsapp", "wa business"], "color": "#25D366", "enabled": True},
    ],
}

IMG_SIZE = (240, 240)
FILETIME_EPOCH_DIFF = 116444736000000000  # 1601 -> 1970 in 100-ns-Schritten


def merged_config(cfg):
    out = json.loads(json.dumps(DEFAULT_NOTIFY))
    if isinstance(cfg, dict):
        for k, v in cfg.items():
            out[k] = v
    return out


def _data_dir():
    """Datenordner ueber sc_paths (EXE-tauglich), sonst Ordner dieser Datei."""
    try:
        import sc_paths  # noqa
        for name in ("data_dir", "get_data_dir", "DATA_DIR", "BASE_DIR"):
            v = getattr(sc_paths, name, None)
            if callable(v):
                return v()
            if isinstance(v, str):
                return v
    except Exception:
        pass
    return os.path.dirname(os.path.abspath(__file__))


def _log(msg):
    print(time.strftime("%H:%M:%S"), "[notify]", msg, flush=True)


# ---------------------------------------------------------------------------
# Backend 1: wpndatabase.db
# ---------------------------------------------------------------------------
def _db_path():
    base = os.environ.get("LOCALAPPDATA", "")
    return os.path.join(base, "Microsoft", "Windows", "Notifications", "wpndatabase.db")


def _texts_from_payload(payload):
    """Alle <text>-Elemente eines Toast-XML als Liste."""
    if payload is None:
        return []
    if isinstance(payload, (bytes, bytearray, memoryview)):
        payload = bytes(payload).decode("utf-8", "replace")
    payload = payload.strip().strip("\x00")
    try:
        root = ET.fromstring(payload)
    except ET.ParseError:
        return []
    texts = []
    for el in root.iter():
        tag = el.tag.split("}")[-1].lower()
        if tag == "text" and el.text and el.text.strip():
            texts.append(el.text.strip())
    return texts


def read_db(db_file=None):
    """Liest alle Toasts aus einer Kopie der Datenbank (Original bleibt unberuehrt)."""
    src = db_file or _db_path()
    if not os.path.exists(src):
        raise FileNotFoundError(src)
    tmp = tempfile.mkdtemp(prefix="sc_notify_")
    try:
        dst = os.path.join(tmp, "wpn.db")
        shutil.copy2(src, dst)
        for ext in ("-wal", "-shm"):  # offene Schreibvorgaenge mitnehmen
            if os.path.exists(src + ext):
                shutil.copy2(src + ext, dst + ext)
        con = sqlite3.connect(dst)
        try:
            rows = con.execute(
                "SELECT n.Id, n.ArrivalTime, n.Payload, h.PrimaryId "
                "FROM Notification n LEFT JOIN NotificationHandler h "
                "ON n.HandlerId = h.RecordId "
                "WHERE n.Type = 'toast'"
            ).fetchall()
        finally:
            con.close()
    finally:
        shutil.rmtree(tmp, ignore_errors=True)

    out = []
    for nid, arrival, payload, handler in rows:
        try:
            ts = (int(arrival) - FILETIME_EPOCH_DIFF) / 1e7
        except Exception:
            ts = 0
        out.append({
            "id": "db:%s" % nid,
            "ts": ts,
            "app_id": handler or "",
            "texts": _texts_from_payload(payload),
        })
    return out


# ---------------------------------------------------------------------------
# Backend 2: UserNotificationListener (winsdk)
# ---------------------------------------------------------------------------
_LISTENER_STATE = {"denied": False, "error": ""}


def read_listener(timeout=4.0):
    if _LISTENER_STATE["denied"]:
        raise PermissionError(_LISTENER_STATE["error"] or "Zugriff verweigert")
    result = {}

    def worker():
        try:
            import asyncio
            from winsdk.windows.ui.notifications.management import (
                UserNotificationListener, UserNotificationListenerAccessStatus)
            from winsdk.windows.ui.notifications import NotificationKinds

            async def run():
                lst = UserNotificationListener.current
                status = lst.get_access_status()
                if status != UserNotificationListenerAccessStatus.ALLOWED:
                    status = await lst.request_access_async()
                if status != UserNotificationListenerAccessStatus.ALLOWED:
                    raise PermissionError("Status %s" % status)
                items = await lst.get_notifications_async(NotificationKinds.TOAST)
                out = []
                for n in items:
                    texts = []
                    try:
                        binding = n.notification.visual.get_binding("ToastGeneric")
                        if binding:
                            for t in binding.get_text_elements():
                                if t.text:
                                    texts.append(t.text.strip())
                    except Exception:
                        pass
                    app_name = ""
                    try:
                        app_name = n.app_info.display_info.display_name
                    except Exception:
                        pass
                    try:
                        ts = n.creation_time.timestamp()
                    except Exception:
                        ts = time.time()
                    out.append({"id": "ln:%s" % n.id, "ts": ts,
                                "app_id": app_name, "texts": texts})
                return out

            result["data"] = asyncio.run(run())
        except Exception as e:  # noqa
            result["error"] = e

    th = threading.Thread(target=worker, name="notify-listener", daemon=True)
    th.start()
    th.join(timeout)
    if th.is_alive():
        raise TimeoutError("listener timeout")
    if "error" in result:
        e = result["error"]
        if isinstance(e, PermissionError) or "denied" in str(e).lower() \
                or "zugriff" in str(e).lower() or "0x80070005" in str(e):
            _LISTENER_STATE["denied"] = True
            _LISTENER_STATE["error"] = str(e)
        raise e
    return result.get("data", [])


# ---------------------------------------------------------------------------
# Auswertung
# ---------------------------------------------------------------------------
def _match_app(item, apps):
    hay = " ".join([item.get("app_id", "")] + item.get("texts", [])).lower()
    for app in apps:
        if not app.get("enabled", True):
            continue
        for kw in app.get("match", []):
            if kw and kw.lower() in hay:
                return app
    return None


def _sender(item, app):
    """Erste Textzeile, die nicht nur der App-Name ist."""
    skip = {app.get("name", "").lower(), app.get("label", "").lower(), "phone link",
            "smartphone-link", "iphone"}
    for t in item.get("texts", []):
        if t.lower() not in skip:
            return t.split(":")[0][:40]
    return ""


def collect(cfg):
    """-> (liste passender Meldungen, backend-name). Wirft nur bei Totalausfall."""
    cfg = merged_config(cfg)
    backend = cfg.get("backend", "auto")
    items, used, errors = None, "", []
    order = {"db": ["db"], "listener": ["listener"]}.get(backend, ["listener", "db"])
    for b in order:
        try:
            items = read_listener() if b == "listener" else read_db()
            used = b
            break
        except Exception as e:
            errors.append("%s: %s" % (b, e))
    if items is None:
        raise RuntimeError("; ".join(errors))

    min_ts = time.time() - float(cfg.get("max_age_hours", 12)) * 3600
    out = []
    for it in items:
        if it["ts"] and it["ts"] < min_ts:
            continue
        app = _match_app(it, cfg.get("apps", []))
        if not app:
            continue
        it = dict(it)
        it["app"] = app
        it["sender"] = _sender(it, app)
        out.append(it)
    out.sort(key=lambda x: x["ts"])
    return out, used


# ---------------------------------------------------------------------------
# Zustand
# ---------------------------------------------------------------------------
_STATE = {
    "items": [],        # aktuell ungelesene, passende Meldungen
    "seen": set(),      # schon einmal gemeldete IDs (fuer Vollbild-Hinweis)
    "notice_until": 0,
    "notice_item": None,
    "last_poll": 0,
    "backend": "",
    "error": "",
    "loaded": False,
}
_LOCK = threading.Lock()


def _state_file():
    return os.path.join(_data_dir(), "notify_state.json")


def _load_seen():
    try:
        with open(_state_file(), "r", encoding="utf-8") as f:
            _STATE["seen"] = set(json.load(f).get("seen", []))
    except Exception:
        _STATE["seen"] = set()
    _STATE["loaded"] = True


def _save_seen():
    try:
        seen = list(_STATE["seen"])[-500:]
        with open(_state_file(), "w", encoding="utf-8") as f:
            json.dump({"seen": seen}, f)
    except Exception:
        pass


def _drop_dismissed(items):
    """Meldungen ausblenden, die im Desktop-Widget per Klick als gelesen markiert wurden
    (cache/notify_dismiss.json: {app-name: zeitpunkt})."""
    try:
        with open(os.path.join(_data_dir(), "cache", "notify_dismiss.json"), "r", encoding="utf-8") as f:
            dis = json.load(f) or {}
    except Exception:
        return items
    return [i for i in items
            if not (i.get("ts") and i["ts"] <= float(dis.get(i["app"]["name"], 0) or 0))]


def tick(cfg, force=False):
    """Regelmaessig aufrufen. True, wenn die Uhr neu gezeichnet werden sollte."""
    cfg = merged_config(cfg)
    if not cfg.get("enabled"):
        if _STATE["items"] or _STATE["notice_until"]:
            _STATE["items"], _STATE["notice_until"] = [], 0
            return True
        return False

    now = time.time()
    changed = False
    with _LOCK:
        if not _STATE["loaded"]:
            _load_seen()
            first_run = True
        else:
            first_run = False

        # Ende des Vollbild-Hinweises
        if _STATE["notice_until"] and now >= _STATE["notice_until"]:
            _STATE["notice_until"], _STATE["notice_item"] = 0, None
            changed = True

        if not force and now - _STATE["last_poll"] < float(cfg.get("poll_seconds", 5)):
            return changed
        _STATE["last_poll"] = now

        try:
            items, used = collect(cfg)
            items = _drop_dismissed(items)
            if used != _STATE["backend"]:
                _log("Quelle: %s" % used)
            _STATE["backend"], _STATE["error"] = used, ""
        except Exception as e:
            if str(e) != _STATE["error"]:
                _log("Fehler: %s" % e)
            _STATE["error"] = str(e)
            return changed

        old_ids = [i["id"] for i in _STATE["items"]]
        new_ids = [i["id"] for i in items]
        if old_ids != new_ids:
            changed = True
        _STATE["items"] = items

        fresh = [i for i in items if i["id"] not in _STATE["seen"]]
        if fresh:
            for i in fresh:
                _STATE["seen"].add(i["id"])
            _save_seen()
            # beim allerersten Lauf alte Meldungen nicht als "neu" aufpoppen lassen
            if cfg.get("show_notice") and not first_run:
                _STATE["notice_item"] = fresh[-1]
                _STATE["notice_until"] = now + float(cfg.get("notice_seconds", 6))
                changed = True
            _log("neu: %s" % ", ".join(i["app"]["name"] for i in fresh))
    return changed


def notice_active():
    return bool(_STATE["notice_until"]) and time.time() < _STATE["notice_until"]


def unread_counts():
    counts = {}
    for i in _STATE["items"]:
        name = i["app"]["name"]
        counts[name] = counts.get(name, 0) + 1
    return counts


def signature():
    """Fuer den Upload-Hash: aendert sich, sobald sich das Bild aendern muss."""
    return "%s|%s" % (",".join(i["id"] for i in _STATE["items"]),
                      _STATE["notice_item"]["id"] if notice_active() and _STATE["notice_item"] else "")


def status():
    return {"backend": _STATE["backend"], "error": _STATE["error"],
            "unread": unread_counts(), "notice": notice_active()}


# ---------------------------------------------------------------------------
# Zeichnen
# ---------------------------------------------------------------------------
def _font(size, bold=True):
    names = (["segoeuib.ttf", "arialbd.ttf", "DejaVuSans-Bold.ttf"] if bold
             else ["segoeui.ttf", "arial.ttf", "DejaVuSans.ttf"])
    for n in names:
        for p in (n, os.path.join("C:\\Windows\\Fonts", n),
                  os.path.join("/usr/share/fonts/truetype/dejavu", n)):
            try:
                return ImageFont.truetype(p, size)
            except Exception:
                continue
    return ImageFont.load_default()


def _rgb(hex_color, fallback=(255, 255, 255)):
    try:
        h = hex_color.lstrip("#")
        return tuple(int(h[i:i + 2], 16) for i in (0, 2, 4))
    except Exception:
        return fallback


def _fit(draw, text, font, max_w):
    if draw.textlength(text, font=font) <= max_w:
        return text
    while text and draw.textlength(text + "…", font=font) > max_w:
        text = text[:-1]
    return text + "…"


def _wrap(draw, text, font, max_w, max_lines):
    words, lines, cur = text.split(), [], ""
    for w in words:
        test = (cur + " " + w).strip()
        if draw.textlength(test, font=font) <= max_w:
            cur = test
        else:
            if cur:
                lines.append(cur)
            cur = w
        if len(lines) == max_lines:
            break
    if cur and len(lines) < max_lines:
        lines.append(cur)
    if len(lines) == max_lines and " ".join(lines) != text:
        lines[-1] = _fit(draw, lines[-1] + " …", font, max_w)
    return lines


def _draw_badge(draw, x, y, r, color):
    """Kleines Sprechblasen-Symbol als App-unabhaengiges Icon."""
    draw.rounded_rectangle([x - r, y - r * 0.8, x + r, y + r * 0.7], radius=r * 0.45,
                           outline=color, width=3)
    draw.polygon([(x - r * 0.35, y + r * 0.65), (x - r * 0.75, y + r * 1.15),
                  (x + r * 0.05, y + r * 0.65)], fill=color)
    for dx in (-0.45, 0, 0.45):
        cx = x + dx * r
        draw.ellipse([cx - 3, y - 3, cx + 3, y + 3], fill=color)


def render_notice(item, cfg):
    """Vollbild-Hinweis fuer eine neue Meldung (240x240)."""
    cfg = merged_config(cfg)
    app = item["app"]
    col = _rgb(app.get("color"), (221, 42, 123))
    txt_col = _rgb(cfg.get("text_color"))
    img = Image.new("RGB", IMG_SIZE, (0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rectangle([0, 0, 239, 239], outline=col, width=4)
    _draw_badge(d, 120, 62, 30, col)

    f_head = _font(24)
    head = app.get("label", app.get("name", "")).upper()
    d.text((120, 118), head, font=f_head, fill=col, anchor="mm")

    privacy = cfg.get("privacy", "count")
    f_main, f_small = _font(19), _font(16, bold=False)
    n = unread_counts().get(app["name"], 1)
    if privacy == "count" or not item.get("sender"):
        line = "Neue Nachricht" if n <= 1 else "%d neue Meldungen" % n
        d.text((120, 158), line, font=f_main, fill=txt_col, anchor="mm")
    else:
        d.text((120, 152), _fit(d, item["sender"], f_main, 210),
               font=f_main, fill=txt_col, anchor="mm")
        if privacy == "full":
            body = [t for t in item.get("texts", []) if t != item["sender"]
                    and t.lower() != app.get("name", "").lower()]
            if body:
                for k, ln in enumerate(_wrap(d, body[-1], f_small, 210, 2)):
                    d.text((120, 182 + k * 20), ln, font=f_small,
                           fill=(200, 200, 200), anchor="mm")
    ts = time.strftime("%H:%M", time.localtime(item.get("ts") or time.time()))
    d.text((120, 222), ts, font=_font(14, bold=False), fill=(140, 140, 140), anchor="mm")
    return img


def _active_apps(cfg, counts):
    return [a for a in cfg.get("apps", []) if a["name"] in counts]


def draw_badges(img, cfg):
    """Kleine Plaketten 'IG 2' / 'WA 1' in der Datumszeile - verdeckt keine Inhalte."""
    counts = unread_counts()
    apps = _active_apps(cfg, counts)
    if not apps:
        return img
    img = img.convert("RGB").copy()
    d = ImageDraw.Draw(img)
    h = int(cfg.get("badge_height", 17))
    x = int(cfg.get("badge_x", 80))
    y = int(cfg.get("badge_y", 31))
    max_x = 166  # dahinter beginnt rechts "Stand ..." bzw. der Seitenzusatz
    f = _font(h - 5)

    def label(app, compact):
        n = counts[app["name"]]
        num = "9+" if n > 9 else str(n)
        return num if compact else "%s %s" % (app.get("short") or app["name"][:2].upper(), num)

    def widths(compact):
        return [max(h, int(d.textlength(label(a, compact), font=f)) + 8) for a in apps]

    compact = len(apps) > 2 or x + sum(widths(False)) + 3 * (len(apps) - 1) > max_x
    for app, w in zip(apps, widths(compact)):
        if x + w > max_x:
            break
        d.rounded_rectangle([x, y, x + w, y + h], radius=h // 2, fill=_rgb(app.get("color")))
        d.text((x + w / 2, y + h / 2 + 1), label(app, compact), font=f, fill=(255, 255, 255), anchor="mm")
        x += w + 3
    return img


def draw_bar(img, cfg):
    """Balken mit Zaehlern, halbtransparent ueber die Seite gelegt."""
    counts = unread_counts()
    apps = _active_apps(cfg, counts)
    if not apps:
        return img
    base = img.convert("RGBA")
    layer = Image.new("RGBA", base.size, (0, 0, 0, 0))
    d = ImageDraw.Draw(layer)
    h = int(cfg.get("banner_height", 30))
    y0 = 0 if cfg.get("banner_position") == "top" else IMG_SIZE[1] - h
    alpha = int(255 * max(0.0, min(1.0, float(cfg.get("banner_opacity", 0.55)))))
    d.rectangle([0, y0, IMG_SIZE[0], y0 + h], fill=(0, 0, 0, alpha))
    seg_w = IMG_SIZE[0] / len(apps)
    f = _font(16)
    for k, app in enumerate(apps):
        col = _rgb(app.get("color"))
        x0 = int(k * seg_w)
        d.rectangle([x0, y0, int(x0 + seg_w), y0 + 2], fill=col + (255,))
        label = app.get("label", app["name"]).upper()
        if len(apps) > 1:
            label = app.get("short") or label[:5]
        text = "%s %d" % (label, counts[app["name"]])
        d.text((x0 + seg_w / 2, y0 + h / 2 + 1), _fit(d, text, f, seg_w - 8),
               font=f, fill=col + (255,), anchor="mm", stroke_width=2, stroke_fill=(0, 0, 0, 255))
    return Image.alpha_composite(base, layer).convert("RGB")


def draw_frame(img, cfg):
    """Farbiger Rand ums Display + grosse Zahlenkreise oben rechts (statt Seitenname)."""
    counts = unread_counts()
    apps = _active_apps(cfg, counts)
    if not apps:
        return img
    img = img.convert("RGB").copy()
    d = ImageDraw.Draw(img)
    with_frame = cfg.get("banner_style") == "frame"
    t = int(cfg.get("frame_width", 6)) if with_frame else 4
    W, H = IMG_SIZE
    cols = [_rgb(a.get("color")) for a in apps]
    if not with_frame:
        pass
    elif len(cols) == 1:
        d.rectangle([0, 0, W - 1, t - 1], fill=cols[0]); d.rectangle([0, H - t, W - 1, H - 1], fill=cols[0])
        d.rectangle([0, 0, t - 1, H - 1], fill=cols[0]); d.rectangle([W - t, 0, W - 1, H - 1], fill=cols[0])
    elif len(cols) == 2:
        d.rectangle([0, 0, W - 1, t - 1], fill=cols[0]); d.rectangle([0, 0, t - 1, H - 1], fill=cols[0])
        d.rectangle([0, H - t, W - 1, H - 1], fill=cols[1]); d.rectangle([W - t, 0, W - 1, H - 1], fill=cols[1])
    else:  # Umfang in gleiche Abschnitte teilen
        per = (2 * (W + H)) / len(cols)
        for k, c in enumerate(cols):
            a, b = k * per, (k + 1) * per
            for pos in range(int(a), int(b)):
                if pos < W:
                    d.line([pos, 0, pos, t - 1], fill=c)
                elif pos < W + H:
                    y = pos - W; d.line([W - t, y, W - 1, y], fill=c)
                elif pos < 2 * W + H:
                    x = W - 1 - (pos - W - H); d.line([x, H - t, x, H - 1], fill=c)
                else:
                    y = H - 1 - (pos - 2 * W - H); d.line([0, y, t - 1, y], fill=c)
    # Zahlenkreise rechts oben
    r = 19 if len(apps) <= 2 else 15
    d.rectangle([min(138, W - t - 4 - len(apps) * (2 * r + 4)), t, W - t - 1, t + 2 * r + 6], fill=(0, 0, 0))
    x = W - t - 2
    f = _font(20 if r == 19 else 16)
    for app in reversed(apps):
        n = counts[app["name"]]
        num = "9+" if n > 9 else str(n)
        d.ellipse([x - 2 * r, t + 2, x, t + 2 + 2 * r], fill=_rgb(app.get("color")))
        d.text((x - r, t + 3 + r), num, font=f, fill=(255, 255, 255), anchor="mm")
        x -= 2 * r + 4
    return img


def draw_numbers(img, cfg):
    """Nur farbige Zahlen in der freien Luecke der Datumszeile (zwischen Datum und 'Stand ...')."""
    counts = unread_counts()
    apps = _active_apps(cfg, counts)
    if not apps:
        return img
    img = img.convert("RGB").copy()
    d = ImageDraw.Draw(img)
    size = int(cfg.get("number_size", 22))
    x = int(cfg.get("badge_x", 80)) + 4
    max_x = 164
    f = _font(size)
    for app in apps:
        n = counts[app["name"]]
        num = "9+" if n > 9 else str(n)
        w = d.textlength(num, font=f)
        if x + w > max_x:
            break
        d.text((x, 40), num, font=f, fill=_rgb(app.get("color")), anchor="lm",
               stroke_width=2, stroke_fill=(0, 0, 0))
        x += w + 12
    return img


def draw_banner(img, cfg):
    cfg = merged_config(cfg)
    if not unread_counts() or not cfg.get("banner"):
        return img
    style = cfg.get("banner_style", "numbers")
    if style == "numbers":
        return draw_numbers(img, cfg)
    if style == "bar":
        return draw_bar(img, cfg)
    if style == "badges":
        return draw_badges(img, cfg)
    return draw_frame(img, cfg)


def draw_page_cards(img, cfg, top=58):
    """Inhalt der Seite 'Nachrichten': pro App eine farbige Karte mit Symbol und Anzahl."""
    cfg = merged_config(cfg)
    counts = unread_counts()
    apps = _active_apps(cfg, counts)
    d = ImageDraw.Draw(img)
    if not apps:
        d.text((120, 140), "Keine neuen Nachrichten", font=_font(17), fill=(150, 150, 150), anchor="mm")
        return img
    gap = 10
    avail = IMG_SIZE[1] - top - 12
    h = min(74, int((avail - gap * (len(apps) - 1)) / len(apps)))
    privacy = cfg.get("privacy", "count")
    y = top + max(0, (avail - (h * len(apps) + gap * (len(apps) - 1))) // 2)
    for app in apps:
        col = _rgb(app.get("color"))
        n = counts[app["name"]]
        dark = tuple(int(v * 0.22) for v in col)
        d.rounded_rectangle([12, y, 228, y + h], radius=16, fill=dark, outline=col, width=3)
        r = int(h * 0.27)
        cx, cy = 22 + r, y + h // 2
        d.ellipse([cx - r, cy - r, cx + r, cy + r], fill=col)
        _draw_badge(d, cx, cy + 1, int(r * 0.55), (255, 255, 255))
        num = "99+" if n > 99 else str(n)
        f_num = _font(min(36, int(h * 0.5)))
        num_w = d.textlength(num, font=f_num)
        d.text((216, cy + 1), num, font=f_num, fill=(255, 255, 255), anchor="rm")
        tx = cx + r + 9
        max_w = 216 - num_w - 8 - tx
        size = min(18, int(h * 0.26))
        f_name = _font(size)
        while size > 13 and d.textlength(app.get("name", ""), font=f_name) > max_w:
            size -= 1
            f_name = _font(size)
        d.text((tx, cy - h * 0.15), _fit(d, app.get("name", ""), f_name, max_w),
               font=f_name, fill=col, anchor="lm")
        sub = "neu"
        if privacy in ("sender", "full"):
            last = [i for i in _STATE["items"] if i["app"]["name"] == app["name"]]
            if last and last[-1].get("sender"):
                sub = last[-1]["sender"]
        f_sub = _font(min(13, int(h * 0.19)), bold=False)
        d.text((tx, cy + h * 0.17), _fit(d, sub, f_sub, max_w), font=f_sub,
               fill=(205, 205, 205), anchor="lm")
        y += h + gap
    return img


def draw_overlay(img, cfg):
    """Hauptfunktion fuer das Hauptskript: Vollbild-Hinweis oder Banner."""
    cfg = merged_config(cfg)
    if not cfg.get("enabled"):
        return img
    if notice_active() and _STATE["notice_item"]:
        return render_notice(_STATE["notice_item"], cfg)
    return draw_banner(img, cfg)


# ---------------------------------------------------------------------------
# Schnelltest
# ---------------------------------------------------------------------------
def _diag():
    lines = ["SmartClock - Diagnose Benachrichtigungen",
             time.strftime("%d.%m.%Y %H:%M:%S"), ""]
    for name, fn in (("listener (WinRT)", read_listener), ("db (wpndatabase)", read_db)):
        lines.append("=== %s ===" % name)
        try:
            items = fn()
            lines.append("OK, %d Toasts im Benachrichtigungscenter" % len(items))
            for it in sorted(items, key=lambda x: x["ts"])[-25:]:
                ts = time.strftime("%d.%m. %H:%M", time.localtime(it["ts"])) if it["ts"] else "?"
                app = _match_app(it, DEFAULT_NOTIFY["apps"])
                mark = ("  <- %s" % app["name"]) if app else ""
                lines.append("  %s | %s | %s%s" % (ts, it["app_id"][:45],
                                                   " / ".join(it["texts"])[:90], mark))
        except Exception as e:
            lines.append("FEHLER: %r" % e)
        lines.append("")
    lines.append("Hinweis: Instagram-Meldungen vom iPhone erscheinen nur, wenn Smartphone-Link")
    lines.append("verbunden ist und Benachrichtigungen fuer Instagram dort erlaubt sind.")
    text = "\n".join(lines)
    print(text)
    try:
        with open(os.path.join(_data_dir(), "diag_benachrichtigungen.txt"), "w",
                  encoding="utf-8") as f:
            f.write(text)
    except Exception:
        pass
    if os.name == "nt":
        input("\nEnter zum Schliessen ...")


if __name__ == "__main__":
    _diag()
