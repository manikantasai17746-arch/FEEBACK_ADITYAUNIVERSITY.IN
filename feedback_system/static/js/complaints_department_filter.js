/* Suggestions to Management: tick one or more departments.
   The checkboxes are real form fields (name="department"), so the Filter button submits
   ?department=1&department=3 even without this script; this only adds the summary label,
   "Select all" and search. */
(function () {
  'use strict';
  var root = document.getElementById('complaint-department-ms');
  if (!root) return;
  var label = root.querySelector('.ms-label');
  var allCb = root.querySelector('.ms-all-cb');
  var search = root.querySelector('.ms-search');
  var boxes = [].slice.call(root.querySelectorAll('.ms-cb'));
  var allLabel = root.getAttribute('data-all-label') || 'All';
  var noun = root.getAttribute('data-noun') || 'items';
  root.setAttribute('data-multiselect-root', '');   // closes on outside click / Escape (multiselect.js)

  function visible() {
    return boxes.filter(function (c) { return c.closest('.ms-row').style.display !== 'none'; });
  }
  function refresh() {
    var on = boxes.filter(function (c) { return c.checked; });
    if (!on.length) label.textContent = allLabel;
    else if (on.length === 1) label.textContent = on[0].getAttribute('data-label');
    else label.textContent = on.length + ' ' + noun + ' selected';
    var vis = visible();
    allCb.checked = vis.length > 0 && vis.every(function (c) { return c.checked; });
  }
  boxes.forEach(function (c) { c.addEventListener('change', refresh); });
  allCb.addEventListener('change', function () {
    visible().forEach(function (c) { c.checked = allCb.checked; });
    refresh();
  });
  search.addEventListener('input', function () {
    var q = search.value.trim().toLowerCase();
    boxes.forEach(function (c) {
      var row = c.closest('.ms-row');
      row.style.display = !q || (row.getAttribute('data-text') || '').indexOf(q) !== -1 ? '' : 'none';
    });
    refresh();
  });
  search.addEventListener('keydown', function (e) { if (e.key === 'Enter') e.preventDefault(); });
  refresh();
})();
