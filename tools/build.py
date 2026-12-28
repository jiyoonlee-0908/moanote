#!/usr/bin/env python3
# -*- coding: utf-8 -*-
"""
모아노트 (MoaNote) 정적 사이트 빌드 스크립트
================================================
사용법:
    python3 tools/build.py
    python3 tools/build.py --base https://moanote.pages.dev

읽는 파일:
    config.js                 사이트 이름·문의 메일·애드센스 설정
    data/items.json           공고 데이터 (여기만 고치면 됨)
    tools/index.template.html
    tools/about.template.html
    tools/privacy.template.html
    tools/terms.template.html
    tools/safety.template.html

만들어 주는 파일:
    index.html   about.html   privacy.html   terms.html   safety.html
    data/items.js  (file:// 로 index.html 을 바로 열어도 필터가 동작하도록 JSON 복제본)
    llms.txt   robots.txt   sitemap.xml

외부 패키지 없이 파이썬 표준 라이브러리만 사용합니다.
"""
from __future__ import annotations

import argparse
import html
import json
import re
import sys
from collections import Counter
from datetime import date
from pathlib import Path
from urllib.parse import quote

ROOT = Path(__file__).resolve().parent.parent
TOOLS = ROOT / "tools"

CAT_CLASS = {
    "체험단": "cat-exp",
    "예약 오픈": "cat-book",
    "지원금": "cat-sub",
    "청약": "cat-housing",
    "핫딜": "cat-deal",
    "아이랑 나들이": "cat-kids",
    # data/items.json 원본 분류(지원금·청약)도 그대로 받아 둔다.
    "지원금·청약": "cat-sub",
}
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
STATIC_CARD_LIMIT = 24  # 첫 화면에 정적으로 넣는 카드 수 (app.js "더 보기"와 동일)


# ----------------------------------------------------------------------------- utils
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


# ----------------------------------------------------------------------------- clean URL 정리
# Cloudflare Pages/Workers 는 clean URL 이 켜져 있어 *.html 주소를 확장자 없는 주소로 307 리디렉트한다.
#   https://moanote.site/about.html → 307 → https://moanote.site/about
# 따라서 canonical·og:url·JSON-LD·sitemap·llms.txt·내부 링크는 모두 리디렉트 없이 200 으로 끝나는
# 확장자 없는 최종 주소로 쓴다. 빌드 결과물 전체에 clean_site_urls() 를 마지막에 한 번 더 적용해
# 템플릿·build.py·guides.json 어디에서 .html 링크가 들어와도 결과물에 남지 않게 한다.
# (실제 파일 이름은 그대로 about.html·guide/<slug>.html 이고, Cloudflare 가 /about·/guide/<slug> 로 서빙한다.)
KEEP_HTML_FILES = {"google67530b80a4963ddf.html"}


def _clean_path(path: str) -> str:
    if not path.endswith(".html"):
        return path
    name = path.rsplit("/", 1)[-1]
    if name in KEEP_HTML_FILES:
        return path
    if name == "index.html":
        prefix = path[: -len("index.html")]
        return prefix or "./"
    return path[: -len(".html")]


def _site_hosts(base: str) -> tuple:
    hosts = {"moanote.site", "moanote.pages.dev", "moanote.dayinj.workers.dev"}
    m = re.match(r"^https?://([^/]+)", base or "")
    if m:
        hosts.add(m.group(1).lower())
    return tuple(sorted(hosts))


def clean_url_token(u: str, base: str) -> str:
    """내부(모아노트) URL 하나를 최종 200 주소로 정리한다. 외부 URL·앵커·mailto 등은 그대로 둔다."""
    hosts = _site_hosts(base)
    m = re.match(r"^(https?:)?//([^/?#]+)(.*)$", u)
    if m:
        if m.group(2).lower() not in hosts:
            return u
        pm = re.match(r"^([^?#]*)(.*)$", m.group(3), flags=re.S)
        return f"{m.group(1) or ''}//{m.group(2)}" + _clean_path(pm.group(1)) + pm.group(2)
    if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", u) or u.startswith("#") or u.startswith("//"):
        return u
    pm = re.match(r"^([^?#]*)(.*)$", u, flags=re.S)
    path = pm.group(1)
    if not path.endswith(".html"):
        return u
    return _clean_path(path) + pm.group(2)


def clean_site_urls(text: str, base: str) -> str:
    """HTML·XML·txt 안의 내부 .html URL 을 확장자 없는 최종 주소로 바꾼다."""
    def _attr(m: re.Match) -> str:
        return m.group(1) + clean_url_token(m.group(2), base) + m.group(3)

    text = re.sub(r"(\b(?:href|src)=[\"'])([^\"']+)([\"'])", _attr, text)
    text = re.sub(r"(\bcontent=[\"'])([^\"']+)([\"'])", _attr, text)
    text = re.sub(r"https?://[^\s\"'<>()\\]+", lambda m: clean_url_token(m.group(0), base), text)
    return text


def residual_internal_html(text: str, base: str) -> list:
    """정리 후에도 남은 내부 .html URL (검증용). 외부 URL 은 제외."""
    hosts = _site_hosts(base)
    left = []
    for m in re.finditer(r"[^\s\"'<>()\\]*\.html(?:[?#][^\s\"'<>()\\]*)?", text):
        tok = m.group(0)
        if tok.rsplit("/", 1)[-1].split("?", 1)[0].split("#", 1)[0] in KEEP_HTML_FILES:
            continue
        mm = re.match(r"^(https?:)?//([^/?#]+)", tok)
        if mm:
            if mm.group(2).lower() in hosts:
                left.append(tok)
            continue
        if re.match(r"^[a-zA-Z][a-zA-Z0-9+.-]*:", tok):
            continue
        left.append(tok)
    return left


def load_config() -> dict:
    raw = (ROOT / "config.js").read_text(encoding="utf-8")
    m = re.search(r"window\.MOA_CONFIG\s*=\s*(\{.*\})\s*;", raw, re.S)
    if not m:
        sys.exit("config.js 에서 window.MOA_CONFIG = { ... }; 를 찾지 못했습니다.")
    return json.loads(m.group(1))


def load_items() -> dict:
    return json.loads((ROOT / "data" / "items.json").read_text(encoding="utf-8"))


def parse_ymd(s: str) -> date:
    y, m, d = (int(x) for x in s.split("-"))
    return date(y, m, d)


def deadline_label(s: str) -> str:
    d = parse_ymd(s)
    return f"{d.month:02d}.{d.day:02d}({WEEKDAYS[d.weekday()]})"


def dday_info(item: dict, as_of: date, urgent_days: int) -> dict:
    """실제 마감일(deadline)이 있는 항목만 D-day 계산.
    0~3일 남음 = '마감 임박' 빨간 강조, 4~7일 남음 = 따뜻한 호박색 D-N."""
    if item.get("deadline"):
        d = (parse_ymd(item["deadline"]) - as_of).days
        if d < 0:
            return {"cls": "ended", "label": "마감", "ended": True}
        if d == 0:
            return {"cls": "urgent", "label": "마감 임박 · D-DAY"}
        if d <= 3:
            return {"cls": "urgent", "label": f"마감 임박 · D-{d}"}
        if d <= urgent_days:
            return {"cls": "soon", "label": f"D-{d}"}
        return {"cls": "normal", "label": f"D-{d}"}
    return {"cls": "none", "label": item.get("statusLabel") or "상시"}


def ratio_info(comp: dict | None):
    if not comp or not comp.get("capacity"):
        return None
    if comp.get("applicants") is None:
        return {"text": f"{comp['capacity']}명 모집", "sub": "신청자 비공개", "cls": "mid"}
    r = comp["applicants"] / comp["capacity"]
    if r >= 1:
        txt = str(round(r * 10) / 10)
    else:
        v = round(r, 2)
        txt = str(int(v)) if v == int(v) else str(v)
    cls = "low" if r < 1 else ("mid" if r < 5 else "high")
    return {"text": f"{txt}:1", "sub": f"{comp['applicants']}/{comp['capacity']}명", "cls": cls}


# ----------------------------------------------------------------------------- card text cleanup
# 체험단·나들이 카드는 모집·경쟁률·채널·조건·위치 안내가 여러 자리에 겹쳐 들어오기 쉽다.
# 카드에는 '채널 | 경쟁률 | 마감' 한 줄과 꼭 필요한 핵심 포인트만 남기도록 정리한다.
CHANNEL_WORDS = ("인스타그램", "인스타", "릴스", "스토리", "하이라이트", "블로그", "유튜브", "맘카페", "클립", "방문형", "배송형", "뷰티테스터", "올리브영")
_STRIP_WORDS = ("후기", "체험단", "모집", "신청", "온라인")
_DATE_LIKE_RE = re.compile(r"\d{1,2}[./]\d{1,2}|\d+월|\d+년")
_RECRUIT_RE = re.compile(r"(?:모집\s*\d+\s*명|모집\s*기간\s*\d|수집\s*시점\s*표기)")
_KEEP_HINT = ("발표", "당첨", "리뷰 기간", "입주", "금리", "한도", "요금", "접수", "대상", "연령", "운영", "시간", "혜택", "할인", "가격", "제공", "개월", "기간")
_SEG_SPLIT_RE = re.compile(r"\s+·\s+|\s+/\s+")


def _norm_text(value) -> str:
    return re.sub(r"[^0-9a-z가-힣]+", "", ("" if value is None else str(value)).lower())


def _bigrams(text: str) -> list:
    if len(text) < 2:
        return [text] if text else []
    return [text[i:i + 2] for i in range(len(text) - 1)]


def _dice(a: str, b: str) -> float:
    ca, cb = Counter(_bigrams(a)), Counter(_bigrams(b))
    if not ca or not cb:
        return 0.0
    inter = sum((ca & cb).values())
    return 2 * inter / (sum(ca.values()) + sum(cb.values()))


def _coverage(part: str, whole: str) -> float:
    cp, cw = Counter(_bigrams(part)), Counter(_bigrams(whole))
    if not cp:
        return 0.0
    return sum((cp & cw).values()) / sum(cp.values())


def channel_label(item: dict) -> str:
    """카드에 보여 줄 짧은 채널/유형 라벨. 플랫폼 이름이 채널 자리에 온 경우 유형으로 바꾼다."""
    ch = (item.get("channel") or "").strip()
    if item.get("category") in ("체험단", "아이랑 나들이"):
        ch = ch.replace("올리브영 뷰티테스터", "뷰티테스터")
        ch = ch.replace("인스타그램", "인스타")
        ch = ch.replace("인스타 릴스", "릴스")
        ch = re.sub(r"\s*·\s*", "·", ch)
        if (not ch) or ch.endswith("캠페인") or ch == (item.get("provider") or "").strip() or ch == (item.get("sourceName") or "").strip():
            rd = item.get("regionDetail") or ""
            ch = "배송형" if ("온라인" in rd or "배송" in rd) else "방문형"
    return ch


def card_highlights(item: dict) -> list:
    """카드용 핵심 포인트. 모집·경쟁률·채널·조건·위치·안내문과 겹치는 줄은 덜어낸다."""
    highlights = item.get("highlights") or []
    if item.get("category") not in ("체험단", "아이랑 나들이"):
        return list(highlights)
    chn = _norm_text(channel_label(item))
    condn = _norm_text(item.get("condition"))
    noten = _norm_text(item.get("note"))
    regn = _norm_text(item.get("region"))
    rdn = _norm_text(item.get("regionDetail"))
    out = []
    for h in highlights:
        s = (h or "").strip()
        if not s or _RECRUIT_RE.search(s):
            continue
        kept = []
        for seg in (x.strip() for x in _SEG_SPLIT_RE.split(s)):
            if not seg:
                continue
            n = _norm_text(seg)
            if not n or _RECRUIT_RE.search(seg):
                continue
            if noten and (noten.startswith(n) or n.startswith(noten) or _dice(n, noten) >= 0.5):
                continue
            if condn and (n in condn or condn in n or _dice(n, condn) >= 0.5 or _coverage(condn, n) >= 0.6):
                continue
            if any(w in seg for w in CHANNEL_WORDS) and not _DATE_LIKE_RE.search(seg) and not any(k in seg for k in _KEEP_HINT):
                residual = n
                for w in [chn] + [_norm_text(x) for x in CHANNEL_WORDS] + [_norm_text(x) for x in _STRIP_WORDS]:
                    if w:
                        residual = residual.replace(w, "")
                if len(residual) <= 6:
                    continue
            if regn and regn in n:
                residual = n.replace(regn, "")
                if rdn and (residual in rdn or rdn in residual or _dice(residual, rdn) >= 0.6):
                    continue
                if residual == "" or residual in chn or residual in condn or residual == "위치":
                    continue
            if rdn and len(rdn) >= 3 and (n in rdn or rdn in n) and not _DATE_LIKE_RE.search(seg):
                continue
            kept.append(seg)
        if kept:
            joined = " · ".join(kept)
            if joined not in out:
                out.append(joined)
    return out


def is_cheongyak(item: dict) -> bool:
    """청약홈에 올라온 실제 주택 청약·분양 공고만 청약으로 본다.
    (보금자리론·다자녀 감면·전세대출 등 정책·대출은 지원금에 남는다)"""
    if item.get("category") == "청약":
        return True
    ch = (item.get("channel") or "").strip()
    src = (item.get("sourceName") or "").strip()
    return ch.startswith("청약홈") or src.startswith("청약홈")


def tab_of(item: dict) -> str:
    """홈 카테고리 탭에서 보여 줄 분류. data/items.json 의 '지원금·청약'을 지원금/청약으로 나눈다."""
    cat = item.get("category") or ""
    if cat == "청약":
        return "청약"
    if cat == "지원금·청약":
        return "청약" if is_cheongyak(item) else "지원금"
    return cat


def tab_class(item: dict) -> str:
    return CAT_CLASS.get(tab_of(item)) or CAT_CLASS.get(item.get("category", ""), "")


# 홈 '오늘의 공고'에 싣는 탭은 체험단 · 예약 오픈 · 핫딜 세 가지.
# 지원금 · 청약 · 아이랑 나들이는 각각 전용 정리 페이지(허브)에서 지역별로 보여준다.
HOME_TABS = ("체험단", "예약 오픈", "핫딜")


def is_home_item(item: dict) -> bool:
    return tab_of(item) in HOME_TABS


def categories_of(item: dict) -> list:
    out = [tab_of(item)]
    for t in item.get("tags", []) or []:
        if t not in out:
            out.append(t)
    return out


def matches_category(item: dict, cat: str) -> bool:
    if cat == "전체":
        return is_home_item(item)
    if cat in HOME_TABS:
        # 태그가 아니라 대표 분류가 같은 항목만 (아이랑 나들이의 '체험단' 태그 항목은 /kids-weekend 에서)
        return tab_of(item) == cat
    if cat == "청약":
        return is_cheongyak(item)
    if cat == "지원금":
        return item.get("category") in ("지원금·청약", "지원금") and not is_cheongyak(item)
    if cat == "지원금·청약":
        return item.get("category") == "지원금·청약"
    return cat in categories_of(item)


def link_label(item: dict) -> str:
    if item["category"] == "예약 오픈":
        return "공식 페이지"
    if item.get("linkType") == "affiliate":
        return "상품 보기"
    return "원문 보기"


def sort_for_static(items: list, as_of: date) -> list:
    def key(it):
        if it.get("deadline"):
            d = (parse_ymd(it["deadline"]) - as_of).days
            return (0, 1000000 - d if d < 0 else d, it["id"])
        return (1, 0, it["id"])
    return sorted(items, key=lambda it: (key(it)[0], key(it)[1], _neg_date(it.get("listedAt")), it["id"]))


def _neg_date(s: str | None):
    # listedAt 내림차순 정렬용 (문자열을 뒤집는 대신 음수 일련번호)
    if not s:
        return 0
    d = parse_ymd(s)
    return -(d.toordinal())


def noscript_list_html(items: list, as_of: date, urgent_days: int) -> str:
    """JS를 켜지 않은 경우를 위한 전체 공고 목록 (<noscript> 안에 들어감)."""
    rows = []
    for it in sort_for_static(items, as_of):
        d = dday_info(it, as_of, urgent_days)
        status = f"{it['deadline']} ({d['label']})" if it.get("deadline") else (it.get("statusLabel") or "상시")
        rows.append(
            f'        <li><span class="ns-meta">[{esc(it["region"])}·{esc(tab_of(it))}]</span> '
            f'<a href="{esc(it["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(it["title"])}</a> '
            f'<span class="ns-meta">— {esc(it["provider"])} · {esc(status)}</span></li>'
        )
    return "\n".join(rows)


# ----------------------------------------------------------------------------- card covers & 찜(저장)
# 카드마다 같은 비율(16:9)의 커버를 둬서 카드 높이가 줄맞춰 지도록 한다.
# 아이랑 나들이(축제·관광지·캠핑)는 공공데이터 공식 사진(firstimage / firstImageUrl, https 확인)이 있으면
# 실사 사진을, 없거나 사진을 못 불러오면 카테고리 커버를 보여 준다.
# 체험단·예약 오픈·지원금·청약·핫딜은 채소 팔레트 카테고리 커버(저작권·핫링크 안전).
COVER_SPECS = {
    "체험단": ("cat-exp", "체험단",
               '<path d="m12 4.9 2.1 4.3 4.7.7-3.4 3.3.8 4.6-4.2-2.1-4.2 2.1.8-4.6-3.4-3.3 4.7-.7L12 4.9Z"/>'),
    "예약 오픈": ("cat-book", "예약 오픈",
                 '<rect x="4" y="6.6" width="16" height="13.4" rx="2.2"/><path d="M4 10.6h16M8.2 3.8v4M15.8 3.8v4"/><path d="M8.6 14.6h3.2"/>'),
    "지원금": ("cat-sub", "지원금",
              '<circle cx="12" cy="12" r="8"/><path d="m8.3 8.8 3.7 6.6 3.7-6.6M8 11.9h8M8 14.5h8"/>'),
    "청약": ("cat-housing", "청약",
            '<path d="M3.8 11.4 12 4.8l8.2 6.6v7.3a1.1 1.1 0 0 1-1.1 1.1H4.9a1.1 1.1 0 0 1-1.1-1.1v-7.3Z"/><path d="M9.4 19.8v-5.3h5.2v5.3"/>'),
    "핫딜": ("cat-deal", "핫딜",
            '<path d="M12.6 4H20v7.4l-8 8a1.4 1.4 0 0 1-2 0l-5.4-5.4a1.4 1.4 0 0 1 0-2l8-8Z"/><circle cx="15.8" cy="8.2" r="1.2"/>'),
    "아이랑 나들이": ("cat-kids", "아이랑 나들이",
                   '<path d="M12 20.5v-5.4"/><path d="M12 3.9 6.6 11h3.2L6 15.2h12L14.2 11h3.2L12 3.9Z"/>'),
}
SAVE_ICON = ('<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.2 4.9 13.1a4.7 4.7 0 0 1 '
             '6.6-6.7l.5.5.5-.5a4.7 4.7 0 0 1 6.6 6.7L12 20.2Z"/></svg>')


def save_btn_html(item: dict) -> str:
    """카드마다 하나씩 붙는 찜(♡) 버튼. 로그인 없이 브라우저 localStorage(moanote_saved_ids)에 저장된다."""
    title = esc(item.get("title") or "")
    return (
        f'<button type="button" class="save-btn" data-save-id="{esc(item["id"])}" data-save-title="{title}" aria-pressed="false" '
        f'aria-label="찜하기: {title}" title="찜하기">{SAVE_ICON}</button>'
    )


def cover_fallback_html(cls: str, label: str, icon: str) -> str:
    return (
        f'<span class="cover-fallback cover-{cls}" aria-hidden="true">'
        f'<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">{icon}</svg>'
        f'<span class="cover-kind">{esc(label)}</span>'
        '</span>'
    )


def cover_html(item: dict, cat_key: str | None = None, label: str | None = None) -> str:
    key = cat_key or tab_of(item)
    cls, default_label, icon = COVER_SPECS.get(key, COVER_SPECS["체험단"])
    fb = cover_fallback_html(cls, label or default_label, icon)
    photo = ""
    if item.get("image"):
        credit = item.get("imageCredit") or "한국관광공사"
        photo = (
            '<span class="cover-photo">'
            f'<img class="cover-img" src="{esc(item["image"])}" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.parentNode.remove()">'
            f'<span class="cover-credit">사진: {esc(credit)}</span>'
            '</span>'
        )
    return f'<div class="card-cover" data-cover>{fb}{photo}{save_btn_html(item)}</div>'


def card_html(item: dict, as_of: date, urgent_days: int) -> str:
    d = dday_info(item, as_of, urgent_days)
    tags = "".join(
        f'<span class="badge badge-tag">{esc(t)}</span>'
        for t in (item.get("tags") or []) if t != item["category"]
    )
    points = card_highlights(item)
    hi = ""
    if points:
        hi = '<ul class="card-points">' + "".join(f"<li>{esc(h)}</li>" for h in points) + "</ul>"

    if item["category"] == "예약 오픈":
        also = " · ".join(
            f'<a href="{esc(a["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(a["name"])} ↗</a>'
            for a in (item.get("alsoSee") or [])
        )
        detail = f'<small>{esc(item["open_rule_detail"])}</small>' if item.get("open_rule_detail") else ""
        facts = (
            '<dl class="booking-facts">'
            f'<div><dt>예약 오픈 규칙</dt><dd class="rule">{esc(item.get("open_rule") or "공식 페이지에서 확인")}{detail}</dd></div>'
            f'<div><dt>권장 연령</dt><dd>{esc(item.get("age_group") or "공식 안내 참고")}</dd></div>'
            f'<div><dt>요금</dt><dd>{esc(item.get("fee") or "공식 안내 참고")}</dd></div>'
            f'<div><dt>공식 예약</dt><dd><a href="{esc(item.get("official_url") or item["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(item.get("official_url_label") or "공식 예약 페이지")} ↗</a>'
            + (f"<small>{also}</small>" if also else "")
            + "</dd></div></dl>"
        )
    else:
        r = ratio_info(item.get("competition"))
        if item.get("deadline"):
            deadline_cell = f'<time datetime="{esc(item["deadline"])}">{esc(deadline_label(item["deadline"]))}</time>'
            if item.get("deadlineNote"):
                deadline_cell += f'<small title="{esc(item["deadlineNote"])}">{esc(item["deadlineNote"])}</small>'
        else:
            deadline_cell = f'<span class="fact-main">{esc(item.get("statusLabel") or "상시")}</span>'
        if r:
            ratio_cell = f'<strong class="ratio {r["cls"]}">{esc(r["text"])}</strong><small>{esc(r["sub"])}</small>'
        else:
            ratio_cell = '<span class="fact-main">—</span>'
        ch = channel_label(item)
        cond = item.get("condition") or ""
        cond_html = f'<small title="{esc(cond)}">{esc(cond)}</small>' if cond else ""
        channel_title = esc(ch + (f" · {cond}" if cond else ""))
        facts = (
            '<dl class="card-facts">'
            f'<div><dt>채널</dt><dd title="{channel_title}"><span class="fact-main">{esc(ch or "—")}</span>{cond_html}</dd></div>'
            f'<div><dt>경쟁률</dt><dd>{ratio_cell}</dd></div>'
            f'<div><dt>마감</dt><dd>{deadline_cell}</dd></div>'
            "</dl>"
        )

    also_html = ""
    if item["category"] != "예약 오픈" and item.get("alsoSee"):
        links = " · ".join(
            f'<a href="{esc(a["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(a["name"])} ↗</a>'
            for a in item["alsoSee"]
        )
        also_html = f'<p class="card-source">참고: {links}</p>'

    rel = "noopener noreferrer nofollow" + (" sponsored" if item.get("linkType") == "affiliate" else "")
    affiliate_cls = " affiliate" if item.get("linkType") == "affiliate" else ""
    parts = [
        f'<article class="card{" is-ended" if d.get("ended") else ""}" id="item-{esc(item["id"])}" data-id="{esc(item["id"])}" data-save-id="{esc(item["id"])}">',
        cover_html(item),
        '<div class="card-badges">'
        f'<span class="badge badge-region">{esc(item["region"])}</span>'
        f'<span class="badge badge-cat {tab_class(item)}">{esc(tab_of(item))}</span>'
        f"{tags}"
        f'<span class="dday {d["cls"]}">{esc(d["label"])}</span>'
        "</div>",
        f'<div class="card-head"><p class="card-provider">{esc(item["provider"])}</p><h3 class="card-title">{esc(item["title"])}</h3></div>',
        f'<p class="card-summary">{esc(item["summary"])}</p>',
        hi,
        facts,
    ]
    if item.get("regionDetail"):
        parts.append(f'<p class="card-loc" title="{esc(item["regionDetail"])}"><span>{esc(item["regionDetail"])}</span></p>')
    if also_html:
        parts.append(also_html)
    if item.get("note"):
        parts.append(
            f'<p class="card-note" title="{esc(item["note"])}"><span class="note-label">안내</span><span class="note-text">{esc(item["note"])}</span></p>'
        )
    if item.get("disclosure"):
        parts.append(f'<p class="card-disclosure">{esc(item["disclosure"])}</p>')
    parts.append(
        '<div class="card-foot">'
        f'<span class="card-source card-from" title="{esc(public_source(item.get("sourceName") or ""))}">{esc(public_source(item.get("sourceName") or ""))}</span>'
        f'<a class="btn-origin{affiliate_cls}" href="{esc(item["url"])}" target="_blank" rel="{rel}" '
        f'aria-label="{esc(item["title"])} {esc(link_label(item))} (새 창)">{esc(link_label(item))} '
        '<span class="arrow" aria-hidden="true">↗</span></a>'
        "</div>"
    )
    parts.append("</article>")
    return "\n".join("    " + p for p in parts)


