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
    "지원금·청약": "cat-sub",
    "핫딜": "cat-deal",
    "아이랑 나들이": "cat-kids",
}
WEEKDAYS = ["월", "화", "수", "목", "금", "토", "일"]
STATIC_CARD_LIMIT = 24  # 첫 화면에 정적으로 넣는 카드 수 (app.js "더 보기"와 동일)


# ----------------------------------------------------------------------------- utils
def esc(value) -> str:
    return html.escape("" if value is None else str(value), quote=True)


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
    if item.get("deadline"):
        d = (parse_ymd(item["deadline"]) - as_of).days
        if d < 0:
            return {"cls": "ended", "label": "마감", "ended": True}
        if d == 0:
            return {"cls": "urgent", "label": "D-DAY"}
        if d <= 2:
            return {"cls": "urgent", "label": f"D-{d}"}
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


def categories_of(item: dict) -> list:
    out = [item["category"]]
    for t in item.get("tags", []) or []:
        if t not in out:
            out.append(t)
    return out


def matches_category(item: dict, cat: str) -> bool:
    return cat == "전체" or cat in categories_of(item)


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
            f'        <li><span class="ns-meta">[{esc(it["region"])}·{esc(it["category"])}]</span> '
            f'<a href="{esc(it["url"])}" target="_blank" rel="noopener noreferrer nofollow">{esc(it["title"])}</a> '
            f'<span class="ns-meta">— {esc(it["provider"])} · {esc(status)}</span></li>'
        )
    return "\n".join(rows)


# ----------------------------------------------------------------------------- HTML pieces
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
        f'<article class="card{" is-ended" if d.get("ended") else ""}" id="item-{esc(item["id"])}" data-id="{esc(item["id"])}">',
        '<div class="card-badges">'
        f'<span class="badge badge-region">{esc(item["region"])}</span>'
        f'<span class="badge badge-cat {CAT_CLASS.get(item["category"], "")}">{esc(item["category"])}</span>'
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
        f'<span class="card-source card-from" title="{esc(item.get("sourceName") or "")}">{esc(item.get("sourceName") or "")}</span>'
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
        n = len(items) if cid == "전체" else sum(1 for i in items if matches_category(i, cid))
        active = cid == "전체"
        out.append(
            f'    <button type="button" class="tab" role="tab" data-cat="{esc(cid)}" '
            f'aria-selected="{"true" if active else "false"}" tabindex="{0 if active else -1}">'
            f'{esc(c["label"])} <span class="count">{n}</span></button>'
        )
    return "\n".join(out)


