'use strict';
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
const fields = [...document.querySelectorAll('.fields input')];
const pins = new Map(),
  products = new Map();
let context = [],
  lab = false,
  sequence = 0,
  last = '',
  previous,
  lastLab = false,
  lastContext = [];
const statusText = (text) => {
  $('status').textContent = text;
};
$('credit').innerHTML =
  '<a href="https://world.openfoodfacts.org/data" target="_blank" rel="noopener noreferrer">Open Food Facts contributors · ODbL 1.0 ↗</a>';
async function request(path, options) {
  const response = await fetch('/api/' + path, options);
  const data = await response.json().catch(() => ({}));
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
function refreshCount() {
  return request('info')
    .then(({ count }) => {
      $('count').textContent = Number(count).toLocaleString('en') + ' products indexed';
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
  const count = Object.keys(getFilters()).length;
  $('active').textContent = count || '';
}
$('filtersBtn').onclick = () => {
  $('filters').hidden = !$('filters').hidden;
  $('filtersBtn').setAttribute('aria-expanded', !$('filters').hidden);
};
fields.forEach((i) => (i.oninput = filterCount));
$('clear').onclick = () => {
  fields.forEach((i) => (i.value = ''));
  filterCount();
};
function setLab(on) {
  lab = on;
  document.body.classList.toggle('lab', on);
  $('labBtn').setAttribute('aria-pressed', on);
  $('labInfo').hidden = !on;
  $('mode').closest('label').hidden = on;
}
$('labBtn').onclick = () => {
  setLab(!lab);
  if (last && !/^(id|compare):/.test(last)) run(last, { ctx: lastContext });
  else $('q').focus();
};
$('mode').onchange = () => {
  if (last && !/^(id|compare):/.test(last)) run(last, { ctx: lastContext });
};
function facts(p) {
  return (
    '<div class="facts">' +
    [
      ['kcal', 'Energy'],
      ['sugar', 'Sugar'],
      ['protein', 'Protein'],
      ['fat', 'Fat'],
    ]
      .map(
        ([key, title]) =>
          '<div><small>' +
          title +
          '</small><strong>' +
          (p[key] == null ? '—' : esc(p[key]) + ' ' + (key === 'kcal' ? 'kcal' : 'g')) +
          '</strong></div>',
      )
      .join('') +
    '</div>'
  );
}
function comparison([a, b]) {
  if (!a || !b || a.basis !== b.basis) return '';
  const pairs = [
    ['kcal', 'Energy'],
    ['sugar', 'Total sugars'],
    ['fat', 'Fat'],
    ['protein', 'Protein'],
  ];
  return (
    '<article class="versus"><small>Per ' +
    esc(a.basis) +
    (a.basis_inferred || b.basis_inferred ? ' · Unit inferred, verify on pack' : '') +
    ' · Each row has its own scale</small><div class="duo">' +
    [a, b]
      .map((p) => '<b dir="auto">' + esc(p.name) + '<small>' + esc(p.barcode) + '</small></b>')
      .join('') +
    '</div>' +
    pairs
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
                  : esc(p[k]) +
                    (k === 'kcal' ? ' kcal' : ' g') +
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
function card(p, i, open) {
  products.set(p.id, p);
  const source = /^https?:\/\//i.test(p.source)
    ? '<a href="' +
      esc(p.source) +
      '" target="_blank" rel="noopener noreferrer">View source record ↗</a>'
    : '';
  return `<article>
    <div class="row"><small>${i + 1} · ${esc(p.brand || p.category)} · ${esc(p.barcode)} · ${p.local ? 'My products · ' : p.live ? 'Live record · ' : ''}per ${esc(p.basis)}${p.basis_inferred ? ' (unit inferred)' : ''}</small>
    <button class="pin" data-pin="${esc(p.id)}" aria-pressed="${pins.has(p.id)}">${pins.has(p.id) ? '✓ Selected' : '+ Compare'}</button></div>
    <button dir="auto" class="title" data-id="${esc(p.id)}">${esc(p.name)}</button>
    ${p.local ? '<button data-edit="' + esc(p.id) + '">Edit label</button>' : p.live ? '<button data-import="' + esc(p.id) + '">Review and save</button>' : ''}
    ${facts(p)}
    <details ${open ? 'open' : ''}><summary>Ingredients, allergens &amp; source</summary>
    <p dir="auto">${esc(p.ingredients || 'Ingredients unavailable.')}</p>
    <p>Listed allergens · ${esc(p.allergens?.join(', ') || 'Unknown or unlisted')}. Check the package.</p>
    <p>${p.local ? esc('Checked ' + new Date(p.updated).toLocaleDateString() + ' · ' + p.origin) + ' · ' : ''}${esc(p.category)} · ${esc(p.barcode || 'No barcode')} · Score ${esc(p.score ?? '—')}</p>${source}</details></article>`;
}
function showPins() {
  const selected = [...pins.keys()];
  show(
    'pins',
    selected.length
      ? `<b>Compare ${selected.length}/2</b>` +
          selected
            .map((id) => `<button data-pin="${esc(id)}">${esc(pins.get(id).name)} ×</button>`)
            .join('') +
          (selected.length === 2
            ? '<button class="primary" data-compare>Compare now</button>'
            : '<small>Select another product</small>')
      : '',
  );
  document.querySelectorAll('.pin').forEach((b) => {
    const on = pins.has(b.dataset.pin);
    b.setAttribute('aria-pressed', on);
    b.textContent = on ? '✓ Selected' : '+ Compare';
  });
}
function labPanel(data, mode) {
  return (
    `<article><h3>${mode}</h3><small>${esc(data.method)} · ${esc(data.ms)} ms</small>` +
    (data.results
      .map(
        (p, i) =>
          `<button class="rank" data-id="${esc(p.id)}">${i + 1}. ${esc(p.name)}<small>${esc(p.brand)} · ${esc(p.score)} · ${esc(p.barcode)}</small></button>`,
      )
      .join('') || '<p>' + esc(data.answer || 'No matches') + '</p>') +
    '</article>'
  );
}
async function run(query, { ctx = context, keepScan = false } = {}) {
  const q = query.trim(),
    direct = /^(id|compare):/.test(q);
  const filters = direct ? {} : getFilters();
  if (!q && !Object.keys(filters).length) {
    statusText('Type a query or apply a filter.');
    $('q').focus();
    return;
  }
  if (direct || /^[0-9 -]+$/.test(q)) setLab(false);
  const ticket = ++sequence;
  const modes = lab ? ['bm25', 'semantic', 'hybrid', 'smart'] : [$('mode').value];
  const ask = (mode) =>
    request('query', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ q, mode, context: lab ? [] : ctx, filters }),
    });
  if (!keepScan) {
    scanData = null;
    show('scan', '');
  }
  statusText('Searching…');
  try {
    const pages = await Promise.all(modes.map(ask));
    if (ticket !== sequence) return;
    const data = pages[0];
    if (!lab && data.results.length && ['barcode', 'record'].includes(data.method))
      remember(data.results[0]);
    if (direct && last && !/^(id|compare):/.test(last))
      previous = { q: last, lab: lastLab, ctx: lastContext };
    if (!direct) previous = null;
    last = q;
    lastLab = lab;
    lastContext = ctx;
    $('start').hidden = true;
    document.body.classList.add('compact');
    context = lab ? [] : data.context || [];
    $('q').value = direct ? '' : q;
    const focus = data.results.find((p) => p.id === context[0]) || products.get(context[0]);
    $('q').placeholder = context.length
      ? 'Ask about ' + (focus?.name || 'this product')
      : 'Name or barcode';
    statusText('');
    const actions = context.length
      ? [
          focus?.basis === '100ml' ? 'How much sugar in 200 ml?' : 'How much sugar in 15 g?',
          'Ingredients',
          'Less sugar',
          'More protein',
          'Fewer calories',
        ]
      : [];
    show(
      'results',
      `<div class="row"><h2>${lab ? 'Rank comparison' : direct ? (q.startsWith('compare:') ? 'Comparison' : 'Product details') : 'Search results'}</h2>
    <div>${previous ? '<button data-back>← Results</button>' : ''}<button data-reset>New search</button></div></div>` +
        (lab
          ? '<div class="ranks">' +
            pages.map((d, i) => labPanel(d, ['BM25', 'Semantic', 'Hybrid', 'Smart'][i])).join('') +
            '</div>'
          : `<div class="method">${esc(data.method)} · ${data.results.length} shown · ${esc(data.ms)} ms</div>
      <div class="answer">${esc(data.method === 'comparison' && data.results[0].basis === data.results[1].basis ? 'Comparing two products on the same basis.' : data.answer || 'No matching records.')}
      ${data.missing_code ? '<div class="actions"><button class="primary" data-add="' + esc(data.missing_code) + '">Add this product</button><button data-live="' + esc(data.missing_code) + '">Send barcode to Open Food Facts for live lookup ↗</button></div>' : ''}
      ${actions.length ? '<p class="focus">Follow up on ' + esc(focus?.name || 'this product') + ' · ' + esc(focus?.barcode) + '</p><div class="actions">' + actions.map((a) => `<button data-query="${a}">${a}</button>`).join('') + '</div>' : ''}</div>` +
            (data.method === 'comparison' ? comparison(data.results) : '') +
            data.results.map((p, i) => card(p, i, direct)).join('')),
    );
    window.scrollTo(0, 0);
  } catch (e) {
    if (ticket === sequence) statusText(e.message);
  }
}
$('search').onsubmit = (e) => {
  e.preventDefault();
  $('q').blur();
  run($('q').value);
};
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
      .then(() => {
        if (ticket === sequence) run(d.live, { ctx: [], keepScan: true });
      })
      .catch((e) => {
        if (ticket === sequence) statusText(e.message);
      });
  }
  if ('query' in d) run(d.query);
  if ('id' in d) run('id:' + d.id);
  if ('pin' in d) {
    if (pins.has(d.pin)) pins.delete(d.pin);
    else if (pins.size < 2) pins.set(d.pin, products.get(d.pin));
    else {
      statusText('Remove a selection first.');
      $('pins').scrollIntoView();
      return;
    }
    statusText('');
    showPins();
  }
  if ('compare' in d) run('compare:' + Array.from(pins.keys()).join(','));
  if ('back' in d && previous) {
    setLab(previous.lab);
    run(previous.q, { ctx: previous.ctx });
  }
  if ('reset' in d) {
    sequence++;
    setLab(false);
    last = '';
    context = [];
    previous = null;
    $('q').value = '';
    $('q').placeholder = 'Name or barcode';
    $('start').hidden = false;
    document.body.classList.remove('compact');
    scanData = null;
    show('results', '');
    show('scan', '');
    statusText('');
    $('q').focus();
    window.scrollTo(0, 0);
  }
});
