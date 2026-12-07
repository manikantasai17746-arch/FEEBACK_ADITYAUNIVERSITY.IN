(function () {
  var link = document.getElementById('complaint-excel-link');
  var dialog = document.getElementById('complaint-excel-dialog');
  if (!link || !dialog || !dialog.showModal || !window.ColumnSelection) return;

  var boxes = Array.from(dialog.querySelectorAll('input[type=checkbox]'));
  var selection = new window.ColumnSelection();
  var preview = document.getElementById('complaint-preview');
  var status = document.getElementById('complaint-preview-status');
  var download = document.getElementById('complaint-excel-download');
  var groups = JSON.parse(document.getElementById('complaint-preview-data').textContent);
  var labels = Object.fromEntries(boxes.map(function (box) {
    return [box.value, box.parentElement.textContent.trim()];
  }));

  function render() {
    var keys = selection.read(boxes);
    preview.replaceChildren();
    download.style.display = keys.length ? '' : 'none';
    if (!keys.length) {
      download.removeAttribute('href');
      status.textContent = 'Tick at least one column.';
      return;
    }
    var url = new URL(link.href);
    url.searchParams.set('cols', keys.join(','));
    download.href = url.toString();

    var total = Number(status.dataset.total), limit = Number(status.dataset.limit);
    status.textContent = !total ? 'No complaints match these filters.' :
      total > limit ? 'Showing ' + limit + ' of ' + total + ' complaints. The download includes all ' + total + '.' :
        total + (total === 1 ? ' complaint' : ' complaints');

    groups.forEach(function (group) {
      var table = document.createElement('table');
      table.className = 'data';
      var caption = table.createCaption();
      caption.textContent = group.title + ' · ' + group.department;
      caption.style.cssText = 'background:#fff3a0;color:#172e49;font-weight:700;padding:.5rem';
      var heading = table.createTHead().insertRow();
      keys.forEach(function (key) {
        var cell = document.createElement('th');
        cell.scope = 'col';
        cell.textContent = labels[key];
        heading.appendChild(cell);
      });
      var body = table.createTBody();
      group.rows.forEach(function (row) {
        var element = body.insertRow();
        keys.forEach(function (key) {
          var cell = element.insertCell();
          cell.textContent = row[key];
          cell.style.cssText = 'white-space:pre-wrap;overflow-wrap:anywhere';
        });
      });
      preview.appendChild(table);
    });
  }

  function setAll(checked) {
    boxes.forEach(function (box) { box.checked = checked; });
    render();
  }

  link.addEventListener('click', function (event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    render();
    dialog.showModal();
  });
  dialog.addEventListener('change', render);
  document.getElementById('complaint-select-all').addEventListener('click', function () { setAll(true); });
  document.getElementById('complaint-clear').addEventListener('click', function () { setAll(false); });
  document.getElementById('complaint-standard').addEventListener('click', function () {
    selection.replace([]);
    setAll(true);
  });
  document.getElementById('complaint-excel-cancel').addEventListener('click', function () { dialog.close(); });
  download.addEventListener('click', function () { dialog.close(); });
})();
