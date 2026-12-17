// Small page helpers. Kept in a file (not inline) so the Content Security Policy can block inline scripts.
document.addEventListener("click", function (event) {
  if (event.target.closest("[data-print]")) {
    window.print();
  }
});

// Confirmation for destructive forms. Templates put the question in
// data-confirm="..." instead of an inline onsubmit attribute.
document.addEventListener("submit", function (event) {
  var form = event.target.closest("form[data-confirm]");
  if (form && !window.confirm(form.dataset.confirm)) {
    event.preventDefault();
  }
});

// Respect the visitor's motion preference wherever we animate scrolling.
var reduceMotion = window.matchMedia("(prefers-reduced-motion: reduce)").matches;

// Background hero videos are decorative texture only. Visitors who ask for
// reduced motion get the still poster instead of movement.
document.querySelectorAll("video[data-bg]").forEach(function (video) {
  if (reduceMotion) {
    video.removeAttribute("autoplay");
    video.pause();
    video.style.opacity = "0";
  }
});

// ---------------------------------------------------------------------------
// Services & Pricing tab switcher
// Progressive enhancement: tabs are real <a href> links that work without JS.
// When JS is available, clicking a tab fetches only the content panel (XHR),
// swaps it in, and updates the URL and browser title without a full page load.
// ---------------------------------------------------------------------------
(function () {
  var panel = document.getElementById("tab-panel");
  var tabsEl = document.getElementById("service-tabs");
  if (!panel || !tabsEl) return;   // not on the services page

  function setActiveTab(slug) {
    tabsEl.querySelectorAll(".sv-tab").forEach(function (tab) {
      var active = tab.dataset.slug === slug;
      tab.classList.toggle("sv-tab--active", active);
      tab.setAttribute("aria-selected", active ? "true" : "false");
      if (active) {
        tab.scrollIntoView({ block: "nearest", inline: "center", behavior: reduceMotion ? "auto" : "smooth" });
      }
    });
  }

  function updateMeta() {
    var inner = panel.querySelector(".sv-panel-inner");
    if (!inner) return;
    var title = inner.dataset.pageTitle;
    var desc  = inner.dataset.metaDescription;
    if (title) document.title = title;
    var metaEl = document.querySelector("meta[name='description']");
    if (metaEl && desc) metaEl.setAttribute("content", desc);
  }

  function loadTab(url, slug, pushState) {
    fetch(url, {
      headers: { "X-Requested-With": "XMLHttpRequest" },
      credentials: "same-origin",
    })
      .then(function (res) {
        if (!res.ok) throw new Error("HTTP " + res.status);
        return res.text();
      })
      .then(function (html) {
        panel.innerHTML = html;
        setActiveTab(slug);
        updateMeta();
        if (pushState) {
          history.pushState({ slug: slug }, "", url);
        }
      })
      .catch(function () {
        window.location.href = url;
      });
  }

  tabsEl.addEventListener("click", function (event) {
    var tab = event.target.closest(".sv-tab");
    if (!tab) return;
    if (tab.classList.contains("sv-tab--active")) {
      event.preventDefault();
      return;
    }
    event.preventDefault();
    loadTab(tab.href, tab.dataset.slug, true);
  });

  window.addEventListener("popstate", function (event) {
    var slug = event.state && event.state.slug;
    if (!slug) return;
    var tab = tabsEl.querySelector("[data-slug='" + slug + "']");
    if (tab) loadTab(tab.href, slug, false);
  });

  var activeTab = tabsEl.querySelector(".sv-tab--active");
  if (activeTab) {
    history.replaceState({ slug: activeTab.dataset.slug }, "", window.location.href);
  }}());
