/* Score-band Excel and PDF downloads: choose the columns and preview the table first.
   Any link with class "js-band-xlsx" or "js-band-pdf" opens the dialog (the PDF one also
   has an optional notice for the teachers).  The preview comes from the
   same filters as the file (".../performance/bands/preview?...&cols=..."), so what you
   see is what you download.  Without JavaScript the link still downloads the Excel
   directly with the standard columns. */
(function () {
  'use strict';
  var COLS = [
    ['sno', 'S.no', 1], ['staff', 'Staff Name', 1], ['emp', 'Employee ID', 1],
    ['subject', 'Subject Name', 1],
    ['section', 'Branch-Section', 1], ['eligible', 'Total Eligible Students', 1],
    ['responded', 'Responded Students', 1], ['total', 'Total Percentage', 1],
    ['overall', 'Overall Percentage', 1], ['semester', 'Semester', 0],
    ['phase', 'Phase', 0], ['email', 'Email', 0],
    ['band', 'Score Band', 0], ['type', 'Feedback Type', 0],
    ['not_responded', 'Not Responded Students', 0], ['response_rate', 'Response Rate %', 0],
    ['subject_code', 'Subject Code', 0], ['department', 'Department', 0],
    ['academic_year', 'Academic Year', 0],
    ['questions', 'Question-wise Scores', 0]
  ];
  var dlg, boxes = {}, body, note, okBtn, status, href, ticket = 0, timer, chosen = null;
  var noticeWrap, noticeBox, noticeCount, NOTICE_MAX = 1000;

  function el(tag, css, text) {
    var n = document.createElement(tag);
    if (css) n.style.cssText = css;
    if (text != null) n.textContent = text;
    return n;
  }

  var selection = new window.ColumnSelection();

  function selected() {
    return selection.read(COLS.map(function (c) { return boxes[c[0]]; }));
  }

  function urlFor(which) {
    var u = new URL(href, window.location.href);
    if (which === 'preview') u.pathname = u.pathname.replace(/download\.(xlsx|pdf)$/, 'preview');
    u.searchParams.set('cols', selected().join(','));
    return u.toString();
  }

  function build() {
    dlg = document.createElement('dialog');
    dlg.setAttribute('aria-labelledby', 'bxpTitle');
    dlg.style.cssText = 'border:0;border-radius:14px;padding:1.1rem 1.3rem;width:min(1040px,96vw);' +
      'box-shadow:0 20px 60px rgba(0,0,0,.35);color:inherit;background:var(--card,#fff)';
    var h = el('h3', 'margin:0 0 .25rem', 'Download'); h.id = 'bxpTitle';
    dlg.appendChild(h);
    dlg.appendChild(el('p', 'margin:0 0 .6rem;font-size:.9rem;opacity:.75',
      'Tick columns in the order you want them to appear. The preview below shows what the file will hold.'));

    var picks = el('div', 'display:flex;flex-wrap:wrap;gap:.35rem .9rem;margin-bottom:.5rem');
    COLS.forEach(function (c) {
      var lab = el('label', 'display:inline-flex;align-items:center;gap:.35rem;font-size:.9rem;cursor:pointer');
      var cb = document.createElement('input');
      cb.type = 'checkbox'; cb.value = c[0]; cb.checked = !!c[2];
      cb.addEventListener('change', changed);
      boxes[c[0]] = cb;
      lab.appendChild(cb); lab.appendChild(document.createTextNode(c[1]));
      picks.appendChild(lab);
    });
    dlg.appendChild(picks);

    var tools = el('div', 'display:flex;gap:.5rem;align-items:center;flex-wrap:wrap;margin-bottom:.5rem');
    [['Select all', function () { setAll(true); }],
     ['Clear', function () { setAll(false); }],
     ['Standard columns', reset]].forEach(function (t) {
      var b = el('button', null, t[0]); b.type = 'button'; b.className = 'btn btn-sm btn-ghost';
      b.addEventListener('click', t[1]); tools.appendChild(b);
    });
    status = el('span', 'font-size:.8rem;opacity:.7;margin-left:auto');
    tools.appendChild(status);
    dlg.appendChild(tools);

    body = el('div', 'overflow:auto;max-height:52vh;border:1px solid #cbd5e1;border-radius:10px;padding:.5rem;background:#fff;color:#111');
    dlg.appendChild(body);
    note = el('p', 'margin:.5rem 0 0;font-size:.8rem;opacity:.75');
    dlg.appendChild(note);
    noticeWrap = el('div', 'margin-top:.6rem');
    noticeWrap.appendChild(el('div', 'font-weight:700;font-size:.85rem;margin-bottom:.2rem',
      'Notice to the teachers (optional, printed at the top of the PDF)'));
    noticeBox = document.createElement('textarea');
    noticeBox.rows = 3; noticeBox.maxLength = NOTICE_MAX;
    noticeBox.style.cssText = 'width:100%;box-sizing:border-box;padding:.5rem;border:1px solid #cbd5e1;border-radius:10px;font:inherit';
    noticeBox.placeholder = 'e.g. Teachers in this list should meet the HOD on Monday to discuss improvement plans.';
    noticeCount = el('div', 'font-size:.75rem;opacity:.65;text-align:right');
    noticeBox.addEventListener('input', function () { noticeCount.textContent = noticeBox.value.length + ' / ' + NOTICE_MAX; });
    noticeWrap.appendChild(noticeBox); noticeWrap.appendChild(noticeCount);
    dlg.appendChild(noticeWrap);

    var foot = el('div', 'display:flex;justify-content:flex-end;gap:.5rem;margin-top:.8rem');
    var cancel = el('button', null, 'Cancel'); cancel.type = 'button'; cancel.className = 'btn btn-ghost';
    cancel.addEventListener('click', function () { dlg.close(); });
    function option(label, fmt) {
      var btn = el('button', null, label); btn.type = 'button'; btn.className = 'btn btn-accent';
      btn.addEventListener('click', function () {
        if (!selected().length) return;
        var target = urlFor('download').replace(/download\.(xlsx|pdf)/, 'download.' + fmt);
        var text = fmt === 'pdf' ? noticeBox.value.trim() : '';
        if (text) target += '&notice=' + encodeURIComponent(text);
        dlg.close();
        window.location.href = target;       // attachment: the page stays put
      });
      return btn;
    }
    okBtn = [option('Download Excel', 'xlsx'), option('Download PDF', 'pdf')];
    foot.appendChild(cancel); okBtn.forEach(function (btn) { foot.appendChild(btn); });
    dlg.appendChild(foot);
    document.body.appendChild(dlg);
  }

  function setAll(on) { COLS.forEach(function (c) { boxes[c[0]].checked = on; }); changed(); }
  function reset() { selection.replace([]); COLS.forEach(function (c) { boxes[c[0]].checked = !!c[2]; }); changed(); }

  function changed() {
    ticket++;
    okBtn.forEach(function (btn) { btn.disabled = !selected().length; });
    clearTimeout(timer);
    timer = setTimeout(load, 150);
  }

  function message(text) { body.textContent = ''; body.appendChild(el('p', 'margin:.5rem;font-size:.9rem', text)); }

  function load() {
    var cols = selected();
    if (!cols.length) { message('Tick at least one column.'); status.textContent = ''; return; }
    var mine = ticket;
    status.textContent = 'Loading preview…';
    fetch(urlFor('preview'), { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) { if (mine === ticket) render(d); })
      .catch(function () {
        if (mine !== ticket) return;
        status.textContent = '';
        message('The preview could not be loaded. You can still download the file.');
      });
  }

  function fmt(key, v) {
    var score = key === 'total' || key === 'overall' || key === 'response_rate' || key === 'phase1' ||
      key === 'phase2' || key === 'subject_overall' || key.indexOf('q:') === 0;
    if (v === null || v === undefined || v === '') return key === 'email' || key === 'emp' ? '' : '-';
    return score && typeof v === 'number' ? v.toFixed(2) : String(v);
  }

  function render(d) {
    var cs = d.columns, table = el('table', 'border-collapse:collapse;width:100%;font-family:"Times New Roman",serif;font-size:.85rem');
    var head = el('tr');
    cs.forEach(function (c) {
      head.appendChild(el('th', 'border:1px solid #000;background:#D9E1F2;padding:.3rem .4rem;text-align:center', c.label));
    });
    var thead = el('thead'); thead.appendChild(head); table.appendChild(thead);
    var tb = el('tbody');
    d.groups.forEach(function (g) {
      g.rows.forEach(function (r, i) {
        var tr = el('tr');
        cs.forEach(function (c) {
          var left = (c.key === 'staff' || c.key === 'subject' || c.key === 'email');
          var css = 'border:1px solid #000;padding:.3rem .4rem;text-align:' + (left ? 'left' : 'center') +
                    (c.key === 'phase' ? ';white-space:nowrap' : '');
          if (c.teacher) {
            if (i > 0) return;                         // merged over the teacher's rows
            var td = el('td', css + (c.key === 'overall' ? ';font-weight:700' : ''),
                        fmt(c.key, c.key === 'sno' ? g.serial : g[c.key]));
            td.rowSpan = g.rows.length; tr.appendChild(td);
          } else {
            tr.appendChild(el('td', css, fmt(c.key, r[c.key])));
          }
        });
        tb.appendChild(tr);
      });
    });
    table.appendChild(tb);
    body.textContent = '';
    if (d.department) body.appendChild(el('div', 'text-align:center;font-weight:700;margin:.2rem 0 .1rem', 'DEPARTMENT OF ' + d.department));
    body.appendChild(el('div', 'text-align:center;font-weight:700;margin-bottom:.4rem', d.heading || (d.title + ' (Feedback Summary Report)')));
    if (d.groups.length) body.appendChild(table); else message('No teachers in this list.');
    status.textContent = d.total_teachers + ' teacher(s)';
    note.textContent = d.truncated
      ? 'Preview shows the first ' + d.shown_teachers + ' of ' + d.total_teachers + ' teachers (A–Z). The file has all of them.'
      : '';
  }

  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a.js-band-xlsx, a.js-band-pdf');
    if (!a || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (typeof HTMLDialogElement === 'undefined' || typeof fetch === 'undefined') return;  // plain download
    e.preventDefault();
    e.stopImmediatePropagation();           // the old notice-only PDF box must not open as well
    if (!dlg) build();
    href = a.getAttribute('href');
    noticeBox.value = ''; noticeCount.textContent = '0 / ' + NOTICE_MAX;
    if (chosen) {
      selection.replace(chosen);
      COLS.forEach(function (c) { boxes[c[0]].checked = chosen.indexOf(c[0]) > -1; });
    }
    else reset();
    dlg.showModal();
    changed();
  }, true);       // capture: runs before the older PDF notice box
  document.addEventListener('close', function (e) {
    if (e.target === dlg) chosen = selected();     // remember the choice for the next time
  }, true);
})();
