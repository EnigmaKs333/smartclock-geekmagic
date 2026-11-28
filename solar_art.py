# -*- coding: utf-8 -*-
"""
solar_art.py - schoene Sonnensystem-Animation fuer das SmartClock-Desktop-Widget (nur Pillow, kein numpy).

  SolarArt(W, H, s).frame(days, t)  ->  RGBA-Bild des Animationsbereichs

Techniken (siehe Skill "smartclock-animation"):
  - Supersampling (3-fach) fuer Bahnen, Ringe und Spuren -> weiche Kanten
  - Ebenen mit Cache: Sternenhimmel + Milchstrassen-Schleier und Bahnen werden nur einmal je Groesse gezeichnet
  - Planeten als Kugeln: prozedurale Textur (Baender, Kontinente, Wolken, Krater), die sich langsam dreht,
    Beleuchtung je Pixel aus Richtung der Sonne (Lambert + Randverdunkelung), Atmosphaerensaum bei Erde/Venus/Neptun
  - Tiefe: hinten kleiner und dunkler, Zeichenreihenfolge nach Tiefe; Saturnring vor und hinter dem Planeten
  - Sonne mit Kern-Verlauf, pulsierender Korona und langsam drehenden Strahlen
Alle Zufallsmuster sind fest (random.Random), damit nichts flackert.
"""
import math
import random
from datetime import datetime, timedelta, timezone

from PIL import Image, ImageDraw, ImageFilter, ImageChops

SS = 3                         # Supersampling-Faktor
TEX_H = 48                     # Texturhoehe (Pixel), Breite = 2 * TEX_H
LIGHT_STEPS = 72               # Beleuchtungsmasken je 5 Grad

LOOK = {   # Grundfarbe, Radius (Grundmass), Drehdauer in Sekunden (rein optisch)
    "Merkur": ((175, 165, 155), 2.2, 40), "Venus": ((235, 210, 155), 3.2, 60), "Erde": ((70, 120, 210), 3.6, 24),
    "Mars": ((200, 105, 65), 2.8, 26), "Jupiter": ((215, 180, 140), 6.2, 14), "Saturn": ((225, 200, 150), 5.2, 16),
    "Uranus": ((160, 220, 230), 3.8, 30), "Neptun": ((80, 115, 235), 3.8, 28),
}
ATMO = {"Erde": (120, 170, 255), "Venus": (255, 235, 190), "Neptun": (110, 150, 255), "Uranus": (170, 235, 240)}


def _blur(img, r):
    return img.filter(ImageFilter.GaussianBlur(r))


