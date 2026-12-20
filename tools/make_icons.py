"""ホーム画面用アイコン（PNG）を作る。python tools/make_icons.py"""
from pathlib import Path
from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
FONT = next(p for p in ["C:/Windows/Fonts/yumindb.ttf", "C:/Windows/Fonts/yumin.ttf", "C:/Windows/Fonts/msmincho.ttc"] if Path(p).exists())


def icon(size, path, rounded):
    img = Image.new("RGBA", (size, size), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    bg = (122, 30, 38, 255)  # えんじ色
    if rounded:
        d.rounded_rectangle([0, 0, size - 1, size - 1], radius=int(size * 0.22), fill=bg)
    else:
        d.rectangle([0, 0, size, size], fill=bg)  # iPhone は自分で角を丸める
    f = ImageFont.truetype(FONT, int(size * 0.36))
    text = "六法"
    w = d.textlength(text, font=f)
    d.text(((size - w) / 2, size * 0.30), text, font=f, fill=(250, 244, 230, 255))
    d.line([(size * 0.2, size * 0.75), (size * 0.8, size * 0.75)], fill=(250, 244, 230, 160), width=max(2, size // 90))
    img.save(path)


icon(192, ROOT / "app" / "icon-192.png", True)
icon(512, ROOT / "app" / "icon-512.png", True)
icon(180, ROOT / "app" / "apple-touch-icon.png", False)
print("ok", FONT)
