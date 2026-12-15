/* Dean Overview — Quick Actions open their data in a panel below the buttons.
 * Progressive enhancement: each button is still a normal link, so without JavaScript
 * (or on a failed load) it simply opens the full page. */
(function () {
  'use strict';
  var nav = document.querySelector('.dd-shortcuts[data-quick-actions]');
  var panel = document.getElementById('ddQuickPanel');
  if (!nav || !panel || !window.fetch || !window.DOMParser) return;

  var SLOW_MS = 4000;                 /* show the "open full page" hint after this */
  var body = panel.querySelector('[data-qa-body]');
  var heading = panel.querySelector('[data-qa-title]');
  var closeBtn = panel.querySelector('[data-qa-close]');
  var links = Array.prototype.slice.call(nav.querySelectorAll('a[href]'));
  var performancePath = nav.dataset.performanceUrl;
  var active = null;
  var token = 0;
  var inflight = null;                /* AbortController of the request in progress */
  var slowTimer = null;
  var cache = {};                     /* href -> DocumentFragment, kept only while the panel is open */

  function setActive(link) {
    links.forEach(function (a) {
      var on = a === link;
      a.classList.toggle('is-active', on);
      if (on) a.setAttribute('aria-current', 'true'); else a.removeAttribute('aria-current');
    });
    active = link;
  }

  function cancelPending() {
    token++;
    if (inflight) { inflight.abort(); inflight = null; }
    if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; }
    panel.removeAttribute('aria-busy');
  }

  function close() {
    cancelPending();
    setActive(null);
    panel.hidden = true;
    body.textContent = '';
    cache = {};
  }

  function titleOf(link) {
    var s = link.querySelector('strong');
    return s ? s.textContent.trim() : link.textContent.trim();
  }

  function fullPageLink(link, text) {
    var a = document.createElement('a');
    a.href = link.href;
    a.textContent = text;
    return a;
  }

  function showLoading(link) {
    body.textContent = '';
    var p = document.createElement('p');
    p.className = 'dd-qa-loading';
    p.textContent = 'Loading ' + titleOf(link) + '…';
    body.appendChild(p);
    slowTimer = setTimeout(function () {
      var note = document.createElement('p');
      note.className = 'dd-qa-slow';
      note.appendChild(document.createTextNode('Still loading — this page has a lot of data. '));
      note.appendChild(fullPageLink(link, 'Open the full page instead'));
      note.appendChild(document.createTextNode('.'));
      body.appendChild(note);
    }, SLOW_MS);
  }

  function showError(link) {
    body.textContent = '';
    var p = document.createElement('p');
    p.className = 'dd-qa-slow';
    p.appendChild(document.createTextNode('Could not load this inline. '));
    p.appendChild(fullPageLink(link, 'Open the full page'));
    p.appendChild(document.createTextNode('.'));
    body.appendChild(p);
  }

  function render(fragment, hash) {
    body.textContent = '';
    body.appendChild(fragment.cloneNode(true));
    var performance = body.querySelector('[data-performance-filters]');
    if (performance) bindDeanPerformance(performance.closest('.dz').parentElement);
    var target = hash === '#bands' && body.querySelector('#bands');
    (target || panel).scrollIntoView({ behavior: 'smooth', block: target ? 'center' : 'nearest' });
  }

  function open(link, destination) {
    var url = destination || new URL(link.href);
    var initial = !destination;
    cancelPending();
    var mine = token;
    setActive(link);
    heading.textContent = titleOf(link);
    panel.hidden = false;

    if (initial && cache[link.href]) { render(cache[link.href]); return; }

    panel.setAttribute('aria-busy', 'true');
    showLoading(link);
    inflight = new AbortController();

    fetch(url.href, { credentials: 'same-origin', signal: inflight.signal,
                       headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) {
        var sameDestination = new URL(r.url).pathname === url.pathname;
        if (!r.ok || !sameDestination) throw new Error('unavailable');
        return r.text();
      })
      .then(function (html) {
        if (mine !== token) return;               /* a newer click or Close won */
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var main = doc.querySelector('main.container');
        if (!main) throw new Error('no content');
        main.querySelectorAll('script, .flash, #rm-overlay').forEach(function (n) { n.remove(); });
        var frag = document.createDocumentFragment();
        /* importNode copies; it does not move. Iterate a fixed snapshot, never `while (firstChild)`. */
        Array.prototype.slice.call(main.childNodes).forEach(function (n) {
          frag.appendChild(document.importNode(n, true));
        });
        if (url.pathname === performancePath) {
          // Scope event listeners to this render so replacing it drops old handlers.
          var wrapper = document.createElement('div');
          wrapper.appendChild(frag);
          frag.appendChild(wrapper);
        }
        if (initial) cache[link.href] = frag;
        if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; }
        inflight = null;
        panel.removeAttribute('aria-busy');
        render(frag, url.hash);
      })
      .catch(function (err) {
        if (mine !== token || (err && err.name === 'AbortError')) return;
        if (slowTimer) { clearTimeout(slowTimer); slowTimer = null; }
        inflight = null;
        panel.removeAttribute('aria-busy');
        showError(link);
      });
  }

  body.addEventListener('submit', function (event) {
    if (!active) return;
    var performanceForm = active.pathname === performancePath && event.target.matches("[data-performance-filters]");
    if (!performanceForm && !event.target.matches("[data-publication-filter]")) return;
    event.preventDefault();
    var url = new URL(active.href);
    url.search = new URLSearchParams(new FormData(event.target));
    open(active, url);
  });

  body.addEventListener('click', function (event) {
    if (!active || active.pathname !== performancePath || event.defaultPrevented ||
        event.button || event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = event.target.closest('.dz a[href]');
    if (!link || link.origin !== location.origin || link.pathname !== performancePath) return;
    event.preventDefault();
    open(active, new URL(link.href));
  });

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
    if (e.key === 'Escape' && !panel.hidden &&
        !document.querySelector('dialog[open], #rm-overlay:not([hidden])')) close();
  }, true);
})();
