// Sign-in role cards: a swipeable stack on phones; on wide screens it follows the hovered role row.
(function () {
  var stack = document.getElementById('roleStack');
  if (!stack) return;
  var section = stack.closest('.portals');
  var cards = [].slice.call(stack.querySelectorAll('.rs-card'));
  var dots = [].slice.call(section.querySelectorAll('.rs-dot'));
  var rows = [].slice.call(section.querySelectorAll('.roles .role'));
  var still = window.matchMedia('(prefers-reduced-motion: reduce)');
  var active = 0, fan = false, startX = null, swiped = false;

  function pose(i) {
    var depth = (i - active + 4) % 4;
    var p = (i - active + 5) % 4 - 1;
    var x = parseFloat(getComputedStyle(stack).getPropertyValue('--x'));
    if (!fan) return 'translate3d(0,' + (-10 * depth) + 'px,' + (-30 * depth) + 'px)';
    if (!p) return 'translate3d(0,-14px,90px)';
    return 'translate3d(' + p * x + 'px,' + Math.abs(p) * 8 + 'px,' + (-40 * Math.abs(p)) + 'px) rotateY(' + (-6 * p) + 'deg) rotateZ(' + 5 * p + 'deg)';
  }
  function draw() {
    cards.forEach(function (card, i) {
      var depth = (i - active + 4) % 4;
      var p = (i - active + 5) % 4 - 1;
      card.classList.remove('live');
      card.style.transform = pose(i);
      card.style.zIndex = 10 - (depth === 3 ? 1 : depth);
      card.classList.toggle('side-r', fan && p > 0);
      card.classList.toggle('side-l', fan && p < 0);
      card.querySelector('.rs-go').tabIndex = i === active ? 0 : -1;
    });
    dots.forEach(function (d, i) { d.classList.toggle('on', i === active); });
    rows.forEach(function (r, i) { r.classList.toggle('on', i === active); });
  }
  function go(i) { active = (i + 4) % 4; fan = true; draw(); }

  cards.forEach(function (card, i) {
    card.addEventListener('click', function (e) {
      if (swiped) { swiped = false; return; }
      if (e.target.closest('.rs-go')) return;
      if (i === active) { fan = !fan; draw(); } else go(i);
    });
    card.addEventListener('keydown', function (e) {
      if (e.key === 'ArrowRight' || e.key === 'ArrowLeft') {
        e.preventDefault();
        go(active + (e.key === 'ArrowRight' ? 1 : -1));
        cards[active].focus();
      } else if ((e.key === 'Enter' || e.key === ' ') && e.target === card) {
        e.preventDefault();
        go(i);
      }
    });
    card.addEventListener('pointermove', function (e) {
      if (i !== active || !fan || still.matches || e.pointerType === 'touch') return;
      var r = card.getBoundingClientRect();
      var x = (e.clientX - r.left) / r.width, y = (e.clientY - r.top) / r.height;
      card.classList.add('live');
      card.style.setProperty('--mx', x * 100 + '%');
      card.style.setProperty('--my', y * 100 + '%');
      card.style.transform = pose(i) + ' rotateX(' + (0.5 - y) * 16 + 'deg) rotateY(' + (x - 0.5) * 16 + 'deg)';
    });
    card.addEventListener('pointerleave', function () { if (card.classList.contains('live')) draw(); });
  });
  dots.forEach(function (d, i) { d.addEventListener('click', function () { go(i); }); });
  rows.forEach(function (r, i) {
    function show() { if (active !== i || !fan) go(i); }
    r.addEventListener('mouseenter', show);
    r.addEventListener('focusin', show);
  });
  stack.addEventListener('pointerdown', function (e) { startX = e.clientX; swiped = false; });
  stack.addEventListener('pointerup', function (e) {
    if (startX !== null && Math.abs(e.clientX - startX) > 40) {
      swiped = true;
      go(active + (e.clientX < startX ? 1 : -1));
    }
    startX = null;
  });
  window.addEventListener('resize', draw);
  section.classList.add('stack-ready');
  draw();
  setTimeout(function () { fan = true; draw(); }, 600);
})();
