(function () {
  var box = document.getElementById('folder-import');
  if (!box) return;
  var url = box.dataset.url;
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';
  var go = document.getElementById('fi-go');
  var status = document.getElementById('fi-status');
  var lists = document.getElementById('fi-lists');
  var GROUPS = [['replaced', 'Replaced'], ['skipped', 'Skipped'], ['invalid', 'Rejected'],
    ['failed', 'Not uploaded'], ['waiting', 'Stored for teachers not added yet'], ['saved', 'Added']];
  var MAX_BYTES = 3 * 1024 * 1024, MAX_FILES = 40;

  // One pop-up for "ready", "uploading" and "finished", so nothing happens silently.
  var pop = document.createElement('dialog');
  pop.className = 'import-pop';
  pop.innerHTML = '<h2></h2><p role="status"></p><div><button type="button" class="btn"></button>' +
    '<button type="button" class="btn btn-ghost">Close</button></div>';
  box.appendChild(pop);
  var popTitle = pop.querySelector('h2'), popText = pop.querySelector('p');
  var popMain = pop.querySelector('.btn'), popClose = pop.querySelector('.btn-ghost');
  popClose.addEventListener('click', function () { pop.close(); });
  popMain.addEventListener('click', function () { pop.close(); go.click(); });
  function popup(title, text, mainLabel, canClose) {
    popTitle.textContent = title;
    popText.textContent = text;
    popMain.textContent = mainLabel || '';
    popMain.hidden = !mainLabel;
    popClose.hidden = !canClose;
    if (pop.showModal && !pop.open) pop.showModal();
  }
  pop.addEventListener('cancel', function (e) { if (popClose.hidden) e.preventDefault(); });
  function warnLeave(e) { e.preventDefault(); e.returnValue = ''; }

  ['fi-files', 'fi-files2'].forEach(function (id) {
    document.getElementById(id).addEventListener('change', function () {
      var n = pick().length;
      if (n) {
        popup('Photos are ready', n + (n === 1 ? ' photo' : ' photos') + ' selected. Not uploaded yet.', 'Upload now', true);
      } else if (this.files.length) {
        popup('No photos found', 'Choose JPEG or PNG files.', '', true);
      }
    });
  });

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
  function cell(tag, tr, text) {
    var el = document.createElement(tag); el.textContent = text; tr.appendChild(el);
  }
  // One headed table per outcome, so each list can be read on its own.
  function showLists(rows) {
    lists.textContent = '';
    GROUPS.forEach(function (group) {
      var found = rows.filter(function (r) { return r.status === group[0]; });
      if (!found.length) return;
      var title = document.createElement('h3');
      title.textContent = group[1] + ' (' + found.length + ')';
      var wrap = document.createElement('div'); wrap.className = 'table-wrap';
      var table = document.createElement('table'); table.className = 'data';
      var head = table.createTHead().insertRow();
      ['File', 'Teacher', 'Details'].forEach(function (t) { cell('th', head, t); });
      var body = table.createTBody();
      found.forEach(function (r) {
        var tr = body.insertRow();
        [r.file, r.name || '-', r.message].forEach(function (t) { cell('td', tr, t); });
      });
      wrap.appendChild(table); lists.appendChild(title); lists.appendChild(wrap);
    });
  }

  go.addEventListener('click', function () {
    var files = pick();
    if (!files.length) { status.textContent = 'Choose a folder or photos first.'; return; }
    var list = batches(files), done = 0, rows = [];
    lists.textContent = ''; go.disabled = true;
    window.addEventListener('beforeunload', warnLeave);
    (function next(i) {
      if (i >= list.length) {
        var n = function (s) { return rows.filter(function (r) { return r.status === s; }).length; };
        window.removeEventListener('beforeunload', warnLeave);
        status.textContent = 'Finished: ' + n('saved') + ' added, ' + n('waiting') + ' stored for later, ' +
          n('replaced') + ' replaced, ' + n('skipped') + ' skipped, ' + n('invalid') + ' rejected' +
          (n('failed') ? ', ' + n('failed') + ' not uploaded.' : '.');
        showLists(rows);
        popup(n('failed') ? 'Upload finished with problems' : 'Upload finished',
          status.textContent + ' See the lists below the Upload button.', '', true);
        go.disabled = false; return;
      }
      status.textContent = 'Uploading ' + done + ' of ' + files.length + '…';
      popup('Uploading photos', status.textContent + ' Keep this page open.', '', false);
      send(list[i]).then(function (data) {
        rows = rows.concat(data.results);
        done += list[i].length; next(i + 1);
      }).catch(function (e) {
        list[i].forEach(function (f) { rows.push({ file: f.name, status: 'failed', message: e.message }); });
        done += list[i].length; next(i + 1);
      });
    })(0);
  });
})();
