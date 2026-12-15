// Refresh dependent options only. Scores load on Apply, including in Quick Actions.
const performanceRequests = new WeakMap();
document.addEventListener('change', async function (event) {
  const field = event.target;
  if (!field.matches('[data-performance-filters] select')) return;
  const form = field.form;
  const results = form.closest('.dz').querySelector('[data-performance-results]');
  if (results) results.hidden = true;
  const status = form.querySelector('[role="status"]');
  if (field.name !== 'hod_id' && field.name !== 'branch_id') {
    if (!performanceRequests.has(form)) status.textContent = 'Click Apply to update results.';
    return;
  }

  const previous = performanceRequests.get(form);
  if (previous) previous.abort();
  const controller = new AbortController();
  performanceRequests.set(form, controller);
  const department = form.elements.branch_id;
  const semester = form.elements.semester_id;
  const changeHod = field.name === 'hod_id';
  if (changeHod) department.value = '';
  semester.value = '';
  const dependents = changeHod ? [department, semester] : [semester];
  for (const select of dependents) select.options.length = 1;
  const url = new URL(form.action);
  url.search = new URLSearchParams(new FormData(form));
  // Always omit semester so the server skips scoring, even on rapid changes.
  url.searchParams.delete('semester_id');
  const apply = form.querySelector('button[type="submit"]');
  department.disabled = changeHod;
  semester.disabled = apply.disabled = true;
  status.textContent = 'Updating options…';
  try {
    const response = await fetch(url, {signal: controller.signal});
    if (!response.ok) throw new Error();
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    const options = doc.querySelector('[data-performance-filters]');
    if (!options) throw new Error();
    if (controller.signal.aborted) return;
    for (const select of dependents) {
      select.replaceChildren(...Array.from(options.elements[select.name].options));
    }
    status.textContent = '';
  } catch (error) {
    if (controller.signal.aborted) return;
    status.textContent = 'Could not load options. Change the selection to retry.';
  } finally {
    if (!controller.signal.aborted) {
      department.disabled = semester.disabled = apply.disabled = false;
      performanceRequests.delete(form);
    }
  }
});
