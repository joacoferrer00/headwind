/* Optional layers over a page that is complete without them: the airport picker,
   the 3D scene in the opening block, and fewer tab stops. */
(function () {
  'use strict';

  function json(id) {
    return JSON.parse(document.getElementById(id).textContent);
  }

  /* ---- airport picker ---------------------------------------------------- */
  function picker() {
    var select = document.getElementById('airport');
    var text = document.getElementById('picker-text');
    var data = json('picker-data');
    var marks = document.querySelectorAll('[data-hub]');

    function show(icao) {
      var entry = data.airports[icao] || data.all;
      document.documentElement.classList.toggle('picked', Boolean(data.airports[icao]));
      text.textContent = entry.text;
      marks.forEach(function (mark) {
        mark.classList.toggle('on', mark.getAttribute('data-hub') === icao);
      });
    }

    select.closest('[hidden]').hidden = false;
    document.documentElement.classList.add('js');
    /* The choice stays in the address, so a link opens the page with it. */
    function choose(icao) {
      select.value = icao;
      show(icao);
      var url = new URL(location.href);
      if (icao) url.searchParams.set('airport', icao);
      else url.searchParams.delete('airport');
      history.replaceState(null, '', url);
    }

    var asked = new URLSearchParams(location.search).get('airport');
    if (Object.prototype.hasOwnProperty.call(data.airports, asked)) select.value = asked;
    select.addEventListener('change', function () { choose(select.value); });
    marks.forEach(function (mark) {
      mark.addEventListener('click', function () {
        var icao = mark.getAttribute('data-hub');
        choose(select.value === icao ? '' : icao);
      });
    });
    select.form.addEventListener('submit', function (event) { event.preventDefault(); });
    show(select.value);
  }

  /* ---- the 3D scene ------------------------------------------------------- */
  function hasWebGL() {
    try {
      return Boolean(document.createElement('canvas').getContext('webgl2'));
    } catch (error) {
      return false;
    }
  }

  /* The scene draws no words, so the caption names what is on the desk. */
  function reading(data, detail) {
    var entry = detail.key === 'pooled' ? data.pooled : data.classes.find(function (c) {
      return c.key === detail.key;
    });
    var parts = ['busy', 'quiet'].map(function (band) {
      var value = entry[band] && entry[band].estimate;
      if (typeof value !== 'number') return band + ' months too few flights';
      var size = Math.abs(value).toFixed(1);
      var sign = Number(size) === 0 ? '' : value < 0 ? '\u2212' : '+';
      return band + ' months ' + sign + size + ' minutes';
    });
    return detail.label + ': ' + parts.join('; ') + '.';
  }

  function scene() {
    var slot = document.querySelector('[data-approach-hero]');
    var still = matchMedia('(prefers-reduced-motion: reduce)').matches;
    var saving = navigator.connection && navigator.connection.saveData;
    if (!slot || still || saving || !('IntersectionObserver' in window) || !hasWebGL()) return;

    var data = json('approach-data');
    var figure = slot.closest('figure');
    slot.addEventListener('headwind:reading', function (event) {
      figure.querySelector('[data-still]').hidden = true;
      figure.querySelector('[data-scene]').hidden = false;
      figure.querySelector('[data-now]').textContent = reading(data, event.detail);
    });

    var observer = new IntersectionObserver(function (entries) {
      if (!entries.some(function (entry) { return entry.isIntersecting; })) return;
      observer.disconnect();
      import('./approach/js/hero.js')
        // mountHero swaps the drawing only after its first frame and puts it back
        // on failure, so a failed import or mount leaves the static drawing alone.
        .then(function (m) { m.mountHero(slot, data); })
        .catch(function () {});
    });
    observer.observe(slot);
  }

  /* ---- tables ------------------------------------------------------------- */
  /* A table that fits its box does not scroll, so it needs no tab stop. */
  function stops() {
    document.querySelectorAll('.scroll').forEach(function (box) {
      if (box.scrollWidth > box.clientWidth) box.setAttribute('tabindex', '0');
      else box.removeAttribute('tabindex');
    });
  }

  picker();
  scene();
  stops();
  window.addEventListener('resize', stops);
  document.addEventListener('toggle', stops, true);
}());
