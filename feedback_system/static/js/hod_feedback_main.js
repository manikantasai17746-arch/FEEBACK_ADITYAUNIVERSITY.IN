(function () {
  'use strict';
  var root = document.getElementById('hfCreate');
  if (!root) return;
  var A = function (n) { return root.getAttribute(n); };
  var apiSessions = A('data-api-sessions'), apiPreview = A('data-api-preview'), apiCreate = A('data-api-create');
  var qBase = A('data-api-qsets');                       // /hod/api/question-sets
  var qList = A('data-api-qsets-list');
  var overviewUrl = A('data-overview-url') || '/hod/', formsUrl = A('data-forms-url') || '/hod/#sec-recent';
  var preselect = parseInt(A('data-preselect'), 10) || null;
  // Department (one form = one department).  deptId is the shared ?branch_id= value, or null
  // for "All departments"; multiDept is false for a one-department HOD (nothing changes there).
  // The server re-checks every id, so this only drives what the screen offers.
  var deptId = parseInt(A('data-branch-id'), 10) || null;
  var multiDept = A('data-multi-dept') === '1';
  // Semester chosen on the Overview (?semester_id=): only its sections are offered.
  var onlySem = parseInt(new URLSearchParams(window.location.search).get('semester_id'), 10) || null;
  // One wizard for all three feedback types: 'main' (default), 'second' or 'lab'.
  // Second rows are keyed by second_faculty_assignments.id, Main and Lab rows by class_sessions.id.
  var kind = A('data-kind') || 'main';
  var COLS = { main: 5, second: 6, lab: 7 }[kind] || 5;
  var qsets = [], presets = {};
  try { qsets = JSON.parse(A('data-question-sets') || '[]'); } catch (e) { qsets = []; }
  try { presets = JSON.parse(A('data-presets') || '{}'); } catch (e) { presets = {}; }
  var csrf = (document.querySelector('meta[name="csrf-token"]') || {}).content || '';

  var rows = [];            // flat list of sections
  var selected = {};        // session_id -> row
  var mode = preselect ? 'single' : 'all';
  var activeSubject = null;
  var deadlines = {};
  var semSel = null;         // selected semester label (null = not chosen yet)
  var previews = [];
  var excluded = {};        // question index -> true (this form only)
  var allowExtras = !!$('hfExtraList');
  var extras = [];          // [{text, qtype}] (this form only)

  function $(id) { return document.getElementById(id); }
  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c]; });
  }
  // Round teacher photo beside the name; the photo route shows initials when none is uploaded.
  function facultyCell(name, code) {
    var img = code ? '<button type="button" class="hfc-photo-btn" data-name="' + esc(name) + '" aria-label="View photo of ' + esc(name) +
      '"><img class="hfc-photo" src="/employee-photo/' + encodeURIComponent(code) + '" alt=""></button>' : '';
    return '<span class="hfc-faculty">' + img + '<span>' + esc(name) + '</span></span>';
  }
  // Click a photo to see the full image; Close, Esc or a click outside closes it.
  document.addEventListener('click', function (e) {
    var btn = e.target.closest('.hfc-photo-btn'); if (!btn) return;
    var box = document.createElement('dialog');
    box.className = 'hfc-photo-view';
    box.setAttribute('aria-label', 'Photo of ' + btn.getAttribute('data-name'));
    box.innerHTML = '<img alt=""><p></p><button type="button" class="btn btn-primary" data-close>Close</button>';
    box.querySelector('img').src = btn.querySelector('img').src;
    box.querySelector('p').textContent = btn.getAttribute('data-name');
    box.addEventListener('click', function (ev) { if (ev.target === box || ev.target.hasAttribute('data-close')) box.close(); });
    box.addEventListener('close', function () { box.remove(); });
    document.body.appendChild(box); box.showModal();
  });
  // Subject name with its code in small text below; just the code when there is no name.
  function subjectCell(name, code) {
    return name && name !== code ? esc(name) + '<small class="hfc-code">' + esc(code) + '</small>' : esc(code);
  }
  function alertBox(msg, kind) {
    var el = $('hfAlert'); if (!el) return;
    if (!msg) { el.hidden = true; el.textContent = ''; return; }
    el.hidden = false; el.className = 'hf-alert' + (kind ? ' is-' + kind : ''); el.textContent = msg;
  }
  function goStep(n) {
    clearReviewError();
    root.querySelectorAll('.hf-step').forEach(function (b) {
      b.classList.toggle('is-active', String(b.getAttribute('data-step')) === String(n)); });
    root.querySelectorAll('.hf-panel').forEach(function (p) {
      var on = String(p.getAttribute('data-panel')) === String(n); p.hidden = !on; p.classList.toggle('is-active', on); });
    curStep = parseInt(n, 10) || 1; saveDraft();
    window.scrollTo({ top: 0, behavior: restoring ? 'auto' : 'smooth' });
  }
  function post(url, body) {
    return fetch(url, {
      method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'Accept': 'application/json',
                 'X-CSRF-Token': csrf, 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(body || {})
    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok && d.ok !== false, status: r.status, data: d }; }); });
  }
  function shortName(n) {
    var parts = String(n || '').trim().split(/\s+/).filter(function (w) { return !/^dr\.?$/i.test(w); });
    return (parts[0] || n || '').toUpperCase();
  }

  function withDept(url) {          // add ?branch_id= (the shared department) to a URL
    if (!deptId) return url;
    return url + (url.indexOf('?') === -1 ? '?' : '&') + 'branch_id=' + encodeURIComponent(deptId);
  }

  /* ---- Keep the place on refresh. The current step, the ticked sections and the choices made
     in Questions/Confirm are saved in this browser tab, and put back when the page is reloaded
     (refresh button or F5). Opening the page from a link always starts clean, so an old
     half-finished form never comes back by surprise. Nothing is sent to the server. ---- */
  var draftKey = 'ffDraft:' + A('data-owner') + ':' + overviewUrl + ':' + kind;
  var reviewKey = 'ffReview:' + A('data-owner') + ':' + overviewUrl;
  var curStep = 1, restoring = false, reviewing = false;
  function isReload() {
    try { var n = window.performance.getEntriesByType('navigation')[0]; return !!n && n.type === 'reload'; }
    catch (e) { return false; }
  }
  function store(key, value) {
    try { if (value === null) window.sessionStorage.removeItem(key); else window.sessionStorage.setItem(key, value); } catch (e) { /* storage blocked: refresh just starts over */ }
  }
  function clearDraft() { store(draftKey, null); }
  function saveDraft() {
    if (restoring || busy || reviewing) return;
    var ids = selectedIds();
    if (!ids.length) { clearDraft(); return; }
    var val = function (id) { var el = $(id); return el ? el.value : ''; };
    store(draftKey, JSON.stringify({
      v: 1, ids: ids, step: curStep, deptId: deptId, semSel: semSel, activeSubject: activeSubject,
      setId: curSet ? curSet.id : null, excluded: excluded, extras: extras,
      phase: val('hfPhase'), title: val('hfTitle'), deadline: val('hfDeadline'),
      instructions: val('hfInstructions'), auth: !!($('hfAuth') && $('hfAuth').checked) }));
  }
  var draft = null;
  if (isReload()) {
    try { draft = JSON.parse(window.sessionStorage.getItem(draftKey)); } catch (e) { draft = null; }
  } else {
    clearDraft(); store(reviewKey, null);
  }

  /* ------------------------------------------------------------------ Step 1 */
  function selectedIds() {       // in list order (not session-id order), so previews follow the table
    return rows.filter(function (r) { return selected[r.sid]; }).map(function (r) { return r.sid; });
  }
  function subjectsOf(list) {
    var m = {}, order = [];
    list.forEach(function (r) {
      if (!m[r.subject_code]) { m[r.subject_code] = { code: r.subject_code, name: r.subject_name, rows: [] }; order.push(r.subject_code); }
      m[r.subject_code].rows.push(r);
    });
    return order.map(function (c) { return m[c]; });
  }
  function baseRows() {
    if (mode === 'single') return rows.filter(function (r) { return r.sid === preselect; });
    if (onlySem) return rows.filter(function (r) { return r.term.split('-')[1] === String(onlySem); });
    return rows;
  }
  // With "All departments", the first ticked section locks the form to its department.
  function lockedRow() {
    var ids = selectedIds();
    return ids.length ? selected[ids[0]] : null;
  }
  function lockedBranch() { var r = lockedRow(); return r ? r.branch_id : null; }
  function isLockedOut(r) { var b = lockedBranch(); return b !== null && r.branch_id !== b; }
  function lockMessage() {
    var r = lockedRow(); if (!r) return '';
    return 'Locked to ' + r.branch + ': you picked a ' + r.branch + ' section first. Clear the selection to switch.';
  }
  // "Select all" only ever touches one department: the locked one, else the first visible row's.
  function selectablePool(vis) {
    var b = lockedBranch();
    if (b === null && vis.length) b = vis[0].branch_id;
    return vis.filter(function (r) { return r.branch_id === b; });
  }
  function visibleRows() {
    var q = ($('hfRowFilter').value || '').trim().toLowerCase();
    return activeRows().filter(function (r) {
      if (r.subject_code !== activeSubject) return false;
      if (!q) return true;
      return (r.section + ' ' + r.teacher_name + ' ' + r.emp + ' ' + (r.main_name || '') + ' ' + (r.main_emp || '')).toLowerCase().indexOf(q) !== -1;
    });
  }
  function semesterList() {
    var seen = {}, out = [];
    baseRows().forEach(function (r) {
      var k = r.semester || '';
      if (!seen[k]) { seen[k] = true; out.push(k); }
    });
    return out.sort(function (a, b) { return a.localeCompare(b, undefined, { numeric: true }); });
  }
  // Rows of the chosen semester only: the subject list, the table and select-all all use these.
  function activeRows() {
    return baseRows().filter(function (r) { return (r.semester || '') === (semSel || ''); });
  }
  function renderSemester() {
    var sel = $('hfSemSelect'); if (!sel) return;
    var list = semesterList();
    if (semSel === null || list.indexOf(semSel) === -1) semSel = list.length ? list[0] : '';
    sel.innerHTML = list.map(function (s) {
      return '<option value="' + esc(s) + '"' + (s === semSel ? ' selected' : '') + '>' + esc(s || 'No semester') + '</option>';
    }).join('') || (onlySem ? '<option>No sections in this semester</option>' : '');
    var codes = subjectsOf(activeRows()).map(function (c) { return c.code; });
    if (codes.indexOf(activeSubject) === -1) activeSubject = codes.length ? codes[0] : null;
  }
  // Rows a subject-level or select-all tick may touch: the department already locked
  // (else the first row's), exactly like "Select all" for sections.
  function subjectPool(list) {
    var b = lockedBranch();
    if (b === null && list.length) b = list[0].branch_id;
    return list.filter(function (r) { return r.branch_id === b; });
  }
  function setRows(list, on) {
    list.forEach(function (r) { if (on) selected[r.sid] = r; else delete selected[r.sid]; });
  }
  function renderSubjects() {
    var q = ($('hfSubjectSearch').value || '').trim().toLowerCase();
    var html = '';
    subjectsOf(activeRows()).forEach(function (s) {
      if (q && (s.code + ' ' + s.name).toLowerCase().indexOf(q) === -1) return;
      var pool = subjectPool(s.rows);
      var nOn = pool.filter(function (r) { return selected[r.sid]; }).length;
      var n = s.rows.filter(function (r) { return selected[r.sid]; }).length;
      html += '<div class=\"hfc-subj-wrap\">' +
        '<input type=\"checkbox\" class=\"hfc-subj-cb\" data-code=\"' + esc(s.code) + '\"' + (pool.length && nOn === pool.length ? ' checked' : '') +
        (pool.length ? '' : ' disabled') + ' aria-label=\"Select all sections of ' + esc(s.code) + '\">' +
        '<button type=\"button\" class=\"hfc-subj' + (s.code === activeSubject ? ' is-active' : '') + '\" data-code=\"' + esc(s.code) + '\">' +
        '<span><strong>' + esc(s.code) + '</strong><small>' + esc(s.name) +
        (s.rows[0] && s.rows[0].semester ? ' · ' + esc(s.rows[0].semester) : '') + '</small></span>' +
        (n ? '<span class=\"hfc-badge\">' + n + '</span>' : '') + '</button></div>';
    });
    $('hfSubjectList').innerHTML = html || '<p class=\"sub\">No subjects.</p>';
    $('hfSubjectList').querySelectorAll('.hfc-subj-cb').forEach(function (cb) {
      var code = cb.getAttribute('data-code');
      var s = subjectsOf(activeRows()).filter(function (x) { return x.code === code; })[0];
      if (s) { var pool = subjectPool(s.rows); var nOn = pool.filter(function (r) { return selected[r.sid]; }).length;
        cb.indeterminate = nOn > 0 && nOn < pool.length; }
      cb.addEventListener('change', function () {
        if (!s) return;
        var p = subjectPool(s.rows);
        setRows(p, cb.checked);
        renderAll();
      });
    });
    $('hfSubjectList').querySelectorAll('.hfc-subj').forEach(function (b) {
      b.addEventListener('click', function () { activeSubject = b.getAttribute('data-code'); renderAll(); });
    });
    var all = subjectPool(activeRows()), allOn = all.length && all.every(function (r) { return selected[r.sid]; });
    var btn = $('hfSelectAllSubjects');
    if (btn) { btn.textContent = allOn ? 'Unselect all subjects' : 'Select all subjects'; btn.disabled = !all.length; }
  }
  function secLabel(r) {
    return esc(r.section) + (r.semester ? ' <small>' + esc(r.semester) + '</small>' : '');
  }
  function renderRows() {
    var vis = visibleRows(), tb = $('hfRows');
    var elig = vis.reduce(function (a, r) { return a + (r.eligible || 0); }, 0);
    $('hfCount').textContent = vis.length + ' section' + (vis.length === 1 ? '' : 's') + ' · ' + elig + ' eligible';
    var pool = selectablePool(vis);
    var allOn = pool.length && pool.every(function (r) { return selected[r.sid]; });
    $('hfToggleAll').textContent = allOn ? 'Unselect all' : 'Select all';
    $('hfToggleAll').disabled = !vis.length;
    if (!vis.length) { tb.innerHTML = '<tr><td colspan="' + COLS + '" class="sub">No sections match.</td></tr>'; return; }
    function person(name, emp) { return '<strong>' + esc(name) + '</strong>' + (emp ? ' <small>(' + esc(emp) + ')</small>' : ''); }
    tb.innerHTML = vis.map(function (r) {
      var on = !!selected[r.sid], cells;
      var live = r.live ? ' <span class="hfc-live">' + r.live + ' live</span>' : '';
      if (kind === 'second') {
        cells = '<td>' + person(r.main_name, r.main_emp) + '</td><td>' + person(r.teacher_name, r.emp) + live +
          (r.labOnly ? '<small class="hfc-code">Second Faculty · Lab questions only (L)</small>' : '') + '</td>' +
          '<td>' + secLabel(r) + '</td><td>' + esc(r.branch) + '</td><td><strong>' + (r.eligible || 0) + '</strong></td>';
      } else if (kind === 'lab') {
        cells = '<td>' + person(r.main_name, r.main_emp) + '</td>' +
          '<td>' + (r.labOnly ? 'Theory Faculty · Lab questions only (L)' : r.lab_separate ? person(r.teacher_name, r.emp) : '<span class="sub">Theory faculty lab teaching</span>') + '</td>' +
          '<td>' + secLabel(r) + (multiDept ? ' <small>' + esc(r.branch) + '</small>' : '') + '</td><td>' + esc(r.room || '—') + '</td><td><strong>' + (r.eligible || 0) + '</strong></td>' +
          '<td>' + (r.live ? '<span class="hfc-live">' + r.live + ' open</span>' : '<span class="hfc-tag">none</span>') + '</td>';
      } else {
        cells = '<td>' + person(r.teacher_name, r.emp) + live + '</td>' +
          '<td>' + secLabel(r) + '</td><td>' + esc(r.branch) + '</td><td><strong>' + (r.eligible || 0) + '</strong></td>';
      }
      var locked = !on && isLockedOut(r);
      return '<tr class="' + (on ? 'is-on' : '') + (locked ? ' is-locked' : '') + '" data-sid="' + r.sid + '"' +
        (locked ? ' title="' + esc(lockMessage()) + '" aria-disabled="true"' : '') +
        '><td><input type="checkbox" data-sid="' + r.sid + '"' + (on ? ' checked' : '') + (locked ? ' disabled' : '') + ' aria-label="Select ' + esc(r.teacher_name) + ' ' + esc(r.section) + '"></td>' + cells + '</tr>';
    }).join('');
    tb.querySelectorAll('tr[data-sid]').forEach(function (tr) {
      tr.addEventListener('click', function (e) {
        if (tr.classList.contains('is-locked')) return;
        var sid = parseInt(tr.getAttribute('data-sid'), 10);
        var cb = tr.querySelector('input'); if (e.target !== cb) cb.checked = !cb.checked;
        toggle(sid, cb.checked);
      });
    });
  }
  function toggle(sid, on) {
    var r = rows.filter(function (x) { return x.sid === sid; })[0];
    if (!r) return;
    if (on && isLockedOut(r)) { renderAll(); return; }     // another department's section: not allowed
    if (on) selected[sid] = r; else delete selected[sid];
    renderAll();
  }
  function renderSelection() {
    var ids = selectedIds();
    var students = ids.reduce(function (a, id) { return a + (selected[id].eligible || 0); }, 0);
    $('hfSelCount').textContent = ids.length;
    $('hfSelMeta').textContent = ids.length === 1 ? 'section · ' + students + ' students' :
      'sections · ' + students + ' eligible across sections (counted per section)';
    var box = $('hfChips');
    if (!ids.length) { box.innerHTML = '<span class="sub">Nothing selected yet</span>'; }
    else {
      box.innerHTML = ids.map(function (id) {
        var r = selected[id];
        return '<span class="hfc-chip">' + esc(r.section) + ' · ' + esc(shortName(r.teacher_name)) +
          ' <button type="button" data-rm="' + id + '" aria-label="Remove">×</button></span>';
      }).join('');
      box.querySelectorAll('[data-rm]').forEach(function (b) {
        b.addEventListener('click', function () { toggle(parseInt(b.getAttribute('data-rm'), 10), false); });
      });
    }
    $('hfToPreview').disabled = !ids.length;
  }
  function renderBanner() {
    var b = $('hfBanner');
    if (mode !== 'single') { b.hidden = true; return; }
    var r = rows.filter(function (x) { return x.sid === preselect; })[0];
    if (!r) { b.hidden = true; return; }
    b.hidden = false;
    $('hfBannerText').innerHTML = 'Creating feedback for <strong>' + esc(r.teacher_name) + '</strong> only · ' +
      esc(r.subject_code) + ' · Section ' + esc(r.section) + '.';
  }
  function renderLock() {
    var n = $('hfLockNote'); if (!n) return;
    var msg = (!deptId && multiDept) ? lockMessage() : '';
    n.hidden = !msg; n.textContent = msg;
  }
  function renderAll() { renderBanner(); renderSemester(); renderSubjects(); renderRows(); renderSelection(); renderLock(); }

  function loadSessions() {
    alertBox('Loading sessions…', 'loading');
    var wanted = deptId;            // ignore a slow answer if the department changed meanwhile
    fetch(withDept(apiSessions), { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.json(); }).then(function (data) {
        if (wanted !== deptId) return;
        if (!data.ok) { alertBox(data.error || 'Could not load sessions.', 'error'); return; }
        alertBox('');
        deadlines = data.deadlines || {};
        rows = [];
        (data.subjects || []).forEach(function (sub) {
          if (kind === 'second') {
            (sub.assignments || []).forEach(function (a) {
              rows.push({ sid: a.assignment_id, labOnly: a.course_type === 'L', subject_code: sub.subject_code, subject_name: sub.subject_name,
                teacher_name: a.second_name || a.second_emp_code || '', emp: a.second_emp_code || '',
                main_name: a.main_name || '', main_emp: a.main_emp_code || '',
                section: a.section_code, branch: a.branch_code, branch_id: a.branch_id, room: a.room || '',
                eligible: a.eligible_count || 0, live: a.live_forms || 0, term: a.academic_year_id + "-" + a.semester_id, semester: a.semester_label || '' });
            });
          } else if (kind === 'lab') {
            (sub.sessions || []).forEach(function (s) {
              var separate = !!s.lab_teacher_name;
              rows.push({ sid: s.session_id, labOnly: s.course_type === 'L', subject_code: sub.subject_code, subject_name: sub.subject_name,
                teacher_name: s.lab_teacher_name || s.teacher_name || '', emp: s.lab_emp_code || s.teacher_emp_code || '',
                lab_separate: separate, main_name: s.teacher_name || '', main_emp: s.teacher_emp_code || '',
                section: s.section_code, branch: s.branch_code, branch_id: s.branch_id, room: s.room || '',
                eligible: s.eligible_count || 0, live: s.live_lab_forms || 0, term: s.academic_year_id + "-" + s.semester_id, semester: s.semester_label || '' });
            });
          } else {
            (sub.teachers || []).forEach(function (t) {
              (t.sections || []).forEach(function (s) {
                rows.push({ sid: s.session_id, subject_code: sub.subject_code, subject_name: sub.subject_name,
                  teacher_name: t.teacher_name, emp: t.teacher_emp_code || '', section: s.section_code,
                  branch: s.branch_code, branch_id: s.branch_id, eligible: s.eligible_count || 0, live: s.live_main_forms || 0, term: s.academic_year_id + "-" + s.semester_id, semester: s.semester_label || '' });
              });
            });
          }
        });
        var pre = preselect && rows.filter(function (r) { return r.sid === preselect; })[0];
        if (preselect && !pre) { mode = 'all'; preselect = null; }
        if (pre) { selected[pre.sid] = pre; activeSubject = pre.subject_code; semSel = pre.semester || ''; }
        else if (baseRows().length) { activeSubject = baseRows()[0].subject_code; }
        renderAll();
        restoreDraft();
      }).catch(function () { alertBox('Network error while loading sessions.', 'error'); });
  }

  $('hfShowAll').addEventListener('click', function () {
    mode = 'all'; selected = {};
    renderAll();
  });
  /* Department block (only on the page when the HOD has more than one department). */
  var deptSel = $('hfDeptSel');
  if (deptSel) deptSel.addEventListener('change', function () {
    deptId = parseInt(deptSel.value, 10) || null;      // new shared value
    // Changing department clears the selection and starts again from step 1.
    selected = {}; previews = []; preselect = null; mode = 'all'; activeSubject = null; semSel = null; onlySem = null;
    $('hfRowFilter').value = ''; $('hfSubjectSearch').value = '';
    var opt = deptSel.options[deptSel.selectedIndex], hint = $('hfDeptHint');
    if (hint) hint.textContent = deptId
      ? 'Forms you create here are for ' + (opt.getAttribute('data-code') || '') + ' only.'
      : (hint.getAttribute('data-all') || '');
    try {                                              // keep the URL (and links) on the shared value
      var u = new URL(window.location.href);
      u.searchParams.delete('session_id'); u.searchParams.delete('assignment_id');
      u.searchParams.delete('semester_id');    // another department: the Overview semester no longer applies
      if (deptId) u.searchParams.set('branch_id', deptId); else u.searchParams.delete('branch_id');
      window.history.replaceState(null, '', u.pathname + u.search + u.hash);
      root.querySelectorAll('a[data-dept-link]').forEach(function (a) {
        var l = new URL(a.getAttribute('href'), window.location.origin);
        l.searchParams.delete('semester_id');
        if (deptId) l.searchParams.set('branch_id', deptId); else l.searchParams.delete('branch_id');
        a.setAttribute('href', l.pathname + l.search);
      });
    } catch (e) { /* older browser: the select still works, only the address bar is not updated */ }
    goStep(1); alertBox('');
    rows = []; renderAll();
    loadSessions();
  });
  $('hfSelectAllSubjects').addEventListener('click', function () {
    var pool = subjectPool(activeRows());
    var allOn = pool.length && pool.every(function (r) { return selected[r.sid]; });
    setRows(pool, !allOn);
    renderAll();
  });
  $('hfToggleAll').addEventListener('click', function () {
    var pool = selectablePool(visibleRows());
    var allOn = pool.length && pool.every(function (r) { return selected[r.sid]; });
    pool.forEach(function (r) { if (allOn) delete selected[r.sid]; else selected[r.sid] = r; });
    renderAll();
  });
  $('hfClear').addEventListener('click', function () { selected = {}; renderAll(); });
  $('hfRowFilter').addEventListener('input', renderRows);
  $('hfSubjectSearch').addEventListener('input', renderSubjects);
  if ($('hfSemSelect')) $('hfSemSelect').addEventListener('change', function () {
    semSel = this.value; activeSubject = null; renderAll();
  });

  /* ------------------------------------------------------------------ Step 2 */
  function roleSuffix(p) {
    if (kind === 'second' && p.course_type === 'L') return ' · Second Faculty (Lab questions only)';
    if (kind === 'lab' && p.course_type === 'L') return ' · Theory Faculty (Lab questions only)';
    return '';
  }
  function loadPreview(done) {
    var ids = selectedIds(); if (!ids.length) return;
    alertBox('Loading eligible students…', 'loading');
    var idParam = kind === 'second' ? 'assignment_id' : 'session_id';
    var q = ids.map(function (id) { return idParam + '=' + encodeURIComponent(id); }).join('&');
    fetch(apiPreview + '?' + q + (deptId ? '&branch_id=' + encodeURIComponent(deptId) : ''), { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (!d.ok) { alertBox(d.error || 'Preview failed.', 'error'); return; }
        // Keep Skip available when preview fails; remove it only after a valid preview.
        var skipLink = document.querySelector('.hf-skip'); if (skipLink) skipLink.remove();
        alertBox(''); previews = d.previews || [];
        configureLabQuestions();
        // Same order as the ids we sent; fill labels from the selected row if the API omits them.
        previews.forEach(function (p, i) {
          var r = selected[ids[i]] || {};
          if (!p.teacher_name) p.teacher_name = p.faculty_name || r.teacher_name || '';
          if (!p.section_code) p.section_code = r.section || '';
        });
        $('hfPreview').innerHTML = previews.map(function (p) {
          var all = p.students || [];
          return '<div class="hf-preview-block"><h3>' + esc(p.subject_code) + ' · Section ' + esc(p.section_code || '') + ' · ' + esc((p.teacher_name || '') + roleSuffix(p)) + '</h3>' +
            '<p class="sub">' + (p.eligible_count || 0) + ' eligible student(s)' + '</p><div class="hf-student-list">' +
            (all.map(function (st) {
              var nm = st.name && st.name !== st.roll ? ' — ' + esc(st.name) : '';
              return '<div><strong>' + esc(st.roll) + '</strong>' + nm + '</div>'; }).join('') ||
              '<div class="sub">No eligible students.</div>') + '</div></div>';
        }).join('') || '<p class="sub">No data.</p>';
        if (typeof done === 'function') done(); else goStep(2);
      }).catch(function () { restoring = false; alertBox('Network error while loading preview.', 'error'); });
  }
  $('hfToPreview').addEventListener('click', function () {
    loadPreview();
  });
  $('hfGoBottom').addEventListener('click', function () {
    $('hfPreviewActions').scrollIntoView({ behavior: 'smooth', block: 'end' });
  });
  $('hfToQuestions').addEventListener('click', function () { fillQuestionSets(); syncDeadline(); goStep(3); });

  /* ------------------------------------------------------------------ Step 3 */
  var curSet = null;
  function setLabel(s) { return s.name + (s.shared ? ' (shared)' : '') + (s.customised ? ' (customised)' : ''); }
  var labOnlySelection = false, labSet = null;
  function configureLabQuestions() {
    if (kind !== 'second') return;
    var labRows = previews.filter(function (p) { return p.course_type === 'L'; });
    labOnlySelection = labRows.length > 0 && labRows.length === previews.length;
    $('hfRegularQuestions').hidden = labOnlySelection;
    var box = $('hfLabQuestions');
    box.hidden = !labRows.length;
    labSet = null;
    if (!labRows.length) return;
    var step = inBatch && readSteps().lab;
    var opts = step ? step.payload : {};
    labSet = JSON.parse(A('data-lab-sets') || '[]').find(function (s) {
      return opts.question_set_id ? String(s.id) === String(opts.question_set_id) :
        (s.base_key || s.id) === 'shared-lab';
    });
    if (!labSet) { box.textContent = 'Lab questions unavailable. Revisit the Lab step.'; return; }
    var questions = labSet.questions.filter(function (q, i) {
      return (opts.exclude_questions || []).indexOf(i) === -1;
    }).concat(opts.extra_questions || []);
    box.innerHTML = '<strong>Second Faculty · Lab questions only (L)</strong><p>' +
      labRows.map(function (p) { return esc(p.subject_code + ' · ' + p.teacher_name + ' (' + p.faculty_emp_code + ')'); }).join('<br>') +
      '</p><p>' + esc(setLabel(labSet)) + (step ? ' · From the Lab step' : ' · Default Lab set') +
      '</p><ol>' + questions.map(function (q) { return '<li>' + esc(q.text) + '</li>'; }).join('') + '</ol>' +
      (labOnlySelection ? '' : '<p>The question set and edits below apply only to other courses.</p>');
  }
  function questionLabel() {
    if (labOnlySelection) return 'Lab only · ' + setLabel(labSet);
    return setLabel(curSet) + (labSet ? ' · L courses use ' + setLabel(labSet) : '');
  }
  function fillQuestionSets() {
    configureLabQuestions();
    var sel = $('hfQSet');
    // Nothing is picked by default: the HOD chooses the question set explicitly.
    if (curSet && qsets.indexOf(curSet) === -1) curSet = null;
    var placeholder = '<option value=""' + (curSet ? '' : ' selected') + ' disabled>Select a question set…</option>';
    sel.innerHTML = qsets.length ? placeholder + qsets.map(function (s, i) {
      if (s.is_common && !s.questions.length && s !== curSet) return '';
      return '<option value="' + i + '"' + (s === curSet ? ' selected' : '') + '>' + esc(setLabel(s)) + '</option>';
    }).join('') : '<option value="">No question sets available</option>';
    showQPreview();
  }
  function showQPreview() {
    var box = $('hfQPreview');
    if (!curSet) { box.innerHTML = '<p class="sub">Select a question set to see its questions.</p>'; return; }
    var qs = curSet.questions || [];
    if (!qs.length) { box.innerHTML = '<p class="sub">No questions in this set.</p>'; return; }
    var used = qs.filter(function (q, i) { return !excluded[i]; }).length;
    box.innerHTML = '<div class="hfc-qhead"><strong>' + used + ' of ' + qs.length + ' question(s) used in this form</strong>' +
      '<small>Use the trash icon to leave a question out of <em>this form only</em>. The question set itself is not changed and other forms are not affected.</small></div><ol>' +
      qs.map(function (q, i) {
        return '<li class="' + (excluded[i] ? 'is-out' : '') + '"><span>' + (i + 1) + '. ' + esc(q.text) + '</span>' +
          '<button type="button" class="hfc-trash" data-q="' + i + '" aria-label="' + (excluded[i] ? 'Add back' : 'Leave out') + '">' + (excluded[i] ? '↺' : '🗑') + '</button></li>';
      }).join('') + '</ol>';
    box.querySelectorAll('[data-q]').forEach(function (b) {
      b.addEventListener('click', function () {
        var i = parseInt(b.getAttribute('data-q'), 10);
        if (excluded[i]) delete excluded[i];
        else {
          var left = qs.filter(function (q, k) { return !excluded[k]; }).length + extras.length;
          if (left <= 1) { alertBox('A form needs at least one question.', 'error'); return; }
          excluded[i] = true;
        }
        alertBox(''); showQPreview();
      });
    });
  }
  $('hfQSet').addEventListener('change', function () {
    curSet = qsets[parseInt($('hfQSet').value, 10)] || null; excluded = {}; showQPreview();
  });
  function renderExtras() {
    if (!allowExtras) return;
    $('hfExtraEmpty').hidden = extras.length > 0;
    $('hfExtraList').innerHTML = extras.map(function (x, i) {
      return '<div class="hfc-extrarow"><span class="hfc-tag">' + (x.qtype === 'text' ? 'Written' : 'Rating') + '</span>' +
        '<input type="text" maxlength="1000" data-x="' + i + '" value="' + esc(x.text) + '" placeholder="Type the question">' +
        '<button type="button" class="hfc-trash" data-xr="' + i + '" aria-label="Remove">🗑</button></div>';
    }).join('');
    $('hfExtraList').querySelectorAll('[data-x]').forEach(function (inp) {
      inp.addEventListener('input', function () { extras[parseInt(inp.getAttribute('data-x'), 10)].text = inp.value; });
    });
    $('hfExtraList').querySelectorAll('[data-xr]').forEach(function (b) {
      b.addEventListener('click', function () { extras.splice(parseInt(b.getAttribute('data-xr'), 10), 1); renderExtras(); });
    });
  }
  if (allowExtras) $('hfAddRating').addEventListener('click', function () { extras.push({ text: '', qtype: 'rating' }); renderExtras(); });
  if (allowExtras) $('hfAddText').addEventListener('click', function () { extras.push({ text: '', qtype: 'text' }); renderExtras(); });
  function syncDeadline() {
    var input = $('hfDeadline');
    var phase = $('hfPhase').value;
    if (phase === 'custom') phase = $('hfTitle').value.toLowerCase().replace(/\s/g, '');
    var values = new Set(selectedIds().map(function (id) {
      return deadlines[selected[id].term + '-' + phase] || '';
    }));
    var mixed = values.size > 1;
    var fixed = mixed ? '' : Array.from(values)[0];
    if (input.readOnly || fixed || mixed) input.value = fixed || '';
    input.readOnly = !!fixed || mixed;
    $('hfToConfirm').disabled = mixed;
    document.querySelector('label[for="hfDeadline"] span').textContent = mixed
      ? 'Select one semester at a time when Dean deadlines differ.'
      : fixed ? '(set by Dean, India time)' : '(required)';
  }
  $('hfPhase').addEventListener('change', syncDeadline);
  $('hfTitle').addEventListener('input', syncDeadline);
  $('hfPhase').addEventListener('change', function () { $('hfTitle').hidden = $('hfPhase').value !== 'custom'; });

  // Short, readable reason for the publish summary.
  function plainReason(msg) {
    if (/already exists/i.test(msg || '')) return 'already has a draft or open form';
    return msg || 'could not be published';
  }
  // "Lab Faculty: 5 already has a draft or open form · Theory Faculty: 9 ..." (one entry per reason).
  function summarizeProblems(list) {
    var counts = {}, order = [];
    list.forEach(function (p) {
      var key = p.cat + ' — ' + p.msg;
      if (!counts[key]) { counts[key] = 0; order.push(key); }
      counts[key]++;
    });
    return order.map(function (key) { return counts[key] + ' × ' + key; }).join(' · ');
  }

  function formName() {
    var p = $('hfPhase').value;
    if (p === 'custom') return ($('hfTitle').value || '').trim() || 'Default title (faculty and subject)';
    return p === 'phase2' ? 'Phase 2' : 'Phase 1';
  }
  function cleanExtras() { return extras.filter(function (x) { return (x.text || '').trim(); }); }
  function clearReviewError() {
    var error = $('hfReviewError');
    error.hidden = true;
    error.textContent = '';
  }
  function reviewError(message) {
    alertBox('');
    var error = $('hfReviewError');
    error.hidden = false;
    error.textContent = message;
    error.parentElement.scrollIntoView({ block: 'nearest' });
  }
  $('hfPhase').addEventListener('change', clearReviewError);
  $('hfQSet').addEventListener('change', clearReviewError);
  $('hfToConfirm').addEventListener('click', function () {
    if (!$('hfPhase').value) { reviewError('Choose a form name.'); return; }
    if (kind === 'second' && !$('hfLabQuestions').hidden && !labSet) {
      reviewError('Revisit the Lab step to choose Lab questions.'); return;
    }
    if (!labOnlySelection && !curSet) { reviewError('Choose a question set.'); return; }
    var kept = labOnlySelection || curSet.questions.some(function (_, i) { return !excluded[i]; }) || cleanExtras().length;
    if (!kept) { reviewError('A form needs at least one question.'); return; }
    alertBox('');
    var total = 0;
    var html = '<p><strong>' + selectedIds().length + '</strong> section(s) selected.</p>' +
      '<div class="hfc-table-wrap"><table class="hfc-table"><thead><tr><th>S.No</th><th>Faculty</th><th>Subject name</th>' +
      '<th>Section</th><th>Eligible students</th></tr></thead><tbody>';
    previews.forEach(function (p, i) {
      total += p.eligible_count || 0;
      html += '<tr><td>' + (i + 1) + '</td><td>' + facultyCell((p.teacher_name || '') + roleSuffix(p), p.faculty_emp_code) + '</td><td>' + subjectCell(p.subject_name, p.subject_code) +
        '</td><td>' + esc(p.section_code || '') + '</td><td>' + (p.eligible_count || 0) + '</td></tr>'; });
    html += '<tr><td colspan="4"><strong>Total</strong></td><td><strong>' + total + '</strong></td></tr></tbody></table></div>';
    html += '<p>Question set: <strong>' + esc(questionLabel()) + '</strong></p>' +
      '<p>Form name: <strong>' + esc(formName()) + '</strong></p>' +
      '<p>Deadline: <strong>' + esc(($('hfDeadline').value || '').replace('T', ' ') || 'None') + '</strong></p>' +
      '<p>Authenticator-app code: <strong>' + ($('hfAuth').checked ? 'Required before students open or submit' : 'Not required') + '</strong></p>' +
      (allowExtras ? '<p>Extra questions: <strong>' + (labOnlySelection ? 'From Lab set' : cleanExtras().length || 'None') + '</strong></p>' : '');
    $('hfSummary').innerHTML = html; goStep(4);
  });
  // NB: not `data-back` — app.js turns every [data-back] element into a history.back() button.
  root.querySelectorAll('[data-hf-back]').forEach(function (b) {
    b.addEventListener('click', function () { goStep(b.getAttribute('data-hf-back')); });
  });
  root.querySelectorAll('.hf-step').forEach(function (b) {
    b.addEventListener('click', function () {
      var n = parseInt(b.getAttribute('data-step'), 10);
      if (n === 1) goStep(1);
      else if (n === 2 && previews.length) goStep(2);
      else if (n === 3 && previews.length) { fillQuestionSets(); syncDeadline(); goStep(3); }
      else if (n === 4 && previews.length && (curSet || labOnlySelection)) $('hfToConfirm').click();
    });
  });

  /* ------------------------------------------------------------------ Step 4 */
  var busy = false;
  // While a create/publish request runs, the Publish button itself shows "Publishing…" with a
  // spinner, the other Confirm buttons are locked, and a note says not to click again.
  var publishNote = null;
  function setBusyUi(on, publish, count) {
    var pubBtn = $('hfPublish');
    if (!pubBtn) return;
    var row = pubBtn.parentNode;
    if (!publishNote) {
      publishNote = document.createElement('p');
      publishNote.id = 'hfPublishNote'; publishNote.className = 'hf-publish-note';
      publishNote.setAttribute('role', 'status'); publishNote.setAttribute('aria-live', 'polite');
      publishNote.hidden = true;
      row.parentNode.insertBefore(publishNote, row.nextSibling);
    }
    if (pubBtn.getAttribute('data-label') === null) pubBtn.setAttribute('data-label', pubBtn.textContent);
    row.querySelectorAll('button').forEach(function (b) {
      if (b === pubBtn) return;
      b.disabled = on;
    });
    pubBtn.classList.toggle('is-working', on);
    pubBtn.setAttribute('aria-busy', on ? 'true' : 'false');
    pubBtn.innerHTML = '';
    if (on) { var sp = document.createElement('span'); sp.className = 'hf-spin'; pubBtn.appendChild(sp); }
    pubBtn.appendChild(document.createTextNode(on ? ' Publishing…' : pubBtn.getAttribute('data-label')));
    publishNote.hidden = !on;
    publishNote.textContent = on ? ('Publishing ' + count + ' form' + (count === 1 ? '' : 's') +
      '. Please wait and do not click again or close this page.') : '';
  }
  window.addEventListener('pageshow', function (e) { if (e.persisted) { busy = false; setBusyUi(false, true, 0); } });
  // Every form is published as soon as it is created (a deadline is required).
  function submitCreate() {
    if (busy) return;
    var ids = selectedIds(); if (!ids.length) { alertBox('Select at least one section.', 'error'); return; }
    if (!labOnlySelection && !curSet) { alertBox('Choose a question set.', 'error'); return; }
    var deadline = ($('hfDeadline').value || '').trim();
    if (!deadline) { alertBox('Set a deadline in the Questions step before publishing.', 'error'); return; }
    if (!inBatch) { busy = true; setBusyUi(true, true, ids.length); }
    if (!inBatch) alertBox('Publishing…', 'loading');
    var phase = $('hfPhase').value;
    var payload = {
      question_set_id: labOnlySelection ? null : curSet.id,
      exclude_questions: labOnlySelection ? [] : Object.keys(excluded).map(Number),
      extra_questions: labOnlySelection ? [] : cleanExtras(),
      phase: phase === 'custom' ? '' : phase,
      title: phase === 'custom' ? ($('hfTitle').value || '').trim() : '',
      instructions: $('hfInstructions').value || '',
      deadline_at: deadline,
      auth_required: !!$('hfAuth').checked,
      publish: true
    };
    if (kind === 'second') payload.assignment_ids = ids; else payload.session_ids = ids;
    if (deptId) payload.branch_id = deptId;
    if (inBatch) {               // nothing is sent yet: remember this step and move on
      var steps = readSteps();
      steps[kind] = { payload: payload, set: questionLabel(), name: formName(), deadline: deadline,
        rows: previews.map(function (p, i) {
          return { id: ids[i], faculty: (p.teacher_name || '') + roleSuffix(p), emp: p.faculty_emp_code || '', subject: p.subject_code, subjectName: p.subject_name || '', section: p.section_code || '', eligible: p.eligible_count || 0 }; }) };
      if (!writeSteps(steps)) { alertBox('Your browser is blocking temporary storage. Allow it, or open this page in a normal window.', 'error'); return; }
      clearDraft();
      if (kind === 'second') showReview(); else goNext();
      return;
    }
    post(apiCreate, payload).then(function (res) {
      busy = false; var d = res.data;
      if (!d.ok) { setBusyUi(false, true, 0); alertBox(d.error || ((d.errors && d.errors[0] && d.errors[0].error) || 'Create failed.'), 'error'); return; }
      var n = (d.created || []).length, errs = d.errors || [];
      if (errs.length) {
        setBusyUi(false, true, 0);
        alertBox(n + ' form(s) published; ' + errs.length + ' failed: ' + errs[0].error, 'error');
        return;
      }
      // Success: stay locked until the next page opens, so a second click cannot repeat it.
      busy = true; clearDraft();
      alertBox(n + ' form(s) published.', 'ok');
      window.setTimeout(function () { window.location.href = withDept(overviewUrl); }, 700);
    }).catch(function () { busy = false; setBusyUi(false, true, 0); alertBox('Network error while creating forms.', 'error'); });
  }
  $('hfPublish').addEventListener('click', function () { submitCreate(); });

  /* ------------------------------------------------------------- Edit sets modal */
  var modal = $('hfModal'), activeSet = null, saveTimers = [];
  // HODs no longer edit question sets (the dialog is not on the page); they add extra
  // questions to a form instead.  The dialog code below only wires up when it exists.
  // The page content sits in a stacking context below the site header; the dialog must
  // live on <body> so its backdrop dims the header too.
  if (modal) document.body.appendChild(modal);
  function isPhase(s) { return !!(s.shared || s.base_key); }
  function openModal() {
    activeSet = curSet || qsets[0] || null;
    modal.hidden = false; document.body.classList.add('hfc-lock'); renderModal();
  }
  function closeModal() {
    modal.hidden = true; document.body.classList.remove('hfc-lock');
    excluded = {}; fillQuestionSets();
  }
  if ($('hfEditSets')) $('hfEditSets').addEventListener('click', openModal);
  if (modal) {
    $('hfModalDone').addEventListener('click', closeModal);
    $('hfModalX').addEventListener('click', closeModal);
    modal.addEventListener('click', function (e) { if (e.target === modal) closeModal(); });
    document.addEventListener('keydown', function (e) { if (e.key === 'Escape' && !modal.hidden) closeModal(); });
  }

  function renderModal() {
    var phase = qsets.filter(isPhase), mine = qsets.filter(function (s) { return !isPhase(s); });
    function btn(s) {
      return '<button type="button" class="hfc-setbtn' + (s === activeSet ? ' is-active' : '') + '" data-i="' + qsets.indexOf(s) + '"><span>' + esc(setLabel(s)) +
        '</span><small>' + (s.questions || []).length + ' Q</small></button>';
    }
    $('hfSetNav').innerHTML = '<div class="hfc-cap">Shared question sets</div>' + phase.map(btn).join('') +
      '<div class="hfc-cap">My sets</div>' + mine.map(btn).join('') +
      '<button type="button" class="btn btn-primary hfc-wide" id="hfNewSet">+ New set</button>';
    $('hfSetNav').querySelectorAll('.hfc-setbtn').forEach(function (b) {
      b.addEventListener('click', function () { activeSet = qsets[parseInt(b.getAttribute('data-i'), 10)]; renderModal(); });
    });
    $('hfNewSet').addEventListener('click', newSet);
    renderEditor();
  }
  function status(text, cls) {
    var el = $('hfSetStatus'); if (!el) return;
    el.textContent = text; el.className = 'hfc-status' + (cls ? ' is-' + cls : '');
  }
  function ensureEditable(s) {          // phase sets become the HOD's own copy on first edit
    if (s.shared && !s.customised) {
      return post(qBase.replace(/\/?$/, '') + '/customise-shared', { key: s.id }).then(function (res) {
        if (!res.ok) { status('⚠ ' + (((res.data.errors || [])[0]) || 'Could not edit this set'), 'err'); return false; }
        s.base_key = s.id; s.id = res.data.id; s.shared = false; s.customised = true; return true;
      });
    }
    return Promise.resolve(true);
  }
  function scheduleSave(s) {
    status('Saving…', '');
    clearTimeout(saveTimers[0]);
    saveTimers[0] = setTimeout(function () {
      ensureEditable(s).then(function (ok) {
        if (!ok) return;
        post(qBase + '/' + s.id + '/questions', { questions: s.questions }).then(function (res) {
          if (res.ok) status('✔ Saved automatically', 'ok'); else status('⚠ Not saved — ' + (((res.data.errors || [])[0]) || 'try again'), 'err');
        }).catch(function () { status('⚠ Not saved — check your connection', 'err'); });
      });
    }, 500);
  }
  function renderEditor() {
    var s = activeSet, host = $('hfSetEditor');
    if (!s) { host.innerHTML = '<p class="sub">No sets yet. Use “+ New set”.</p>'; return; }
    // The form picker offers both versions. Never save the admin version over a private copy.
    if (s.shared && qsets.some(function (item) { return item.base_key === s.id; })) {
      host.innerHTML = '<p class="sub">This is the published university set. To edit your copy, select the customised version.</p>' +
        '<ol>' + s.questions.map(function (q) { return '<li>' + esc(q.text) + '</li>'; }).join('') + '</ol>';
      return;
    }
    var scale = (presets.five_point && presets.five_point.label) || '';
    var head = isPhase(s)
      ? '<div class="hfc-sethead"><h3>' + esc(s.name) + '</h3><span class="hfc-tagpill">Shared phase set</span></div>' +
        '<p class="sub">Editing a shared phase set changes it for your department only. Other HODs\' sets are never changed, and you can Reset to default at any time. Forms already created keep their questions.</p>'
      : '<div class="hfc-sethead"><input type="text" id="hfSetName" maxlength="80" value="' + esc(s.name) + '" aria-label="Set name"><span class="hfc-tagpill">Created by you</span></div>' +
        '<p class="sub">This set is private to you. Add, edit, reorder or remove questions.</p>';
    var qs = s.questions || [];
    var list = qs.map(function (q, i) {
      var isText = q.qtype === 'text';
      return '<div class="hfc-qrow"><span class="hfc-qn">' + (i + 1) + '</span><div class="hfc-qbody">' +
        '<div class="hfc-qline"><input type="text" data-t="' + i + '" value="' + esc(q.text) + '" placeholder="Type the question">' +
        '<button type="button" class="hfc-ic" data-up="' + i + '"' + (i === 0 ? ' disabled' : '') + ' aria-label="Move up">↑</button>' +
        '<button type="button" class="hfc-ic" data-dn="' + i + '"' + (i === qs.length - 1 ? ' disabled' : '') + ' aria-label="Move down">↓</button>' +
        '<button type="button" class="hfc-ic hfc-del" data-del="' + i + '" aria-label="Delete question">🗑</button></div>' +
        '<div class="hfc-qline2"><select data-ty="' + i + '"><option value="rating"' + (isText ? '' : ' selected') + '>Rating (1 to 5)</option>' +
        '<option value="text"' + (isText ? ' selected' : '') + '>Written / suggestion</option></select>' +
        '<label><input type="checkbox" data-rq="' + i + '"' + (q.is_required ? ' checked' : '') + '> Required</label></div>' +
        '<div class="hfc-hint">' + (isText ? 'Free-text answer' : '5-point scale: ' + esc(scale)) + '</div></div></div>';
    }).join('');
    var foot = '<button type="button" class="btn hfc-outline" id="hfDup">Duplicate set</button>' +
      (isPhase(s) ? '<button type="button" class="btn hfc-outline" id="hfReset">Reset to default</button>'
                  : '<button type="button" class="btn hfc-danger" id="hfDelSet">Delete set</button>');
    host.innerHTML = head + '<div id="hfSetList">' + list + '</div>' +
      '<div class="hfc-addrow"><button type="button" class="btn hfc-outline" id="hfQAdd">+ Add question</button>' +
      '<button type="button" class="btn hfc-outline" id="hfQAddText">+ Add written/suggestion question</button>' +
      '<span id="hfSetStatus" class="hfc-status"></span></div><div class="hfc-foot">' + foot + '</div>';

    host.querySelectorAll('[data-t]').forEach(function (el) {
      el.addEventListener('input', function () { s.questions[parseInt(el.getAttribute('data-t'), 10)].text = el.value; scheduleSave(s); });
    });
    host.querySelectorAll('[data-ty]').forEach(function (el) {
      el.addEventListener('change', function () {
        var q = s.questions[parseInt(el.getAttribute('data-ty'), 10)];
        q.qtype = el.value;
        q.options = el.value === 'rating' ? ((presets.five_point || {}).options || []).map(function (o) { return { label: o.label, value: o.value }; }) : [];
        if (el.value === 'text') q.is_required = false;
        scheduleSave(s); renderEditor();
      });
    });
    host.querySelectorAll('[data-rq]').forEach(function (el) {
      el.addEventListener('change', function () { s.questions[parseInt(el.getAttribute('data-rq'), 10)].is_required = el.checked; scheduleSave(s); });
    });
    function move(i, d) { var a = s.questions, j = i + d; if (j < 0 || j >= a.length) return; var t = a[i]; a[i] = a[j]; a[j] = t; scheduleSave(s); renderEditor(); }
    host.querySelectorAll('[data-up]').forEach(function (el) { el.addEventListener('click', function () { move(parseInt(el.getAttribute('data-up'), 10), -1); }); });
    host.querySelectorAll('[data-dn]').forEach(function (el) { el.addEventListener('click', function () { move(parseInt(el.getAttribute('data-dn'), 10), 1); }); });
    host.querySelectorAll('[data-del]').forEach(function (el) {
      el.addEventListener('click', function () { s.questions.splice(parseInt(el.getAttribute('data-del'), 10), 1); scheduleSave(s); renderModalKeep(); });
    });
    function add(type) {
      s.questions.push({ text: '', qtype: type, is_required: type === 'rating',
        options: type === 'rating' ? ((presets.five_point || {}).options || []).map(function (o) { return { label: o.label, value: o.value }; }) : [] });
      renderModalKeep();
      var inputs = host.querySelectorAll('[data-t]'); if (inputs.length) inputs[inputs.length - 1].focus();
    }
    $('hfQAdd').addEventListener('click', function () { add('rating'); });
    $('hfQAddText').addEventListener('click', function () { add('text'); });
    $('hfDup').addEventListener('click', function () { duplicate(s); });
    var nm = $('hfSetName');
    if (nm) {
      nm.addEventListener('change', function () {
        post(qBase + '/' + s.id + '/rename', { name: nm.value }).then(function (res) {
          if (res.ok) { s.name = nm.value.replace(/\s+/g, ' ').trim(); renderModal(); status('✔ Saved automatically', 'ok'); }
          else { status('⚠ ' + (((res.data.errors || [])[0]) || 'Could not rename'), 'err'); nm.value = s.name; }
        });
      });
    }
    if ($('hfDelSet')) $('hfDelSet').addEventListener('click', function () { removeSet(s); });
    if ($('hfReset')) $('hfReset').addEventListener('click', function () { resetSet(s); });
    if (s._focusName && nm) { nm.focus(); nm.select(); s._focusName = false; }
  }
  function renderModalKeep() { renderModal(); }
  function uniqueName(base) {
    var names = qsets.map(function (x) { return x.name.toLowerCase(); }), n = base, i = 2;
    while (names.indexOf(n.toLowerCase()) !== -1) { n = base + ' ' + i; i++; }
    return n;
  }
  function blankQ() {
    return { text: '', qtype: 'rating', is_required: true,
      options: ((presets.five_point || {}).options || []).map(function (o) { return { label: o.label, value: o.value }; }) };
  }
  function createSet(name, questions, focusName) {
    return post(qBase, { name: name }).then(function (res) {
      if (!res.ok) { alertBox(((res.data.errors || [])[0]) || 'Could not create the set.', 'error'); return; }
      var s = { id: res.data.id, name: name, is_common: false, base_key: null, shared: false, customised: false, questions: questions, _focusName: !!focusName };
      qsets.push(s); activeSet = s; renderModal();
      post(qBase + '/' + s.id + '/questions', { questions: questions });
    });
  }
  function newSet() { createSet(uniqueName('New question set'), [blankQ()], true); }
  function duplicate(s) {
    var copy = JSON.parse(JSON.stringify(s.questions || []));
    createSet(uniqueName('Copy of ' + s.name), copy, true);
  }
  function removeSet(s) {
    if (!window.confirm('Delete the set “' + s.name + '”? Forms already created keep their questions.')) return;
    post(qBase + '/' + s.id + '/delete', {}).then(function (res) {
      if (!res.ok) { status('⚠ ' + (((res.data.errors || [])[0]) || 'Could not delete'), 'err'); return; }
      qsets.splice(qsets.indexOf(s), 1);
      if (curSet === s) curSet = null;
      activeSet = qsets[0] || null; renderModal();
    });
  }
  function resetSet(s) {
    if (!s.customised) { status('This phase set is already the default.', ''); return; }
    if (!window.confirm('Reset “' + s.name + '” to the default questions? Your edits to this set will be discarded.')) return;
    post(qBase + '/reset-shared', { key: s.base_key }).then(function (res) {
      if (!res.ok) { status('⚠ ' + (((res.data.errors || [])[0]) || 'Could not reset'), 'err'); return; }
      var key = s.base_key, wasCur = curSet === s;
      fetch(qList, { credentials: 'same-origin', headers: { 'Accept': 'application/json' } })
        .then(function (r) { return r.json(); }).then(function (d) {
          if (!d.ok) return;
          qsets.length = 0; (d.sets || []).forEach(function (x) { qsets.push(x); });
          activeSet = qsets.filter(function (x) { return x.id === key; })[0] || qsets[0] || null;
          if (wasCur) curSet = activeSet; else curSet = qsets.indexOf(curSet) === -1 ? null : curSet;
          renderModal();
        });
    });
  }

  /* ---- Guided run: Theory -> Lab -> Second (?batch=1). Selections stay in this browser tab;
     nothing is created until Publish all on the final preview. ---- */
  var params = new URLSearchParams(window.location.search);
  var inBatch = params.get('batch') === '1';
  var KINDS = ['main', 'lab', 'second'];
  var names = { main: 'Theory Faculty', lab: 'Lab Faculty', second: 'Second Faculty' };
  var storeKey = 'ffBatch:' + A('data-owner') + ':' + overviewUrl;
  function readSteps() {
    try {
      var steps = JSON.parse(window.sessionStorage.getItem(storeKey)) || {};
      if (!allowExtras) KINDS.forEach(function (kind) {
        if (steps[kind]) steps[kind].payload.extra_questions = [];
      });
      return steps;
    } catch (e) { return {}; }
  }
  function writeSteps(s) {
    try { window.sessionStorage.setItem(storeKey, JSON.stringify(s)); return true; } catch (e) { return false; }
  }
  function stepUrl(path) {
    var u = new URL(window.location.href);
    u.pathname = u.pathname.replace('/' + kind + '/create', path);
    u.searchParams.delete('session_id'); u.searchParams.delete('assignment_id'); u.searchParams.delete('start');
    return u.pathname + u.search;
  }
  function goNext() { window.location.href = stepUrl(kind === 'main' ? '/lab/create' : '/second/create'); }
  function formCount(s) {
    return KINDS.reduce(function (n, k) { return n + (s[k] ? s[k].rows.length : 0); }, 0);
  }

  var timingKey = reviewKey + ':secondsPerForm';
  function estimatedSeconds(count) {
    // Rough first-run allowance. Use observed time from a successful batch thereafter.
    var rate;
    try { rate = Number(window.sessionStorage.getItem(timingKey)); } catch (_) {}
    return rate > 0 && isFinite(rate) ? Math.max(1, Math.ceil(rate * count)) : 3 + count;
  }
  function duration(seconds) {
    return seconds < 60 ? seconds + 's' : Math.floor(seconds / 60) + 'm ' + (seconds % 60) + 's';
  }

  function showReview() {
    var steps = readSteps(), total = formCount(steps), box = $('hfReview');
    if (!box) {
      box = document.createElement('section');
      box.id = 'hfReview'; box.className = 'hf-panel hfc-card';
      root.appendChild(box);
    }
    var html = '<div style="display:flex;flex-wrap:wrap;gap:12px;align-items:center;justify-content:space-between">' +
      '<h2 class="hfc-h" style="margin:0">Preview of all forms (' + total + ')</h2>' +
      (total ? '<button type="button" class="btn btn-primary" id="hfPreviewPdf">Download preview (PDF)</button>' : '') + '</div>';
    KINDS.forEach(function (k) {
      var st = steps[k];
      html += '<h3>' + names[k] + '</h3>';
      if (!st) { html += '<p class="sub">Skipped. No forms.</p>'; return; }
      html += '<p class="sub">' + esc(st.name) + ' · ' + esc(st.set) + ' · Deadline ' + esc(st.deadline.replace('T', ' ')) + '</p>' +
        '<div class="hfc-table-wrap"><table class="hfc-table"><thead><tr><th>Faculty</th><th>Subject</th><th>Section</th><th>Eligible</th></tr></thead><tbody>' +
        st.rows.map(function (r) {
          return '<tr><td>' + facultyCell(r.faculty, r.emp) + '</td><td>' + subjectCell(r.subjectName, r.subject) + '</td><td>' + esc(r.section) + '</td><td>' + r.eligible + '</td></tr>';
        }).join('') + '</tbody></table></div>';
    });
    html += '<div class="hf-panel-actions"><a class="btn btn-primary" href="' + esc(stepUrl('/main/create')) + '">Change selections</a>' +
      '<button type="button" class="btn btn-primary" id="hfPublishAll"' + (total ? '' : ' disabled') + '>Publish all ' + total + ' forms</button></div>' +
      '<p class="hf-publish-note" id="hfAllNote"' + (total ? '' : ' hidden') + '>' +
      'Estimated publishing time: about ' + duration(estimatedSeconds(total)) +
      '. Student emails are sent separately.</p>';
    box.innerHTML = html;
    root.querySelectorAll('.hf-panel').forEach(function (p) { p.hidden = p !== box; });
    box.classList.add('is-active'); store(reviewKey, '1'); reviewing = true; clearDraft();
    var nav = root.querySelector('.hf-steps'); if (nav) nav.hidden = true;
    var skipLink = document.querySelector('.hf-skip'); if (skipLink) skipLink.remove();   // nothing left to skip
    alertBox('');
    $('hfPublishAll').addEventListener('click', publishAll);
    var pdfBtn = $('hfPreviewPdf');
    if (pdfBtn) pdfBtn.addEventListener('click', downloadPreview);
    window.scrollTo(0, 0);
  }

  function downloadPreview() {
    var steps = readSteps(), btn = $('hfPreviewPdf');
    var groups = KINDS.map(function (k) {
      var st = steps[k];
      return { title: names[k], rows: st ? st.rows : [],
        info: st ? st.name + ' - ' + st.set + ' - Deadline ' + st.deadline.replace('T', ' ') : 'Skipped. No forms.' };
    });
    btn.disabled = true;
    fetch(stepUrl('/batch/api/preview-pdf'), { method: 'POST', credentials: 'same-origin',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf, 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify({ groups: groups }) })
      .then(function (r) { if (!r.ok) throw new Error(); return r.blob(); })
      .then(function (blob) {
        var a = document.createElement('a');
        a.href = URL.createObjectURL(blob); a.download = 'feedback-forms-preview.pdf';
        document.body.appendChild(a); a.click(); a.remove();
        window.setTimeout(function () { URL.revokeObjectURL(a.href); }, 1000);
        btn.disabled = false;
      }).catch(function () { btn.disabled = false; alertBox('Could not create the PDF. Please try again.', 'error'); });
  }

  function publishAll() {
    if (busy) return;
    var steps = readSteps(), payloads = {}, btn = $('hfPublishAll');
    KINDS.forEach(function (k) { if (steps[k]) payloads[k] = steps[k].payload; });
    busy = true; btn.disabled = true; btn.textContent = 'Publishing…'; $('hfAllNote').hidden = false;
    var started = performance.now(), count = formCount(steps), estimate = estimatedSeconds(count);
    function tick() {
      var elapsed = Math.floor((performance.now() - started) / 1000);
      var remaining = estimate - elapsed;
      $('hfAllNote').textContent = (remaining > 0 ? 'About ' + duration(remaining) + ' remaining.' :
        'Taking longer than estimated. ' + duration(elapsed) + ' elapsed.') + ' Please keep this page open.';
    }
    tick();
    var timer = window.setInterval(tick, 1000);
    function stop(msg) {
      window.clearInterval(timer);
      busy = false; btn.disabled = false; btn.textContent = 'Publish all ' + formCount(readSteps()) + ' forms';
      $('hfAllNote').hidden = true; alertBox(msg, 'error'); window.scrollTo(0, 0);
    }
    post(stepUrl('/batch/api/create-publish'), { steps: payloads }).then(function (res) {
      window.clearInterval(timer);
      var d = res.data;
      var queued = d.mail && d.mail.status === 'queued';
      if (queued) window.dispatchEvent(new Event('opening-mail-queued'));
      if (!d.results) { stop(d.error || 'Publishing failed.'); return; }
      var done = 0, problems = [];
      Object.keys(d.results).forEach(function (k) {
        var r = d.results[k];
        var made = r.created.map(function (c) { return c.session_id || c.assignment_id; });
        done += made.length;
        if (r.error) problems.push({ cat: names[k], msg: plainReason(r.error) });
        r.errors.forEach(function (e) { problems.push({ cat: names[k], msg: plainReason(e.error) }); });
        // Keep only what was not published, so a retry cannot create a form twice.
        var idKey = k === 'second' ? 'assignment_ids' : 'session_ids';
        steps[k].rows = steps[k].rows.filter(function (row) { return made.indexOf(row.id) === -1; });
        steps[k].payload[idKey] = steps[k].rows.map(function (row) { return row.id; });
        if (!steps[k].rows.length) delete steps[k];
      });
      writeSteps(steps);
      if (problems.length) {
        showReview();
        busy = false;
        alertBox((done ? done + ' form(s) published. ' : 'No forms were published. ') +
          'Not published: ' + summarizeProblems(problems), 'error');
        return;
      }
      if (done === count && done > 0) store(timingKey, String((performance.now() - started) / 1000 / done));
      $('hfAllNote').hidden = true;
      store(reviewKey, null);
      alertBox(done + ' form(s) published.' + (queued ? ' Student emails queued.' : ''), 'ok');
      window.setTimeout(function () { window.location.href = withDept(overviewUrl); }, 900);
    }).catch(function () {
      stop('Connection problem. Check the overview before publishing again; some forms may already be published.');
    });
  }

  if (inBatch) {
    if (params.get('start') === '1') {
      writeSteps({});
      window.history.replaceState(null, '', stepUrl('/' + kind + '/create'));
    }
    var last = kind === 'second';
    if (last && isReload() && window.sessionStorage.getItem(reviewKey) === '1' && formCount(readSteps())) { draft = null; showReview(); }
    // Coming back through "Change selections": put this form's earlier choices back.
    var kept = !draft && !reviewing && readSteps()[kind];
    if (kept) draft = draftFromStep(kept.payload);
    $('hfPublish').textContent = last ? 'Preview all forms' : 'Next: ' + (kind === 'main' ? 'Lab Faculty' : 'Second Faculty');
    var bar = document.createElement('p');
    bar.className = 'sub';
    bar.appendChild(document.createTextNode('Step ' + (KINDS.indexOf(kind) + 1) + ' of 3: ' + names[kind] +
      '. Nothing is published until you press Publish all on the final preview. '));
    var skip = document.createElement('a');
    skip.className = 'hf-skip';
    // A real link, so the site's loading screen (the university logo) shows while it opens.
    skip.href = last ? '#' : stepUrl(kind === 'main' ? '/lab/create' : '/second/create');
    skip.textContent = last ? 'Skip Second Faculty and preview all forms' : 'Skip this form';
    skip.addEventListener('click', function (e) {
      if (busy) { e.preventDefault(); return; }
      var steps = readSteps(); delete steps[kind]; writeSteps(steps);
      if (last) { e.preventDefault(); e.stopPropagation(); showReview(); }
    });
    if (!reviewing) bar.appendChild(skip);      // a refresh can land straight on the preview
    $('hfAlert').parentNode.insertBefore(bar, $('hfAlert'));
  }

  function draftFromStep(p) {
    var off = {};
    (p.exclude_questions || []).forEach(function (i) { off[i] = true; });
    return { v: 1, ids: p.assignment_ids || p.session_ids || [], step: 4, deptId: deptId,
      setId: p.question_set_id, excluded: off, extras: p.extra_questions || [],
      phase: p.phase || 'custom', title: p.title || '', deadline: p.deadline_at || '',
      instructions: p.instructions || '', auth: !!p.auth_required };
  }

  /* Put the wizard back where it was before a refresh (see "Keep the place on refresh"). */
  function restoreDraft() {
    var d = draft; draft = null;
    if (!d || d.v !== 1 || (d.deptId || null) !== (deptId || null)) return;
    var picked = (d.ids || []).map(function (id) { return rows.filter(function (r) { return r.sid === id; })[0]; });
    if (!picked.length || picked.some(function (r) { return !r; })) return;     // the list changed: start clean
    restoring = true;
    picked.forEach(function (r) { selected[r.sid] = r; });
    semSel = d.semSel !== undefined ? d.semSel : picked[0].semester || '';
    activeSubject = rows.some(function (r) { return r.subject_code === d.activeSubject; }) ? d.activeSubject : picked[0].subject_code;
    renderAll();
    if (d.step < 2) { restoring = false; saveDraft(); return; }
    loadPreview(function () {
      var phaseEl = $('hfPhase');
      if (d.phase && phaseEl.querySelector('option[value="' + d.phase + '"]')) phaseEl.value = d.phase;
      $('hfTitle').value = d.title || ''; $('hfTitle').hidden = phaseEl.value !== 'custom';
      $('hfInstructions').value = d.instructions || ''; $('hfAuth').checked = !!d.auth;
      extras = allowExtras && Array.isArray(d.extras) ? d.extras : []; renderExtras();
      curSet = qsets.filter(function (x) { return x.id === d.setId; })[0] || null;
      excluded = d.excluded || {};
      fillQuestionSets(); syncDeadline();
      if (!$('hfDeadline').readOnly && d.deadline) $('hfDeadline').value = d.deadline;
      var step = d.step;
      if (step >= 3 && !curSet && !labOnlySelection) step = 3;
      if (step >= 4 && (curSet || labOnlySelection)) { $('hfToConfirm').click(); if (curStep !== 4) goStep(3); }
      else if (step >= 3) { goStep(3); }
      else { goStep(2); }
      restoring = false; saveDraft();
    });
  }
  // Save after every click or edit inside the wizard (after the page's own handlers have run).
  var saveSoon = function () { window.setTimeout(saveDraft, 0); };
  root.addEventListener('click', saveSoon);
  root.addEventListener('input', saveSoon);
  root.addEventListener('change', saveSoon);

  renderExtras();
  loadSessions();
})();
