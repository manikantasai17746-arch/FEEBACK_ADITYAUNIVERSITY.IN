const viewer = document.getElementById('teacher-viewer');
const directory = document.querySelector('.teachers-panel');
directory.addEventListener('click', event => {
  const link = event.target.closest('.teacher-portrait');
  if (!link || event.ctrlKey || event.metaKey || event.shiftKey) return;
  event.preventDefault();
  const name = link.closest('.teacher-row').getAttribute('aria-label');
  viewer.querySelector('strong').textContent = name;
  const image = viewer.querySelector('img');
  image.alt = name;
  image.src = link.href;
  viewer.showModal();
});
viewer.addEventListener('click', event => {
  if (event.target === viewer) viewer.close();
});
document.addEventListener('click', event => {
  const menu = directory.querySelector('details[open]');
  if (menu && !menu.contains(event.target)) menu.open = false;
});
directory.addEventListener('keydown', event => {
  const menu = event.target.closest('details[open]');
  if (menu && event.key === 'Escape') {
    menu.open = false;
    menu.querySelector('summary').focus();
  }
});
