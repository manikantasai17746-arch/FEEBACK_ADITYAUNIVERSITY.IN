/* Long-press the teacher photo to see it larger. Tap anywhere, or press Esc, to close. */
(function () {
  'use strict';
  var box = document.createElement('dialog');
  if (!box.showModal) return;
  box.className = 'photo-zoom';
  box.innerHTML = '<button type="button" aria-label="Close photo">&times;</button>' +
    '<figure><div class="mark"><img alt=""></div><figcaption></figcaption></figure>';
  document.body.appendChild(box);
  var big = box.querySelector('img'), caption = box.querySelector('figcaption');
  // Close only on a tap that starts on the viewer, not when the long press is released.
  var pressedOnBox = false;
  box.addEventListener('pointerdown', function () { pressedOnBox = true; });
  box.addEventListener('click', function (e) {
    if (pressedOnBox || e.detail === 0) box.close();
  });

  function open(photo) {
    big.src = photo.currentSrc || photo.src;
    big.alt = photo.alt;
    caption.textContent = photo.alt;
    pressedOnBox = false;
    box.showModal();
  }
  var timer = null, startX = 0, startY = 0;
  function cancel() { clearTimeout(timer); timer = null; }
  document.addEventListener('pointerdown', function (e) {
    cancel();
    var photo = e.target.closest('[data-photo-zoom]');
    if (!photo || e.button !== 0) return;
    startX = e.clientX;
    startY = e.clientY;
    timer = setTimeout(function () { open(photo); }, 500);
  });
  document.addEventListener('pointermove', function (e) {
    if (timer && Math.hypot(e.clientX - startX, e.clientY - startY) > 10) cancel();  // scrolling
  });
  document.addEventListener('pointerup', cancel);
  document.addEventListener('pointercancel', cancel);
  // Stop the phone's own "save image" menu from covering the photo.
  document.addEventListener('contextmenu', function (e) {
    if (e.target.closest('[data-photo-zoom], .photo-zoom')) e.preventDefault();
  });
  document.addEventListener('keydown', function (e) {
    if ((e.key === 'Enter' || e.key === ' ') && e.target.matches('[data-photo-zoom]')) {
      e.preventDefault();
      open(e.target);
    }
  });
})();
