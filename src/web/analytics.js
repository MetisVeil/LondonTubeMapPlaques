// Counts visits with GoatCounter, which sets no cookies. Nothing is sent until
// GOATCOUNTER_CODE is filled in, nor from any address but SITE, so forks and
// local previews never end up in this site's numbers.
const GOATCOUNTER_CODE = 'analytics-tracker';   // the "example" in example.goatcounter.com
const SITE = 'metisveil.github.io';

if (GOATCOUNTER_CODE && location.hostname === SITE) {
  // The map opens as both ./ and ./index.html, which should count as one page.
  window.goatcounter = { path: () => location.pathname.replace(/index\.html$/, '') };

  const script = document.createElement('script');
  script.src = 'https://gc.zgo.at/count.js';
  script.dataset.goatcounter = `https://${GOATCOUNTER_CODE}.goatcounter.com/count`;
  document.body.append(script);
}
