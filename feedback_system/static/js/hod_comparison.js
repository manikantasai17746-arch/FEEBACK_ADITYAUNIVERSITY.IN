(() => {
  const department = document.querySelector('#cmp-department');
  const hod = document.querySelector('#cmp-hod');
  const timetable = document.querySelector('#cmp-timetable');
  const prompt = document.querySelector('#cmp-prompt');
  if (timetable) {
    const form = timetable.form;
    const semester = form.elements.semester_id;
    const apply = form.querySelector('button');
    const initialPrompt = 'Select at least one filter and click Apply to see results.';
    function updatePrompt() {
      if (!prompt) return;
      prompt.textContent = form.querySelector('select option:checked:not([value=""])') || form.elements.teacher?.value
        ? 'Click Apply to see results for the selected filters.' : initialPrompt;
    }
    let pending;
    const fill = (select, items, selected) => {
      select.replaceChildren(select.options[0], ...items);
      select.value = selected || '';
    };
    async function refresh(changed) {
      if (changed === hod) fill(department, []);
      if (changed !== semester) fill(semester, []);
      fill(timetable, []);
      if (pending) pending.abort();
      const request = new AbortController();
      pending = request;
      const params = new URLSearchParams(new FormData(form));
      params.set('options_only', '1');
      const waiting = [timetable];
      if (changed !== semester) waiting.push(semester);
      if (changed === hod) waiting.push(department);
      for (const field of [...waiting, apply]) field.disabled = true;
      prompt.textContent = 'Loading available filters...';
      try {
        const response = await fetch('?' + params, {signal: request.signal, cache: 'no-store'});
        if (!response.ok) throw new Error();
        const data = await response.json();
        if (pending !== request) return;
        fill(department, data.departments.map(b => new Option(b.code + ' \u2014 ' + b.name, b.id)), data.branch_id);
        fill(semester, data.semesters.map(s => new Option('Sem ' + s.number, s.id)), data.semester_id);
        fill(timetable, data.timetables.map(code => new Option(code, code)));
        updatePrompt();
        apply.disabled = false;
      } catch (error) {
        if (pending !== request) return;
        prompt.textContent = 'Could not load filters. Change the selection or reset to try again.';
      } finally {
        if (pending === request) {
          for (const field of [department, semester, timetable]) field.disabled = false;
          pending = null;
        }
      }
    }
    form.addEventListener('change', event => {
      const field = event.target;
      const notice = document.querySelector('#cmp-semester-notice');
      if (notice) notice.hidden = true;
      updatePrompt();
      if (field === department || field === hod) semester.value = '';
      if (field === department || field === hod || field === semester) {
        timetable.value = '';
        if (hod) refresh(field);
      }
    });
  }
  if (prompt && timetable) {
    timetable.form.addEventListener('change', () => {
      for (const panel of document.querySelectorAll('#score-bands, #subjects')) panel.hidden = true;
      prompt.hidden = false;
    });
  }
  const group = document.querySelector('.cmp-trends');
  if (!group) return;
  const rows = [...document.querySelectorAll('.cmp-table tr[data-trend]')];
  const buttons = [...group.querySelectorAll('[data-filter]')];
  const status = document.querySelector('.cmp-status');
  const empty = document.querySelector('.cmp-empty');
  const clear = document.querySelector('.cmp-clear');
  const bandTabs = [...document.querySelectorAll('.band-tab')];
  const pdfLink = document.querySelector('.js-comparison-pdf');
  // The table is filtered by two independent things that combine: the trend tile and the score-band card.
  const state = { trend: null, band: null };

  const inBand = row => !state.band || row.dataset.band === state.band;
  const bandName = key => {
    const tab = bandTabs.find(t => t.dataset.band === key);
    const label = tab && tab.querySelector('.band-label');
    return label ? label.textContent.trim() : key;
  };

  function apply() {
    for (const tab of bandTabs) {
      const active = state.band === tab.dataset.band;
      tab.classList.toggle('active', active);
      tab.setAttribute('aria-expanded', String(active));
    }
    let count = 0;
    for (const row of rows) {
      row.hidden = !(inBand(row) && (!state.trend || row.dataset.trend === state.trend));
      if (!row.hidden) count++;
    }
    for (const body of document.querySelectorAll('.cmp-table tbody')) {
      const visible = body.querySelectorAll('tr[data-trend]:not([hidden])');
      body.hidden = !visible.length;
      if (visible.length) {
        const teacher = body.querySelector('.cmp-teacher');
        teacher.rowSpan = visible.length;
        if (teacher.parentElement !== visible[0]) visible[0].prepend(teacher);
      }
    }
    for (const button of buttons) {
      const n = rows.filter(row => inBand(row) && row.dataset.trend === button.dataset.filter).length;
      button.querySelector('strong').textContent = n;
      button.classList.toggle('is-empty', !n);
      button.setAttribute('aria-pressed', String(button.dataset.filter === state.trend));
    }
    const parts = [];
    if (state.band) parts.push(bandName(state.band));
    if (state.trend) parts.push(state.trend);
    status.textContent = 'Showing ' + count + ' of ' + rows.length + ' subject results.' +
      (parts.length ? ' Filtered by ' + parts.join(' + ') + '.' : '');
    if (empty) empty.hidden = count > 0;
    if (clear) clear.hidden = !parts.length;
    // The PDF holds what the table shows: carry the picked score band and trend tile along.
    if (pdfLink) {
      const url = new URL(pdfLink.getAttribute('href'), window.location.href);
      for (const key of ['band', 'trend']) {
        if (state[key]) url.searchParams.set(key, state[key]); else url.searchParams.delete(key);
      }
      pdfLink.setAttribute('href', url.pathname + url.search);
    }
  }

  for (const button of buttons) {
    button.addEventListener('click', () => {
      state.trend = button.getAttribute('aria-pressed') === 'true' ? null : button.dataset.filter;
      apply();
    });
  }
  for (const tab of bandTabs) {
    tab.addEventListener('click', event => {
      event.preventDefault();
      state.band = state.band === tab.dataset.band ? null : tab.dataset.band;
      apply();
      // Show the filtered table: there is no band list above any more.
      const target = document.querySelector('#subjects');
      if (state.band && target) {
        const calm = window.matchMedia('(prefers-reduced-motion: reduce)').matches;
        target.scrollIntoView({behavior: calm ? 'auto' : 'smooth', block: 'start'});
      }
    });
  }
  if (clear) clear.addEventListener('click', () => { state.trend = state.band = null; apply(); });
  apply();
  group.hidden = false;
})();