# ------------------------------------------------------------------ prozedurale Texturen (einmalig)
def _texture(name):
    W, H = 2 * TEX_H, TEX_H
    rnd = random.Random(hash(name) & 0xFFFF)
    base = LOOK[name][0]
    img = Image.new("RGB", (W, H), base)
    d = ImageDraw.Draw(img)

    def bands(cols, soft=1.2):
        y = 0
        while y < H:
            h = rnd.randint(2, 6)
            d.rectangle([0, y, W, y + h], fill=rnd.choice(cols))
            y += h
        return _blur(img, soft)

    if name == "Jupiter":
        img = bands([(225, 195, 155), (190, 140, 100), (235, 215, 185), (170, 115, 80), (210, 170, 125)], 1.0)
        d = ImageDraw.Draw(img)
        d.ellipse([W * 0.55, H * 0.58, W * 0.55 + 9, H * 0.58 + 5], fill=(200, 90, 60))       # Grosser Roter Fleck
        img = _blur(img, 0.6)
    elif name == "Saturn":
        img = bands([(230, 205, 155), (215, 185, 135), (240, 220, 175), (200, 170, 120)], 1.6)
    elif name == "Venus":
        img = bands([(240, 220, 170), (225, 200, 150), (245, 230, 190)], 2.5)
    elif name in ("Uranus", "Neptun"):
        img = bands([base, tuple(min(255, c + 12) for c in base), tuple(int(c * 0.9) for c in base)], 3.0)
        if name == "Neptun":
            d = ImageDraw.Draw(img)
            d.ellipse([W * 0.3, H * 0.55, W * 0.3 + 6, H * 0.55 + 3], fill=(45, 60, 150))
            img = _blur(img, 0.7)
    elif name == "Erde":
        land = Image.new("L", (W, H), 0)
        ld = ImageDraw.Draw(land)
        for _ in range(16):
            x, y = rnd.uniform(0, W), rnd.uniform(H * 0.18, H * 0.82)
            r = rnd.uniform(3, 9)
            for dx in (-W, 0, W):
                ld.ellipse([x + dx - r * 1.6, y - r, x + dx + r * 1.6, y + r], fill=255)
        land = _blur(land, 2.2).point(lambda v: 255 if v > 120 else 0)
        green = Image.new("RGB", (W, H), (70, 135, 70))
        gd = ImageDraw.Draw(green)
        for _ in range(30):
            x, y, r = rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(2, 5)
            gd.ellipse([x - r, y - r, x + r, y + r], fill=(150, 130, 85))
        img = Image.composite(_blur(green, 1), Image.new("RGB", (W, H), (35, 80, 165)), _blur(land, 0.6))
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, 3], fill=(235, 240, 245))
        d.rectangle([0, H - 4, W, H], fill=(235, 240, 245))
        clouds = Image.new("L", (W, H), 0)
        cd = ImageDraw.Draw(clouds)
        for _ in range(26):
            x, y = rnd.uniform(0, W), rnd.uniform(0, H)
            cd.ellipse([x - 7, y - 1.5, x + 7, y + 1.5], fill=rnd.randint(120, 220))
        img = Image.composite(Image.new("RGB", (W, H), (245, 245, 250)), img, _blur(clouds, 1.3))
    elif name == "Mars":
        img = Image.new("RGB", (W, H), (195, 100, 60))
        d = ImageDraw.Draw(img)
        for _ in range(22):
            x, y, r = rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(2, 6)
            d.ellipse([x - r * 1.5, y - r, x + r * 1.5, y + r], fill=(140, 70, 45))
        img = _blur(img, 1.4)
        d = ImageDraw.Draw(img)
        d.rectangle([0, 0, W, 2], fill=(240, 235, 230))
    else:  # Merkur
        img = Image.new("RGB", (W, H), (150, 142, 135))
        d = ImageDraw.Draw(img)
        for _ in range(45):
            x, y, r = rnd.uniform(0, W), rnd.uniform(0, H), rnd.uniform(1, 4)
            c = rnd.randint(105, 185)
            d.ellipse([x - r, y - r, x + r, y + r], fill=(c, c - 6, c - 12))
        img = _blur(img, 0.8)
    return img


# ------------------------------------------------------------------ Kugel-Beleuchtung (Maske je Lichtrichtung)
def _light_mask(angle_step, size, atmo=None):
    """L-Maske: Helligkeit einer beleuchteten Kugel, Licht aus Richtung angle (Bildebene) leicht von vorn.
    Dazu (optional) ein Atmosphaerensaum als zweite Maske."""
    a = angle_step * 2 * math.pi / LIGHT_STEPS
    lx, ly, lz = math.cos(a), -math.sin(a), 0.45
    n = math.sqrt(lx * lx + ly * ly + lz * lz)
    lx, ly, lz = lx / n, ly / n, lz / n
    shade = Image.new("L", (size, size), 0)
    rim = Image.new("L", (size, size), 0)
    alpha = Image.new("L", (size, size), 0)
    sp, rp, ap = shade.load(), rim.load(), alpha.load()
    c = (size - 1) / 2.0
    for y in range(size):
        v = (y - c) / c
        for x in range(size):
            u = (x - c) / c
            rr = u * u + v * v
            if rr > 1.0:
                continue
            z = math.sqrt(1.0 - rr)
            diff = max(0.0, u * lx + v * ly + z * lz)
            lum = 0.10 + 0.95 * diff ** 0.85
            lum *= 0.72 + 0.28 * z                                  # Randverdunkelung
            sp[x, y] = int(255 * min(1.0, lum))
            edge = max(0.0, 1.0 - z) ** 3                            # Saum nur am Rand ...
            rp[x, y] = int(255 * min(1.0, edge * (0.25 + diff) * 1.4))   # ... und vor allem auf der Tagseite
            ap[x, y] = 255 if rr < 0.92 else int(255 * (1.0 - rr) / 0.08)
    return shade, rim, alpha


