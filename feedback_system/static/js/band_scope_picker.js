/* Score-band downloads, step 1: "What do you want to download?"
   Any Excel / PDF link of the score-band section (class "js-band-xlsx" / "js-band-pdf") first
   asks which score bands to include and, when there is more than one department, whether to
   take all departments in one file, or just the departments that are ticked.  Then the link carries on as
   before (the Excel column picker or the PDF notice box) with the answer in the address.
   The choices come from ".../bands/scope"; if that cannot be loaded, or the browser has no
   <dialog>, the link simply behaves as it always did. */
(function () {
  'use strict';
  var letterBoxes = {}, dlg, bandBox, deptBox, deptWrap, okBtn, errorLine, titleEl, link, scope, bands = {}, depts = {}, ALL = 'all';

  function el(tag, css, text) {
    var n = document.createElement(tag);
    if (css) n.style.cssText = css;
    if (text != null) n.textContent = text;
    return n;
  }
  function scopeUrl(href) {
    var u = new URL(href, window.location.href);
    u.pathname = u.pathname.replace(/download\.(xlsx|pdf)$/, 'scope');
    return u.toString();
  }
  function row(input, text, hint) {
    var lab = el('label', 'display:flex;align-items:flex-start;gap:.5rem;padding:.3rem 0;cursor:pointer;font-size:.95rem');
    lab.appendChild(input);
    var t = el('span'); t.appendChild(document.createTextNode(text));
    if (hint) t.appendChild(el('span', 'display:block;font-size:.78rem;opacity:.7', hint));
    lab.appendChild(t);
    return lab;
  }
  function build() {
    dlg = document.createElement('dialog');
    dlg.setAttribute('aria-labelledby', 'bspTitle');
    dlg.style.cssText = 'border:0;border-radius:14px;padding:1.2rem 1.4rem;width:min(560px,94vw);' +
      'box-shadow:0 20px 60px rgba(0,0,0,.35);color:inherit;background:var(--card,#fff)';
    titleEl = el('h3', 'margin:0 0 .2rem', 'What do you want to download?'); titleEl.id = 'bspTitle';
    dlg.appendChild(titleEl);
    dlg.appendChild(el('p', 'margin:0 0 .8rem;font-size:.9rem;opacity:.75',
      'Choose the score bands first. The next step lets you pick the columns (Excel) or add a notice (PDF).'));
    dlg.appendChild(el('div', 'font-weight:700;font-size:.85rem;margin-bottom:.1rem', 'Score bands'));
    bandBox = el('div', 'margin-bottom:.8rem'); dlg.appendChild(bandBox);
    deptWrap = el('div', 'margin-bottom:.4rem');
    deptWrap.appendChild(el('div', 'font-weight:700;font-size:.85rem;margin-bottom:.1rem', 'Department'));
    deptBox = el('div'); deptWrap.appendChild(deptBox);
    dlg.appendChild(deptWrap);
    errorLine = el('p', 'margin:.2rem 0 0;font-size:.85rem;color:#b91c1c;min-height:1.1rem');
    dlg.appendChild(errorLine);
    var foot = el('div', 'display:flex;justify-content:flex-end;gap:.5rem;margin-top:.6rem');
    var cancel = el('button', null, 'Cancel'); cancel.type = 'button'; cancel.className = 'btn btn-ghost';
    cancel.addEventListener('click', function () { dlg.close(); });
    okBtn = el('button', null, 'Continue'); okBtn.type = 'button'; okBtn.className = 'btn btn-accent';
    okBtn.addEventListener('click', go);
    foot.appendChild(cancel); foot.appendChild(okBtn);
    dlg.appendChild(foot);
    document.body.appendChild(dlg);
  }
  function chosenBands() {
    return scope.bands.filter(function (b) { return bands[b.key].checked; }).map(function (b) { return b.key; });
  }
  function chosenDepts() {
    return scope.departments.filter(function (d) { return depts[d.id].checked; }).map(function (d) { return d.id; });
  }
  function showLetterButton() {             // only when that band is the one band ticked
    var only = chosenBands().join(',');
    Object.keys(letterBoxes).forEach(function (k) {
      letterBoxes[k].style.display = only === k ? 'flex' : 'none';
    });
  }
  function letterBoxFor(key, text) {        // Phase 1 / Phase 2 and the letters button
    var box = el('div', 'margin-left:auto;display:flex;flex-wrap:wrap;align-items:center;gap:.6rem');
    var current = new URL(link.getAttribute('href'), window.location.href).searchParams.get('phase');
    var phases = {};
    [['phase1', 'Phase 1'], ['phase2', 'Phase 2']].forEach(function (p) {
      var radio = document.createElement('input'); radio.type = 'radio'; radio.name = 'bspPhase_' + key;
      radio.value = p[0]; radio.checked = p[0] === (current === 'phase2' ? 'phase2' : 'phase1');
      phases[p[0]] = radio;
      box.appendChild(row(radio, p[1]));
    });
    var button = el('button', null, text);
    button.type = 'button'; button.className = 'btn btn-accent';
    button.addEventListener('click', function () {
      letters(phases.phase2.checked ? 'phase2' : 'phase1');
    });
    box.appendChild(button);
    return box;
  }
  function fill(startBand, startBranch) {
    bandBox.textContent = ''; deptBox.textContent = ''; errorLine.textContent = ''; bands = {}; depts = {};
    letterBoxes = {};
    var all = document.createElement('input'); all.type = 'checkbox';
    var every = (startBand === ALL);
    scope.bands.forEach(function (b) {
      var cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = b.key;
      cb.checked = every || startBand.split(',').indexOf(b.key) > -1;
      cb.addEventListener('change', function () {
        all.checked = chosenBands().length === scope.bands.length; errorLine.textContent = '';
        showLetterButton();
      });
      bands[b.key] = cb;
    });
    all.checked = chosenBands().length === scope.bands.length;
    all.addEventListener('change', function () {
      scope.bands.forEach(function (b) { bands[b.key].checked = all.checked; }); errorLine.textContent = '';
      showLetterButton();
    });
    bandBox.appendChild(row(all, 'All bands'));
    scope.bands.forEach(function (b) {
      var r = row(bands[b.key], b.label); r.style.paddingLeft = '1.4rem';
      // Appreciation letters are a Dean download; need-improvement letters are a HOD download.
      var dean = new URL(link.getAttribute('href'), window.location.href).pathname.indexOf('/dean/') > -1;
      var text = b.key === 'low' && !dean ? '\u2B07 Improvement letters'
        : (b.key === 'high' && dean ? '\u2B07 Appreciation letters' : '');
      if (!text) { bandBox.appendChild(r); return; }
      var line = el('div', 'display:flex;flex-wrap:wrap;align-items:center;gap:.75rem');
      line.appendChild(r);
      letterBoxes[b.key] = letterBoxFor(b.key, text);
      line.appendChild(letterBoxes[b.key]);
      bandBox.appendChild(line);
    });
    showLetterButton();
    var many = scope.departments.length > 1;
    deptWrap.hidden = !many;
    if (!many) return;
    var allDept = document.createElement('input'); allDept.type = 'checkbox';
    scope.departments.forEach(function (d) {
      var cb = document.createElement('input'); cb.type = 'checkbox'; cb.value = String(d.id);
      cb.checked = !startBranch || startBranch === d.id;   // no department picked on the page = all ticked
      cb.addEventListener('change', function () {
        allDept.checked = chosenDepts().length === scope.departments.length; errorLine.textContent = '';
      });
      depts[d.id] = cb;
    });
    allDept.checked = chosenDepts().length === scope.departments.length;
    allDept.addEventListener('change', function () {
      scope.departments.forEach(function (d) { depts[d.id].checked = allDept.checked; }); errorLine.textContent = '';
    });
    deptBox.appendChild(row(allDept, 'All departments', 'One file with every department together.'));
    var grid = el('div', 'display:grid;grid-template-columns:repeat(auto-fit,minmax(min(100%,7.75rem),1fr));' +
      'column-gap:.75rem;padding-left:1.4rem;overflow-wrap:anywhere');
    deptBox.appendChild(grid);
    scope.departments.forEach(function (d) {
      var r = row(depts[d.id], d.name || d.code);
      r.style.alignItems = 'center';
      r.style.margin = '0';
      grid.appendChild(r);
    });
  }
  function chosenUrl() {                    // the link with the dialog's choices, or null
    var keys = chosenBands();
    if (!keys.length) { errorLine.textContent = 'Tick at least one score band.'; return null; }
    var u = new URL(link.getAttribute('href'), window.location.href);
    u.searchParams.set('band', keys.length === scope.bands.length ? ALL : keys.join(','));
    if (scope.departments.length > 1) {
      var ids = chosenDepts();
      if (!ids.length) { errorLine.textContent = 'Tick at least one department.'; return null; }
      u.searchParams.delete('branch_id'); u.searchParams.delete('branch_ids');
      if (ids.length === 1) u.searchParams.set('branch_id', String(ids[0]));          // one department
      else if (ids.length < scope.departments.length) u.searchParams.set('branch_ids', ids.join(','));
    }
    return u;
  }
  function letters(phase) {
    var u = chosenUrl();
    if (!u) return;
    u.pathname = u.pathname.replace(/download\.(xlsx|pdf)$/, 'letters');
    u.searchParams.delete('cols');
    u.searchParams.set('phase', phase);
    dlg.close();
    window.location.assign(u.pathname + u.search);          // the preview page
  }
  function go() {
    var u = chosenUrl();
    if (!u) return;
    var next = document.createElement('a');                 // same kind of link, already answered
    next.className = link.className; next.dataset.scoped = '1';
    next.setAttribute('href', u.pathname + u.search);
    next.style.display = 'none';
    dlg.close();
    document.body.appendChild(next);
    next.click();                                           // hands over to the column / notice dialog
    setTimeout(function () { next.remove(); }, 0);
  }
  function proceed(a) {                                       // behave as before
    var again = document.createElement('a');
    again.className = a.className; again.dataset.scoped = '1';
    again.setAttribute('href', a.getAttribute('href')); again.style.display = 'none';
    document.body.appendChild(again); again.click(); setTimeout(function () { again.remove(); }, 0);
  }
  document.addEventListener('click', function (e) {
    var a = e.target.closest && e.target.closest('a.js-band-xlsx, a.js-band-pdf');
    if (!a || a.dataset.scoped || e.defaultPrevented || e.ctrlKey || e.metaKey || e.shiftKey) return;
    if (typeof HTMLDialogElement === 'undefined' || typeof fetch === 'undefined') return;
    e.preventDefault(); e.stopImmediatePropagation();
    fetch(scopeUrl(a.getAttribute('href')), { credentials: 'same-origin', headers: { Accept: 'application/json' } })
      .then(function (r) { if (!r.ok) throw new Error(r.status); return r.json(); })
      .then(function (d) {
        if (!d.bands || !d.bands.length) throw new Error('no bands');
        scope = d; link = a;
        if (!dlg) build();
        var u = new URL(a.getAttribute('href'), window.location.href);
        titleEl.textContent = a.classList.contains('js-band-pdf') ? 'What do you want to download? (PDF)'
                                                                   : 'What do you want to download? (Excel)';
        fill(u.searchParams.get('band') || ALL, d.selected_branch || 0);
        dlg.showModal();
      })
      .catch(function () { proceed(a); });
  }, true);
})();
