/* =====================================================================
   모아노트 (MoaNote) — hub.js
   전국 정리 페이지(허브) 공용 스크립트: 다크 모드 토글 · 제보·문의 모달 ·
   고정(sticky) 검색·지역·유형 필터 바. app.js 와 같은 "moa-theme" 저장값을 씁니다.
   필터는 점진적 향상: JS가 없으면 서버에 그려진 전체 목록과 <noscript> 지역 링크를 그대로 씁니다.
   외부 라이브러리 없음.
   ===================================================================== */
(function () {
  "use strict";

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

  /* ---------- 찜(저장) — app.js 와 같은 localStorage 키(moanote_saved_ids) ---------- */
  var SAVED_KEY = "moanote_saved_ids";
  var savedMap = null;
  function loadSaved() {
    var out = {};
    try {
      var arr = JSON.parse(localStorage.getItem(SAVED_KEY) || "[]");
      if (Array.isArray(arr)) arr.forEach(function (id) { if (typeof id === "string" && id) out[id] = true; });
    } catch (e) { out = {}; }
    return out;
  }
  function getSaved() {
    if (!savedMap) savedMap = loadSaved();
    return savedMap;
  }
  function persistSaved() {
    try { localStorage.setItem(SAVED_KEY, JSON.stringify(Object.keys(getSaved()))); } catch (e) {}
  }
  function initSave() {
    savedMap = loadSaved();
    function updateButtons() {
      $$(".save-btn").forEach(function (b) {
        var id = b.getAttribute("data-save-id");
        var on = !!savedMap[id];
        var title = b.getAttribute("data-save-title") || "";
        b.setAttribute("aria-pressed", on ? "true" : "false");
        b.setAttribute("title", on ? "찜 해제" : "찜하기");
        if (title) b.setAttribute("aria-label", (on ? "찜 해제: " : "찜하기: ") + title);
      });
    }
    document.addEventListener("click", function (ev) {
      var sb = ev.target.closest ? ev.target.closest(".save-btn") : null;
      if (!sb) return;
      ev.preventDefault();
      var id = sb.getAttribute("data-save-id");
      if (!id) return;
      if (savedMap[id]) delete savedMap[id]; else savedMap[id] = true;
      persistSaved();
      updateButtons();
      try { document.dispatchEvent(new CustomEvent("moa:saved-change")); } catch (e) {}
    });
    updateButtons();
  }

  /* ---------- theme (app.js 와 동일한 저장 키) ---------- */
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

  /* ---------- 제보·문의 모달 ---------- */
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
      var old = copyBtn.textContent;
      var done = function () {
        copyBtn.textContent = "복사됐어요 ✓";
        setTimeout(function () { copyBtn.textContent = old; }, 1600);
      };
      if (navigator.clipboard && navigator.clipboard.writeText) {
        navigator.clipboard.writeText(email).then(done).catch(function () {});
      }
    });
  }

  /* ---------- 고정(sticky) 위치 계산: 머리글 높이 → --sticky-top ---------- */
  function initStickyMetrics() {
    var header = $(".site-header");
    function update() {
      var hh = header ? header.offsetHeight : 56;
      document.documentElement.style.setProperty("--sticky-top", hh + "px");
    }
    update();
    window.addEventListener("resize", update);
    if (window.ResizeObserver && header) {
      try { new ResizeObserver(update).observe(header); } catch (e) {}
    }
  }

  /* ---------- 허브 검색·지역·유형 필터 (아이랑 나들이 · 지원금) ---------- */
  function initHubTools() {
    var tools = $("[data-hub-tools]");
    if (!tools) return;
    var unit = tools.getAttribute("data-unit") || "건";
    var input = $("[data-hub-search]", tools);
    var clearBtn = $("[data-hub-clear]", tools);
    var countEl = $("[data-hub-count]", tools);
    var toggle = $("[data-hub-toggle]", tools);
    var badge = $("[data-hub-badge]", tools);
    var activeEl = $("[data-hub-active]", tools);
    var emptyBox = $("#hub-empty");
    var regionBtns = $$("[data-region-filter]", tools);
    var typeBtns = $$("[data-type-filter]", tools);
    var savedBtn = $("[data-hub-saved]", tools);
    var savedCountEl = $("[data-hub-saved-count]", tools);
    var sections = $$(".hub-region[data-region]");
    var festival = $("#winter-festivals");
    var festCount = $("[data-fest-count]");
    var state = { region: "all", type: "all", q: "", savedOnly: false };
    var header = $(".site-header");

    function normText(s) { return String(s || "").toLowerCase().replace(/\s+/g, " "); }

    var cards = $$(".hub-card").map(function (c) {
      var sec = c.closest ? c.closest(".hub-region[data-region]") : null;
      return {
        el: c,
        region: sec ? sec.getAttribute("data-region") : (c.getAttribute("data-region") || ""),
        kind: c.getAttribute("data-kind") || "",
        text: normText(c.textContent)
      };
    });

    var secInfo = sections.map(function (sec) {
      var span = $(".hub-region-head .hub-count", sec);
      return { el: sec, region: sec.getAttribute("data-region"), span: span, orig: span ? span.innerHTML : "" };
    });

    var festRows = [];
    var festCap = festival ? $("caption", festival) : null;
    var festCapOrig = festCap ? festCap.innerHTML : "";
    var festCapAsOf = "";
    if (festCap) {
      var cm = festCap.textContent.match(/\(([\d-]{10}) 기준/);
      festCapAsOf = cm ? cm[1] : "";
    }
    if (festival) {
      festRows = $$("tbody tr", festival).map(function (tr) {
        var rc = $('td[data-label="지역"]', tr);
        return { el: tr, region: rc ? rc.textContent.trim() : "", text: normText(tr.textContent) };
      });
    }
    var festOrig = festCount ? festCount.innerHTML : "";
    var festTail = "";
    if (festCount) {
      var bits = festCount.textContent.split("·");
      festTail = bits.length > 1 ? " · " + bits.slice(1).join("·").trim() : "";
    }

    function labelOf(btns, attr, val) {
      for (var i = 0; i < btns.length; i++) {
        if (btns[i].getAttribute(attr) === val) {
          var clone = btns[i].cloneNode(true);
          $$("small, .n", clone).forEach(function (n) { n.remove(); });
          return clone.textContent.trim();
        }
      }
      return val;
    }

    function refreshVars() {
      var hh = header ? header.offsetHeight : 56;
      document.documentElement.style.setProperty("--sticky-top", hh + "px");
      document.documentElement.style.setProperty("--hub-tools-h", tools.offsetHeight + "px");
    }

    function apply() {
      var q = state.q.trim().toLowerCase();
      var toks = q ? q.split(/\s+/).filter(Boolean) : [];
      var isActive = state.region !== "all" || state.type !== "all" || state.savedOnly || toks.length > 0;
      var savedNow = getSaved();

      function hit(text) {
        for (var i = 0; i < toks.length; i++) if (text.indexOf(toks[i]) === -1) return false;
        return true;
      }

      regionBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-region-filter") === state.region ? "true" : "false");
      });
      typeBtns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-type-filter") === state.type ? "true" : "false");
      });
      if (savedBtn) savedBtn.setAttribute("aria-pressed", state.savedOnly ? "true" : "false");

      var visible = 0;
      var perSection = {};
      var savedOnPage = 0;
      cards.forEach(function (c) {
        if (savedNow[c.el.getAttribute("data-save-id")]) savedOnPage += 1;
        var ok = (state.region === "all" || c.region === state.region) &&
          (state.type === "all" || c.kind === state.type) &&
          (!state.savedOnly || !!savedNow[c.el.getAttribute("data-save-id")]) &&
          hit(c.text);
        c.el.hidden = !ok;
        if (ok) {
          visible += 1;
          perSection[c.region] = (perSection[c.region] || 0) + 1;
        }
      });
      if (savedCountEl) savedCountEl.textContent = String(savedOnPage);
      secInfo.forEach(function (s) {
        var n = perSection[s.region] || 0;
        s.el.hidden = n === 0;
        if (s.span) {
          if (!isActive) s.span.innerHTML = s.orig;
          else if (n > 0) s.span.innerHTML = "<b>" + n + "</b>" + unit + " 표시";
        }
      });

      if (festival) {
        var allowFest = !state.savedOnly && (state.type === "all" || state.type === "fest");
        var festShown = 0;
        festRows.forEach(function (r) {
          var ok = allowFest && (state.region === "all" || r.region === state.region) && hit(r.text);
          r.el.hidden = !ok;
          if (ok) festShown += 1;
        });
        festival.hidden = !allowFest || festShown === 0;
        if (festCap) {
          if (!isActive) festCap.innerHTML = festCapOrig;
          else if (allowFest) festCap.textContent = "조건에 맞는 겨울 축제·행사 " + festShown + "곳" + (festCapAsOf ? " (" + festCapAsOf + " 기준 · 한국관광공사 공식 정보)" : "");
        }
        if (festCount) {
          if (!isActive) festCount.innerHTML = festOrig;
          else festCount.innerHTML = "조건에 맞는 <b>" + festShown + "</b>곳" + festTail;
        }
      }

      if (countEl) countEl.textContent = String(visible);
      if (emptyBox) emptyBox.hidden = visible !== 0;

      /* 활성 조건 요약 */
      if (activeEl) {
        if (!isActive) {
          activeEl.hidden = true;
          activeEl.innerHTML = "";
        } else {
          var pills = [];
          if (state.savedOnly) pills.push('<span class="pill">♡ 찜한 것만</span>');
          if (state.region !== "all") pills.push('<span class="pill">지역 · ' + labelOf(regionBtns, "data-region-filter", state.region) + "</span>");
          if (state.type !== "all") pills.push('<span class="pill">유형 · ' + labelOf(typeBtns, "data-type-filter", state.type) + "</span>");
          if (toks.length) pills.push('<span class="pill">검색 · "' + state.q.trim().replace(/</g, "&lt;") + '"</span>');
          activeEl.innerHTML = '<span class="filter-label">표시 조건</span>' + pills.join("") +
            '<button type="button" class="link-btn" data-hub-reset>조건 초기화</button>';
          activeEl.hidden = false;
        }
      }

      if (badge) {
        var nActive = (state.region !== "all" ? 1 : 0) + (state.type !== "all" ? 1 : 0) + (state.savedOnly ? 1 : 0) + (toks.length ? 1 : 0);
        badge.hidden = nActive === 0;
        badge.textContent = String(nActive);
      }
      if (clearBtn) clearBtn.hidden = !(input && input.value);
      refreshVars();
    }

    function reset() {
      state.region = "all";
      state.type = "all";
      state.q = "";
      state.savedOnly = false;
      if (input) input.value = "";
      apply();
    }

    if (savedBtn) savedBtn.addEventListener("click", function () {
      state.savedOnly = !state.savedOnly;
      apply();
    });
    document.addEventListener("moa:saved-change", function () {
      if (state.savedOnly || savedCountEl) apply();
    });

    regionBtns.forEach(function (b) {
      b.addEventListener("click", function () {
        state.region = b.getAttribute("data-region-filter") || "all";
        apply();
      });
    });
    typeBtns.forEach(function (b) {
      b.addEventListener("click", function () {
        state.type = b.getAttribute("data-type-filter") || "all";
        apply();
      });
    });

    if (input) {
      var timer = null;
      input.addEventListener("input", function () {
        clearTimeout(timer);
        timer = setTimeout(function () { state.q = input.value || ""; apply(); }, 120);
      });
      input.addEventListener("keydown", function (ev) {
        if (ev.key === "Escape" && input.value) {
          input.value = "";
          state.q = "";
          apply();
        }
      });
    }
    if (clearBtn) clearBtn.addEventListener("click", function () {
      if (input) { input.value = ""; input.focus(); }
      state.q = "";
      apply();
    });

    tools.addEventListener("click", function (ev) {
      var rb = ev.target.closest ? ev.target.closest("[data-hub-reset]") : null;
      if (rb) reset();
    });
    if (emptyBox) emptyBox.addEventListener("click", function (ev) {
      if (ev.target.closest && ev.target.closest("[data-hub-reset]")) reset();
    });

    if (toggle) {
      toggle.addEventListener("click", function () {
        var open = !tools.classList.contains("is-open");
        tools.classList.toggle("is-open", open);
        toggle.setAttribute("aria-expanded", open ? "true" : "false");
        toggle.setAttribute("aria-label", open ? "지역·유형 필터 닫기" : "지역·유형 필터 열기");
        refreshVars();
      });
    }

    /* 스크롤 시 sticky 그림자 */
    var ticking = false;
    function onScroll() {
      if (ticking) return;
      ticking = true;
      window.requestAnimationFrame(function () {
        ticking = false;
        var hh = header ? header.offsetHeight : 56;
        var top = tools.getBoundingClientRect().top;
        tools.classList.toggle("is-stuck", top <= hh + 1);
      });
    }
    window.addEventListener("scroll", onScroll, { passive: true });
    window.addEventListener("resize", refreshVars);

    apply();
    onScroll();
  }

  function start() {
    initTheme();
    initModal();
    initSave();
    initStickyMetrics();
    initHubTools();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
