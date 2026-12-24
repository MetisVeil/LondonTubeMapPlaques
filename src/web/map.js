// Draws the map and runs the page around it: the menus, the themes and the panel.
// The build writes everything it reads into ./data/.

const container = d3.select('#tube-map');
const selection = d3.select('#selection');
const toggle = document.getElementById('category-toggle');
const menu = document.getElementById('category-menu');

const map = d3
  .tubeMap()
  .width(window.innerWidth)
  .height(window.innerHeight)
  .margin({ top: 40, right: 40, bottom: 40, left: 40 });

const names = {};
let svg, root, data, themes = null, showing = null, initialViewApplied = false;
// Which lines reach each station, as last drawn; filled in by shown().
let callsAt = {};
const options = document.getElementById('options-toggle');
const optionsMenu = document.getElementById('options-menu');
const overgroundBox = document.getElementById('overground-toggle');
const darkBox = document.getElementById('dark-toggle');
let overground = false;
const MONTHS = ['Jan', 'Feb', 'Mar', 'Apr', 'May', 'Jun',
              'Jul', 'Aug', 'Sep', 'Oct', 'Nov', 'Dec'];
// The theme the build picked for this week, marked wherever it appears.
let showingNow = null;
// Dark is the map's default; the toggle is the way back to light.
let dark = true;
const initialBounds = {
  left: 'ShepherdsBush',
  right: 'CanadaWater',
  south: 'SouthWimbledon',
  north: 'StJohnsWood',
  center: 'GreenPark'
};

// ---------- Zoom and framing ----------

const zoom = d3.zoom().on('zoom', function (event) {
  if (root) root.attr('transform', event.transform.toString());
});

function fitBox(box) {
  const width = window.innerWidth;
  const height = window.innerHeight;
  if (!box || !box.width || !box.height) return;

  // Fill the window rather than fitting inside it: take the larger of
  // the two ratios, so whichever axis has the most room to spare is the
  // one that gets used up, and the other overflows and is panned to.
  // That leaves no whitespace around the map whatever shape the window is.
  const contain = Math.min(width / box.width, height / box.height);
  const scale = Math.max(width / box.width, height / box.height);

  // Zooming out has to reach past the fill, or the ends of the lines
  // would be stranded off-screen with no way back to the whole map.
  zoom.scaleExtent([contain * 0.5, scale * 24]);
  svg.call(
    zoom.transform,
    d3.zoomIdentity
      .translate(width / 2 - scale * (box.x + box.width / 2),
                 height / 2 - scale * (box.y + box.height / 2))
      .scale(scale)
  );
}

// Fit the drawing to the window rather than picking a scale by hand.
// getBBox measures what was actually drawn - labels included, which
// stick out well past the lines - and it ignores the group's own
// transform, so it stays correct however far the map has been zoomed.
function fit() {
  if (!root || !root.node()) return;
  fitBox(root.node().getBBox());
}

function fitToBounds(bounds) {
  if (!root || !root.node() || !data || !data.stations) return false;

  const keys = [bounds.left, bounds.right, bounds.north, bounds.south, bounds.center];
  const boxes = [];

  keys.forEach(function (key) {
    if (!key || !data.stations[key]) return;
    const node = root.select('#' + key).node();
    if (!node) return;

    const box = node.getBBox();
    if (box && box.width && box.height) boxes.push(box);
  });

  if (!boxes.length) return false;

  const xMin = d3.min(boxes, function (box) { return box.x; });
  const xMax = d3.max(boxes, function (box) { return box.x + box.width; });
  const yMin = d3.min(boxes, function (box) { return box.y; });
  const yMax = d3.max(boxes, function (box) { return box.y + box.height; });

  const greenBox = root.select('#' + bounds.center).node();
  const green = greenBox ? greenBox.getBBox() : null;
  const centerX = green ? green.x + green.width / 2 : (xMin + xMax) / 2;
  const centerY = green ? green.y + green.height / 2 : (yMin + yMax) / 2;
  const boxWidth = xMax - xMin;
  const boxHeight = yMax - yMin;
  const padX = Math.max(boxWidth * 0.55, 140);
  const padY = Math.max(boxHeight * 0.55, 120);

  fitBox({
    x: centerX - (boxWidth / 2 + padX),
    y: centerY - (boxHeight / 2 + padY),
    width: boxWidth + padX * 2,
    height: boxHeight + padY * 2
  });
  return true;
}