def category_tabs_html(cfg: dict, items: list) -> str:
    out = []
    for c in cfg["categories"]:
        cid = c["id"]
        n = sum(1 for i in items if matches_category(i, cid))
        active = cid == "전체"
        out.append(
            f'    <button type="button" class="tab" role="tab" data-cat="{esc(cid)}" '
            f'aria-selected="{"true" if active else "false"}" tabindex="{0 if active else -1}">'
            f'{esc(c["label"])} <span class="count">{n}</span></button>'
        )
    return "\n".join(out)


def region_chips_html(cfg: dict, items: list) -> str:
    out = []
    pool = [i for i in items if is_home_item(i)]
    for r in cfg["regions"]:
        n = len(pool) if r == "전국" else sum(1 for i in pool if i["region"] == r)
        if n == 0:
            continue  # 홈 목록에 항목이 있는 지역만 보여준다
        active = r == "전국"
        zero = " zero" if n == 0 else ""
        out.append(
            f'      <button type="button" class="chip" data-region="{esc(r)}" '
            f'aria-pressed="{"true" if active else "false"}">{esc(r)} '
            f'<span class="n{zero}">{n}</span></button>'
        )
    return "\n".join(out)


def category_guide_html(cfg: dict, items: list) -> str:
    desc = cfg.get("categoryDescriptions", {})
    kickers = {
        "체험단": "REVIEW",
        "예약 오픈": "BOOKING",
        "지원금": "BENEFIT",
        "청약": "HOUSING",
        "핫딜": "DEAL",
        "아이랑 나들이": "KIDS",
    }
    out = []
    for c in cfg["categories"]:
        cid = c["id"]
        if cid == "전체":
            continue
        n = sum(1 for i in items if matches_category(i, cid))
        out.append(
            '      <article class="info-card">'
            f'<span class="info-kicker">{kickers.get(cid, "NOTE")}</span>'
            f'<h3>{esc(c["label"])}</h3>'
            f'<p>{esc(desc.get(cid, ""))}</p>'
            f'<span class="count-line">지금 {n}건</span>'
            "</article>"
        )
    # 지원금 · 청약 · 아이랑 나들이 · 박물관 예약은 전용 정리 페이지로 안내
    hub_cards = [
        ("museum-booking.html", "BOOKING", "hub-book", "박물관 예약 시간표",
         desc.get("예약 오픈", "박물관·과학관 예약 오픈 시간과 권장 연령·요금"), len(museum_items(items)), "곳"),
        ("kids-weekend.html", "KIDS", "hub-kids", "전국 아이랑 나들이",
         desc.get("아이랑 나들이", "아이와 함께 갈 수 있는 축제·관광지·캠핑장"), len(kids_items(items)), "곳"),
        ("nationwide-benefits.html", "BENEFIT", "hub-sub", "지원금",
         desc.get("지원금", "정부·지자체 지원금과 정책·대출·감면 혜택"), len(benefit_items(items)), "건"),
        ("housing-subscriptions.html", "HOUSING", "hub-housing", "청약",
         desc.get("청약", "청약홈에 올라온 아파트 청약·분양 공고"), len(housing_items(items)), "건"),
    ]
    for href, kicker, cls, label, d, n, unit in hub_cards:
        out.append(
            f'      <a class="info-card info-card-hub {cls}" href="{href}">'
            f'<span class="info-kicker">{kicker}</span>'
            f'<h3>{esc(label)} <span class="info-arrow" aria-hidden="true">→</span></h3>'
            f'<p>{esc(d)}</p>'
            f'<span class="count-line">전국 {n}{unit} · 전용 페이지</span>'
            "</a>"
        )
    return "\n".join(out)


def faq_list(cfg: dict, items: list) -> list[tuple[str, str]]:
    as_of = cfg["asOfDate"]
    booking_n = sum(1 for i in items if i["category"] == "예약 오픈")
    return [
        (
            f"{cfg['siteName']}의 공고 정보는 어디서 확인한 건가요?",
            f"각 공고의 원문 플랫폼과 기관 공식 누리집 공개 페이지에서 {as_of} 기준으로 확인한 내용만 요약했습니다. 마감일·경쟁률·가격은 수시로 변동될 수 있어 신청 전에 원문을 다시 확인해야 합니다.",
        ),
        (
            "D-day와 '마감 임박'은 어떻게 계산되나요?",
            f"마감일을 오늘 날짜와 비교해 자동 계산하며(D-0은 D-DAY), {cfg.get('urgentDays', 7)}일 안에 마감하는 공고를 '마감 임박'으로 표시합니다. 예약 오픈 규칙처럼 마감일이 없는 항목은 D-day 대신 상태(예: 예약 오픈 규칙, 가격 변동)를 보여줍니다.",
        ),
        (
            "박물관·과학관 체험 예약은 언제 열리나요?",
            f"각 기관 공식 누리집에 안내된 규칙만 '예약 오픈' 카테고리({booking_n}곳)에 정리했습니다. 예를 들어 국립중앙박물관 어린이박물관과 국립어린이과학관은 관람일 14일 전 00:00, 국립과천과학관 유아체험관은 관람일 3일 전 21:00, 인천어린이과학관은 관람 희망일 14일 전부터입니다. 예약이 언제 열리는지, 몇 살 아이가 가기 좋은지, 요금이 얼마인지와 공식 예약 페이지 링크를 한눈에 보실 수 있어요.",
        ),
        (
            "핫딜 링크로 구매하면 사이트가 수수료를 받나요?",
            "핫딜 카테고리의 일부 쿠팡 링크는 쿠팡 파트너스 활동의 일환으로, 구매 시 일정액의 수수료를 제공받습니다. 구매 가격에는 영향이 없으며, 가격은 수시로 변동됩니다.",
        ),
        (
            "지원금·청약·아이랑 나들이는 어디서 보나요?",
            f"홈의 '오늘의 공고'에는 체험단·예약 오픈·핫딜만 모아 보여드려요. "
            f"지원금·정책·대출 {len(benefit_items(items))}건은 '지원금' 정리 페이지, "
            f"청약·분양 공고 {len(housing_items(items))}건은 '청약' 정리 페이지, "
            f"아이랑 나들이 {len([i for i in items if i['category'] == '아이랑 나들이'])}곳은 '전국 아이랑 나들이' 페이지에서 지역별로 볼 수 있어요. "
            "홈 위쪽의 바로가기 버튼이나 머리글 메뉴에서 바로 들어갈 수 있어요.",
        ),
        (
            "공고 제보나 오류 수정은 어떻게 하나요?",
            f"{cfg.get('contactEmail', '')} 로 공고 링크·지역·마감일·핵심 혜택을 적어 보내 주시면 확인 후 반영합니다.",
        ),
    ]


def faq_html(cfg: dict, items: list) -> str:
    out = []
    for i, (q, a) in enumerate(faq_list(cfg, items), 1):
        out.append(
            f'      <details class="faq-item"{" open" if i == 1 else ""}>'
            f"<summary>{esc(q)}</summary><p>{esc(a)}</p></details>"
        )
    return "\n".join(out)


def hub_shortcuts_html(cfg: dict, items: list) -> str:
    """홈 '오늘의 공고' 바로 아래 4버튼 색깔 바로가기 (모바일 2×2 · 데스크톱 4열)."""
    cards = [
        ("hub-book", "museum-booking.html", "🍆", "박물관 예약 시간표", len(museum_items(items)), "곳", "예약 오픈 시간"),
        ("hub-kids", "kids-weekend.html", "🌽", "전국 아이랑 나들이", len(kids_items(items)), "곳", "축제·관광지·캠핑장"),
        ("hub-sub", "nationwide-benefits.html", "🥬", "지원금", len(benefit_items(items)), "건", "정책·대출·지역 혜택"),
        ("hub-housing", "housing-subscriptions.html", "🏠", "청약", len(housing_items(items)), "건", "청약·분양 공고"),
    ]
    rows = []
    for cls, href, emoji, label, n, unit, sub in cards:
        rows.append(
            f'    <a class="hub-short {cls}" href="{href}">'
            f'<span class="hub-short-emoji" aria-hidden="true">{emoji}</span>'
            f'<span class="hub-short-body">'
            f'<span class="hub-short-title">{esc(label)}</span>'
            f'<span class="hub-short-meta"><b>{n}{unit}</b> · {esc(sub)}</span>'
            f'</span>'
            f'<span class="hub-short-arrow" aria-hidden="true">→</span>'
            f'</a>'
        )
    return (
        '<div class="hub-shortcuts-head">'
        '<span class="hub-shortcuts-label">전용 정리 페이지</span>'
        '<span class="hub-shortcuts-sub">지역별로 한눈에 · 매일 아침 업데이트</span>'
        '</div>\n'
        '<div class="hub-shortcuts">\n' + "\n".join(rows) + "\n    </div>"
    )


# ----------------------------------------------------------------------------- hub pages (전국 정리 페이지)
# 질문별로 결론+표를 한 장에 정리한 전국 단위 허브 페이지 4종.
#   museum-booking.html        — 박물관·과학관 예약 오픈 시간 총정리
#   kids-weekend.html          — 전국 아이랑 가볼 만한 축제·관광지·캠핑장
#   nationwide-benefits.html   — 전국 17개 시·도 지원금·정책·대출 한눈에 보기
#   housing-subscriptions.html — 전국 청약·분양 공고 모음 (청약홈 공고)
# 모든 내용은 data/items.json 에서 그대로 만들어지므로 매일 아침 재빌드해도 최신 상태로 유지됩니다.
OG_IMAGE_VERSION = "20261223-6"
HUB_PAGES = [
    {
        "slug": "museum-booking",
        "file": "museum-booking.html",
        "nav": "박물관 예약 시간표",
        "short": "박물관 예약",
        "pill": "박물관 예약 시간표",
        "template": "museum-booking.template.html",
        "hub_class": "hub-book",
    },
    {
        "slug": "kids-weekend",
        "file": "kids-weekend.html",
        "nav": "전국 아이랑 나들이",
        "short": "아이랑 나들이",
        "pill": "전국 아이랑 나들이",
        "template": "kids-weekend.template.html",
        "hub_class": "hub-kids",
    },
    {
        "slug": "nationwide-benefits",
        "file": "nationwide-benefits.html",
        "nav": "지원금",
        "short": "지원금",
        "pill": "지원금",
        "template": "nationwide-benefits.template.html",
        "hub_class": "hub-sub",
    },
    {
        "slug": "housing-subscriptions",
        "file": "housing-subscriptions.html",
        "nav": "청약",
        "short": "청약",
        "pill": "청약",
        "template": "housing-subscriptions.template.html",
        "hub_class": "hub-housing",
    },
]
PROVINCES = ["서울", "부산", "대구", "인천", "광주", "대전", "울산", "세종", "경기", "강원", "충북", "충남", "전북", "전남", "경북", "경남", "제주"]
REGION_SLUG = {
    "전국": "all", "서울": "seoul", "부산": "busan", "대구": "daegu", "인천": "incheon",
    "광주": "gwangju", "대전": "daejeon", "울산": "ulsan", "세종": "sejong", "경기": "gyeonggi",
    "강원": "gangwon", "충북": "chungbuk", "충남": "chungnam", "전북": "jeonbuk", "전남": "jeonnam",
    "경북": "gyeongbuk", "경남": "gyeongnam", "제주": "jeju",
}
KIDS_KIND = {
    "fest": ("겨울 축제·행사", "k-fest"),
    "tour": ("관광지·체험", "k-tour"),
    "camp": ("가족 캠핑장", "k-camp"),
    "exp": ("체험단", "k-exp"),
}
KIDS_KIND_SHORT = {"fest": "축제", "tour": "관광지·체험", "camp": "캠핑장", "exp": "체험단"}
CAMP_TYPES = ("일반야영장", "자동차야영장", "카라반", "글램핑")
_DATE_RE = re.compile(r"\d{4}-\d{2}-\d{2}")


def md_label(s: str) -> str:
    d = parse_ymd(s)
    return f"{d.month:02d}.{d.day:02d}({WEEKDAYS[d.weekday()]})"


def public_source(name: str) -> str:
    """화면에 보여 줄 출처 이름에서 API 식별자(gov24, KorService2 같은 괄호 표기)를 덜어낸다."""
    return re.sub(r"\s*\([A-Za-z0-9]+\)\s*$", "", (name or "").strip()).strip()


def booking_display_name(item: dict) -> str:
    return re.sub(r"\s*\([^()]*\)\s*$", "", item.get("title", "")).strip()


def faq_details_html(faqs: list) -> str:
    out = []
    for i, (q, a) in enumerate(faqs, 1):
        out.append(
            f'      <details class="faq-item"{" open" if i == 1 else ""}>'
            f"<summary>{esc(q)}</summary><p>{esc(a)}</p></details>"
        )
    return "\n".join(out)


SEARCH_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"><circle cx="11" cy="11" r="7"/><path d="m20 20-3.2-3.2"/></svg>'
)
FILTER_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"><path d="M4 6h16M7 12h10M10 18h4"/></svg>'
)


def hub_tools_html(page: str, total: int, unit: str, placeholder: str,
                   region_defs: list, type_label: str, type_defs: list) -> str:
    """허브 페이지 고정(sticky) 검색 · 지역 · 유형 필터 바.
    JavaScript 가 없을 때는 CSS(html:not(.js))에서 숨기고, <noscript> 지역 바로가기 링크를 보여준다."""
    region_btns = []
    for val, label, n in region_defs:
        pressed = "true" if val == "all" else "false"
        region_btns.append(
            f'<button type="button" class="jump-chip" data-region-filter="{esc(val)}" aria-pressed="{pressed}">'
            f'{esc(label)} <small>{n}</small></button>'
        )
    type_btns = []
    for val, label, n in type_defs:
        pressed = "true" if val == "all" else "false"
        type_btns.append(
            f'<button type="button" class="fchip" data-type-filter="{esc(val)}" aria-pressed="{pressed}">'
            f'{esc(label)} <span class="n">{n}</span></button>'
        )
    return (
        f'<div class="hub-tools" id="hub-tools" data-hub-tools data-page="{esc(page)}" data-unit="{esc(unit)}">\n'
        '  <div class="hub-tools-bar">\n'
        f'    <label class="hub-search" for="hub-search">\n      {SEARCH_SVG}\n'
        f'      <input id="hub-search" type="search" placeholder="{esc(placeholder)}" autocomplete="off" '
        f'enterkeyhint="search" aria-label="{esc(placeholder)}" data-hub-search>\n'
        '      <button type="button" class="hub-search-clear" aria-label="검색어 지우기" data-hub-clear hidden>×</button>\n'
        '    </label>\n'
        '    <button type="button" class="hub-filter-toggle" aria-expanded="false" aria-controls="hub-filter-panel" '
        'aria-label="지역·유형 필터 열기" data-hub-toggle>\n'
        f'      {FILTER_SVG}\n'
        '      <span class="hub-filter-toggle-label">지역·유형</span>\n'
        '      <span class="hub-filter-badge" data-hub-badge hidden>0</span>\n'
        '    </button>\n'
        f'    <p class="hub-result" aria-live="polite"><b data-hub-count>{total}</b>{esc(unit)}</p>\n'
        '  </div>\n'
        '  <div class="hub-tools-panel" id="hub-filter-panel">\n'
        '    <div class="hub-tools-group"><span class="filter-label">지역</span>\n'
        '      <div class="jump-chips hub-chip-row" role="group" aria-label="지역으로 보기">'
        + "".join(region_btns) + '</div>\n'
        '    </div>\n'
        f'    <div class="hub-tools-group"><span class="filter-label">{esc(type_label)}</span>\n'
        f'      <div class="hub-filter hub-chip-row" role="group" aria-label="{esc(type_label)}으로 보기">'
        + "".join(type_btns) + '</div>\n'
        '    </div>\n'
        '    <div class="hub-tools-group"><span class="filter-label">찜</span>\n'
        '      <div class="hub-filter hub-chip-row" role="group" aria-label="찜한 항목만 보기">'
        '<button type="button" class="fchip" data-hub-saved aria-pressed="false">♡ 찜한 것만 '
        '<span class="n" data-hub-saved-count>0</span></button></div>\n'
        '    </div>\n'
        '    <div class="hub-tools-active" data-hub-active hidden></div>\n'
        '  </div>\n'
        '</div>\n'
        '<div class="hub-empty" id="hub-empty" hidden>\n'
        '  <div class="hub-empty-inner">\n'
        '    <strong>조건에 맞는 결과가 없어요</strong>\n'
        '    <p>검색어를 바꾸거나 지역·유형을 ‘전체’로 돌려 보세요.</p>\n'
        '    <button type="button" class="btn" data-hub-reset>조건 초기화</button>\n'
        '  </div>\n'
        '</div>'
    )


def _link_label(item: dict) -> str:
    if item.get("linkType") == "affiliate":
        return "상품 보기"
    if item.get("linkType") == "official":
        return "공식 페이지"
    return "원문 보기"


def _origin_btn(item: dict, label: str | None = None) -> str:
    lbl = label or _link_label(item)
    rel = "noopener noreferrer nofollow" + (" sponsored" if item.get("linkType") == "affiliate" else "")
    return (
        f'<a class="btn-origin" href="{esc(item["url"])}" target="_blank" rel="{rel}">'
        f'{esc(lbl)} <span class="arrow" aria-hidden="true">↗</span></a>'
    )


def _also_links(item: dict) -> str:
    also = item.get("alsoSee") or []
    if not also:
        return ""
    links = " · ".join(
        f'<a href="{esc(a["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(a["name"])} ↗</a>'
        for a in also
    )
    return f'<p class="hub-card-also">참고: {links}</p>'


# ----------------------------------------------------------------------------- 공용 머리글·꼬리글
BRAND_SVG = (
    '<svg width="18" height="18" viewBox="0 0 24 24" fill="none" aria-hidden="true">'
    '<path d="M12 21v-7.2" stroke="#fff" stroke-width="2" stroke-linecap="round"/>'
    '<path d="M12 14.2c0-4.1 2.8-6.6 7-6.6 0 4.1-2.8 6.6-7 6.6Z" fill="#fff"/>'
    '<path d="M12 16.6c0-2.9-2.1-4.9-5.4-4.9 0 2.9 2 4.9 5.4 4.9Z" fill="#fff" fill-opacity=".8"/></svg>'
)
THEME_SVG = (
    '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" '
    'stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>'
)


def _hub_nav_links(prefix: str, active_slug: str) -> str:
    links = [f'<a href="{prefix}index.html"><span class="nav-full">홈</span><span class="nav-short">홈</span></a>']
    for h in HUB_PAGES:
        cur = ' aria-current="page"' if h["slug"] == active_slug else ""
        links.append(
            f'<a href="{prefix}{h["file"]}"{cur}><span class="nav-full">{esc(h["nav"])}</span>'
            f'<span class="nav-short">{esc(h["short"])}</span></a>'
        )
    cur = ' aria-current="page"' if active_slug == "guide" else ""
    links.append(
        f'<a href="{prefix}guide/"{cur}><span class="nav-full">가이드</span>'
        '<span class="nav-short">가이드</span></a>'
    )
    return "".join(links)


def hub_header_html(cfg: dict, active_slug: str, prefix: str = "") -> str:
    site = esc(cfg["siteName"])
    tagline = esc(cfg.get("tagline", ""))
    nav = _hub_nav_links(prefix, active_slug)
    return f'''<a class="skip-link" href="#main">본문 바로가기</a>

<header class="site-header">
  <div class="container header-inner">
    <a class="brand" href="{prefix}index.html" aria-label="{site} 홈">
      <span class="brand-mark" aria-hidden="true">
        {BRAND_SVG}
      </span>
      <span class="brand-text">
        <strong>{site}</strong>
        <small>{tagline}</small>
      </span>
    </a>
    <div class="header-right">
      <nav class="header-nav hub-nav" aria-label="주요 메뉴">
        {nav}
      </nav>
      <button type="button" class="icon-btn theme-toggle" aria-label="다크 모드로 보기">{THEME_SVG}</button>
    </div>
  </div>
</header>'''


def hub_footer_html(cfg: dict, base: str, prefix: str = "") -> str:
    site = esc(cfg["siteName"])
    year = parse_ymd(cfg["asOfDate"]).year
    email = esc(cfg.get("contactEmail", ""))
    subject = quote(f"[{cfg['siteName']}] 제보·문의")
    hub_links = "\n".join(f'        <li><a href="{prefix}{h["file"]}">{esc(h["pill"])}</a></li>' for h in HUB_PAGES)
    return f'''<footer class="site-footer">
  <div class="container footer-grid">
    <div class="footer-brand">
      <a class="brand" href="{prefix}index.html" aria-label="{site} 홈">
        <span class="brand-mark" aria-hidden="true">
          {BRAND_SVG}
        </span>
        <span class="brand-text"><strong>{site}</strong></span>
      </a>
      <p>전국 체험단·예약 오픈·지원금·청약·핫딜·아이랑 나들이 공고를 요약해 모아 두는 곳입니다. 공고의 원문은 각 플랫폼·기관에 있고, {site}는 핵심 요약과 원문 링크만 제공합니다. 중간 모음 사이트가 아닌 원본 공고·공식 기관 페이지만 연결합니다.</p>
    </div>
    <nav class="footer-col" aria-label="사이트 안내">
      <h2>사이트</h2>
      <ul>
        <li><a href="{prefix}index.html">전체 공고</a></li>
{hub_links}
        <li><a href="{prefix}guide/">가이드</a></li>
        <li><a href="{prefix}about.html">서비스 소개</a></li>
        <li><a href="{prefix}terms.html">이용약관</a></li>
        <li><a href="{prefix}privacy.html">개인정보처리방침</a></li>
        <li><a href="{prefix}safety.html">사칭 피싱 주의</a></li>
        <li><button type="button" class="linklike" data-open-contact>제보·문의</button></li>
      </ul>
    </nav>
    <div class="footer-col footer-note">
      <h2>면책 · 출처 안내</h2>
      <p>각 공고의 원문은 해당 플랫폼에 있으며, 본 사이트는 요약 정보와 원문 링크만 제공합니다. 공고 내용·마감일·경쟁률은 바뀔 수 있으니 신청 전에 원문을 꼭 확인하세요.</p>
      <p style="margin-top:8px">핫딜 카테고리의 일부 링크는 <strong>쿠팡 파트너스 활동</strong>의 일환으로, 구매 시 이에 따른 일정액의 수수료를 제공받습니다. 가격은 수시로 변동됩니다.</p>
    </div>
  </div>
  <div class="container">
    <p class="footer-safety">
      <strong>체험단 사칭 피싱 주의</strong>
      <span>신청하지 않은 체험단 선정 문자, 배송비·보증금·수수료 선입금, 카드·신분증·인증번호 요구는 사칭일 수 있어요. {site}는 선정 안내나 입금 요청을 보내지 않습니다. <a href="{prefix}safety.html">확인 방법 보기 →</a></span>
    </p>
  </div>
  <div class="container footer-bottom">
    <span>© {year} {site}. 공고 요약·원문 링크 모음.</span>
    <nav aria-label="푸터 링크">
      <a href="{prefix}about.html">서비스 소개</a>
      <a href="{prefix}terms.html">이용약관</a>
      <a href="{prefix}privacy.html">개인정보처리방침</a>
      <a href="{prefix}safety.html">사칭 피싱 주의</a>
    </nav>
  </div>
</footer>

<div class="modal" id="contact-modal" role="dialog" aria-modal="true" aria-labelledby="contact-title" hidden>
  <div class="modal-backdrop" data-close-modal></div>
  <div class="modal-card">
    <button type="button" class="modal-close" data-close-modal aria-label="닫기">×</button>
    <h2 id="contact-title">제보 · 문의</h2>
    <p>{esc(cfg.get("contactGuide", ""))}</p>
    <div class="modal-mail">
      <span>{email}</span>
      <button type="button" class="btn" data-copy-email="{email}">이메일 복사</button>
    </div>
    <div class="modal-actions">
      <a class="btn primary" href="mailto:{email}?subject={subject}">메일 보내기</a>
      <a class="btn" href="{prefix}about.html#contact">소개·문의 페이지</a>
    </div>
    <p class="modal-tip">제보 예시: 공고 링크 · 지역 · 마감일 · 핵심 혜택 · (있으면) 경쟁률</p>
  </div>
</div>'''


