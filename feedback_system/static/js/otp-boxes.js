(function () {
  'use strict';
  var input = document.getElementById('student-otp');
  if (!input) return;                       // only present on the "enter code" step
  var wrap = document.createElement('div');
  wrap.className = 'otp-boxes';
  input.parentNode.insertBefore(wrap, input);
  var boxes = [];
  for (var i = 0; i < 6; i++) {
    var box = document.createElement('span');
    box.setAttribute('aria-hidden', 'true');
    boxes.push(wrap.appendChild(box));
  }
  wrap.appendChild(input);
  input.removeAttribute('placeholder');
  input.removeAttribute('maxlength');       // so a pasted "123 456" is not cut short

  function draw() {
    var digits = input.value.replace(/\D/g, '').slice(0, 6);
    if (digits !== input.value) input.value = digits;
    boxes.forEach(function (box, n) {
      box.textContent = digits.charAt(n);
      box.className = n === Math.min(digits.length, 5) ? 'on' : '';
    });
  }
  function toEnd() { var n = input.value.length; input.setSelectionRange(n, n); }
  input.addEventListener('input', draw);
  input.addEventListener('focus', toEnd);
  input.addEventListener('click', toEnd);
  window.addEventListener('pageshow', draw);
  draw();
})();
