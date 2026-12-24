function bindDeanTeacherReports() {
  var filter = document.getElementById('trp-filter');
  if (filter) {
    var boxes = [].slice.call(filter.querySelectorAll('input[name=types], input[name=phases]')),
        typeBoxes = [].slice.call(filter.querySelectorAll('input[name=types]')),
        phaseBoxes = [].slice.call(filter.querySelectorAll('input[name=phases]')),
        buttons = [].slice.call(filter.querySelectorAll('button[type=submit]')),
        note = document.getElementById('trp-filter-note'), text = note.textContent;
    var sync = function () {
      var noType = !typeBoxes.some(function (b) { return b.checked; }),
          noPhase = !phaseBoxes.some(function (b) { return b.checked; }),
          none = noType || noPhase;
      buttons.forEach(function (b) { b.disabled = none; });
      note.classList.toggle('warn', none);
      note.textContent = noPhase ? 'Tick at least one of Phase 1 or Phase 2 to download.'
        : noType ? 'Tick at least one of Theory, Second or Lab to download.' : text;
    };
    boxes.forEach(function (b) { b.addEventListener('change', sync); });
    sync();
  }
  var body = document.getElementById('trp-rows');
  if (!body) return;
  var rows = [].slice.call(body.rows), search = document.getElementById('trp-search');
  search.addEventListener('input', function () {
    var q = search.value.trim().toLowerCase(), n = 0;
    rows.forEach(function (r) { r.hidden = r.getAttribute('data-find').indexOf(q) < 0; if (!r.hidden) n++; });
    document.getElementById('trp-shown').textContent = 'Showing ' + n + ' of ' + rows.length + ' teachers';
    document.getElementById('trp-none').hidden = n > 0;
  });
  var heads = [].slice.call(document.querySelectorAll('.trp th[aria-sort]'));
  heads.forEach(function (th, i) {
    th.querySelector('button').addEventListener('click', function () {
      var up = th.getAttribute('aria-sort') !== 'ascending';
      heads.forEach(function (h) { h.setAttribute('aria-sort', 'none'); });
      th.setAttribute('aria-sort', up ? 'ascending' : 'descending');
      [].slice.call(body.rows).sort(function (a, b) {
        var c = a.cells[i].getAttribute('data-sort').localeCompare(b.cells[i].getAttribute('data-sort'), undefined, { numeric: true });
        return up ? c : -c;
      }).forEach(function (r) { body.appendChild(r); });
    });
  });
}
bindDeanTeacherReports();
