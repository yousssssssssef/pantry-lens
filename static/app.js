'use strict';
// A connection link carries a one-use token. Take it out of the address and history at once.
let joining = location.hash.startsWith('#join=') ? location.hash.slice(6).split('&')[0] : '';
if (joining) history.replaceState(null, '', location.pathname);
const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? '')
    .replaceAll('&', '&amp;')
    .replaceAll('<', '&lt;')
    .replaceAll('>', '&gt;')
    .replaceAll('"', '&quot;')
    .replaceAll("'", '&#39;');
const show = (id, html) => {
  $(id).innerHTML = html;
  $(id).hidden = !html;
};
const icon = (name) => `<svg><use href="#${name}" /></svg>`;
const fields = [...document.querySelectorAll('.fields input, .fields select')];
const pins = new Map(),
  products = new Map();
const MACRO = {
  kcal: ['Energy', 'kcal'],
  fat: ['Fat', 'g'],
  satfat: ['Saturated fat', 'g', 1],
  carbs: ['Carbohydrate', 'g'],
  sugar: ['Total sugars', 'g', 1],
  fiber: ['Fiber', 'g'],
  protein: ['Protein', 'g'],
  salt: ['Salt', 'g'],
};
let context = [],
  lab = false,
  sequence = 0,
  last = '',
  lastContext = [];
const statusText = (text) => {
  $('status').textContent = text;
};
$('credit').innerHTML =
  '<a href="https://world.openfoodfacts.org/data" target="_blank" rel="noopener noreferrer">Open Food Facts contributors · ODbL 1.0 ↗</a>';
async function request(path, options) {
  const response = await fetch('/api/' + path, options);
  const data = await response.json().catch(() => ({}));
  if (response.status === 401) locked('This phone is no longer connected.');
  if (!response.ok)
    throw Error(
      typeof data.detail === 'string'
        ? data.detail
        : data.detail?.[0]?.msg?.replace(/^Value error, /, '') ||
            data.error ||
            'Request failed. Check your input and try again.',
    );
  return data;
}
const session = request('session').catch(() => null);
let owner = false;
session.then((s) => (owner = !!s?.owner));
function refreshCount() {
  return session
    .then(async (s) => {
      if (s?.remote && (joining || !s.name)) return;
      const { count } = await request('info');
      $('count').textContent =
        `Searches ${Number(count).toLocaleString('en')} products on ${s?.remote ? 'the connected Mac' : 'this computer'}.`;
    })
    .catch(() => statusText('Cannot reach the local server. Refresh to reconnect.'));
}
refreshCount();
const getFilters = () =>
  Object.fromEntries(
    fields
      .filter((i) => i.value.trim())
      .map((i) => [i.name, i.type === 'number' ? Number(i.value) : i.value.trim()]),
  );
function filterCount() {
  $('active').textContent = Object.keys(getFilters()).length || '';
}
$('filtersBtn').onclick = () => {
  $('filters').hidden = !$('filters').hidden;
  $('filtersBtn').setAttribute('aria-expanded', !$('filters').hidden);
  closeSuggestions();
};
fields.forEach((i) => (i.oninput = filterCount));
$('clear').onclick = () => {
  fields.forEach((i) => (i.value = ''));
  filterCount();
};

