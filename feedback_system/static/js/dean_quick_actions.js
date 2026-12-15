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
    body.appendChild(fragment);
    var performance = body.querySelector('[data-performance-filters]');
    if (performance) bindDeanPerformance(performance.closest('.dz').parentElement);
    if (body.querySelector('.trp')) bindDeanTeacherReports();
    if (body.querySelector('#complaint-excel-dialog')) {
      bindComplaintBulk();
      bindComplaintExport();
    }
    var target = hash === '#bands' && body.querySelector('#bands');
    (target || panel).scrollIntoView({ behavior: 'smooth', block: target ? 'center' : 'nearest' });
  }

  function open(link, destination, postData) {
    var url = destination || new URL(link.href);
    cancelPending();
    var mine = token;
    setActive(link);
    heading.textContent = titleOf(link);
    panel.hidden = false;

    panel.setAttribute('aria-busy', 'true');
    showLoading(link);
    inflight = new AbortController();

    fetch(url.href, { method: postData ? 'POST' : 'GET', body: postData,
                       credentials: 'same-origin', signal: inflight.signal,
                       headers: { 'X-Requested-With': 'fetch' } })
      .then(function (r) {
        var sameDestination = new URL(r.url).pathname === link.pathname;
        if (!r.ok || !sameDestination) throw new Error('unavailable');
        return r.text();
      })
      .then(function (html) {
        if (mine !== token) return;               /* a newer click or Close won */
        var doc = new DOMParser().parseFromString(html, 'text/html');
        var main = doc.querySelector('main.container');
        if (!main) throw new Error('no content');
        main.querySelectorAll('script:not([type="application/json"]), main > .flash-info, #rm-overlay').forEach(function (n) { n.remove(); });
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
    if (!active || event.defaultPrevented) return;
    var form = event.target;
    if (form.matches('[data-performance-filters], [data-publication-filter], .filter-bar') &&
        form.method === 'get') {
      event.preventDefault();
      var url = new URL(active.href);
      url.search = new URLSearchParams(new FormData(form));
      open(active, url);
      return;
    }
    // Only handle writes that redirect to the same Quick Action. Keep downloads native.
    if (form.method !== 'post' || !(form.closest('.rel-dialog') ||
        form.id === 'complaint-bulk' || form.elements.namedItem('prior_status'))) return;
    var action = new URL(form.action);
    if (action.origin !== location.origin || !action.pathname.startsWith(active.pathname + '/')) return;
    event.preventDefault();
    var data = new FormData(form);
    if (event.submitter && event.submitter.name) data.append(event.submitter.name, event.submitter.value);
    open(active, action, data);
  });

  body.addEventListener('click', function (event) {
    if (!active || event.defaultPrevented || event.button ||
        event.metaKey || event.ctrlKey || event.shiftKey || event.altKey) return;
    var link = event.target.closest('a[href]:not([download]):not([target])');
    if (!link || link.origin !== location.origin) return;
    var target = links.find(function (item) { return item.pathname === link.pathname; });
    if (!target) return;
    event.preventDefault();
    open(target, new URL(link.href));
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
