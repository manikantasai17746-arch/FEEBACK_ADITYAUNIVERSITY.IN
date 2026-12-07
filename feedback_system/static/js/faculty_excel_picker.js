/* "Faculty list (Excel)" and "Faculty list (PDF)": choose the columns and preview first.
   Any link with class "js-faculty-xlsx" or "js-faculty-pdf" opens the dialog (data-preview / data-download hold
   the two URLs; href is the plain download, used when JavaScript or <dialog> is missing).
   The preview shows exactly what the workbook will hold: one sheet per department. */
(function () {
  'use strict';
  var COLS = [
    ['sno', 'Sl.No', 1, 1], ['name', 'Name of the Faculty', 1, 1], ['emp_code', 'Emp Code', 1, 0],
    ['photo', 'Photo', 1, 1], ['designation', 'Designation', 1, 1], ['email', 'Email', 1, 0],
    ['subject', 'Subject (listed once)', 1, 0], ['subject_times', 'Total Times Taught', 1, 0],
    ['course', 'Course Expertise', 1, 1], ['subject_code', 'Subject Code', 1, 0],
    ['term', 'Semester(s) / Academic Year(s)', 1, 0], ['timetable', 'Time Table', 1, 0],
    ['department', 'Department (taught in)', 1, 0], ['total_courses', 'Total Courses', 1, 0]
  ];
  var LEFT = { name: 1, email: 1, subject: 1, course: 1, subject_code: 1, term: 1, timetable: 1 };
  var dlg, boxes = {}, body, status, okBtn, link, ticket = 0, timer, chosen = {}, kind = 'xlsx', heading;

  function el(tag, css, text) {
    var n = document.createElement(tag);
    if (css) n.style.cssText = css;
    if (text != null) n.textContent = text;
    return n;
  }
  function std(c) { return kind === 'pdf' ? !!c[3] : !!c[2]; }
  var selection = new window.ColumnSelection();

  function selected() {
    return selection.read(COLS.map(function (c) { return boxes[c[0]]; }));
  }
  function urlFor(which) {
    var u = new URL(link.getAttribute(which === 'preview' ? 'data-preview' : 'data-download'),
                    window.location.href);
    u.searchParams.set('cols', selected().join(','));
    return u.toString();
  }
  function build() {
    dlg = document.createElement('dialog');
    dlg.setAttribute('aria-labelledby', 'fxpTitle');
    dlg.style.cssText = 'border:0;border-radius:14px;padding:1.1rem 1.3rem;width:min(1100px,96vw);' +
      'box-shadow:0 20px 60px rgba(0,0,0,.35);color:inherit;background:var(--card,#fff)';
    var h = el('h3', 'margin:0 0 .25rem', 'Download Excel'); h.id = 'fxpTitle'; heading = h;
    dlg.appendChild(h);
    dlg.appendChild(el('p', 'margin:0 0 .6rem;font-size:.9rem;opacity:.75',
      'Tick columns in the order you want them to appear. The preview below shows what the file will hold: one sheet (Excel) or one section (PDF) per department. The PDF turns landscape when you tick more than six columns.'));
    var picks = el('div', 'display:flex;flex-wrap:wrap;gap:.35rem .9rem;margin-bottom:.5rem');
    COLS.forEach(function (c) {
      var lab = el('label', 'display:inline-flex;align-items:center;gap:.35rem;font-size:.9rem;cursor:pointer');
      var cb = document.createElement('input');
      cb.type = 'checkbox'; cb.value = c[0]; cb.checked = std(c);
      cb.addEventListener('change', changed);
      boxes[c[0]] = cb;
      lab.appendChild(cb); lab.appendChild(document.createTextNode(c[1]));
      picks.appendChild(lab);
    });
    dlg.appendChild(picks);
    var tools = el('div', 'display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;margin-bottom:.5rem');
    [['Select all', function () { setAll(true); }], ['Clear', function () { setAll(false); }],
     ['Standard columns', reset]].forEach(function (t) {
      var b = el('button', null, t[0]); b.type = 'button'; b.className = 'btn btn-sm btn-ghost';
      b.addEventListener('click', t[1]); tools.appendChild(b);
    });
    status = el('span', 'font-size:.8rem;opacity:.7;margin-left:auto');
    tools.appendChild(status);
    dlg.appendChild(tools);
    body = el('div', 'overflow:auto;max-height:52vh;border:1px solid #cbd5e1;border-radius:10px;padding:.5rem;background:#fff;color:#111');
    dlg.appendChild(body);
    var foot = el('div', 'display:flex;justify-content:flex-end;gap:.5rem;margin-top:.8rem');
    var cancel = el('button', null, 'Cancel'); cancel.type = 'button'; cancel.className = 'btn btn-ghost';
    cancel.addEventListener('click', function () { dlg.close(); });
    okBtn = el('button', null, 'Download Excel'); okBtn.type = 'button'; okBtn.className = 'btn btn-accent';
    okBtn.addEventListener('click', function () {
      if (!selected().length) return;
      var target = urlFor('download');
      dlg.close();
      window.location.href = target;       // attachment: the page stays put
    });
    foot.appendChild(cancel); foot.appendChild(okBtn);
    dlg.appendChild(foot);
    document.body.appendChild(dlg);
  }
  function setAll(on) { COLS.forEach(function (c) { boxes[c[0]].checked = on; }); changed(); }
  function reset() { selection.replace([]); COLS.forEach(function (c) { boxes[c[0]].checked = std(c); }); changed(); }
  function changed() {
    ticket++;
    okBtn.disabled = !selected().length;
    clearTimeout(timer);
    timer = setTimeout(load, 150);
  }
  function message(text) { body.textContent = ''; body.appendChild(el('p', 'margin:.5rem;font-size:.9rem', text)); }
  function load() {
    if (!selected().length) { message('Tick at least one column.'); status.textContent = ''; return; }
    var mine = ticket;
    status.textContent = 'Loading preview…';
    fetch(urlFor('preview'), { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { if (mine === ticket) render(d); })
      .catch(function () {
        if (mine !== ticket) return;
        status.textContent = '';
        message('The preview could not be loaded.');
      });
  }
  function render(d) {
    body.textContent = '';
    var total = 0;
    d.branches.forEach(function (b) {
      total += b.rows.length;
      body.appendChild(el('div', 'text-align:center;font-weight:700;margin:.3rem 0 .1rem', 'ADITYA UNIVERSITY'));
      body.appendChild(el('div', 'text-align:center;font-weight:700;margin-bottom:.1rem', 'DEPARTMENT OF ' + b.name.toUpperCase()));
      body.appendChild(el('div', 'text-align:center;font-weight:700;margin-bottom:.3rem', d.title));
      body.appendChild(el('div', 'text-align:center;background:#FFFF00;border:1px solid #000;padding:.15rem;font-weight:700', 'Sheet: ' + b.name));
      var table = el('table', 'border-collapse:collapse;width:100%;font-family:Arial,sans-serif;font-size:.8rem;margin-bottom:1rem');
      var head = el('tr');
      d.columns.forEach(function (c) {
        head.appendChild(el('th', 'border:1px solid #000;background:#C8C8C8;padding:.3rem .4rem;text-align:center', c.label));
      });
      var thead = el('thead'); thead.appendChild(head); table.appendChild(thead);
      var tb = el('tbody');
      b.rows.forEach(function (r) {
        var tr = el('tr');
        d.columns.forEach(function (c) {
          tr.appendChild(el('td', 'border:1px solid #000;padding:.3rem .4rem;white-space:pre-line;text-align:' +
            (LEFT[c.key] ? 'left' : 'center'), r[c.key]));
        });
        tb.appendChild(tr);
      });
      table.appendChild(tb); body.appendChild(table);
    });
    if (!d.branches.length) message('No faculty with class sessions were found.');
    status.textContent = d.branches.length + ' sheet(s), ' + total + ' line(s)';
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a.js-faculty-xlsx, a.js-faculty-pdf');
    if (!a) return;
    if (typeof HTMLDialogElement === 'undefined' || typeof fetch === 'undefined') return;  // plain download
    e.preventDefault();
    link = a;
    kind = a.classList.contains('js-faculty-pdf') ? 'pdf' : 'xlsx';
    if (!dlg) build();
    var label = kind === 'pdf' ? 'Download PDF' : 'Download Excel';
    heading.textContent = label; okBtn.textContent = label;
    if (chosen[kind]) {
      selection.replace(chosen[kind]);
      COLS.forEach(function (c) { boxes[c[0]].checked = chosen[kind].indexOf(c[0]) > -1; });
    }
    else reset();
    dlg.showModal();
    changed();
  });
  document.addEventListener('close', function (e) {
    if (e.target === dlg) chosen[kind] = selected();
  }, true);
})();