def region_chips_html(cfg: dict, items: list) -> str:
    out = []
    for r in cfg["regions"]:
        n = len(items) if r == "전국" else sum(1 for i in items if i["region"] == r)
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
        "지원금·청약": "BENEFIT",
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
            f'<span class="count-line">현재 {n}건</span>'
            "</article>"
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
            f"각 기관 공식 누리집에 안내된 규칙만 '예약 오픈' 카테고리({booking_n}곳)에 정리했습니다. 예를 들어 국립중앙박물관 어린이박물관과 국립어린이과학관은 관람일 14일 전 00:00, 국립과천과학관 유아체험관은 관람일 3일 전 21:00, 인천어린이과학관은 관람 희망일 14일 전부터입니다. 항목마다 예약 오픈 규칙(open_rule)·권장 연령(age_group)·요금(fee)·공식 페이지(official_url)가 함께 들어 있고, llms.txt와 data/items.json에서도 한 표로 볼 수 있습니다.",
        ),
        (
            "핫딜 링크로 구매하면 사이트가 수수료를 받나요?",
            "핫딜 카테고리의 일부 쿠팡 링크는 쿠팡 파트너스 활동의 일환으로, 구매 시 일정액의 수수료를 제공받습니다. 구매 가격에는 영향이 없으며, 가격은 수시로 변동됩니다.",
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
    for pos, it in enumerate(sort_for_static(items, as_of), 1):
        props = [
            prop("지역", it["region"] + (f" · {it['regionDetail']}" if it.get("regionDetail") else "")),
            prop("분류", it["category"]),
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
            "name": f"[{it['region']}·{it['category']}] {it['title']}",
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
        "numberOfItems": len(items),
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


# ----------------------------------------------------------------------------- llms.txt
def llms_txt(cfg: dict, items: list, base: str, as_of: date) -> str:
    urgent_days = cfg.get("urgentDays", 7)
    site = cfg["siteName"]
    booking = [i for i in items if i["category"] == "예약 오픈"]
    counts = Counter(i["category"] for i in items)
    region_counts = Counter(i["region"] for i in items)
    urgent_n = sum(1 for i in items if i.get("deadline") and 0 <= (parse_ymd(i["deadline"]) - as_of).days <= urgent_days)

    L = []
    L.append(f"# {site} ({cfg.get('siteNameEn', 'MoaNote')})")
    L.append("")
    L.append(f"> 전국 체험단·예약 오픈·지원금·청약·핫딜·아이랑 나들이 공고를 지역별로 모아 핵심만 요약한 한국어 공고 모음 사이트입니다. 모든 항목에 공개 원문 URL이 있으며, 데이터 기준일은 {cfg['asOfDate']}(KST)입니다.")
    L.append("")
    L.append("## 기본 정보")
    L.append(f"- 사이트 이름: {site} ({cfg.get('siteNameEn', '')})")
    L.append(f"- 기준일: {cfg['asOfDate']} (KST) · 마감 D-day는 오늘 날짜 기준 자동 계산")
    L.append(f"- 총 공고: {len(items)}건 (마감 임박 {urgent_n}건 = {urgent_days}일 내 마감)")
    L.append(f"- 언어: 한국어 (ko-KR)")
    L.append(f"- 홈: {base}/")
    L.append(f"- 소개: {base}/about.html · 이용약관: {base}/terms.html · 개인정보처리방침: {base}/privacy.html · 체험단 사칭 피싱 주의: {base}/safety.html · 사이트맵: {base}/sitemap.xml")
    L.append(f"- 기계 판독용 데이터: {base}/data/items.json (전체 항목 JSON)")
    L.append(f"- 문의·제보: {cfg.get('contactEmail', '')}")
    L.append("- 정렬: 마감임박순(deadline) / 최신순(listedAt) · 지역 필터: 전국 + 17개 시·도")
    L.append("")
    L.append("## 카테고리 (category)")
    L.append("| 탭 이름 | 설명 | 건수 |")
    L.append("| --- | --- | --- |")
    for c in cfg["categories"]:
        if c["id"] == "전체":
            continue
        desc = cfg.get("categoryDescriptions", {}).get(c["id"], "")
        L.append(f"| {c['id']} | {desc} | {counts.get(c['id'], 0)} |")
    L.append("")
    L.append("## 지역 코드 (region)")
    L.append(", ".join(f"{r}({region_counts.get(r, 0)})" for r in cfg["regions"]))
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
        ("category", "string", "체험단 / 예약 오픈 / 지원금·청약 / 핫딜 / 아이랑 나들이"),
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
            f"| {idx} | {dl} | {it['category']} | {it['region']} | {it['title']} | {it['summary']} | {channel_label(it)} | {r['text'] if r else '-'} | {it['url']} | {base}/#item-{it['id']} |"
        )
    L.append("")
    L.append("## 사이트 구조")
    L.append(f"- 홈(필터·검색·카드/표 보기): {base}/ — 쿼리 예: {base}/?region=인천&cat=예약 오픈 (URL 인코딩 필요)")
    L.append(f"- 소개·운영 원칙(수집 원칙·출처 공개): {base}/about.html")
    L.append(f"- 이용약관(서비스 범위·금지 행위·광고·제휴 표시 원칙): {base}/terms.html")
    L.append(f"- 개인정보처리방침: {base}/privacy.html")
    L.append(f"- 체험단 사칭 피싱 주의 안내(의심 신호·직접 확인 방법·공식 신고 번호): {base}/safety.html")
    L.append(f"- 구조화 데이터: 홈페이지 <script type=\"application/ld+json\"> 에 WebSite(search Action) + ItemList + FAQPage")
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


def sitemap_xml(cfg: dict, base: str) -> str:
    lastmod = cfg["asOfDate"]
    legal = cfg.get("legalUpdated", lastmod)
    urls = [
        (f"{base}/", "daily", "1.0", lastmod),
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
    base = (args.base or cfg["baseUrl"]).rstrip("/")
    as_of = parse_ymd(cfg["asOfDate"])
    urgent_days = cfg.get("urgentDays", 7)
    total = len(items)
    urgent = sum(1 for i in items if i.get("deadline") and 0 <= (parse_ymd(i["deadline"]) - as_of).days <= urgent_days)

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

    common = {
        "SITE_NAME": esc(cfg["siteName"]),
        "TAGLINE": esc(cfg.get("tagline", "")),
        "BASE_URL": base,
        "AS_OF_DATE": esc(cfg["asOfDate"]),
        "TOTAL": str(total),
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
    ordered = sort_for_static(items, as_of)
    # 첫 화면은 24개 카드만 정적으로 렌더링 (나머지는 app.js 가 "더 보기"로 펼침 · <noscript> 전체 목록 · JSON-LD 전체 유지)
    static_cards = "\n".join(card_html(it, as_of, urgent_days) for it in ordered[:STATIC_CARD_LIMIT])
    meta_desc = (
        f"{cfg['asOfDate']} 기준 전국에서 신청할 수 있는 체험단·박물관·과학관 예약 오픈 규칙·지원금·청약·핫딜·아이랑 나들이 "
        f"공고 {total}건을 지역별로 모았습니다. 핵심 혜택 요약과 원문 링크만 담았어요."
    )
    repl = dict(common)
    repl.update({
        "TITLE": esc(f"{cfg['siteName']} — 전국 체험단·예약 오픈·지원금·청약·핫딜·아이랑 나들이 모음 ({cfg['asOfDate']} 기준)"),
        "OG_TITLE": esc(f"{cfg['siteName']} — 전국 공고 모음 ({cfg['asOfDate']} 기준)"),
        "META_DESCRIPTION": esc(meta_desc),
        "KEYWORDS": esc("체험단, 체험단 모음, 박물관 예약 오픈, 과학관 사전예약, 지원금, 청약 일정, 핫딜, 아이랑 나들이, 인천 검단 체험단, 전국 체험단"),
        "JSONLD": jsonld_index(cfg, items, base, as_of),
        "ADSENSE_HEAD": adsense_head(cfg),
        "CATEGORY_TABS": category_tabs_html(cfg, items),
        "REGION_CHIPS": region_chips_html(cfg, items),
        "STATIC_CARDS": static_cards,
        "NOSCRIPT_LIST": noscript_list_html(items, as_of, urgent_days),
        "CATEGORY_GUIDE_CARDS": category_guide_html(cfg, items),
        "FAQ_HTML": faq_html(cfg, items),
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

    # ---------------- data/items.js, robots, sitemap, llms
    (ROOT / "data" / "items.js").write_text(items_js(doc), encoding="utf-8")
    (ROOT / "robots.txt").write_text(robots_txt(base), encoding="utf-8")
    (ROOT / "sitemap.xml").write_text(sitemap_xml(cfg, base), encoding="utf-8")
    if not args.no_llms:
        (ROOT / "llms.txt").write_text(llms_txt(cfg, items, base, as_of), encoding="utf-8")

    print(f"빌드 완료: {cfg['siteName']} · 기준일 {cfg['asOfDate']} · 공고 {total}건 (마감 임박 {urgent}건)")
    print(f"- baseUrl: {base}")
    print(f"- index.html / about.html / privacy.html / terms.html / safety.html / data/items.js / robots.txt / sitemap.xml" + ("" if args.no_llms else " / llms.txt"))


if __name__ == "__main__":
    main()
