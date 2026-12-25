/* Back-to-top / to-bottom button: a gold ring with a chevron, bottom-right.  At the top
   of a page it points down and jumps to the bottom; once the page has scrolled it points up
   and takes the reader back to the top.  Adds itself to any page that loads this file (no
   markup needed) and does nothing when the page does not scroll. */
(function () {
  if (window.__backToTop) return;
  window.__backToTop = true;

  var css = document.createElement('style');
  css.textContent =
    '.btt{position:fixed;right:22px;bottom:22px;z-index:60;width:48px;height:48px;padding:0;' +
    'border-radius:50%;border:2px solid #d4a017;background:rgba(11,23,38,.92);color:#e6b422;' +
    'display:flex;align-items:center;justify-content:center;cursor:pointer;' +
    'box-shadow:0 6px 18px rgba(0,0,0,.28);opacity:0;visibility:hidden;transform:translateY(10px);' +
    'transition:opacity .2s,transform .2s,visibility .2s,background .15s,color .15s}' +
    '.btt.show{opacity:1;visibility:visible;transform:none}' +
    '.btt svg{transition:transform .25s}.btt.down svg{transform:rotate(180deg)}' +
    '.btt:hover,.btt:focus-visible{background:#d4a017;color:#0b1726;outline:none}' +
    '.btt:focus-visible{box-shadow:0 0 0 3px rgba(212,160,23,.45)}' +
    '.btt svg{width:22px;height:22px;display:block}' +
    '@media (max-width:560px){.btt{right:14px;bottom:14px;width:44px;height:44px}}' +
    '@media print{.btt{display:none}}';
  document.head.appendChild(css);

  var btn = document.createElement('button');
  btn.type = 'button';
  btn.className = 'btt';
  btn.setAttribute('aria-label', 'Back to top');
  btn.title = 'Back to top';
  var goingDown = false;
  btn.innerHTML = '<svg viewBox="0 0 24 24" fill="none" stroke="currentColor" stroke-width="2.6" ' +
    'stroke-linecap="round" stroke-linejoin="round" aria-hidden="true"><path d="M6 15l6-6 6 6"/></svg>';

  function scrollTop() {
    return window.pageYOffset || document.documentElement.scrollTop || 0;
  }
  function update() {
    var scrolls = document.documentElement.scrollHeight > window.innerHeight * 1.4;
    goingDown = scrollTop() <= 320;           // at the top: the button leads to the bottom
    btn.classList.toggle('show', scrolls);
    btn.classList.toggle('down', goingDown);
    var label = goingDown ? 'Go to bottom' : 'Back to top';
    btn.setAttribute('aria-label', label);
    btn.title = label;
  }
  btn.addEventListener('click', function () {
    var calm = window.matchMedia && window.matchMedia('(prefers-reduced-motion: reduce)').matches;
    var bottom = Math.max(document.documentElement.scrollHeight, document.body.scrollHeight);
    window.scrollTo({ top: goingDown ? bottom : 0, behavior: calm ? 'auto' : 'smooth' });
  });
  window.addEventListener('scroll', update, { passive: true });
  window.addEventListener('resize', update);

  function mount() { document.body.appendChild(btn); update(); }
  if (document.body) mount(); else document.addEventListener('DOMContentLoaded', mount);
})();
