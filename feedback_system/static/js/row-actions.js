/* "More ▾" menus: one open at a time; the open menu is positioned against the
   viewport so tables with their own scrolling never clip it. */
(function () {
  'use strict';
  var menus = document.querySelectorAll('details.ra-more');
  if (!menus.length) return;

  function closeAll(except) {
    menus.forEach(function (d) { if (d !== except && d.open) d.open = false; });
  }
  function place(d) {
    var summary = d.querySelector('summary'), menu = d.querySelector('.ra-menu');
    if (!summary || !menu) return;
    menu.style.position = 'fixed';
    menu.style.right = 'auto';
    menu.style.visibility = 'hidden';
    var r = summary.getBoundingClientRect(), w = menu.offsetWidth, h = menu.offsetHeight;
    var left = Math.max(8, Math.min(r.right - w, window.innerWidth - w - 8));
    var top = r.bottom + 6;
    if (top + h > window.innerHeight - 8 && r.top - h - 6 > 8) top = r.top - h - 6;
    menu.style.left = left + 'px';
    menu.style.top = top + 'px';
    menu.style.visibility = '';
  }
  menus.forEach(function (d) {
    d.addEventListener('toggle', function () {
      if (d.open) { closeAll(d); place(d); }
    });
  });
  document.addEventListener('click', function (e) {
    menus.forEach(function (d) { if (d.open && !d.contains(e.target)) d.open = false; });
  });
  document.addEventListener('keydown', function (e) { if (e.key === 'Escape') closeAll(null); });
  window.addEventListener('resize', function () { closeAll(null); });
  window.addEventListener('scroll', function (e) {
    if (e.target && e.target.closest && e.target.closest('.ra-menu')) return;
    closeAll(null);
  }, true);
})();
