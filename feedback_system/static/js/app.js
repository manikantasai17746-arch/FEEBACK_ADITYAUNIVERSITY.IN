/* Faculty Feedback System - front-end behaviour */

/* ---------- Auto-submit a 6-digit code as soon as the sixth digit is typed ---------- */
(function () {
  'use strict';
  var inputs = document.querySelectorAll('input[data-autosubmit]');
  Array.prototype.forEach.call(inputs, function (input) {
    var sent = false;
    input.addEventListener('input', function () {
      var digits = (input.value || '').replace(/\D/g, '').slice(0, 6);   // digits only, also on paste
      if (digits !== input.value) input.value = digits;
      if (digits.length < 6) sent = false;
      if (digits.length === 6 && !sent && input.form) {
        sent = true;                                                       // never submit twice
        if (input.form.requestSubmit) input.form.requestSubmit(); else input.form.submit();
      }
    });
    // Coming back with the Back button restores the page: allow a fresh attempt.
    window.addEventListener('pageshow', function (e) { if (e.persisted) sent = false; });
  });
})();

/* ---------- Live countdown for "Please wait N seconds before asking for another code." ---------- */
(function () {
  'use strict';
  var re = /^Please wait (\d+) seconds? before asking for another code\.$/;
  var nodes = document.querySelectorAll('.flashes .flash');
  Array.prototype.forEach.call(nodes, function (el) {
    var m = re.exec((el.textContent || '').trim());
    if (!m) return;
    // Work from a deadline, not a tick count, so a throttled background tab stays correct.
    var end = Date.now() + parseInt(m[1], 10) * 1000;
    var timer = setInterval(function () {
      var left = Math.ceil((end - Date.now()) / 1000);
      if (left <= 0) {
        clearInterval(timer);
        el.textContent = 'You can ask for a new code now.';
        el.className = 'flash flash-success';
        return;
      }
      el.textContent = 'Please wait ' + left + (left === 1 ? ' second' : ' seconds') +
        ' before asking for another code.';
    }, 250);
  });
})();