def hub_related_html(cfg: dict, active_slug: str, prefix: str = "") -> str:
    pills = []
    for h in HUB_PAGES:
        if h["slug"] == active_slug:
            continue
        pills.append(
            f'<a class="hub-pill" href="{prefix}{h["file"]}"><span class="hub-pill-dot" aria-hidden="true"></span>'
            f'{esc(h["pill"])}<span class="hub-pill-arrow" aria-hidden="true">→</span></a>'
        )
    if active_slug != "guide":
        pills.append(
            f'<a class="hub-pill" href="{prefix}guide/"><span class="hub-pill-dot" aria-hidden="true"></span>'
            '모아노트 가이드<span class="hub-pill-arrow" aria-hidden="true">→</span></a>'
        )
    return '<span class="related-label">다른 전국 정리 페이지</span>' + "".join(pills)


def jsonld_hub(cfg: dict, base: str, slug: str, title: str, description: str, as_of_str: str,
               crumb: str, faqs: list, item_list: dict) -> str:
    site = cfg["siteName"]
    url = f"{base}/{slug}"
    org_id = f"{base}/#organization"
    site_id = f"{base}/#website"
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "@id": org_id, "name": site, "url": f"{base}/",
             "logo": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png"}},
            {"@type": "WebSite", "@id": site_id, "url": f"{base}/", "name": site,
             "alternateName": cfg.get("siteNameEn", site), "inLanguage": "ko-KR", "publisher": {"@id": org_id}},
            {"@type": "WebPage", "@id": f"{url}#webpage", "url": url, "name": title, "description": description,
             "inLanguage": "ko-KR", "datePublished": as_of_str, "dateModified": as_of_str,
             "isPartOf": {"@id": site_id}, "breadcrumb": {"@id": f"{url}#breadcrumb"},
             "primaryImageOfPage": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}"},
             "mainEntity": [{"@id": f"{url}#faq"}, {"@id": f"{url}#itemlist"}]},
            {"@type": "BreadcrumbList", "@id": f"{url}#breadcrumb", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": f"{site} 홈", "item": f"{base}/"},
                {"@type": "ListItem", "position": 2, "name": crumb, "item": url},
            ]},
            {"@type": "FAQPage", "@id": f"{url}#faq", "mainEntity": [
                {"@type": "Question", "name": q,
                 "acceptedAnswer": {"@type": "Answer", "text": a}} for q, a in faqs
            ]},
            item_list,
        ],
    }
    return json.dumps(graph, ensure_ascii=False, separators=(",", ":"))


# ============================================================================= 1. 박물관·과학관 예약 오픈
def museum_items(items: list) -> list:
    return [i for i in items if i["category"] == "예약 오픈"]


def _booking_sentence(item: dict) -> str:
    r = (item.get("open_rule") or "").strip()
    if not r:
        return "예약 오픈 시간은 공식 페이지에서 확인해 주세요."
    if r.endswith(("부터", "까지")):
        return f"예약은 {r} 가능해요."
    return f"예약은 {r}에 열려요."


def museum_faq(cfg: dict, items: list) -> list[tuple[str, str]]:
    as_of = cfg["asOfDate"]
    b = museum_items(items)
    if not b:
        return [("박물관·과학관 예약은 언제 열려요?",
                 "현재 등록된 예약 오픈 항목이 없어요. 전체 공고 목록에서 최신 공고를 확인해 주세요.")]

    def find(key: str):
        return next((i for i in b if key in i.get("title", "")), None)

    faqs: list[tuple[str, str]] = []
    one = " · ".join(f"{booking_display_name(i)} {i.get('open_rule', '')}".strip() for i in b)
    faqs.append((
        "전국 박물관·과학관 예약은 언제 열려요?",
        f"{as_of} 기준 각 기관 공식 누리집에서 확인한 예약 오픈 시간은 이렇습니다. {one}. "
        "기관마다 오픈 시각과 운영 회차가 다르니, 위 표에서 기관을 찾은 뒤 공식 예약 페이지에서 예약하세요.",
    ))
    nmk = find("국립중앙박물관")
    if nmk:
        faqs.append((
            "국립중앙박물관 어린이박물관 예약 몇 시에 열려요?",
            f"{_booking_sentence(nmk)} {nmk.get('open_rule_detail', '')} 권장 연령은 {nmk.get('age_group', '')}. "
            f"요금은 {nmk.get('fee', '')}.",
        ))
    ncsc = find("국립어린이과학관")
    if ncsc:
        faqs.append((
            "국립어린이과학관은 며칠 전부터 예약할 수 있나요?",
            f"{_booking_sentence(ncsc)} {ncsc.get('open_rule_detail', '')} 권장 연령은 {ncsc.get('age_group', '')}. "
            f"요금은 {ncsc.get('fee', '')}.",
        ))
    gw = find("국립과천과학관")
    if gw:
        faqs.append((
            "국립과천과학관 유아체험관은 몇 시에 열려요?",
            f"{_booking_sentence(gw)} {gw.get('open_rule_detail', '')} 권장 연령은 {gw.get('age_group', '')}. "
            f"요금은 {gw.get('fee', '')}.",
        ))
    ic = find("인천어린이과학관")
    if ic:
        faqs.append((
            "인천어린이과학관 예약은 며칠 전부터 열려요?",
            f"{_booking_sentence(ic)} {ic.get('open_rule_detail', '')} 권장 연령은 {ic.get('age_group', '')}. "
            f"요금은 {ic.get('fee', '')}.",
        ))
    gj = find("국립광주과학관")
    if gj:
        faqs.append((
            "국립광주과학관 어린이과학관은 언제 예약할 수 있어요?",
            f"{_booking_sentence(gj)} {gj.get('open_rule_detail', '')} 권장 연령은 {gj.get('age_group', '')}. "
            f"요금은 {gj.get('fee', '')}.",
        ))
    faqs.append((
        "취소표는 언제 풀리나요?",
        "각 기관 공식 안내에는 취소표가 풀리는 시각이 정해져 있지 않아요. "
        "취소표는 예약 페이지에 빈자리가 생길 때 수시로 돌아오니, 가고 싶은 날짜가 있다면 기관 예약 페이지를 자주 확인하거나 "
        "기관에 직접 문의하는 게 가장 정확해요.",
    ))
    age_line = " · ".join(f"{booking_display_name(i)}: {i.get('age_group', '')}" for i in b)
    faqs.append((
        "아이 나이에 맞는 곳은 어디인가요?",
        f"기관마다 권장 연령이 달라요. {age_line}. 위 표의 '권장 연령'에서 가려는 기관의 대상을 확인하세요.",
    ))
    faqs.append((
        "예약 오픈 시간은 바뀔 수 있나요?",
        f"네. 이 페이지는 {as_of} 기준으로 각 기관 공식 누리집에 안내된 내용을 정리했어요. "
        "휴관일·운영 회차·예약 오픈 시각은 기관 공지로 바뀔 수 있으니 방문 전에 공식 예약 페이지에서 한 번 더 확인해 주세요.",
    ))
    return faqs


def museum_table_html(cfg: dict, items: list) -> str:
    b = museum_items(items)
    rows = []
    for i in b:
        name = booking_display_name(i)
        off = i.get("official_url") or i["url"]
        label = i.get("official_url_label") or "공식 예약 페이지"
        rows.append(
            "        <tr>\n"
            f'          <th scope="row"><span class="t-num" aria-hidden="true">{len(rows) + 1:02d}</span><a class="t-title" href="#inst-{esc(i["id"])}">{esc(name)}</a>'
            f'<small>{esc(public_source(i.get("provider", "")))}</small></th>\n'
            f'          <td data-label="지역" class="col-region">{esc(i["region"])}<small>{esc(i.get("regionDetail") or "")}</small></td>\n'
            f'          <td data-label="예약 오픈 시간" class="t-rule"><span class="t-rule-text">{esc(i.get("open_rule") or "공식 페이지 확인")}</span></td>\n'
            f'          <td data-label="권장 연령">{esc(i.get("age_group") or "공식 안내 참고")}</td>\n'
            f'          <td data-label="요금">{esc(i.get("fee") or "공식 안내 참고")}</td>\n'
            f'          <td data-label="공식 예약" class="col-link"><a class="btn-origin" href="{esc(off)}" target="_blank" '
            f'rel="noopener noreferrer nofollow">{esc(label)} <span class="arrow" aria-hidden="true">↗</span></a></td>\n'
            "        </tr>"
        )
    head = (
        '<div class="hub-table-wrap">\n'
        '      <table class="hub-table hub-table-book">\n'
        f'        <caption>전국 국공립 박물관·과학관 {len(b)}곳 예약 오픈 시간 ({esc(cfg["asOfDate"])} 기준 · 각 기관 공식 누리집 확인)</caption>\n'
        "        <thead>\n"
        '          <tr><th scope="col">기관명</th><th scope="col">지역</th><th scope="col" class="th-rule">예약 오픈 시간</th>'
        '<th scope="col">권장 연령</th><th scope="col">요금</th><th scope="col">공식 예약</th></tr>\n'
        "        </thead>\n"
        "        <tbody>\n"
    )
    return head + "\n".join(rows) + "\n        </tbody>\n      </table>\n    </div>"


def museum_detail_html(items: list) -> str:
    out = []
    for idx, i in enumerate(museum_items(items), 1):
        name = booking_display_name(i)
        off = i.get("official_url") or i["url"]
        label = i.get("official_url_label") or "공식 예약 페이지"
        also = " · ".join(
            f'<a href="{esc(a["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(a["name"])} ↗</a>'
            for a in (i.get("alsoSee") or [])
        )
        hs = "".join(f"<li>{esc(h)}</li>" for h in (i.get("highlights") or []))
        detail = (
            f'<span class="booking-callout-detail">{esc(i["open_rule_detail"])}</span>'
            if i.get("open_rule_detail") else ""
        )
        parts = [
            f'      <article class="hub-card hub-inst" id="inst-{esc(i["id"])}" data-save-id="{esc(i["id"])}">',
            f'        {save_btn_html(i)}',
            '        <div class="hub-inst-aside">',
            f'          <span class="hub-inst-num" aria-hidden="true">{idx:02d}</span>',
            '          <div class="hub-card-top">'
            '<span class="badge badge-cat cat-book">예약 오픈</span>'
            f'<span class="badge badge-region">{esc(i["region"])}</span></div>',
            f'          <p class="hub-card-provider">{esc(public_source(i.get("provider", "")))}</p>',
            f'          <h3 class="hub-inst-title">{esc(name)}</h3>',
            f'          <p class="hub-card-loc">{esc(i["region"])}'
            f'{(" · " + esc(i["regionDetail"])) if i.get("regionDetail") else ""}</p>',
            '        </div>',
            '        <div class="hub-inst-main">',
            '          <div class="booking-callout">',
            '            <span class="booking-callout-label">예약 오픈 시간</span>',
            f'            <strong class="booking-callout-time">{esc(i.get("open_rule") or "공식 페이지에서 확인")}</strong>',
            detail,
            '          </div>',
            '          <dl class="hub-facts hub-inst-facts">',
            f'            <div class="wide"><dt>권장 연령</dt><dd>{esc(i.get("age_group") or "공식 안내 참고")}</dd></div>',
            f'            <div class="wide"><dt>요금</dt><dd>{esc(i.get("fee") or "공식 안내 참고")}</dd></div>',
            '          </dl>',
            f'          <p class="hub-card-summary">{esc(i["summary"])}</p>',
        ]
        if hs:
            parts.append(f'          <ul class="hub-card-points">{hs}</ul>')
        if i.get("note"):
            parts.append(f'          <p class="hub-card-note"><strong>안내</strong> {esc(i["note"])}</p>')
        parts.append('          <div class="hub-card-foot">')
        parts.append(
            f'            <span class="hub-card-from">{esc(public_source(i.get("sourceName") or ""))}'
            f' · 확인일 {esc(i.get("checkedAt") or "")}</span>'
        )
        parts.append(
            f'            <a class="btn-origin" href="{esc(off)}" target="_blank" rel="noopener noreferrer nofollow">'
            f'{esc(label)} <span class="arrow" aria-hidden="true">↗</span></a>'
        )
        parts.append('          </div>')
        if also:
            parts.append(f'          <p class="hub-card-also">참고: {also}</p>')
        parts.append('        </div>')
        parts.append('      </article>')
        out.append("\n".join(parts))
    return "\n".join(out)


def cfg_checked_at(item: dict) -> str:
    return item.get("checkedAt") or ""


def museum_parts(cfg: dict, items: list, base: str, as_of: date) -> dict:
    site = cfg["siteName"]
    as_of_str = cfg["asOfDate"]
    b = museum_items(items)
    faqs = museum_faq(cfg, items)
    one = " · ".join(f"{booking_display_name(i)} → {i.get('open_rule', '')}".strip() for i in b)
    providers = []
    for i in b:
        p = public_source(i.get("provider", ""))
        if p and p not in providers:
            providers.append(p)
    prov_txt = ", ".join(providers)
    cat_query = quote("예약 오픈")
    sources = (
        "<strong>자료 안내</strong>\n"
        f"<p>이 페이지는 {esc(prov_txt)}의 공식 누리집에서 {esc(as_of_str)} 기준으로 확인한 내용만 정리했어요. "
        "예약 규칙·운영 회차·요금은 기관 공지로 바뀔 수 있으니 방문 전에 공식 예약 페이지에서 다시 확인하세요.</p>\n"
        f'<p class="hub-sources-links"><a href="index.html?cat={cat_query}">전체 공고에서 \'예약 오픈\'만 보기 →</a> · '
        '<a href="about.html">모아노트 수집·출처 원칙</a></p>'
    )
    meta_chips = (
        f"<span>기준일 <b>{esc(as_of_str)}</b></span>"
        f"<span>국공립 <b>{len(b)}곳</b></span>"
        "<span>공식 누리집 확인</span>"
        "<span>권장 연령·요금·예약 링크</span>"
    )
    title = f"박물관·과학관 예약 오픈 시간 총정리 (전국 {len(b)}곳) · {site}"
    og_title = f"박물관·과학관 예약 오픈 시간 총정리 · {site}"
    desc = (
        f"{as_of_str} 기준 전국 국공립 박물관·과학관 {len(b)}곳의 예약 오픈 시간·권장 연령·요금·공식 예약 페이지를 "
        "한 표로 정리했습니다. 국립중앙박물관 어린이박물관, 국립어린이과학관, 국립과천과학관 유아체험관, 인천어린이과학관, "
        "국립광주과학관 어린이과학관 예약이 언제 열리는지 바로 확인하세요."
    )
    return {
        "TITLE": esc(title),
        "OG_TITLE": esc(og_title),
        "META_DESCRIPTION": esc(desc),
        "KEYWORDS": esc("박물관 예약, 과학관 예약, 국립중앙박물관 어린이박물관 예약, 국립어린이과학관 예약, 국립과천과학관 유아체험관, 인천어린이과학관 예약, 국립광주과학관 어린이과학관, 예약 오픈 시간, 사전예약"),
        "JSONLD": jsonld_museum(cfg, items, base, as_of),
        "HERO_CLASS": "hero-book",
        "HUB_CLASS": "hub-book",
        "EYEBROW": "전국 박물관·과학관 · 예약 오픈 시간표",
        "H1": "전국 박물관·과학관 예약 오픈 시간 총정리",
        "LEAD": ("아이와 박물관·과학관에 가려면 언제부터 예약을 받는지가 제일 중요해요. "
                 "국공립 박물관·과학관의 예약 오픈 시간과 권장 연령, 요금, 공식 예약 페이지를 각 기관 공식 누리집에서 확인해 한 표로 정리했어요."),
        "ANSWER": f"{one}. 기관마다 오픈 시각과 운영 회차가 다르니, 가려는 곳의 공식 예약 페이지를 미리 확인해 두세요. ({as_of_str} 기준)",
        "META_CHIPS": meta_chips,
        "BOOKING_TABLE": museum_table_html(cfg, items),
        "BOOKING_DETAILS": museum_detail_html(items),
        "FAQ_HTML": faq_details_html(faqs),
        "SOURCES": sources,
    }


def jsonld_museum(cfg: dict, items: list, base: str, as_of: date) -> str:
    b = museum_items(items)
    page_url = f"{base}/museum-booking"
    els = []
    for pos, i in enumerate(b, 1):
        name = booking_display_name(i)
        off = i.get("official_url") or i["url"]
        props = [
            prop("지역", i["region"] + (f" · {i['regionDetail']}" if i.get("regionDetail") else "")),
            prop("예약 오픈 시간", i.get("open_rule") or ""),
            prop("권장 연령", i.get("age_group") or ""),
            prop("요금", i.get("fee") or ""),
        ]
        thing = {"@type": "Thing", "name": name, "description": i["summary"], "url": off, "additionalProperty": props}
        els.append({"@type": "ListItem", "position": pos, "url": off, "name": name, "item": thing})
    item_list = {
        "@type": "ItemList", "@id": f"{page_url}#itemlist",
        "name": f"전국 국공립 박물관·과학관 예약 오픈 시간 ({cfg['asOfDate']} 기준)",
        "description": "각 기관 공식 누리집에서 확인한 예약 오픈 시간·권장 연령·요금·공식 예약 페이지",
        "numberOfItems": len(b),
        "itemListOrder": "https://schema.org/ItemListUnordered",
        "itemListElement": els,
    }
    return jsonld_hub(
        cfg, base, "museum-booking",
        "전국 박물관·과학관 예약 오픈 시간 총정리",
        f"{cfg['asOfDate']} 기준 국공립 박물관·과학관 {len(b)}곳의 예약 오픈 시간과 권장 연령, 요금, 공식 예약 페이지를 한 표로 정리했습니다.",
        cfg["asOfDate"], "박물관·과학관 예약 오픈 시간 총정리", museum_faq(cfg, items), item_list,
    )


# ============================================================================= 2. 아이랑 나들이 (축제·관광지·캠핑장)
def kids_items(items: list) -> list:
    return [i for i in items if i["category"] == "아이랑 나들이"]


def kids_kind(item: dict) -> str:
    i = item.get("id", "")
    if i.startswith("fest-"):
        return "fest"
    if i.startswith("tour-"):
        return "tour"
    if i.startswith("camp-"):
        return "camp"
    return "exp"


def camp_type_label(ch: str) -> str:
    parts = [p.strip() for p in (ch or "").split("·")]
    keep = [p for p in parts if p in CAMP_TYPES]
    return "·".join(keep) if keep else (ch or "야영장")


def festival_period(item: dict):
    """(start, end, 원문 기간 줄) — 공식 데이터의 '기간: YYYY-MM-DD ~ YYYY-MM-DD' 줄에서만 읽는다."""
    for h in item.get("highlights") or []:
        if h.strip().startswith("기간"):
            dates = _DATE_RE.findall(h)
            if dates:
                return dates[0], (dates[1] if len(dates) > 1 else dates[0]), h.strip()
    if item.get("deadline"):
        return item["deadline"], item["deadline"], ""
    return None


def festival_period_text(item: dict) -> str:
    p = festival_period(item)
    if not p:
        return ""
    s, e, _ = p
    return md_label(s) if s == e else f"{md_label(s)} ~ {md_label(e)}"


def _highlight_value(item: dict, key: str) -> str:
    for h in item.get("highlights") or []:
        if h.strip().startswith(key):
            return h.split(":", 1)[1].strip() if ":" in h else re.sub(rf"^{key}\s*", "", h).strip()
    return ""


def festival_place(item: dict) -> str:
    return _highlight_value(item, "장소") or item.get("regionDetail") or ""


def festival_fee(item: dict) -> str:
    return _highlight_value(item, "요금") or item.get("condition") or ""


def festival_time_note(period_line: str) -> str:
    """'기간: 2026-12-17 ~ 2026-12-31 · 18:00~22:00' 에서 날짜 뒤 시간 부분만."""
    if "·" in period_line:
        tail = period_line.split("·", 1)[1].strip()
        if tail:
            return tail
    return ""


def festival_status(start: str, end: str, as_of: date) -> tuple[str, str] | None:
    s, e = parse_ymd(start), parse_ymd(end)
    if e < as_of:
        return None
    if s > as_of:
        return f"개막 D-{(s - as_of).days}", "soon"
    return "진행 중", "normal"


def kids_active_festivals(items: list, as_of: date) -> list:
    rows = []
    for i in kids_items(items):
        if kids_kind(i) != "fest":
            continue
        p = festival_period(i)
        if not p:
            continue
        st = festival_status(p[0], p[1], as_of)
        if not st:
            continue
        rows.append((parse_ymd(p[0]), parse_ymd(p[1]), st[0], st[1], i, p[2]))
    rows.sort(key=lambda r: (r[0], r[1], r[4]["title"]))
    return rows


def kids_festival_table(cfg: dict, items: list, as_of: date) -> str:
    rows = kids_active_festivals(items, as_of)
    body = []
    for start, end, status, cls, i, pline in rows:
        dates = md_label(start.isoformat()) if start == end else f"{md_label(start.isoformat())} ~ {md_label(end.isoformat())}"
        tnote = festival_time_note(pline)
        small = f"<small>{esc(tnote)}</small>" if tnote else ""
        body.append(
            "        <tr>\n"
            f'          <td data-label="기간" class="t-rule">{esc(dates)}{small}<span class="dday {cls}">{esc(status)}</span></td>\n'
            f'          <td data-label="축제·행사"><a class="t-title" href="#item-{esc(i["id"])}">{esc(i["title"])}</a>'
            f'<small>{esc(i["summary"])}</small></td>\n'
            f'          <td data-label="지역" class="col-region">{esc(i["region"])}</td>\n'
            f'          <td data-label="장소">{esc(festival_place(i))}</td>\n'
            f'          <td data-label="요금">{esc(festival_fee(i))}</td>\n'
            f'          <td data-label="공식 페이지" class="col-link">{_origin_btn(i, "공식 페이지")}</td>\n'
            "        </tr>"
        )
    return (
        '<div class="hub-table-wrap">\n'
        '      <table class="hub-table">\n'
        f'        <caption>지금 진행 중이거나 열릴 예정인 겨울 축제·행사 {len(rows)}곳 ({esc(cfg["asOfDate"])} 기준 · 한국관광공사 공식 정보)</caption>\n'
        "        <thead>\n"
        '          <tr><th scope="col">기간</th><th scope="col">축제·행사</th><th scope="col">지역</th>'
        '<th scope="col">장소</th><th scope="col">요금</th><th scope="col">공식 페이지</th></tr>\n'
        "        </thead>\n"
        "        <tbody>\n"
        + "\n".join(body)
        + "\n        </tbody>\n      </table>\n    </div>"
    )


