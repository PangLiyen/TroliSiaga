"""Draws prop label sheets with a location marker. For testing and the demo only."""
import cv2
from PIL import Image, ImageDraw, ImageFont

from .config import Config

WIDTH, HEIGHT = 1240, 1754  # A4 at 150 dpi
COLUMNS, LABEL_W, LABEL_H = 3, 375, 180
PER_SHEET = 21  # a whole drawer must fit in one photo


def sheet(cfg: Config, location: str, drawer: str, labels: list[dict]) -> Image.Image:
    """labels: [{name, strength, lot, expiry}] as printed text. At most PER_SHEET."""
    if len(labels) > PER_SHEET:
        raise ValueError(f"at most {PER_SHEET} labels per sheet")
    page = Image.new("RGB", (WIDTH, HEIGHT), "white")
    draw = ImageDraw.Draw(page)
    big, small, tiny = (ImageFont.load_default(size=s) for s in (36, 28, 18))
    marker = cv2.aruco.generateImageMarker(
        cv2.aruco.getPredefinedDictionary(cv2.aruco.DICT_4X4_50),
        cfg.locations[location]["drawers"][drawer]["marker"], 200)
    page.paste(Image.fromarray(marker), (60, 50))
    draw.text((300, 100), f"{cfg.locations[location]['name']} / drawer {drawer}",
              font=big, fill="black")
    draw.text((300, 170), "TroliSiaga prop sheet - NOT A MEDICINE", font=small, fill="black")
    for n, label in enumerate(labels):
        x = 30 + (n % COLUMNS) * (LABEL_W + 28)
        y = 280 + (n // COLUMNS) * (LABEL_H + 22)
        draw.rectangle((x, y, x + LABEL_W, y + LABEL_H), outline="black", width=3)
        draw.text((x + 18, y + 10), label["name"], font=big, fill="black")
        draw.text((x + 18, y + 58), label["strength"], font=small, fill="black")
        draw.text((x + 18, y + 96), f"LOT {label['lot']}", font=small, fill="black")
        draw.text((x + 18, y + 134), f"EXP {label['expiry']}", font=small, fill="black")
        draw.text((x + 250, y + 62), "PROP", font=tiny, fill="gray")
    return page
