(function () {
  var box = document.getElementById('folder-import');
  if (!box) return;
  var url = box.dataset.url;
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  var go = document.getElementById('fi-go');
  var status = document.getElementById('fi-status');
  var probBox = document.getElementById('fi-problems');
  var probBody = probBox.querySelector('tbody');
  var MAX_BYTES = 3 * 1024 * 1024, MAX_FILES = 40;

  function pick() {
    var out = [];
    ['fi-files', 'fi-files2'].forEach(function (id) {
      Array.prototype.forEach.call(document.getElementById(id).files, function (f) {
        if (/\.(jpe?g|png)$/i.test(f.name)) out.push(f);
      });
    });
    return out;
  }
  function batches(files) {
    var res = [], cur = [], size = 0;
    files.forEach(function (f) {
      if (cur.length && (size + f.size > MAX_BYTES || cur.length >= MAX_FILES)) { res.push(cur); cur = []; size = 0; }
      cur.push(f); size += f.size;
    });
    if (cur.length) res.push(cur);
    return res;
  }
  function send(batch) {
    var fd = new FormData();
    fd.append('_csrf', csrf);
    if (document.getElementById('fi-overwrite').checked) fd.append('overwrite', '1');
    batch.forEach(function (f) { fd.append('photos', f, f.name); });
    return fetch(url, { method: 'POST', body: fd, headers: { 'X-CSRF-Token': csrf }, credentials: 'same-origin' })
      .then(function (r) { if (!r.ok) throw new Error('Server answered ' + r.status); return r.json(); });
  }
  function addProblem(file, text) {
    var tr = document.createElement('tr');
    [file, text].forEach(function (t) { var td = document.createElement('td'); td.textContent = t; tr.appendChild(td); });
    probBody.appendChild(tr); probBox.hidden = false;
  }

  go.addEventListener('click', function () {
    var files = pick();
    if (!files.length) { status.textContent = 'Choose a folder or photos first.'; return; }
    var list = batches(files), done = 0, c = { saved: 0, replaced: 0, skipped: 0, unmatched: 0, invalid: 0 };
    probBody.innerHTML = ''; probBox.hidden = true; go.disabled = true;
    (function next(i) {
      if (i >= list.length) {
        status.textContent = 'Finished: ' + c.saved + ' added, ' + c.replaced + ' replaced, ' + c.skipped +
          ' skipped, ' + c.unmatched + ' not matched, ' + c.invalid + ' rejected.';
        go.disabled = false; return;
      }
      status.textContent = 'Uploading ' + done + ' of ' + files.length + '…';
      send(list[i]).then(function (data) {
        data.results.forEach(function (r) {
          c[r.status] = (c[r.status] || 0) + 1;
          if (r.status !== 'saved' && r.status !== 'replaced') addProblem(r.file, r.status + ': ' + r.message);
        });
        done += list[i].length; next(i + 1);
      }).catch(function (e) {
        list[i].forEach(function (f) { addProblem(f.name, 'not uploaded (' + e.message + ')'); });
        done += list[i].length; next(i + 1);
      });
    })(0);
  });
})();