// ---------- Line colours in the dark theme ----------

// The backdrop the dark theme paints, and the smallest contrast a line has
// to reach against it to still read as a line. Kept in step with --paper
// and --ink in the stylesheet.
const DARK_PAPER = 0.0086, DARK_INK = '#e6e9f5', MIN_CONTRAST = 3;

function luminance(rgb) {
  return rgb.reduce(function (total, value, i) {
    value /= 255;
    value = value <= 0.03928 ? value / 12.92 : Math.pow((value + 0.055) / 1.055, 2.4);
    return total + [0.2126, 0.7152, 0.0722][i] * value;
  }, 0);
}

// TfL's palette is the map, so the dark theme repaints as little of it as
// it can get away with: a colour bright enough to see is left exactly as
// it is, and one that is not gets mixed towards white by the smallest
// step that clears MIN_CONTRAST. Black is the exception, because no
// mixture of it is still black - it is ink rather than a colour, and like
// the labels it simply flips with the page.
const lifted = {};

function contrast(rgb) {
  return (luminance(rgb) + 0.05) / (DARK_PAPER + 0.05);
}

function lift(color) {
  if (lifted[color]) return lifted[color];

  const base = [1, 3, 5].map(function (i) { return parseInt(color.substr(i, 2), 16); });
  let mixed = base;

  if (luminance(base) < 0.02) return (lifted[color] = DARK_INK);

  for (let t = 0.05; t <= 1 && contrast(mixed) < MIN_CONTRAST; t += 0.05) {
    mixed = base.map(function (value) { return value + (255 - value) * t; });
  }

  return (lifted[color] = '#' + mixed.map(function (value) {
    return ('0' + Math.round(value).toString(16)).slice(-2);
  }).join(''));
}

// ---------- Drawing ----------

// What to hand the library: the tube on its own unless the overground has
// been asked for. It reads every key of stations, and a station left with
// no line through it has no marker to read, so the stations have to be cut
// down to match the lines. It also *appends* to the markers it finds
// already on a station, so last draw's have to go, or a line that is no
// longer drawn would keep its ticks on the map.
function shown() {
  const lines = data.lines.filter(function (line) {
    return overground || line.mode !== 'overground';
  }).map(function (line) {
    // A copy, so the theme can be turned back off again.
    return dark ? Object.assign({}, line, { color: lift(line.color) }) : line;
  });
  const stations = {}, through = {};

  lines.forEach(function (line) {
    line.nodes.forEach(function (node) {
      if (!node.name) return;
      stations[node.name] = data.stations[node.name];
      delete stations[node.name].marker;
      (through[node.name] = through[node.name] || {})[line.label] = true;
    });
  });

  // An interchange is a station where you can change, so it is the lines
  // actually drawn that decide it: a tube stop that only meets the
  // overground is an ordinary stop once the overground is gone.
  lines.forEach(function (line) {
    line.nodes.forEach(function (node) {
      if (!node.name) return;
      if (Object.keys(through[node.name]).length > 1) node.marker = 'interchange';
      else delete node.marker;
    });
  });

  callsAt = through;
  return { stations: stations, lines: lines };
}

// Where each line sits in the drawing, by line. The lines are measured
// rather than the stations or their labels because a line's shape is its
// own coordinates and nothing else: a station's tick turns to face the
// lines through it and a label is only as wide as the name it is given,
// so both move for reasons that have nothing to do with the view.
function anchors() {
  const points = {};
  if (!root || !root.node()) return points;

  root.selectAll('g.lines > path').each(function () {
    const id = this.getAttribute('id');
    if (!id) return;

    const box = this.getBBox();
    if (!box || (!box.width && !box.height)) return;
    points[id] = [box.x + box.width / 2, box.y + box.height / 2];
  });

  return points;
}

