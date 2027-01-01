/* Loading screen: shows the university logo while the browser navigates or submits a
   form. It never blocks anything that does not leave the page (new tabs, downloads, '#'
   links, forms that a script cancels). It stays until the next page arrives; a file download
   (signalled by the ffs_download cookie), Escape or a 5-minute safety limit also hide it. */
(function () {
  var template = document.getElementById('ffs-loader-template');
  if (!template) return;
  var feedbackArrival = template.hasAttribute('data-feedback-arrival');
  var feedbackPending = false;
  var el = null, showTimer = null, hideTimer = null, downloadTimer = null;

  function build() {
    if (el) return el;
    el = template.content.firstElementChild.cloneNode(true);
    // On arrival the loader starts before the portal theme script has run.
    if (feedbackArrival || document.body.classList.contains('landing-page')) {
      try { el.classList.toggle('is-dark', localStorage.getItem('ffs_dark') === '1'); } catch (e) {}
    }
    document.body.appendChild(el);
    return el;
  }
  function show(untilNavigation) {
    if (feedbackPending) return;
    feedbackPending = Boolean(untilNavigation);
    clearTimeout(showTimer);
    clearTimeout(hideTimer);
    clearInterval(downloadTimer);
    if (!feedbackPending) {
      document.cookie = 'ffs_download=; Max-Age=0; Path=/';
      downloadTimer = setInterval(function () {
        if (document.cookie.indexOf('ffs_download=1') > -1) hide();
      }, 300);
    }
    showTimer = setTimeout(function () {
      build().classList.add('is-on');
      if (!feedbackPending) hideTimer = setTimeout(hide, 300000);
    }, feedbackPending ? 0 : 120);
  }
  function hide() {
    clearTimeout(showTimer); clearTimeout(hideTimer); clearInterval(downloadTimer);
    feedbackPending = false;
    if (el) el.classList.remove('is-on');
  }

  document.addEventListener('click', function (e) {
    if (e.defaultPrevented || e.button !== 0 || e.metaKey || e.ctrlKey || e.shiftKey || e.altKey) return;
    var a = e.target.closest && e.target.closest('a[href]');
    if (!a || a.hasAttribute('download') || a.hasAttribute('data-no-loader')) return;
    var t = a.getAttribute('target');
    if (t && t !== '_self') return;
    var href = a.getAttribute('href') || '';
    if (!href || href.charAt(0) === '#' || /^(javascript|mailto|tel):/i.test(href)) return;
    var url;
    try { url = new URL(a.href, location.href); } catch (err) { return; }
    if (url.origin !== location.origin) return;
    if (url.pathname === location.pathname && url.search === location.search && url.hash) return;
    setTimeout(function () { if (!e.defaultPrevented) show(); }, 0);
  });

  document.addEventListener('keydown', function (e) {
    if (e.key === 'Escape' && !feedbackPending) hide();
  });

  document.addEventListener('submit', function (e) {
    var f = e.target;
    if (!f || f.hasAttribute('data-no-loader')) return;
    var t = f.getAttribute('target');
    if (t && t !== '_self') return;
    setTimeout(function () {
      if (!e.defaultPrevented) show(f.hasAttribute('data-feedback-submit'));
    }, 0);
  });

  if (feedbackArrival) build().classList.add('is-on');
  window.addEventListener('pageshow', function (e) {
    if (e.persisted || !feedbackPending) hide();
  });
  window.addEventListener('pagehide', function () {
    if (!feedbackPending) hide();
  });
})();
