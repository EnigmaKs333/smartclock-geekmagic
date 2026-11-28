"""Client fuer die SmartClock-Stream-Firmware (TCP-Port 7777).

Sendet nur die geaenderten Bildbereiche als RGB565 (roh oder lauflaengenkodiert),
ganze Fotos als JPEG. Nichts wird auf der Uhr gespeichert.
"""
import io
import socket
import struct

from PIL import Image, ImageChops

try:
    import numpy as np
except Exception:  # numpy ist optional, nur schneller
    np = None

PKT_RECT, PKT_BRIGHTNESS, PKT_PING, PKT_SETTINGS, PKT_FILL = 1, 2, 3, 4, 5
ENC_RAW, ENC_RLE, ENC_JPEG = 0, 1, 2
SIZE = (240, 240)
BAND = 8


def to_rgb565_be(img):
    """RGB-Bild -> bytes, 2 Byte pro Pixel, High-Byte zuerst (Display-Reihenfolge)."""
    img = img.convert("RGB")
    if np is not None:
        a = np.asarray(img, dtype=np.uint16)
        v = ((a[:, :, 0] & 0xF8) << 8) | ((a[:, :, 1] & 0xFC) << 3) | (a[:, :, 2] >> 3)
        return v.astype(">u2").tobytes()
    raw = img.tobytes()
    out = bytearray(len(raw) // 3 * 2)
    j = 0
    for i in range(0, len(raw), 3):
        v = ((raw[i] & 0xF8) << 8) | ((raw[i + 1] & 0xFC) << 3) | (raw[i + 2] >> 3)
        out[j] = v >> 8
        out[j + 1] = v & 0xFF
        j += 2
    return bytes(out)


def rle_encode(be565):
    """Laeufe gleicher Farbe: [anzahl 1..255][high][low]."""
    out = bytearray()
    n = len(be565)
    i = 0
    while i < n:
        hi, lo = be565[i], be565[i + 1]
        run = 1
        j = i + 2
        while run < 255 and j < n and be565[j] == hi and be565[j + 1] == lo:
            run += 1
            j += 2
        out += bytes((run, hi, lo))
        i = j
    return bytes(out)


def jpeg_bytes(img, max_bytes):
    for q in (88, 82, 75, 68, 60, 50):
        buf = io.BytesIO()
        img.save(buf, format="JPEG", quality=q, subsampling=0 if q >= 82 else 2, optimize=True)
        if buf.tell() <= max_bytes:
            return buf.getvalue()
    return None


def diff_rects(new, old):
    """Geaenderte Bereiche in Baendern von BAND Zeilen, benachbarte Baender zusammengefasst."""
    diff = ImageChops.difference(new, old)
    rects = []
    for y in range(0, SIZE[1], BAND):
        box = diff.crop((0, y, SIZE[0], y + BAND)).getbbox()
        if not box:
            continue
        x0, _, x1, _ = box
        r = [x0, y, x1, y + BAND]
        if rects:
            p = rects[-1]
            if p[3] == y:
                ux0, ux1 = min(p[0], x0), max(p[2], x1)
                merged = (ux1 - ux0) * (y + BAND - p[1])
                separate = (p[2] - p[0]) * (p[3] - p[1]) + (x1 - x0) * BAND
                if merged <= separate * 1.3 + 240:
                    rects[-1] = [ux0, p[1], ux1, y + BAND]
                    continue
        rects.append(r)
    return [(x0, y0, x1 - x0, y1 - y0) for x0, y0, x1, y1 in rects]


class StreamDisplay:
    def __init__(self, host, port=7777, timeout=6.0, jpeg_max=15500, log=None):
        self.host, self.port, self.timeout, self.jpeg_max = host, port, timeout, jpeg_max
        self.sock = None
        self.last = None
        self.log = log or (lambda msg: None)
        self.stats = {"packets": 0, "bytes": 0, "reconnects": 0}

    # ------------------------------------------------ Verbindung
    def close(self):
        if self.sock:
            try:
                self.sock.close()
            except Exception:
                pass
        self.sock = None
        self.last = None

    def _connect(self):
        if self.sock:
            return
        s = socket.create_connection((self.host, self.port), timeout=self.timeout)
        s.setsockopt(socket.IPPROTO_TCP, socket.TCP_NODELAY, 1)
        s.settimeout(self.timeout)
        self.sock = s
        self.last = None
        self.stats["reconnects"] += 1

    def _packet(self, ptype, enc=0, x=0, y=0, w=0, h=0, payload=b""):
        header = struct.pack("<2sBBHHHHI", b"SC", ptype, enc, x, y, w, h, len(payload))
        self.sock.sendall(header + payload)
        reply = self.sock.recv(1)
        if not reply:
            raise ConnectionError("Verbindung von der Uhr geschlossen")
        self.stats["packets"] += 1
        self.stats["bytes"] += len(header) + len(payload)
        return reply.decode("ascii", "replace")

    # ------------------------------------------------ oeffentliche Befehle
    def ping(self):
        self._connect()
        return self._packet(PKT_PING)

    def set_brightness(self, value):
        try:
            self._connect()
            return self._packet(PKT_BRIGHTNESS, x=max(0, min(100, int(value)))) == "K"
        except Exception as e:
            self.log(f"stream brightness: {e}")
            self.close()
            return False

    def _send_rect(self, img, x, y, w, h):
        part = img.crop((x, y, x + w, y + h))
        raw = to_rgb565_be(part)
        rle = rle_encode(raw)
        if len(rle) < len(raw):
            return self._packet(PKT_RECT, ENC_RLE, x, y, w, h, rle)
        return self._packet(PKT_RECT, ENC_RAW, x, y, w, h, raw)

    def show(self, img):
        img = img.convert("RGB")
        if img.size != SIZE:
            img = img.resize(SIZE, Image.LANCZOS)
        for attempt in (1, 2):
            try:
                if self.ping() == "F":
                    self.last = None
                if self.last is None:
                    rects = [(0, 0, SIZE[0], SIZE[1])]
                else:
                    rects = diff_rects(img, self.last)
                if not rects:
                    return True
                area = sum(w * h for _, _, w, h in rects)
                sent = False
                if area > SIZE[0] * SIZE[1] // 2:
                    raw = to_rgb565_be(img)
                    rle = rle_encode(raw)
                    if len(rle) > 45000:  # Foto/Verlauf: JPEG ist deutlich kleiner
                        jpg = jpeg_bytes(img, self.jpeg_max)
                        if jpg and self._packet(PKT_RECT, ENC_JPEG, 0, 0, SIZE[0], SIZE[1], jpg) == "K":
                            sent = True
                    if not sent:
                        rects = [(0, 0, SIZE[0], SIZE[1])]
                if not sent:
                    for rect in rects:
                        if self._send_rect(img, *rect) != "K":
                            raise ConnectionError("Uhr meldet Fehler beim Bildempfang")
                self.last = img
                return True
            except Exception as e:
                self.log(f"stream show (Versuch {attempt}): {e}")
                self.close()
        return False
