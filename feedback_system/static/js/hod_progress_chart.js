/* Clear dependent filters when the department or semester changes. */
document.querySelectorAll('select[data-pg-autosubmit]').forEach(function (select) {
  select.addEventListener('change', function () {
    var form = select.form;
    if (select.name === 'branch_id') form.elements.pg_sem.value = 'all';
    if (select.name === 'branch_id' || select.name === 'pg_sem') form.elements.pg_tt.value = 'all';
    form.submit();
  });
});

// Confirm before e-mailing students, and block a double click while it sends.
document.querySelectorAll('form[data-pg-confirm]').forEach(function (form) {
  form.addEventListener('submit', function (event) {
    if (!window.confirm(form.dataset.pgConfirm)) { event.preventDefault(); return; }
    var button = form.querySelector('button');
    button.disabled = true;
    button.textContent = 'Sending…';
  });
});

// Load only the selected Dean group. The same link renders the full Overview without JS.
const pendingPanel = document.getElementById('pending-students');
if (pendingPanel && pendingPanel.showModal) {
  const slot = pendingPanel.querySelector('.rd-slot');
  if (pendingPanel.open) {
    pendingPanel.removeAttribute('open');
    pendingPanel.showModal();
  }
  let trigger;
  let controller;
  document.querySelectorAll('#progress .pg-pending').forEach(link => {
    link.setAttribute('aria-controls', pendingPanel.id);
    link.setAttribute('aria-haspopup', 'dialog');
    link.addEventListener('click', async event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (controller) controller.abort();
      controller = new AbortController();
      const signal = controller.signal;
      trigger = link;
      slot.textContent = 'Loading pending students…';
      pendingPanel.showModal();
      try {
        const response = await fetch(link.href, {signal, headers: {'X-Pending-Panel': '1'}});
        if (response.redirected) {
          window.location.assign(response.url);
          return;
        }
        if (!response.ok) throw new Error();
        const content = await response.text();
        if (!signal.aborted) slot.innerHTML = content;
      } catch (error) {
        if (!signal.aborted) slot.textContent = 'Could not load pending students. Refresh the overview and try again.';
      }
    });
  });
  pendingPanel.addEventListener('click', event => {
    if (event.target === pendingPanel) pendingPanel.close();
  });
  pendingPanel.addEventListener('close', () => {
    if (controller) controller.abort();
    slot.replaceChildren();
    if (trigger) trigger.focus({preventScroll: true});
  });
}