// Personal warnings live in this browser only.
const store = (key, value) => {
  try {
    if (value === undefined) return localStorage.getItem(key) || '';
    localStorage.setItem(key, value);
  } catch {
    return '';
  }
};
$('avoid').value = store('lens.avoid');
$('avoid').onchange = () => store('lens.avoid', $('avoid').value.trim());
function warnings(p) {
  const terms = $('avoid')
    .value.split(/[,،]/)
    .map((t) => t.trim().toLowerCase())
    .filter((t) => t.length > 1);
  if (!terms.length) return '';
  const main = [p.ingredients, ...(p.allergens || []), ...(p.named || []), ...(p.additives || [])]
    .join(' ')
    .toLowerCase();
  const trace = (p.traces || []).join(' ').toLowerCase();
  const found = terms.filter((t) => main.includes(t)),
    maybe = terms.filter((t) => !found.includes(t) && trace.includes(t));
  if (found.length || maybe.length)
    return `<p class="alert">${icon('warn')}<span>${found.length ? 'Lists ' + esc(found.join(', ')) + '. ' : ''}${maybe.length ? 'May contain ' + esc(maybe.join(', ')) + '. ' : ''}Check the package.</span></p>`;
  return p.ingredients
    ? `<p class="note">None of your warning words appear in the recorded text. That does not prove absence.</p>`
    : `<p class="note">No ingredients are recorded, so your warnings cannot be checked.</p>`;
}

function setLab(on) {
  lab = on;
  document.body.classList.toggle('lab', on);
  $('labBtn').setAttribute('aria-pressed', on);
  $('labInfo').hidden = !on;
}
$('labBtn').onclick = () => {
  setLab(!lab);
  if (last && !/^(id|compare):/.test(last)) run(last, { ctx: lastContext });
  else $('q').focus();
};
const amount = (v, unit, scale = 1) =>
  v == null ? '—' : `${+(v * scale).toFixed(unit === 'kcal' ? 0 : 2)} ${unit}`;
function facts(p) {
  return (
    '<div class="facts">' +
    ['kcal', 'sugar', 'protein', 'fat']
      .map(
        (k) =>
          `<div><small>${MACRO[k][0].replace('Total s', 'S')}</small><strong>${amount(p[k], MACRO[k][1])}</strong></div>`,
      )
      .join('') +
    '</div>'
  );
}
const photoURL = (p, kind) =>
  p.country
    ? `/api/contributions/${encodeURIComponent(p.barcode)}/${p.country}/photo/${kind}`
    : `/api/photo/${encodeURIComponent(p.barcode)}/${kind}`;
const picture = (p, kind = 'front') =>
  p.photos?.[kind]
    ? `<img loading="lazy" src="${photoURL(p, kind)}" alt="">`
    : `<span class="blank" aria-hidden="true">${icon('box')}</span>`;
const grade = (p) =>
  p.nutriscore
    ? `<span class="grade ${esc(p.nutriscore)}" title="Nutri-Score">${esc(p.nutriscore.toUpperCase())}</span>`
    : '';
const subtitle = (p) => [p.brand, p.quantity].filter(Boolean).map(esc).join(' · ') || esc(p.category);
const pinButton = (p) =>
  `<button class="pin" data-pin="${esc(p.id)}" aria-pressed="${pins.has(p.id)}">${pins.has(p.id) ? icon('tick') + 'Selected' : icon('scales') + 'Compare'}</button>`;
function card(p) {
  products.set(p.id, p);
  return `<article class="item">
    <button class="open" data-id="${esc(p.id)}"><span class="thumb">${picture(p)}</span>
      <span class="what"><b dir="auto">${esc(p.name)}</b><small dir="auto">${subtitle(p)}${p.local ? ' · My products' : p.generic ? ' · Generic food' : p.community ? ' · Added in ' + esc(p.countries[0]) : ''}</small>
      <span class="mini">${['kcal', 'sugar', 'protein', 'fat', 'salt']
        .filter((k) => p[k] != null)
        .map((k) => `<span>${amount(p[k], MACRO[k][1])}${k === 'kcal' ? '' : ' ' + MACRO[k][0].toLowerCase().replace('total ', '')}</span>`)
        .join('')}<span>per ${esc(p.basis)}</span></span></span>${grade(p)}</button>${pinButton(p)}</article>`;
}

