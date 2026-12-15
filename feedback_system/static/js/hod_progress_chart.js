/* Clear dependent filters when the department or semester changes. */
document.querySelectorAll('select[data-pg-autosubmit]').forEach(function (select) {
  select.addEventListener('change', function () {
    var form = select.form;
    if (select.name === 'branch_id') form.elements.pg_sem.value = 'all';
    if (select.name === 'branch_id' || select.name === 'pg_sem') form.elements.pg_tt.value = 'all';
    form.submit();
  });
});

// Load only the selected Dean group. The same link renders the full Overview without JS.
const pendingPanel = document.getElementById('pending-students');
if (pendingPanel) {
  let trigger;
  let controller;
  document.querySelectorAll('#progress .pg-pending').forEach(link => {
    link.setAttribute('aria-controls', pendingPanel.id);
    link.addEventListener('click', async event => {
      if (event.ctrlKey || event.metaKey || event.shiftKey || event.altKey) return;
      event.preventDefault();
      if (controller) controller.abort();
      controller = new AbortController();
      const signal = controller.signal;
      trigger = link;
      pendingPanel.hidden = false;
      pendingPanel.textContent = 'Loading pending students…';
      pendingPanel.focus();
      try {
        const response = await fetch(link.href, {signal, headers: {'X-Pending-Panel': '1'}});
        if (response.redirected) {
          window.location.assign(response.url);
          return;
        }
        if (!response.ok) throw new Error();
        const content = await response.text();
        if (!signal.aborted) pendingPanel.innerHTML = content;
      } catch (error) {
        if (!signal.aborted) pendingPanel.textContent = 'Could not load pending students. Refresh the overview and try again.';
      }
    });
  });
  pendingPanel.addEventListener('click', event => {
    if (!trigger || !event.target.closest('[data-close-pending]')) return;
    event.preventDefault();
    pendingPanel.hidden = true;
    pendingPanel.replaceChildren();
    trigger.focus();
  });
}
