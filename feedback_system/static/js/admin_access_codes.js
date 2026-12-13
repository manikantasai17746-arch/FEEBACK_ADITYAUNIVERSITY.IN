(() => {
  const byId = id => document.getElementById(id);
  const rows = Array.from(document.querySelectorAll('.code-row'));
  const search = byId('code-search');
  const filter = byId('code-filter');
  const all = byId('select-visible');
  const bulk = byId('send-selected');
  const edit = byId('edit-dialog');
  const confirm = byId('send-dialog');
  const progress = byId('send-progress');
  const pick = row => row.querySelector('.pick');
  const selected = () => rows.filter(row => !row.hidden && pick(row).checked && !pick(row).disabled);
  let pending = [];
  let busy = false;

  function refresh() {
    const eligible = rows.filter(row => !row.hidden && !pick(row).disabled);
    const n = selected().length;
    all.checked = n > 0 && n === eligible.length;
    all.indeterminate = n > 0 && n < eligible.length;
    all.disabled = busy || !eligible.length;
    bulk.disabled = busy || !n;
    bulk.textContent = 'Send selected (' + n + ')';
  }

  function filterRows() {
    const q = search.value.trim().toLowerCase();
    let count = 0;
    for (const row of rows) {
      const { name, code, email, status } = row.dataset;
      row.hidden = ![name, code, email].some(s => s.toLowerCase().includes(q))
        || (filter.value !== '' && status !== filter.value);
      if (row.hidden) pick(row).checked = false;
      else count++;
    }
    byId('code-count').textContent = count + ' of ' + rows.length + ' teachers';
    byId('no-teachers').hidden = count !== 0;
    refresh();
  }

  function review(list) {
    if (busy || !list.length) return;
    pending = list;
    byId('recipients').replaceChildren(...list.map(row => {
      const li = document.createElement('li');
      const { name, code, email } = row.dataset;
      li.textContent = name + ' (' + code + ') · ' + email;
      return li;
    }));
    byId('confirm-send').textContent = list.length === 1 ? 'Send code' : 'Send ' + list.length + ' codes';
    confirm.showModal();
  }

  search.addEventListener('input', filterRows);
  filter.addEventListener('change', filterRows);
  all.addEventListener('change', () => {
    for (const row of rows) {
      if (!row.hidden && !pick(row).disabled) pick(row).checked = all.checked;
    }
    refresh();
  });
  for (const row of rows) {
    pick(row).addEventListener('change', refresh);
    row.querySelector('.send-one').addEventListener('click', () => review([row]));
    row.querySelector('.edit-address').addEventListener('click', () => {
      const data = row.dataset;
      edit.querySelector('form').action = data.edit;
      edit.querySelector('.recipient').textContent = data.name + ' (' + data.code + ')';
      edit.querySelector('[name=email]').value = data.email;
      edit.showModal();
    });
  }
  for (const dialog of [edit, confirm]) {
    dialog.querySelector('.cancel').addEventListener('click', () => dialog.close());
  }
  bulk.addEventListener('click', () => review(selected()));
  byId('confirm-send').addEventListener('click', async () => {
    if (busy || !pending.length) return;
    busy = true;
    confirm.close();
    const list = pending;
    pending = [];
    // Sequential requests keep each SMTP operation within a separate serverless request.
    const controls = document.querySelectorAll('.codes :enabled');
    controls.forEach(control => { control.disabled = true; });
    progress.hidden = false;
    let sent = 0;
    let attempted = 0;
    try {
      for (const row of list) {
        attempted++;
        progress.textContent = 'Sending ' + attempted + ' of ' + list.length + '. Keep this page open.';
        const note = row.querySelector('.code-note');
        const badge = row.querySelector('.code-status');
        note.hidden = true;
        try {
          const response = await fetch(row.dataset.send, {
            method: 'POST',
            headers: { 'Accept': 'application/json',
              'X-CSRF-Token': document.querySelector('meta[name="csrf-token"]').content },
            body: new URLSearchParams({expected_email: row.dataset.email})
          });
          const result = await response.json();
          if (response.ok && result.sent) {
            sent++;
            row.dataset.status = badge.textContent = 'Sent';
            row.querySelector('time').textContent = result.last_sent;
            row.querySelector('.send-one').textContent = 'Resend code';
            pick(row).checked = false;
          } else {
            row.dataset.status = badge.textContent = 'Send failed';
            note.textContent = result.error || 'Check this teacher before trying again.';
            note.hidden = false;
            if (response.status === 403 || response.status === 401 ||
                (response.status === 400 && result.error?.includes('CSRF'))) break;
          }
        } catch {
          note.textContent = 'Status unknown. Refresh and check the last sent time before retrying.';
          note.hidden = false;
          break;
        }
      }
    } finally {
      controls.forEach(control => { control.disabled = false; });
      busy = false;
      progress.textContent = sent + ' sent · ' + (attempted - sent) + ' need review · '
        + (list.length - attempted) + ' remaining';
      if (attempted !== sent) filter.value = '';
      filterRows();
    }
  });
  filterRows();
})();
