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
// Stop non-hero videos from autoplaying on small phone screens.
// The hero video is hidden by CSS on <576px; feature-section videos are set to
// preload="none" with no autoplay attribute, so they're poster-only by default.
// This block handles any that do have autoplay and shouldn't on mobile.
// ---------------------------------------------------------------------------
(function () {
  var isMobile = window.matchMedia("(max-width: 575.98px)").matches;
  if (!isMobile) return;
  document.querySelectorAll("video:not([data-bg])").forEach(function (video) {
    video.removeAttribute("autoplay");
    video.pause();
  });
}());

// ---------------------------------------------------------------------------
// Lazy-load the Google Maps embed only when it scrolls into view.
// The <iframe> in visit.html uses data-lazy-src instead of src so the browser
// never touches Google until the user scrolls down to it.
// ---------------------------------------------------------------------------
(function () {
  var iframes = document.querySelectorAll("iframe[data-lazy-src]");
  if (!iframes.length) return;

  if (!("IntersectionObserver" in window)) {
    // Fallback for very old browsers: load immediately.
    iframes.forEach(function (el) {
      el.src = el.dataset.lazySrc;
    });
    return;
  }

  var observer = new IntersectionObserver(
    function (entries) {
      entries.forEach(function (entry) {
        if (!entry.isIntersecting) return;
        var el = entry.target;
        el.src = el.dataset.lazySrc;
        el.removeAttribute("data-lazy-src");
        observer.unobserve(el);
      });
    },
    { rootMargin: "200px" }   // start loading 200px before it enters the viewport
  );

  iframes.forEach(function (el) { observer.observe(el); });
}());

// ---------------------------------------------------------------------------
// Notification toast — show once per notification ID, auto-dismiss after delay.
// ---------------------------------------------------------------------------
(function () {
  var el = document.getElementById("lh-toast");
  if (!el) return;
  var toastId = el.dataset.toastId;
  var seenKey = "lh_toast_seen_" + toastId;
  if (toastId && localStorage.getItem(seenKey)) return;
  var toast = new bootstrap.Toast(el);
  toast.show();
  if (toastId) localStorage.setItem(seenKey, "1");
}());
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

