/* Phase feedback: the forms of one phase are shown one at a time. Every answer stays in the
   page, and one Submit at the end sends them all. The server checks everything again. */
(function () {
  var form = document.getElementById('phaseForm');
  if (!form) return;
  var panels = Array.prototype.slice.call(form.querySelectorAll('[data-phase-panel]'));
  var prev = document.getElementById('phasePrev');
  var next = document.getElementById('phaseNext');
  var submit = document.getElementById('phaseSubmit');
  var err = document.getElementById('phaseErr');
  var now = document.getElementById('phaseNow');
  var kind = document.getElementById('phaseKind');
  var fill = document.getElementById('phaseFill');
  var index = 0;

  /* The first unanswered required question (or comment without stars) of a panel. */
  function firstMissing(panel) {
    var cards = panel.querySelectorAll('.q-card');
    for (var i = 0; i < cards.length; i++) {
      var card = cards[i];
      var text = card.querySelector('textarea');
      var ok = true;
      if (text) {
        var written = text.value.trim() !== '';
        if (card.hasAttribute('data-required') && !written) ok = false;
        if (written && !card.querySelector('.comment-stars input:checked')) ok = false;
      } else if (card.hasAttribute('data-required')) {
        ok = !!card.querySelector('input:checked');
      }
      if (!ok) return card;
    }
    return null;
  }

  function clearMarks() {
    Array.prototype.forEach.call(form.querySelectorAll('.is-missing'), function (c) {
      c.classList.remove('is-missing');
    });
    err.hidden = true;
  }

  function show(i) {
    index = i;
    panels.forEach(function (p, n) { p.hidden = n !== i; });
    var last = i === panels.length - 1;
    prev.hidden = i === 0;
    next.hidden = last;
    submit.hidden = !last;
    now.textContent = String(i + 1);
    kind.textContent = panels[i].getAttribute('data-kind') || '';
    fill.style.width = (((i + 1) / panels.length) * 100) + '%';
    clearMarks();
    window.scrollTo(0, 0);
  }

  function block(card) {
    card.classList.add('is-missing');
    err.hidden = false;
    card.scrollIntoView({ block: 'center' });
  }

  prev.addEventListener('click', function () { if (index > 0) show(index - 1); });
  next.addEventListener('click', function () {
    clearMarks();
    var card = firstMissing(panels[index]);
    if (card) return block(card);
    show(index + 1);
  });

  form.addEventListener('submit', function (e) {
    clearMarks();
    for (var i = 0; i < panels.length; i++) {
      var card = firstMissing(panels[i]);
      if (card) {
        e.preventDefault();
        show(i);
        block(card);
        return;
      }
    }
    submit.disabled = true;           /* one click sends it once */
  });

  var start = parseInt(form.getAttribute('data-start'), 10);
  show(isNaN(start) || start < 0 || start >= panels.length ? 0 : start);
})();