def kids_card_html(item: dict, as_of: date, urgent_days: int, heading: str = "h3") -> str:
    kind = kids_kind(item)
    klabel, kcls = KIDS_KIND[kind]
    sub = ""
    if kind == "tour":
        sub = (item.get("channel") or "").strip()
    elif kind == "camp":
        sub = camp_type_label(item.get("channel") or "")
    elif kind == "exp":
        sub = channel_label(item)
    sub_badge = f'<span class="badge badge-tag">{esc(sub)}</span>' if sub and sub != klabel else ""
    dday = ""
    if item.get("deadline"):
        d = dday_info(item, as_of, urgent_days)
        dday = f'<span class="dday {d["cls"]}">{esc(d["label"])}</span>'
    parts = [f'<article class="hub-card" id="item-{esc(item["id"])}" data-kind="{kind}" data-save-id="{esc(item["id"])}">']
    parts.append(cover_html(item, "체험단" if kind == "exp" else "아이랑 나들이", klabel))
    parts.append(
        f'<div class="hub-card-top"><span class="badge badge-region">{esc(item["region"])}</span>'
        f'<span class="badge badge-kind {kcls}">{esc(klabel)}</span>{sub_badge}{dday}</div>'
    )
    parts.append(f'<p class="hub-card-provider">{esc(public_source(item.get("provider") or ""))}</p>')
    parts.append(f'<{heading} class="hub-card-title" title="{esc(item["title"])}">{esc(item["title"])}</{heading}>')
    parts.append(f'<p class="hub-card-summary" title="{esc(item["summary"])}">{esc(item["summary"])}</p>')
    if kind == "fest":
        fee = festival_fee(item)
        facts = (
            '<dl class="hub-facts">'
            f'<div><dt>기간</dt><dd>{esc(festival_period_text(item) or "공식 페이지 확인")}</dd></div>'
            f'<div><dt>요금</dt><dd title="{esc(fee)}">{esc(fee or "공식 페이지 확인")}</dd></div></dl>'
        )
        prog = _highlight_value(item, "프로그램")
        pts = [prog] if prog else []
        place = festival_place(item)
        loc = f'<p class="hub-card-loc">{esc(place)}</p>' if place else ""
        facts_html = facts
    else:
        points = list(item.get("highlights") or [])
        if kind == "camp" and points:
            first = points[0]
            if any(w in first for w in CAMP_TYPES) and ":" not in first:
                points = points[1:]
        pts = points[:3]
        loc = f'<p class="hub-card-loc">{esc(item["regionDetail"])}</p>' if item.get("regionDetail") else ""
        facts_html = ""
    if pts:
        parts.append('<ul class="hub-card-points">' + "".join(f"<li>{esc(h)}</li>" for h in pts) + "</ul>")
    if loc:
        parts.append(loc)
    if facts_html:
        parts.append(facts_html)
    if item.get("note"):
        parts.append(f'<p class="hub-card-note" title="{esc(item["note"])}">{esc(item["note"])}</p>')
    also = _also_links(item)
    if also:
        parts.append(also)
    # 꼬리: 출처 + 공식 링크
    btn_label = "고캠핑 상세" if (kind == "camp" and "gocamping.or.kr" in item.get("url", "")) else None
    parts.append(
        '<div class="hub-card-foot">'
        f'<span class="hub-card-from" title="{esc(public_source(item.get("sourceName") or ""))}">'
        f'{esc(public_source(item.get("sourceName") or ""))}</span>'
        f"{_origin_btn(item, btn_label)}</div>"
    )
    parts.append("</article>")
    return "\n".join(parts)


def _kids_sort_key(it: dict):
    k = kids_kind(it)
    order = {"fest": 0, "tour": 1, "camp": 2, "exp": 3}[k]
    if k == "fest":
        p = festival_period(it)
        return (order, p[0] if p else "9999-12-31", it["title"])
    return (order, it["title"], it["id"])


def kids_region_sections(cfg: dict, items: list, as_of: date, urgent_days: int) -> str:
    kids = kids_items(items)
    by_region: dict[str, list] = {}
    for i in kids:
        by_region.setdefault(i["region"], []).append(i)
    out = []
    for r in PROVINCES:
        arr = by_region.get(r) or []
        if not arr:
            continue
        arr = sorted(arr, key=_kids_sort_key)
        kc = Counter(kids_kind(i) for i in arr)
        bd = " · ".join(f"{KIDS_KIND_SHORT[k]} {kc[k]}" for k in ("fest", "tour", "camp", "exp") if kc[k])
        cards = "\n".join("          " + kids_card_html(it, as_of, urgent_days, "h3") for it in arr)
        out.append(
            f'      <section class="hub-section hub-region" id="region-{REGION_SLUG[r]}" data-region="{esc(r)}">\n'
            f'        <div class="hub-section-head hub-region-head">\n'
            f'          <h2>{esc(r)} 아이랑 나들이</h2>\n'
            f'          <span class="hub-count"><b>{len(arr)}</b>곳 · {esc(bd)}</span>\n'
            "        </div>\n"
            '        <div class="hub-grid">\n'
            f"{cards}\n"
            "        </div>\n"
            "      </section>"
        )
    return "\n".join(out)


def kids_faq(cfg: dict, items: list, as_of: date) -> list[tuple[str, str]]:
    as_of_str = cfg["asOfDate"]
    kids = kids_items(items)
    kc = Counter(kids_kind(i) for i in kids)
    fest_rows = kids_active_festivals(items, as_of)
    feats = []
    for start, end, status, cls, i, pline in fest_rows:
        feats.append(i["title"])
    feat_txt = " · ".join(feats[:6])
    free_n = sum(1 for _, _, _, _, i, _ in fest_rows if "무료" in (festival_fee(i) or ""))
    camp_n = kc.get("camp", 0)
    email = cfg.get("contactEmail", "")
    faqs: list[tuple[str, str]] = []
    if fest_rows:
        faqs.append((
            "이번 겨울 아이랑 갈 만한 축제는 어디가 있어요?",
            f"{as_of_str} 기준 진행 중이거나 열릴 예정인 겨울 축제·행사는 {len(fest_rows)}곳이에요. "
            f"대표적으로 {feat_txt} 등이 있어요. 기간·장소·요금은 위 '겨울 축제·행사 일정' 표에서 한눈에 볼 수 있어요. "
            "축제 일정과 프로그램은 날씨와 현장 상황에 따라 바뀔 수 있으니 방문 전에 공식 페이지나 문의처에서 확인하세요.",
        ))
    faqs.append((
        "아이랑 가기 좋은 캠핑장은 어디서 찾나요?",
        f"전국 가족 캠핑장 {camp_n}곳을 지역별로 정리했어요. 일반야영장·자동차야영장·카라반·글램핑 같은 운영 형태를 카드에 표시했고, "
        "사이트 수와 운영 계절, 편의시설도 함께 적었어요. 운영 기간·요금·예약은 캠핑장 홈페이지나 고캠핑 상세정보에서 확인해야 해요.",
    ))
    faqs.append((
        "축제 기간과 입장료는 어디서 확인해요?",
        f"각 축제 카드와 위 표에 기간·장소·요금을 적어 두었어요. 진행 중·예정인 축제 {len(fest_rows)}곳 가운데 {free_n}곳은 무료로 안내돼 있고, "
        "일부 프로그램은 따로 비용이 들 수 있어요. 행사 일정·프로그램은 날씨와 현장 상황에 따라 변경될 수 있으니 방문 전에 공식 페이지나 문의처에서 확인하세요.",
    ))
    faqs.append((
        "캠핑장 예약은 이 페이지에서 하나요?",
        "아니요. 모아노트에서는 예약·결제를 하지 않고, 각 시설의 공식 페이지나 고캠핑 상세정보로 가는 링크만 제공해요. "
        "카드의 '공식 페이지' 또는 '고캠핑 상세' 버튼을 눌러 운영 기간·요금·예약 방법을 확인하세요.",
    ))
    faqs.append((
        "지역별로 어떤 나들이가 있는지 한눈에 볼 수 있나요?",
        "네. 위의 '지역' 칩에서 17개 시·도를 누르면 해당 지역만, '유형' 칩에서 겨울 축제·행사, 관광지·체험, 가족 캠핑장, 체험단만 골라 볼 수 있어요. "
        "검색칸에 '눈썰매', '글램핑', '인천'처럼 입력하면 103곳 중에서 바로 찾아줘요.",
    ))
    faqs.append((
        "정보가 실제와 다른데 어디에 알려요?",
        f"{email} 로 공고 링크와 다른 점을 적어 보내 주시면 원문을 다시 확인한 뒤 바로 고쳐요.",
    ))
    faqs.append((
        "이 페이지 정보는 언제 기준인가요?",
        f"{as_of_str} 기준이에요. 한국관광공사 대한민국 구석구석·고캠핑의 공식 공개 정보와 체험단 플랫폼 원본 공고를 정리했어요. "
        "운영 시간·요금·일정은 바뀔 수 있으니 방문 전에 각 카드의 공식 페이지에서 최신 내용을 확인하세요.",
    ))
    return faqs


def kids_parts(cfg: dict, items: list, base: str, as_of: date) -> dict:
    site = cfg["siteName"]
    as_of_str = cfg["asOfDate"]
    urgent_days = cfg.get("urgentDays", 7)
    kids = kids_items(items)
    kc = Counter(kids_kind(i) for i in kids)
    fest_rows = kids_active_festivals(items, as_of)
    faqs = kids_faq(cfg, items, as_of)
    chips = []
    for r in PROVINCES:
        n = sum(1 for i in kids if i["region"] == r)
        chips.append(f'<a class="jump-chip" href="#region-{REGION_SLUG[r]}">{esc(r)} <small>{n}</small></a>')
    region_defs = [("all", "전체", len(kids))] + [
        (r, r, sum(1 for i in kids if i["region"] == r)) for r in PROVINCES
    ]
    type_defs = [
        ("all", "전체", len(kids)),
        ("fest", "축제", kc.get("fest", 0)),
        ("tour", "관광지·체험", kc.get("tour", 0)),
        ("camp", "캠핑장", kc.get("camp", 0)),
        ("exp", "체험단", kc.get("exp", 0)),
    ]
    tools = hub_tools_html(
        "kids", len(kids), "곳",
        "축제·캠핑장·지역 검색",
        region_defs, "유형", type_defs,
    )
    lead = (
        "겨울 방학과 연말, 아이와 어디 가볼까 고민될 때 보는 전국 나들이 정리예요. "
        "한국관광공사 공식 정보(대한민국 구석구석·고캠핑)에서 가져온 겨울 축제·행사, 관광지·체험·문화시설, 가족 캠핑장을 17개 시·도별로 모았어요."
    )
    answer = (
        f"{as_of_str} 기준 전국 17개 시·도에서 아이와 함께 갈 수 있는 겨울 축제·행사 {kc.get('fest', 0)}곳, "
        f"관광지·체험·문화시설 {kc.get('tour', 0)}곳, 가족 캠핑장 {kc.get('camp', 0)}곳, 체험단 {kc.get('exp', 0)}곳을 모았어요. "
        "축제 일정은 맨 위 표에서, 지역별 관광지·캠핑장은 지역 바로가기에서 확인하세요."
    )
    meta_chips = (
        f"<span>기준일 <b>{esc(as_of_str)}</b></span>"
        f"<span>겨울 축제 <b>{kc.get('fest', 0)}</b></span>"
        f"<span>관광지·체험 <b>{kc.get('tour', 0)}</b></span>"
        f"<span>캠핑장 <b>{kc.get('camp', 0)}</b></span>"
        f"<span>전체 <b>{len(kids)}곳</b></span>"
    )
    title = f"전국 아이랑 가볼 만한 축제·관광지·캠핑장 총정리 ({as_of_str} 기준) · {site}"
    og_title = f"전국 아이랑 가볼 만한 축제·관광지·캠핑장 · {site}"
    desc = (
        f"{as_of_str} 기준 전국 17개 시·도 아이랑 나들이 {len(kids)}곳을 지역별로 정리했습니다. "
        f"겨울 축제·행사 {kc.get('fest', 0)}곳, 관광지·체험·문화시설 {kc.get('tour', 0)}곳, 가족 캠핑장 {kc.get('camp', 0)}곳의 "
        "기간·장소·요금·공식 링크를 한눈에 확인하세요."
    )
    sources = (
        "<strong>자료 안내</strong>\n"
        f"<p>이 페이지는 한국관광공사 대한민국 구석구석·고캠핑의 공식 공개 정보와 체험단 플랫폼(디너의여왕·강남맛집) 원본 공고를 "
        f"{esc(as_of_str)} 기준으로 정리했어요. 축제 기간·운영 시간·요금은 날씨와 현장 사정에 따라 바뀔 수 있으니 방문 전에 "
        "각 카드의 공식 페이지에서 다시 확인하세요.</p>\n"
        f'<p class="hub-sources-links"><a href="museum-booking.html">박물관·과학관 예약 시간표 →</a> · '
        '<a href="index.html">오늘의 공고 보기 →</a> · '
        '<a href="about.html">모아노트 수집·출처 원칙</a></p>'
    )
    return {
        "TITLE": esc(title),
        "OG_TITLE": esc(og_title),
        "META_DESCRIPTION": esc(desc),
        "KEYWORDS": esc("아이랑 가볼만한 곳, 겨울 축제, 겨울방학 아이랑, 가족 캠핑장, 전국 축제 일정, 아이랑 나들이, 관광지, 체험, 문화시설, 17개 시도"),
        "JSONLD": jsonld_kids(cfg, items, base, as_of),
        "HERO_CLASS": "hero-kids",
        "HUB_CLASS": "hub-kids",
        "EYEBROW": "전국 아이랑 나들이 · 겨울 축제·관광지·캠핑장",
        "H1": "전국 아이랑 가볼 만한 축제·관광지·캠핑장",
        "LEAD": lead,
        "ANSWER": answer,
        "META_CHIPS": meta_chips,
        "REGION_CHIPS": "".join(chips),
        "HUB_TOOLS": tools,
        "FESTIVAL_TABLE": kids_festival_table(cfg, items, as_of),
        "FESTIVAL_COUNT": str(len(fest_rows)),
        "REGION_SECTIONS": kids_region_sections(cfg, items, as_of, urgent_days),
        "FAQ_HTML": faq_details_html(faqs),
        "SOURCES": sources,
    }


def jsonld_kids(cfg: dict, items: list, base: str, as_of: date) -> str:
    kids = kids_items(items)
    page_url = f"{base}/kids-weekend"
    els = []
    for pos, i in enumerate(kids, 1):
        kind = kids_kind(i)
        klabel, _ = KIDS_KIND[kind]
        props = [
            prop("지역", i["region"] + (f" · {i['regionDetail']}" if i.get("regionDetail") else "")),
            prop("유형", klabel),
        ]
        if kind == "fest":
            pt = festival_period_text(i)
            if pt:
                props.append(prop("기간", pt))
            place = festival_place(i)
            if place:
                props.append(prop("장소", place))
            fee = festival_fee(i)
            if fee:
                props.append(prop("요금", fee))
        thing = {"@type": "Thing", "name": i["title"], "description": i["summary"], "url": i["url"],
                 "additionalProperty": props}
        els.append({"@type": "ListItem", "position": pos, "url": i["url"], "name": i["title"], "item": thing})
    item_list = {
        "@type": "ItemList", "@id": f"{page_url}#itemlist",
        "name": f"전국 아이랑 가볼 만한 축제·관광지·캠핑장 ({cfg['asOfDate']} 기준)",
        "description": "전국 17개 시·도 아이랑 나들이 — 겨울 축제·행사, 관광지·체험·문화시설, 가족 캠핑장, 체험단",
        "numberOfItems": len(kids),
        "itemListOrder": "https://schema.org/ItemListUnordered",
        "itemListElement": els,
    }
    return jsonld_hub(
        cfg, base, "kids-weekend",
        "전국 아이랑 가볼 만한 축제·관광지·캠핑장",
        f"{cfg['asOfDate']} 기준 전국 17개 시·도 아이랑 나들이 {len(kids)}곳을 지역별로 정리한 페이지입니다.",
        cfg["asOfDate"], "전국 아이랑 가볼 만한 축제·관광지·캠핑장", kids_faq(cfg, items, as_of), item_list,
    )


# ============================================================================= 3. 전국 17개 시·도 지원금·정책·대출 (청약 제외)
def benefit_items(items: list) -> list:
    """지원금·정책·대출만. 청약홈 공고(청약)는 /housing-subscriptions 로 따로 보낸다."""
    return [i for i in items if i.get("category") in ("지원금·청약", "지원금") and not is_cheongyak(i)]


def housing_items(items: list) -> list:
    """청약홈에 올라온 실제 주택 청약·분양 공고만."""
    return [i for i in items if is_cheongyak(i)]


def benefit_kind(item: dict) -> tuple[str, str]:
    ch = (item.get("channel") or "").strip()
    if is_cheongyak(item):
        return ("청약 공고", "k-house")
    if item.get("id", "").startswith("sub-"):
        return ("정책·대출", "k-policy")
    return ("지역 지원금", "k-sub")


def benefits_region_order(cfg: dict, items: list) -> list[tuple[str, list]]:
    ben = benefit_items(items)
    out = []
    for r in cfg["regions"]:
        arr = [i for i in ben if i["region"] == r]
        if not arr:
            continue
        arr.sort(key=lambda it: (0 if it.get("deadline") else 1, it.get("deadline") or "9999-99-99", it["id"]))
        out.append((r, arr))
    return out


def benefit_card_html(item: dict, as_of: date, urgent_days: int) -> str:
    klabel, kcls = benefit_kind(item)
    kind_key = "policy" if kcls == "k-policy" else "sub"
    dday = ""
    if item.get("deadline"):
        d = dday_info(item, as_of, urgent_days)
        dday = f'<span class="dday {d["cls"]}">{esc(d["label"])}</span>'
    parts = [f'<article class="hub-card" id="item-{esc(item["id"])}" data-kind="{kind_key}" data-save-id="{esc(item["id"])}">']
    parts.append(cover_html(item, "청약" if kcls == "k-house" else "지원금", klabel))
    parts.append(
        f'<div class="hub-card-top"><span class="badge badge-region">{esc(item["region"])}</span>'
        f'<span class="badge badge-kind {kcls}">{esc(klabel)}</span>{dday}</div>'
    )
    parts.append(f'<p class="hub-card-provider">{esc(item.get("provider") or "")}</p>')
    parts.append(f'<h3 class="hub-card-title" title="{esc(item["title"])}">{esc(item["title"])}</h3>')
    parts.append(f'<p class="hub-card-summary" title="{esc(item["summary"])}">{esc(item["summary"])}</p>')
    pts = card_highlights(item)[:4]
    if pts:
        parts.append('<ul class="hub-card-points">' + "".join(f"<li>{esc(h)}</li>" for h in pts) + "</ul>")
    if item.get("deadline"):
        dl_note = f'<small>{esc(item["deadlineNote"])}</small>' if item.get("deadlineNote") else ""
        dtxt = f'{esc(deadline_label(item["deadline"]))}{dl_note}'
    else:
        dtxt = esc(item.get("statusLabel") or "상시")
    chan = item.get("channel") or "-"
    parts.append(
        '<dl class="hub-facts">'
        f'<div><dt>신청 방법</dt><dd title="{esc(chan)}">{esc(chan)}</dd></div>'
        f'<div><dt>신청 기간</dt><dd title="{esc((item.get("deadline") or "") + " " + (item.get("deadlineNote") or "") + " " + (item.get("statusLabel") or ""))}">{dtxt}</dd></div>'
        "</dl>"
    )
    if item.get("note"):
        parts.append(f'<p class="hub-card-note" title="{esc(item["note"])}">{esc(item["note"])}</p>')
    also = _also_links(item)
    if also:
        parts.append(also)
    parts.append(
        '<div class="hub-card-foot">'
        f'<span class="hub-card-from" title="{esc(public_source(item.get("sourceName") or ""))}">'
        f'{esc(public_source(item.get("sourceName") or ""))}</span>'
        f"{_origin_btn(item)}</div>"
    )
    parts.append("</article>")
    return "\n".join(parts)


def benefits_region_chips(cfg: dict, items: list) -> str:
    order = dict((r, len(arr)) for r, arr in benefits_region_order(cfg, items))
    chips = []
    for r in cfg["regions"]:
        n = order.get(r, 0)
        label = "전국 공통" if r == "전국" else r
        chips.append(f'<a class="jump-chip" href="#region-{REGION_SLUG[r]}">{esc(label)} <small>{n}</small></a>')
    return "".join(chips)


def benefits_sections(cfg: dict, items: list, as_of: date, urgent_days: int) -> str:
    out = []
    for r, arr in benefits_region_order(cfg, items):
        kc = Counter(benefit_kind(i)[0] for i in arr)
        bd = " · ".join(f"{k} {v}" for k, v in kc.items())
        heading = "전국 공통 지원금·정책·대출" if r == "전국" else f"{r} 지원금·정책·대출"
        cards = "\n".join("          " + benefit_card_html(it, as_of, urgent_days) for it in arr)
        out.append(
            f'      <section class="hub-section hub-region" id="region-{REGION_SLUG[r]}" data-region="{esc(r)}">\n'
            f'        <div class="hub-section-head hub-region-head">\n'
            f'          <h2>{esc(heading)}</h2>\n'
            f'          <span class="hub-count"><b>{len(arr)}</b>건 · {esc(bd)}</span>\n'
            "        </div>\n"
            '        <div class="hub-grid">\n'
            f"{cards}\n"
            "        </div>\n"
            "      </section>"
        )
    return "\n".join(out)


def benefits_faq(cfg: dict, items: list, as_of: date) -> list[tuple[str, str]]:
    as_of_str = cfg["asOfDate"]
    ben = benefit_items(items)
    nat = [i for i in ben if i["region"] == "전국"]
    local = [i for i in ben if i["region"] != "전국"]
    chan = Counter((i.get("channel") or "").strip() for i in ben)
    deadline_n = sum(1 for i in ben if i.get("deadline"))
    policy_n = sum(1 for i in ben if benefit_kind(i)[0] == "정책·대출")
    email = cfg.get("contactEmail", "")
    top3 = " · ".join(f"{k} {v}건" for k, v in chan.most_common(3))
    nat_examples = " · ".join(i["title"] for i in nat[:4])
    faqs: list[tuple[str, str]] = [
        (
            "내 지역 지원금은 어디서 신청해요?",
            f"지역마다 달라요. 이 페이지에 정리된 {len(ben)}건의 신청 방법을 보면 {top3} 순으로 많아요. "
            "신청 방법과 공식 안내 링크는 각 카드에 적어 두었으니, 카드의 '신청 방법'을 먼저 보고 공식 페이지로 이동하세요. "
            "온라인·방문 신청으로 적힌 사업은 두 방법 모두 가능하다는 뜻이에요.",
        ),
        (
            "신청 전 꼭 확인할 것은 뭔가요?",
            "거주지 요건(시·군·구), 가구 소득·연령·자녀 수 같은 대상 조건, 신청 기간(상시인지 기간 한정인지), 신청 방법과 준비 서류를 먼저 확인하세요. "
            f"이 페이지는 {as_of_str} 기준 공식 공개 자료를 요약한 것이라, 실제 대상 조건과 지급 금액은 꼭 공식 안내 페이지나 담당 주민센터에서 다시 확인해야 해요.",
        ),
        (
            "상시 신청과 기간 제한은 어떻게 구분하나요?",
            "카드의 '신청 기간'에 '상시 신청'처럼 적힌 사업은 별도 마감일 없이 진행돼요. "
            f"날짜가 정해진 공고는 카드 오른쪽 위에 D-day를 붙였고, 지금 기준 마감일이 있는 공고는 {deadline_n}건이에요. "
            "상시 사업도 예산이 소진되면 일찍 끝날 수 있으니 신청 전에 공식 페이지를 확인하세요.",
        ),
        (
            "정책·대출 소식도 있나요?",
            f"네. 이 페이지에는 정책·대출 소식 {policy_n}건을 함께 담았어요. "
            "보금자리론 금리, 버팀목 전세대출, 주거급여, 다자녀 감면, 각종 수당처럼 전국 공통으로 해당되는 제도는 맨 위 '전국 공통'에 모아 두었어요. "
            "각 카드의 공식 안내 페이지에서 신청 조건과 방법을 확인하세요.",
        ),
        (
            "아파트 청약 공고는 어디서 보나요?",
            "청약홈에 올라온 아파트 청약·분양 공고는 이 페이지가 아니라 별도의 '청약' 정리 페이지에서 따로 모아 보여드려요. "
            "홈의 '오늘의 공고'에는 체험단·예약 오픈·핫딜만 싣고, 지원금·청약·아이랑 나들이는 각각 전용 정리 페이지에서 볼 수 있어요.",
        ),
    ]
    if nat:
        faqs.append((
            "전국 공통 지원금도 있나요?",
            f"네, 맨 위 '전국 공통'에 {len(nat)}건을 따로 모았어요. {nat_examples} 등이 있고, "
            "전국 어디에 살아도 조건에 맞으면 해당되는 제도예요. 세부 조건은 각 카드의 공식 안내 페이지에서 확인하세요.",
        ))
    faqs.append((
        "이 페이지에서 바로 신청할 수 있나요?",
        "아니요. 모아노트에서는 신청·결제를 하지 않아요. 각 카드의 '공식 안내' 또는 '원문 보기' 버튼으로 공식 페이지에 이동한 뒤 신청하면 돼요.",
    ))
    faqs.append((
        "지원금 정보가 실제와 다른데 어디에 알려요?",
        f"카드 내용이 공식 안내와 다르거나 이미 끝난 사업이 있다면 {email} 로 알려 주세요. 원문을 다시 확인한 뒤 바로 고치고, 수정 내역을 반영해요.",
    ))
    faqs.append((
        "이 페이지 정보는 언제 기준인가요?",
        f"{as_of_str} 기준이에요. 행정안전부 대한민국 공공서비스(혜택) 정보, 국토교통부·한국주택금융공사·보건복지부·고용노동부·농림축산식품부·한국도로공사 등 "
        "공식 공개 자료를 정리했어요. 신청 전에 각 카드의 공식 안내 페이지에서 최신 내용을 확인하세요.",
    ))
    return faqs


