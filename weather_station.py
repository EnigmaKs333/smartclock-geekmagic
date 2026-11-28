"""Liest die Urageuxy-Wetterstation direkt per USB (HID 1130:0829, Tenx-Chip).

Nur Lesebefehle. Die Urageuxy-Software darf dabei NICHT laufen (nur ein Programm kann zugreifen).
Benoetigt: py -m pip install hidapi

Protokoll (aus USBDriver.dll / WeatherHome.exe, mit Speicherabzug vom 27.11.2026 geprueft):
  Befehl  = [Laenge, Befehl, Daten..., Summe aller Bytes davor & 0xFF]
  02 01 00 00 10  -> Block-Info, Bytes 6-7 = Startadresse der aktuellen Aufzeichnung
  02 02 lo hi n   -> n Bytes (max. 0x7C) aus dem Verlaufsspeicher (0x0000-0xFAFF)
  Datensatz (30 Bytes, alle 'REC'-Minuten einer):
    0-1 innen Temp, 2 innen Feuchte, 3-4 aussen Temp, 5 aussen Feuchte,
    8 Windrichtung, 9-10 abs. Luftdruck x10, 11-12 Wind x10, 13-14 Boeen x10,
    23-24 Regen Woche x10, 25-26 Monat x10, 27-28 Gesamt x10
    Temperatur: Rohwert = Grad Fahrenheit x10 + 2200
  Schreiben (nur diese zwei, beide aus USBDriver.dll):
  83 ms/125 s min h tag monat jahr-2000 -> Uhr stellen       87 00 -> Hoechst-/Tiefstwerte loeschen
"""
import struct
import threading
import time
from datetime import datetime

VID, PID = 0x1130, 0x0829
SPEICHER = 0xFB00
SATZ = 30
INTERVALL_MIN = 3                      # Aufzeichnungsintervall der Konsole, gemessen 27.11.2026 (35 Saetze in 106 min)
MDB_STANDARD = ""                      # alter Parameter (Datenbank), wird nicht mehr gebraucht
_LOCK = threading.Lock()
_STAND = {"start": None, "pos": None}  # merkt sich den neuesten Satz -> naechste Abfrage liest nur Neues


def _paket(nutz):
    p = [len(nutz) + 2] + list(nutz)
    return p + [sum(p) & 0xFF]


def _frage(dev, nutz):
    while dev.read(65, 20):
        pass
    dev.write([0] + _paket(nutz) + [0] * (64 - len(nutz) - 2))
    daten = b""
    for _ in range(3):
        r = bytes(dev.read(65, 1500))
        if not r:
            break
        daten += r
        if daten[0] <= len(daten):
            break
    if not daten or daten[0] > len(daten) or (sum(daten[:daten[0] - 1]) & 0xFF) != daten[daten[0] - 1]:
        raise IOError("Station: ungueltige Antwort")
    return daten[:daten[0]]


def _lies(dev, adr, n):
    """n Bytes ab adr, ueber das Speicherende hinweg (Ringpuffer)."""
    out = b""
    while len(out) < n:
        a = (adr + len(out)) % SPEICHER
        k = min(0x7C, n - len(out), SPEICHER - a)
        r = _frage(dev, [0x02, 0x02, a & 0xFF, a >> 8, k])
        if r[1] != 0x02 or r[2] != 0x02 or len(r) != k + 4:
            raise IOError("Station: Speicher nicht lesbar")
        out += r[3:-1]
    return out


def _celsius(roh):
    return round(((roh - 2200) / 10 - 32) * 5 / 9, 1)


def _satz(b):
    u = lambda o: struct.unpack_from("<H", b, o)[0]
    return {"innen_temp": _celsius(u(0)), "innen_feuchte": b[2], "temp": _celsius(u(3)), "feuchte": b[5],
            "druck_abs": u(9) / 10, "wind": u(11) / 10, "boeen": u(13) / 10, "windrichtung": b[8],
            "regen_woche": u(23) / 10, "regen_monat": u(25) / 10, "regen_gesamt": u(27) / 10}


def _gueltig(m, vorher):
    if not (900 <= m["druck_abs"] <= 1080 and 1 <= m["feuchte"] <= 99 and 1 <= m["innen_feuchte"] <= 99
            and -40 <= m["temp"] <= 60 and -10 <= m["innen_temp"] <= 50):
        return False
    if vorher:   # Sprung = alter Satz aus einer frueheren Aufzeichnung
        if abs(m["druck_abs"] - vorher["druck_abs"]) > 3 or m["regen_gesamt"] < vorher["regen_gesamt"]:
            return False
    return True