class SolarArt:
    def __init__(self, W, H, s):
        self.W, self.H, self.s = int(W), int(H), float(s)
        self.cx, self.cy = self.W / 2, self.H / 2 - 4 * s
        self.rx_ring = self.W / 2 - 30 * s                              # Monatsring aussen (Platz fuer die Namen)
        self.ry_ring = min(self.H / 2 - 24 * s, self.rx_ring * 0.42)
        self.rx, self.ry = self.rx_ring * 0.82, self.ry_ring * 0.82      # Planetenbahnen innen
        self._months = None
        self._tex = {}
        self._masks = {}
        self._bg = None
        self._orbits = None
        self._sun = None
        self._ring = {}

    # -------------------------------------------- Hilfen
    @staticmethod
    def k(au):
        return (au / 30.07) ** 0.4

    def place(self, x, y):
        dist = math.hypot(x, y) or 1
        f = self.k(dist)
        return self.cx + self.rx * f * x / dist, self.cy - self.ry * f * y / dist

    # -------------------------------------------- statische Ebenen (Cache)
    def background(self):
        if self._bg is None:
            W, H, s = self.W, self.H, self.s
            rnd = random.Random(42)
            bg = Image.new("RGBA", (W, H), (0, 0, 0, 0))
            neb = Image.new("RGBA", (W, H), (0, 0, 0, 0))            # zarter Milchstrassen-Schleier, schraeg
            nd = ImageDraw.Draw(neb)
            for _ in range(60):
                t = rnd.uniform(-0.2, 1.2)
                x, y = W * t, H * (0.95 - 0.8 * t) + rnd.gauss(0, H * 0.08)
                r = rnd.uniform(6, 16) * s
                nd.ellipse([x - r, y - r, x + r, y + r], fill=(110, 100, 150, rnd.randint(6, 14)))
            bg.alpha_composite(_blur(neb, 8 * s))
            big = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
            bd = ImageDraw.Draw(big)
            self.twinkle = []
            for i in range(int(W * H / (200 * s * s)) + 20):
                x, y = rnd.uniform(0, W), rnd.uniform(0, H)
                b = rnd.random() ** 2.2
                col = rnd.choice([(255, 255, 255), (255, 240, 215), (210, 225, 255)])
                if b > 0.75 and len(self.twinkle) < 10:
                    self.twinkle.append((x, y, col, rnd.uniform(0, 6.28), rnd.uniform(0.6, 1.4)))
                    continue
                r = (0.45 + 0.5 * b) * s * SS
                al = int(60 + 150 * b)
                bd.ellipse([x * SS - r, y * SS - r, x * SS + r, y * SS + r], fill=col + (al,))
            bg.alpha_composite(big.resize((W, H), Image.LANCZOS))
            self._bg = bg
        return self._bg

    def orbits(self, sizes):
        if self._orbits is None:
            W, H = self.W, self.H
            big = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
            d = ImageDraw.Draw(big)
            cx, cy, rx, ry = self.cx * SS, self.cy * SS, self.rx * SS, self.ry * SS
            for au in sizes:
                f = self.k(au)
                box = [cx - rx * f, cy - ry * f, cx + rx * f, cy + ry * f]
                d.arc(box, 180, 360, fill=(90, 82, 62, 110), width=SS)          # hinten (oben) blasser
                d.arc(box, 0, 180, fill=(150, 130, 90, 170), width=SS)          # vorne kraeftiger
            self._orbits = big.resize((W, H), Image.LANCZOS)
        return self._orbits

    def sun_sprite(self):
        if self._sun is None:
            s = self.s
            R = int(16 * s)
            size = 2 * R + 1
            glow = Image.new("RGBA", (size, size), (0, 0, 0, 0))
            gd = ImageDraw.Draw(glow)
            for i in range(R, 0, -1):                                        # weicher radialer Verlauf
                f = i / R
                al = int(255 * (1 - f) ** 2.2)
                col = (255, int(150 + 80 * (1 - f)), int(50 + 120 * (1 - f) ** 2))
                gd.ellipse([R - i, R - i, R + i, R + i], fill=col + (al,))
            self._sun = _blur(glow, 1.2 * s)
        return self._sun

    def ring(self, r):
        key = round(r * 4)
        if key not in self._ring:
            w, h = int(r * 2.4 * 2 * SS), int(r * 0.9 * 2 * SS)
            back = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            front = Image.new("RGBA", (w, h), (0, 0, 0, 0))
            for layer, a0, a1 in ((back, 180, 360), (front, 0, 180)):
                d = ImageDraw.Draw(layer)
                for j, (fr, col, al) in enumerate(((1.0, (215, 195, 150), 170), (0.93, (235, 215, 170), 210),
                                                    (0.84, (60, 50, 40), 40), (0.80, (205, 185, 140), 190),
                                                    (0.70, (180, 160, 120), 120))):
                    ww, hh = w * fr, h * fr
                    d.arc([(w - ww) / 2, (h - hh) / 2, (w + ww) / 2, (h + hh) / 2], a0, a1,
                          fill=col + (al,), width=max(1, int(r * 0.16 * SS)))
            self._ring[key] = (back.resize((w // SS, h // SS), Image.LANCZOS),
                               front.resize((w // SS, h // SS), Image.LANCZOS))
        return self._ring[key]

    # -------------------------------------------- Planet als Kugel
    def planet(self, name, r, light_angle, t, dim=1.0):
        size = max(5, int(round(2 * r)) | 1)
        if name not in self._tex:
            self._tex[name] = _texture(name)
        tex = self._tex[name]
        spin = LOOK[name][2]
        off = int((t / spin) % 1.0 * tex.width)                              # langsame Eigendrehung
        strip = Image.new("RGB", (tex.width, tex.height))
        strip.paste(tex.crop((off, 0, tex.width, tex.height)), (0, 0))
        strip.paste(tex.crop((0, 0, off, tex.height)), (tex.width - off, 0))
        face = strip.crop((0, 0, TEX_H, TEX_H))                              # sichtbare Halbkugel
        big = max(24, size * 2)
        step = int(round((light_angle % (2 * math.pi)) / (2 * math.pi) * LIGHT_STEPS)) % LIGHT_STEPS
        mk = (big, step)
        if mk not in self._masks:
            self._masks[mk] = _light_mask(step, big)
        shade, rim, alpha = self._masks[mk]
        face = face.resize((big, big), Image.BICUBIC)
        lit = ImageChops.multiply(face, Image.merge("RGB", (shade, shade, shade)))
        if name in ATMO:
            glow = Image.new("RGB", (big, big), ATMO[name])
            lit = ImageChops.add(lit, ImageChops.multiply(glow, Image.merge("RGB", (rim, rim, rim))))
        if dim < 0.999:
            lit = lit.point(lambda v: int(v * dim))
        sprite = lit.convert("RGBA")
        sprite.putalpha(alpha)
        return sprite.resize((size, size), Image.LANCZOS)

    # -------------------------------------------- Monatsring
    MONTHS = ["Jan", "Feb", "Mär", "Apr", "Mai", "Jun", "Jul", "Aug", "Sep", "Okt", "Nov", "Dez"]

    def month_marks(self, start, astro):
        """12 Monate ab start (1. des Monats): Winkel der Erde am Monatsanfang -> Position auf dem Ring."""
        key = (start.year, start.month)
        if self._months is None or self._months[0] != key:
            marks = []
            y, m = start.year, start.month
            for i in range(12):
                dt = datetime(y, m, 1, tzinfo=timezone.utc)
                ex, ey, _ = astro.solar_positions(dt)["Erde"]
                ang = math.atan2(ey, ex)
                marks.append((y, m, ang))
                m += 1
                if m > 12:
                    m, y = 1, y + 1
            self._months = (key, marks)
        return self._months[1]

    HL_COL = {"eclipse": (240, 120, 85), "meteor": (150, 180, 255), "season": (205, 205, 215),
              "fullmoon": (230, 225, 200)}

    def highlights(self, start, astro):
        """Besonderes der 12 Monate ab start: [(jahr, monat, tag, art, planet, text, winkel), ...] (gecacht)."""
        key = (start.year, start.month)
        if getattr(self, "_hl", None) and self._hl[0] == key:
            return self._hl[1]
        out = []
        if hasattr(astro, "month_highlights"):
            y, m = start.year, start.month
            for _ in range(12):
                try:
                    items = astro.month_highlights(y, m)
                except Exception:
                    items = []
                for h in items:
                    dt = datetime(y, m, h["day"], 12, tzinfo=timezone.utc)
                    ex, ey, _ = astro.solar_positions(dt)["Erde"]
                    out.append((y, m, h["day"], h["kind"], h.get("planet"), h.get("short") or h["text"], math.atan2(ey, ex),
                                (dt - start).total_seconds() / 86400))
                m += 1
                if m > 12:
                    m, y = 1, y + 1
        self._hl = (key, out)
        return out

    def hl_color(self, kind, planet):
        if planet in LOOK:
            return LOOK[planet][0]
        return self.HL_COL.get(kind, (220, 185, 110))

    def ring_xy(self, ang, f=1.0):
        return self.cx + self.rx_ring * f * math.cos(ang), self.cy - self.ry_ring * f * math.sin(ang)

    # -------------------------------------------- ein Bild
    def frame(self, start, days, t, astro, font=None):
        """start = 1. des aktuellen Monats (UTC), days = Zeitraffer-Tage seit start."""
        W, H, s = self.W, self.H, self.s
        now0 = start
        pos = astro.solar_positions(now0 + timedelta(days=days))
        sim = now0 + timedelta(days=days)
        img = Image.new("RGBA", (W, H), (0, 0, 0, 0))
        img.alpha_composite(self.background())
        d = ImageDraw.Draw(img)
        for (x, y, col, ph, sp) in self.twinkle:                              # einzelne helle Sterne funkeln
            b = 0.55 + 0.45 * math.sin(t * sp + ph)
            r = (0.7 + 0.6 * b) * s
            d.ellipse([x - r, y - r, x + r, y + r], fill=col + (int(110 + 140 * b),))
            if b > 0.85:
                d.line([x - 2.6 * r, y, x + 2.6 * r, y], fill=col + (int(90 * b),))
                d.line([x, y - 2.6 * r, x, y + 2.6 * r], fill=col + (int(90 * b),))
        img.alpha_composite(self.orbits([pos[n][2] for n in astro.SOLAR_ORDER]))
        # Monatsring: feiner Kreis, Teilstriche und Monatsnamen; der aktuelle Zeitraffer-Monat leuchtet gold
        marks = self.month_marks(start, astro)
        big = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
        bd = ImageDraw.Draw(big)
        bd.ellipse([(self.cx - self.rx_ring) * SS, (self.cy - self.ry_ring) * SS, (self.cx + self.rx_ring) * SS,
                    (self.cy + self.ry_ring) * SS], outline=(120, 100, 60, 90), width=SS)
        ex, ey, _ = pos["Erde"]
        e_ang = math.atan2(ey, ex)
        cur = (sim.year, sim.month)
        for (yy, mm, ang) in marks:
            x0, y0 = self.ring_xy(ang, 0.97)
            x1, y1 = self.ring_xy(ang, 1.03)
            on = (yy, mm) == cur
            bd.line([x0 * SS, y0 * SS, x1 * SS, y1 * SS], fill=(230, 190, 110, 255) if on else (130, 112, 75, 160),
                    width=SS * (2 if on else 1))
        # Besonderes am Ring: kleine Marken am Datum, leuchten auf, wenn die Erde vorbeikommt
        hls = self.highlights(start, astro)
        glow = Image.new("RGBA", (W * SS, H * SS), (0, 0, 0, 0))
        gd = ImageDraw.Draw(glow)
        for (yy, mm, dd, kind, planet, text, ang, dday) in hls:
            if kind == "fullmoon":
                continue
            col = self.hl_color(kind, planet)
            near = max(0.0, 1.0 - abs(days - dday) / 4.0)                    # +-4 Tage um das Datum
            hx, hy = self.ring_xy(ang, 1.0)
            r = (1.5 + 1.6 * near) * s * SS
            if kind == "season":
                bd.ellipse([hx * SS - r, hy * SS - r, hx * SS + r, hy * SS + r], outline=col + (200,), width=SS)
            elif kind == "meteor":                                              # kleiner Schweif
                bd.line([hx * SS - 2.8 * r, hy * SS - 1.4 * r, hx * SS, hy * SS], fill=col + (150,), width=SS)
                bd.ellipse([hx * SS - r, hy * SS - r, hx * SS + r, hy * SS + r], fill=col + (235,))
            else:
                bd.ellipse([hx * SS - r, hy * SS - r, hx * SS + r, hy * SS + r], fill=col + (235,))
            if near > 0:
                gr = (5 + 6 * near) * s * SS
                gd.ellipse([hx * SS - gr, hy * SS - gr, hx * SS + gr, hy * SS + gr], fill=col + (int(120 * near),))
        # Zeiger Sonne -> Erde -> Ring
        rx2, ry2 = self.ring_xy(e_ang, 1.0)
        bd.line([self.cx * SS, self.cy * SS, rx2 * SS, ry2 * SS], fill=(210, 175, 100, 70), width=SS)
        img.alpha_composite(_blur(glow.resize((W, H), Image.LANCZOS), 2.0 * s))
        img.alpha_composite(big.resize((W, H), Image.LANCZOS))
        if font:
            d = ImageDraw.Draw(img)
            for (yy, mm, ang) in marks:
                lx, ly = self.ring_xy(ang, 1.13)
                on = (yy, mm) == cur
                lab = self.MONTHS[mm - 1] + ("" if mm != 1 else " %d" % yy)
                d.text((lx, ly), lab, font=font(8.5 * s if on else 7.5 * s, on),
                       fill=(240, 200, 120) if on else (125, 118, 100), anchor="mm")
        # Leuchtspuren (supersampled)
        tr = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
        td = ImageDraw.Draw(tr)
        for n in astro.SOLAR_ORDER[:6]:
            col = LOOK[n][0]
            period = 365.25 * pos[n][2] ** 1.5
            pts = []
            for j in range(9):
                pj = astro.solar_positions(now0 + timedelta(days=days - j * period / 70.0))[n]
                px, py = self.place(pj[0], pj[1])
                pts.append((px * 2, py * 2))
            for j in range(len(pts) - 1):
                al = int(150 * (1 - j / 8) ** 1.5)
                td.line([pts[j], pts[j + 1]], fill=col + (al,), width=max(2, int(2.2 * s)))
        img.alpha_composite(_blur(tr.resize((W, H), Image.LANCZOS), 0.5 * s))
        # Sonne: Korona pulsiert, Strahlen drehen sich langsam
        sun = self.sun_sprite()
        pulse = 1.0 + 0.10 * math.sin(t * 1.4)
        ss = sun.resize((int(sun.width * pulse), int(sun.height * pulse)), Image.LANCZOS)
        img.alpha_composite(ss, (int(self.cx - ss.width / 2), int(self.cy - ss.height / 2)))
        rays = Image.new("RGBA", (W * 2, H * 2), (0, 0, 0, 0))
        rd = ImageDraw.Draw(rays)
        for i in range(12):
            a = t * 0.15 + i * math.pi / 6
            L = (11 + 4 * math.sin(t * 0.9 + i * 1.7)) * s * 2
            rd.line([(self.cx * 2, self.cy * 2), (self.cx * 2 + math.cos(a) * L, self.cy * 2 + math.sin(a) * L * 0.8)],
                    fill=(255, 200, 110, 70), width=max(1, int(1.2 * s)))
        img.alpha_composite(_blur(rays.resize((W, H), Image.LANCZOS), 0.8 * s))
        core = self.planet_sun_core()
        img.alpha_composite(core, (int(self.cx - core.width / 2), int(self.cy - core.height / 2)))
        # Planeten nach Tiefe
        order = sorted(astro.SOLAR_ORDER, key=lambda n: self.place(pos[n][0], pos[n][1])[1])
        earth = None
        for n in order:
            px, py = self.place(pos[n][0], pos[n][1])
            depth = 1.0 + 0.20 * (py - self.cy) / max(1, self.ry)
            r = LOOK[n][1] * s * depth
            ang = math.atan2(-(self.cy - py), self.cx - px)                  # Licht kommt von der Sonne
            dim = 0.78 + 0.22 * (depth - 0.8) / 0.4
            if n == "Saturn":
                back, front = self.ring(r)
                img.alpha_composite(back, (int(px - back.width / 2), int(py - back.height / 2)))
            sp = self.planet(n, r, ang, t, min(1.0, dim))
            img.alpha_composite(sp, (int(round(px - sp.width / 2)), int(round(py - sp.height / 2))))
            if n == "Saturn":
                img.alpha_composite(front, (int(px - front.width / 2), int(py - front.height / 2)))
            if n == "Erde":
                earth = (px, py, r)
            elif font and n not in ("Merkur", "Venus"):                        # innen zu eng
                ImageDraw.Draw(img).text((px, py + r + 1.5 * s), n, font=font(6.5 * s, False),
                                         fill=(120, 116, 108), anchor="ma")
        d = ImageDraw.Draw(img)
        if earth:                                                            # Erdmond, 27,3 Tage pro Umlauf
            px, py, r = earth
            ma = 2 * math.pi * (days / 27.32)
            mx, my = px + math.cos(ma) * r * 2.6, py + math.sin(ma) * r * 1.1
            moon = self.planet("Merkur", 1.3 * s, math.atan2(-(self.cy - my), self.cx - mx), 0)
            img.alpha_composite(moon, (int(mx - moon.width / 2), int(my - moon.height / 2)))
            if font:
                d.text((px + r + 5 * s, py - 1 * s), "Erde", font=font(8 * s), fill=(150, 185, 255), anchor="lm")
        if font:
            names = ["Januar", "Februar", "März", "April", "Mai", "Juni", "Juli", "August", "September",
                     "Oktober", "November", "Dezember"]
            mtxt = "%s %d" % (names[sim.month - 1], sim.year)
            fm = font(10.5 * s)
            d.text((2 * s, H - 2 * s), mtxt, font=fm, fill=(220, 185, 110), anchor="ld")
            d.text((W - 2 * s, 1 * s), "Zeitraffer ab 1. %s" % names[start.month - 1],
                   font=font(7 * s, False), fill=(95, 95, 105), anchor="ra")
            # was es in diesem Monat Besonderes gibt: das anstehende Ereignis hell, die uebrigen gedimmt dahinter
            cur_items = sorted([h for h in hls if (h[0], h[1]) == cur], key=lambda h: h[2])
            if cur_items:
                pick = next((h for h in cur_items if h[7] >= days - 2), cur_items[-1])
                fh = font(8 * s)
                x = 2 * s + d.textlength(mtxt, font=fm) + 9 * s
                for h in [pick] + [h for h in cur_items if h is not pick]:
                    col = self.hl_color(h[3], h[4])
                    if h is not pick:
                        col = tuple(int(c * 0.55) for c in col)
                    tw = d.textlength(h[5], font=fh)
                    if x + tw > W - 2 * s:
                        break
                    d.ellipse([x - 5 * s, H - 7.4 * s, x - 2 * s, H - 4.4 * s], fill=col)
                    d.text((x, H - 2.6 * s), h[5], font=fh, fill=col, anchor="ld")
                    x += tw + 10 * s
        return img

    def planet_sun_core(self):
        if getattr(self, "_core", None) is None:
            s = self.s
            R = int(5.2 * s * SS)
            big = Image.new("RGBA", (2 * R + 2, 2 * R + 2), (0, 0, 0, 0))
            d = ImageDraw.Draw(big)
            for i in range(R, 0, -1):
                f = i / R
                d.ellipse([R + 1 - i, R + 1 - i, R + 1 + i, R + 1 + i],
                          fill=(255, int(205 + 45 * (1 - f)), int(110 + 130 * (1 - f) ** 1.5), 255))
            self._core = big.resize(((2 * R + 2) // SS, (2 * R + 2) // SS), Image.LANCZOS)
        return self._core
