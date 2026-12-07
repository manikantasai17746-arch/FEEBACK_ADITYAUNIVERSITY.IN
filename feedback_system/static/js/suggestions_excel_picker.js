/* "Suggestions to Management (Excel)": choose the columns and preview first.
   Any button with class "js-sugg-xlsx" opens the dialog (data-preview / data-download
   hold the two URLs).  The ticked Main / Second / Lab chips of the page's filter form are
   sent along, so the preview and the file use the same filter.  One preview table per
   branch = one sheet per branch in the downloaded workbook. */
(function () {
  'use strict';
  var COLS = [['sno', 'S.No', 1], ['branch', 'Branch', 1], ['comment', 'Comment', 1], ['count', 'Count', 1]];
  var dlg, boxes = {}, body, status, okBtn, btn, ticket = 0, timer, chosen = null;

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
    var u = new URL(btn.getAttribute(which === 'preview' ? 'data-preview' : 'data-download'), window.location.href);
    u.searchParams.set('filtered', '1');
    var form = document.getElementById('trp-filter');
    if (form) [].forEach.call(form.querySelectorAll('input[name=types]:checked'), function (c) {
      u.searchParams.append('types', c.value);
    });
    if (form) {
      u.searchParams.set('phase_filtered', '1');
      [].forEach.call(form.querySelectorAll('input[name=phases]:checked'), function (c) {
        u.searchParams.append('phases', c.value);
      });
    }
    if (dlg) u.searchParams.set('cols', selected().join(','));
    return u.toString();
  }
  function build() {
    dlg = document.createElement('dialog');
    dlg.setAttribute('aria-labelledby', 'sxpTitle');
    dlg.style.cssText = 'border:0;border-radius:14px;padding:1.1rem 1.3rem;width:min(1040px,96vw);' +
      'box-shadow:0 20px 60px rgba(0,0,0,.35);color:inherit;background:var(--card,#fff)';
    var h = el('h3', 'margin:0 0 .25rem', 'Download Excel'); h.id = 'sxpTitle';
    dlg.appendChild(h);
    dlg.appendChild(el('p', 'margin:0 0 .6rem;font-size:.9rem;opacity:.75',
      'Tick columns in the order you want them to appear. The preview below shows exactly what the file will hold: one sheet per branch.'));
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
      var target = urlFor('xlsx');
      dlg.close();
      window.location.href = target;       // attachment: the page stays put
    });
    foot.appendChild(cancel); foot.appendChild(okBtn);
    dlg.appendChild(foot);
    document.body.appendChild(dlg);
  }
  function setAll(on) { COLS.forEach(function (c) { boxes[c[0]].checked = on; }); changed(); }
  function reset() { selection.replace([]); COLS.forEach(function (c) { boxes[c[0]].checked = !!c[2]; }); changed(); }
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
        message('The preview could not be loaded (no written comments for the ticked types?).');
      });
  }
  function render(d) {
    body.textContent = '';
    var total = 0;
    d.branches.forEach(function (b) {
      total += b.rows.length;
      body.appendChild(el('div', 'text-align:center;font-weight:700;margin:.3rem 0 .1rem', 'Applicable for Students of Aditya University'));
      body.appendChild(el('div', 'text-align:center;font-weight:700;margin-bottom:.3rem', d.title));
      body.appendChild(el('div', 'text-align:center;background:#FFFF00;border:1px solid #000;padding:.15rem;font-weight:700', 'Sheet: ' + b.name));
      var table = el('table', 'border-collapse:collapse;width:100%;font-family:"Times New Roman",serif;font-size:.85rem;margin-bottom:1rem');
      var head = el('tr');
      d.columns.forEach(function (c) {
        head.appendChild(el('th', 'border:1px solid #000;background:#D9E1F2;padding:.3rem .4rem;text-align:center', c.label));
      });
      var thead = el('thead'); thead.appendChild(head); table.appendChild(thead);
      var tb = el('tbody');
      b.rows.forEach(function (r) {
        var tr = el('tr');
        d.columns.forEach(function (c) {
          var left = c.key === 'comment' || c.key === 'branch';
          tr.appendChild(el('td', 'border:1px solid #000;padding:.3rem .4rem;text-align:' + (left ? 'left' : 'center'), r[c.key]));
        });
        tb.appendChild(tr);
      });
      table.appendChild(tb); body.appendChild(table);
    });
    if (!d.branches.length) message('No written comments yet.');
    status.textContent = d.branches.length + ' sheet(s), ' + total + ' line(s)';
  }
  document.addEventListener('click', function (e) {
    var b = e.target.closest && e.target.closest('button.js-sugg-xlsx');
    if (!b || b.disabled) return;
    if (typeof HTMLDialogElement === 'undefined' || typeof fetch === 'undefined') {
      window.location.href = (btn = b, urlFor('xlsx')); return;   // plain download, standard columns
    }
    btn = b;
    if (!dlg) build();
    if (chosen) {
      selection.replace(chosen);
      COLS.forEach(function (c) { boxes[c[0]].checked = chosen.indexOf(c[0]) > -1; });
    }
    else reset();
    dlg.showModal();
    changed();
  });
  document.addEventListener('close', function (e) {
    if (e.target === dlg) chosen = selected();
  }, true);
})();