def letzte_messung(_pfad=None, _max_alter_min=None):
    """Neuester Datensatz der Konsole als dict, oder None (nicht angesteckt, Software laeuft, Fehler)."""
    if not _LOCK.acquire(blocking=False):
        return None
    try:
        import hid
        geraete = hid.enumerate(VID, PID)
        if not geraete:
            return None
        dev = hid.device()
        dev.open_path(geraete[0]["path"])
        try:
            info = _frage(dev, [0x02, 0x01, 0x00, 0x00, 0x10])
            start = struct.unpack_from("<H", info, 9)[0]          # Daten ab Byte 3 -> Startadresse an 3+6
            pos = _STAND["pos"] if _STAND["start"] == start and _STAND["pos"] is not None else start
            neuester, vorher = None, None
            for _ in range(200):                                    # schlank: hoechstens 200 Saetze je Aufruf
                block = _lies(dev, pos, SATZ * 4)
                weiter = True
                for i in range(4):
                    m = _satz(block[i * SATZ:(i + 1) * SATZ])
                    if not _gueltig(m, vorher):
                        weiter = False
                        break
                    neuester, vorher = (pos + i * SATZ) % SPEICHER, m
                if not weiter:
                    break
                pos = (pos + 4 * SATZ) % SPEICHER
            if vorher is None:
                return None
            _STAND.update(start=start, pos=neuester)
            vorher["quelle"] = "Station"
            vorher["gefuehlt"] = None                               # schlank: gefuehlte Temp nicht im Satz
            return vorher
        finally:
            dev.close()
    except Exception:
        return None
    finally:
        _LOCK.release()


def druck_verlauf(stunden=24):
    """[[unixzeit, druck_abs], ...] der laufenden Aufzeichnung (hoechstens `stunden`), aeltester zuerst.
    Die Saetze haben keinen Zeitstempel: der neueste gilt als 'jetzt', davor je INTERVALL_MIN Minuten."""
    # schlank: Intervall fest; aendert jemand es an der Konsole, stimmt die Zeitachse nicht mehr
    if letzte_messung() is None or _STAND["pos"] is None:
        return []
    start, neu = _STAND["start"], _STAND["pos"]
    anzahl = min(((neu - start) % SPEICHER) // SATZ + 1, int(stunden * 60 / INTERVALL_MIN))
    if not _LOCK.acquire(timeout=5):
        return []
    try:
        import hid
        geraete = hid.enumerate(VID, PID)
        if not geraete:
            return []
        dev = hid.device()
        dev.open_path(geraete[0]["path"])
        try:
            daten = _lies(dev, (neu - (anzahl - 1) * SATZ) % SPEICHER, anzahl * SATZ)
        finally:
            dev.close()
    except Exception:
        return []
    finally:
        _LOCK.release()
    jetzt, out = time.time(), []
    for i in range(anzahl):
        p = _satz(daten[i * SATZ:(i + 1) * SATZ])["druck_abs"]
        if 900 <= p <= 1080:
            out.append([round(jetzt - (anzahl - 1 - i) * INTERVALL_MIN * 60), p])
    return out


def _schreibe(nutz):
    """Einen Schreibbefehl senden; True, wenn die Konsole ihn bestaetigt."""
    if not _LOCK.acquire(timeout=5):
        return False
    try:
        import hid
        geraete = hid.enumerate(VID, PID)
        if not geraete:
            return False
        dev = hid.device()
        dev.open_path(geraete[0]["path"])
        try:
            r = _frage(dev, nutz)
            return r[1] == nutz[0] and r[2] == 0
        finally:
            dev.close()
    except Exception:
        return False
    finally:
        _LOCK.release()


def uhr_stellen(jetzt=None):
    """Konsolenuhr auf PC-Zeit (Ortszeit, also inkl. Sommerzeit) stellen."""
    t = jetzt or datetime.now()
    return _schreibe([0x83, min(7, (t.microsecond // 1000 + 62) // 125), t.second, t.minute, t.hour,
                      t.day, t.month, t.year - 2000])


def maxmin_loeschen():
    return _schreibe([0x87, 0x00])


if __name__ == "__main__":
    print(letzte_messung() or "Keine Stationsdaten (USB steckt? Urageuxy-Software geschlossen? hidapi installiert?)")
    input("\nEnter zum Schliessen ...")