(function () {
  'use strict';
  var csrf = (document.querySelector('meta[name=csrf-token]') || {}).content || '';

  /* ---------- "Please wait" busy overlay (blur + spinner) ---------- */
  var busyEl = null;
  window.FFBusy = {
    show: function (msg) {
      if (!busyEl) {
        busyEl = document.createElement('div');
        busyEl.className = 'busy-overlay';
        busyEl.setAttribute('role', 'alert');
        busyEl.setAttribute('aria-live', 'assertive');
        busyEl.innerHTML = '<div class="busy-box"><div class="busy-spinner"></div>' +
          '<div class="busy-msg"></div><div class="busy-sub">Please wait, do not close or refresh this page.</div></div>';
        document.body.appendChild(busyEl);
      }
      busyEl.querySelector('.busy-msg').textContent = msg || 'Working…';
      busyEl.classList.add('on');
    },
    hide: function () { if (busyEl) busyEl.classList.remove('on'); }
  };
  // Back/forward cache can restore a page with the overlay still showing.
  window.addEventListener('pageshow', function (e) { if (e.persisted) window.FFBusy.hide(); });
  // Any form that changes a form's status (Publish / Close / Archive) from the Forms list.
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f || !f.action || !/\/forms\/\d+\/status/.test(f.action)) return;
    var st = f.querySelector('[name=status]');
    var v = st ? st.value : '';
    window.FFBusy.show(v === 'open' ? 'Publishing form…' : 'Updating form…');
  });

  // HOD "Email PDF" buttons: show the blur + spinner while the mail is being sent.
  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f || !f.action || !/\/hod\/pending\/\d+\/email/.test(f.action)) return;
    var all = f.querySelector('[name=all]');
    window.FFBusy.show(all ? 'Sending emails to teachers…' : 'Sending email…');
  });

  /* ---------- generic back button ---------- */
  document.addEventListener('click', function (e) {
    var b = e.target.closest('[data-back]');
    if (b) {
      var href = b.getAttribute('href');
      if (!href || href === '#' || href === '') {
        e.preventDefault();
        if (history.length > 1) history.back();
        else window.location.href = '/';
      }
    }
  });

  /* ---------- auto-dismiss success flashes ---------- */
  document.querySelectorAll('.flash-success').forEach(function (el) {
    setTimeout(function () { el.style.transition = 'opacity .5s'; el.style.opacity = '0';
      setTimeout(function () { el.remove(); }, 500); }, 4000);
  });

  /* ---------- client-side table filter + empty state ---------- */
  document.querySelectorAll('[data-table-filter]').forEach(function (input) {
    var table = document.querySelector(input.getAttribute('data-table-filter'));
    if (!table) return;
    input.addEventListener('input', function () {
      var q = input.value.toLowerCase().trim();
      var shown = 0;
      table.querySelectorAll('tbody tr').forEach(function (tr) {
        var match = tr.textContent.toLowerCase().indexOf(q) !== -1;
        tr.style.display = match ? '' : 'none';
        if (match) shown++;
      });
      var note = table.querySelector('.no-match');
      if (note) note.style.display = shown ? 'none' : '';
    });
  });

  /* ---------- tracking: submitted / not submitted roll lists ---------- */
  var rollPanel = document.getElementById('roll-panel');
  if (rollPanel) {
    document.querySelectorAll('[data-rolls]').forEach(function (btn) {
      btn.addEventListener('click', function (e) {
        e.preventDefault();
        var which = btn.getAttribute('data-rolls');
        var formId = btn.getAttribute('data-form-id');
        var url = rollPanel.getAttribute('data-url') + '?form_id=' + encodeURIComponent(formId) +
                  '&which=' + encodeURIComponent(which);
        rollPanel.innerHTML = '<p class="sub">Loading…</p>';
        fetch(url, { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
          .then(function (r) { return r.json(); })
          .then(function (data) {
            if (!data.ok) { rollPanel.innerHTML = '<p class="sub">Could not load list.</p>'; return; }
            var title = which === 'not_submitted' ? 'Not submitted' : 'Submitted';
            var html = '<h3>' + title + ' — ' + data.count + ' student(s)</h3>';
            if (!data.rolls.length) {
              html += '<div class="empty"><p>No students in this list.</p></div>';
            } else {
              html += '<div class="table-wrap" style="max-height:340px"><table class="data"><thead><tr>' +
                      '<th>#</th><th>Roll Number</th></tr></thead><tbody>';
              data.rolls.forEach(function (roll, i) {
                html += '<tr><td>' + (i + 1) + '</td><td>' + roll + '</td></tr>';
              });
              html += '</tbody></table></div>';
            }
            rollPanel.innerHTML = html;
          })
          .catch(function () { rollPanel.innerHTML = '<p class="sub">Network error.</p>'; });
      });
    });
  }

  /* ==================== FORM BUILDER (single + bulk) ==================== */
  var builder = document.getElementById('builder');
  if (!builder) return;

  var mode = builder.getAttribute('data-mode') || 'single';
  var questionsEl = document.getElementById('questions');
  var errorBox = document.getElementById('builder-errors');

  function esc(s) {
    return String(s == null ? '' : s).replace(/[&<>"']/g, function (c) {
      return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' }[c];
    });
  }
  function opt(value, label, current) {
    return '<option value="' + value + '"' + (String(current) === value ? ' selected' : '') +
           '>' + label + '</option>';
  }
  function newOption(label, value) { return { label: label, value: value }; }
  function defaultOptions() {
    return [newOption('Excellent', 5), newOption('Good', 4), newOption('Average', 3),
            newOption('Below average', 2), newOption('Poor', 1)];
  }
  function showErrors(errors) {
    errorBox.innerHTML = errors.map(function (e) {
      return '<div class="flash flash-error">' + esc(e) + '</div>'; }).join('');
    errorBox.style.display = errors.length ? '' : 'none';
    if (errors.length) errorBox.scrollIntoView({ behavior: 'smooth', block: 'center' });
  }

  /* ---- shared question editor ---- */
  var model = [];
  try {
    var seed = document.getElementById('initial-questions');
    if (seed && seed.textContent.trim()) model = JSON.parse(seed.textContent);
  } catch (err) { model = []; }

  var setsOnly = builder.getAttribute('data-sets-only') === '1';

  function render() {
    questionsEl.innerHTML = '';
    model.forEach(function (q, qi) {
      var wrap = document.createElement('div');
      wrap.className = 'q-item';
      if (setsOnly) {   // HOD form preview: read-only, driven by the ticks / extras / comment box
        wrap.innerHTML = '<div class="q-head"><span class="q-num">' + (qi + 1) + '</span>' +
          '<strong style="margin-left:8px">' + esc(q.text) + '</strong>' +
          '<div class="btn-row" style="margin-left:auto">' +
          (q.custom ? '<span class="badge">Extra</span>' : '') + '<span class="badge">' +
          (q.qtype === 'text' ? 'Written' : 'Rating') + '</span></div></div>' +
          (q.qtype === 'rating' ? '<div class="hint">' + (q.options || []).map(function (o) {
            return esc(o.label); }).join(' · ') + '</div>' : '');
        questionsEl.appendChild(wrap);
        return;
      }
      var needsOptions = q.qtype === 'rating' || q.qtype === 'single_choice' ||
                         q.qtype === 'multiple_choice';
      var optsHtml = '';
      if (needsOptions) {
        (q.options || []).forEach(function (o, oi) {
          optsHtml += '<div class="opt-row">' +
            '<input type="text" value="' + esc(o.label) + '" data-opt="' + oi + '" placeholder="Option label">' +
            '<button type="button" class="icon-btn" data-remove-opt="' + oi + '">✕</button></div>';
        });
        optsHtml += '<button type="button" class="btn btn-ghost btn-sm" data-add-opt>+ Add option</button>';
      }
      wrap.innerHTML =
        '<div class="q-head"><span class="q-num">' + (qi + 1) + '</span>' +
          '<div class="btn-row" style="margin-left:auto">' +
            '<button type="button" class="icon-btn" data-up title="Move up">↑</button>' +
            '<button type="button" class="icon-btn" data-down title="Move down">↓</button>' +
            '<button type="button" class="icon-btn" data-del title="Delete question">🗑</button>' +
          '</div></div>' +
        '<div class="field"><label>Question text</label>' +
          '<input type="text" data-q="text" value="' + esc(q.text) + '" placeholder="e.g. How well does the teacher explain the subject?"></div>' +
        '<div class="grid grid-2">' +
          '<div class="field"><label>Question type</label><select data-q="qtype">' +
            opt('rating', 'Rating (single choice)', q.qtype) +
            opt('single_choice', 'Single choice', q.qtype) +
            opt('multiple_choice', 'Multiple choice', q.qtype) +
            opt('text', 'Written answer / suggestion', q.qtype) +
          '</select></div>' +
          '<div class="field"><label>Required</label><select data-q="is_required">' +
            opt('1', 'Required', q.is_required ? '1' : '0') +
            opt('0', 'Optional', q.is_required ? '1' : '0') +
          '</select></div></div>' +
        (needsOptions ? '<div class="field"><label>Answer options</label>' + optsHtml + '</div>' : '') +
        '<input type="hidden" data-q="id" value="' + esc(q.id || '') + '">';

      wrap.querySelector('[data-q="text"]').addEventListener('input', function (e) { q.text = e.target.value; });
      wrap.querySelector('[data-q="qtype"]').addEventListener('change', function (e) {
        q.qtype = e.target.value;
        if (q.qtype === 'text') { q.options = []; }
        else if (!q.options || !q.options.length) { q.options = defaultOptions(); }
        render();
      });
      wrap.querySelector('[data-q="is_required"]').addEventListener('change', function (e) {
        q.is_required = e.target.value === '1';
      });
      wrap.querySelectorAll('[data-opt]').forEach(function (inp) {
        inp.addEventListener('input', function () {
          q.options[parseInt(inp.getAttribute('data-opt'), 10)].label = inp.value;
        });
      });
      wrap.querySelectorAll('[data-remove-opt]').forEach(function (b) {
        b.addEventListener('click', function () {
          q.options.splice(parseInt(b.getAttribute('data-remove-opt'), 10), 1); render();
        });
      });
      var addOpt = wrap.querySelector('[data-add-opt]');
      if (addOpt) addOpt.addEventListener('click', function () {
        q.options.push(newOption('', q.options.length + 1)); render();
      });
      wrap.querySelector('[data-up]').addEventListener('click', function () {
        if (qi > 0) { model.splice(qi - 1, 0, model.splice(qi, 1)[0]); render(); }
      });
      wrap.querySelector('[data-down]').addEventListener('click', function () {
        if (qi < model.length - 1) { model.splice(qi + 1, 0, model.splice(qi, 1)[0]); render(); }
      });
      wrap.querySelector('[data-del]').addEventListener('click', function () {
        model.splice(qi, 1); render();
      });
      questionsEl.appendChild(wrap);
    });
    if (!model.length) {
      questionsEl.innerHTML = setsOnly
        ? '<div class="empty"><p>No questions yet. Open a set above and tick the questions to use.</p></div>'
        : '<div class="empty"><p>No questions yet. Use the + button below to add one.</p></div>';
    }
  }
  function addQuestion(type) {
    if (type === 'text') { model.push({ text: '', qtype: 'text', is_required: false, options: [] }); }
    else { model.push({ text: '', qtype: 'rating', is_required: true, options: defaultOptions() }); }
    render();
  }
  var addBtn = document.getElementById('add-question');
  if (addBtn) addBtn.addEventListener('click', function () { addQuestion('rating'); });
  var addTextBtn = document.getElementById('add-text');
  if (addTextBtn) addTextBtn.addEventListener('click', function () { addQuestion('text'); });
  render();

  /* ---- HOD form: tick questions from ONE set, add extras, optional comment box ---- */
  if (setsOnly) (function () {
    var data = [];
    try { data = JSON.parse(document.getElementById('hod-sets-data').textContent); } catch (e) { data = []; }
    var commonSet = data.filter(function (s) { return s.is_common; })[0];
    var named = data.filter(function (s) { return !s.is_common; });
    var btnBox = document.getElementById('set-buttons');
    var listBox = document.getElementById('set-checklist');
    var itemsBox = document.getElementById('set-items');
    var extraBox = document.getElementById('extra-items');
    var commentCb = document.getElementById('comment-on');
    var COMMENT_TEXT = 'Please share your comments or suggestions (optional)';
    var FIVE = [['Excellent', 5], ['Good', 4], ['Average', 3], ['Below average', 2], ['Poor', 1]];
    var FOUR = [['Excellent', 4], ['Good', 3], ['Bad', 2], ['Very poor', 1]];
    var rows = [];        // questions of the open set, in order
    var ticked = {};      // index -> true
    var extras = [];      // custom questions for this form only

    function opts(list) { return list.map(function (o) { return { label: o[0], value: o[1] }; }); }
    function copyQ(q) {
      return { text: q.text, qtype: q.qtype, is_required: !!q.is_required,
               options: (q.options || []).map(function (o) { return { label: o.label, value: o.value }; }) };
    }
    function rebuild() {   // preview = ticked set questions + extras + comment box
      var out = [];
      rows.forEach(function (x, i) { if (ticked[i]) out.push(copyQ(x.q)); });
      extras.forEach(function (q) {
        if (q.text && q.text.trim()) { var c = copyQ(q); c.custom = true; out.push(c); } });
      if (commentCb && commentCb.checked) {
        out.push({ text: COMMENT_TEXT, qtype: 'text', is_required: false, options: [], custom: true });
      }
      model = out;
      render();
    }
    function showSet(set, btn) {
      Array.prototype.forEach.call(btnBox.children, function (b) { b.classList.add('btn-ghost'); });
      btn.classList.remove('btn-ghost');
      document.getElementById('set-name').textContent = set.name;
      rows = ((commonSet && commonSet.questions) || []).map(function (q) { return { q: q, common: true }; })
        .concat(set.questions.map(function (q) { return { q: q, common: false }; }))
        .filter(function (x) { return x.q.text && x.q.text.trim(); });
      ticked = {};                      // nothing is pre-selected
      itemsBox.innerHTML = '';
      rows.forEach(function (x, i) {
        var row = document.createElement('label');
        row.className = 'q-item';
        row.style.cssText = 'display:flex;gap:10px;align-items:center;cursor:pointer';
        row.innerHTML = '<input type="checkbox" data-i="' + i + '">' +
          '<span style="flex:1">' + esc(x.q.text) + '</span>' +
          (x.common ? '<span class="badge">Common</span>' : '') +
          '<span class="badge">' + (x.q.qtype === 'text' ? 'Written' : 'Rating') + '</span>';
        row.querySelector('input').addEventListener('change', function (e) {
          ticked[i] = e.target.checked; rebuild(); });
        itemsBox.appendChild(row);
      });
      if (!rows.length) itemsBox.innerHTML = '<div class="empty"><p>This set has no questions yet.</p></div>';
      listBox.style.display = '';
      rebuild();
    }
    function setAll(on) {
      itemsBox.querySelectorAll('input[type=checkbox]').forEach(function (cb) {
        cb.checked = on; ticked[parseInt(cb.getAttribute('data-i'), 10)] = on; });
      rebuild();
    }
    document.getElementById('pick-all').addEventListener('click', function () { setAll(true); });
    document.getElementById('pick-none').addEventListener('click', function () { setAll(false); });
    if (commentCb) commentCb.addEventListener('change', rebuild);

    function renderExtras() {
      extraBox.innerHTML = '';
      extras.forEach(function (q, i) {
        var d = document.createElement('div');
        d.className = 'q-item';
        var isR = q.qtype === 'rating';
        d.innerHTML = '<div class="q-head"><span class="q-num">+</span>' +
          '<div class="btn-row" style="margin-left:auto"><button type="button" class="icon-btn" data-del title="Remove">🗑</button></div></div>' +
          '<div class="field"><input type="text" maxlength="1000" data-text placeholder="Type your question" value="' + esc(q.text) + '"></div>' +
          (isR ? '<div class="field"><select data-scale>' +
            '<option value="5"' + (q.options.length === 5 ? ' selected' : '') + '>Excellent · Good · Average · Below average · Poor</option>' +
            '<option value="4"' + (q.options.length === 4 ? ' selected' : '') + '>Excellent · Good · Bad · Very poor</option></select></div>'
            : '<div class="hint">Written answer (optional for students)</div>');
        d.querySelector('[data-text]').addEventListener('input', function (e) { q.text = e.target.value; rebuild(); });
        var sc = d.querySelector('[data-scale]');
        if (sc) sc.addEventListener('change', function (e) {
          q.options = opts(e.target.value === '4' ? FOUR : FIVE); rebuild(); });
        d.querySelector('[data-del]').addEventListener('click', function () {
          extras.splice(i, 1); renderExtras(); rebuild(); });
        extraBox.appendChild(d);
      });
    }
    document.getElementById('extra-rating').addEventListener('click', function () {
      extras.push({ text: '', qtype: 'rating', is_required: true, options: opts(FIVE) });
      renderExtras();
    });
    document.getElementById('extra-text').addEventListener('click', function () {
      extras.push({ text: '', qtype: 'text', is_required: false, options: [] });
      renderExtras();
    });

    if (!named.length) { document.getElementById('set-empty').style.display = ''; }
    named.forEach(function (s) {
      var b = document.createElement('button');
      b.type = 'button'; b.className = 'btn btn-sm btn-ghost'; b.textContent = s.name + (s.shared ? ' · shared' : (s.customised ? ' · edited by you' : ''));
      b.setAttribute('data-id', s.id);
      b.addEventListener('click', function () { showSet(s, b); });
      btnBox.appendChild(b);
    });
    rebuild();     // shows the comment box in the preview from the start
  })();

  /* ==================== BULK MODE ==================== */
  if (mode === 'bulk') {
    var bulkUrl = builder.getAttribute('data-bulk-url');
    var previewUrl = builder.getAttribute('data-preview-url');

    function val(id) { var el = document.getElementById(id); return el ? el.value : ''; }
    function collectFilters() {
      return {
        academic_year_id: val('f_academic_year_id'), semester_id: val('f_semester_id'),
        branch_id: val('f_branch_id'), timetable_id: val('f_timetable_id'),
        teacher_id: val('f_teacher_id'), subject_code: val('f_subject_code')
      };
    }
    function queryString(f) {
      return Object.keys(f).filter(function (k) { return f[k]; })
        .map(function (k) { return encodeURIComponent(k) + '=' + encodeURIComponent(f[k]); }).join('&');
    }

    var prevBtn = document.getElementById('bulk-preview');
    var prevOut = document.getElementById('bulk-preview-result');
    if (prevBtn) prevBtn.addEventListener('click', function () {
      prevOut.textContent = 'Checking…';
      fetch(previewUrl + '?' + queryString(Object.assign(collectFilters(), { title_pattern: val('title_pattern') })),
            { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
        .then(function (r) { return r.json(); })
        .then(function (d) {
          prevOut.innerHTML = '<strong>' + d.matched + '</strong> session(s) match, ' +
            '<strong>' + d.to_create + '</strong> will get a new form (' +
            d.existing + ' already exist).';
        })
        .catch(function () { prevOut.textContent = 'Could not preview.'; });
    });

    var genBtn = document.getElementById('bulk-generate');
    var result = document.getElementById('bulk-result');
    if (genBtn) genBtn.addEventListener('click', function () {
      if (!model.length) { showErrors(['Add at least one question to the template.']); return; }
      if (!val('deadline_at')) { showErrors(['Set a feedback deadline (date and time).']); return; }
      var status = (document.querySelector('input[name=bulk_status]:checked') || {}).value || 'draft';
      genBtn.disabled = true;
      fetch(bulkUrl, {
        method: 'POST',
        headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
                   'X-Requested-With': 'XMLHttpRequest' },
        body: JSON.stringify({ filters: collectFilters(), title_pattern: val('title_pattern'),
                               status: status, questions: model, deadline_at: val('deadline_at') })
      }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, d: d }; }); })
        .then(function (res) {
          genBtn.disabled = false;
          if (!res.ok || !res.d.ok) {
            showErrors(res.d.errors || ['Could not generate forms.']); return;
          }
          showErrors([]);
          var d = res.d;
          var html = '<div class="flash flash-success">Generated <strong>' + d.created +
            '</strong> form(s)' + (d.opened ? ' (' + d.opened + ' published/open)' : '') +
            '. Skipped ' + d.skipped + ' session(s) that already had a form.</div>';
          if (d.errors && d.errors.length) {
            html += d.errors.map(function (e) { return '<div class="flash flash-error">' + esc(e) + '</div>'; }).join('');
          }
          html += '<div class="btn-row"><a class="btn" href="/admin/forms">View forms</a>' +
                  '<a class="btn btn-ghost" href="/admin/forms/bulk">Generate more</a></div>';
          result.innerHTML = html;
          result.style.display = '';
          result.scrollIntoView({ behavior: 'smooth', block: 'center' });
        })
        .catch(function () { genBtn.disabled = false; showErrors(['Network error while generating.']); });
    });
    return;
  }

  /* ==================== SINGLE MODE ==================== */
  var saveUrl = builder.getAttribute('data-save-url');
  var statusUrlTpl = builder.getAttribute('data-status-url');
  var previewUrl = builder.getAttribute('data-preview-url');
  var apiTimetables = builder.getAttribute('data-api-timetables') || '/admin/api/timetables';
  var apiSessions = builder.getAttribute('data-api-sessions') || '/admin/api/sessions';
  var apiSubjects = builder.getAttribute('data-api-subjects') || '/admin/api/subjects';
  var editUrlTpl = builder.getAttribute('data-edit-url') || '/admin/forms/{id}/edit';
  var formsListUrl = builder.getAttribute('data-forms-list-url') || '/admin/forms';
  var formId = builder.getAttribute('data-form-id') || '';
  var selTimetable = builder.getAttribute('data-selected-timetable') || '';
  var selSession = builder.getAttribute('data-selected-session') || '';
  var selSubject = builder.getAttribute('data-selected-subject') || '';
  var scope = builder.getAttribute('data-scope') || 'subject';
  if (scope !== 'session' && scope !== 'subject') scope = 'subject';

  var ttSel = document.getElementById('timetable_id');   // admin builder (single select)
  // HOD builder: multi-select with search + tick marks
  var ttMS = (document.getElementById('timetable_ms') && window.MultiSelect)
    ? MultiSelect.create(document.getElementById('timetable_ms'), {
        allLabel: 'No Preference (All Timetables)', noun: 'timetables',
        emptyText: 'Select year, semester & department first.' }) : null;
  var subjMS = (document.getElementById('subject_ms') && window.MultiSelect)
    ? MultiSelect.create(document.getElementById('subject_ms'), {
        allLabel: '— Select subject(s) —', noun: 'subjects',
        emptyText: 'Select year, semester & department first.' }) : null;
  var subjectLabels = {};
  /* ---- Teacher picker (HOD form page; Main, Lab and Second Faculty) ---- */
  var pickerOn = builder.getAttribute('data-picker') === '1';
  var pickUrl = builder.getAttribute('data-pick-url') || '';
  var picks = null, itemMap = {}, restoreTT = null;
  function catVal() { var c = document.getElementById('category'); return c ? c.value : 'main'; }
  function pickerActive() { return pickerOn; }
  var sSel = document.getElementById('session_id');
  var subjSel = document.getElementById('subject_code');
  var sessionField = document.getElementById('session-field');
  var subjectField = document.getElementById('subject-field');
  var previewPanel = document.getElementById('subject-preview');
  var modeHint = document.getElementById('mode-hint');
  var ttHint = document.getElementById('timetable-hint');

  function modeBtn(m) { return builder.querySelector('.mode-btn[data-mode="' + m + '"]'); }
  function val(id) { var el = document.getElementById(id); return el ? el.value : ''; }
  function qs(obj) {
    var parts = [];
    Object.keys(obj).forEach(function (k) {
      var v = obj[k];
      if (Array.isArray(v)) { v.forEach(function (x) { parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(x)); }); }
      else if (v) { parts.push(encodeURIComponent(k) + '=' + encodeURIComponent(v)); }
    });
    return parts.join('&');
  }
  /* ticked subject codes */
  function subjValues() {
    if (pickerActive()) return scope === 'subject' ? pickItems() : [];
    if (subjMS) return subjMS.values();
    return subjSel && subjSel.value ? [subjSel.value] : [];
  }
  function subjectName(code) { return subjectLabels[code] || code; }
  /* ticked timetables (array of id strings) */
  function ttValues() {
    if (ttMS) return ttMS.values();
    return ttSel && ttSel.value ? [ttSel.value] : [];
  }
  /* Subject-only mode: ticking every timetable is the same as "No Preference". */
  function ttEffective() {
    var v = ttValues();
    if (ttMS && scope === 'subject' && ttMS.count() > 1 && v.length === ttMS.count()) return [];
    return v;
  }
  function currentFilters() {
    return {
      academic_year_id: val('academic_year_id'), semester_id: val('semester_id'),
      branch_id: val('branch_id'), timetable_id: ttEffective(),
      subject_code: subjSel ? subjSel.value : ''
    };
  }

  function filterKey() {
    return [val('academic_year_id'), val('semester_id'), val('branch_id'), ttEffective().join(','), catVal()].join('|');
  }
  function validPicks() {
    return (picks && picks.scope === scope && picks.category === catVal()) ? picks : null;
  }
  function itemKey(x) { return x.assignment_id ? 'a' + x.assignment_id : String(x.id); }
  function pickItems() {
    var p = validPicks(), out = [];
    if (!p) return out;
    p.subjects.forEach(function (s) {
      if (scope === 'subject') { out.push(s.code); return; }
      s.teachers.forEach(function (t) { t.sessions.forEach(function (x) { out.push(itemKey(x)); }); });
    });
    return out;
  }
  function items() { return pickerActive() ? pickItems() : subjValues(); }
  function indexPicks() {
    itemMap = {};
    if (!picks) return;
    picks.subjects.forEach(function (s) {
      if (picks.scope === 'subject') { subjectLabels[s.code] = s.name + ' (' + s.code + ')'; return; }
      s.teachers.forEach(function (t) { t.sessions.forEach(function (x) {
        var k = itemKey(x);
        itemMap[k] = { session_id: x.id, assignment_id: x.assignment_id || '' };
        subjectLabels[k] = s.name + ' — ' + t.name + ' · ' + x.label;
      }); });
    });
  }
  function clearPicks() {
    picks = null; itemMap = {};
    try { sessionStorage.removeItem('hodPicks'); } catch (e) {}
  }
  function renderPicker() {
    var sum = document.getElementById('picker-summary'), chips = document.getElementById('picker-chips'),
        btn = document.getElementById('picker-open');
    if (!sum) return;
    var who = catVal() === 'second' ? 'second faculty' : 'teacher';
    chips.innerHTML = '';
    var p = validPicks();
    if (!p || !p.subjects.length) { sum.textContent = 'No ' + who + 's selected yet'; btn.textContent = 'Select ' + who + 's'; return; }
    var n = 0;
    p.subjects.forEach(function (s) {
      var names = [];
      s.teachers.forEach(function (t) {
        var c = scope === 'subject' ? 1 : t.sessions.length; n += c;
        names.push(t.name + (scope === 'session' && t.sessions.length === 1 ? ' (' + t.sessions[0].label + ')' : ''));
      });
      var chip = document.createElement('span'); chip.className = 'picker-chip';
      chip.textContent = s.name + ': ' + names.join(', ');
      chips.appendChild(chip);
    });
    sum.textContent = scope === 'subject'
      ? p.subjects.length + ' subject' + (p.subjects.length === 1 ? '' : 's') + ' · ' + n + ' ' + who + (n === 1 ? '' : 's') + ' selected'
      : n + ' session' + (n === 1 ? '' : 's') + ' selected';
    btn.textContent = 'Change selection';
  }
  function saveDraft() {
    function opt(id) { var e = document.getElementById(id); return e && e.selectedOptions && e.selectedOptions[0] ? e.selectedOptions[0].text : ''; }
    var d = {
      filters: { academic_year_id: val('academic_year_id'), semester_id: val('semester_id'),
                 branch_id: val('branch_id'), timetable_ids: ttEffective() },
      key: filterKey(), ttRaw: ttValues(),
      context: opt('semester_id') + ' · ' + opt('branch_id'),
      form: { academic_year_id: val('academic_year_id'), semester_id: val('semester_id'),
              branch_id: val('branch_id'), phase: phaseSelVal(), title: val('title'),
              deadline_at: val('deadline_at'), instructions: val('instructions') }
    };
    try { sessionStorage.setItem('hodFormDraft', JSON.stringify(d)); } catch (e) {}
  }
  function phaseSelVal() { var e = document.getElementById('phase'); return e ? e.value : ''; }

  function applyScope() {
    builder.setAttribute('data-scope', scope);
    if (sessionField) sessionField.style.display = scope === 'session' ? '' : 'none';
    if (subjectField) subjectField.style.display = scope === 'subject' ? '' : 'none';
    ['session', 'subject'].forEach(function (m) {
      var b = modeBtn(m);
      if (!b) return;
      var active = m === scope;
      b.classList.toggle('is-active', active);
      b.setAttribute('aria-pressed', active ? 'true' : 'false');
    });
    if (modeHint) modeHint.innerHTML = scope === 'subject'
      ? 'Subject-only mode is recommended: it creates <strong>one</strong> form for every ' +
        'eligible student of the subject instead of one form per timetable.'
      : 'Normal mode targets a single subject / teacher / period (one teaching session).';
    if (ttHint) {
      if (ttMS) {
        ttHint.innerHTML = scope === 'subject'
          ? 'Tick the timetables you need, or leave all unticked for <strong>No Preference (All Timetables)</strong>.'
          : 'Tick the timetable(s) that contain the class period.';
      } else {
        ttHint.innerHTML = scope === 'subject'
          ? 'Choose <strong>No Preference (All Timetables)</strong> to include every matching timetable.'
          : 'Pick the timetable that contains the class period.';
      }
    }
    if (ttMS) ttMS.setLabels(scope === 'subject' ? 'No Preference (All Timetables)' : 'Select timetable(s)', 'timetables');
    if (previewPanel && scope !== 'subject') previewPanel.style.display = 'none';
    if (pickerActive()) {
      if (sessionField) sessionField.style.display = 'none';
      if (subjectField) subjectField.style.display = 'none';
      if (previewPanel) previewPanel.style.display = 'none';
      var pf = document.getElementById('picker-field');
      if (pf) pf.style.display = '';
      var subBtn = modeBtn('subject');
      if (subBtn) subBtn.style.display = catVal() === 'main' ? '' : 'none';
      renderPicker();
    }
  }

  function loadTimetables() {
    var params = new URLSearchParams({
      year_id: val('academic_year_id'), semester_id: val('semester_id'), branch_id: val('branch_id')
    });
    if (ttSel) ttSel.innerHTML = '<option value="">Loading…</option>';
    fetch(apiTimetables + '?' + params.toString(),
          { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (ttMS) {
          ttMS.setItems(d.timetables.map(function (t) {
            return { value: String(t.id), label: t.branch + ' · ' + t.code };
          }), restoreTT ? restoreTT : (selTimetable ? [selTimetable] : null));
          restoreTT = null;
          ttMS.setEmptyText('No timetables found for these filters.');
          selTimetable = '';
        } else {
          var html = scope === 'subject'
            ? '<option value="">No Preference (All Timetables)</option>'
            : '<option value="">— Select timetable —</option>';
          d.timetables.forEach(function (t) {
            html += '<option value="' + t.id + '">' + esc(t.branch + ' · ' + t.code) + '</option>';
          });
          ttSel.innerHTML = html;
          if (selTimetable) { ttSel.value = selTimetable; }
        }
        afterTimetableChange();
      });
  }

  function loadSessions() {
    if (pickerActive()) return;
    var ttIds = ttValues();
    if (!ttIds.length) { sSel.innerHTML = '<option value="">— Select a timetable first —</option>'; return; }
    sSel.innerHTML = '<option value="">Loading…</option>';
    fetch(apiSessions + '?' + qs({ timetable_id: ttIds }),
          { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        sSel.innerHTML = '<option value="">— Select subject / teacher / period —</option>';
        d.sessions.forEach(function (s) {
          sSel.innerHTML += '<option value="' + s.id + '">' + esc(s.label) + '</option>';
        });
        if (selSession) { sSel.value = selSession; }
      });
  }

  var subjectsSeq = 0, previewSeq = 0;   // only the newest request may update the page
  function loadSubjects() {
    if (pickerActive()) return;
    if (!subjSel && !subjMS) return;
    var seq = ++subjectsSeq;
    var f = currentFilters();
    if (subjMS) { delete f.subject_code; } else { subjSel.innerHTML = '<option value="">Loading…</option>'; }
    fetch(apiSubjects + '?' + qs(f),
          { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
      .then(function (r) { return r.json(); })
      .then(function (d) {
        if (seq !== subjectsSeq) return;   // a newer request is already running
        d.subjects.forEach(function (x) { subjectLabels[x.code] = x.name + ' (' + x.code + ')'; });
        if (subjMS) {
          subjMS.setItems(d.subjects.map(function (x) {
            return { value: x.code, label: x.name + ' (' + x.code + ')' };
          }), selSubject ? [selSubject] : (d.subjects.length === 1 ? [d.subjects[0].code] : null));
          subjMS.setEmptyText('No subjects found for these filters.');
          selSubject = '';
        } else {
          var html = '<option value="">— Select subject —</option>';
          d.subjects.forEach(function (x) {
            html += '<option value="' + esc(x.code) + '">' + esc(x.name + ' (' + x.code + ')') + '</option>';
          });
          subjSel.innerHTML = html;
          if (selSubject) { subjSel.value = selSubject; }
          else if (d.subjects.length === 1) { subjSel.value = d.subjects[0].code; }
        }
        loadSubjectPreview();
      });
  }

  function loadSubjectPreview() {
    if (pickerActive()) return;
    if (!previewPanel || scope !== 'subject') return;
    var codes = subjValues();
    if (!codes.length) { previewPanel.style.display = 'none'; return; }
    previewPanel.style.display = '';
    previewPanel.innerHTML = '<p class="sub">Checking eligible students…</p>';
    var seq = ++previewSeq;
    Promise.all(codes.map(function (code) {
      var f = currentFilters(); f.subject_code = code;
      return fetch(previewUrl + '?' + qs(f), { headers: { 'X-Requested-With': 'XMLHttpRequest' } })
        .then(function (r) { return r.json(); });
    })).then(function (list) {
        if (seq !== previewSeq) return;   // selection changed while loading
        if (list.length > 1) { renderMultiPreview(codes, list); return; }
        var d = list[0];
        var html = '<div class="btn-row" style="justify-content:space-between">' +
          '<strong>Preview · ' + esc(d.subject_name || d.subject_code || 'Subject') + '</strong></div>' +
          '<div class="tiles" style="margin-top:10px">' +
          '<div class="tile ok"><div class="num">' + d.eligible + '</div><div class="lbl">Eligible students</div></div>' +
          '<div class="tile"><div class="num">' + d.sessions + '</div><div class="lbl">Matching sessions</div></div>' +
          '<div class="tile"><div class="num">' + d.timetables + '</div><div class="lbl">Timetables</div></div>' +
          '<div class="tile"><div class="num">' + d.teachers + '</div><div class="lbl">Teachers</div></div>' +
          '</div>';
        if (!d.eligible) {
          html += '<div class="flash flash-warning" style="margin-top:10px">No eligible students ' +
            'found for this configuration. Publishing will be blocked until at least one student ' +
            'is eligible.</div>';
        }
        if (d.existing_form_id) {
          html += '<div class="flash flash-warning" style="margin-top:10px">A form for this exact ' +
            'configuration already exists (<a href="/admin/forms/' + d.existing_form_id + '/edit">#' +
            d.existing_form_id + ' — ' + esc(d.existing_form_title || '') + '</a>). Publish that one ' +
            'instead of creating a duplicate.</div>';
        }
        previewPanel.innerHTML = html;
      })
      .catch(function () { if (seq === previewSeq) previewPanel.innerHTML = '<p class="sub">Could not load the preview.</p>'; });
  }

  function renderMultiPreview(codes, list) {
    var rows = '', problems = 0;
    list.forEach(function (d, i) {
      var note = '';
      if (!d.eligible) { note = 'No eligible students'; problems++; }
      else if (d.existing_form_id) { note = 'Form already exists (#' + d.existing_form_id + ')'; problems++; }
      rows += '<tr><td class="pv-sno">' + (i + 1) + '</td><td class="pv-subj">' + esc(subjectName(codes[i])) +
        '</td><td class="pv-num">' + d.eligible + '</td><td class="pv-num">' +
        d.sessions + '</td><td class="pv-num">' + d.timetables + '</td><td class="pv-num"><span class="pv-badge ' +
        (note ? 'pv-bad' : 'pv-ok') + '">' + (note || 'OK') + '</span></td></tr>';
    });
    previewPanel.innerHTML = '<strong>Preview · ' + codes.length + ' subjects</strong>' +
      '<p class="sub" style="margin:.25rem 0 .5rem">One separate form is created for each ticked subject, ' +
      'with the same title and questions.</p>' +
      '<div class="table-wrap"><table class="pv-table"><thead><tr><th class="pv-sno">S.No</th><th>Subject</th>' +
      '<th class="pv-num">Eligible students</th><th class="pv-num">Sessions</th><th class="pv-num">Timetables</th>' +
      '<th class="pv-num">Status</th></tr></thead><tbody>' + rows + '</tbody></table></div>' +
      (problems ? '<div class="flash flash-warning" style="margin-top:10px">Marked subjects cannot be ' +
        'published until the issue is fixed.</div>' : '');
  }

  function afterTimetableChange() {
    if (pickerActive()) {
      if (picks && picks.key !== filterKey()) clearPicks();   // year/semester/department/timetable changed
      renderPicker();
      return;
    }
    if (scope === 'subject') { loadSubjects(); }
    else { loadSessions(); }
  }

  ['academic_year_id', 'semester_id', 'branch_id'].forEach(function (id) {
    var el = document.getElementById(id);
    if (el) el.addEventListener('change', loadTimetables);
  });
  if (ttSel) ttSel.addEventListener('change', afterTimetableChange);
  if (ttMS) ttMS.onChange(afterTimetableChange);
  if (subjSel) subjSel.addEventListener('change', loadSubjectPreview);
  if (subjMS) subjMS.onChange(loadSubjectPreview);
  ['session', 'subject'].forEach(function (m) {
    var b = modeBtn(m);
    if (b) b.addEventListener('click', function () {
      if (scope === m) return;
      scope = m;
      applyScope();
      if (scope === 'subject') { loadSubjects(); }
      else if (ttValues().length) { loadSessions(); }
    });
  });

  var phaseSel = document.getElementById('phase');
  if (phaseSel) {
    var titleInp = document.getElementById('title');
    var syncPhase = function () {
      titleInp.style.display = phaseSel.value === 'custom' ? '' : 'none';
    };
    phaseSel.addEventListener('change', syncPhase);
    syncPhase();
  }

  function pickSession(code) {
    var k = code !== undefined ? code : (pickItems()[0] || '');
    return itemMap[k] ? String(itemMap[k].session_id) : '';
  }

  function collect(code, fid) {
    var catEl = document.getElementById('category');
    var tts = ttEffective();
    var body = {
      form_id: fid !== undefined ? fid : (formId || null),
      scope: scope,
      category: catEl ? catEl.value : 'main',
      phase: phaseSel ? phaseSel.value : '',
      title: document.getElementById('title').value,
      instructions: document.getElementById('instructions').value,
      deadline_at: val('deadline_at'),
      academic_year_id: val('academic_year_id'),
      semester_id: val('semester_id'),
      branch_id: val('branch_id'),
      timetable_id: tts.length === 1 ? tts[0] : '',
      subject_code: (pickerActive() && scope === 'session') ? '' : (code !== undefined ? code : (subjValues()[0] || '')),
      session_id: scope === 'session' ? (pickerActive() ? pickSession(code) : sSel.value) : '',
      questions: model
    };
    if (ttMS) body.timetable_ids = tts;
    if (pickerActive()) {
      if (scope === 'subject') {
        var cd = body.subject_code, p = validPicks(), sub = null;
        if (p) p.subjects.forEach(function (x) { if (x.code === cd) sub = x; });
        body.teacher_ids = sub ? sub.teachers.map(function (t) { return t.id; }) : [];
      } else {
        var k = code !== undefined ? code : (pickItems()[0] || '');
        body.second_faculty_assignment_id = itemMap[k] ? itemMap[k].assignment_id : '';
      }
    }
    return body;
  }

  var lastForms = [], lastMessage = '';

  // keep=true leaves the overlay up on success (the caller navigates away next).
  function save(keep, msg) {
    showErrors([]);
    window.FFBusy.show(msg || 'Saving form…');
    return fetch(saveUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
                 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify(collect())
    }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
      .then(function (res) {
        if (!res.ok || !res.data.ok) {
          window.FFBusy.hide();
          showErrors(res.data.errors || ['Could not save the form. Please check the fields.']);
          return null;
        }
        lastForms = res.data.forms || [];
        lastMessage = res.data.message || '';
        formId = res.data.form_id;
        // several forms (one per teacher): nothing single to keep editing
        if (lastForms.length < 2) {
          builder.setAttribute('data-form-id', formId);
          if (history.replaceState) { history.replaceState(null, '', editUrlTpl.replace('{id}', formId)); }
        } else { formId = null; }
        if (!keep) window.FFBusy.hide();
        return res.data.form_id;
      })
      .catch(function () { window.FFBusy.hide(); showErrors(['Network error while saving.']); return null; });
  }

  var lastLabels = [];

  /* Several subjects ticked: one form per subject, saved one after another. */
  function saveMany(codes, msg) {
    showErrors([]);
    window.FFBusy.show(msg || 'Saving forms…');
    var ids = [];
    var labels = [];
    lastLabels = labels;
    var chain = Promise.resolve(true);
    codes.forEach(function (code) {
      chain = chain.then(function (ok) {
        if (!ok) return false;
        return fetch(saveUrl, {
          method: 'POST',
          headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
                     'X-Requested-With': 'XMLHttpRequest' },
          body: JSON.stringify(collect(code, null))
        }).then(function (r) { return r.json().then(function (d) { return { ok: r.ok, data: d }; }); })
          .then(function (res) {
            if (!res.ok || !res.data.ok) {
              var msgs = (res.data.errors || ['Could not save the form.']).map(function (e) {
                return subjectName(code) + ': ' + e;
              });
              if (ids.length) msgs.push(ids.length + ' form(s) were already saved as drafts (#' + ids.join(', #') + ').');
              showErrors(msgs);
              return false;
            }
            (res.data.forms || [{ form_id: res.data.form_id }]).forEach(function (f) {
              ids.push(f.form_id);
              labels.push(subjectName(code) + (f.teacher_name ? ' — ' + f.teacher_name : ''));
            });
            return true;
          });
      });
    });
    return chain.then(function (ok) { if (!ok) window.FFBusy.hide(); return ok ? ids : null; })
      .catch(function () { window.FFBusy.hide(); showErrors(['Network error while saving.']); return null; });
  }

  function publishMany(ids, codes) {
    // One server-side bulk request (scope/eligibility cached per request;
    // partial success). Falls back to per-form status calls if the bulk URL
    // is unavailable.
    var bulkUrl = (builder.getAttribute('data-bulk-publish-url')
      || (statusUrlTpl ? statusUrlTpl.replace(/\/0\/status$/, '/publish-selected')
                                    .replace(/\/\d+\/status$/, '/publish-selected') : null));
    window.FFBusy.show('Publishing forms… 0 of ' + ids.length);
    if (!bulkUrl || !ids.length) {
      return Promise.resolve(ids.length ? ['No publish URL configured.'] : []);
    }
    return fetch(bulkUrl, {
      method: 'POST',
      headers: { 'Content-Type': 'application/json', 'X-CSRF-Token': csrf,
                 'X-Requested-With': 'XMLHttpRequest' },
      body: JSON.stringify({ form_ids: ids })
    }).then(function (r) {
      return r.json().then(function (d) { return { http: r.status, data: d }; });
    }).then(function (res) {
      var failures = [];
      var data = res.data || {};
      var labelFor = function (fid, idx) {
        if (lastLabels && lastLabels[idx]) return lastLabels[idx];
        if (codes && codes[idx] != null) return subjectName(codes[idx]);
        return 'Form';
      };
      (data.failed || []).forEach(function (f) {
        var idx = ids.indexOf(f.form_id);
        var who = labelFor(f.form_id, idx >= 0 ? idx : 0);
        (f.errors || ['Could not publish.']).forEach(function (e) {
          failures.push(who + ' (draft #' + f.form_id + '): ' + e);
        });
      });
      (data.skipped || []).forEach(function (s) {
        failures.push('Draft #' + s.form_id + ' skipped: ' + (s.reason || s.status || 'not draft'));
      });
      var n = (data.published || []).length;
      window.FFBusy.show('Publishing forms… ' + n + ' of ' + ids.length + ' done');
      if (!res.data && res.http >= 400) {
        failures.push('Bulk publish failed (HTTP ' + res.http + ').');
      }
      return failures;
    }).catch(function () {
      return ['Network error while bulk-publishing. Check the Forms page for drafts.'];
    });
  }

  function isMulti() { return pickerActive() ? pickItems().length > 1 : (scope === 'subject' && subjValues().length > 1); }

  var saveBtn = document.getElementById('save-draft');
  if (saveBtn) saveBtn.addEventListener('click', function () {
    if (isMulti()) {
      saveMany(items()).then(function (ids) {
        if (!ids) return;
        var t = document.getElementById('save-toast');
        if (t) { t.style.display = ''; t.textContent = ids.length + ' draft forms saved (#' + ids.join(', #') + ').'; }
        setTimeout(function () { window.location.href = formsListUrl; }, 1200);
      });
      return;
    }
    save().then(function (id) {
      if (id) {
        showErrors([]);
        var t = document.getElementById('save-toast');
        if (t) { t.style.display = ''; t.textContent = lastForms.length > 1 ? (lastMessage + ' (drafts).') : (lastForms.length === 1 && lastForms[0].teacher_name ? 'Draft saved: ' + lastMessage.replace('Form created: ', '') : 'Draft saved (form #' + id + ').');
          setTimeout(function () { t.style.display = 'none'; }, 3500); }
      }
    });
  });

  function validateSelection() {
    var errors = [];
    var ps = document.getElementById('phase');
    if ((!ps || ps.value === 'custom') && !document.getElementById('title').value.trim())
      errors.push('Type a custom form name, or pick Phase 1 / Phase 2.');
    if (!val('academic_year_id')) errors.push('Select an academic year.');
    if (!val('semester_id')) errors.push('Select a semester.');
    if (!val('branch_id')) errors.push('Select a branch.');
    if (pickerActive()) {
      if (!pickItems().length) errors.push(catVal() === 'second' ? 'Select at least one second faculty.' : 'Select at least one teacher.');
    } else if (scope === 'subject') {
      if (!subjValues().length) errors.push('Select at least one subject.');
    } else if (!sSel.value) {
      errors.push('Select a subject, teacher and period.');
    }
    if (!model.length) errors.push('Add at least one question before publishing.');
    if (!val('deadline_at')) errors.push('Set a feedback deadline (date and time).');
    return errors;
  }

  var publishBtn = document.getElementById('publish-form');
  if (publishBtn) publishBtn.addEventListener('click', function () {
    var errors = validateSelection();
    if (errors.length) { showErrors(errors); return; }
    if (isMulti()) {
      var codes = items();
      saveMany(codes).then(function (ids) {
        if (!ids) return;
        publishMany(ids, codes).then(function (failures) {
          if (failures.length) {
            window.FFBusy.hide();
            showErrors(failures.concat(['The other forms were published. Failed ones stay as drafts on the Forms page.']));
            return;
          }
          window.location.href = formsListUrl;
        });
      });
      return;
    }
    save(true, 'Publishing form…').then(function (id) {
      if (!id) return;
      if (lastForms.length > 1) {
        lastLabels = lastForms.map(function (f) { return f.teacher_name || ('form #' + f.form_id); });
        publishMany(lastForms.map(function (f) { return f.form_id; }), []).then(function (failures) {
          if (failures.length) {
            window.FFBusy.hide();
            showErrors(failures.concat([lastMessage + '. Failed ones stay as drafts on the Forms page.']));
            return;
          }
          window.location.href = formsListUrl;
        });
        return;
      }
      window.FFBusy.show('Publishing form…');
      var f = document.createElement('form');
      f.method = 'POST';
      f.action = statusUrlTpl.replace('/0/status', '/' + id + '/status');
      f.innerHTML = '<input type="hidden" name="_csrf" value="' + csrf + '">' +
                    '<input type="hidden" name="status" value="open">' +
                    '<input type="hidden" name="next" value="' + formsListUrl + '">';
      document.body.appendChild(f);
      f.submit();
    });
  });

  var openBtn = document.getElementById('picker-open');
  if (openBtn) openBtn.addEventListener('click', function () {
    if (!val('academic_year_id') || !val('semester_id') || !val('branch_id')) {
      showErrors(['Select the academic year, semester and department first.']);
      return;
    }
    showErrors([]);
    saveDraft();
    window.location.href = pickUrl + '?category=' + encodeURIComponent(catVal()) + '&scope=' + encodeURIComponent(scope);
  });
  var catSel = document.getElementById('category');
  if (catSel) catSel.addEventListener('change', function () {
    if (catVal() !== 'main' && scope === 'subject') scope = 'session';
    applyScope();
    if (!pickerActive()) { afterTimetableChange(); }
  });

  if (pickerOn) {
    if (builder.getAttribute('data-restore') === '1') {
      try {
        var dr = JSON.parse(sessionStorage.getItem('hodFormDraft') || 'null');
        if (dr && dr.form) {
          ['academic_year_id', 'semester_id', 'branch_id', 'deadline_at', 'title', 'instructions'].forEach(function (id) {
            var el = document.getElementById(id); if (el && dr.form[id] != null && dr.form[id] !== '') el.value = dr.form[id];
          });
          if (phaseSel && dr.form.phase) { phaseSel.value = dr.form.phase; phaseSel.dispatchEvent(new Event('change')); }
          restoreTT = dr.ttRaw && dr.ttRaw.length ? dr.ttRaw : null;
        }
        var pk = JSON.parse(sessionStorage.getItem('hodPicks') || 'null');
        if (pk && pk.scope === scope && pk.category === catVal()) { picks = pk; indexPicks(); }
      } catch (e) {}
    } else {
      try { sessionStorage.removeItem('hodFormDraft'); sessionStorage.removeItem('hodPicks'); } catch (e) {}
    }
  }

  var deadlineInput = document.getElementById('deadline_at');
  if (deadlineInput && deadlineInput.dataset.deadlines) {
    var limits = JSON.parse(deadlineInput.dataset.deadlines);
    var syncDeadline = function () {
      var phase = val('phase') === 'custom' ? val('title').toLowerCase().replace(/\s/g, '') : val('phase');
      var fixed = limits[[val('academic_year_id'), val('semester_id'), phase].join('-')];
      if (fixed || deadlineInput.readOnly) deadlineInput.value = fixed || '';
      deadlineInput.readOnly = !!fixed;
      document.getElementById('deanDeadlineNote').hidden = !fixed;
      document.getElementById('manualDeadlineNote').hidden = !!fixed;
    };
    ['academic_year_id', 'semester_id', 'phase', 'title'].forEach(function (id) {
      var field = document.getElementById(id);
      if (field) field.addEventListener(id === 'title' ? 'input' : 'change', syncDeadline);
    });
    syncDeadline();
  }
  applyScope();
  if (document.getElementById('branch_id').value) { loadTimetables(); }
})();

