(() => {
  const picker = document.querySelector('#ds-subject');
  if (!picker) return;
  const cards = document.querySelectorAll('.dean-stats .cmpt-card');
  function showSubject() {
    for (const card of cards) {
      card.hidden = card.id !== picker.value;
      if (!card.hidden) {
        const plot = card.querySelector('.ds-scroll');
        plot.scrollLeft = plot.scrollWidth;
      }
    }
  }
  picker.addEventListener('change', showSubject);
  window.addEventListener('pageshow', showSubject);
  showSubject();
})();