// The library fits its scales to whatever lines it was handed, so taking
// the overground away moves every remaining station and redraws the lot
// at a different size. The two drawings still differ by nothing more than
// a scale and a shift, though, and the lines they have in common are
// enough to recover it: the middle of them all against the spread about
// that middle, which is the same measurement either side and so gives the
// scale straight off.
function realign(before, after) {
  const olds = [], news = [];

  Object.keys(before).forEach(function (id) {
    if (!after[id]) return;
    olds.push(before[id]);
    news.push(after[id]);
  });

  if (olds.length < 2) return null;

  function middle(points) {
    return [0, 1].map(function (i) {
      return d3.mean(points, function (point) { return point[i]; });
    });
  }

  function spread(points, mid) {
    return Math.sqrt(d3.sum(points, function (point) {
      return Math.pow(point[0] - mid[0], 2) + Math.pow(point[1] - mid[1], 2);
    }));
  }

  const oldMid = middle(olds), newMid = middle(news);
  const oldSpread = spread(olds, oldMid), newSpread = spread(news, newMid);
  if (!oldSpread || !newSpread) return null;

  const scale = newSpread / oldSpread;
  return {
    scale: scale,
    x: newMid[0] - scale * oldMid[0],
    y: newMid[1] - scale * oldMid[1]
  };
}

// The view that was, rewritten into the new drawing's coordinates, so it
// still frames the same piece of London. The drawing grew by the scale
// realign found, so the view shrinks by it to leave what is on screen the
// size it was, and the shift is taken back out at that new scale.
function held(was, before) {
  const move = before && realign(before, anchors());
  if (!move) return was;

  const scale = was.k / move.scale;
  const extent = zoom.scaleExtent();
  zoom.scaleExtent([extent[0] / move.scale, extent[1] / move.scale]);

  return d3.zoomIdentity
    .translate(was.x - scale * move.x, was.y - scale * move.y)
    .scale(scale);
}

// The library draws its labels once, into nested tspans, so changing the
// names means drawing the map again. The view is put back afterwards, so
// switching category leaves you looking at the same place.
function draw(keepView) {
  const was = svg ? d3.zoomTransform(svg.node()) : null;
  const before = was && keepView ? anchors() : null;
  container.selectAll('svg').remove();
  container.datum(shown()).call(map);

  svg = container.select('svg');
  root = svg.select('g');
  svg.call(zoom);

  if (was && keepView) svg.call(zoom.transform, held(was, before));
  else if (!initialViewApplied && fitToBounds(initialBounds)) {
    initialViewApplied = true;
  } else {
    fit();
  }

  // Fade the stations this theme has nobody for, so what it covers reads
  // at a glance rather than having to be picked out of the real names.
  svg.selectAll('g.labels > g').style('opacity', function () {
    if (!showing) return 1;
    return showing.stations[this.getAttribute('id')] ? 1 : 0.22;
  });
}

function show(theme) {
  showing = theme;
  Object.keys(data.stations).forEach(function (key) {
    const named = theme && theme.stations[key];
    data.stations[key].label = named ? named.label : names[key];
  });
  document.getElementById('category-name').textContent = theme ? theme.name : 'Tube map';
  describe(theme);
  draw(true);
  if (selected) present(selected);
}

// ---------- Menus ----------

// How many stations a theme names on the map as drawn: with the overground
// hidden, the people at its stations are not there to be found.
function filled(theme) {
  return Object.keys(theme.stations).filter(function (key) { return callsAt[key]; }).length;
}

