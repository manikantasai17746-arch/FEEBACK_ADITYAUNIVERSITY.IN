(() => {
  const department = document.querySelector('#cmp-department');
  if (department) {
    department.addEventListener('change', () => {
      department.form.elements.semester_id.value = '';
    });
  }
  const hod = document.querySelector('#cmp-hod');
  if (hod && department) {
    hod.addEventListener('change', () => {
      department.value = '';
      department.dispatchEvent(new Event('change'));
    });
  }
  const timetable = document.querySelector('#cmp-timetable');
  if (timetable) {
    for (const parent of [department, timetable.form.elements.semester_id, timetable.form.elements.academic_year_id]) {
      if (parent) parent.addEventListener('change', () => { timetable.value = ''; });
    }
  }
  const prompt = document.querySelector('#cmp-prompt');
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