const FLAG = {
  'energy-mismatch': 'Energy does not match fat, carbohydrate and protein',
  'sugar-above-carbs': 'Sugars exceed carbohydrate',
  'satfat-above-fat': 'Saturated fat exceeds total fat',
  'mass-above-100': 'Nutrients add up to more than 100 g',
  'source-error': 'Open Food Facts reports a quality problem in this record',
};
const NOVA = [
  '',
  'Unprocessed or minimally processed',
  'Processed culinary ingredient',
  'Processed food',
  'Ultra-processed food',
];
function table(p, size) {
  const unit = p.basis.slice(3),
    scale = size / 100;
  return `<table><thead><tr><th scope="col">Nutrition</th><th scope="col">100 ${unit}</th><th scope="col">${+size} ${unit}</th></tr></thead><tbody>${Object.entries(
    MACRO,
  )
    .map(([k, [title, u, sub]]) => {
      const level = p.levels?.[k];
      return `<tr class="${sub ? 'sub' : ''}"><th scope="row">${title}${level ? `<span class="level ${level}">${level}</span>` : ''}</th><td>${amount(p[k], u)}</td><td>${amount(p[k], u, scale)}</td></tr>`;
    })
    .join('')}</tbody></table>`;
}
const words = (title, list) =>
  list?.length
    ? `<dt>${title}</dt><dd dir="auto">${esc(list.map((t) => t.replace(/^[a-z]{2}:/, '')).join(', '))}</dd>`
    : '';
