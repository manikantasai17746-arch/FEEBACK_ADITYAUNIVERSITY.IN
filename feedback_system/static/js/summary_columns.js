/* Excel summary: "Download" first opens a box listing the columns; the file then holds
   only the ticked ones. Without <dialog> support the form downloads every column.
   The Phase-I & II report has its own columns (Phase-I %, Phase-II %, Subject Overall)
   instead of Total Percentage: the boxes marked data-sx-only="both" / "single" are shown,
   and sent with the form, only for the matching report. */
(function () {
  var form = document.getElementById('sx-form');
  var dialog = document.getElementById('sx-columns');
  if (!form || !dialog || typeof dialog.showModal !== 'function') return;
  var report = document.getElementById('sx-report');
  var boxes = dialog.querySelectorAll('input[name="cols"]');
  var confirmButton = dialog.querySelector('[data-sx-confirm]');
  var selection = new window.ColumnSelection();
  var count = dialog.querySelector('[data-sx-count]');

  function isBoth() {
    return !!report && /\|both$/.test(report.value);
  }
  // Show only the boxes of the selected report; a hidden box is disabled so it is not sent.
  function applyReport() {
    var both = isBoth();
    boxes.forEach(function (box) {
      var label = box.closest('label');
      var only = label ? label.getAttribute('data-sx-only') : '';
      var show = !only || (only === 'both') === both;
      if (label) label.hidden = !show;
      box.disabled = !show;
    });
  }
  function active() {
    return Array.prototype.filter.call(boxes, function (box) { return !box.disabled; });
  }
  function refresh() {
    selection.read(boxes);
    var shown = active();
    var n = shown.filter(function (box) { return box.checked; }).length;
    count.textContent = n + ' of ' + shown.length + ' selected';
    confirmButton.disabled = n === 0;
  }
  function setAll(on) {
    active().forEach(function (box) { box.checked = on; });
    refresh();
  }

  form.addEventListener('submit', function (e) {
    if (!dialog.open) {              // first click: show the columns
      e.preventDefault();
      applyReport();
      refresh();
      dialog.showModal();
    } else {                         // confirmed: let the download start, then close
      setTimeout(function () { dialog.close(); }, 0);
    }
  });
  form.addEventListener('formdata', function (e) {
    var enabled = active().map(function (box) { return box.value; });
    e.formData.delete('cols');
    selection.read(boxes).forEach(function (key) {
      if (enabled.indexOf(key) !== -1) e.formData.append('cols', key);
    });
  });
  dialog.addEventListener('change', refresh);
  dialog.querySelector('[data-sx-all]').addEventListener('click', function () { setAll(true); });
  dialog.querySelector('[data-sx-none]').addEventListener('click', function () { setAll(false); });
  dialog.querySelector('[data-sx-cancel]').addEventListener('click', function () { dialog.close(); });
  applyReport();
})();
