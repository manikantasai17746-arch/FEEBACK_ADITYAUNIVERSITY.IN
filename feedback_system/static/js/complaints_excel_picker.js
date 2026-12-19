function bindComplaintExport() {
  var link = document.getElementById('complaint-excel-link');
  var dialog = document.getElementById('complaint-excel-dialog');
  if (!link || !dialog || !dialog.showModal || !window.ColumnSelection || !window.MultiSelect) return;

  var boxes = Array.from(dialog.querySelectorAll('input[name=col]'));
  var split = document.getElementById('complaint-split');
  var selection = new window.ColumnSelection();
  var preview = document.getElementById('complaint-preview');
  var status = document.getElementById('complaint-preview-status');
  var download = document.getElementById('complaint-excel-download');
  var groups = JSON.parse(document.getElementById('complaint-preview-data').textContent);
  var counts = JSON.parse(status.dataset.counts);
  var catItems = JSON.parse(document.getElementById('complaint-cat-items').textContent);
  var catMenu = window.MultiSelect.create(document.getElementById('complaint-cat-ms'),
    {allLabel: 'No categories selected', noun: 'categories'});
  catMenu.setItems(catItems, catItems.map(function (item) { return item.value; }));
  var labels = Object.fromEntries(boxes.map(function (box) {
    return [box.value, box.parentElement.textContent.trim()];
  }));

  function render() {
    var keys = selection.read(boxes);
    var chosen = catMenu.values();
    preview.replaceChildren();
    download.style.display = keys.length && chosen.length ? '' : 'none';
    if (!keys.length || !chosen.length) {
      download.removeAttribute('href');
      status.textContent = !chosen.length ? 'Tick at least one category.' : 'Tick at least one column.';
      return;
    }
    var url = new URL(link.href);
    url.searchParams.set('cols', keys.join(','));
    url.searchParams.set('categories', chosen.join(','));
    if (split.checked) url.searchParams.set('split', 'category'); else url.searchParams.delete('split');
    download.href = url.toString();

    // All chosen categories together, unless a separate sheet per category is ticked.
    var wanted = split.checked ? chosen.map(function (key) { return [key]; }) : [chosen];
    var shown = [];
    wanted.forEach(function (categories) {
      groups.forEach(function (group) {
        var rows = group.rows.filter(function (row) { return categories.indexOf(row.category_key) !== -1; });
        if (!rows.length) return;
        shown.push({
          title: (split.checked ? rows[0].category + ' \u2014 ' : '') + group.title,
          department: group.department,
          rows: rows.map(function (row) { return Object.assign({}, row); })
        });
      });
    });
    var total = chosen.reduce(function (sum, key) { return sum + (counts[key] || 0); }, 0);
    var visible = shown.reduce(function (sum, group) { return sum + group.rows.length; }, 0);
    status.textContent = !total ? 'No complaints match these filters.' :
      total > visible ? 'Showing ' + visible + ' of ' + total + ' complaints (up to ' + status.dataset.limit +
        ' per category). The download includes all ' + total + '.' :
        total + (total === 1 ? ' complaint' : ' complaints') +
        (split.checked ? ' \u00b7 one sheet per category' : '');

    shown.forEach(function (group) {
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
      var current = null;
      var serial = 0;
      group.rows.forEach(function (row) {
        if (!split.checked && row.category_key !== current) {
          // Category heading row; its suggestions are numbered from 1 underneath it.
          current = row.category_key;
          serial = 0;
          var heading = body.insertRow();
          var title = heading.insertCell();
          title.colSpan = keys.length;
          title.textContent = row.category;
          title.style.cssText = 'background:#dce6f1;color:#172e49;font-weight:700;padding:.4rem .75rem';
        }
        serial += 1;
        var element = body.insertRow();
        keys.forEach(function (key) {
          var cell = element.insertCell();
          cell.textContent = key === 'serial' ? serial : row[key];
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

  var customize = document.getElementById('complaint-customize');
  if (customize) customize.hidden = false;
  var trigger = customize || link;
  trigger.addEventListener('click', function (event) {
    if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
    event.preventDefault();
    render();
    dialog.showModal();
  });
  dialog.addEventListener('change', render);
  document.getElementById('complaint-columns-all').addEventListener('click', function () { setAll(true); });
  document.getElementById('complaint-clear').addEventListener('click', function () { setAll(false); });
  document.getElementById('complaint-standard').addEventListener('click', function () {
    selection.replace([]);
    boxes.forEach(function (box) { box.checked = box.value === 'serial' || box.value === 'description'; });
    render();
  });
  function setCats(keys) {
    catMenu.setSelected(keys);
    render();
  }
  document.getElementById('complaint-cat-all').addEventListener('click', function () {
    setCats(catItems.map(function (item) { return item.value; }));
  });
  document.getElementById('complaint-cat-clear').addEventListener('click', function () { setCats([]); });
  document.getElementById('complaint-cat-used').addEventListener('click', function () {
    setCats(catItems.map(function (item) { return item.value; }).filter(function (key) { return counts[key]; }));
  });
  document.getElementById('complaint-excel-cancel').addEventListener('click', function () { dialog.close(); });
  download.addEventListener('click', function () { dialog.close(); });
}
bindComplaintExport();