def benefits_parts(cfg: dict, items: list, base: str, as_of: date) -> dict:
    site = cfg["siteName"]
    as_of_str = cfg["asOfDate"]
    urgent_days = cfg.get("urgentDays", 7)
    ben = benefit_items(items)
    nat = [i for i in ben if i["region"] == "전국"]
    local = [i for i in ben if i["region"] != "전국"]
    provs = [r for r in PROVINCES if any(i["region"] == r for i in ben)]
    faqs = benefits_faq(cfg, items, as_of)
    lead = (
        "내 지역에서 받을 수 있는 지원금이 뭔지 한 번에 보기 어렵죠. "
        f"행정안전부 대한민국 공공서비스(혜택) 정보와 국토교통부·한국주택금융공사 등 공식 공고를 {as_of_str} 기준으로 모아서 "
        f"{len(provs)}개 시·도별로 정리했어요. 지원금·현금성 혜택과 정책·대출 소식을 함께 담았고, 아파트 청약 공고는 '청약' 페이지에 따로 모아 두었어요."
    )
    answer = (
        f"{as_of_str} 기준 이 페이지에는 전국 공통 {len(nat)}건과 17개 시·도 지역 사업 {len(local)}건, 모두 {len(ben)}건이 실려 있어요. "
        "시·도 이름을 누르면 해당 지역 지원금만 모아 볼 수 있고, 카드마다 신청 방법과 신청 기간, 공식 안내 링크가 붙어 있어요."
    )
    meta_chips = (
        f"<span>기준일 <b>{esc(as_of_str)}</b></span>"
        f"<span>전국 공통 <b>{len(nat)}</b></span>"
        f"<span>17개 시·도 <b>{len(local)}</b></span>"
        f"<span>전체 <b>{len(ben)}건</b></span>"
    )
    title = f"전국 17개 시·도 지원금·정책·대출 한눈에 보기 ({as_of_str} 기준) · {site}"
    og_title = f"전국 17개 시·도 지원금·정책·대출 한눈에 보기 · {site}"
    desc = (
        f"{as_of_str} 기준 전국 공통 지원금·정책 {len(nat)}건과 17개 시·도 지역 지원금·정책·대출 {len(local)}건을 "
        "지역별로 정리했습니다. 신청 방법·신청 기간·공식 안내 링크를 한 페이지에서 확인하세요."
    )
    sources = (
        "<strong>자료 안내</strong>\n"
        f"<p>이 페이지는 행정안전부 대한민국 공공서비스(혜택) 정보, 국토교통부·한국주택금융공사·보건복지부·고용노동부·농림축산식품부·한국도로공사 등 "
        f"공식 공개 자료를 {esc(as_of_str)} 기준으로 정리했어요. 대상 조건·지급 금액·신청 기간은 바뀔 수 있으니 신청 전에 "
        "각 카드의 공식 안내 페이지나 담당 주민센터에서 다시 확인하세요.</p>\n"
        f'<p class="hub-sources-links"><a href="housing-subscriptions.html">청약 공고 모아 보기 →</a> · '
        '<a href="index.html">오늘의 공고 보기 →</a> · '
        '<a href="about.html">모아노트 수집·출처 원칙</a></p>'
    )
    region_defs = [("all", "전체", len(ben))]
    for r, arr in benefits_region_order(cfg, items):
        label = "전국 공통" if r == "전국" else r
        region_defs.append((r, label, len(arr)))
    policy_n = sum(1 for i in ben if benefit_kind(i)[0] == "정책·대출")
    type_defs = [
        ("all", "전체", len(ben)),
        ("policy", "정책·대출", policy_n),
        ("sub", "지역 지원금", len(ben) - policy_n),
    ]
    tools = hub_tools_html(
        "benefits", len(ben), "건",
        "지원금·정책·지역 검색",
        region_defs, "유형", type_defs,
    )
    return {
        "TITLE": esc(title),
        "OG_TITLE": esc(og_title),
        "META_DESCRIPTION": esc(desc),
        "KEYWORDS": esc("전국 지원금, 시도 지원금, 지자체 지원금, 출산지원금, 육아 지원금, 다자녀 혜택, 정책 대출, 보금자리론, 전세대출, 17개 시도"),
        "JSONLD": jsonld_benefits(cfg, items, base, as_of),
        "HERO_CLASS": "hero-sub",
        "HUB_CLASS": "hub-sub",
        "EYEBROW": "전국 17개 시·도 · 지원금·정책·대출",
        "H1": "전국 17개 시·도 지원금·정책·대출 한눈에 보기",
        "LEAD": lead,
        "ANSWER": answer,
        "META_CHIPS": meta_chips,
        "REGION_CHIPS": benefits_region_chips(cfg, items),
        "HUB_TOOLS": tools,
        "REGION_SECTIONS": benefits_sections(cfg, items, as_of, urgent_days),
        "FAQ_HTML": faq_details_html(faqs),
        "SOURCES": sources,
    }


def jsonld_benefits(cfg: dict, items: list, base: str, as_of: date) -> str:
    page_url = f"{base}/nationwide-benefits"
    ordered = []
    for r, arr in benefits_region_order(cfg, items):
        ordered.extend(arr)
    els = []
    for pos, i in enumerate(ordered, 1):
        klabel, _ = benefit_kind(i)
        period = (f"{i['deadline']} {i.get('deadlineNote') or ''}".strip() if i.get("deadline")
                  else (i.get("statusLabel") or ""))
        props = [
            prop("지역", i["region"] + (f" · {i['regionDetail']}" if i.get("regionDetail") else "")),
            prop("분야", klabel),
            prop("신청 방법", i.get("channel") or ""),
            prop("신청 기간", period),
        ]
        thing = {"@type": "Thing", "name": i["title"], "description": i["summary"], "url": i["url"],
                 "additionalProperty": props}
        els.append({"@type": "ListItem", "position": pos, "url": i["url"], "name": i["title"], "item": thing})
    item_list = {
        "@type": "ItemList", "@id": f"{page_url}#itemlist",
        "name": f"전국 17개 시·도 지원금·정책·대출 ({cfg['asOfDate']} 기준)",
        "description": "전국 공통 지원금·정책과 17개 시·도 지역 지원금·정책·대출을 지역별로 정리한 목록",
        "numberOfItems": len(ordered),
        "itemListOrder": "https://schema.org/ItemListUnordered",
        "itemListElement": els,
    }
    return jsonld_hub(
        cfg, base, "nationwide-benefits",
        "전국 17개 시·도 지원금·정책·대출 한눈에 보기",
        f"{cfg['asOfDate']} 기준 전국 공통 지원금·정책과 17개 시·도 지역 지원금·정책·대출 {len(ordered)}건을 지역별로 정리한 페이지입니다.",
        cfg["asOfDate"], "전국 17개 시·도 지원금·정책·대출", benefits_faq(cfg, items, as_of), item_list,
    )


# ============================================================================= 4. 전국 청약·분양 공고 모음 (청약홈)
def _housing_sorted(items: list) -> list:
    hs = housing_items(items)
    return sorted(hs, key=lambda it: (0 if it.get("deadline") else 1, it.get("deadline") or "9999-99-99", it["id"]))


def _housing_regions(hs: list) -> list[tuple[str, list]]:
    out = []
    for r in PROVINCES:
        arr = [i for i in hs if i["region"] == r]
        if arr:
            out.append((r, arr))
    return out


def housing_table_html(cfg: dict, items: list, as_of: date) -> str:
    hs = _housing_sorted(items)
    urgent_days = cfg.get("urgentDays", 7)
    rows = []
    for i in hs:
        if i.get("deadline"):
            d = dday_info(i, as_of, urgent_days)
            dl = f'{esc(deadline_label(i["deadline"]))}<span class="dday {d["cls"]}">{esc(d["label"])}</span>'
            if i.get("deadlineNote"):
                dl += f'<small>{esc(i["deadlineNote"])}</small>'
        else:
            dl = esc(i.get("statusLabel") or "공고문 확인")
        rows.append(
            "        <tr>\n"
            f'          <td data-label="접수 마감" class="t-rule">{dl}</td>\n'
            f'          <td data-label="공고"><a class="t-title" href="#item-{esc(i["id"])}">{esc(i["title"])}</a>'
            f'<small>{esc(public_source(i.get("provider") or ""))}</small></td>\n'
            f'          <td data-label="지역" class="col-region">{esc(i["region"])}<small>{esc(i.get("regionDetail") or "")}</small></td>\n'
            f'          <td data-label="공급·분양가">{esc(i["summary"])}</td>\n'
            f'          <td data-label="청약홈 공고" class="col-link">{_origin_btn(i, "청약홈 공고 보기")}</td>\n'
            "        </tr>"
        )
    return (
        '<div class="hub-table-wrap">\n'
        '      <table class="hub-table hub-table-house">\n'
        f'        <caption>전국 청약·분양 공고 {len(hs)}건 접수 일정 ({esc(cfg["asOfDate"])} 기준 · 청약홈 공고)</caption>\n'
        "        <thead>\n"
        '          <tr><th scope="col" class="th-rule">접수 마감</th><th scope="col">공고</th><th scope="col">지역</th>'
        '<th scope="col">공급·분양가</th><th scope="col">청약홈 공고</th></tr>\n'
        "        </thead>\n"
        "        <tbody>\n"
        + "\n".join(rows)
        + "\n        </tbody>\n      </table>\n    </div>"
    )


def housing_summary_parts(item: dict) -> tuple[str, str, str]:
    """summary '공급 세대 · 분양가 · 기타' 를 (공급 세대, 분양가, 기타)로 나눈다."""
    segs = [s.strip() for s in (item.get("summary") or "").split(" · ") if s.strip()]
    supply = price = ""
    extra: list[str] = []
    for s in segs:
        if not price and "원" in s:
            m = re.match(r"^(.*?원)\s*(?:\(([^)]*)\))?\s*$", s)
            if m:
                price = m.group(1).strip()
                if m.group(2):
                    extra.append(m.group(2).strip())
                continue
        if not supply and ("세대" in s or "가구" in s):
            supply = s
            continue
        extra.append(s)
    if not supply and segs:
        supply = segs[0]
    return supply or "-", price or "-", " · ".join(extra)


def housing_card_html(item: dict, as_of: date, urgent_days: int) -> str:
    supply, price, extra = housing_summary_parts(item)
    if item.get("deadline"):
        d = dday_info(item, as_of, urgent_days)
        dl_date = deadline_label(item["deadline"])
        dl_note = f'<p class="deadline-note">{esc(item["deadlineNote"])}</p>' if item.get("deadlineNote") else ""
    else:
        d = {"cls": "none", "label": item.get("statusLabel") or "공고문 확인"}
        dl_date = item.get("statusLabel") or "공고문 확인"
        dl_note = ""
    ann = md_label(item["announceDate"]) if item.get("announceDate") else "공고문 확인"
    cond = item.get("condition") or "청약홈 공고문에서 확인"
    loc = item.get("region") or ""
    if item.get("regionDetail"):
        loc = f'{loc} · {item["regionDetail"]}'
    parts = [f'<article class="hub-card hub-house" id="item-{esc(item["id"])}" data-region="{esc(item["region"])}" data-save-id="{esc(item["id"])}">']
    parts.append(cover_html(item, "청약", "청약"))
    parts.append(
        f'<div class="hub-card-top"><span class="badge badge-region">{esc(item["region"])}</span>'
        f'<span class="badge badge-kind k-house">청약 공고</span></div>'
    )
    parts.append(f'<p class="hub-card-provider">{esc(public_source(item.get("provider") or ""))}</p>')
    parts.append(f'<h3 class="hub-card-title" title="{esc(item["title"])}">{esc(item["title"])}</h3>')
    parts.append(
        f'<div class="deadline-callout {d["cls"]}">'
        f'<div class="deadline-head"><span class="deadline-k">접수 마감</span>'
        f'<span class="dday {d["cls"]}">{esc(d["label"])}</span></div>'
        f'<strong class="deadline-date">{esc(dl_date)}</strong>{dl_note}</div>'
    )
    parts.append(
        '<dl class="hub-facts hub-house-facts">'
        f'<div class="wide price"><dt>분양가</dt><dd>{esc(price)}</dd></div>'
        f'<div class="wide"><dt>지역</dt><dd>{esc(loc)}</dd></div>'
        f'<div><dt>공급 세대</dt><dd>{esc(supply)}</dd></div>'
        f'<div><dt>당첨자 발표</dt><dd>{esc(ann)}</dd></div>'
        f'<div class="wide"><dt>청약 자격</dt><dd>{esc(cond)}</dd></div>'
        '</dl>'
    )
    if extra:
        parts.append(f'<p class="hub-card-summary" title="{esc(extra)}">{esc(extra)}</p>')
    pts = list(item.get("highlights") or [])[:4]
    if pts:
        parts.append('<ul class="hub-card-points">' + "".join(f"<li>{esc(h)}</li>" for h in pts) + "</ul>")
    if item.get("note"):
        parts.append(f'<p class="hub-card-note" title="{esc(item["note"])}">{esc(item["note"])}</p>')
    also = _also_links(item)
    if also:
        parts.append(also)
    parts.append(
        '<div class="hub-card-foot">'
        f'<span class="hub-card-from" title="{esc(public_source(item.get("sourceName") or ""))}">'
        f'{esc(public_source(item.get("sourceName") or ""))}</span>'
        f'{_origin_btn(item, "청약홈 공고 보기")}</div>'
    )
    parts.append("</article>")
    return "\n".join(parts)


def housing_region_chips(items: list) -> str:
    hs = _housing_sorted(items)
    chips = []
    for r, arr in _housing_regions(hs):
        chips.append(f'<a class="jump-chip" href="#region-{REGION_SLUG[r]}">{esc(r)} <small>{len(arr)}</small></a>')
    return "".join(chips)


def housing_sections(cfg: dict, items: list, as_of: date, urgent_days: int) -> str:
    hs = _housing_sorted(items)
    out = []
    for r, arr in _housing_regions(hs):
        cards = "\n".join("          " + housing_card_html(it, as_of, urgent_days) for it in arr)
        out.append(
            f'      <section class="hub-section hub-region" id="region-{REGION_SLUG[r]}" data-region="{esc(r)}">\n'
            f'        <div class="hub-section-head hub-region-head">\n'
            f'          <h2>{esc(r)} 청약·분양 공고</h2>\n'
            f'          <span class="hub-count"><b>{len(arr)}</b>건 · 청약홈 공고 · 접수 마감순</span>\n'
            "        </div>\n"
            '        <div class="hub-grid">\n'
            f"{cards}\n"
            "        </div>\n"
            "      </section>"
        )
    return "\n".join(out)


def housing_faq(cfg: dict, items: list, as_of: date) -> list[tuple[str, str]]:
    as_of_str = cfg["asOfDate"]
    hs = _housing_sorted(items)
    n = len(hs)
    email = cfg.get("contactEmail", "")
    if not n:
        return [
            ("청약·분양 공고는 어디서 확인하나요?",
             "지금 등록된 청약 공고가 없어요. 새 공고는 청약홈에 올라오는 대로 매일 아침 확인해 반영해요."),
            ("이 페이지 정보는 언제 기준인가요?", f"{as_of_str} 기준이에요."),
        ]
    names = " · ".join(i["title"] for i in hs)
    soon = hs[0]
    if soon.get("deadline"):
        sd = dday_info(soon, as_of, cfg.get("urgentDays", 7))
        soon_txt = f"{soon['title']} — {deadline_label(soon['deadline'])} 접수 마감({sd['label']})"
    else:
        soon_txt = f"{soon['title']}"
    rc = Counter(i["region"] for i in hs)
    reg_txt = " · ".join(f"{r} {rc[r]}건" for r in PROVINCES if rc.get(r))
    faqs: list[tuple[str, str]] = [
        (
            "지금 신청할 수 있는 청약·분양 공고는 몇 건인가요?",
            f"{as_of_str} 기준 청약홈에 올라온 전국 청약·분양 공고는 {n}건이에요. {reg_txt}으로 나뉘어 있고, {names}이에요. "
            f"가장 가까운 마감은 {soon_txt}이에요. 접수 일정은 공고마다 다르니 위 표에서 접수 마감일을 먼저 확인하세요.",
        ),
        (
            "청약 신청은 어디서 하나요?",
            "모든 공고는 청약홈(applyhome.co.kr)에서 인터넷으로 접수해요. 각 카드의 '청약홈 공고 보기' 버튼을 누르면 해당 공고 페이지로 바로 이동해 "
            "공고문·청약 자격·유의사항을 확인할 수 있어요. LH가 공급하는 공공분양은 LH 청약플러스 공고문도 함께 확인하면 편해요.",
        ),
        (
            "특별공급과 일반공급은 어떻게 다른가요?",
            "특별공급은 신혼부부·다자녀·생애최초·신생아·기관추천 등 자격 요건에 맞는 분이 먼저 신청하는 물량이에요. "
            "일반공급은 자격을 갖춘 무주택 세대가 청약통장 가입 기간·납입 횟수와 가점으로 경쟁해요. "
            "공급 세대 수는 각 공고 카드에 정리해 두었고, 세부 자격은 청약홈 공고문에서 확인하세요.",
        ),
        (
            "청약 일정은 어떤 순서로 진행되나요?",
            "보통 특별공급 → 1순위 → 2순위 순서로 접수하고, 당첨자 발표 → 서류 제출 → 계약 순서로 이어져요. "
            "카드의 '접수 마감'과 '당첨자 발표'를 확인해 두면 일정을 놓치지 않아요. 공고별 정확한 날짜는 청약홈 공고문을 기준으로 확인하세요.",
        ),
        (
            "청약 자격과 거주지 요건은 어디서 확인하나요?",
            "공고마다 해당 지역 거주 기간, 청약통장 가입 기간·예치금, 소득·자산 기준이 달라요. "
            "카드의 '청약 자격'에 핵심 요약을 적어 두었지만, 본인 자격에 맞는지는 꼭 청약홈 공고문 원문에서 확인하세요.",
        ),
        (
            "분양가와 공급 세대는 어떻게 확인하나요?",
            "각 카드 요약과 위 표에 공급 세대(특별·일반)와 분양가 범위를 적어 두었어요. "
            "같은 단지라도 층·타입별 분양가가 다를 수 있으니 청약홈 공고문의 분양가 표를 확인하세요.",
        ),
        (
            "정보가 실제와 다른데 어디에 알려요?",
            f"공고 내용이 청약홈 공고문과 다르거나 이미 마감된 공고가 있다면 {email} 로 알려 주세요. 원문을 다시 확인한 뒤 바로 고쳐요.",
        ),
        (
            "이 페이지 정보는 언제 기준인가요?",
            f"{as_of_str} 기준이에요. 청약홈 공고와 LH 청약플러스 공고문을 정리했어요. "
            "접수 일정·분양가·자격 요건은 바뀔 수 있으니 신청 전에 각 카드의 청약홈 공고문에서 최신 내용을 확인하세요.",
        ),
    ]
    return faqs


def housing_parts(cfg: dict, items: list, base: str, as_of: date) -> dict:
    site = cfg["siteName"]
    as_of_str = cfg["asOfDate"]
    urgent_days = cfg.get("urgentDays", 7)
    hs = _housing_sorted(items)
    n = len(hs)
    rc = Counter(i["region"] for i in hs)
    reg_txt = " · ".join(f"{r} {rc[r]}건" for r in PROVINCES if rc.get(r)) or "전국"
    if hs and hs[0].get("deadline"):
        soon = hs[0]
        sd = dday_info(soon, as_of, urgent_days)
        soon_txt = f"{soon['title']} — {deadline_label(soon['deadline'])} 접수 마감({sd['label']})"
    elif hs:
        soon_txt = hs[0]["title"]
    else:
        soon_txt = "등록된 공고 없음"
    region_n = len([r for r in PROVINCES if rc.get(r)])
    lead = (
        "청약 공고는 청약홈에 올라오는 공식 공고가 기준이에요. "
        "청약홈에 올라온 전국 청약·분양 공고를 모아서 접수 마감, 공급 세대, 분양가, 당첨자 발표일을 카드로 정리했어요. "
        "관심 있는 단지는 카드의 '청약홈 공고 보기'를 눌러 공고문 원문을 바로 확인하세요."
    )
    answer = (
        f"{as_of_str} 기준 청약홈에 올라온 청약·분양 공고는 {n}건이에요. {reg_txt}이고, 가장 가까운 마감은 {soon_txt}이에요. "
        "모든 공고는 청약홈 공식 공고 페이지로 바로 연결돼요."
    )
    meta_chips = (
        f"<span>기준일 <b>{esc(as_of_str)}</b></span>"
        f"<span>청약·분양 공고 <b>{n}건</b></span>"
        f"<span>지역 <b>{region_n}개 시·도</b></span>"
        "<span>청약홈 공식 공고</span>"
    )
    title = f"전국 청약·분양 공고 모음 ({as_of_str} 기준) · {site}"
    og_title = f"전국 청약·분양 공고 모음 · {site}"
    desc = (
        f"{as_of_str} 기준 청약홈에 올라온 전국 청약·분양 공고 {n}건을 지역별로 정리했습니다. "
        "접수 마감·공급 세대·분양가·당첨자 발표일과 청약홈 공식 공고 링크를 한눈에 확인하세요."
    )
    sources = (
        "<strong>자료 안내</strong>\n"
        f"<p>이 페이지는 청약홈에 올라온 공고와 LH 청약플러스 공고문을 {esc(as_of_str)} 기준으로 정리했어요. "
        "접수 일정·분양가·자격 요건은 바뀔 수 있으니 신청 전에 각 카드의 청약홈 공고문에서 다시 확인하세요.</p>\n"
        f'<p class="hub-sources-links"><a href="nationwide-benefits.html">지원금·정책·대출 모아 보기 →</a> · '
        '<a href="index.html">오늘의 공고 보기 →</a> · '
        '<a href="about.html">모아노트 수집·출처 원칙</a></p>'
    )
    return {
        "TITLE": esc(title),
        "OG_TITLE": esc(og_title),
        "META_DESCRIPTION": esc(desc),
        "KEYWORDS": esc("청약 공고, 청약 일정, 아파트 청약, 분양 공고, 청약홈, 공공분양, 특별공급, 일반공급, 경기 청약, 인천 청약"),
        "JSONLD": jsonld_housing(cfg, items, base, as_of),
        "HERO_CLASS": "hero-housing",
        "HUB_CLASS": "hub-housing",
        "EYEBROW": "전국 청약·분양 · 청약홈 공고 모음",
        "H1": "전국 청약·분양 공고 모음",
        "LEAD": lead,
        "ANSWER": answer,
        "META_CHIPS": meta_chips,
        "REGION_CHIPS": housing_region_chips(items),
        "HOUSING_TABLE": housing_table_html(cfg, items, as_of),
        "REGION_SECTIONS": housing_sections(cfg, items, as_of, urgent_days),
        "FAQ_HTML": faq_details_html(housing_faq(cfg, items, as_of)),
        "SOURCES": sources,
    }


