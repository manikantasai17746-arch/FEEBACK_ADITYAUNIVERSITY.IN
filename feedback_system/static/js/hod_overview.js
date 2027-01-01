/* HOD Overview: section tabs, recent forms, score bands, lazy panels, logo replay */
(function () {
  'use strict';
  var $ = function (s, r) { return (r || document).querySelector(s); };
  var $$ = function (s, r) { return [].slice.call((r || document).querySelectorAll(s)); };

  /* ---- section tabs ---- */
  var tabs = $$('.sec-tab[data-sec]');
  /* Teacher Reports opens below the cards in a frame: the page has its own scripts and styles. */
  function frame(m) {
    var src = m.getAttribute('data-src');
    m.innerHTML = '<iframe title="Teacher Reports" src="' + src + (src.includes('?') ? '&' : '?') + 'embed=1" style="width:100%;border:0;min-height:480px" scrolling="no"></iframe>' +
      '<p class="sub" style="margin-top:1rem"><a href="' + src + '">Open full page</a></p>';
    var f = m.querySelector('iframe');
    function fit() { try { f.style.height = f.contentDocument.documentElement.scrollHeight + 'px'; } catch (e) {} }
    f.addEventListener('load', function () {
      fit(); try { new ResizeObserver(fit).observe(f.contentDocument.body); } catch (e) { setInterval(fit, 700); }
    });
  }
  function lazy(k) {
    if (k === 'reports') {
      var r = document.getElementById('rpMount');
      if (r && !r.getAttribute('data-loaded')) { r.setAttribute('data-loaded', '1'); frame(r); }
      return;
    }
  }
  function show(k, keep) {
    tabs.forEach(function (t) {
      var on = t.getAttribute('data-sec') === k;
      t.setAttribute('aria-selected', on ? 'true' : 'false');
      document.getElementById('sec-' + t.getAttribute('data-sec')).hidden = !on;
    });
    lazy(k);
    if (!keep) { try { sessionStorage.setItem('ov_sec', k); } catch (e) {} }
  }
  tabs.forEach(function (t, i) {
    t.addEventListener('click', function () { show(t.getAttribute('data-sec')); });
    t.addEventListener('keydown', function (e) {
      var n = e.key === 'ArrowRight' ? i + 1 : e.key === 'ArrowLeft' ? i - 1 : null;
      if (n === null) return;
      n = (n + tabs.length) % tabs.length; tabs[n].focus(); show(tabs[n].getAttribute('data-sec')); e.preventDefault();
    });
  });
  if (tabs.length) {
    var q = location.search + location.hash, k = 'recent';
    if (location.hash === '#sec-recent') k = 'recent';
    else if (/pending|#progress|[?&]pg_/.test(q)) k = 'pending'; else if (/band/.test(q)) k = 'bands'; else if (/reports/.test(q)) k = 'reports';
    else { try { k = sessionStorage.getItem('ov_sec') || k; } catch (e) {} }
    if (!document.getElementById('sec-' + k)) k = 'recent';
    show(k, true);
  }

  /* ---- recent forms ---- */
  function initRecentForms() {
    var rf = document.getElementById('rfForm');
    if (!rf) return;
    var rows = $$('tbody tr', rf), chips = $$('.rf-chip', rf);
    var qBox = $('#rfQ'), qClr = $('#rfQx'), emptyMsg = $('#rfEmpty'), flt = 'all', term = '';
    var department = $('#rfDepartment');
    if (department) department.addEventListener('change', apply);
    var semSel = $('#rfSem'), sem = '', catSel = $('#rfCat'), cat = '', nameSel = $('#rfName'), fname = '';
    var ttSel = $('#rfTT'), tt = '';
    rows.forEach(function (r) { var s = r.querySelector('.rf-sub'); if (s) s.setAttribute('data-orig', s.textContent); });
    function esc(t) { return t.replace(/[&<>"]/g, function (c) { return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c]; }); }
    function mark(el) {                       /* highlight the search term in the subject / faculty line */
      var t = el.getAttribute('data-orig'), i = term ? t.toLowerCase().indexOf(term) : -1;
      el.innerHTML = i < 0 ? esc(t) : esc(t.slice(0, i)) + '<mark>' + esc(t.slice(i, i + term.length)) + '</mark>' + esc(t.slice(i + term.length));
    }
    var deleteForm = $('#rfDelete');
    function syncDeletion() {
      if (!deleteForm) return;
      var visible = 0, selected = 0;
      $$('input[form="rfDelete"]', rf).forEach(function (box) {
        box.disabled = box.closest('tr').hidden;
        if (box.disabled) box.checked = false;
        else visible++;
        if (box.checked) selected++;
      });
      var all = $('#rfDeleteAll'), button = $('button', deleteForm);
      all.disabled = !visible;
      all.checked = visible > 0 && visible === selected;
      all.indeterminate = selected > 0 && selected < visible;
      button.disabled = !selected;
      button.textContent = 'Delete selected (' + selected + ')';
      return selected;
    }
    if (deleteForm) {
      syncDeletion();
      var picks = $$('input[form="rfDelete"]', rf);
      picks.forEach(function (box) { box.addEventListener('change', syncDeletion); });
      $('#rfDeleteAll').addEventListener('change', function () {
        var checked = this.checked;
        picks.forEach(function (box) { box.checked = checked && !box.disabled; });
        syncDeletion();
      });
      deleteForm.addEventListener('submit', function (event) {
        event.preventDefault();
        var count = syncDeletion();
        if (count) ask('Delete selected forms?', 'Request one approval code for ' + count +
          ' selected form(s)? Responses will be preserved.', function () { deleteForm.submit(); });
      });
    }
    var syncTickets;
    var ticketForm = $('#rfTickets'), results = $('#rfResults');
    if (ticketForm) {
      var boxes = $$('input[form="rfTickets"]', rf);
      var allVisible = $('#rfSelectAll'), submitTicket = $('button', ticketForm);
      syncTickets = function () {
        boxes.forEach(function (box) {
          if (box.closest('tr').hidden) box.checked = false;
        });
        var selected = boxes.filter(function (box) { return box.checked; });
        var kind = selected.length ? selected[0].dataset.kind : '';
        var available = boxes.filter(function (box) {
          box.disabled = box.closest('tr').hidden || !!(kind && kind !== box.dataset.kind);
          return !box.disabled;
        });
        var mixed = available.some(function (box) { return box.dataset.kind !== available[0].dataset.kind; });
        allVisible.disabled = mixed || !available.length;
        allVisible.checked = !!selected.length && selected.length === available.length;
        allVisible.indeterminate = !!selected.length && !allVisible.checked;
        submitTicket.disabled = !selected.length;
        submitTicket.textContent = 'Raise ticket (' + selected.length + ')';
        $('#rfSelection').textContent = mixed ? 'Pick one form first to select others with the same status.'
          : kind ? selected.length + ' ' + kind + ' selected' : 'Select forms to request a change.';
      };
      allVisible.addEventListener('change', function () {
        boxes.forEach(function (box) { if (!box.disabled) box.checked = allVisible.checked; });
        syncTickets();
      });
      boxes.forEach(function (box) { box.addEventListener('change', syncTickets); });
      syncTickets();
    }
    function choseAll(select) {
      return select && select.selectedOptions[0] && select.selectedOptions[0].hasAttribute('data-all');
    }
    function matches(r) {
      return (!department || !department.value || r.dataset.department === department.value) &&
             (!sem || r.getAttribute('data-sem') === sem) &&
             (!tt || r.getAttribute('data-tt') === tt) &&
             (!cat || r.getAttribute('data-cat') === cat) &&
             (!fname || r.getAttribute('data-name') === fname) &&
             (!term || (r.getAttribute('data-q') || '').indexOf(term) > -1);
    }
    /* Timetable list offers only timetables that have forms under the other chosen filters. */
    var ttOptions = ttSel ? [].slice.call(ttSel.options, 1) : [];
    function syncTimetables() {
      if (!ttSel) return;
      var seen = {};
      rows.forEach(function (r) {
        if ((!department || !department.value || r.dataset.department === department.value) &&
            (!sem || r.getAttribute('data-sem') === sem) &&
            (!cat || r.getAttribute('data-cat') === cat) &&
            (!fname || r.getAttribute('data-name') === fname) &&
            (flt === 'all' || r.getAttribute('data-status') === flt)) seen[r.getAttribute('data-tt')] = 1;
      });
      if (tt && !seen[tt]) tt = '';
      ttOptions.forEach(function (o) { o.remove(); });
      ttOptions.forEach(function (o) { if (seen[o.value]) ttSel.appendChild(o); });
      ttSel.value = tt;
    }
    function apply() {                        /* status chip + semester + feedback form + form name + search together; counts follow the filters */
      syncTimetables();
      var counts = { all: 0, draft: 0, open: 0, closed: 0, archived: 0 }, shown = 0;
      rows.forEach(function (r) {
        var st = r.getAttribute('data-status'), m = matches(r);
        if (m) { counts.all++; if (counts[st] !== undefined) counts[st]++; }
        var vis = (!results || !results.hidden) && m && (flt === 'all' || st === flt);
        r.hidden = !vis; if (vis) shown++;
        var sub = r.querySelector('.rf-sub'); if (sub) mark(sub);
      });
      chips.forEach(function (c) { var k = c.getAttribute('data-flt'); c.textContent = c.getAttribute('data-lbl') + ' (' + counts[k] + ')'; });
      if (emptyMsg) {
        emptyMsg.hidden = shown > 0;
        emptyMsg.textContent = term ? 'No forms match \u201c' + qBox.value.trim() + '\u201d. Try an employee ID or a subject code or name.'
          : (sem || tt || cat || fname || (department && department.value)) ? 'No forms match these filters in this status.' : 'No forms in this status.';
      }
      syncDeletion();
      if (syncTickets) {
        ticketForm.style.display = shown ? '' : 'none';
        syncTickets();
      }
      if (qClr) qClr.hidden = !term;
    }
    chips.forEach(function (c) {
      c.addEventListener('click', function () {
        flt = c.getAttribute('data-flt');
        chips.forEach(function (x) { x.setAttribute('aria-pressed', x === c ? 'true' : 'false'); });
        apply();
      });
    });
    if (semSel) semSel.addEventListener('change', function () { sem = semSel.value; apply(); });
    /* Timetable narrows the list live, like Semester; it never gates the Apply button. */
    if (ttSel) ttSel.addEventListener('change', function () { tt = ttSel.value; apply(); });
    /* Form name list offers only names that exist for the chosen Feedback form (never an empty result). */
    function syncNames() {
      if (!nameSel) return;
      var seen = {}, names = [];
      rows.forEach(function (r) {
        var n = r.getAttribute('data-name');
        if (n && !seen[n] && (!cat || r.getAttribute('data-cat') === cat)) { seen[n] = 1; names.push(n); }
      });
      names.sort(function (a, b) { return a.toLowerCase() < b.toLowerCase() ? -1 : a.toLowerCase() > b.toLowerCase() ? 1 : 0; });
      if (fname && !seen[fname]) fname = '';
      var allNames = choseAll(nameSel);
      // Keep the initial prompt and any explicit All option when rebuilding the list.
      nameSel.options.length = nameSel.querySelector('[data-all]') ? 2 : 1;
      names.forEach(function (n) { var x = document.createElement('option'); x.value = n; x.textContent = n; nameSel.appendChild(x); });
      if (allNames) nameSel.selectedIndex = 1;
      else nameSel.value = fname;
    }
    var applyButton = $('#rfApply');
    function filtersChanged() {
      if (applyButton) {
        results.hidden = true;
        applyButton.disabled = !catSel.value || !nameSel.value;
      }
      apply();
    }
    if (catSel) catSel.addEventListener('change', function () {
      cat = choseAll(catSel) ? '' : catSel.value;
      syncNames();
      filtersChanged();
    });
    if (nameSel) nameSel.addEventListener('change', function () {
      fname = choseAll(nameSel) ? '' : nameSel.value;
      filtersChanged();
    });
    if (applyButton) {
      catSel.value = nameSel.value = '';
      filtersChanged();
      applyButton.addEventListener('click', function () {
        if (!catSel.value || !nameSel.value) return;
        results.hidden = false;
        apply();
      });
    }
    if (qBox) {
      qBox.addEventListener('input', function () { term = qBox.value.trim().toLowerCase(); apply(); });
      qBox.addEventListener('keydown', function (e) { if (e.key === 'Enter') e.preventDefault(); });
      qClr.addEventListener('click', function () { qBox.value = ''; term = ''; apply(); qBox.focus(); });
    }
    // Overview tickets use links and have no direct status or deadline actions.
    if (ticketForm || !$('#rfNo')) return;
    /* Close is allowed only before the deadline: a page left open past it disables the button
       (the server refuses too, and closes the form by itself). */
    function lateSweep() {
      rows.forEach(function (r) {
        var dl = r.getAttribute('data-deadline'), b = r.querySelector('[data-act=closed]');
        if (!b || !dl) return;
        var t = Date.parse(dl.length === 10 ? dl + 'T00:00:00Z' : (/[zZ]|[+-]\d\d:?\d\d$/.test(dl) ? dl : dl + 'Z'));
        if (isNaN(t) || t > Date.now()) return;
        b.disabled = true; b.removeAttribute('data-act');
        b.title = 'The deadline has passed. This form closes automatically.';
        var n = document.createElement('span'); n.className = 'rf-note rf-late';
        n.textContent = 'Deadline passed \u2014 closes automatically'; b.parentNode.appendChild(n);
      });
    }
    lateSweep(); setInterval(lateSweep, 30000);

    var ov = $('#rfOv'), pend = null;
    /* Like the deadline dialog: the page container sits below the sticky header, so a dialog left
       inside it is partly hidden behind the header. Attach it to <body> instead. */
    if (ov) document.body.appendChild(ov);
    var scopeBox = $('#rfScope'), scopeHint = $('#rfScopeH'), scopeMsg = null;
    function scopeVal() { var r = ov.querySelector('input[name=rfscope]:checked'); return r ? r.value : 'current'; }
    function scopeSync() {                    /* message follows the chosen option */
      if (!scopeMsg) return;
      var all = scopeVal() === 'phase';
      $('#rfMs').textContent = all ? scopeMsg.all : scopeMsg.one;
      scopeHint.hidden = !all;
      scopeHint.textContent = scopeMsg.hint;
    }
    function ask(title, msg, go, scope) {
      $('#rfMt').textContent = title; $('#rfMs').textContent = msg; pend = go; scopeMsg = null;
      if (scopeBox) {
        scopeBox.hidden = !scope; scopeHint.hidden = true;
        var first = ov.querySelector('input[name=rfscope][value=current]'); if (first) first.checked = true;
        if (scope) { $('#rfScopePh').textContent = scope.label; scopeMsg = { one: msg, hint: scope.hint, all: title + ' \u2014 all ' + scope.label + ' forms in this department, academic year and semester?' }; }
      }
      ov.classList.add('on'); $('#rfYes').focus();
    }
    $$('input[name=rfscope]', ov).forEach(function (r) { r.addEventListener('change', scopeSync); });
    function close() { ov.classList.remove('on'); pend = null; }
    $('#rfNo').addEventListener('click', close);
    ov.addEventListener('click', function (e) { if (e.target === ov) close(); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape') close(); });
    $('#rfYes').addEventListener('click', function () { var g = pend; close(); if (g) g(); });

    $$('[data-act]', rf).forEach(function (b) {
      b.addEventListener('click', function () {
        var st = b.getAttribute('data-act'), fid = b.getAttribute('data-fid');
        var label = b.textContent.trim(), ph = b.getAttribute('data-phase') || '';
        var reopen = b.hasAttribute('data-reopen');
        var scope = ((st === 'closed' || reopen) && ph) ? { label: b.getAttribute('data-phase-label') || ph,
          hint: reopen ? 'Only closed forms that are still before their deadline are reopened. Forms past their deadline need a new deadline first (Change deadline).'
                       : 'Only published forms before their deadline are closed. Drafts and closed forms are not changed.' } : null;
        var message = label + ' \u2014 ' + b.getAttribute('data-title') + '?';
        if (st === 'delete') message += ' Confirm to send a deletion approval code. Responses will be preserved.';
        ask(label, message, function () {
          var f = $('#rfStatusForm'), all = scope && scopeVal() === 'phase';
          f.action = b.getAttribute('data-url') || '/hod/forms/' + fid + '/status';
          $('#rfStatusVal').value = st; $('#rfStatusPhase').value = all ? 'phase' : 'current'; f.submit();
        }, scope);
      });
    });
    /* Change deadline: a small dialog. "This form only" posts to the form's own deadline route;
       "All Phase N forms" posts to the phase route. Dean department scope is checked on the server. */
    var dlOv = $('#rfDl'), dlForm = $('#rfDlForm'), dlIn = $('#rfDlIn');
    if (dlOv && dlForm && dlIn) {
      /* The page container is its own stacking layer (z-index 1), below the sticky header (z-index 50),
         so a dialog left inside it is partly hidden behind the header. Attach it to <body> instead. */
      document.body.appendChild(dlOv);
      var dlOne = '', dlStatus = '', dlHint = $('#rfDlH'), dlAllW = $('#rfDlAllW');
      var dlClose = function () { dlOv.classList.remove('on'); };
      var dlScope = function () { var r = dlForm.querySelector('input[name=scope]:checked'); return r ? r.value : 'current'; };
      var dlSync = function () {
        var all = dlScope() === 'phase';
        dlForm.action = dlOne;
        var msg = all ? 'Draft and published forms get the new deadline. Closed forms open again.'
          : (dlStatus === 'closed' ? 'This form is closed. Saving a new future deadline will open it again for students.' : '');
        dlHint.textContent = msg; dlHint.hidden = !msg;
      };
      $$('[data-dl]', rf).forEach(function (b) {
        b.addEventListener('click', function () {
          dlOne = b.getAttribute('data-dl'); dlStatus = b.getAttribute('data-status') || '';
          $('#rfDlS').textContent = b.getAttribute('data-title') || '';
          dlIn.value = b.getAttribute('data-val') || '';
          var ph = b.getAttribute('data-phase') || '';
          $('#rfDlPhase').value = ph;
          $('#rfDlPh').textContent = b.getAttribute('data-phase-label') || '';
          dlAllW.hidden = !ph;                       /* custom-named forms have no phase to apply to */
          dlForm.querySelector('input[name=scope][value=current]').checked = true;
          dlSync(); dlOv.classList.add('on'); dlIn.focus();
        });
      });
      $$('input[name=scope]', dlForm).forEach(function (r) { r.addEventListener('change', dlSync); });
      $('#rfDlNo').addEventListener('click', dlClose);
      dlOv.addEventListener('click', function (e) { if (e.target === dlOv) dlClose(); });
      document.addEventListener('keydown', function (e) { if (e.key === 'Escape') dlClose(); });
    }
  }

  initRecentForms();
  var recentPanel = $('#sec-recent');
  if (recentPanel) {
    var pendingScope;
    recentPanel.addEventListener('change', async function (event) {
      var field = event.target;
      if (field.id !== 'recentDepartment' && field.id !== 'recentSemester') return;
      var form = field.form;
      if (field.id === 'recentDepartment') form.elements.recent_semester_id.value = '';
      var url = new URL(form.action);
      url.search = new URLSearchParams(new FormData(form));
      url.searchParams.set('panel', 'recent');
      if (pendingScope) pendingScope.abort();
      var controller = new AbortController();
      pendingScope = controller;
      var content = $('#recentContent', recentPanel);
      var results = $('#rfResults', content);
      if (results) results.hidden = true;
      var controls = $$('#rfCat, #rfName, #rfApply', content);
      controls.forEach(function (el) { el.disabled = true; });
      var notice = $('#recentNotice', content);
      if (!notice) {
        notice = document.createElement('p');
        notice.id = 'recentNotice';
        notice.setAttribute('role', 'status');
        form.after(notice);
      }
      notice.textContent = 'Loading forms…';
      try {
        var response = await fetch(url, { signal: controller.signal, cache: 'no-store' });
        if (!response.ok || response.redirected) throw new Error('Unavailable');
        var doc = new DOMParser().parseFromString(await response.text(), 'text/html');
        var replacement = doc.getElementById('recentContent');
        if (!replacement) throw new Error('Missing forms');
        if (pendingScope !== controller) return;
        content.replaceWith(replacement);
        initRecentForms();
        if (document.activeElement === document.body) {
          var next = document.getElementById(field.id);
          if (next) next.focus({ preventScroll: true });
        }
      } catch (error) {
        if (pendingScope !== controller) return;
        notice.textContent = 'Could not load forms. ';
        var retry = document.createElement('button');
        retry.type = 'button';
        retry.className = 'btn btn-sm';
        retry.textContent = 'Retry';
        retry.onclick = function () { field.dispatchEvent(new Event('change', { bubbles: true })); };
        notice.appendChild(retry);
      }
    });
  }

  if (document.body.classList.contains('role-dean')) return;

  /* ---- score bands ---- */
  function initBands(root) {
    var btabs = $$('.band-tab', root), panels = $$('[data-band-panel]', root);
    btabs.forEach(function (tab) {
      tab.addEventListener('click', function (e) {
        e.preventDefault();
        e.stopPropagation();
        var open = tab.getAttribute('aria-expanded') !== 'true';
        btabs.forEach(function (t) {
          var selected = open && t === tab;
          t.classList.toggle('active', selected);
          t.setAttribute('aria-expanded', String(selected));
        });
        panels.forEach(function (p) {
          p.hidden = !open || p.dataset.bandPanel !== tab.dataset.band;
        });
      });
    });
    panels.forEach(function (p) {
      var all = $('.band-all', p); if (!all) return;
      var cbs = $$('.band-cb', p), msg = $('.band-message', p), subj = $('.band-subject', p),
          defM = msg.value, defS = subj.value, info = $('.band-count-sel', p);
      function upd() {
        var n = cbs.filter(function (c) { return c.checked; }).length;
        all.checked = cbs.length > 0 && n === cbs.length; all.indeterminate = n > 0 && n < cbs.length;
        info.textContent = n + ' of ' + cbs.length + ' with email selected';
      }
      all.addEventListener('change', function () { cbs.forEach(function (c) { c.checked = all.checked; }); upd(); });
      cbs.forEach(function (c) { c.addEventListener('change', upd); });
      $('.band-reset', p).addEventListener('click', function () { msg.value = defM; subj.value = defS; });
      upd();
    });
  }
  initBands(document);

  var bandSection = document.getElementById('sec-bands');
  if (bandSection) {
    var pendingFilter;
    var renderedSearch = location.search;
    async function loadFilter(url, control) {
      if (pendingFilter) pendingFilter.abort();
      var request = new AbortController();
      pendingFilter = request;
      bandSection.setAttribute('aria-busy', 'true');
      try {
        var response = await fetch(url, { signal: request.signal, credentials: 'same-origin' });
        if (!response.ok || response.redirected) throw new Error('Dashboard unavailable');
        var page = new DOMParser().parseFromString(await response.text(), 'text/html');
        if (request.signal.aborted) return;
        var next = page.getElementById('sec-bands');
        if (!next) throw new Error('Score bands unavailable');
        var restoreFocus = control && document.activeElement === control;
        bandSection.replaceChildren(...next.children);
        initBands(bandSection);
        if (control && url !== location.href) history.pushState(null, '', url);
        renderedSearch = location.search;
        if (restoreFocus) {
          var selected = document.getElementById(control.id);
          if (selected) selected.focus({ preventScroll: true });
        }
      } catch (error) {
        if (!request.signal.aborted) {
          if (url === location.href) location.reload();
          else location.assign(url);
        }
      } finally {
        if (request === pendingFilter) bandSection.removeAttribute('aria-busy');
      }
    }

    bandSection.addEventListener('change', function (e) {
      var sel = e.target.closest('.js-band-filter select');
      if (!sel) return;
      var form = sel.form, u = new URL(form.getAttribute('action'), location.href);
      new FormData(form).forEach(function (v, k) { if (v !== '') u.searchParams.set(k, v); });
      u.hash = 'bands';
      if (sel.name === 'semester_id' && !sel.value) u.searchParams.delete('timetable');
      loadFilter(u.href, sel);
    });
    window.addEventListener('popstate', function () {
      if (pendingFilter) pendingFilter.abort();
      if (location.search !== renderedSearch) loadFilter(location.href, null);
    });
  }

  /* ---- logo replay ---- */
  var w = document.getElementById('auLogo');
  if (w) {
    var replay = function () { var s = w.querySelector('svg'); w.replaceChild(s.cloneNode(true), s); };
    w.addEventListener('click', replay);
    w.addEventListener('keydown', function (e) { if (e.key === 'Enter' || e.key === ' ') { e.preventDefault(); replay(); } });
  }
})();