// ---------------------------------------------------------------------------
// Price Grid  — /staff/services/
// ---------------------------------------------------------------------------
(function () {
  var table = document.getElementById("pg-table");
  if (!table) return;

  var pendingBar   = document.getElementById("pg-pending-bar");
  var pendingCount = document.getElementById("pg-pending-count");
  var pendingLabel = document.getElementById("pg-pending-label");
  var reviewBtn    = document.getElementById("pg-review-btn");
  var discardBtn   = document.getElementById("pg-discard-btn");
  var changesInput = document.getElementById("pg-changes-input");
  var reviewForm   = document.getElementById("pg-review-form");

  // ---- Validation helpers ------------------------------------------------
  function parsePrice(val) {
    var v = val.trim();
    if (!v) return null;              // empty = ok (no change to this cell)
    var n = parseFloat(v);
    if (isNaN(n) || n < 0) return NaN;
    if (n > 999999) return NaN;
    return n;
  }

  // ---- Change detection --------------------------------------------------
  function cellChanged(cell) {
    var original = cell.dataset.original || "";
    var current  = cell.value.trim();
    if (current === "" && original === "") return false;
    if (current === original) return false;
    return true;
  }

  function recount() {
    var cells = table.querySelectorAll(".pg-cell");
    var n = 0;
    cells.forEach(function (c) {
      if (c.dataset.changed === "1") n++;
    });
    if (!pendingBar) return;
    pendingBar.hidden = (n === 0);
    if (pendingCount) pendingCount.textContent = n;
    if (pendingLabel) pendingLabel.textContent = n === 1 ? "change pending" : "changes pending";
  }

  function updateCell(cell) {
    var val = cell.value.trim();
    var original = cell.dataset.original || "";

    // Clear flags first
    delete cell.dataset.changed;
    delete cell.dataset.invalid;

    if (val === "" && original === "") {
      // No entry, no change
      return;
    }
    if (val === original) {
      // Back to original
      return;
    }
    if (val === "") {
      // Erased existing price: not a valid submission (can't delete prices via grid)
      // Just treat as unchanged
      return;
    }
    var parsed = parsePrice(val);
    if (isNaN(parsed) || parsed === null) {
      cell.dataset.invalid = "1";
    } else {
      cell.dataset.changed = "1";
    }
  }

  table.addEventListener("input", function (e) {
    var cell = e.target.closest(".pg-cell");
    if (!cell) return;
    updateCell(cell);
    recount();
    updateMissingCount();
  });

  // ---- Keyboard navigation -----------------------------------------------
  function getCells() {
    return Array.from(table.querySelectorAll(".pg-cell"));
  }

  function cellIndex(cell, cells) {
    return cells.indexOf(cell);
  }

  table.addEventListener("keydown", function (e) {
    var cell = e.target.closest(".pg-cell");
    if (!cell) return;
    var cells = getCells();
    var rows  = Array.from(table.querySelectorAll("tbody tr"));
    var allCols = Array.from(table.querySelectorAll("thead th")).length - 1; // number of service cols

    // Find row and col of current cell
    var td = cell.closest("td");
    var tr = td.parentElement;
    var rowIdx = rows.indexOf(tr);
    // col index among tds (0 = first sticky td)
    var tds = Array.from(tr.children);
    var colIdx = tds.indexOf(td);

    function move(dRow, dCol) {
      var newRow = rowIdx + dRow;
      var newCol = colIdx + dCol;
      if (newRow < 0 || newRow >= rows.length) return false;
      var newTds = Array.from(rows[newRow].children);
      if (newCol < 1 || newCol >= newTds.length) return false;
      var target = newTds[newCol].querySelector(".pg-cell");
      if (!target) return false;
      target.focus();
      return true;
    }

    if (e.key === "ArrowUp")    { e.preventDefault(); move(-1, 0); }
    if (e.key === "ArrowDown")  { e.preventDefault(); move(1, 0); }
    if (e.key === "ArrowLeft")  { e.preventDefault(); move(0, -1); }
    if (e.key === "ArrowRight") { e.preventDefault(); move(0, 1); }
    if (e.key === "Enter")      { e.preventDefault(); move(1, 0); }
  });

  // ---- Missing-price count -----------------------------------------------
  function updateMissingCount() {
    var missingNum = document.getElementById("pg-missing-num");
    if (!missingNum) return;
    var rows = table.querySelectorAll("tbody tr.pg-has-missing");
    // Count empty cells (original === "" and current value === "")
    var missing = 0;
    table.querySelectorAll(".pg-cell").forEach(function (c) {
      if ((c.dataset.original || "") === "" && c.value.trim() === "") missing++;
    });
    // Also count empty pg-empty spans (staff view, no inputs)
    table.querySelectorAll(".pg-empty").forEach(function () { missing++; });
    missingNum.textContent = missing > 0
      ? missing + " combination" + (missing === 1 ? " has" : "s have") + " no price"
      : "All combinations have a price";
  }
  updateMissingCount();

  // ---- Missing-price filter ----------------------------------------------
  var missingToggle = document.getElementById("pg-missing-toggle");
  if (missingToggle) {
    missingToggle.addEventListener("click", function () {
      table.classList.toggle("pg-show-missing");
      var active = table.classList.contains("pg-show-missing");
      missingToggle.textContent = active ? "Show all" : "Show only missing";
    });
  }

  // ---- Phone service selector --------------------------------------------
  var svcPick = document.getElementById("pg-svc-pick");
  if (svcPick) {
    function activateCol(svcId) {
      table.querySelectorAll(".pg-col-svc").forEach(function (el) {
        var active = String(el.dataset.colSvc) === String(svcId);
        el.classList.toggle("pg-col-active", active);
      });
    }
    svcPick.addEventListener("change", function () {
      activateCol(svcPick.value);
    });
    activateCol(svcPick.value);
  }

  // ---- Bulk: fill service column -----------------------------------------
  var fillBtn = document.getElementById("pg-fill-svc-btn");
  if (fillBtn) {
    fillBtn.addEventListener("click", function () {
      var svcId     = document.getElementById("pg-fill-svc-sel").value;
      var priceVal  = document.getElementById("pg-fill-svc-price").value.trim();
      var overwrite = document.getElementById("pg-fill-overwrite").checked;
      if (!priceVal || isNaN(parseFloat(priceVal))) return;
      table.querySelectorAll(".pg-cell[data-svc='" + svcId + "']").forEach(function (cell) {
        if (!overwrite && (cell.dataset.original || "") !== "") return;
        cell.value = priceVal;
        updateCell(cell);
      });
      recount();
      updateMissingCount();
    });
  }

  // ---- Bulk: copy service ------------------------------------------------
  var copyBtn = document.getElementById("pg-copy-btn");
  if (copyBtn) {
    copyBtn.addEventListener("click", function () {
      var srcId     = document.getElementById("pg-copy-src").value;
      var dstId     = document.getElementById("pg-copy-dst").value;
      var overwrite = document.getElementById("pg-copy-overwrite").checked;
      if (srcId === dstId) return;
      table.querySelectorAll("tbody tr").forEach(function (row) {
        var src = row.querySelector(".pg-cell[data-svc='" + srcId + "']");
        var dst = row.querySelector(".pg-cell[data-svc='" + dstId + "']");
        if (!src || !dst) return;
        var srcVal = src.value.trim();
        if (!srcVal) return;
        if (!overwrite && (dst.dataset.original || "") !== "") return;
        dst.value = srcVal;
        updateCell(dst);
      });
      recount();
      updateMissingCount();
    });
  }

  // ---- Bulk: adjust % ----------------------------------------------------
  var pctBtn = document.getElementById("pg-pct-btn");
  if (pctBtn) {
    pctBtn.addEventListener("click", function () {
      var pct = parseFloat(document.getElementById("pg-pct-input").value);
      if (isNaN(pct)) return;
      table.querySelectorAll("tbody tr").forEach(function (row) {
        var check = row.querySelector(".pg-row-check");
        if (!check || !check.checked) return;
        // All price cells in this row (skip first sticky td)
        row.querySelectorAll(".pg-cell").forEach(function (cell) {
          var base = cell.value.trim() || (cell.dataset.original || "");
          if (!base) return;
          var baseNum = parseFloat(base);
          if (isNaN(baseNum)) return;
          var newVal = Math.round(baseNum * (1 + pct / 100));
          if (newVal < 0) newVal = 0;
          cell.value = String(newVal);
          updateCell(cell);
        });
      });
      recount();
      updateMissingCount();
    });
  }

  // ---- Discard -----------------------------------------------------------
  if (discardBtn) {
    discardBtn.addEventListener("click", function () {
      table.querySelectorAll(".pg-cell").forEach(function (cell) {
        cell.value = cell.dataset.original || "";
        delete cell.dataset.changed;
        delete cell.dataset.invalid;
      });
      recount();
      updateMissingCount();
    });
  }

  // ---- Review and save ---------------------------------------------------
  if (reviewBtn && changesInput && reviewForm) {
    reviewBtn.addEventListener("click", function () {
      var changes = [];
      table.querySelectorAll(".pg-cell[data-changed='1']").forEach(function (cell) {
        if (cell.dataset.invalid) return;
        changes.push({
          item_type_id: parseInt(cell.dataset.it, 10),
          service_id:   parseInt(cell.dataset.svc, 10),
          new_price:    cell.value.trim()
        });
      });
      if (!changes.length) return;
      changesInput.value = JSON.stringify(changes);
      reviewForm.submit();
    });
  }

  // ---- History dialog ----------------------------------------------------
  var histDialog  = document.getElementById("pg-hist-dialog");
  var histContent = document.getElementById("pg-hist-content");
  var histClose   = document.getElementById("pg-hist-close");

  if (histDialog && histClose) {
    histClose.addEventListener("click", function () { histDialog.close(); });
    histDialog.addEventListener("click", function (e) {
      // Close if clicking the backdrop (the dialog element itself, not its content)
      if (e.target === histDialog) histDialog.close();
    });
  }

  if (histDialog && histContent) {
    table.addEventListener("click", function (e) {
      var btn = e.target.closest(".pg-hist-btn");
      if (!btn) return;
      var priceId = btn.dataset.priceId;
      if (!priceId) return;
      histContent.innerHTML = "<p>Loading…</p>";
      histDialog.showModal();
      fetch("/staff/services/prices/" + priceId + "/history/", {
        credentials: "same-origin",
        headers: { "X-Requested-With": "XMLHttpRequest" }
      })
        .then(function (res) {
          if (!res.ok) throw new Error("HTTP " + res.status);
          return res.text();
        })
        .then(function (html) { histContent.innerHTML = html; })
        .catch(function (err) { histContent.innerHTML = "<p class='text-danger'>Could not load history.</p>"; });
    });
  }

}());