def jsonld_housing(cfg: dict, items: list, base: str, as_of: date) -> str:
    hs = _housing_sorted(items)
    page_url = f"{base}/housing-subscriptions"
    els = []
    for pos, i in enumerate(hs, 1):
        period = (f"{i['deadline']} {i.get('deadlineNote') or ''}".strip() if i.get("deadline")
                  else (i.get("statusLabel") or ""))
        props = [
            prop("지역", i["region"] + (f" · {i['regionDetail']}" if i.get("regionDetail") else "")),
            prop("분야", "청약 공고"),
            prop("접수 마감", period),
            prop("당첨자 발표", i.get("announceDate") or ""),
            prop("청약 자격", i.get("condition") or ""),
        ]
        thing = {"@type": "Thing", "name": i["title"], "description": i["summary"], "url": i["url"],
                 "additionalProperty": props}
        els.append({"@type": "ListItem", "position": pos, "url": i["url"], "name": i["title"], "item": thing})
    item_list = {
        "@type": "ItemList", "@id": f"{page_url}#itemlist",
        "name": f"전국 청약·분양 공고 ({cfg['asOfDate']} 기준)",
        "description": "청약홈에 올라온 전국 청약·분양 공고 — 접수 일정·공급 세대·분양가·당첨자 발표",
        "numberOfItems": len(hs),
        "itemListOrder": "https://schema.org/ItemListUnordered",
        "itemListElement": els,
    }
    return jsonld_hub(
        cfg, base, "housing-subscriptions",
        "전국 청약·분양 공고 모음",
        f"{cfg['asOfDate']} 기준 청약홈에 올라온 전국 청약·분양 공고 {len(hs)}건을 지역별로 정리한 페이지입니다.",
        cfg["asOfDate"], "전국 청약·분양 공고 모음", housing_faq(cfg, items, as_of), item_list,
    )


# ----------------------------------------------------------------------------- JSON-LD
def prop(name: str, value: str) -> dict:
    return {"@type": "PropertyValue", "name": name, "value": value}


def jsonld_index(cfg: dict, items: list, base: str, as_of: date) -> str:
    urgent_days = cfg.get("urgentDays", 7)
    site = cfg["siteName"]
    org = {"@type": "Organization", "@id": f"{base}/#organization", "name": site, "url": f"{base}/",
           "logo": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png"}}
    website = {
        "@type": "WebSite",
        "@id": f"{base}/#website",
        "url": f"{base}/",
        "name": site,
        "alternateName": cfg.get("siteNameEn", site),
        "description": cfg.get("description", ""),
        "inLanguage": "ko-KR",
        "publisher": {"@id": f"{base}/#organization"},
        "potentialAction": {
            "@type": "SearchAction",
            "target": {"@type": "EntryPoint", "urlTemplate": f"{base}/?q={{search_term_string}}"},
            "query-input": "required name=search_term_string",
        },
    }
    elements = []
    # 홈 '오늘의 공고'와 같게 체험단·예약 오픈·핫딜만 담는다.
    # (지원금·청약·아이랑 나들이·박물관 예약은 각 전용 페이지 ItemList에 담는다.)
    home_items = [it for it in items if is_home_item(it)]
    for pos, it in enumerate(sort_for_static(home_items, as_of), 1):
        props = [
            prop("지역", it["region"] + (f" · {it['regionDetail']}" if it.get("regionDetail") else "")),
            prop("분류", tab_of(it)),
            prop("핵심 혜택", it["summary"]),
        ]
        if channel_label(it):
            props.append(prop("채널", channel_label(it)))
        if it.get("deadline"):
            props.append(prop("마감일", it["deadline"]))
        elif it.get("statusLabel"):
            props.append(prop("상태", it["statusLabel"]))
        r = ratio_info(it.get("competition"))
        if r:
            props.append(prop("경쟁률", r["text"]))
        if it.get("note"):
            props.append(prop("참고", it["note"]))
        if it["category"] == "예약 오픈":
            props += [
                prop("예약 오픈 규칙", it.get("open_rule", "")),
                prop("예약 오픈 상세", it.get("open_rule_detail", "")),
                prop("권장 연령", it.get("age_group", "")),
                prop("요금", it.get("fee", "")),
                prop("공식 예약 페이지", it.get("official_url", "")),
            ]
        if it.get("disclosure"):
            props.append(prop("제휴 고지", it["disclosure"]))
        props.append(prop("원문", it["url"]))
        thing = {
            "@type": "Thing",
            "name": f"[{it['region']}·{tab_of(it)}] {it['title']}",
            "description": it["summary"],
            "url": f"{base}/#item-{it['id']}",
            "additionalProperty": props,
        }
        elements.append({
            "@type": "ListItem",
            "position": pos,
            "url": f"{base}/#item-{it['id']}",
            "name": thing["name"],
            "item": thing,
        })
    item_list = {
        "@type": "ItemList",
        "@id": f"{base}/#itemlist",
        "name": f"{site} 전국 공고 모음 ({cfg['asOfDate']} 기준)",
        "description": cfg.get("description", ""),
        "numberOfItems": len(home_items),
        "itemListOrder": "https://schema.org/ItemListUnordered",
        "itemListElement": elements,
    }
    faq = {
        "@type": "FAQPage",
        "@id": f"{base}/#faq",
        "mainEntity": [
            {"@type": "Question", "name": q, "acceptedAnswer": {"@type": "Answer", "text": a}}
            for q, a in faq_list(cfg, items)
        ],
    }
    graph = {"@context": "https://schema.org", "@graph": [org, website, item_list, faq]}
    return json.dumps(graph, ensure_ascii=False, separators=(",", ":"))


def jsonld_about(cfg: dict, base: str, total: int) -> str:
    site = cfg["siteName"]
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "@id": f"{base}/#organization", "name": site, "url": f"{base}/",
             "logo": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png"},
             "email": cfg.get("contactEmail", "")},
            {"@type": "AboutPage", "@id": f"{base}/about.html#page", "url": f"{base}/about.html",
             "name": f"소개 · {site}", "inLanguage": "ko-KR", "about": {"@id": f"{base}/#organization"},
             "isPartOf": {"@id": f"{base}/#website"}},
            {"@type": "WebSite", "@id": f"{base}/#website", "url": f"{base}/", "name": site, "inLanguage": "ko-KR"},
        ],
    }
    return json.dumps(graph, ensure_ascii=False, indent=2)


def jsonld_privacy(cfg: dict, base: str) -> str:
    site = cfg["siteName"]
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "@id": f"{base}/privacy.html#page", "url": f"{base}/privacy.html",
             "name": f"개인정보처리방침 · {site}", "inLanguage": "ko-KR",
             "isPartOf": {"@id": f"{base}/#website"}},
            {"@type": "WebSite", "@id": f"{base}/#website", "url": f"{base}/", "name": site, "inLanguage": "ko-KR"},
        ],
    }
    return json.dumps(graph, ensure_ascii=False, indent=2)


def jsonld_terms(cfg: dict, base: str) -> str:
    site = cfg["siteName"]
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "@id": f"{base}/terms.html#page", "url": f"{base}/terms.html",
             "name": f"이용약관 · {site}", "inLanguage": "ko-KR",
             "isPartOf": {"@id": f"{base}/#website"}},
            {"@type": "WebSite", "@id": f"{base}/#website", "url": f"{base}/", "name": site, "inLanguage": "ko-KR"},
        ],
    }
    return json.dumps(graph, ensure_ascii=False, indent=2)


def jsonld_safety(cfg: dict, base: str) -> str:
    site = cfg["siteName"]
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "WebPage", "@id": f"{base}/safety.html#page", "url": f"{base}/safety.html",
             "name": f"체험단 사칭 피싱 주의 안내 · {site}", "inLanguage": "ko-KR",
             "isPartOf": {"@id": f"{base}/#website"}},
            {"@type": "WebSite", "@id": f"{base}/#website", "url": f"{base}/", "name": site, "inLanguage": "ko-KR"},
        ],
    }
    return json.dumps(graph, ensure_ascii=False, indent=2)


# ============================================================================= 가이드 (/guide/)
# 오리지널 안내 글. data/guides.json 의 guides[] 를 읽어 /guide/index.html 과
# /guide/<slug>.html 을 만들어 냅니다. 새 글은 guides 배열에 항목 하나만 추가하면 돼요.
#
# guides.json 항목 필드:
#   slug · file(=<slug>.html) · title · description(메타 설명) · excerpt(목록 카드용 한두 줄)
#   shortTitle(목록·링크에 쓰는 짧은 제목) · category · tone(book|sub|exp|kids|housing)
#   eyebrow · lead · answer(한 줄 요약) · chips[](히어로 배지) · keywords
#   publishedAt · updatedAt · readingMin · blocks[] · faq[{q,a}] · related[{label,href}]
#   sourceNote · (선택) hubClass
#
# blocks[] 에 쓸 수 있는 블록 type:
#   h2(id, text) · h3(text) · p(text) · list(style: dot|check|num, items[])
#   steps(items[{title,text}]) · callout(kind: note|warn, title, text)
#   table(head[], rows[][], caption, note)
#   booking_table(caption, note)      → data/items.json 의 예약 오픈 5곳 비교표 자동 생성
#   booking_cards                     → 기관별 회차·유의사항 카드 자동 생성
#   item_table(item_ids[], columns[{key,label}], caption, note)  → 항목을 items.json 에서 그대로 가져와 표로
#   platform_table(caption, note)     → 체험단 플랫폼별 공고 수·예시 공고 자동 생성
#   links(links[{label,href,desc}])
# text·items 안에서는 **굵게** 와 [링크 문구](주소) 만 쓸 수 있고 나머지는 자동 이스케이프됩니다.
# 링크 주소는 가이드 폴더 기준 상대경로(../museum-booking.html) 또는 https:// 주소를 씁니다.

GUIDE_TONES = {
    "book": {"badge": "cat-book", "main": "hub-book", "hero": "hero-book"},
    "sub": {"badge": "cat-sub", "main": "hub-sub", "hero": "hero-sub"},
    "exp": {"badge": "cat-exp", "main": "hub-exp", "hero": "hero-exp"},
    "kids": {"badge": "cat-kids", "main": "hub-kids", "hero": "hero-kids"},
    "housing": {"badge": "cat-housing", "main": "hub-housing", "hero": "hero-housing"},
}
_INLINE_LINK_RE = re.compile(r"\[([^\]]+)\]\(([^)\s]+)\)")
_TAG_RE = re.compile(r"<[^>]+>")


def load_guides() -> dict:
    p = ROOT / "data" / "guides.json"
    if not p.exists():
        return {"schemaVersion": 1, "guides": []}
    return json.loads(p.read_text(encoding="utf-8"))


def md_inline(value) -> str:
    """가이드 글 본문용 작은 표기: **굵게** 와 [링크](주소) 만 지원한다."""
    out = esc(value)
    out = re.sub(r"\*\*(.+?)\*\*", r"<strong>\1</strong>", out)

    def _link(m):
        label, url = m.group(1), m.group(2)
        if not re.match(r"^(https?://|\.\./|\./|/|#|mailto:|tel:)", url):
            return m.group(0)
        if url.startswith("http"):
            return f'<a href="{url}" target="_blank" rel="noopener noreferrer nofollow">{label}</a>'
        return f'<a href="{url}">{label}</a>'

    return _INLINE_LINK_RE.sub(_link, out)


def plain_text(value: str) -> str:
    s = _INLINE_LINK_RE.sub(lambda m: m.group(1), value or "")
    return re.sub(r"\*\*", "", s)


def guide_grid_table(head: list, rows: list, caption: str = "", note: str = "",
                     extra_class: str = "", raw: bool = False) -> str:
    """가이드 본문 공통 표. raw=True 면 셀을 이미 만든 HTML 로 보고 그대로 넣는다."""
    cell = (lambda v: str(v)) if raw else (lambda v: md_inline(v))
    ths = "".join(f'<th scope="col">{md_inline(h)}</th>' for h in head)
    body = []
    for row in rows:
        tds = []
        for idx, val in enumerate(row):
            if idx == 0:
                tds.append(f'<th scope="row">{cell(val)}</th>')
            else:
                label = plain_text(head[idx]) if idx < len(head) else ""
                tds.append(f'<td data-label="{esc(label)}">{cell(val)}</td>')
        body.append("        <tr>\n          " + "\n          ".join(tds) + "\n        </tr>")
    cap = f"<caption>{md_inline(caption)}</caption>\n        " if caption else ""
    cls = ("hub-table " + extra_class).strip()
    table = (
        '<div class="hub-table-wrap">\n'
        f'      <table class="{esc(cls)}">\n'
        f"        {cap}<thead>\n          <tr>{ths}</tr>\n        </thead>\n"
        "        <tbody>\n" + "\n".join(body) + "\n        </tbody>\n      </table>\n    </div>"
    )
    if note:
        table += f'\n      <p class="guide-table-note">{md_inline(note)}</p>'
    return table


def guide_booking_table_html(cfg: dict, items: list, caption: str = "", note: str = "") -> str:
    """예약 오픈 5곳 비교표 — data/items.json 의 확인된 값만 그대로 쓴다."""
    b = museum_items(items)
    head = ["기관명", "지역", "예약 오픈 시간", "대상 연령", "요금", "공식 예약"]
    rows = []
    for i in b:
        name = booking_display_name(i)
        off = i.get("official_url") or i["url"]
        label = i.get("official_url_label") or "공식 예약 페이지"
        prov = public_source(i.get("provider", ""))
        rows.append([
            f'<a class="t-title" href="#inst-{esc(i["id"])}">{esc(name)}</a><small>{esc(prov)}</small>',
            f'{esc(i["region"])}<small>{esc(i.get("regionDetail") or "")}</small>',
            f'<span class="t-rule-text">{esc(i.get("open_rule") or "공식 페이지에서 확인")}</span>'
            + (f'<small>{esc(i.get("open_rule_detail") or "")}</small>' if i.get("open_rule_detail") else ""),
            esc(i.get("age_group") or "공식 안내 참고"),
            esc(i.get("fee") or "공식 안내 참고"),
            f'<a class="btn-origin" href="{esc(off)}" target="_blank" rel="noopener noreferrer nofollow">{esc(label)} <span class="arrow" aria-hidden="true">↗</span></a>',
        ])
    # 예약 오픈 칸은 모바일에서 강조 상자로 보이도록 td.t-rule 스타일을 쓴다.
    ths = "".join(f'<th scope="col">{esc(h)}</th>' for h in head)
    body = []
    for row in rows:
        tds = [f'<th scope="row">{row[0]}</th>']
        for idx in range(1, len(row)):
            label = head[idx]
            cls = "col-region" if idx == 1 else ("t-rule" if idx == 2 else ("col-link" if idx == 5 else ""))
            cls_attr = f' class="{cls}"' if cls else ""
            tds.append(f'<td data-label="{esc(label)}"{cls_attr}>{row[idx]}</td>')
        body.append("        <tr>\n          " + "\n          ".join(tds) + "\n        </tr>")
    cap = caption or f"전국 국공립 박물관·과학관 {len(b)}곳 예약 오픈 시간 ({cfg['asOfDate']} 기준 · 각 기관 공식 누리집 확인)"
    table = (
        '<div class="hub-table-wrap">\n'
        '      <table class="hub-table hub-table-book guide-table guide-table-book">\n'
        f'        <caption>{esc(cap)}</caption>\n'
        f'        <thead>\n          <tr>{ths}</tr>\n        </thead>\n'
        "        <tbody>\n" + "\n".join(body) + "\n        </tbody>\n      </table>\n    </div>"
    )
    if note:
        table += f'\n      <p class="guide-table-note">{md_inline(note)}</p>'
    return table


def _guide_item_cell(it: dict, key: str, as_of: date, urgent_days: int) -> tuple[str, str]:
    if key == "title":
        return (
            f'<a class="t-title" href="{esc(it["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(it["title"])}</a>',
            "",
        )
    if key == "provider":
        return esc(public_source(it.get("provider", ""))), ""
    if key == "region":
        rd = it.get("regionDetail") or ""
        return esc(it["region"]) + (f"<small>{esc(rd)}</small>" if rd else ""), "col-region"
    if key == "summary":
        return esc(it.get("summary") or ""), ""
    if key == "condition":
        return esc(it.get("condition") or it.get("age_group") or "공식 안내 확인"), ""
    if key == "channel":
        return esc(it.get("channel") or ""), ""
    if key == "note":
        return esc(it.get("note") or ""), ""
    if key == "status":
        if it.get("deadline"):
            d = dday_info(it, as_of, urgent_days)
            return (
                f'<time datetime="{esc(it["deadline"])}">{esc(it["deadline"])}</time> '
                f'<span class="dday {d["cls"]}">{esc(d["label"])}</span>',
                "col-status",
            )
        return esc(it.get("statusLabel") or "상시"), "col-status"
    if key == "link":
        return _origin_btn(it), "col-link"
    return esc(str(it.get(key) or "")), ""


def guide_item_table_html(cfg: dict, items: list, block: dict, as_of: date, urgent_days: int) -> str:
    by_id = {i["id"]: i for i in items}
    ids = block.get("item_ids") or []
    missing = [x for x in ids if x not in by_id]
    if missing:
        sys.exit(f"guides.json item_table 에 없는 항목 id: {missing}")
    cols = block.get("columns") or [
        {"key": "title", "label": "제목"},
        {"key": "summary", "label": "내용"},
        {"key": "status", "label": "기간"},
    ]
    ths = "".join(f'<th scope="col">{esc(c["label"])}</th>' for c in cols)
    body = []
    for iid in ids:
        it = by_id[iid]
        tds = []
        for idx, c in enumerate(cols):
            html_cell, cls = _guide_item_cell(it, c["key"], as_of, urgent_days)
            if idx == 0:
                tds.append(f'<th scope="row">{html_cell}</th>')
            else:
                cls_attr = f' class="{cls}"' if cls else ""
                tds.append(f'<td data-label="{esc(c["label"])}"{cls_attr}>{html_cell}</td>')
        body.append("        <tr>\n          " + "\n          ".join(tds) + "\n        </tr>")
    caption = block.get("caption") or ""
    note = block.get("note") or ""
    table = (
        '<div class="hub-table-wrap">\n'
        '      <table class="hub-table guide-table guide-items">\n'
        f'        <caption>{md_inline(caption)}</caption>\n'
        f'        <thead>\n          <tr>{ths}</tr>\n        </thead>\n'
        "        <tbody>\n" + "\n".join(body) + "\n        </tbody>\n      </table>\n    </div>"
    )
    if note:
        table += f'\n      <p class="guide-table-note">{md_inline(note)}</p>'
    return table


def guide_platform_table_html(cfg: dict, items: list, caption: str = "", note: str = "") -> str:
    exps = [i for i in items if i.get("category") == "체험단"]
    groups: dict[str, list] = {}
    for it in exps:
        groups.setdefault(it.get("provider") or "기타", []).append(it)
    head = ["플랫폼·주최", "모아노트 공고", "지금 열린 공고 예시", "주로 보는 채널"]
    rows = []
    for prov, arr in sorted(groups.items(), key=lambda kv: (-len(kv[1]), kv[0])):
        name = re.sub(r"\s*\([^()]*\)\s*$", "", prov).strip()
        arr_sorted = sorted(arr, key=lambda a: (a.get("deadline") or "9999-99-99", a.get("listedAt") or "", a["id"]))
        ex = " · ".join(
            f'<a href="{esc(a["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(a["title"])}</a>'
            for a in arr_sorted[:2]
        )
        channels = []
        for a in arr:
            ch = (a.get("channel") or "").strip()
            if ch and ch not in channels:
                channels.append(ch)
        rows.append([
            f'<span class="t-title">{esc(name)}</span>',
            f'<span class="guide-plat-count">{len(arr)}건</span>',
            ex,
            esc(" · ".join(channels)) or "공고 참고",
        ])
    return guide_grid_table(
        head, rows,
        caption or f"모아노트에 공고가 올라온 공식 체험단 플랫폼 ({cfg['asOfDate']} 기준)",
        note, "guide-table guide-platforms", raw=True,
    )


def guide_blocks_html(cfg: dict, items: list, blocks: list, as_of: date, urgent_days: int) -> str:
    out = []
    for b in blocks:
        t = b.get("type")
        if t == "h2":
            id_attr = f' id="{esc(b["id"])}"' if b.get("id") else ""
            out.append(f"<h2{id_attr}>{md_inline(b.get('text', ''))}</h2>")
        elif t == "h3":
            out.append(f"<h3>{md_inline(b.get('text', ''))}</h3>")
        elif t == "p":
            out.append(f"<p>{md_inline(b.get('text', ''))}</p>")
        elif t == "list":
            style = b.get("style") or "dot"
            lis = "".join(f"<li>{md_inline(x)}</li>" for x in (b.get("items") or []))
            if style == "check":
                out.append(f'<ul class="check-list guide-check">{lis}</ul>')
            elif style == "num":
                out.append(f'<ol class="guide-steps">{lis}</ol>')
            else:
                out.append(f"<ul>{lis}</ul>")
        elif t == "steps":
            lis = []
            for s in (b.get("items") or []):
                if isinstance(s, dict):
                    lis.append(
                        f'<li><strong>{md_inline(s.get("title", ""))}</strong>'
                        f'<span>{md_inline(s.get("text", ""))}</span></li>'
                    )
                else:
                    lis.append(f"<li><span>{md_inline(s)}</span></li>")
            out.append('<ol class="guide-steps guide-num">' + "".join(lis) + "</ol>")
        elif t == "callout":
            kind = b.get("kind") or "note"
            cls = "note-box" + (" warn" if kind == "warn" else "")
            title = b.get("title") or ""
            t_html = f"<strong>{md_inline(title)}</strong>" if title else ""
            out.append(f'<div class="{cls}">{t_html}<p>{md_inline(b.get("text", ""))}</p></div>')
        elif t == "table":
            out.append(guide_grid_table(
                b.get("head") or [], b.get("rows") or [], b.get("caption") or "", b.get("note") or "",
                "guide-table",
            ))
        elif t == "booking_table":
            out.append(guide_booking_table_html(cfg, items, b.get("caption") or "", b.get("note") or ""))
        elif t == "booking_cards":
            out.append('<div class="guide-inst-list">\n' + museum_detail_html(items) + "\n</div>")
        elif t == "item_table":
            out.append(guide_item_table_html(cfg, items, b, as_of, urgent_days))
        elif t == "platform_table":
            out.append(guide_platform_table_html(cfg, items, b.get("caption") or "", b.get("note") or ""))
        elif t == "links":
            cards = []
            for l in (b.get("links") or []):
                desc = l.get("desc") or ""
                if desc:
                    cards.append(
                        f'<a class="guide-link-card" href="{esc(l["href"])}"><strong>{esc(l["label"])}</strong>'
                        f'<span>{esc(desc)}</span><span class="guide-link-arrow" aria-hidden="true">→</span></a>'
                    )
                else:
                    cards.append(
                        f'<a class="hub-pill" href="{esc(l["href"])}">{esc(l["label"])}'
                        '<span class="hub-pill-arrow" aria-hidden="true">→</span></a>'
                    )
            out.append('<nav class="guide-links" aria-label="함께 보면 좋은 페이지">' + "".join(cards) + "</nav>")
        else:
            sys.exit(f"guides.json 에 알 수 없는 블록 type: {t}")
    return "\n".join(out)


