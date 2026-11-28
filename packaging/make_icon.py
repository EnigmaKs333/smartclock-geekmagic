"""Erzeugt assets\\smartclock.ico (gleiches Motiv wie in der Studio-App), falls es fehlt."""
import os
from PIL import Image, ImageDraw

ROOT = os.path.dirname(os.path.dirname(os.path.abspath(__file__)))
ICON = os.path.join(ROOT, "assets", "smartclock.ico")
if not os.path.exists(ICON):
    os.makedirs(os.path.dirname(ICON), exist_ok=True)
    img = Image.new("RGBA", (256, 256), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    d.rounded_rectangle((8, 8, 248, 248), radius=52, fill=(13, 13, 16, 255))
    d.ellipse((40, 40, 216, 216), outline=(212, 162, 76, 255), width=16)
    d.line((128, 128, 128, 72), fill=(236, 236, 240, 255), width=14)
    d.line((128, 128, 168, 150), fill=(212, 162, 76, 255), width=12)
    d.ellipse((116, 116, 140, 140), fill=(236, 236, 240, 255))
    img.save(ICON, sizes=[(16, 16), (32, 32), (48, 48), (64, 64), (128, 128), (256, 256)])
print("Icon:", ICON)
