'use strict';
const $ = (id) => document.getElementById(id);
const esc = (v) =>
  String(v ?? '').replace(/[&<>"']/g, (c) => ({ '&': '&amp;', '<': '&lt;', '>': '&gt;', '"': '&quot;', "'": '&#39;' })[c]);
const number = (n) => Number(n).toLocaleString('en');
const form = $('narrow'),
  STATE = { new: 'To check', approved: 'Checked', hidden: 'Hidden' };
const NUTRIENTS = {
  kcal: 'Energy (kcal)', fat: 'Fat (g)', satfat: 'Saturated fat (g)', carbs: 'Carbohydrate (g)',
  sugar: 'Total sugars (g)', fiber: 'Fiber (g)', protein: 'Protein (g)', salt: 'Salt (g)',
};
const FLAGS = {
  'energy-mismatch': 'Energy does not match fat, carbohydrate and protein',
  'sugar-above-carbs': 'Sugars exceed carbohydrate',
  'satfat-above-fat': 'Saturated fat exceeds total fat',
  'mass-above-100': 'Nutrients add up to more than 100 g',
};
let source = 'entries',
  country = '',
  summary,
  rows = new Map(),
  next = 0,
  ticket = 0;

async function request(path, options = {}) {
  if (options.json) {
    options = { method: 'POST', ...options, headers: { 'Content-Type': 'application/json' }, body: JSON.stringify(options.json) };
    delete options.json;
  }
  const response = await fetch('/api/' + path, options),
    data = await response.json().catch(() => ({}));
  if (!response.ok) throw Error(typeof data.detail === 'string' ? data.detail : 'The request failed. Check the filters.');
  return data;
}
const fail = (e) => ($('totals').textContent = e.message);

async function loadSummary() {
  summary = await request('admin/summary');
  const t = summary.totals;
  $('totals').textContent =
    `${number(t.entries)} added by people: ${number(t.new)} to check, ${number(t.approved)} checked, ${number(t.hidden)} hidden. ` +
    `${number(t.week)} in the last 7 days. ${(t.photo_bytes / 1e6).toFixed(1)} MB of photos. ` +
    `${number(summary.catalog)} products in the public catalog.` +
    (summary.counting ? ' The public counts per country are being prepared. Reload in a minute.' : '');
  $('hold').checked = summary.hold;
  const fill = (name, first, items) => {
    const field = form.elements[name],
      kept = field.value;
    field.innerHTML = `<option value="">${first}</option>` + items.map(([v, n]) => `<option value="${esc(v)}">${esc(n)}</option>`).join('');
    field.value = kept;
  };
  fill('person', 'Added by anyone', summary.people.map((p) => [p.id, `${p.name} (${p.entries})`]));
  fill('category', 'Any category', summary.categories.map((c) => [c, c]));
  showCountries();
}
function showCountries() {
  const text = $('find').value.trim().toLowerCase();
  const list = summary.countries
    .filter((c) => c.name.toLowerCase().includes(text) || c.country.toLowerCase() === text)
    .sort((a, b) => b.new - a.new || b.entries - a.entries || b.catalog - a.catalog);
  const all = { country: '', name: 'All countries', entries: summary.totals.entries, new: summary.totals.new, catalog: summary.catalog };
  $('countries').tBodies[0].innerHTML = [...(text ? [] : [all]), ...list]
    .map(
      (c) =>
        `<tr><th scope="row"><button data-country="${c.country}" aria-pressed="${c.country === country}">${esc(c.name)}</button></th><td>${number(c.entries)}</td><td class="${c.new ? 'due' : ''}">${number(c.new)}</td><td>${number(c.catalog)}</td></tr>`,
    )
    .join('');
}

const photoURL = (p, kind) =>
  p.country ? `/api/contributions/${p.barcode}/${p.country}/photo/${kind}` : `/api/photo/${p.barcode}/${kind}`;
function line(p) {
  rows.set(p.id, p);
  const about = [p.brand, p.quantity, p.barcode, p.category].filter(Boolean).map(esc).join(' · ');
  const extra = p.country
    ? `${esc(p.countries[0])} · ${esc(p.contributor)} · ${new Date(p.modified * 1000).toLocaleDateString('en', { day: 'numeric', month: 'short', year: 'numeric' })}${p.flags.length ? ' · Values do not fit together' : ''}`
    : `Sold in ${esc(p.countries.slice(0, 6).join(', ') || 'unknown countries')}${p.countries.length > 6 ? ` and ${p.countries.length - 6} more` : ''}`;
  return `<div class="line"><button data-open="${esc(p.id)}"><span class="thumb">${p.photos.front ? `<img loading="lazy" src="${photoURL(p, 'front')}" alt="">` : ''}</span><span class="what"><b dir="auto">${esc(p.name)}</b><small dir="auto">${about}</small><small>${extra}</small></span>${p.community ? `<span class="state ${p.community}">${STATE[p.community]}</span>` : ''}</button></div>`;
}
const value = (name) => form.elements[name].value.trim();
async function load(more = false) {
  const mine = ++ticket;
  if (!more) {
    rows = new Map();
    next = 0;
  }
  let data, more_;
  if (source === 'entries') {
    const names = ['text', 'state', 'issue', 'person', 'category', 'sort'];
    data = await request(`admin/entries?offset=${next}`, { json: { country, ...Object.fromEntries(names.map((n) => [n, value(n)])) } });
    if (mine !== ticket) return;
    next += data.items.length;
    more_ = next < data.total;
    $('found').textContent = `${number(data.total)} ${data.total === 1 ? 'entry' : 'entries'}`;
  } else {
    const filters = { country, category: value('kind'), brand: value('brand'), nutriscore: value('nutriscore') };
    data = await request('admin/catalog', { json: { text: value('text'), filters, after: next } });
    if (mine !== ticket) return;
    next = data.next;
    more_ = !!next;
    $('found').textContent = 'Most scanned first';
  }
  const html = data.items.map(line).join('');
  if (more) $('rows').insertAdjacentHTML('beforeend', html);
  else $('rows').innerHTML = html || '<p class="note">Nothing matches. Change the country or the filters.</p>';
  $('next').hidden = !more_;
  const query = new URLSearchParams({ country, state: value('state') });
  $('csv').href = '/api/admin/export?kind=csv&' + query;
  $('json').href = '/api/admin/export?kind=json&' + query;
}
const reload = () => load().catch((e) => ($('found').textContent = e.message));

async function open(id) {
  let p = rows.get(id),
    history = [];
  if (id.includes('@')) {
    const data = await request('admin/entries/' + id.replace('@', '/'));
    p = data.item;
    history = data.history;
    rows.set(id, p);
  }
  const shots = ['panel', 'front', 'back'].filter((k) => p.photos[k]);
  const names = { panel: 'Nutrition facts', front: 'Front', back: 'Ingredients' };
  $('record').innerHTML = `<div class="row"><h2 id="recordname" dir="auto">${esc(p.name)}</h2><button data-shut>Close</button></div>
    ${p.flags.length ? `<p class="alert soft">${esc(p.flags.map((f) => FLAGS[f] || f).join('. '))}.</p>` : ''}
    <div class="body"><div>${shots.length ? `<img class="big" src="${photoURL(p, shots[0])}" alt="${names[shots[0]]}"><div class="tabs">${shots.map((k, i) => `<button data-shot="${k}" aria-pressed="${!i}">${names[k]}</button>`).join('')}</div>` : '<p class="note">No photo.</p>'}</div>
    <div><table><thead><tr><th scope="col">Nutrition</th><th scope="col">Per ${esc(p.basis)}</th></tr></thead><tbody>${Object.entries(
      NUTRIENTS,
    )
      .map(([k, n]) => `<tr><th scope="row">${n}</th><td>${p[k] ?? 'Unknown'}</td></tr>`)
      .join('')}</tbody></table>
      <dl><dt>Barcode</dt><dd>${esc(p.barcode)}</dd><dt>Brand</dt><dd dir="auto">${esc(p.brand || 'Unknown')}</dd><dt>Pack</dt><dd>${esc(p.quantity || 'Unknown')}</dd><dt>Category</dt><dd>${esc(p.category)}</dd><dt>${p.country ? 'Bought in' : 'Sold in'}</dt><dd>${esc(p.countries.join(', '))}</dd><dt>Ingredients</dt><dd dir="auto">${esc(p.ingredients || 'Not recorded')}</dd><dt>Allergens</dt><dd>${esc(p.allergens.join(', ') || 'Not recorded')}</dd>
      ${history.length ? `<dt>History</dt><dd><ol>${history.map((h) => `<li>${esc(h.person)} ${h.action === 'approved' ? 'approved it' : h.action === 'hidden' ? 'hid it' : h.action + ' it'}, ${new Date(h.at * 1000).toLocaleString('en', { dateStyle: 'medium', timeStyle: 'short' })}</li>`).join('')}</ol></dd>` : ''}</dl></div></div>
    <p id="problem" class="danger" role="alert"></p>
    ${p.community ? `<div class="actions">${p.community !== 'approved' ? `<button class="primary" data-decide="approved">Approve</button>` : ''}<button data-change>Edit</button>${p.community !== 'hidden' ? '<button data-decide="hidden">Hide</button>' : ''}<button class="danger" data-erase>Delete</button></div>` : `<a href="/#${encodeURIComponent('id:' + p.id)}">Open the product page</a>`}`;
  $('record').dataset.id = id;
  if (!$('record').open) $('record').showModal();
}
document.addEventListener('click', async (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const d = b.dataset,
    p = rows.get($('record').dataset.id);
  try {
    if ('country' in d) {
      country = d.country;
      showCountries();
      reload();
    } else if (d.source) {
      source = d.source;
      document.querySelectorAll('[data-source]').forEach((x) => x.setAttribute('aria-pressed', x === b));
      showFields();
      reload();
    } else if (d.open) await open(d.open);
    else if ('shut' in d) $('record').close();
    else if (d.shot) {
      $('record').querySelector('.big').src = photoURL(p, d.shot);
      $('record').querySelectorAll('[data-shot]').forEach((x) => x.setAttribute('aria-pressed', x === b));
    } else if (d.decide) {
      await request(`admin/entries/${p.barcode}/${p.country}/state`, { json: { state: d.decide, revision: p.revision } });
      $('record').close();
      await Promise.all([loadSummary(), load()]);
    } else if ('change' in d) location.assign('/#edit=' + encodeURIComponent(p.id));
    else if ('erase' in d) {
      if (!confirm(`Delete ${p.name} and its photos for everyone? This cannot be undone.`)) return;
      await request(`contributions/${p.barcode}/${p.country}?revision=${encodeURIComponent(p.revision)}`, { method: 'DELETE' });
      $('record').close();
      await Promise.all([loadSummary(), load()]);
    } else if (b.id === 'next') await load(true);
  } catch (err) {
    ($('record').open ? $('problem') : $('found')).textContent = err.message;
  }
});
function showFields() {
  form.querySelectorAll('[data-for]').forEach((f) => (f.hidden = f.dataset.for !== source));
  $('exports').hidden = source !== 'entries';
}
let typing;
form.oninput = () => {
  clearTimeout(typing);
  typing = setTimeout(reload, 220);
};
form.onsubmit = (e) => {
  e.preventDefault();
  reload();
};
$('find').oninput = showCountries;
$('hold').onchange = async () => {
  try {
    await request('admin/settings', { method: 'PUT', json: { hold: $('hold').checked } });
  } catch (e) {
    $('hold').checked = !$('hold').checked;
    fail(e);
  }
};
showFields();
loadSummary().catch(fail);
reload();
const linked = decodeURIComponent(location.hash.slice(1));
if (/^\d+@[A-Z]{2}$/.test(linked)) open(linked).catch(fail);