def guide_toc_html(blocks: list) -> str:
    hs = [b for b in blocks if b.get("type") == "h2" and b.get("id")]
    if len(hs) < 2:
        return ""
    lis = "".join(f'<li><a href="#{esc(b["id"])}">{esc(plain_text(b.get("text", "")))}</a></li>' for b in hs)
    return f'<nav class="guide-toc" aria-label="이 글의 목차"><strong>이 글의 목차</strong><ol>{lis}</ol></nav>'


def guide_faqs(g: dict) -> list[tuple[str, str]]:
    return [(q.get("q", ""), q.get("a", "")) for q in (g.get("faq") or [])]


def jsonld_guide_article(cfg: dict, g: dict, base: str) -> str:
    site = cfg["siteName"]
    url = f"{base}/guide/{g['file']}"
    org_id = f"{base}/#organization"
    site_id = f"{base}/#website"
    pub = g.get("publishedAt") or cfg["asOfDate"]
    mod = g.get("updatedAt") or pub
    faqs = g.get("faq") or []
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "@id": org_id, "name": site, "url": f"{base}/",
             "logo": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png"}},
            {"@type": "WebSite", "@id": site_id, "url": f"{base}/", "name": site,
             "alternateName": cfg.get("siteNameEn", site), "inLanguage": "ko-KR", "publisher": {"@id": org_id}},
            {"@type": "WebPage", "@id": f"{url}#webpage", "url": url, "name": g["title"],
             "description": g["description"], "inLanguage": "ko-KR", "datePublished": pub, "dateModified": mod,
             "isPartOf": {"@id": site_id}, "breadcrumb": {"@id": f"{url}#breadcrumb"},
             "primaryImageOfPage": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}"},
             "mainEntity": {"@id": f"{url}#article"}},
            {"@type": "Article", "@id": f"{url}#article", "headline": g["title"], "description": g["description"],
             "datePublished": pub, "dateModified": mod, "inLanguage": "ko-KR",
             "articleSection": g.get("category", "가이드"), "keywords": g.get("keywords", ""),
             "author": {"@id": org_id}, "publisher": {"@id": org_id},
             "mainEntityOfPage": {"@id": f"{url}#webpage"},
             "image": [{"@type": "ImageObject", "url": f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}",
                        "width": 1200, "height": 630}],
             "isAccessibleForFree": True},
            {"@type": "BreadcrumbList", "@id": f"{url}#breadcrumb", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": f"{site} 홈", "item": f"{base}/"},
                {"@type": "ListItem", "position": 2, "name": "가이드", "item": f"{base}/guide/"},
                {"@type": "ListItem", "position": 3, "name": g["title"], "item": url},
            ]},
        ],
    }
    if faqs:
        graph["@graph"].append({
            "@type": "FAQPage", "@id": f"{url}#faq",
            "mainEntity": [
                {"@type": "Question", "name": q.get("q", ""),
                 "acceptedAnswer": {"@type": "Answer", "text": q.get("a", "")}} for q in faqs
            ],
        })
    return json.dumps(graph, ensure_ascii=False, separators=(",", ":"))


def jsonld_guide_index(cfg: dict, guides: list, base: str) -> str:
    site = cfg["siteName"]
    url = f"{base}/guide/"
    org_id = f"{base}/#organization"
    site_id = f"{base}/#website"
    latest = max((g.get("updatedAt") or g.get("publishedAt") or cfg["asOfDate"] for g in guides), default=cfg["asOfDate"])
    els = []
    for pos, g in enumerate(guides, 1):
        gurl = f"{base}/guide/{g['file']}"
        els.append({
            "@type": "ListItem", "position": pos, "url": gurl, "name": g["title"],
            "item": {
                "@type": "Article", "headline": g["title"], "description": g["description"],
                "datePublished": g.get("publishedAt") or cfg["asOfDate"],
                "dateModified": g.get("updatedAt") or g.get("publishedAt") or cfg["asOfDate"],
                "url": gurl, "inLanguage": "ko-KR",
                "author": {"@id": org_id}, "publisher": {"@id": org_id},
            },
        })
    graph = {
        "@context": "https://schema.org",
        "@graph": [
            {"@type": "Organization", "@id": org_id, "name": site, "url": f"{base}/",
             "logo": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png"}},
            {"@type": "WebSite", "@id": site_id, "url": f"{base}/", "name": site,
             "alternateName": cfg.get("siteNameEn", site), "inLanguage": "ko-KR", "publisher": {"@id": org_id}},
            {"@type": "CollectionPage", "@id": f"{url}#webpage", "url": url,
             "name": f"모아노트 가이드 · {site}", "description": "예약 오픈 시간 비교, 2027년 가족 지원금 체크리스트, 체험단 사칭 피싱 구별법 등 직접 확인해 정리한 안내 글 모음",
             "inLanguage": "ko-KR", "dateModified": latest, "isPartOf": {"@id": site_id},
             "breadcrumb": {"@id": f"{url}#breadcrumb"}, "mainEntity": {"@id": f"{url}#itemlist"},
             "primaryImageOfPage": {"@type": "ImageObject", "url": f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}"}},
            {"@type": "BreadcrumbList", "@id": f"{url}#breadcrumb", "itemListElement": [
                {"@type": "ListItem", "position": 1, "name": f"{site} 홈", "item": f"{base}/"},
                {"@type": "ListItem", "position": 2, "name": "가이드", "item": url},
            ]},
            {"@type": "ItemList", "@id": f"{url}#itemlist", "name": "모아노트 가이드",
             "numberOfItems": len(guides), "itemListOrder": "https://schema.org/ItemListUnordered",
             "itemListElement": els},
        ],
    }
    return json.dumps(graph, ensure_ascii=False, separators=(",", ":"))


def guide_index_parts(cfg: dict, guides: list, items: list, base: str, as_of: date) -> dict:
    site = cfg["siteName"]
    latest = max((g.get("updatedAt") or g.get("publishedAt") or cfg["asOfDate"] for g in guides), default=cfg["asOfDate"])
    cards = []
    for idx, g in enumerate(guides, 1):
        tone = GUIDE_TONES.get(g.get("tone") or "sub", GUIDE_TONES["sub"])
        updated = g.get("updatedAt") or g.get("publishedAt") or cfg["asOfDate"]
        reading = f'읽는 시간 {g["readingMin"]}분 · ' if g.get("readingMin") else ""
        cards.append(
            f'      <a class="guide-card" href="{esc(g["file"])}">\n'
            f'        <span class="guide-card-top"><span class="badge badge-cat {tone["badge"]}">{esc(g.get("category", "가이드"))}</span>'
            f'<span class="guide-card-date">확인일 {esc(updated)}</span></span>\n'
            f'        <strong class="guide-card-title">{esc(g["title"])}</strong>\n'
            f'        <span class="guide-card-desc">{esc(g.get("excerpt") or g["description"])}</span>\n'
            f'        <span class="guide-card-foot"><span class="guide-card-meta">{reading}가이드 {idx:02d}</span>'
            f'<span class="guide-card-more">가이드 읽기 <span aria-hidden="true">→</span></span></span>\n'
            "      </a>"
        )
    desc = (
        f"{site} 가이드는 예약 오픈 시간 비교, 가족 지원금 체크리스트, 체험단 사칭 피싱 구별법처럼 "
        "자주 찾는 질문을 공식 누리집·공고에서 확인한 내용만으로 정리한 안내 글 모음입니다."
    )
    return {
        "TITLE": esc(f"모아노트 가이드 — 직접 확인해 정리한 안내 {len(guides)}편 · {site}"),
        "OG_TITLE": esc(f"모아노트 가이드 · {site}"),
        "META_DESCRIPTION": esc(desc),
        "KEYWORDS": esc("모아노트 가이드, 박물관 예약 꿀팁, 2027 지원금 체크리스트, 체험단 사칭 피싱 구별법, 육아 지원금, 아이랑 나들이 가이드"),
        "CANONICAL": f"{base}/guide/",
        "OG_IMAGE": f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}",
        "JSONLD": jsonld_guide_index(cfg, guides, base),
        "HUB_HEADER": hub_header_html(cfg, "guide", prefix="../"),
        "HUB_FOOTER": hub_footer_html(cfg, base, prefix="../"),
        "GUIDE_COUNT": str(len(guides)),
        "GUIDE_LATEST": esc(latest),
        "GUIDE_CARDS": "\n".join(cards),
        "RELATED_HUBS": hub_related_html(cfg, "guide", prefix="../"),
    }


def guide_article_parts(cfg: dict, g: dict, all_guides: list, items: list, base: str,
                        as_of: date, urgent_days: int) -> dict:
    site = cfg["siteName"]
    tone = GUIDE_TONES.get(g.get("tone") or "sub", GUIDE_TONES["sub"])
    url = f"{base}/guide/{g['file']}"
    blocks = g.get("blocks") or []
    body = guide_blocks_html(cfg, items, blocks, as_of, urgent_days)
    toc = guide_toc_html(blocks)
    if toc:
        body = toc + "\n" + body
    faqs = guide_faqs(g)
    updated = g.get("updatedAt") or g.get("publishedAt") or cfg["asOfDate"]
    chips = f"<span>확인일 <b>{esc(updated)}</b></span>"
    if g.get("readingMin"):
        chips += f"<span>읽는 시간 <b>{g['readingMin']}분</b></span>"
    chips += "".join(f"<span>{esc(c)}</span>" for c in (g.get("chips") or []))
    others = []
    for og in all_guides:
        if og["slug"] == g["slug"]:
            continue
        otone = GUIDE_TONES.get(og.get("tone") or "sub", GUIDE_TONES["sub"])["badge"]
        others.append(
            f'<a class="guide-more-card" href="{esc(og["file"])}">'
            f'<span class="badge badge-cat {otone}">{esc(og.get("category", "가이드"))}</span>'
            f'<strong>{esc(og.get("shortTitle") or og["title"])}</strong>'
            '<span class="guide-more-arrow" aria-hidden="true">→</span></a>'
        )
    related = []
    for r in (g.get("related") or []):
        related.append(
            f'<a class="hub-pill" href="{esc(r["href"])}"><span class="hub-pill-dot" aria-hidden="true"></span>'
            f'{esc(r["label"])}<span class="hub-pill-arrow" aria-hidden="true">→</span></a>'
        )
    source_links = [f'<a href="{esc(r["href"])}">{esc(r["label"])} →</a>' for r in (g.get("related") or [])]
    source_links.append('<a href="../about.html">모아노트 수집·출처 원칙</a>')
    sources = (
        "<strong>자료 안내</strong>\n"
        f"<p>{esc(g.get('sourceNote') or '')}</p>\n"
        f'<p class="hub-sources-links">{" · ".join(source_links)}</p>'
    )
    return {
        "TITLE": esc(f"{g['title']} · {site}"),
        "OG_TITLE": esc(g["title"]),
        "META_DESCRIPTION": esc(g["description"]),
        "KEYWORDS": esc(g.get("keywords", "")),
        "CANONICAL": url,
        "OG_IMAGE": f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}",
        "JSONLD": jsonld_guide_article(cfg, g, base),
        "HUB_HEADER": hub_header_html(cfg, "guide", prefix="../"),
        "HUB_FOOTER": hub_footer_html(cfg, base, prefix="../"),
        "HUB_CLASS": tone["main"] + " guide-main",
        "HERO_CLASS": tone["hero"],
        "EYEBROW": esc(g.get("eyebrow") or "모아노트 가이드"),
        "H1": esc(g["title"]),
        "LEAD": esc(g["lead"]),
        "ANSWER": esc(g["answer"]),
        "META_CHIPS": chips,
        "BODY_HTML": body,
        "FAQ_HTML": faq_details_html(faqs),
        "OTHER_GUIDES": "".join(others),
        "RELATED_LINKS": "".join(related) if related else
            '<span class="related-label">모아노트</span><a class="hub-pill" href="../index.html">모아노트 홈 →</a>',
        "SOURCES": sources,
    }


def guide_cta_html(cfg: dict, guides: list) -> str:
    """홈 상단 ‘전용 정리 페이지’ 바로 아래에 붙는 컴팩트 가이드 링크."""
    if not guides:
        return ""
    latest = guides[-1]
    return (
        '<a class="guide-cta" href="guide/">'
        '<span class="guide-cta-emoji" aria-hidden="true">📚</span>'
        '<span class="guide-cta-body">'
        f'<strong class="guide-cta-title">모아노트 가이드<span class="guide-cta-count">{len(guides)}편</span></strong>'
        f'<span class="guide-cta-desc">최신 · {esc(latest.get("shortTitle") or latest["title"])}</span>'
        '</span>'
        '<span class="guide-cta-arrow" aria-hidden="true">→</span>'
        '</a>'
    )


# ----------------------------------------------------------------------------- llms.txt
def llms_txt(cfg: dict, items: list, base: str, as_of: date, guides: list | None = None) -> str:
    urgent_days = cfg.get("urgentDays", 7)
    site = cfg["siteName"]
    booking = [i for i in items if i["category"] == "예약 오픈"]
    counts = Counter(tab_of(i) for i in items)
    home_n = sum(1 for i in items if is_home_item(i))
    cheongyak_n = sum(1 for i in items if is_cheongyak(i))
    kids_n = sum(1 for i in items if i["category"] == "아이랑 나들이")
    ben_n = len(benefit_items(items))
    region_counts = Counter(i["region"] for i in items)
    urgent_n = sum(1 for i in items if is_home_item(i) and i.get("deadline") and 0 <= (parse_ymd(i["deadline"]) - as_of).days <= urgent_days)

    L = []
    L.append(f"# {site} ({cfg.get('siteNameEn', 'MoaNote')})")
    L.append("")
    L.append(f"> 전국 체험단·예약 오픈·핫딜 공고와 지원금·청약·아이랑 나들이·박물관 예약 전용 정리 페이지를 제공하는 한국어 공고 모음 사이트입니다. 모든 항목에 공개 원문 URL이 있으며, 데이터 기준일은 {cfg['asOfDate']}(KST)입니다.")
    L.append("")
    L.append("## 기본 정보")
    L.append(f"- 사이트 이름: {site} ({cfg.get('siteNameEn', '')})")
    L.append(f"- 기준일: {cfg['asOfDate']} (KST) · 마감 D-day는 오늘 날짜 기준 자동 계산")
    L.append(f"- 총 공고: {len(items)}건 — 홈 '오늘의 공고' {home_n}건(체험단·예약 오픈·핫딜) + 전용 정리 페이지: 지원금 {ben_n}건 · 청약 {cheongyak_n}건 · 아이랑 나들이 {kids_n}곳 · 박물관·과학관 예약 {len(booking)}곳 · 마감 임박 {urgent_n}건({urgent_days}일 내 마감)")
    L.append(f"- 홈에는 체험단·예약 오픈·핫딜만 싣고, 지원금·청약·아이랑 나들이·박물관 예약은 홈 상단 4색 바로가기 버튼과 머리글 메뉴에서 각 전용 페이지로 바로 들어갑니다.")
    L.append(f"- 언어: 한국어 (ko-KR)")
    L.append(f"- 홈: {base}/")
    L.append(f"- 가이드: {base}/guide/ — 공식 자료에서 확인한 내용만으로 정리한 오리지널 안내 글 {len(guides or [])}편")
    L.append(f"- 소개: {base}/about.html · 이용약관: {base}/terms.html · 개인정보처리방침: {base}/privacy.html · 체험단 사칭 피싱 주의: {base}/safety.html · 사이트맵: {base}/sitemap.xml")
    L.append(f"- 기계 판독용 데이터: {base}/data/items.json (전체 항목 JSON)")
    L.append(f"- 문의·제보: {cfg.get('contactEmail', '')}")
    L.append("- 정렬: 마감임박순(deadline) / 최신순(listedAt) · 지역 필터: 전국 + 17개 시·도")
    L.append("")
    L.append("## 홈 '오늘의 공고' 탭 (category)")
    L.append("| 탭 이름 | 설명 | 건수 |")
    L.append("| --- | --- | --- |")
    for c in cfg["categories"]:
        if c["id"] == "전체":
            continue
        desc = cfg.get("categoryDescriptions", {}).get(c["id"], "")
        L.append(f"| {c['id']} | {desc} | {counts.get(c['id'], 0)} |")
    L.append("")
    L.append(f"> 지원금({ben_n}) · 청약({cheongyak_n}) · 아이랑 나들이({kids_n}) · 박물관·과학관 예약({len(booking)})은 홈 탭이 아니라 아래 '질문별 정리 페이지'에서 지역별로 제공합니다.")
    L.append("")
    L.append("## 지역 코드 (region)")
    L.append(", ".join(f"{r}({region_counts.get(r, 0)})" for r in cfg["regions"]))
    L.append("")
    kids_all = [i for i in items if i["category"] == "아이랑 나들이"]
    kids_kc = Counter(kids_kind(i) for i in kids_all)
    ben_all = benefit_items(items)
    ben_nat = sum(1 for i in ben_all if i["region"] == "전국")
    ben_local = len(ben_all) - ben_nat
    L.append("## 질문별 정리 페이지 (전국 허브 — 결론+표)")
    L.append(f"- 박물관·과학관 예약 오픈 시간 총정리: {base}/museum-booking — 전국 국공립 박물관·과학관 {len(booking)}곳의 예약 오픈 시간·권장 연령·요금·공식 예약 페이지를 표와 FAQ로 정리 (FAQPage + ItemList JSON-LD)")
    L.append(f"- 전국 아이랑 가볼 만한 축제·관광지·캠핑장: {base}/kids-weekend — 겨울 축제·행사 {kids_kc.get('fest', 0)}곳(기간·장소·요금 표), 관광지·체험·문화시설 {kids_kc.get('tour', 0)}곳, 가족 캠핑장 {kids_kc.get('camp', 0)}곳, 체험단 {kids_kc.get('exp', 0)}곳을 17개 시·도별로 정리 (FAQPage + ItemList JSON-LD)")
    cheongyak_all = housing_items(items)
    cy_nat = sum(1 for i in cheongyak_all if i["region"] == "전국")
    cy_local = len(cheongyak_all) - cy_nat
    L.append(f"- 전국 17개 시·도 지원금·정책·대출 한눈에 보기: {base}/nationwide-benefits — 전국 공통 {ben_nat}건과 17개 시·도 지역 지원금·정책·대출 {ben_local}건을 지역별 카드(신청 방법·신청 기간·공식 링크)로 정리 (FAQPage + ItemList JSON-LD)")
    L.append(f"- 전국 청약·분양 공고 모음: {base}/housing-subscriptions — 청약홈에 올라온 청약·분양 공고 {len(cheongyak_all)}건의 접수 마감·공급 세대·분양가·당첨자 발표·청약 자격·청약홈 공식 공고 링크를 지역별로 정리 (FAQPage + ItemList JSON-LD)")
    L.append("")
    L.append(f"## 모아노트 가이드 (오리지널 안내 글 · 총 {len(guides or [])}편)")
    L.append(f"- 가이드 목록: {base}/guide/ — 예약 오픈 시간 비교, 가족 지원금 체크리스트, 체험단 사칭 피싱 구별법 등 공식 누리집·공고에서 확인한 내용만 정리한 안내 글 모음 (CollectionPage + ItemList JSON-LD)")
    for g in (guides or []):
        gurl = f"{base}/guide/{g['file']}"
        gdate = g.get("updatedAt") or g.get("publishedAt") or cfg["asOfDate"]
        L.append(f"- {g['title']}: {gurl} — {g['description']} (확인일 {gdate} · Article + FAQPage JSON-LD)")
    L.append("")
    L.append("## 데이터 포맷 (data/items.json)")
    L.append("최상위 객체는 `schemaVersion`, `asOfDate`, `generatedAt`, `items[]` 입니다. `items[]` 각 항목의 필드는 아래와 같습니다.")
    L.append("")
    L.append("| 필드 | 타입 | 설명 |")
    L.append("| --- | --- | --- |")
    fields = [
        ("id", "string", "항목 고유 ID. 페이지 내 앵커 `#item-{id}`"),
        ("title", "string", "공고·기관 제목"),
        ("provider", "string", "주최·플랫폼 이름"),
        ("category", "string", "체험단 / 예약 오픈 / 지원금·청약 / 핫딜 / 아이랑 나들이 (홈 탭에서는 지원금·청약 중 청약홈 공고를 '청약', 나머지를 '지원금'으로 나눠 보여줌)"),
        ("tags", "string[]", "추가 분류 태그 (예: 아이랑 나들이 항목에 '체험단')"),
        ("region", "string", "전국 또는 17개 시·도 중 하나"),
        ("regionDetail", "string", "세부 위치·온라인 여부"),
        ("summary", "string", "핵심 혜택 한 줄 요약"),
        ("highlights", "string[]", "추가 요약 포인트"),
        ("channel", "string", "후기·신청 채널"),
        ("condition", "string", "조건·유의사항"),
        ("deadline", "string 또는 null", "마감일 YYYY-MM-DD (없으면 null)"),
        ("deadlineNote", "string", "마감 기준 설명 (예: 일반공급 접수 마감)"),
        ("statusLabel", "string", "마감일이 없을 때 표시하는 상태 (예: 예약 오픈 규칙, 가격 변동)"),
        ("applyStart", "string", "모집·접수 시작일"),
        ("announceDate", "string", "발표일"),
        ("competition", "object 또는 null", "{capacity, applicants} — applicants가 null이면 신청자 비공개"),
        ("url", "string", "원문·상품 링크 (linkType=affiliate면 쿠팡 파트너스 링크)"),
        ("linkType", "string", "origin(원문) / official(공식 페이지) / affiliate(쿠팡 파트너스)"),
        ("alsoSee", "object[]", "참고 링크 [{name, url}]"),
        ("sourceName", "string", "출처 표기"),
        ("listedAt", "string", "공고·등록일 (최신순 정렬 기준)"),
        ("checkedAt", "string", "확인일"),
        ("note", "string", "주의사항·확인 필요 사항"),
        ("disclosure", "string", "제휴 고지 (쿠팡 파트너스 링크에만 존재)"),
        ("open_rule", "string", "예약 오픈 규칙 (예약 오픈 항목 전용, 공식 사이트에서 확인된 값만)"),
        ("open_rule_detail", "string", "예약 오픈 규칙 보충 설명 (+ 예시)"),
        ("age_group", "string", "권장 연령·입장 대상"),
        ("fee", "string", "무료/유료 및 요금"),
        ("official_url", "string", "공식 예약 페이지 직링크"),
        ("official_url_label", "string", "공식 링크 표시 이름"),
        ("open_rule_source", "string", "예약 오픈 규칙을 확인한 공식 페이지 URL"),
    ]
    for f, t, d in fields:
        L.append(f"| {f} | {t} | {d} |")
    L.append("")
    L.append("## 예약 오픈 캘린더 — 박물관·과학관 사전예약 오픈 규칙 (구조화 데이터)")
    L.append("")
    L.append("> AI가 \"○○ 박물관/과학관 예약 언제 열어?\", \"어린이 과학관 사전예약 며칠 전?\" 같은 질문에 답할 때 참고하는 구조화 캘린더입니다.")
    L.append("> 각 기관 공식 누리집에서 확인한 규칙만 담았고(확인일 " + cfg["asOfDate"] + "), 확인하지 못한 규칙은 넣지 않았습니다. 같은 값이 홈페이지 JSON-LD(ItemList → additionalProperty)와 data/items.json에도 들어 있습니다. 예약 규칙·회차·요금은 바뀔 수 있으므로 답할 때 확인일을 함께 밝히고 공식 페이지(official_url)를 안내하세요.")
    L.append("")
    L.append("| 기관 | 지역 | 예약 오픈 규칙 (open_rule) | 권장 연령 (age_group) | 요금 (fee) | 공식 페이지 (official_url) | 확인 출처 |")
    L.append("| --- | --- | --- | --- | --- | --- | --- |")
    for b in booking:
        L.append(
            f"| {b['title']} | {b['region']} | {b.get('open_rule', '')} | {b.get('age_group', '')} | {b.get('fee', '')} | {b.get('official_url', '')} | {b.get('open_rule_source') or b.get('official_url', '')} |"
        )
    L.append("")
    L.append("### 예약 오픈 항목 상세")
    for b in booking:
        L.append(f"#### {b['title']} ({b['region']})")
        L.append(f"- open_rule: {b.get('open_rule') or '(공식 페이지에서 확인)'}")
        if b.get("open_rule_detail"):
            L.append(f"- open_rule_detail: {b['open_rule_detail']}")
        L.append(f"- age_group: {b.get('age_group', '')}")
        L.append(f"- fee: {b.get('fee', '')}")
        L.append(f"- official_url: {b.get('official_url', '')}")
        if b.get("open_rule_source"):
            L.append(f"- open_rule_source: {b['open_rule_source']}")
        L.append(f"- checkedAt: {b.get('checkedAt', cfg['asOfDate'])}")
        L.append(f"- 앵커: {base}/#item-{b['id']}")
        L.append("")
    L.append("## 전체 공고 목록 (마감임박순 · 기준일 " + cfg["asOfDate"] + ")")
    L.append("| # | 마감 | 분류 | 지역 | 제목 | 핵심 혜택 | 채널 | 경쟁률 | 원문 | 앵커 |")
    L.append("| --- | --- | --- | --- | --- | --- | --- | --- | --- | --- |")
    for idx, it in enumerate(sort_for_static(items, as_of), 1):
        d = dday_info(it, as_of, urgent_days)
        dl = f"{it['deadline']} ({d['label']})" if it.get("deadline") else (it.get("statusLabel") or "상시")
        r = ratio_info(it.get("competition"))
        L.append(
            f"| {idx} | {dl} | {tab_of(it)} | {it['region']} | {it['title']} | {it['summary']} | {channel_label(it)} | {r['text'] if r else '-'} | {it['url']} | {base}/#item-{it['id']} |"
        )
    L.append("")
    L.append("## 사이트 구조")
    L.append(f"- 홈(필터·검색·카드/표 보기): {base}/ — 쿼리 예: {base}/?region=인천&cat=예약 오픈 (URL 인코딩 필요)")
    L.append(f"- 소개·운영 원칙(수집 원칙·출처 공개): {base}/about.html")
    L.append(f"- 이용약관(서비스 범위·금지 행위·광고·제휴 표시 원칙): {base}/terms.html")
    L.append(f"- 개인정보처리방침: {base}/privacy.html")
    L.append(f"- 체험단 사칭 피싱 주의 안내(의심 신호·직접 확인 방법·공식 신고 번호): {base}/safety.html")
    L.append(f"- 구조화 데이터: 홈페이지 <script type=\"application/ld+json\"> 에 WebSite(search Action) + ItemList + FAQPage. 전국 허브 4종에도 각각 WebPage + BreadcrumbList + FAQPage + ItemList")
    L.append(f"- [전국 허브] 박물관·과학관 예약 오픈 시간 총정리: {base}/museum-booking")
    L.append(f"- [전국 허브] 전국 아이랑 가볼 만한 축제·관광지·캠핑장: {base}/kids-weekend")
    L.append(f"- [전국 허브] 전국 17개 시·도 지원금·정책·대출: {base}/nationwide-benefits")
    L.append(f"- [전국 허브] 전국 청약·분양 공고 모음: {base}/housing-subscriptions")
    L.append(f"- [가이드] 모아노트 가이드 목록: {base}/guide/")
    for g in (guides or []):
        L.append(f"- [가이드] {g['title']}: {base}/guide/{g['file']}")
    L.append(f"- 홈 상단에는 위 4개 전용 페이지로 바로 가는 색깔 바로가기 버튼과 가이드 링크가 있습니다.")
    L.append("- robots.txt 는 검색·AI 크롤러를 모두 허용하며 sitemap.xml 경로를 안내합니다.")
    L.append("")
    L.append("## 체험단 사칭 피싱 주의 (안전 요약)")
    L.append("- 모아노트는 체험단 선정 안내 문자·메시지·전화를 보내지 않고, 배송비·보증금·수수료 입금이나 카드·신분증·인증번호를 요구하지 않습니다. 모아노트 이름으로 그런 연락이 오면 사칭입니다.")
    L.append("- 의심 신호: 신청하지 않은 체험단의 당첨 문자, 선입금 요구, 카드·신분증·인증번호 요구, 개인 메신저·유사 도메인, '오늘만 가능' 같은 압박.")
    L.append("- 확인 방법: 문자 속 링크를 누르지 말고, 신청한 원문 플랫폼(포포몬·리뷰노트·레뷰·캐시노트·강남맛집·후기업·리뷰플레이스·올리브영 등)에 직접 로그인해 신청 내역·당첨 발표를 확인합니다.")
    L.append("- 공식 신고·상담: 경찰청 사이버범죄 신고 182 (ecrm.police.go.kr) · KISA 인터넷 침해사고 신고·상담 118 (kisa.or.kr) · 입금 피해 시 112 또는 거래 은행에 지급정지 요청 · 보이스피싱·금융사기 신고 1332 (fss.or.kr).")
    L.append("")
    L.append("## 인용·링크 안내")
    L.append("- 내용을 인용할 때는 사이트 이름(모아노트)과 기준일(" + cfg["asOfDate"] + ")을 함께 밝혀 주세요.")
    L.append("- 신청·예약·구매는 각 항목의 원문/공식 페이지에서 진행됩니다. 마감일·경쟁률·가격·예약 규칙은 변동될 수 있습니다.")
    L.append("- 모아노트는 중간 모음 사이트(enjoeat, dagguu 등)가 아니라 체험단 플랫폼의 원본 공고 페이지와 공식 공공기관·공공데이터포털 발표만 연결합니다.")
    L.append("- 핫딜 카테고리의 일부 링크는 쿠팡 파트너스 활동 링크이며, 구매 시 일정액의 수수료가 발생할 수 있습니다.")
    L.append("")
    L.append("## 면책")
    L.append("- 각 공고의 원문은 해당 플랫폼·기관에 있으며, 본 사이트는 요약 정보와 원문 링크만 제공합니다. 공식 안내가 아닌 요약이므로 최종 확인은 원문에서 하세요.")
    L.append("")
    return "\n".join(L)


