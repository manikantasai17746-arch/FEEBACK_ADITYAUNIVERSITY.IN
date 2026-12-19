// Refresh dependent options only. Scores load on Apply, including in Quick Actions.
const performanceRequests = new WeakMap();
const FIELD_LABELS = {hod_id: 'HOD', branch_id: 'Department', semester_id: 'Semester',
                      category: 'Faculty type', phase: 'Phase'};

function showNotice(form, text) {
  const box = form.closest('.dz').querySelector('[data-semester-notice]');
  if (!box) return;
  box.textContent = text;
  box.hidden = !text;
}

// Apply never fails silently: name what is missing, or say there is no active semester.
document.addEventListener('submit', function (event) {
  const form = event.target;
  if (!form.matches('[data-performance-filters]')) return;
  const status = form.querySelector('[role="status"]');
  const missing = Object.keys(FIELD_LABELS).filter(name => form.elements[name] && !form.elements[name].value);
  if (missing.length) {
    event.preventDefault();
    const notice = form.closest('.dz').querySelector('[data-semester-notice]');
    if (missing.includes('semester_id') && notice && !notice.hidden) {
      status.textContent = 'No active semesters to show for this selection.';
    } else {
      status.textContent = 'Please select: ' + missing.map(name => FIELD_LABELS[name]).join(', ') + '.';
    }
    form.elements[missing[0]].focus();
    return;
  }
  status.textContent = 'Loading results…';
});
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

  showNotice(form, '');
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
    // The server says when the picked HOD / department has no active semester left.
    const fresh = doc.querySelector('[data-semester-notice]');
    showNotice(form, fresh && !fresh.hidden ? fresh.textContent.trim() : '');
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
