/* =====================================================================
   모아노트 (MoaNote) — app.js
   data/items.json 기반으로 지역·카테고리·검색·정렬·D-day·보기 방식 전환.
   JS가 꺼져 있어도 index.html 에 미리 렌더링된 목록이 그대로 보입니다.
   외부 라이브러리 없음 · 의존성 없음.
   ===================================================================== */
(function () {
  "use strict";

  var CFG = Object.assign(
    {
      siteName: "모아노트",
      asOfDate: "",
      contactEmail: "",
      urgentDays: 7,
      defaultSort: "deadline",
      categories: [{ id: "전체", label: "전체" }],
      regions: ["전국"],
      ads: { enabled: false, showPlaceholders: false, client: "", slots: {} }
    },
    window.MOA_CONFIG || {}
  );

  var state = {
    category: "전체",
    region: "전국",
    includeNational: true,
    sort: CFG.defaultSort || "deadline",
    q: "",
    savedOnly: false,
    view: "card",
    visible: 24,
    filterKey: ""
  };

  var PAGE_SIZE = 24;
  state.visible = PAGE_SIZE;

  var ITEMS = [];
  var META = { asOfDate: CFG.asOfDate || "" };
  var loaded = false;

  var $ = function (sel, root) { return (root || document).querySelector(sel); };
  var $$ = function (sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); };

  /* ---------- helpers ---------- */
  function esc(s) {
    return String(s == null ? "" : s).replace(/[&<>"']/g, function (ch) {
      return { "&": "&amp;", "<": "&lt;", ">": "&gt;", '"': "&quot;", "'": "&#39;" }[ch];
    });
  }
  function parseYmd(s) {
    var p = String(s).split("-").map(Number);
    return new Date(p[0], p[1] - 1, p[2]);
  }
  function startOfDay(d) { return new Date(d.getFullYear(), d.getMonth(), d.getDate()); }
  function todayMidnight() { return startOfDay(new Date()); }
  function daysUntil(deadline) {
    var diff = parseYmd(deadline) - todayMidnight();
    return Math.round(diff / 86400000);
  }
  var WEEKDAYS = ["일", "월", "화", "수", "목", "금", "토"];
  function deadlineLabel(deadline) {
    var d = parseYmd(deadline);
    var mm = String(d.getMonth() + 1).padStart(2, "0");
    var dd = String(d.getDate()).padStart(2, "0");
    return mm + "." + dd + "(" + WEEKDAYS[d.getDay()] + ")";
  }
  function ddayInfo(item) {
    /* 실제 마감일(deadline)이 있는 항목만 D-day 계산.
       0~3일 남음 = '마감 임박' 강조, 4~7일 남음 = 호박색 D-N */
    if (item.deadline) {
      var d = daysUntil(item.deadline);
      if (d < 0) return { cls: "ended", label: "마감", ended: true };
      if (d === 0) return { cls: "urgent", label: "마감 임박 · D-DAY" };
      if (d <= 3) return { cls: "urgent", label: "마감 임박 · D-" + d };
      if (d <= (CFG.urgentDays || 7)) return { cls: "soon", label: "D-" + d };
      return { cls: "normal", label: "D-" + d };
    }
    return { cls: "none", label: item.statusLabel || "상시" };
  }

  /* ---------- 찜(저장) — 로그인 없이 localStorage(moanote_saved_ids) ---------- */
  var SAVED_KEY = "moanote_saved_ids";
  var savedIds = {};
  function loadSaved() {
    savedIds = {};
    try {
      var raw = localStorage.getItem(SAVED_KEY);
      var arr = raw ? JSON.parse(raw) : [];
      if (Array.isArray(arr)) arr.forEach(function (id) { if (typeof id === "string" && id) savedIds[id] = true; });
    } catch (e) { savedIds = {}; }
  }
  function persistSaved() {
    try { localStorage.setItem(SAVED_KEY, JSON.stringify(Object.keys(savedIds))); } catch (e) {}
  }
  function isSaved(id) { return !!savedIds[id]; }
  function savedCount() {
    var n = 0;
    for (var i = 0; i < ITEMS.length; i++) if (savedIds[ITEMS[i].id]) n++;
    return n;
  }
  function syncSaveButtons() {
    $$(".save-btn").forEach(function (b) {
      var id = b.getAttribute("data-save-id");
      var on = isSaved(id);
      var title = b.getAttribute("data-save-title") || "";
      b.setAttribute("aria-pressed", on ? "true" : "false");
      b.setAttribute("title", on ? "찜 해제" : "찜하기");
      if (title) b.setAttribute("aria-label", (on ? "찜 해제: " : "찜하기: ") + title);
    });
  }
  function renderSavedToggle() {
    var btn = $("#saved-toggle");
    var cnt = $("#saved-count");
    if (cnt) cnt.textContent = String(savedCount());
    if (btn) btn.setAttribute("aria-pressed", state.savedOnly ? "true" : "false");
  }
  function publicSource(name) {
    return String(name == null ? "" : name).replace(/\s*\([A-Za-z0-9]+\)\s*$/, "").trim();
  }
  function catClass(cat) {
    return {
      "체험단": "cat-exp",
      "예약 오픈": "cat-book",
      "지원금": "cat-sub",
      "청약": "cat-housing",
      "핫딜": "cat-deal",
      "아이랑 나들이": "cat-kids",
      "지원금·청약": "cat-sub"
    }[cat] || "";
  }
  /* 청약홈에 올라온 실제 주택 청약·분양 공고만 청약으로 본다.
     (보금자리론·다자녀 감면·전세대출 등 정책·대출은 지원금에 남는다) */
  function isCheongyak(item) {
    if (!item) return false;
    if (item.category === "청약") return true;
    var ch = String(item.channel || "").trim();
    var src = String(item.sourceName || "").trim();
    return ch.indexOf("청약홈") === 0 || src.indexOf("청약홈") === 0;
  }
  function displayCategory(item) {
    if (item.category === "청약") return "청약";
    if (item.category === "지원금·청약") return isCheongyak(item) ? "청약" : "지원금";
    return item.category;
  }
  function linkLabel(item) {
    if (item.category === "예약 오픈") return "공식 페이지";
    if (item.linkType === "affiliate") return "상품 보기";
    return "원문 보기";
  }
  function ratioInfo(comp) {
    if (!comp || !comp.capacity) return null;
    if (comp.applicants == null) {
      return { text: comp.capacity + "명 모집", sub: "신청자 비공개", cls: "mid" };
    }
    var r = comp.applicants / comp.capacity;
    var txt;
    if (r >= 1) txt = String(Math.round(r * 10) / 10);
    else txt = String(Number(r.toFixed(2)));
    var cls = r < 1 ? "low" : r < 5 ? "mid" : "high";
    return { text: txt + ":1", sub: comp.applicants + "/" + comp.capacity + "명", cls: cls };
  }
  var CHANNEL_WORDS = ["인스타그램", "인스타", "릴스", "스토리", "하이라이트", "블로그", "유튜브", "맘카페", "클립", "방문형", "배송형", "뷰티테스터", "올리브영"];
  var STRIP_WORDS = ["후기", "체험단", "모집", "신청", "온라인"];
  var DATE_LIKE_RE = /\d{1,2}[./]\d{1,2}|\d+월|\d+년/;
  var RECRUIT_RE = /(?:모집\s*\d+\s*명|모집\s*기간\s*\d|수집\s*시점\s*표기)/;
  var KEEP_HINT = ["발표", "당첨", "리뷰 기간", "입주", "금리", "한도", "요금", "접수", "대상", "연령", "운영", "시간", "혜택", "할인", "가격", "제공", "개월", "기간"];
  var SEG_SPLIT_RE = /\s+·\s+|\s+\/\s+/;

  function normText(value) {
    return String(value == null ? "" : value).toLowerCase().replace(/[^0-9a-z가-힣]+/g, "");
  }
  function bigrams(text) {
    if (text.length < 2) return text ? [text] : [];
    var out = [];
    for (var i = 0; i < text.length - 1; i++) out.push(text.slice(i, i + 2));
    return out;
  }
  function countMap(list) {
    var map = {};
    for (var i = 0; i < list.length; i++) map[list[i]] = (map[list[i]] || 0) + 1;
    return map;
  }
  function dice(a, b) {
    var A = countMap(bigrams(a)), B = countMap(bigrams(b));
    var ta = 0, tb = 0, inter = 0, k;
    for (k in A) ta += A[k];
    for (k in B) tb += B[k];
    for (k in A) if (B[k]) inter += Math.min(A[k], B[k]);
    if (!ta || !tb) return 0;
    return 2 * inter / (ta + tb);
  }
  function coverage(part, whole) {
    var P = countMap(bigrams(part)), W = countMap(bigrams(whole));
    var tp = 0, inter = 0, k;
    for (k in P) tp += P[k];
    for (k in P) if (W[k]) inter += Math.min(P[k], W[k]);
    if (!tp) return 0;
    return inter / tp;
  }
  function channelLabel(item) {
    var ch = String(item.channel || "").trim();
    if (item.category === "체험단" || item.category === "아이랑 나들이") {
      ch = ch.replace("올리브영 뷰티테스터", "뷰티테스터").replace(/인스타그램/g, "인스타");
      ch = ch.replace(/인스타 릴스/g, "릴스").replace(/\s*·\s*/g, "·");
      if (!ch || /캠페인$/.test(ch) || ch === String(item.provider || "").trim() || ch === String(item.sourceName || "").trim()) {
        var rd = item.regionDetail || "";
        ch = (rd.indexOf("온라인") !== -1 || rd.indexOf("배송") !== -1) ? "배송형" : "방문형";
      }
    }
    return ch;
  }
  function cardHighlights(item) {
    var highlights = item.highlights || [];
    if (item.category !== "체험단" && item.category !== "아이랑 나들이") return highlights.slice();
    var chn = normText(channelLabel(item));
    var condn = normText(item.condition);
    var noten = normText(item.note);
    var regn = normText(item.region);
    var rdn = normText(item.regionDetail);
    var out = [];
    highlights.forEach(function (h) {
      var s = String(h || "").trim();
      if (!s || RECRUIT_RE.test(s)) return;
      var kept = [];
      s.split(SEG_SPLIT_RE).forEach(function (rawSeg) {
        var seg = rawSeg.trim();
        if (!seg) return;
        var n = normText(seg);
        if (!n || RECRUIT_RE.test(seg)) return;
        if (noten && (noten.indexOf(n) === 0 || n.indexOf(noten) === 0 || dice(n, noten) >= 0.5)) return;
        if (condn && (condn.indexOf(n) !== -1 || n.indexOf(condn) !== -1 || dice(n, condn) >= 0.5 || coverage(condn, n) >= 0.6)) return;
        if (CHANNEL_WORDS.some(function (w) { return seg.indexOf(w) !== -1; }) && !DATE_LIKE_RE.test(seg) && !KEEP_HINT.some(function (k) { return seg.indexOf(k) !== -1; })) {
          var residual = n;
          [chn].concat(CHANNEL_WORDS.map(normText), STRIP_WORDS.map(normText)).forEach(function (w) {
            if (w) residual = residual.split(w).join("");
          });
          if (residual.length <= 6) return;
        }
        if (regn && n.indexOf(regn) !== -1) {
          var res = n.split(regn).join("");
          if (rdn && (rdn.indexOf(res) !== -1 || res.indexOf(rdn) !== -1 || dice(res, rdn) >= 0.6)) return;
          if (res === "" || res === chn || res === condn || res === "위치") return;
        }
        if (rdn && rdn.length >= 3 && (rdn.indexOf(n) !== -1 || n.indexOf(rdn) !== -1) && !DATE_LIKE_RE.test(seg)) return;
        kept.push(seg);
      });
      if (kept.length) {
        var joined = kept.join(" · ");
        if (out.indexOf(joined) === -1) out.push(joined);
      }
    });
    return out;
  }
  function itemById(id) {
    for (var i = 0; i < ITEMS.length; i++) if (ITEMS[i].id === id) return ITEMS[i];
    return null;
  }
  function categoriesOf(item) {
    var list = [displayCategory(item)];
    if (Array.isArray(item.tags)) {
      item.tags.forEach(function (t) { if (list.indexOf(t) === -1) list.push(t); });
    }
    return list;
  }
  function matchesCategory(item, cat) {
    /* 홈 '오늘의 공고' 탭은 체험단 · 예약 오픈 · 핫딜 세 가지.
       지원금 · 청약 · 아이랑 나들이는 각각 전용 정리 페이지에서 보여준다. */
    if (cat === "전체") return HOME_TABS.indexOf(displayCategory(item)) !== -1;
    if (HOME_TABS.indexOf(cat) !== -1) return displayCategory(item) === cat;
    if (cat === "청약") return isCheongyak(item);
    if (cat === "지원금") return (item.category === "지원금·청약" || item.category === "지원금") && !isCheongyak(item);
    if (cat === "지원금·청약") return item.category === "지원금·청약";
    return categoriesOf(item).indexOf(cat) !== -1;
  }
  var HOME_TABS = ["체험단", "예약 오픈", "핫딜"];
  function isHomeItem(item) { return HOME_TABS.indexOf(displayCategory(item)) !== -1; }
  function haystack(item) {
    return [
      item.title, item.provider, item.summary, (item.highlights || []).join(" "),
      item.region, item.regionDetail, item.channel, item.condition, item.note,
      (item.tags || []).join(" "), item.open_rule, item.age_group, item.fee, item.sourceName
    ].filter(Boolean).join(" ").toLowerCase();
  }

  /* ---------- filtering / sorting ---------- */
  function filteredItems() {
    var q = state.q.trim().toLowerCase();
    var list = ITEMS.filter(function (item) {
      if (state.savedOnly) {
        /* 찜한 공고만: '전체' 탭에서는 허브(지원금·청약·나들이)에서 찜한 항목까지 모두 보여 준다 */
        if (!savedIds[item.id]) return false;
        if (state.category !== "전체" && !matchesCategory(item, state.category)) return false;
      } else if (!matchesCategory(item, state.category)) return false;
      if (state.region !== "전국") {
        var inRegion = item.region === state.region;
        var national = state.includeNational && item.region === "전국";
        if (!inRegion && !national) return false;
      }
      if (q && haystack(item).indexOf(q) === -1) return false;
      return true;
    });
    return sortItems(list);
  }
  function cmpListed(a, b) {
    var la = a.listedAt || "", lb = b.listedAt || "";
    if (la !== lb) return lb < la ? -1 : 1;
    return 0;
  }
  function cmpDeadline(a, b) {
    var da = a.deadline ? daysUntil(a.deadline) : null;
    var db = b.deadline ? daysUntil(b.deadline) : null;
    if (da === null && db === null) return cmpListed(a, b);
    if (da === null) return 1;
    if (db === null) return -1;
    var ka = da < 0 ? 1000000 - da : da;
    var kb = db < 0 ? 1000000 - db : db;
    if (ka !== kb) return ka - kb;
    return cmpListed(a, b);
  }
  function sortItems(list) {
    var copy = list.slice();
    if (state.sort === "latest") {
      copy.sort(function (a, b) { return cmpListed(a, b) || cmpDeadline(a, b); });
    } else {
      copy.sort(cmpDeadline);
    }
    return copy;
  }

  /* ---------- rendering: filter controls ---------- */
  function renderCategoryTabs() {
    var wrap = $("#category-tabs");
    if (!wrap) return;
    wrap.innerHTML = CFG.categories.map(function (c) {
      var n = ITEMS.filter(function (i) { return matchesCategory(i, c.id); }).length;
      var active = state.category === c.id;
      return '<button type="button" class="tab" role="tab" data-cat="' + esc(c.id) + '" aria-selected="' + (active ? "true" : "false") + '"' + (active ? ' tabindex="0"' : ' tabindex="-1"') + '>' +
        esc(c.label) + ' <span class="count">' + n + "</span></button>";
    }).join("");
  }

  function renderRegionChips() {
    var wrap = $("#region-chips");
    if (!wrap) return;
    var pool = ITEMS.filter(isHomeItem);
    var regions = CFG.regions.filter(function (r) {
      if (r === "전국") return true;
      return pool.some(function (i) { return i.region === r; });
    });
    wrap.innerHTML = regions.map(function (r) {
      var n = r === "전국" ? pool.length : pool.filter(function (i) { return i.region === r; }).length;
      var active = state.region === r;
      return '<button type="button" class="chip" data-region="' + esc(r) + '" aria-pressed="' + (active ? "true" : "false") + '">' +
        esc(r) + ' <span class="n' + (n === 0 ? " zero" : "") + '">' + n + "</span></button>";
    }).join("");
    var sw = $("#national-switch-wrap");
    if (sw) sw.hidden = state.region === "전국";
  }

  function renderActiveFilters() {
    var el = $("#active-filters");
    if (!el) return;
    var pills = [];
    if (state.savedOnly) pills.push('<span class="pill">♡ 찜한 공고만</span>');
    if (state.category !== "전체") pills.push('<span class="pill">분류 · ' + esc(state.category) + "</span>");
    if (state.region !== "전국") pills.push('<span class="pill">지역 · ' + esc(state.region) + (state.includeNational ? " + 전국" : "") + "</span>");
    if (state.q.trim()) pills.push('<span class="pill">검색 · "' + esc(state.q.trim()) + '"</span>');
    el.innerHTML = pills.join("");
    var foot = el.closest ? el.closest(".filter-foot") : null;
    if (foot) foot.hidden = pills.length === 0;
    var resetBtn = $("#reset-filters");
    if (resetBtn) resetBtn.hidden = pills.length === 0;
  }

  /* ---------- rendering: cards ---------- */
  function pointsHtml(item) {
    var list = cardHighlights(item);
    if (!list.length) return "";
    return '<ul class="card-points">' + list.map(function (h) { return "<li>" + esc(h) + "</li>"; }).join("") + "</ul>";
  }

  function factsHtml(item) {
    var d = ddayInfo(item);
    var r = ratioInfo(item.competition);
    var deadlineCell = item.deadline
      ? '<time datetime="' + esc(item.deadline) + '">' + esc(deadlineLabel(item.deadline)) + "</time>" + (item.deadlineNote ? '<small title="' + esc(item.deadlineNote) + '">' + esc(item.deadlineNote) + "</small>" : "")
      : '<span class="fact-main">' + esc(item.statusLabel || "상시") + "</span>";
    var ratioCell = r
      ? '<strong class="ratio ' + r.cls + '">' + esc(r.text) + "</strong><small>" + esc(r.sub) + "</small>"
      : '<span class="fact-main">—</span>';
    var ch = channelLabel(item);
    var cond = item.condition || "";
    var condHtml = cond ? '<small title="' + esc(cond) + '">' + esc(cond) + "</small>" : "";
    var chTitle = ch + (cond ? " · " + cond : "");
    return '<dl class="card-facts">' +
      '<div><dt>채널</dt><dd title="' + esc(chTitle) + '"><span class="fact-main">' + esc(ch || "—") + "</span>" + condHtml + "</dd></div>" +
      "<div><dt>경쟁률</dt><dd>" + ratioCell + "</dd></div>" +
      "<div><dt>마감</dt><dd>" + deadlineCell + "</dd></div>" +
      "</dl>";
  }

  function bookingFactsHtml(item) {
    var also = (item.alsoSee || []).map(function (a) {
      return '<a href="' + esc(a.url) + '" target="_blank" rel="noopener noreferrer nofollow">' + esc(a.name) + " ↗</a>";
    }).join(" · ");
    return '<dl class="booking-facts">' +
      '<div><dt>예약 오픈 규칙</dt><dd class="rule">' + esc(item.open_rule || "공식 페이지에서 확인") +
        (item.open_rule_detail ? "<small>" + esc(item.open_rule_detail) + "</small>" : "") + "</dd></div>" +
      "<div><dt>권장 연령</dt><dd>" + esc(item.age_group || "공식 안내 참고") + "</dd></div>" +
      "<div><dt>요금</dt><dd>" + esc(item.fee || "공식 안내 참고") + "</dd></div>" +
      '<div><dt>공식 예약</dt><dd><a href="' + esc(item.official_url || item.url) + '" target="_blank" rel="noopener noreferrer nofollow">' + esc(item.official_url_label || "공식 예약 페이지") + " ↗</a>" +
        (also ? "<small>" + also + "</small>" : "") + "</dd></div>" +
      "</dl>";
  }

  var COVER_SPECS = {
    "체험단": ["cat-exp", "체험단", '<path d="m12 4.9 2.1 4.3 4.7.7-3.4 3.3.8 4.6-4.2-2.1-4.2 2.1.8-4.6-3.4-3.3 4.7-.7L12 4.9Z"/>'],
    "예약 오픈": ["cat-book", "예약 오픈", '<rect x="4" y="6.6" width="16" height="13.4" rx="2.2"/><path d="M4 10.6h16M8.2 3.8v4M15.8 3.8v4"/><path d="M8.6 14.6h3.2"/>'],
    "지원금": ["cat-sub", "지원금", '<circle cx="12" cy="12" r="8"/><path d="m8.3 8.8 3.7 6.6 3.7-6.6M8 11.9h8M8 14.5h8"/>'],
    "청약": ["cat-housing", "청약", '<path d="M3.8 11.4 12 4.8l8.2 6.6v7.3a1.1 1.1 0 0 1-1.1 1.1H4.9a1.1 1.1 0 0 1-1.1-1.1v-7.3Z"/><path d="M9.4 19.8v-5.3h5.2v5.3"/>'],
    "핫딜": ["cat-deal", "핫딜", '<path d="M12.6 4H20v7.4l-8 8a1.4 1.4 0 0 1-2 0l-5.4-5.4a1.4 1.4 0 0 1 0-2l8-8Z"/><circle cx="15.8" cy="8.2" r="1.2"/>'],
    "아이랑 나들이": ["cat-kids", "아이랑 나들이", '<path d="M12 20.5v-5.4"/><path d="M12 3.9 6.6 11h3.2L6 15.2h12L14.2 11h3.2L12 3.9Z"/>']
  };
  function saveBtnHtml(item) {
    var on = isSaved(item.id);
    var t = esc(item.title);
    return '<button type="button" class="save-btn" data-save-id="' + esc(item.id) + '" data-save-title="' + t + '" aria-pressed="' + (on ? "true" : "false") + '" aria-label="' + (on ? "찜 해제: " : "찜하기: ") + t + '" title="' + (on ? "찜 해제" : "찜하기") + '">' +
      '<svg viewBox="0 0 24 24" aria-hidden="true"><path d="M12 20.2 4.9 13.1a4.7 4.7 0 0 1 6.6-6.7l.5.5.5-.5a4.7 4.7 0 0 1 6.6 6.7L12 20.2Z"/></svg></button>';
  }
  function coverHtml(item) {
    var cat = displayCategory(item);
    var spec = COVER_SPECS[cat] || COVER_SPECS["체험단"];
    var fb = '<span class="cover-fallback cover-' + spec[0] + '" aria-hidden="true">' +
      '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="1.7" stroke-linecap="round" stroke-linejoin="round">' + spec[2] + '</svg>' +
      '<span class="cover-kind">' + esc(spec[1]) + '</span></span>';
    var photo = "";
    if (item.image) {
      photo = '<span class="cover-photo"><img class="cover-img" src="' + esc(item.image) + '" alt="" loading="lazy" decoding="async" referrerpolicy="no-referrer" onerror="this.parentNode.remove()">' +
        '<span class="cover-credit">사진: ' + esc(item.imageCredit || "한국관광공사") + '</span></span>';
    }
    return '<div class="card-cover" data-cover>' + fb + photo + saveBtnHtml(item) + '</div>';
  }

  function cardHtml(item) {
    var d = ddayInfo(item);
    var extraTags = (item.tags || []).filter(function (t) { return t !== item.category; })
      .map(function (t) { return '<span class="badge badge-tag">' + esc(t) + "</span>"; }).join("");
    var also = (item.category !== "예약 오픈" && item.alsoSee && item.alsoSee.length)
      ? '<p class="card-source">참고: ' + item.alsoSee.map(function (a) {
          return '<a href="' + esc(a.url) + '" target="_blank" rel="noopener noreferrer nofollow">' + esc(a.name) + " ↗</a>";
        }).join(" · ") + "</p>"
      : "";
    var rel = "noopener noreferrer nofollow" + (item.linkType === "affiliate" ? " sponsored" : "");
    return '<article class="card' + (d.ended ? " is-ended" : "") + '" id="item-' + esc(item.id) + '" data-id="' + esc(item.id) + '" data-save-id="' + esc(item.id) + '">' +
      coverHtml(item) +
      '<div class="card-badges">' +
        '<span class="badge badge-region">' + esc(item.region) + "</span>" +
        '<span class="badge badge-cat ' + catClass(displayCategory(item)) + '">' + esc(displayCategory(item)) + "</span>" +
        extraTags +
        '<span class="dday ' + d.cls + '">' + esc(d.label) + "</span>" +
      "</div>" +
      '<div class="card-head"><p class="card-provider">' + esc(item.provider) + "</p>" +
      '<h3 class="card-title">' + esc(item.title) + "</h3></div>" +
      '<p class="card-summary">' + esc(item.summary) + "</p>" +
      pointsHtml(item) +
      (item.category === "예약 오픈" ? bookingFactsHtml(item) : factsHtml(item)) +
      (item.regionDetail ? '<p class="card-loc" title="' + esc(item.regionDetail) + '"><span>' + esc(item.regionDetail) + "</span></p>" : "") +
      also +
      (item.note ? '<p class="card-note" title="' + esc(item.note) + '"><span class="note-label">안내</span><span class="note-text">' + esc(item.note) + "</span></p>" : "") +
      (item.disclosure ? '<p class="card-disclosure">' + esc(item.disclosure) + "</p>" : "") +
      '<div class="card-foot">' +
        '<span class="card-source card-from" title="' + esc(publicSource(item.sourceName)) + '">' + esc(publicSource(item.sourceName)) + "</span>" +
        '<a class="btn-origin' + (item.linkType === "affiliate" ? " affiliate" : "") + '" href="' + esc(item.url) + '" target="_blank" rel="' + rel + '" aria-label="' + esc(item.title) + " " + esc(linkLabel(item)) + ' (새 창)">' + esc(linkLabel(item)) + ' <span class="arrow" aria-hidden="true">↗</span></a>' +
      "</div>" +
      "</article>";
  }

  /* ---------- rendering: table ---------- */
  function tableHtml(items) {
    var rows = items.map(function (item) {
      var d = ddayInfo(item);
      var r = ratioInfo(item.competition);
      var dl = item.deadline ? deadlineLabel(item.deadline) : (item.statusLabel || "상시");
      var subLines = "";
      if (item.category === "예약 오픈") {
        subLines = '<span class="t-sub"><b>오픈</b> ' + esc(item.open_rule || "공식 확인") + "</span>" +
          '<span class="t-sub"><b>연령</b> ' + esc(item.age_group || "-") + "</span>" +
          '<span class="t-sub"><b>요금</b> ' + esc(item.fee || "-") + "</span>";
      }
      var metaBits = [];
      var chLabel = channelLabel(item);
      if (chLabel) metaBits.push(esc(chLabel));
      if (item.condition) metaBits.push(esc(item.condition));
      var rel = "noopener noreferrer nofollow" + (item.linkType === "affiliate" ? " sponsored" : "");
      return '<tr class="' + (d.ended ? "is-ended" : "") + '" id="row-' + esc(item.id) + '">' +
        '<td><span class="dday ' + d.cls + '">' + esc(d.label) + '</span><span class="t-meta" style="display:block;margin-top:4px">' + esc(dl) + "</span></td>" +
        '<td><span class="badge badge-cat ' + catClass(displayCategory(item)) + '">' + esc(displayCategory(item)) + "</span></td>" +
        "<td>" + esc(item.region) + (item.regionDetail ? '<span class="t-meta" style="display:block">' + esc(item.regionDetail) + "</span>" : "") + "</td>" +
        "<td><span class=\"t-provider\">" + esc(item.provider) + '</span><a class="t-title" href="#item-' + esc(item.id) + '" data-jump="' + esc(item.id) + '">' + esc(item.title) + "</a>" +
          '<span class="t-summary">' + esc(item.summary) + "</span>" + subLines + "</td>" +
        '<td class="t-meta">' + metaBits.join("<br>") + "</td>" +
        '<td class="t-meta">' + (r ? '<strong class="ratio ' + r.cls + '">' + esc(r.text) + "</strong><br>" + esc(r.sub) : "—") + "</td>" +
        '<td class="col-link"><a class="btn-origin' + (item.linkType === "affiliate" ? " affiliate" : "") + '" href="' + esc(item.url) + '" target="_blank" rel="' + rel + '">' + esc(linkLabel(item)) + ' ↗</a></td>' +
        "</tr>";
    }).join("");
    return '<table class="data-table"><caption>표 보기 — 카드의 공고를 한 줄씩 비교할 수 있어요. (가로로 스크롤할 수 있습니다)</caption>' +
      "<thead><tr><th>마감</th><th>분류</th><th>지역</th><th>공고 · 핵심 혜택</th><th>채널 · 조건</th><th>경쟁률</th><th>원문</th></tr></thead>" +
      "<tbody>" + rows + "</tbody></table>";
  }

  /* ---------- main render ---------- */
  function render() {
    if (!loaded) return;
    var items = filteredItems();
    var listEl = $("#item-list");
    var tableEl = $("#table-view");
    var emptyEl = $("#empty-state");
    var noteEl = $("#region-note");
    var summaryEl = $("#result-summary");
    var adMid = $("#ad-mid");

    /* pagination: 필터·검색·정렬·보기가 바뀌면 첫 24개부터 다시 */
    var filterKey = [state.category, state.region, state.includeNational, state.sort, state.q.trim(), state.view, state.savedOnly ? "1" : "0"].join("|");
    if (filterKey !== state.filterKey) { state.filterKey = filterKey; state.visible = PAGE_SIZE; }
    /* deep-link(?item= / #item-) 대상이 첫 페이지 밖이면 그 카드까지 펼침 */
    var wantedId = null;
    if (location.hash.indexOf("#item-") === 0) wantedId = location.hash.slice(6);
    try { var sp0 = new URLSearchParams(location.search); if (sp0.get("item")) wantedId = sp0.get("item"); } catch (e) {}
    if (wantedId) {
      for (var wi = 0; wi < items.length; wi++) {
        if (items[wi].id === wantedId && wi >= state.visible) { state.visible = wi + 1; break; }
      }
    }
    var shown = items.slice(0, state.visible);
    var hasMore = items.length > shown.length;

    var natBox = $("#include-national");
    if (natBox) natBox.checked = state.includeNational;
    renderCategoryTabs();
    renderRegionChips();
    renderActiveFilters();
    renderSavedToggle();

    /* summary text */
    var desc = [];
    if (state.savedOnly) desc.push("찜한 공고만");
    if (state.category !== "전체") desc.push(state.category);
    if (state.region !== "전국") desc.push(state.region + (state.includeNational ? " + 전국" : ""));
    if (state.q.trim()) desc.push('"' + state.q.trim() + '"');
    if (summaryEl) {
      summaryEl.innerHTML = "조건에 맞는 공고 <strong>" + items.length + "</strong>건" +
        (desc.length ? " · " + esc(desc.join(" · ")) : " · 전체") +
        ' <span class="t-meta">(데이터 기준일 ' + esc(META.asOfDate || CFG.asOfDate || "") + ")</span>";
    }

    /* region note: no local posts for selected region */
    if (noteEl) {
      var localCount = state.region === "전국" ? null : ITEMS.filter(function (i) {
        return i.region === state.region && matchesCategory(i, state.category) && (!state.q.trim() || haystack(i).indexOf(state.q.trim().toLowerCase()) !== -1);
      }).length;
      if (localCount === 0) {
        var natCount = items.length;
        if (state.includeNational) {
          noteEl.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="10"/><path d="M12 16v-4M12 8h.01"/></svg>' +
            "<div><strong>" + esc(state.region) + "</strong> 지역 전용 공고는 아직 없어요. 지금은 <strong>전국 공고 " + natCount + "건</strong>을 함께 보여드리고 있어요. 지역 공고는 자동 수집으로 차차 채워질 예정이에요.</div>";
          noteEl.hidden = false;
        } else {
          noteEl.hidden = true;
        }
      } else {
        noteEl.hidden = true;
      }
    }

    /* list / table / empty */
    var hasItems = items.length > 0;
    if (emptyEl) emptyEl.hidden = hasItems;
    if (listEl) listEl.hidden = !hasItems || state.view !== "card";
    if (tableEl) tableEl.hidden = !hasItems || state.view !== "table";

    if (hasItems) {
      if (state.view === "card") {
        listEl.innerHTML = shown.map(cardHtml).join("");
        if (adMid) {
          var cards = $$(".card", listEl);
          if (cards.length > 8) cards[7].after(adMid);
          else listEl.after(adMid);
        }
        /* deep-link highlight when ?item= or #item-... */
        highlightFromHash();
      } else {
        tableEl.innerHTML = tableHtml(shown);
        if (adMid && tableEl.parentNode) tableEl.after(adMid);
        $$("[data-jump]", tableEl).forEach(function (a) {
          a.addEventListener("click", function (ev) {
            ev.preventDefault();
            var id = a.getAttribute("data-jump");
            setView("card");
            var card = document.getElementById("item-" + id);
            if (card) {
              card.scrollIntoView({ behavior: "smooth", block: "start" });
              card.classList.add("is-flash");
              setTimeout(function () { card.classList.remove("is-flash"); }, 1600);
            }
          });
        });
      }
    } else if (emptyEl) {
      var noSaved = state.savedOnly && savedCount() === 0;
      var isRegionOnly = !state.savedOnly && state.region !== "전국" && !state.includeNational && state.category === "전체" && !state.q.trim();
      var emptyTitle = noSaved ? "아직 찜한 공고가 없어요"
        : (isRegionOnly ? esc(state.region) + " 지역 전용 공고는 아직 없어요" : "조건에 맞는 공고가 없어요");
      var emptyText = noSaved
        ? "카드의 ♡를 누르면 마음에 드는 공고가 여기에 모여요. 로그인 없이 이 브라우저에 저장되고, 나중에 다시 들어와도 그대로 남아 있어요."
        : (isRegionOnly
          ? "지역 공고는 자동 수집으로 확장할 수 있게 준비하고 있어요. 지금은 전국 공고를 함께 보거나 전체 목록을 볼 수 있어요."
          : (state.savedOnly ? "찜한 공고 중 이 조건에 맞는 항목이 없어요. 조건을 풀거나 다른 공고를 찜해 보세요."
            : "검색어를 줄이거나 다른 지역·카테고리를 선택해 보세요. 새 공고는 계속 추가됩니다."));
      emptyEl.innerHTML =
        '<div class="emoji" aria-hidden="true">' + (noSaved ? "♡" : "🗒️") + "</div>" +
        "<h3>" + emptyTitle + "</h3>" +
        "<p>" + emptyText + "</p>" +
        '<div class="empty-actions">' +
          '<button type="button" class="btn primary" data-action="reset">전체 공고 보기</button>' +
          (state.region !== "전국" && !state.includeNational ? '<button type="button" class="btn" data-action="include-national">전국 공고 포함해서 보기</button>' : "") +
          (state.q.trim() ? '<button type="button" class="btn" data-action="clear-q">검색어 지우기</button>' : "") +
        "</div>" +
        '<p class="empty-hubs">지원금·청약·아이랑 나들이는 <a href="nationwide-benefits.html">지원금</a> · <a href="housing-subscriptions.html">청약</a> · <a href="kids-weekend.html">아이랑 나들이</a> 전용 페이지에서 찾아보세요.</p>';
    }

    /* 더 보기 (24개씩) */
    var moreEl = $("#load-more");
    var moreMeta = $("#load-more-meta");
    var showMore = hasItems && hasMore;
    if (moreEl) moreEl.hidden = !showMore;
    if (showMore && moreMeta) {
      moreMeta.textContent = "전체 " + items.length + "건 중 " + shown.length + "건 표시 중";
    }

    /* empty state buttons */
    if (emptyEl) {
      $$("[data-action]", emptyEl).forEach(function (b) {
        b.addEventListener("click", function () {
          var act = b.getAttribute("data-action");
          if (act === "reset") resetAll();
          if (act === "include-national") { state.includeNational = true; syncAndRender(); }
          if (act === "clear-q") { state.q = ""; var inp = $("#search-input"); if (inp) inp.value = ""; syncAndRender(); }
        });
      });
    }
    syncUrl();
  }

  function highlightFromHash() {
    var id = null;
    if (location.hash.indexOf("#item-") === 0) id = location.hash.slice(6);
    var sp = new URLSearchParams(location.search);
    if (sp.get("item")) id = sp.get("item");
    if (!id) return;
    var el = document.getElementById("item-" + id);
    if (el) {
      el.classList.add("is-flash");
      setTimeout(function () { el.classList.remove("is-flash"); }, 1800);
    }
  }

  function syncUrl() {
    try {
      var p = new URLSearchParams();
      if (state.category !== "전체") p.set("cat", state.category);
      if (state.region !== "전국") p.set("region", state.region);
      if (!state.includeNational) p.set("national", "0");
      if (state.sort !== (CFG.defaultSort || "deadline")) p.set("sort", state.sort);
      if (state.q.trim()) p.set("q", state.q.trim());
      if (state.savedOnly) p.set("saved", "1");
      if (state.view !== "card") p.set("view", state.view);
      var qs = p.toString();
      var next = location.pathname + (qs ? "?" + qs : "") + location.hash;
      history.replaceState(null, "", next);
    } catch (e) { /* ignore (e.g. sandboxed file://) */ }
  }

  function syncAndRender() { render(); }

  function resetAll() {
    state.category = "전체";
    state.region = "전국";
    state.includeNational = true;
    state.sort = CFG.defaultSort || "deadline";
    state.q = "";
    state.savedOnly = false;
    state.visible = PAGE_SIZE;
    state.filterKey = "";
    var inp = $("#search-input"); if (inp) inp.value = "";
    var sel = $("#sort-select"); if (sel) sel.value = state.sort;
    syncAndRender();
    window.scrollTo({ top: 0, behavior: "smooth" });
  }

  function setView(v) {
    state.view = v === "table" ? "table" : "card";
    $$("[data-view]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-view") === state.view ? "true" : "false"); });
    render();
  }

  /* ---------- static fallback ---------- */
  function renderStaticFallback() {
    /* JS는 켜졌지만 데이터 로드에 실패한 경우: pre-rendered HTML을 그대로 두고 필터만 숨김 */
    var panel = $(".panel");
    if (panel) {
      var msg = document.createElement("p");
      msg.className = "t-meta";
      msg.textContent = "목록을 불러오지 못해 기본 목록을 표시하고 있어요. 새로고침해 주세요.";
      panel.prepend(msg);
    }
  }

  /* ---------- events ---------- */
  function bindEvents() {
    /* search (debounced) */
    var input = $("#search-input");
    var timer = null;
    if (input) {
      input.addEventListener("input", function () {
        clearTimeout(timer);
        timer = setTimeout(function () {
          state.q = input.value || "";
          syncAndRender();
        }, 140);
      });
      input.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape" && input.value) { input.value = ""; state.q = ""; syncAndRender(); }
      });
      var clearBtn = $("#search-clear");
      if (clearBtn) clearBtn.addEventListener("click", function () {
        input.value = ""; state.q = ""; syncAndRender(); input.focus();
      });
    }
    function updateClear() {
      var c = $("#search-clear");
      if (c && input) c.hidden = !input.value;
    }
    if (input) input.addEventListener("input", updateClear);
    updateClear();

    /* category tabs */
    var tabs = $("#category-tabs");
    if (tabs) tabs.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-cat]");
      if (!btn) return;
      state.category = btn.getAttribute("data-cat");
      syncAndRender();
    });
    if (tabs) tabs.addEventListener("keydown", function (ev) {
      var btns = $$(".tab", tabs);
      var idx = btns.indexOf(document.activeElement);
      if (idx === -1) return;
      var next = null;
      if (ev.key === "ArrowRight") next = btns[(idx + 1) % btns.length];
      if (ev.key === "ArrowLeft") next = btns[(idx - 1 + btns.length) % btns.length];
      if (next) { ev.preventDefault(); next.focus(); next.click(); }
    });

    /* region chips */
    var chips = $("#region-chips");
    if (chips) chips.addEventListener("click", function (ev) {
      var btn = ev.target.closest("[data-region]");
      if (!btn) return;
      state.region = btn.getAttribute("data-region");
      syncAndRender();
    });

    /* national switch */
    var nat = $("#include-national");
    if (nat) nat.addEventListener("change", function () {
      state.includeNational = !!nat.checked;
      syncAndRender();
    });

    /* sort */
    var sortSel = $("#sort-select");
    if (sortSel) sortSel.addEventListener("change", function () {
      state.sort = sortSel.value;
      syncAndRender();
    });

    /* view toggle */
    $$("[data-view]").forEach(function (b) {
      b.addEventListener("click", function () { setView(b.getAttribute("data-view")); });
    });

    /* reset */
    var resetBtn = $("#reset-filters");
    if (resetBtn) resetBtn.addEventListener("click", resetAll);

    /* load more (24개씩) */
    var moreBtn = $("#load-more-btn");
    if (moreBtn) moreBtn.addEventListener("click", function () {
      state.visible += PAGE_SIZE;
      render();
      var mb = $("#load-more-btn");
      if (mb && mb.offsetParent !== null) mb.focus({ preventScroll: true });
    });

    /* 찜한 공고 토글 */
    var savedToggle = $("#saved-toggle");
    if (savedToggle) savedToggle.addEventListener("click", function () {
      state.savedOnly = !state.savedOnly;
      syncAndRender();
      var lt = $("#list-top");
      if (state.savedOnly && lt) lt.scrollIntoView({ behavior: "smooth", block: "start" });
    });

    /* 카드의 ♡(찜) — 로그인 없이 localStorage(moanote_saved_ids)에 저장 */
    document.addEventListener("click", function (ev) {
      var sb = ev.target.closest ? ev.target.closest(".save-btn") : null;
      if (!sb) return;
      ev.preventDefault();
      var sid = sb.getAttribute("data-save-id");
      if (!sid) return;
      if (savedIds[sid]) delete savedIds[sid]; else savedIds[sid] = true;
      persistSaved();
      syncSaveButtons();
      renderSavedToggle();
      if (state.savedOnly) render();
    });

    /* header "전체 공고" links etc. */
    document.addEventListener("click", function (ev) {
      var a = ev.target.closest("[data-scroll-list]");
      if (a) {
        ev.preventDefault();
        var target = $("#list-top");
        if (target) target.scrollIntoView({ behavior: "smooth", block: "start" });
      }
    });
  }

  /* ---------- contact modal ---------- */
  function initModal() {
    var modal = $("#contact-modal");
    if (!modal) return;
    var lastFocus = null;
    function open() {
      lastFocus = document.activeElement;
      modal.hidden = false;
      document.body.style.overflow = "hidden";
      var close = $(".modal-close", modal);
      if (close) close.focus();
    }
    function close() {
      modal.hidden = true;
      document.body.style.overflow = "";
      if (lastFocus && lastFocus.focus) lastFocus.focus();
    }
    $$("[data-open-contact]").forEach(function (b) {
      b.addEventListener("click", function (ev) { ev.preventDefault(); open(); });
    });
    $$("[data-close-modal]", modal).forEach(function (b) { b.addEventListener("click", close); });
    document.addEventListener("keydown", function (ev) {
      if (modal.hidden) return;
      if (ev.key === "Escape") close();
      if (ev.key === "Tab") {
        var f = $$('a[href], button:not([disabled]), textarea, input, select', modal).filter(function (el) { return el.offsetParent !== null; });
        if (!f.length) return;
        var first = f[0], last = f[f.length - 1];
        if (ev.shiftKey && document.activeElement === first) { ev.preventDefault(); last.focus(); }
        else if (!ev.shiftKey && document.activeElement === last) { ev.preventDefault(); first.focus(); }
      }
    });
    var copyBtn = $("[data-copy-email]", modal);
    if (copyBtn) copyBtn.addEventListener("click", function () {
      var email = copyBtn.getAttribute("data-copy-email");
      var done = function () {
        var old = copyBtn.textContent;
        copyBtn.textContent = "복사됐어요 ✓";
        setTimeout(function () { copyBtn.textContent = old; }, 1600);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(email).then(done).catch(function () {});
      } else {
        var ta = document.createElement("textarea");
        ta.value = email; document.body.appendChild(ta); ta.select();
        try { document.execCommand("copy"); done(); } catch (e) {}
        document.body.removeChild(ta);
      }
    });
  }

  /* ---------- theme ---------- */
  function initTheme() {
    var KEY = "moa-theme";
    var stored = null;
    try { stored = localStorage.getItem(KEY); } catch (e) {}
    var mql = window.matchMedia ? window.matchMedia("(prefers-color-scheme: dark)") : null;
    function isDark() {
      if (stored === "dark") return true;
      if (stored === "light") return false;
      return !!(mql && mql.matches);
    }
    function apply() {
      if (stored === "dark" || stored === "light") document.documentElement.setAttribute("data-theme", stored);
      else document.documentElement.removeAttribute("data-theme");
      $$(".theme-toggle").forEach(function (b) {
        b.setAttribute("aria-label", isDark() ? "라이트 모드로 보기" : "다크 모드로 보기");
        b.setAttribute("title", isDark() ? "라이트 모드로 보기" : "다크 모드로 보기");
        b.innerHTML = isDark()
          ? '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><circle cx="12" cy="12" r="4"/><path d="M12 2v2M12 20v2M4.93 4.93l1.41 1.41M17.66 17.66l1.41 1.41M2 12h2M20 12h2M6.34 17.66l-1.41 1.41M19.07 4.93l-1.41 1.41"/></svg>'
          : '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2" stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M21 12.79A9 9 0 1 1 11.21 3 7 7 0 0 0 21 12.79z"/></svg>';
      });
    }
    $$(".theme-toggle").forEach(function (b) {
      b.addEventListener("click", function () {
        stored = isDark() ? "light" : "dark";
        try { localStorage.setItem(KEY, stored); } catch (e) {}
        apply();
      });
    });
    if (mql && mql.addEventListener) mql.addEventListener("change", function () { if (!stored) apply(); });
    apply();
  }

  /* ---------- ads ---------- */
  function initAds() {
    var ads = CFG.ads || {};
    var slots = $$("[data-ad-slot]");
    if (!slots.length) return;
    if (ads.enabled && ads.client) {
      if (!document.querySelector("script[data-adsense]")) {
        var s = document.createElement("script");
        s.async = true;
        s.dataset.adsense = "1";
        s.src = "https://pagead2.googlesyndication.com/pagead/js/adsbygoogle.js?client=" + encodeURIComponent(ads.client);
        s.crossOrigin = "anonymous";
        document.head.appendChild(s);
      }
      slots.forEach(function (el) {
        el.hidden = false;
        el.innerHTML = "";
        var ins = document.createElement("ins");
        ins.className = "adsbygoogle";
        ins.style.display = "block";
        ins.style.width = "100%";
        ins.setAttribute("data-ad-client", ads.client);
        var sid = ads.slots && ads.slots[el.getAttribute("data-ad-slot")];
        if (sid) ins.setAttribute("data-ad-slot", sid);
        ins.setAttribute("data-ad-format", "auto");
        ins.setAttribute("data-full-width-responsive", "true");
        el.appendChild(ins);
        try { (window.adsbygoogle = window.adsbygoogle || []).push({}); } catch (e) {}
      });
    } else if (ads.showPlaceholders) {
      slots.forEach(function (el) {
        el.hidden = false;
        el.innerHTML = '<span class="ad-label">광고 영역 미리보기 · ' + esc(el.getAttribute("data-ad-slot")) + "</span>";
      });
    }
  }

  /* ---------- data load ---------- */
  function readUrlState() {
    try {
      var sp = new URLSearchParams(location.search);
      var cat = sp.get("cat");
      if (cat === "지원금·청약") cat = "지원금";  /* 예전 링크 호환 */
      if (cat && CFG.categories.some(function (c) { return c.id === cat; })) state.category = cat;
      else if (cat === "지원금" || cat === "청약" || cat === "아이랑 나들이") state.category = "전체";  /* 전용 페이지로 옮긴 분류 */
      var region = sp.get("region");
      if (region && CFG.regions.indexOf(region) !== -1) state.region = region;
      if (sp.get("national") === "0") state.includeNational = false;
      var sort = sp.get("sort");
      if (sort === "latest" || sort === "deadline") state.sort = sort;
      var q = sp.get("q");
      if (q) state.q = q;
      if (sp.get("saved") === "1") state.savedOnly = true;
      if (sp.get("view") === "table") state.view = "table";
    } catch (e) {}
  }

  function loadData(cb) {
    var embedded = window.MOA_ITEMS || null;
    var isHttp = location.protocol === "http:" || location.protocol === "https:";
    if (!isHttp && embedded) { cb(embedded); return; }
    if (!window.fetch) { cb(embedded); return; }
    fetch("data/items.json", { cache: "no-store" })
      .then(function (r) { if (!r.ok) throw new Error("HTTP " + r.status); return r.json(); })
      .then(function (data) { cb(data); })
      .catch(function () { cb(embedded); });
  }

  function boot(data) {
    if (!data || !Array.isArray(data.items)) { renderStaticFallback(); return; }
    loadSaved();
    ITEMS = data.items;
    META = { asOfDate: data.asOfDate || CFG.asOfDate || "" };
    loaded = true;

    var inp = $("#search-input"); if (inp && state.q) inp.value = state.q;
    var sel = $("#sort-select"); if (sel) sel.value = state.sort;
    var nat = $("#include-national"); if (nat) nat.checked = state.includeNational;
    $$("[data-view]").forEach(function (b) { b.setAttribute("aria-pressed", b.getAttribute("data-view") === state.view ? "true" : "false"); });

    bindEvents();
    render();
  }

  function start() {
    loadSaved();
    initTheme();
    initModal();
    initAds();
    readUrlState();
    loadData(boot);
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
