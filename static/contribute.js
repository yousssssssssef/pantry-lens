'use strict';
// Adding a product for everyone: photos, automatic reading, then a review in the editor.
const adder = $('contribute'),
  VIEWS = {
    front: ['Front of pack', 'Name and brand'],
    panel: ['Nutrition facts', 'The whole table'],
    back: ['Ingredients', 'Optional'],
  };
let taken = {},
  takenURLs = [],
  addTicket = 0,
  lastReading = null;
const home = () => store('lens.country') || '';
const countryList = request('countries')
  .then((d) => d.items)
  .catch(() => []);
countryList.then((items) => {
  const options = items.map((c) => `<option value="${c.code}">${esc(c.name)}</option>`).join('');
  document.querySelectorAll('select[data-countries]').forEach((s) => {
    s.insertAdjacentHTML('beforeend', options);
    if (s.dataset.countries === 'home') s.value = home();
  });
});
document.addEventListener('change', (e) => {
  if (e.target.dataset?.countries !== 'home') return;
  store('lens.country', e.target.value);
  document.querySelectorAll('select[data-countries=home]').forEach((s) => (s.value = e.target.value));
});

function showTaken() {
  takenURLs.forEach((u) => URL.revokeObjectURL(u));
  takenURLs = [];
  $('views').innerHTML = Object.entries(VIEWS)
    .map(([k, [title, note]]) => {
      let src = '';
      if (taken[k]) takenURLs.push((src = URL.createObjectURL(taken[k])));
      return `<label class="pack${src ? ' has' : ''}">${src ? `<img src="${src}" alt="">` : icon('camera')}<span><b>${title}</b><small>${src ? 'Tap to replace' : note}</small></span><input type="file" accept="image/*,.heic,.heif" data-view="${k}" aria-label="Photo: ${title}"></label>`;
    })
    .join('');
  $('readPack').disabled = !(taken.front && taken.panel);
}
function openContribute(code = '') {
  if ($('library').open) $('library').close();
  taken = {};
  lastReading = null;
  $('addCode').value = code;
  $('addCode').readOnly = !!code;
  $('addNote').textContent = '';
  $('readPack').textContent = 'Read the photos';
  $('skipBack').hidden = true;
  // A photo that showed no barcode can still be the nutrition table or the front.
  if (scanData?.file && !code && Object.keys(scanData.fields || {}).length) taken.panel = scanData.file;
  showTaken();
  adder.showModal();
}
$('views').onchange = async (e) => {
  const kind = e.target.dataset.view,
    file = e.target.files[0];
  if (!file) return;
  taken[kind] = await lighter(file);
  $('addNote').textContent = '';
  $('skipBack').hidden = true;
  $('readPack').textContent = 'Read the photos';
  showTaken();
};
// Phone photos are far larger than the readers need. Formats the browser cannot draw go unchanged.
async function lighter(file) {
  try {
    const picture = await createImageBitmap(file, { imageOrientation: 'from-image' }),
      scale = Math.min(1, 2400 / Math.max(picture.width, picture.height)),
      canvas = document.createElement('canvas');
    canvas.width = Math.round(picture.width * scale);
    canvas.height = Math.round(picture.height * scale);
    canvas.getContext('2d').drawImage(picture, 0, 0, canvas.width, canvas.height);
    picture.close();
    const blob = await new Promise((done) => canvas.toBlob(done, 'image/jpeg', 0.92));
    return blob ? new File([blob], 'photo.jpg', { type: 'image/jpeg' }) : file;
  } catch {
    return file;
  }
}
function review() {
  adder.close();
  openEditor({ ...lastReading.draft }, null, { country: $('addCountry').value, reading: lastReading, photos: { ...taken } });
}
$('addForm').onsubmit = async (e) => {
  e.preventDefault();
  const code = cleanDigits($('addCode').value).replace(/[ -]/g, '');
  if (!checksum(code)) {
    $('addNote').textContent = 'Check the barcode. Its length or last digit is wrong.';
    return;
  }
  const ticket = ++addTicket,
    body = new FormData();
  for (const [kind, file] of Object.entries(taken)) body.append(kind, file);
  adder.classList.add('working');
  $('addFields').disabled = true;
  $('addNote').textContent = 'Reading the photos. This takes about 15 seconds.';
  try {
    const got = await request('read?barcode=' + code, { method: 'POST', body });
    if (ticket !== addTicket) return;
    lastReading = got;
    if (!got.draft.ingredients && !taken.back) {
      $('addNote').textContent =
        'The ingredients are not readable in these photos. Add a photo of that side, or continue without it.';
      $('skipBack').hidden = false;
      return;
    }
    review();
  } catch (err) {
    if (ticket === addTicket) $('addNote').textContent = err.message;
  } finally {
    if (ticket === addTicket) {
      adder.classList.remove('working');
      $('addFields').disabled = false;
    }
  }
};
$('skipBack').onclick = review;
adder.addEventListener('close', () => {
  addTicket++;
  adder.classList.remove('working');
  $('addFields').disabled = false;
});
document.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (b && 'contribute' in b.dataset) openContribute(b.dataset.contribute);
});

// What this person added, shown under My products.
const STATE = { new: 'Not checked yet', approved: 'Checked', hidden: 'Hidden by the owner' };
let given = [];
async function showGiven() {
  given = (await request('contributions')).items;
  given.forEach((p) => products.set(p.id, p));
  show(
    'given',
    given.length
      ? '<h3>Added for everyone</h3>' +
          given
            .map(
              (p) =>
                `<div class="saved"><button data-id="${esc(p.id)}">${esc(p.name)}<small>${esc(p.countries[0])} · ${STATE[p.community]}</small></button><button data-amend="${esc(p.id)}">Edit</button></div>`,
            )
            .join('')
      : '',
  );
}
$('libraryBtn').addEventListener('click', () => showGiven().catch(() => show('given', '')));
document.addEventListener('click', (e) => {
  const id = e.target.closest('button')?.dataset.amend;
  if (id) amend(products.get(id));
});
function amend(row, back = '') {
  openEditor(row, null, { country: row.country, revision: row.revision, back });
}
// The owner's page links here to edit any entry, hidden ones included.
async function amendFromLink(id) {
  const [code, country] = id.split('@');
  const { item } = await request(`admin/entries/${encodeURIComponent(code)}/${encodeURIComponent(country)}`);
  amend(item, '/admin#' + id);
}
if (location.hash.startsWith('#edit=')) {
  const id = decodeURIComponent(location.hash.slice(6));
  history.replaceState(null, '', location.pathname);
  goHome(false);
  amendFromLink(id).catch((e) => statusText(e.message));
}
session.then((s) => ($('adminLink').hidden = !s?.owner));
