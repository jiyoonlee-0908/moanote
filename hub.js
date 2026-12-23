/* =====================================================================
   모아노트 (MoaNote) — hub.js
   전국 정리 페이지(허브) 공용 스크립트: 다크 모드 토글 · 제보·문의 모달 ·
   아이랑 나들이 유형 필터. app.js 와 같은 "moa-theme" 저장값을 씁니다.
   외부 라이브러리 없음.
   ===================================================================== */
(function () {
  "use strict";

  function $(sel, root) { return (root || document).querySelector(sel); }
  function $$(sel, root) { return Array.prototype.slice.call((root || document).querySelectorAll(sel)); }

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

  /* ---------- 아이랑 나들이 유형 필터 (점진적 향상: JS가 없으면 전체 목록 그대로) ---------- */
  function initKidsFilter() {
    var bar = $("#kids-filter");
    if (!bar) return;
    var btns = $$("[data-kids-filter]", bar);
    var sections = $$(".hub-region[data-region]");
    var festival = $("#winter-festivals");
    var regionsHead = $("#regions");
    function apply(kind) {
      btns.forEach(function (b) {
        b.setAttribute("aria-pressed", b.getAttribute("data-kids-filter") === kind ? "true" : "false");
      });
      sections.forEach(function (sec) {
        var cards = $$(".hub-card[data-kind]", sec);
        var shown = 0;
        cards.forEach(function (c) {
          var match = kind === "all" || c.getAttribute("data-kind") === kind;
          c.hidden = !match;
          if (match) shown += 1;
        });
        sec.hidden = shown === 0;
      });
      if (festival) festival.hidden = !(kind === "all" || kind === "fest");
      if (regionsHead) regionsHead.hidden = false;
    }
    btns.forEach(function (b) {
      b.addEventListener("click", function () { apply(b.getAttribute("data-kids-filter") || "all"); });
    });
    apply("all");
  }

  function start() {
    initTheme();
    initModal();
    initKidsFilter();
  }

  if (document.readyState === "loading") document.addEventListener("DOMContentLoaded", start);
  else start();
})();
