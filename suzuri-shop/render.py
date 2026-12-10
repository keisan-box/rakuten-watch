"""phrases.json から SUZURI 用のデザイン画像（3000x3000 透過PNG）を作る。

使い方: python render.py            … 未作成のものだけ作る
        python render.py --all      … 全部作り直す
        python render.py --preview  … 一覧画像 preview.png も作る
"""
import json
import sys
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent
FONTS = ROOT / "fonts"
OUT = ROOT / "designs"
SIZE = 3000
INK = (24, 24, 24, 255)

F_DELA = str(FONTS / "DelaGothicOne.ttf")
F_DOT = str(FONTS / "DotGothic16.ttf")
F_MARU = str(FONTS / "ZenMaruGothic-Black.ttf")

ROTATE_IN_TATE = set("ー－-〜~")


def font(path, size):
    return ImageFont.truetype(path, size)


def fit_size(path, lines, max_w, max_h, gap=0.12, start=1600):
    """横書きの複数行が max_w x max_h に収まる最大フォントサイズ。"""
    s = start
    while s > 20:
        f = font(path, s)
        ws = [f.getbbox(l)[2] - f.getbbox(l)[0] for l in lines]
        h = s * len(lines) + s * gap * (len(lines) - 1)
        if max(ws) <= max_w and h <= max_h:
            return s
        s = int(s * 0.95)
    return s


def draw_lines_center(d, path, lines, size, cx, cy, gap=0.12):
    f = font(path, size)
    total = size * len(lines) + size * gap * (len(lines) - 1)
    y = cy - total / 2
    for l in lines:
        d.text((cx, y + size / 2), l, font=f, fill=INK, anchor="mm")
        y += size * (1 + gap)


def draw_en(d, text, cy, max_w=2400, path=F_DELA):
    s = fit_size(path, [text], max_w, 220, start=200)
    d.text((SIZE / 2, cy), text, font=font(path, s), fill=INK, anchor="mm")


def style_yoko(p):
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    s = fit_size(F_DELA, p["lines"], 2700, 2200)
    draw_lines_center(d, F_DELA, p["lines"], s, SIZE / 2, SIZE / 2 - 150)
    draw_en(d, p["en"], SIZE - 330)
    return img


def tate_columns(p):
    cols = p["lines"]
    if len(cols) == 1 and len(cols[0]) > 5:
        t = cols[0]
        k = (len(t) + 1) // 2
        cols = [t[:k], t[k:]]
    return cols


def style_tate(p):
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    cols = tate_columns(p)
    n = max(len(c) for c in cols)
    avail_h = 2500
    s = min(int(avail_h / (n * 1.04)), 1500, int(2600 / (len(cols) * 1.15)))
    f = font(F_DELA, s)
    pitch_x = s * 1.15
    # 縦書きは右の列から読む
    x_centers = [SIZE / 2 + (len(cols) - 1) / 2 * pitch_x - i * pitch_x for i in range(len(cols))]
    for col, cx in zip(cols, x_centers):
        total = s * n * 1.04
        y = (SIZE - 420 - total) / 2 + 60
        for ch in col:
            tile = Image.new("RGBA", (int(s * 1.3), int(s * 1.3)), (0, 0, 0, 0))
            td = ImageDraw.Draw(tile)
            td.text((tile.width / 2, tile.height / 2), ch, font=f, fill=INK, anchor="mm")
            if ch in ROTATE_IN_TATE:
                tile = tile.rotate(-90)
            img.alpha_composite(tile, (int(cx - tile.width / 2), int(y + s / 2 - tile.height / 2)))
            y += s * 1.04
    d = ImageDraw.Draw(img)
    draw_en(d, p["en"], SIZE - 260, max_w=2200)
    return img


def style_hanko(p):
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 260
    d.rounded_rectangle((m, m + 200, SIZE - m, SIZE - m - 200), radius=260, outline=INK, width=90)
    d.rounded_rectangle((m + 150, m + 350, SIZE - m - 150, SIZE - m - 350), radius=170, outline=INK, width=30)
    s = fit_size(F_MARU, p["lines"], 1950, 1300)
    draw_lines_center(d, F_MARU, p["lines"], s, SIZE / 2, SIZE / 2 - 90, gap=0.08)
    draw_en(d, p["en"], SIZE - m - 520, max_w=1700, path=F_MARU)
    return img


def style_dot(p):
    img = Image.new("RGBA", (SIZE, SIZE), (0, 0, 0, 0))
    d = ImageDraw.Draw(img)
    m = 230
    top, bottom = 520, SIZE - 520
    d.rectangle((m, top, SIZE - m, bottom), outline=INK, width=60)
    d.rectangle((m + 110, top + 110, SIZE - m - 110, bottom - 110), outline=INK, width=24)
    s = fit_size(F_DOT, p["lines"], 2100, 1200)
    draw_lines_center(d, F_DOT, p["lines"], s, SIZE / 2, SIZE / 2 - 120, gap=0.15)
    # 下部のゲージ（ドット風）
    gx0, gy = m + 330, bottom - 380
    cells = 10
    cw = (SIZE - 2 * gx0) / cells
    for i in range(cells):
        x = gx0 + i * cw
        box = (x + 14, gy, x + cw - 14, gy + 120)
        if i == 0:
            d.rectangle(box, fill=INK)
        else:
            d.rectangle(box, outline=INK, width=18)
    draw_en(d, "> " + p["en"], top - 230, max_w=2400, path=F_DOT)
    return img


STYLES = {"yoko": style_yoko, "tate": style_tate, "hanko": style_hanko, "dot": style_dot}


def render(p):
    return STYLES[p["style"]](p)


def make_preview(phrases):
    cols = 10
    cell = 300
    rows = (len(phrases) + cols - 1) // cols
    sheet = Image.new("RGB", (cols * cell, rows * cell), (250, 248, 243))
    for i, p in enumerate(phrases):
        im = Image.open(OUT / f"{p['id']}.png").resize((cell - 20, cell - 20))
        sheet.paste(im, ((i % cols) * cell + 10, (i // cols) * cell + 10), im)
    sheet.save(ROOT / "preview.png")


def main():
    phrases = json.loads((ROOT / "phrases.json").read_text(encoding="utf-8"))
    OUT.mkdir(exist_ok=True)
    redo = "--all" in sys.argv
    made = 0
    for p in phrases:
        path = OUT / f"{p['id']}.png"
        if path.exists() and not redo:
            continue
        render(p).save(path, optimize=True)
        made += 1
    print(f"rendered {made} designs")
    if "--preview" in sys.argv:
        make_preview(phrases)


if __name__ == "__main__":
    main()
