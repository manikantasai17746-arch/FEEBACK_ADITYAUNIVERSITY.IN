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
  var pdfButton = dialog.querySelector('[data-sx-pdf]');
  var preview = dialog.querySelector('[data-sx-preview]');
  var note = dialog.querySelector('[data-sx-note]');
  var timer, latest = 0;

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
    pdfButton.disabled = n === 0;
    number();
    if (dialog.open) loadPreview();
  }
  // Position of each ticked column in the file.
  function number() {
    var order = selection.read(boxes).filter(function (key) {
      return active().some(function (box) { return box.value === key; });
    });
    boxes.forEach(function (box) {
      var label = box.closest('label');
      var tag = label.querySelector('.sx-order');
      if (!tag) {
        tag = label.appendChild(document.createElement('span'));
        tag.className = 'sx-order';
      }
      var at = order.indexOf(box.value);
      tag.textContent = at === -1 || box.disabled ? '' : '#' + (at + 1);
    });
  }
  function message(text, busy) {
    var p = document.createElement('p');
    if (busy) p.appendChild(document.createElement('span')).className = 'sx-spin';
    p.appendChild(document.createTextNode(text));
    preview.replaceChildren(p);
    note.textContent = '';
  }
  function draw(data) {
    if (!data.rows.length) return message('No feedback data for this choice.');
    var table = document.createElement('table');
    [data.headings].concat(data.rows).forEach(function (cells, i) {
      var tr = table.insertRow();
      cells.forEach(function (value) {
        tr.appendChild(document.createElement(i ? 'td' : 'th')).textContent = value;
      });
    });
    preview.replaceChildren(table);
    note.textContent = 'Preview: ' + data.department + ', first ' + data.rows.length +
      ' of ' + data.total + ' rows';
  }
  // Waits for the ticking to pause; an older, slower answer is ignored.
  function loadPreview() {
    var ticket = ++latest;
    clearTimeout(timer);
    var query = new URLSearchParams(new FormData(form));    // 'formdata' keeps the tick order
    if (!query.has('cols')) return message('Tick a column to see the preview.');
    message('Loading preview…', true);
    timer = setTimeout(function () {
      fetch(preview.getAttribute('data-url') + '?' + query, { credentials: 'same-origin' })
        .then(function (res) { if (!res.ok) throw new Error(res.status); return res.json(); })
        .then(function (data) { if (ticket === latest) draw(data); })
        .catch(function () {
          if (ticket === latest) message('Preview could not load. You can still download.');
        });
    }, 350);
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
      loadPreview();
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