(function () {
  var category = document.getElementById('issue-category');
  if (!category) return;
  var field = document.getElementById('issue-location-field');
  var input = document.getElementById('issue-location');
  function updateLocation() {
    var label = category.selectedOptions[0].dataset.locationLabel || '';
    if (field.querySelector('label').textContent !== label) input.value = '';
    field.querySelector('label').textContent = label;
    field.hidden = !label;
    input.disabled = !label;
    input.required = category.selectedOptions[0].hasAttribute('data-location-required');
  }
  category.addEventListener('change', updateLocation);
  window.addEventListener('pageshow', updateLocation);
  updateLocation();
})();

(function () {
  var toggle = document.querySelector('.nav-toggle[aria-controls="portal-navigation"]');
  if (!toggle) return;
  function setOpen(open) {
    document.body.classList.toggle('nav-open', open);
    toggle.setAttribute('aria-expanded', String(open));
  }
  toggle.addEventListener('click', function () {
    setOpen(toggle.getAttribute('aria-expanded') !== 'true');
  });
  document.addEventListener('keydown', function (event) {
    if (event.key === 'Escape' && toggle.getAttribute('aria-expanded') === 'true') {
      setOpen(false);
      toggle.focus();
    }
  });
})();

/* Admin dashboard: ticking a student e-mail department saves it straight away. */
document.addEventListener('change', function (e) {
  var form = e.target.form;
  if (form && form.id === 'mail-departments') form.requestSubmit();
});
