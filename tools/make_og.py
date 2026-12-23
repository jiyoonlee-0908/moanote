#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""모아노트 OpenGraph 대표 이미지(1200x630) — Fresh Veggie 리디자인.
사용: python3 tools/make_og.py
결과: assets/og-cover.png

디자인: 따뜻한 미색(#FAFBF8) 바탕 + 연잎색(#EEF5EE) 라운드 패널 + 1px #DDE5DA 테두리,
시금치 그린(#2D6A4F) + 당근 오렌지(#E07A3F) 포인트. 3배 슈퍼샘플링 후 LANCZOS 축소로
한글 타이포그래피와 둥근 모서리를 또렷하게 렌더한다.
"""
from pathlib import Path

from PIL import Image, ImageDraw, ImageFont

ROOT = Path(__file__).resolve().parent.parent
OUT = ROOT / "assets" / "og-cover.png"
FONT_CANDIDATES = [
    "/workspace/downloads/threads-deals/work_spinner/fonts/NotoSansKR-var.ttf",
    "/usr/share/fonts/pickle-hwp/NotoSansCJKkr-Regular.ttf",
    "/System/Library/Fonts/AppleSDGothicNeo.ttc",
    "C:/Windows/Fonts/malgun.ttf",
]

# ---- palette (styles.css Fresh Veggie tokens) ----
BG = "#FAFBF8"
PANEL = "#EEF5EE"
BORDER = "#DDE5DA"
LINE2 = "#E8EEE5"
GREEN = "#2D6A4F"
GREEN_DARK = "#245A42"
GREEN_MID = "#40916C"
GREEN_LINE = "#B9D0C1"
CARROT = "#E07A3F"
INK = "#1F2A22"
INK2 = "#546158"
MUTED = "#728076"
SURF2 = "#F3F6F1"
WHITE = "#FFFFFF"

S = 3  # supersample factor
W, H = 1200, 630


def font(size: int, weight: int = 500) -> ImageFont.FreeTypeFont:
    for p in FONT_CANDIDATES:
        if Path(p).exists():
            f = ImageFont.truetype(p, size * S)
            try:
                f.set_variation_by_axes([weight])
            except Exception:
                pass
            return f
    return ImageFont.load_default()


def sc(v):
    return int(round(v * S))


def box(x1, y1, x2, y2):
    return [sc(x1), sc(y1), sc(x2), sc(y2)]


def rounded(d, x1, y1, x2, y2, r, fill=None, outline=None, width=1):
    d.rounded_rectangle(box(x1, y1, x2, y2), radius=sc(r), fill=fill,
                        outline=outline, width=max(1, sc(width)))


def text(d, x, y, s, f, fill, anchor="la"):
    d.text((sc(x), sc(y)), s, font=f, fill=fill, anchor=anchor)


def text_w(d, s, f):
    return d.textlength(s, font=f) / S


def cubic(p0, p1, p2, p3, n=48):
    pts = []
    for i in range(n + 1):
        t = i / n
        u = 1 - t
        x = u**3 * p0[0] + 3 * u * u * t * p1[0] + 3 * u * t * t * p2[0] + t**3 * p3[0]
        y = u**3 * p0[1] + 3 * u * u * t * p1[1] + 3 * u * t * t * p2[1] + t**3 * p3[1]
        pts.append((x, y))
    return pts


def draw_sprout_mark(img, x, y, size, radius=None, tile=GREEN):
    """favicon.svg의 새싹 마크(64x64 viewBox)를 size 크기로 그린다."""
    k = size / 64.0
    r = int(round(size * (16 / 64.0) if radius is None else radius))
    # green rounded tile on RGBA overlay for clean antialiasing
    ov = Image.new("RGBA", img.size, (0, 0, 0, 0))
    od = ImageDraw.Draw(ov)
    od.rounded_rectangle([sc(x), sc(y), sc(x + size), sc(y + size)], radius=sc(r), fill=tile)

    def P(px, py):
        return ((x + px * k) * S, (y + py * k) * S)

    # stem (M32 50V30, stroke #fff width 5 round cap)
    p1, p2 = P(32, 50), P(32, 30)
    od.line([p1, p2], fill=(255, 255, 255, 255), width=max(1, int(round(5 * k * S))))
    rr = (5 * k * S) / 2.0
    for px, py in (p1, p2):
        od.ellipse([px - rr, py - rr, px + rr, py + rr], fill=(255, 255, 255, 255))

    # top-right leaf: M32 31c0-11 7.5-17.5 18.5-17.5C50.5 24.5 43 31 32 31Z
    leaf1 = (cubic(P(32, 31), P(32, 20), P(39.5, 13.5), P(50.5, 13.5))
             + cubic(P(50.5, 13.5), P(50.5, 24.5), P(43, 31), P(32, 31)))
    od.polygon(leaf1, fill=(255, 255, 255, 255))

    # bottom-left leaf: M32 39c0-7.8-5.6-13-14.5-13c0 7.8 5.4 13 14.5 13Z
    leaf2 = (cubic(P(32, 39), P(32, 31.2), P(26.4, 26), P(17.5, 26))
             + cubic(P(17.5, 26), P(17.5, 33.8), P(22.9, 39), P(32, 39)))
    od.polygon(leaf2, fill=(255, 255, 255, int(255 * 0.82)))

    img.alpha_composite(ov)


def main() -> None:
    img = Image.new("RGBA", (W * S, H * S), BG)
    d = ImageDraw.Draw(img)

    # ---- outer frame: 1px #DDE5DA rounded border on warm off-white ----
    rounded(d, 24, 24, 1176, 606, 32, fill=BG, outline=BORDER, width=1)

    # ---- subtle #EEF5EE rounded accent panel (right) ----
    rounded(d, 884, 64, 1152, 566, 30, fill=PANEL, outline=BORDER, width=1)

    # giant sprout mark inside panel
    tile = 156
    tx = (884 + 1152) / 2 - tile / 2
    ty = 188
    draw_sprout_mark(img, tx, ty, tile, radius=36)
    d = ImageDraw.Draw(img)

    # tiny carrot dot on the top-right corner of the tile
    cx, cy, cr = tx + tile - 6, ty + 6, 11
    d.ellipse(box(cx - cr - 4, cy - cr - 4, cx + cr + 4, cy + cr + 4), fill=PANEL)
    d.ellipse(box(cx - cr, cy - cr, cx + cr, cy + cr), fill=CARROT)

    f_panel_brand = font(30, 800)
    f_panel_cap = font(20, 500)
    text(d, 1018, 384, "MoaNote", f_panel_brand, GREEN, anchor="mm")
    text(d, 1018, 424, "전국 공고 모음", f_panel_cap, MUTED, anchor="mm")

    # ---- top badge pill: green #2D6A4F pill, #EEF5EE text + carrot dot ----
    badge_txt = "전국 17개 시·도 · 매일 오전 7시 업데이트"
    f_badge = font(22, 600)
    tw = text_w(d, badge_txt, f_badge)
    bx, by, bh = 84, 80, 48
    dot_r = 6
    pad_l, dot_gap, pad_r = 24, 12, 26
    bw = pad_l + dot_r * 2 + dot_gap + tw + pad_r
    rounded(d, bx, by, bx + bw, by + bh, bh / 2, fill=GREEN)
    d.ellipse(box(bx + pad_l, by + bh / 2 - dot_r, bx + pad_l + dot_r * 2, by + bh / 2 + dot_r), fill=CARROT)
    text(d, bx + pad_l + dot_r * 2 + dot_gap, by + bh / 2, badge_txt, f_badge, PANEL, anchor="lm")

    # ---- brand row: big sprout logo mark + 모아노트 ----
    tile2 = 112
    draw_sprout_mark(img, 84, 164, tile2, radius=28)
    d = ImageDraw.Draw(img)
    f_brand = font(92, 800)
    text(d, 218, 164 + tile2 / 2 + 2, "모아노트", f_brand, INK, anchor="lm")

    # ---- subtitle: 전국 체험단 · 지원금 · 예약 오픈 · 아이랑 나들이 ----
    parts = ["전국 체험단", "지원금", "예약 오픈", "아이랑 나들이"]
    f_sub = font(34, 600)
    x = 84
    sub_y = 332
    for i, p in enumerate(parts):
        text(d, x, sub_y, p, f_sub, GREEN_DARK, anchor="la")
        x += text_w(d, p, f_sub)
        if i < len(parts) - 1:
            x += 12
            text(d, x, sub_y, "·", f_sub, CARROT, anchor="la")
            x += text_w(d, "·", f_sub) + 12

    # ---- stat strip: 3 crisp pills on #F3F6F1 ----
    stats = [("254건+", "실시간 공고"), ("17개 시·도", "전국"), ("moanote.site", None)]
    f_num = font(28, 800)
    f_lbl = font(21, 500)
    pill_h = 64
    py = 408
    gap = 14
    px = 84
    for i, (big, small) in enumerate(stats):
        big_fill = GREEN if i < 2 else INK
        inner = text_w(d, big, f_num)
        if small:
            inner += 10 + text_w(d, small, f_lbl)
        pw = 24 + inner + 24
        rounded(d, px, py, px + pw, py + pill_h, pill_h / 2, fill=SURF2, outline=BORDER, width=1)
        cy = py + pill_h / 2
        text(d, px + 24, cy, big, f_num, big_fill, anchor="lm")
        if small:
            text(d, px + 24 + text_w(d, big, f_num) + 10, cy + 1, small, f_lbl, INK2, anchor="lm")
        px += pw + gap

    # ---- bottom subtle line ----
    f_foot = font(21, 500)
    fy = 528
    seg1 = "원본 공식 링크만 연결 · 광고성 중간 사이트 "
    seg2 = "0건"
    text(d, 84, fy, seg1, f_foot, MUTED, anchor="la")
    text(d, 84 + text_w(d, seg1, f_foot), fy, seg2, font(21, 700), GREEN, anchor="la")

    out = img.convert("RGB").resize((W, H), Image.LANCZOS)
    OUT.parent.mkdir(parents=True, exist_ok=True)
    out.save(OUT, "PNG", optimize=True)
    print("saved", OUT, out.size)


if __name__ == "__main__":
    main()
