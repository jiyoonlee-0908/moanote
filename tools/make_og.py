#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""모아노트 OpenGraph 대표 이미지(1200x630) 생성 스크립트.
사용: python3 tools/make_og.py
결과: assets/og-cover.png
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFilter, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "og-cover.png"
FONT_CANDIDATES = [
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    "/workspace/downloads/threads-deals/work_spinner/fonts/NotoSansKR-var.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "C:/Windows/Fonts/malgun.ttf",
]


def pick_font(size: int) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            return ImageFont.truetype(p, size)
    return ImageFont.load_default()


def rounded(draw, box, radius, fill):
    draw.rounded_rectangle(box, radius=radius, fill=fill)


def main() -> None:
    W, H = 1200, 630
    img = Image.new("RGB", (W, H), "#0a1b30")
    d = ImageDraw.Draw(img)

    # background gradient (vertical)
    for y in range(H):
        t = y / H
        r = int(10 + (18 - 10) * t)
        g = int(27 + (52 - 27) * t)
        b = int(48 + (88 - 48) * t)
        d.line([(0, y), (W, y)], fill=(r, g, b))

    # mint / blue glows
    glow = Image.new("RGBA", (W, H), (0, 0, 0, 0))
    gd = ImageDraw.Draw(glow)
    gd.ellipse((760, -220, 1420, 360), fill=(15, 184, 154, 150))
    gd.ellipse((-260, 320, 420, 900), fill=(44, 98, 214, 120))
    glow = glow.filter(ImageFilter.GaussianBlur(90))
    img = Image.alpha_composite(img.convert("RGBA"), glow).convert("RGB")
    d = ImageDraw.Draw(img)

    # dotted texture (top-left)
    for gx in range(40, 620, 22):
        for gy in range(40, 380, 22):
            alpha = max(0, 1 - ((gx - 40) / 600 + (gy - 40) / 420) / 1.6)
            if alpha > 0.05:
                c = int(255 * 0.16 * alpha + 0)
                d.ellipse((gx, gy, gx + 3, gy + 3), fill=(10 + c, 30 + c, 52 + c))

    # --- brand mark + name
    rounded(d, (72, 64, 136, 128), 18, "#173a63")
    rounded(d, (86, 76, 122, 116), 7, "#ffffff")
    rounded(d, (86, 80, 96, 116), 5, "#4FE3C8")
    d.ellipse((100, 88, 107, 95), fill="#0E2440")
    d.ellipse((110, 88, 117, 95), fill="#0E2440")
    d.rounded_rectangle((99, 101, 116, 105), radius=2, fill="#0E2440")
    d.rounded_rectangle((99, 108, 110, 112), radius=2, fill="#5b7690")

    f_brand = pick_font(46)
    f_sub = pick_font(24)
    d.text((156, 62), "모아노트", font=f_brand, fill="#ffffff", stroke_width=1, stroke_fill="#ffffff")
    d.text((158, 116), "MoaNote · 전국 공고 모음", font=f_sub, fill="#9fe9dc")

    # --- headline
    f_h1 = pick_font(76)
    f_h2 = pick_font(40)
    d.text((72, 196), "전국 체험단·예약 오픈·", font=f_h1, fill="#ffffff", stroke_width=1, stroke_fill="#ffffff")
    d.text((72, 286), "지원금·핫딜 한눈에", font=f_h1, fill="#5eead4", stroke_width=1, stroke_fill="#5eead4")
    d.text((74, 392), "박물관·과학관 예약 오픈 규칙까지 요약해서 모았어요", font=f_h2, fill="#cfdff0")

    # --- chips
    chips = ["체험단", "예약 오픈", "지원금·청약", "핫딜", "아이랑 나들이"]
    f_chip = pick_font(26)
    x = 72
    y = 482
    for i, c in enumerate(chips):
        tw = d.textlength(c, font=f_chip)
        w = int(tw) + 44
        fill = (23, 58, 99) if i != 1 else (15, 184, 154)
        rounded(d, (x, y, x + w, y + 56), 28, fill)
        tc = "#ffffff" if i == 1 else "#dbe9f6"
        d.text((x + 22, y + 11), c, font=f_chip, fill=tc)
        x += w + 14

    # --- bottom line
    f_foot = pick_font(24)
    d.text((72, 566), "2026-12-21 기준 · 전국 17개 시·도 필터 · data/items.json + llms.txt", font=f_foot, fill="#8fa9c2")

    OUT.parent.mkdir(parents=True, exist_ok=True)
    img.save(OUT, "PNG", optimize=True)
    print("saved", OUT)


if __name__ == "__main__":
    main()