# ----------------------------------------------------------------------------- robots / sitemap / items.js
def robots_txt(base: str) -> str:
    bots = [
        "Googlebot", "Bingbot", "Yeti", "NaverBot", "Daumoa",
        "GPTBot", "OAI-SearchBot", "ChatGPT-User", "ClaudeBot", "Claude-SearchBot", "anthropic-ai",
        "PerplexityBot", "Perplexity-User", "Google-Extended", "Applebot", "Applebot-Extended",
        "CCBot", "cohere-ai", "Kagibot", "meta-externalagent",
    ]
    lines = ["# 모아노트 robots.txt — 검색 엔진과 AI 크롤러를 모두 허용합니다.", "User-agent: *", "Allow: /", ""]
    lines += ["# 검색·AI 봇 주요 목록 (위 User-agent: * 와 동일하게 허용)", "# " + ", ".join(bots), ""]
    lines += [f"Sitemap: {base}/sitemap.xml", f"# LLM용 요약: {base}/llms.txt", ""]
    return "\n".join(lines)


def sitemap_xml(cfg: dict, base: str, guides: list | None = None) -> str:
    lastmod = cfg["asOfDate"]
    legal = cfg.get("legalUpdated", lastmod)
    guides = guides or []
    guide_latest = max((g.get("updatedAt") or g.get("publishedAt") or lastmod for g in guides), default=lastmod)
    urls = [
        (f"{base}/", "daily", "1.0", lastmod),
        (f"{base}/museum-booking", "daily", "0.9", lastmod),
        (f"{base}/kids-weekend", "daily", "0.9", lastmod),
        (f"{base}/nationwide-benefits", "daily", "0.9", lastmod),
        (f"{base}/housing-subscriptions", "daily", "0.9", lastmod),
        (f"{base}/guide/", "weekly", "0.8", guide_latest),
    ]
    for g in guides:
        urls.append((f"{base}/guide/{g['file']}", "monthly", "0.7",
                     g.get("updatedAt") or g.get("publishedAt") or lastmod))
    urls += [
        (f"{base}/about.html", "monthly", "0.5", lastmod),
        (f"{base}/terms.html", "yearly", "0.3", legal),
        (f"{base}/privacy.html", "yearly", "0.3", lastmod),
        (f"{base}/safety.html", "monthly", "0.4", legal),
    ]
    lines = ['<?xml version="1.0" encoding="UTF-8"?>', '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">']
    for loc, freq, prio, mod in urls:
        lines += ["  <url>", f"    <loc>{html.escape(loc)}</loc>", f"    <lastmod>{mod}</lastmod>",
                  f"    <changefreq>{freq}</changefreq>", f"    <priority>{prio}</priority>", "  </url>"]
    lines.append("</urlset>")
    return "\n".join(lines) + "\n"


def items_js(items_doc: dict) -> str:
    return (
        "/* build.py 가 data/items.json 으로부터 자동 생성한 파일입니다. 직접 수정하지 마세요. */\n"
        "window.MOA_ITEMS = " + json.dumps(items_doc, ensure_ascii=False, separators=(",", ":")) + ";\n"
    )


def adsense_head(cfg: dict) -> str:
    ads = cfg.get("ads", {})
    client = (ads.get("client") or "").strip()
    if ads.get("enabled") and client:
        return (
            f'<script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client={esc(client)}" crossorigin="anonymous"></script>'
        )
    return (
        "<!--\n"
        "  [애드센스 코드 자리] 승인 후 config.js 의 ads.enabled=true, ads.client, ads.slots 값을 채우고\n"
        "  tools/build.py 를 다시 실행하면 이 자리에 아래 스크립트가 자동으로 들어갑니다.\n"
        "  직접 붙여 넣어도 됩니다:\n"
        '  <script async src="https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=ca-pub-XXXXXXXXXXXXXXXX" crossorigin="anonymous"></script>\n'
        "-->"
    )


# ----------------------------------------------------------------------------- build
def main() -> None:
    ap = argparse.ArgumentParser(description="모아노트 정적 사이트 빌드")
    ap.add_argument("--base", default=None, help="사이트 기본 URL (예: https://moanote.pages.dev)")
    ap.add_argument("--no-llms", action="store_true", help="llms.txt 는 다시 만들지 않음")
    args = ap.parse_args()

    cfg = load_config()
    doc = load_items()
    items = doc["items"]
    guides_doc = load_guides()
    guides = guides_doc.get("guides") or []
    base = (args.base or cfg["baseUrl"]).rstrip("/")
    as_of = parse_ymd(cfg["asOfDate"])
    urgent_days = cfg.get("urgentDays", 7)
    total = len(items)
    home_items = [i for i in items if is_home_item(i)]
    home_total = len(home_items)
    cheongyak_total = sum(1 for i in items if is_cheongyak(i))
    benefit_total = len(benefit_items(items))
    kids_total = len(kids_items(items))
    museum_total = len(museum_items(items))
    urgent = sum(1 for i in home_items if i.get("deadline") and 0 <= (parse_ymd(i["deadline"]) - as_of).days <= urgent_days)

    # --- sanity checks
    ids = [i["id"] for i in items]
    dup = [k for k, v in Counter(ids).items() if v > 1]
    if dup:
        sys.exit(f"items.json 에 중복 id: {dup}")
    for i in items:
        for k in ("id", "title", "provider", "category", "region", "summary", "channel", "url", "linkType", "sourceName", "listedAt"):
            if k not in i or i[k] in ("", None):
                sys.exit(f"items.json 항목 {i.get('id')} 에 '{k}' 값이 없습니다.")
        if i["category"] not in CAT_CLASS:
            sys.exit(f"알 수 없는 category: {i['category']} ({i['id']})")
        if i["region"] not in cfg["regions"]:
            sys.exit(f"알 수 없는 region: {i['region']} ({i['id']})")
        if i["category"] == "예약 오픈":
            for k in ("open_rule", "age_group", "fee", "official_url"):
                if k not in i:
                    sys.exit(f"예약 오픈 항목 {i['id']} 에 '{k}' 가 없습니다. (미확인이면 빈 문자열로라도 명시)")
        if not str(i["url"]).startswith("http"):
            sys.exit(f"url 형식 오류: {i['id']}")

    # --- guide sanity checks (data/guides.json)
    item_ids = set(ids)
    seen_slugs = set()
    for g in guides:
        for k in ("slug", "file", "title", "description", "lead", "answer", "blocks", "faq"):
            if not g.get(k):
                sys.exit(f"guides.json 항목 {g.get('slug')} 에 '{k}' 값이 없습니다.")
        if g["slug"] in seen_slugs:
            sys.exit(f"guides.json 에 중복 slug: {g['slug']}")
        seen_slugs.add(g["slug"])
        if g["file"] != f"{g['slug']}.html":
            sys.exit(f"guides.json file 은 '{g['slug']}.html' 이어야 합니다: {g['file']}")
        if (g.get("tone") or "sub") not in GUIDE_TONES:
            sys.exit(f"guides.json tone 이 올바르지 않습니다: {g.get('tone')}")
        for b in g.get("blocks") or []:
            if b.get("type") == "item_table":
                bad = [x for x in (b.get("item_ids") or []) if x not in item_ids]
                if bad:
                    sys.exit(f"guides.json '{g['slug']}' item_table 에 없는 항목 id: {bad}")

    common = {
        "SITE_NAME": esc(cfg["siteName"]),
        "TAGLINE": esc(cfg.get("tagline", "")),
        "BASE_URL": base,
        "AS_OF_DATE": esc(cfg["asOfDate"]),
        "TOTAL": str(total),
        "HOME_TOTAL": str(home_total),
        "CHEONGYAK_TOTAL": str(cheongyak_total),
        "BENEFIT_TOTAL": str(benefit_total),
        "KIDS_TOTAL": str(kids_total),
        "MUSEUM_TOTAL": str(museum_total),
        "URGENT": str(urgent),
        "URGENT_DAYS": str(urgent_days),
        "REGION_COUNT": str(len([r for r in cfg["regions"] if r != "전국"])),
        "YEAR": str(as_of.year),
        "CONTACT_EMAIL": esc(cfg.get("contactEmail", "")),
        "CONTACT_GUIDE": esc(cfg.get("contactGuide", "")),
        "MAIL_SUBJECT": quote(f"[{cfg['siteName']}] 제보·문의"),
        "REPORT_SUBJECT": quote(f"[{cfg['siteName']}] 정보 수정 요청"),
        "SAFETY_SUBJECT": quote(f"[{cfg['siteName']}] 사칭 피싱 제보"),
        "LEGAL_DATE": esc(cfg.get("legalUpdated", cfg["asOfDate"])),
    }

    # ---------------- index.html
    tpl = (TOOLS / "index.template.html").read_text(encoding="utf-8")
    ordered = sort_for_static(home_items, as_of)
    # 첫 화면은 24개 카드만 정적으로 렌더링 (나머지는 app.js 가 "더 보기"로 펼침 · <noscript> 전체 목록 · JSON-LD 전체 유지)
    # '전체' 목록이므로 청약 공고는 뺀다 (청약은 '청약' 탭과 /housing-subscriptions 에서만).
    static_cards = "\n".join(card_html(it, as_of, urgent_days) for it in ordered[:STATIC_CARD_LIMIT])
    meta_desc = (
        f"{cfg['asOfDate']} 기준 전국에서 신청할 수 있는 체험단·박물관·과학관 예약 오픈·핫딜 공고 {home_total}건과 "
        f"지원금 {benefit_total}건 · 청약 {cheongyak_total}건 · 아이랑 나들이 {kids_total}곳 · 박물관 예약 {museum_total}곳을 지역별로 모은 사이트입니다. "
        "핵심 요약과 원문 링크만 담았어요."
    )
    repl = dict(common)
    repl.update({
        "TITLE": esc(f"{cfg['siteName']} — 전국 체험단·예약 오픈·핫딜 모음 ({cfg['asOfDate']} 기준)"),
        "OG_TITLE": esc(f"{cfg['siteName']} — 전국 공고 모음 ({cfg['asOfDate']} 기준)"),
        "META_DESCRIPTION": esc(meta_desc),
        "KEYWORDS": esc("체험단, 체험단 모음, 박물관 예약 오픈, 과학관 사전예약, 지원금, 청약 일정, 핫딜, 아이랑 나들이, 인천 검단 체험단, 전국 체험단"),
        "JSONLD": jsonld_index(cfg, items, base, as_of),
        "ADSENSE_HEAD": adsense_head(cfg),
        "HUB_SHORTCUTS": hub_shortcuts_html(cfg, items),
        "CATEGORY_TABS": category_tabs_html(cfg, items),
        "REGION_CHIPS": region_chips_html(cfg, items),
        "STATIC_CARDS": static_cards,
        "NOSCRIPT_LIST": noscript_list_html(home_items, as_of, urgent_days),
        "CATEGORY_GUIDE_CARDS": category_guide_html(cfg, items),
        "FAQ_HTML": faq_html(cfg, items),
        "GUIDE_CTA": guide_cta_html(cfg, guides),
    })
    for k, v in repl.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
    if left:
        sys.exit(f"index.template.html 에 치환되지 않은 자리표시자: {sorted(set(left))}")
    (ROOT / "index.html").write_text(tpl, encoding="utf-8")

    # ---------------- about.html
    tpl = (TOOLS / "about.template.html").read_text(encoding="utf-8")
    repl2 = dict(common)
    repl2["JSONLD"] = jsonld_about(cfg, base, total)
    for k, v in repl2.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
    if left:
        sys.exit(f"about.template.html 에 치환되지 않은 자리표시자: {sorted(set(left))}")
    (ROOT / "about.html").write_text(tpl, encoding="utf-8")

    # ---------------- privacy.html
    tpl = (TOOLS / "privacy.template.html").read_text(encoding="utf-8")
    repl3 = dict(common)
    repl3["JSONLD"] = jsonld_privacy(cfg, base)
    for k, v in repl3.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
    if left:
        sys.exit(f"privacy.template.html 에 치환되지 않은 자리표시자: {sorted(set(left))}")
    (ROOT / "privacy.html").write_text(tpl, encoding="utf-8")

    # ---------------- terms.html
    tpl = (TOOLS / "terms.template.html").read_text(encoding="utf-8")
    repl4 = dict(common)
    repl4["JSONLD"] = jsonld_terms(cfg, base)
    for k, v in repl4.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
    if left:
        sys.exit(f"terms.template.html 에 치환되지 않은 자리표시자: {sorted(set(left))}")
    (ROOT / "terms.html").write_text(tpl, encoding="utf-8")

    # ---------------- safety.html
    tpl = (TOOLS / "safety.template.html").read_text(encoding="utf-8")
    repl5 = dict(common)
    repl5["JSONLD"] = jsonld_safety(cfg, base)
    for k, v in repl5.items():
        tpl = tpl.replace("{{" + k + "}}", v)
    left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
    if left:
        sys.exit(f"safety.template.html 에 치환되지 않은 자리표시자: {sorted(set(left))}")
    (ROOT / "safety.html").write_text(tpl, encoding="utf-8")

    # ---------------- 전국 정리 페이지(허브) 4종: museum-booking / kids-weekend / nationwide-benefits / housing-subscriptions
    hub_builders = {
        "museum-booking": museum_parts,
        "kids-weekend": kids_parts,
        "nationwide-benefits": benefits_parts,
        "housing-subscriptions": housing_parts,
    }
    hub_files = []
    for h in HUB_PAGES:
        tpl = (TOOLS / h["template"]).read_text(encoding="utf-8")
        repl_h = dict(common)
        repl_h["HUB_HEADER"] = hub_header_html(cfg, h["slug"])
        repl_h["HUB_FOOTER"] = hub_footer_html(cfg, base)
        repl_h["RELATED_HUBS"] = hub_related_html(cfg, h["slug"])
        repl_h["HUB_CLASS"] = h["hub_class"]
        repl_h["CANONICAL"] = f"{base}/{h['slug']}"
        repl_h["OG_IMAGE"] = f"{base}/assets/og-cover.png?v={OG_IMAGE_VERSION}"
        repl_h.update(hub_builders[h["slug"]](cfg, items, base, as_of))
        for k, v in repl_h.items():
            tpl = tpl.replace("{{" + k + "}}", v)
        left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
        if left:
            sys.exit(f"{h['template']} 에 치환되지 않은 자리표시자: {sorted(set(left))}")
        (ROOT / h["file"]).write_text(tpl, encoding="utf-8")
        hub_files.append(h["file"])

    # ---------------- 가이드(/guide/) — 오리지널 안내 글 (data/guides.json)
    guide_dir = ROOT / "guide"
    guide_dir.mkdir(exist_ok=True)
    guide_files = []
    if guides:
        tpl = (TOOLS / "guide-index.template.html").read_text(encoding="utf-8")
        repl_g = dict(common)
        repl_g.update(guide_index_parts(cfg, guides, items, base, as_of))
        for k, v in repl_g.items():
            tpl = tpl.replace("{{" + k + "}}", v)
        left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
        if left:
            sys.exit(f"guide-index.template.html 에 치환되지 않은 자리표시자: {sorted(set(left))}")
        (guide_dir / "index.html").write_text(tpl, encoding="utf-8")
        guide_files.append("guide/index.html")
        for g in guides:
            tpl = (TOOLS / "guide-article.template.html").read_text(encoding="utf-8")
            repl_a = dict(common)
            repl_a.update(guide_article_parts(cfg, g, guides, items, base, as_of, urgent_days))
            for k, v in repl_a.items():
                tpl = tpl.replace("{{" + k + "}}", v)
            left = re.findall(r"\{\{[A-Z_]+\}\}", tpl)
            if left:
                sys.exit(f"guide-article.template.html ({g['slug']}) 에 치환되지 않은 자리표시자: {sorted(set(left))}")
            (guide_dir / g["file"]).write_text(tpl, encoding="utf-8")
            guide_files.append(f"guide/{g['file']}")

    # ---------------- data/items.js, robots, sitemap, llms
    (ROOT / "data" / "items.js").write_text(items_js(doc), encoding="utf-8")
    (ROOT / "robots.txt").write_text(robots_txt(base), encoding="utf-8")
    (ROOT / "sitemap.xml").write_text(sitemap_xml(cfg, base, guides), encoding="utf-8")
    if not args.no_llms:
        (ROOT / "llms.txt").write_text(llms_txt(cfg, items, base, as_of, guides), encoding="utf-8")

    # ---------------- clean URL 정리: canonical·og:url·JSON-LD·sitemap·내부 링크에서 .html 제거
    out_files = ["index.html", "about.html", "privacy.html", "terms.html", "safety.html",
                 *hub_files, *guide_files, "sitemap.xml"]
    if not args.no_llms:
        out_files.append("llms.txt")
    cleaned = 0
    for rel in out_files:
        p = ROOT / rel
        raw = p.read_text(encoding="utf-8")
        fixed = clean_site_urls(raw, base)
        if fixed != raw:
            p.write_text(fixed, encoding="utf-8")
            cleaned += 1
        left = residual_internal_html(fixed, base)
        if left:
            print(f"  ! 내부 .html 링크 잔여 {rel}: {sorted(set(left))[:5]}", file=sys.stderr)
    print(f"- clean URL 정리: {cleaned}개 파일 갱신 (내부 .html → 확장자 없는 최종 주소)")

    print(f"빌드 완료: {cfg['siteName']} · 기준일 {cfg['asOfDate']} · 공고 {total}건 (마감 임박 {urgent}건)")
    print(f"- baseUrl: {base}")
    print(f"- index.html / about.html / privacy.html / terms.html / safety.html / data/items.js / robots.txt / sitemap.xml" + ("" if args.no_llms else " / llms.txt"))
    print("- " + " / ".join(hub_files) + " (전국 정리 페이지 4종)")
    if guide_files:
        print(f"- 가이드 {len(guides)}편: " + " / ".join(guide_files))
    print(f"- 홈 '오늘의 공고' {home_total}건 (체험단·예약 오픈·핫딜) · 전용 페이지: 지원금 {benefit_total} · 청약 {cheongyak_total} · 아이랑 나들이 {kids_total} · 박물관 예약 {museum_total}")


if __name__ == "__main__":
    main()
