(function () {
  'use strict';
  var pop = document.getElementById('stuDetails');
  var open = document.getElementById('stuDetailsOpen');
  if (!pop || !open) return;
  open.addEventListener('click', function () { pop.showModal(); });
  // A tap on the dimmed background closes the popup.
  pop.addEventListener('click', function (e) {
    if (e.target !== pop) return;
    var r = pop.getBoundingClientRect();
    if (e.clientX < r.left || e.clientX > r.right || e.clientY < r.top || e.clientY > r.bottom) pop.close();
  });
})();
