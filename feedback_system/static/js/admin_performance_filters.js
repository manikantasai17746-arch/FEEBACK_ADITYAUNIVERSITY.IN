// Refresh the dependent options only (Dean -> HOD -> Department -> Semester). The optional filters
// (academic year, timetable, teacher, subject) follow every upper filter. Scores load on Apply.
const adminPerfRequests = new WeakMap();
const ADMIN_PERF_OPTIONAL = ['academic_year_id', 'timetable_id', 'teacher_id', 'subject_code'];
const ADMIN_PERF_DEPENDENTS = {
  dean_id: ['hod_id', 'branch_id', 'semester_id'].concat(ADMIN_PERF_OPTIONAL),
  hod_id: ['branch_id', 'semester_id'].concat(ADMIN_PERF_OPTIONAL),
  branch_id: ['semester_id'].concat(ADMIN_PERF_OPTIONAL),
  semester_id: ADMIN_PERF_OPTIONAL,
  category: ADMIN_PERF_OPTIONAL,
  phase: ADMIN_PERF_OPTIONAL,
  academic_year_id: ['semester_id'],
};
document.addEventListener('change', async function (event) {
  const field = event.target;
  if (!field.matches('[data-performance-filters] select')) return;
  const form = field.form;
  const results = document.querySelector('[data-performance-results]');
  if (results) results.hidden = true;
  const status = form.querySelector('[role="status"]');
  const names = ADMIN_PERF_DEPENDENTS[field.name];
  if (!names) { status.textContent = 'Click Apply to update results.'; return; }

  const previous = adminPerfRequests.get(form);
  if (previous) previous.abort();
  const controller = new AbortController();
  adminPerfRequests.set(form, controller);
  const dependents = names.map(n => form.elements[n]);
  // An optional pick is kept if it is still on offer after the refresh; the others are reset.
  const kept = new Map(dependents.filter(s => ADMIN_PERF_OPTIONAL.includes(s.name) && field.name !== 'academic_year_id')
    .map(s => [s.name, s.value]));
  for (const select of dependents) { select.value = ''; select.options.length = 1; }
  const url = new URL(form.action);
  const params = new URLSearchParams(new FormData(form));
  params.set('options_only', '1');          // keeps the server from scoring while options refresh
  url.search = params;
  const apply = form.querySelector('button[type="submit"]');
  dependents.forEach(s => { s.disabled = true; });
  apply.disabled = true;
  status.textContent = 'Updating options…';
  try {
    const response = await fetch(url, {signal: controller.signal});
    if (!response.ok) throw new Error();
    const doc = new DOMParser().parseFromString(await response.text(), 'text/html');
    const fresh = doc.querySelector('[data-performance-filters]');
    if (!fresh) throw new Error();
    if (controller.signal.aborted) return;
    for (const select of dependents) {
      select.replaceChildren(...Array.from(fresh.elements[select.name].options));
      // Moving the options over can leave the last one selected: always land on the placeholder,
      // or on the earlier optional pick if it is still on offer.
      const wanted = kept.get(select.name);
      select.value = (wanted && Array.from(select.options).some(o => o.value === wanted)) ? wanted : '';
    }
    const notice = document.querySelector('[data-semester-notice]');
    const freshNotice = doc.querySelector('[data-semester-notice]');
    if (notice && freshNotice) {
      notice.textContent = freshNotice.textContent;
      notice.hidden = freshNotice.hidden;
    }
    status.textContent = '';
  } catch (error) {
    if (controller.signal.aborted) return;
    status.textContent = 'Could not load options. Change the selection to retry.';
  } finally {
    if (!controller.signal.aborted) {
      dependents.forEach(s => { s.disabled = false; });
      apply.disabled = false;
      adminPerfRequests.delete(form);
    }
  }
});