// Declared tags are often missing, so also show what the ingredient text itself names.
function allergens(p) {
  const all = [...new Set([...(p.allergens || []), ...(p.named || [])])];
  if (!all.length) return '<dt>Allergens</dt><dd>None recorded. Check the package.</dd>';
  const extra = (p.named || []).filter((a) => !(p.allergens || []).includes(a));
  return `<dt>Allergens</dt><dd dir="auto"><b>${esc(all.join(', '))}</b>${extra.length ? `<small>${esc(extra.join(', '))} found by reading the ingredient text</small>` : ''}</dd>`;
}
function detail(p) {
  products.set(p.id, p);
  const shots = ['front', 'back', 'panel'].filter((k) => p.photos?.[k]),
    label = { front: 'Front', back: 'Ingredients side', panel: 'Nutrition side' };
  const size = parseFloat((p.serving || '').match(/([\d.,]+)\s*(?:g|ml)\b/i)?.[1]?.replace(',', '.')) || 30;
  const notes = [
    ...(p.flags || []).map((f) => FLAG[f] || (f.startsWith('impossible') ? 'An impossible value was removed' : f)),
  ].filter(Boolean);
  const when = p.updated ? new Date(p.updated) : p.modified ? new Date(p.modified * 1000) : null;
  return `<article class="product">
    <div class="gallery"><div class="stage" id="stage">${picture(p, shots[0])}</div>
      ${shots.length > 1 ? `<div class="thumbs">${shots.map((k, i) => `<button data-shot="${k}" aria-pressed="${!i}"><img src="${photoURL(p, k)}" alt="">${label[k]}</button>`).join('')}</div>` : ''}
      ${shots.length ? `<small>${Object.values(p.photos).includes('own') ? (p.community ? 'Photos by the person who added this product' : 'Includes your own photos') : 'Photos by Open Food Facts contributors, CC BY-SA 3.0'}</small>` : '<small>No photo is recorded for this product.</small>'}</div>
    <div class="sheet"><h2 dir="auto">${esc(p.name)}</h2>
      <p class="by" dir="auto">${subtitle(p)}${p.barcode ? `<span>${esc(p.barcode)}</span>` : ''}</p>
      ${p.community === 'new' ? `<p class="alert soft">${icon('warn')}<span>Added by a person in ${esc(p.countries[0])} and not checked yet. Compare it with the package.</span></p>` : ''}
      ${p.elsewhere?.length ? `<div class="actions elsewhere"><small>${esc(p.countries[0])}. Other countries:</small>${p.elsewhere.map((c) => `<button data-id="${esc(p.barcode + '@' + c.country)}">${esc(c.name)}</button>`).join('')}</div>` : ''}
      ${warnings(p)}
      ${p.nutriscore ? `<div class="score" role="img" aria-label="Nutri-Score ${esc(p.nutriscore.toUpperCase())}">${[...'abcde'].map((g) => `<span class="grade ${g}${g === p.nutriscore ? ' on' : ''}">${g.toUpperCase()}</span>`).join('')}<small>Nutri-Score</small></div>` : ''}
      ${p.nova ? `<p class="nova">${NOVA[p.nova]} <small>NOVA ${p.nova}</small></p>` : ''}
      <label class="portion">Your portion<input id="portion" type="range" min="5" max="${Math.max(500, size)}" step="5" value="${size}" aria-label="Portion size"><output>${+size} ${p.basis.slice(3)}</output></label>
      <div id="table">${table(p, size)}</div>
      ${notes.length ? `<p class="alert soft">${icon('warn')}<span>${esc(notes.join('. '))}.</span></p>` : ''}
      <div class="actions">${pinButton(p)}
        ${p.community ? (owner ? `<button data-amend="${esc(p.id)}">${icon('pen')}Edit</button>` : '') : p.local ? `<button data-edit="${esc(p.id)}">${icon('pen')}Edit</button>` : p.barcode ? `<button data-import="${esc(p.id)}">${icon('pen')}${p.live ? 'Review and save' : 'Correct this record'}</button>` : ''}</div>
    </div>
    <div class="more"><h3>Ingredients</h3><p dir="auto">${esc(p.ingredients || 'No ingredients are recorded.')}</p>
      <dl>${allergens(p)}${words('May contain', p.traces)}${words('Additives', p.additives)}${words('Labels', p.labels)}${words('Sold in', p.countries)}<dt>Category</dt><dd>${esc(p.category)}</dd>${p.basis_inferred ? `<dt>Unit</dt><dd>Per ${esc(p.basis)}, inferred from the pack size</dd>` : ''}
      <dt>Source</dt><dd>${p.community ? `Added by a person in ${esc(p.countries[0])}, ${p.community === 'approved' ? 'checked' : 'not checked yet'}` : p.local ? 'My products' : /^https:/.test(p.source) ? `<a href="${esc(p.source)}" target="_blank" rel="noopener noreferrer">${p.generic ? 'USDA FoodData Central' : 'Open Food Facts'}</a>` : 'Local sample'}${when ? `, updated ${esc(when.toLocaleDateString('en', { year: 'numeric', month: 'short', day: 'numeric' }))}` : ''}</dd></dl></div>
  </article>`;
}
document.addEventListener('input', (e) => {
  if (e.target.id !== 'portion') return;
  const p = products.get(context[0]);
  e.target.nextElementSibling.textContent = `${e.target.value} ${p.basis.slice(3)}`;
  $('table').innerHTML = table(p, +e.target.value);
});
// A missing remote photo must not leave a broken image.
document.addEventListener(
  'error',
  (e) => {
    if (e.target.matches?.('img[src^="/api/"]')) {
      const blank = document.createElement('span');
      blank.className = 'blank';
      blank.innerHTML = icon('box');
      e.target.replaceWith(blank);
    }
  },
  true,
);
function comparison([a, b]) {
  if (!a || !b || a.basis !== b.basis) return '';
  const pairs = [
    ['kcal', 'Energy'],
    ['sugar', 'Total sugars'],
    ['fat', 'Fat'],
    ['satfat', 'Saturated fat'],
    ['carbs', 'Carbohydrate'],
    ['fiber', 'Fiber'],
    ['protein', 'Protein'],
    ['salt', 'Salt'],
  ];
  const known = pairs.filter(([k]) => a[k] != null || b[k] != null);
  return (
    '<article class="versus"><small>Per ' +
    esc(a.basis) +
    (a.basis_inferred || b.basis_inferred ? ' · Unit inferred, verify on pack' : '') +
    ' · Each row has its own scale</small><div class="duo">' +
    [a, b]
      .map((p) => '<b dir="auto">' + esc(p.name) + '<small>' + esc(p.barcode) + '</small></b>')
      .join('') +
    '</div>' +
    known
      .map(([k, title]) => {
        const high = Math.max(a[k] || 0, b[k] || 0);
        return (
          '<div class="metric">' +
          title +
          '</div><div class="duo">' +
          [a, b]
            .map(
              (p) =>
                '<div>' +
                (p[k] == null
                  ? 'Unknown'
                  : amount(p[k], MACRO[k][1]) +
                    '<span><i style="width:' +
                    (high ? (100 * p[k]) / high : 0) +
                    '%"></i></span>') +
                '</div>',
            )
            .join('') +
          '</div>'
        );
      })
      .join('') +
    '</article>'
  );
}
function showPins() {
  const selected = [...pins.keys()];
  show(
    'pins',
    selected.length
      ? `<b>Compare ${selected.length}/2</b>` +
          selected
            .map((id) => `<button data-pin="${esc(id)}">${esc(pins.get(id).name)}${icon('close')}</button>`)
            .join('') +
          (selected.length === 2
            ? '<button class="primary" data-compare>Compare now</button>'
            : '<small>Select another product</small>')
      : '',
  );
  document.querySelectorAll('.pin').forEach((b) => {
    const on = pins.has(b.dataset.pin);
    b.setAttribute('aria-pressed', on);
    b.innerHTML = on ? icon('tick') + 'Selected' : icon('scales') + 'Compare';
  });
}
function labPanel(data, mode) {
  return (
    `<article><h3>${mode}</h3><small>${esc(data.method)} · ${esc(data.ms)} ms</small>` +
    (data.results
      .map(
        (p, i) =>
          `<button class="rank" data-id="${esc(p.id)}">${i + 1}. ${esc(p.name)}<small>${esc(p.brand)} · ${+Number(p.score).toFixed(3)} · ${esc(p.barcode)}</small></button>`,
      )
      .join('') || '<p>' + esc(data.answer || 'No matches') + '</p>') +
    '</article>'
  );
}
// The address bar holds the current view, so Back, Forward and reload all work.
function route(q) {
  const hash = q ? '#' + encodeURIComponent(q) : '';
  if (decodeURIComponent(location.hash.slice(1)) !== q)
    history.pushState(null, '', hash || location.pathname);
}
function followRoute() {
  let q = '';
  try {
    q = decodeURIComponent(location.hash.slice(1));
  } catch {}
  document.querySelectorAll('dialog[open]').forEach((d) => d.close());
  if (q) run(q, { ctx: [], keepRoute: true });
  else goHome(false);
}
window.addEventListener('popstate', followRoute);
function goHome(push = true) {
  sequence++;
  setLab(false);
  last = '';
  context = [];
  $('q').value = '';
  $('q').placeholder = 'Name or barcode';
  $('start').hidden = false;
  document.body.classList.remove('compact');
  scanData = null;
  show('results', '');
  show('scan', '');
  statusText('');
  if (push) route('');
  window.scrollTo(0, 0);
}
async function run(query, { ctx = context, keepRoute = false } = {}) {
  const q = query.trim(),
    direct = /^(id|compare):/.test(q);
  const filters = direct ? {} : getFilters();
  closeSuggestions();
  if (!q && !Object.keys(filters).length) {
    statusText('Type a query or apply a filter.');
    $('q').focus();
    return;
  }
  if (direct || /^[0-9 -]+$/.test(q)) setLab(false);
  const ticket = ++sequence;
  const modes = lab ? ['bm25', 'semantic', 'hybrid', 'smart'] : ['smart'];
  const ask = (mode) =>
    request('query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ q, mode, context: lab ? [] : ctx, filters, home: store('lens.country') || '' }),
    });
  scanData = null;
  show('scan', '');
  const slow = setTimeout(() => ticket === sequence && statusText('Searching…'), 150);
  try {
    const pages = await Promise.all(modes.map(ask));
    if (ticket !== sequence) return;
    last = q;
    lastContext = ctx;
    statusText('');
    render(pages, { q, direct, keepRoute });
  } catch (e) {
    if (ticket === sequence) statusText(e.message);
  } finally {
    clearTimeout(slow);
  }
}
const CHIPS = ['Is it healthy?', 'How much sugar per serving?', 'Less sugar', 'Less salt', 'More protein'];
function render(pages, { q, direct, keepRoute, note = '' }) {
  const data = pages[0],
    single = !lab && data.results.length === 1 && data.method !== 'alternatives';
  const talk = data.method === 'context' && context.length;
  // A follow-up answer keeps the product on screen.
  context = lab ? [] : data.context || [];
  $('start').hidden = true;
  document.body.classList.add('compact');
  data.results.forEach((p) => products.set(p.id, p));
  const focus = products.get(context[0]);
  if (single) remember(data.results[0]);
  if (!keepRoute && !talk && data.method !== 'alternatives')
    route(single && ['barcode', 'record'].includes(data.method) ? 'id:' + data.results[0].id : q);
  $('q').value = direct || talk || single ? '' : q;
  const asking = single || data.method === 'alternatives' || talk;
  $('q').placeholder = asking && focus ? 'Ask about ' + focus.name : 'Name or barcode';
  if (!asking) context = [];
  const chips =
    asking && focus
      ? `<div class="ask">${CHIPS.map((a) => `<button data-query="${a}">${a}</button>`).join('')}</div>`
      : '';
  const missing = data.missing_code
    ? `<div class="actions"><button class="primary" data-contribute="${esc(data.missing_code)}">${icon('camera')}Add it with photos</button><button data-live="${esc(data.missing_code)}">Look up online</button><button data-add="${esc(data.missing_code)}">Save it only for me</button></div><small>Online lookup sends only the barcode to Open Food Facts.</small>`
    : '';
  if (data.note) note = `<p class="alert soft">${icon('warn')}<span>${esc(data.note)}</span></p>`;
  let body;
  if (lab)
    body =
      '<div class="ranks">' +
      pages.map((d, i) => labPanel(d, ['BM25', 'Semantic', 'Hybrid', 'Smart'][i])).join('') +
      '</div>';
  else if (single)
    body =
      (['barcode', 'record'].includes(data.method) ? '' : `<div class="answer">${esc(data.answer)}</div>`) +
      detail(data.results[0]) +
      chips +
      '<section id="better" hidden></section>';
  else {
    const plain = ['smart', 'comparison'].includes(data.method) && data.results.length;
    body =
      (plain && data.method === 'comparison' && data.results[0].basis === data.results[1]?.basis
        ? ''
        : plain && data.method === 'smart'
          ? ''
          : `<div class="answer${missing ? ' unknown' : ''}">${missing ? '<img src="/static/nutri/0-5.svg" width="112" height="112" alt="">' : ''}${esc(data.answer)}${missing}</div>`) +
      (data.method === 'comparison' ? comparison(data.results) : '') +
      `<div class="list">${data.results.map(card).join('')}</div>` +
      (asking ? chips : '');
  }
  const title = lab
    ? 'Rank comparison'
    : data.method === 'comparison'
      ? 'Comparison'
      : single
        ? ''
        : data.method === 'alternatives'
          ? 'Alternatives'
          : data.results.length
            ? 'Closest matches'
            : '';
  show(
    'results',
    `<div class="row head"><button data-home>${icon('back')}Home</button>${title ? `<h2>${title}</h2>` : ''}${asking && !single && focus ? `<button data-id="${esc(focus.id)}">Back to ${esc(focus.name)}</button>` : ''}<small>${esc(data.ms)} ms</small></div>${note}${body}`,
  );
  showPins();
  window.scrollTo(0, 0);
  if (single) better(data.results[0]);
}
// Alternatives load after the product, so they never delay it.
async function better(p) {
  if (!p.nutriscore || p.nutriscore === 'a') return;
  const ticket = sequence;
  try {
    const d = await request('query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ q: 'better choice', context: [p.id] }),
    });
    if (ticket !== sequence || d.method !== 'alternatives' || !$('better')) return;
    show(
      'better',
      `<h3>Better Nutri-Score in ${esc(p.category)}</h3><div class="list">${d.results.slice(0, 4).map(card).join('')}</div>`,
    );
  } catch {}
}
$('search').onsubmit = (e) => {
  e.preventDefault();
  $('q').blur();
  run($('q').value);
};

