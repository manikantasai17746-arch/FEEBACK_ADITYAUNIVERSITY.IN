/* Dean Overview — Quick Actions open their data in a panel below the buttons.
 * Progressive enhancement: each button is still a normal link, so without JavaScript
 * (or on a failed load) it simply opens the full page. */
(function () {
  'use strict';
  var nav = document.querySelector('.dd-shortcuts[data-quick-actions]');
  var panel = document.getElementById('ddQuickPanel');
  if (!nav || !panel || !window.fetch || !window.DOMParser) return;

  var body = panel.querySelector('[data-qa-body]');
  var heading = panel.querySelector('[data-qa-title]');
  var closeBtn = panel.querySelector('[data-qa-close]');
  var links = Array.prototype.slice.call(nav.querySelectorAll('a[href]'));
  var active = null;
  var token = 0;

  function setActive(link) {
    links.forEach(function (a) {
      var on = a === link;
      a.classList.toggle('is-active', on);
      if (on) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
    active = link;
  }

  function close() {
    token++;
    setActive(null);
    panel.hidden = true;
    body.textContent = '';
    nav.removeAttribute('aria-controls');
  }

  function titleOf(link) {
    var s = link.querySelector('strong');
    return s ? s.textContent.trim() : link.textContent.trim();
  }

  function open(link) {
    var mine = ++token;
    setActive(link);
    heading.textContent = titleOf(link);
    panel.hidden = false;
    panel.setAttribute('aria-busy', 'true');
    body.textContent = 'Loading…';

    fetch(link.href, { credentials: 'same-origin', headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) {
        if (!r.ok || r.redirected && new URL(r.url).pathname !== new URL(link.href).pathname) {
          throw new Error('unavailable');
        }
        return r.text();
      })
      .then(function (html) {
        if (mine !== token) return;               /* a newer click or Close won */
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var main = doc.querySelector('main.container');
        if (!main) throw new Error('no content');
        main.querySelectorAll('script, .flash').forEach(function (n) { n.remove(); });
        body.textContent = '';
        while (main.firstChild) body.appendChild(document.importNode(main.firstChild, true));
        panel.removeAttribute('aria-busy');
        panel.scrollIntoView({ behavior: 'smooth', block: 'nearest' });
      })
      .catch(function () {
        if (mine !== token) return;
        window.location.href = link.href;          /* fall back to the full page */
      });
  }

  links.forEach(function (a) {
    a.addEventListener('click', function (e) {
      if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
      e.preventDefault();
      if (a === active) return;                    /* already showing */
      open(a);
    });
  });
  closeBtn.addEventListener('click', close);
  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !panel.hidden) close();
  });
})();
