/* Old teacher data page: tick rows, then confirm by typing DELETE. CSP-safe (no inline code). */
(function () {
  'use strict';
  var form = document.getElementById('os-delete-form');
  if (!form) { return; }
  var rows = [].slice.call(form.querySelectorAll('.os-row'));
  var all = document.getElementById('os-all');
  var count = document.getElementById('os-count');
  var open = document.getElementById('os-open');
  var modal = document.getElementById('os-modal');
  var text = document.getElementById('os-text');
  var typed = document.getElementById('os-confirm');
  var go = document.getElementById('os-go');
  var ids = document.getElementById('os-ids');

  function picked() { return rows.filter(function (r) { return r.checked; }); }

  function refresh() {
    var n = picked().length;
    rows.forEach(function (r) { r.closest('tr').classList.toggle('is-selected', r.checked); });
    all.checked = n > 0 && n === rows.length;
    all.indeterminate = n > 0 && n < rows.length;
    count.textContent = n ? n + ' row' + (n > 1 ? 's' : '') + ' selected'
                          : 'Tick the rows you want to remove';
    open.disabled = n === 0;
  }

  function closeModal() { modal.hidden = true; typed.value = ''; go.disabled = true; open.focus(); }

  all.addEventListener('change', function () {
    rows.forEach(function (r) { r.checked = all.checked; });
    refresh();
  });
  rows.forEach(function (r) { r.addEventListener('change', refresh); });
  document.getElementById('os-clear').addEventListener('click', function () {
    rows.forEach(function (r) { r.checked = false; });
    refresh();
  });
  open.addEventListener('click', function () {
    var n = picked().length;
    if (!n) { return; }
    text.textContent = 'You are about to remove ' + n + ' imported row' + (n > 1 ? 's' : '') + '.';
    modal.hidden = false;
    typed.focus();
  });
  typed.addEventListener('input', function () { go.disabled = typed.value.trim() !== 'DELETE'; });
  document.getElementById('os-cancel').addEventListener('click', closeModal);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !modal.hidden) { closeModal(); }
  });
  form.addEventListener('submit', function (e) {
    if (typed.value.trim() !== 'DELETE' || !picked().length) { e.preventDefault(); return; }
    ids.value = picked().map(function (r) { return r.value; }).join(',');
  });
  refresh();   // the browser may restore ticked boxes when you come back to the page
})();