// Search as you type.
let typing, choice = -1;
function closeSuggestions() {
  clearTimeout(typing);
  typing = null;
  choice = -1;
  show('suggest', '');
  $('q').setAttribute('aria-expanded', 'false');
  $('q').removeAttribute('aria-activedescendant');
}
$('q').oninput = () => {
  const text = $('q').value;
  if (context.length || lab || text.trim().length < 2) return closeSuggestions();
  clearTimeout(typing);
  const mine = (typing = setTimeout(async () => {
    try {
      const { items } = await request('suggest?q=' + encodeURIComponent(text) + '&home=' + (store('lens.country') || ''));
      if (typing !== mine || $('q').value !== text || document.activeElement !== $('q')) return;
      choice = -1;
      show(
        'suggest',
        items
          .map(
            (p, i) =>
              `<div role="option" id="s${i}" aria-selected="false" data-id="${esc(p.id)}"><span class="thumb">${p.photos.front ? `<img src="${photoURL(p, 'front')}" alt="">` : `<span class="blank">${icon('box')}</span>`}</span><span class="what"><b dir="auto">${esc(p.name)}</b><small dir="auto">${[p.brand, p.quantity].filter(Boolean).map(esc).join(' · ')}</small></span>${grade(p)}</div>`,
          )
          .join(''),
      );
      $('q').setAttribute('aria-expanded', String(!!items.length));
    } catch {}
  }, 120));
};
$('q').onkeydown = (e) => {
  const options = [...$('suggest').children];
  if (e.key === 'Escape' && options.length) {
    e.preventDefault();
    return closeSuggestions();
  }
  if (e.key === 'Enter' && choice >= 0 && options[choice]) {
    e.preventDefault();
    return run('id:' + options[choice].dataset.id, { ctx: [] });
  }
  if (!options.length || !['ArrowDown', 'ArrowUp'].includes(e.key)) return;
  e.preventDefault();
  choice = (choice + (e.key === 'ArrowDown' ? 1 : -1) + options.length) % options.length;
  options.forEach((o, i) => o.setAttribute('aria-selected', i === choice));
  $('q').setAttribute('aria-activedescendant', 's' + choice);
};
$('suggest').onpointerdown = (e) => {
  const option = e.target.closest('[data-id]');
  if (!option) return;
  e.preventDefault();
  run('id:' + option.dataset.id, { ctx: [] });
};
$('q').onblur = () => setTimeout(closeSuggestions, 100);

document.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset;
  if ('live' in d) {
    const ticket = ++sequence;
    statusText('Checking Open Food Facts…');
    request('lookup', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ code: d.live }),
    })
      .then(() => ticket === sequence && run(d.live, { ctx: [] }))
      .catch((e) => {
        if (ticket === sequence) statusText(e.message);
      });
  }
  if ('query' in d) run(d.query);
  if ('id' in d) run('id:' + d.id, { ctx: [] });
  if ('shot' in d) {
    const p = products.get(context[0]);
    $('stage').innerHTML = picture(p, d.shot);
    b.parentElement
      .querySelectorAll('button')
      .forEach((x) => x.setAttribute('aria-pressed', x === b));
  }
  if ('pin' in d) {
    if (pins.has(d.pin)) pins.delete(d.pin);
    else if (pins.size < 2) pins.set(d.pin, products.get(d.pin));
    else {
      toast('Remove a selected product first.');
      return;
    }
    showPins();
  }
  if ('compare' in d) run('compare:' + [...pins.keys()].join(','));
  if ('home' in d) goHome();
});
