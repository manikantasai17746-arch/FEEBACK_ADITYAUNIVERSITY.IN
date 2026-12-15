(() => {
  const byId = id => document.getElementById(id);
  const rows = Array.from(document.querySelectorAll('.code-row'));
  const search = byId('code-search');
  const filter = byId('code-filter');
  const edit = byId('edit-dialog');

  function filterRows() {
    const q = search.value.trim().toLowerCase();
    let count = 0;
    for (const row of rows) {
      const { name, code, email, status } = row.dataset;
      row.hidden = ![name, code, email].some(s => s.toLowerCase().includes(q))
        || (filter.value !== '' && status !== filter.value);
      if (!row.hidden) count++;
    }
    byId('code-count').textContent = count + ' of ' + rows.length + ' teachers';
    byId('no-teachers').hidden = count !== 0;
  }

  search.addEventListener('input', filterRows);
  filter.addEventListener('change', filterRows);
  for (const row of rows) {
    row.querySelector('.edit-address').addEventListener('click', () => {
      const data = row.dataset;
      edit.querySelector('form').action = data.edit;
      edit.querySelector('.recipient').textContent = data.name + ' (' + data.code + ')';
      edit.querySelector('[name=email]').value = data.email;
      edit.showModal();
    });
  }
  edit.querySelector('.cancel').addEventListener('click', () => edit.close());
  filterRows();
})();
