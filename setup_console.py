#!/usr/bin/env python3
"""SmartClock – Einrichtung im Terminal (Linux / Raspberry Pi ohne Bildschirm).
Fragt Sprache, Ort und Uhr ab und schreibt geekmagic_app_config.json. Alles laesst sich spaeter in der Datei aendern."""
import json
import os
import sys
import time

HERE = os.path.dirname(os.path.abspath(__file__))
CONFIG_FILE = os.path.join(HERE, "geekmagic_app_config.json")
T = {
    "de": {"title": "SmartClock einrichten", "where": "Wo bist du? (Ort eingeben, z. B. Berlin)", "none": "Nichts gefunden – nochmal.",
           "pick": "Nummer wählen", "clock": "Hast du eine GeekMagic-Uhr im selben WLAN? [J/n]", "search": "Suche die Uhr im Netz (ca. 10 s) …",
           "found": "Uhr gefunden: {}", "notfound": "Keine Uhr gefunden.", "ip": "IP-Adresse der Uhr (leer = später)",
           "deals": "Gratisspiele und Steam-Angebote zeigen? [J/n]", "saved": "Gespeichert: {}", "yes": "jn"},
    "en": {"title": "Set up SmartClock", "where": "Where are you? (enter a place, e.g. London)", "none": "Nothing found – try again.",
           "pick": "Choose a number", "clock": "Do you have a GeekMagic clock on the same Wi-Fi? [Y/n]", "search": "Searching the network (about 10 s) …",
           "found": "Clock found: {}", "notfound": "No clock found.", "ip": "Clock IP address (empty = later)",
           "deals": "Show free games and Steam deals? [Y/n]", "saved": "Saved: {}", "yes": "yn"},
}


def ask(prompt, default=""):
    try:
        v = input(prompt + (" [%s]" % default if default else "") + ": ").strip()
    except EOFError:
        v = ""
    return v or default


def yes(answer, t):
    return not answer or answer[0].lower() in (t["yes"][0], "y", "j")


def geocode(name, lang):
    import requests
    r = requests.get("https://geocoding-api.open-meteo.com/v1/search",
                     params={"name": name, "count": 6, "language": lang, "format": "json"}, timeout=10)
    return [{"label": ", ".join(p for p in (x.get("name"), x.get("admin1"), x.get("country")) if p),
             "lat": x.get("latitude"), "lon": x.get("longitude")} for x in (r.json() or {}).get("results") or []]


def main():
    lang = ask("Sprache / Language (de/en)", "de").lower()[:2]
    lang = lang if lang in T else "de"
    t = T[lang]
    print("\n== %s ==\n" % t["title"])
    place = None
    while not place:
        q = ask(t["where"])
        if not q:
            continue
        try:
            res = geocode(q, lang)
        except Exception as e:
            print("!", e)
            res = []
        if not res:
            print(t["none"])
            continue
        for i, x in enumerate(res, 1):
            print("  %d) %s" % (i, x["label"]))
        n = ask(t["pick"], "1")
        if n.isdigit() and 1 <= int(n) <= len(res):
            place = res[int(n) - 1]
    device = {"widget_only": False}
    if yes(ask(t["clock"]), t):
        print(t["search"])
        ip = None
        try:
            sys.path.insert(0, HERE)
            import smartclock_start as sc
            ip = sc.discover_clock(log=lambda m: None)
        except Exception as e:
            print("!", e)
        print(t["found"].format(ip) if ip else t["notfound"])
        ip = ip or ask(t["ip"])
        if ip:
            device["clock_ip"] = ip
    else:
        device["widget_only"] = True
        print("Hinweis / Note: ohne Uhr laeuft unter Linux nur die Datenaufbereitung (kein Desktop-Widget).")
    deals = yes(ask(t["deals"]), t)
    try:
        with open(CONFIG_FILE, "r", encoding="utf-8") as f:
            raw = json.load(f)
    except Exception:
        raw = {}
    raw.setdefault("weather", {}).update({"location_label": place["label"].split(",")[0], "latitude": round(place["lat"], 4),
                                          "longitude": round(place["lon"], 4), "auto_location": False})
    raw.setdefault("device", {}).update(device)
    raw.setdefault("deals", {}).update({"enabled": deals})
    raw.setdefault("ui", {})["language"] = lang
    raw.setdefault("setup", {}).update({"assistent": 1, "done_at": time.strftime("%Y-%m-%d %H:%M"), "via": "konsole"})
    with open(CONFIG_FILE + ".tmp", "w", encoding="utf-8") as f:
        json.dump(raw, f, ensure_ascii=False, indent=2)
    os.replace(CONFIG_FILE + ".tmp", CONFIG_FILE)
    print("\n" + t["saved"].format(CONFIG_FILE))


if __name__ == "__main__":
    main()
