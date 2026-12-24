// Place-order page: service filter, add/remove item rows, delivery address toggle.
// Data is passed via data-available on #place-order-data (never inline).
(function () {
  var dataEl = document.getElementById("place-order-data");
  if (!dataEl) return;

  var available = JSON.parse(dataEl.dataset.available || "{}");

  function filterServices(row) {
    var itPk = row.querySelector(".item-type-select").value;
    var svcSel = row.querySelector(".service-select");
    var current = svcSel.value;
    var allowed = itPk ? (available[itPk] || []).map(String) : null;
    Array.from(svcSel.options).forEach(function (o) {
      if (!o.value) return;
      o.hidden = allowed !== null && allowed.indexOf(o.value) === -1;
    });
    // Keep selection only if still valid.
    if (current && allowed !== null && allowed.indexOf(current) === -1) {
      svcSel.value = "";
    }
  }

  function attachRowHandlers(row) {
    row.querySelector(".item-type-select").addEventListener("change", function () {
      filterServices(row);
    });
    var removeBtn = row.querySelector(".remove-row");
    if (removeBtn) {
      removeBtn.addEventListener("click", function () {
        row.remove();
        updateRemoveButtons();
        renumberRows();
      });
    }
    filterServices(row);
  }

  function updateRemoveButtons() {
    var rows = document.querySelectorAll(".item-row");
    rows.forEach(function (r) {
      var btn = r.querySelector(".remove-row");
      if (rows.length === 1) {
        if (btn) btn.style.display = "none";
      } else {
        if (!btn) {
          btn = document.createElement("button");
          btn.type = "button";
          btn.className = "btn btn-sm btn-outline-danger remove-row position-absolute top-0 end-0 m-2";
          btn.textContent = "Remove";
          btn.addEventListener("click", function () {
            r.remove();
            updateRemoveButtons();
            renumberRows();
          });
          r.appendChild(btn);
        } else {
          btn.style.display = "";
        }
      }
    });
  }

  function renumberRows() {
    document.querySelectorAll(".item-row").forEach(function (row, i) {
      row.querySelectorAll("[name]").forEach(function (el) {
        el.name = el.name.replace(/items-\d+-/, "items-" + i + "-");
        el.id   = el.id.replace(/items-\d+-/, "items-" + i + "-");
      });
    });
    document.getElementById("id_items-TOTAL_FORMS").value =
      document.querySelectorAll(".item-row").length;
  }

  // Wire up existing rows.
  document.querySelectorAll(".item-row").forEach(attachRowHandlers);
  updateRemoveButtons();

  // "Add another item" clones the first row.
  var addBtn = document.getElementById("add-item-row");
  if (addBtn) {
    addBtn.addEventListener("click", function () {
      var rows = document.querySelectorAll(".item-row");
      var last = rows[rows.length - 1];
      var clone = last.cloneNode(true);
      clone.querySelectorAll("input[type=text], input[type=number], textarea").forEach(function (el) {
        el.value = el.type === "number" ? "1" : "";
      });
      clone.querySelectorAll("select").forEach(function (el) { el.value = ""; });
      clone.querySelectorAll(".alert").forEach(function (el) { el.remove(); });
      clone.querySelectorAll(".is-invalid").forEach(function (el) { el.classList.remove("is-invalid"); });
      document.getElementById("item-rows").appendChild(clone);
      renumberRows();
      attachRowHandlers(clone);
      updateRemoveButtons();
      clone.querySelector(".item-type-select").focus();
    });
  }

  // Show / hide address field based on delivery type.
  function toggleAddress() {
    var pickup = document.querySelector("input[name='delivery_type'][value='pickup']");
    var section = document.getElementById("address-section");
    if (!pickup || !section) return;
    section.style.display = pickup.checked ? "" : "none";
  }
  document.querySelectorAll("input[name='delivery_type']").forEach(function (r) {
    r.addEventListener("change", toggleAddress);
  });
  toggleAddress();

  // If there was a POST error and pickup was selected, keep address visible.
  if (document.querySelector("input[name='delivery_type'][value='pickup']") &&
      document.querySelector("input[name='delivery_type'][value='pickup']").checked) {
    var addrSection = document.getElementById("address-section");
    if (addrSection) addrSection.style.display = "";
  }
}());