function buildMenu() {
  menu.innerHTML = '';
  const groups = {};
  themes.forEach(function (theme) {
    (groups[theme.group || 'Whole map'] = groups[theme.group || 'Whole map'] || []).push(theme);
  });

  function item(label, count, theme, now) {
    const row = document.createElement('button');
    row.className = 'category-item' + (now ? ' category-now' : '');
    row.innerHTML = '<span>' + label + '</span>' +
                    (count === null ? '' : '<span class="count">' + count + '</span>');
    row.onclick = function () { show(theme); close(); };
    menu.appendChild(row);
  }

  function heading(text) {
    const label = document.createElement('div');
    label.className = 'category-group';
    label.textContent = text;
    menu.appendChild(label);
  }

  item('Tube map', null, null);

  // The year first, in date order, so the whole calendar is one thing you
  // can read rather than twelve themes to be found among the rest. They
  // keep their place in their own group below as well.
  const year = themes.filter(function (theme) { return theme.when; })
                   .sort(function (a, b) {
                     return a.when.month - b.when.month ||
                            (a.when.day || 0) - (b.when.day || 0);
                   });

  if (year.length) {
    heading('Through the year');
    year.forEach(function (theme) {
      const month = MONTHS[theme.when.month - 1];
      item((theme.when.day ? theme.when.day + ' ' + month : 'All ' + month) +
           ' &middot; ' + theme.name, filled(theme), theme,
           theme.name === showingNow);
    });
  }

  Object.keys(groups).forEach(function (name) {
    heading(name);
    groups[name].forEach(function (theme) {
      item(theme.name, filled(theme), theme,
           theme.name === showingNow);
    });
  });
}

// Both menus behave alike: one open at a time, and anything else closes
// them - a click outside, Escape, or picking something.
function reveal(button, panel, open) {
  panel.hidden = !open;
  button.setAttribute('aria-expanded', open ? 'true' : 'false');
}

function close() {
  reveal(toggle, menu, false);
  reveal(options, optionsMenu, false);
}

toggle.onclick = function (event) {
  event.stopPropagation();
  const open = menu.hidden;
  close();
  if (!open) return;

  // Fetched the first time the menu is opened: it is far larger than the
  // map, and most of the time nobody asks for it.
  const ready = themes ? Promise.resolve() : d3.json('./data/categories.json').then(function (loaded) {
    themes = loaded;
    buildMenu();
  });

  ready.then(function () { reveal(toggle, menu, true); });
};

options.onclick = function (event) {
  event.stopPropagation();
  const open = optionsMenu.hidden;
  close();
  reveal(options, optionsMenu, open);
};

overgroundBox.onchange = function () {
  overground = overgroundBox.checked;
  draw(true);
  if (themes) buildMenu();      // its counts are of the stations drawn
  if (selected) present(selected);
};

// The line colours are painted into the drawing, so the theme is not
// something the stylesheet can finish on its own.
darkBox.onchange = function () {
  dark = darkBox.checked;
  document.body.classList.toggle('dark', dark);
  // Remembered only so the methodology page can open in the same theme;
  // the map itself still starts dark, which is its own default.
  try { localStorage.setItem('dark', dark); } catch (e) {}
  draw(true);
};

document.addEventListener('click', function (event) {
  if (!menu.contains(event.target) && !optionsMenu.contains(event.target)) close();
});
document.addEventListener('keydown', function (event) {
  if (event.key === 'Escape') close();
});

darkBox.checked = dark;
document.body.classList.toggle('dark', dark);

// ---------- The station and person panel ----------

// What the panel is showing, and the prose behind it: a paragraph for
// every station, and one for every person a themed map names. Between
// them they are three times the size of the map, and neither is any use
// until something has been clicked - so both are fetched on the first
// click, together, and the open panel is redrawn once they land.
let selected = null, stationProse = {}, personProse = {}, asked = null;

function articles() {
  if (asked) return asked;

  // Either file failing leaves the panel a paragraph short rather than
  // breaking it, which is why they settle separately. The next click then
  // asks again.
  asked = Promise.all([
    d3.json('./data/stations.json').catch(function () { asked = null; return stationProse; }),
    d3.json('./data/people.json').catch(function () { asked = null; return personProse; })
  ]).then(function (loaded) {
    stationProse = loaded[0];
    personProse = loaded[1];
    if (selected) present(selected);
  });

  return asked;
}

function escaped(text) {
  return String(text).replace(/[&<>"]/g, function (c) {
    return { '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;' }[c];
  });
}

