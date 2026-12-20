(() => {
  const department = document.querySelector('#cmp-department');
  if (department) {
    department.addEventListener('change', () => {
      department.form.elements.semester_id.value = '';
    });
  }
  const group = document.querySelector('.cmp-trends');
  if (!group) return;
  const rows = [...document.querySelectorAll('.cmp-table tr[data-trend]')];
  const buttons = group.querySelectorAll('[data-filter]');
  const status = document.querySelector('.cmp-status');

  function show(filter) {
    let count = 0;
    for (const row of rows) {
      row.hidden = !!filter && row.dataset.trend !== filter;
      if (!row.hidden) count++;
    }
    for (const body of document.querySelectorAll('.cmp-table tbody')) {
      body.hidden = !body.querySelector('tr[data-trend]:not([hidden])');
    }
    for (const button of buttons) {
      button.setAttribute('aria-pressed', String(button.dataset.filter === filter));
    }
    status.textContent = 'Showing ' + count + ' of ' + rows.length + ' subject results.' +
      (filter ? ' Select the active trend again to show all.' : '');
  }

  for (const button of buttons) {
    const count = rows.filter(row => row.dataset.trend === button.dataset.filter).length;
    button.querySelector('strong').textContent = count;
    button.disabled = !count;
    button.addEventListener('click', () => {
      show(button.getAttribute('aria-pressed') === 'true' ? null : button.dataset.filter);
    });
  }
  show(null);
  group.hidden = false;
})();