function card(image, title, hint, body, href) {
  selection.html(
    (image ? '<img class="portrait" src="' + escaped(image) +
             '" alt="" onerror="this.remove()" />' : '') +
    '<div class="copy"><div class="name">' + escaped(title) + '</div>' +
    (hint ? '<div class="hint">' + escaped(hint) + '</div>' : '') +
    (body ? '<p class="summary">' + escaped(body) + '</p>' : '') +
    (href ? '<a class="more" target="_blank" rel="noopener" href="' +
            escaped(href) + '">Wikipedia &rarr;</a>' : '') +
    '</div>');
}

// Two things a station can be, told the same way. Under a themed map it
// stands for whoever the theme put there, which is the plaque nearby
// rather than the station itself; everywhere else, and at every station a
// theme has nobody for, it is just itself. Either way the panel is a
// picture, a name, a line about it, Wikipedia's opening paragraph and the
// way to the rest - because from the outside they are the same click.
function present(key) {
  const named = showing && showing.stations[key];

  if (named) {
    return card(named.person_image, named.person,
                (named.role ? named.role + ' \u00b7 ' : '') + named.distance_m + 'm from ' +
                names[key].replace(/\n/g, ' '),
                personProse[named.wikipedia], named.wikipedia);
  }

  const station = stationProse[key];
  card(station && station.image, names[key].replace(/\n/g, ' '),
       calling(key), station && station.summary, station && station.url);
}

// The lines a station is on, as the map currently draws it: with the
// overground hidden, a stop it shares with nothing else is a stop on one
// line, and saying otherwise would describe a map that isn't on screen.
//
// The word goes on each name rather than once at the end, because TfL's
// own names are not all the same shape - "Elizabeth line" already carries
// it, "DLR" never takes it, and "Waterloo & City" would make a list
// joined with an ampersand unreadable.
function calling(key) {
  return Object.keys(callsAt[key] || {}).map(function (line) {
    return /line$/.test(line) || /^[A-Z]+$/.test(line) ? line : line + ' line';
  }).join(', ');
}

// ---------- Loading ----------

d3.json('./data/map.json').then(function (loaded) {
  data = loaded;
  Object.keys(data.stations).forEach(function (key) {
    names[key] = data.stations[key].label;
  });

  map.on('click', function (key) {
    selected = key;
    present(key);
    articles();
  });

  draw(false);
  d3.json('./data/season.json').then(openInSeason).catch(function () {});
});

// The map in season. It arrives already chosen - the data is rebuilt every
// day - so the page only has to put it on and say what it
// is. Saying so is the part worth dismissing: the theme stays either way.
const seasonPanel = document.getElementById('season');

// Called for every theme, because the panel's first job is to say which
// map you are looking at - most weeks that is a theme taking its turn,
// with no occasion behind it and so no note and no article. Only the
// plain tube map, which is the station names themselves, needs nothing.
//
// The article sits in a <details>, so folding it away to just its title
// is the browser's own job rather than ours.
function describe(theme) {
  seasonPanel.hidden = !theme;
  if (!theme) return;

  seasonPanel.querySelector('.season-name').textContent = theme.name;
  // The map the page opened with arrives with its reason already written -
  // which date it is for, or, on a week with no date, which one is next.
  // A map picked from the menu has only its own occasion to give.
  const note = seasonPanel.querySelector('.season-note');
  note.textContent = theme.note || (theme.when ? theme.when.note : '');
  note.hidden = !note.textContent;

  const context = seasonPanel.querySelector('.season-context');
  const about = seasonPanel.querySelector('.season-about');
  context.hidden = !theme.about;
  about.innerHTML = '';
  if (!theme.about) return;

  // Folded on a phone, where the article would cover the map it is about.
  context.open = window.innerWidth > 720;
  context.querySelector('summary').textContent = theme.about.title;
  theme.about.extract.forEach(function (paragraph) {
    about.appendChild(document.createElement('p')).textContent = paragraph;
  });
  seasonPanel.querySelector('.season-more').href = theme.about.url;
}

function openInSeason(theme) {
  if (!theme || !theme.stations) return;
  showingNow = theme.name;
  show(theme);
}
