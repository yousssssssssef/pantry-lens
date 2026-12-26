'use strict';
const camera = $('scanner'),
  editor = $('editor'),
  video = $('feed'),
  form = $('entry'),
  field = (k) => form.elements.namedItem(k);
const macro = Object.fromEntries(
  Object.entries(MACRO).map(([k, [title, unit]]) => [k, `${title} (${unit})`]),
);
$('nutrients').innerHTML = Object.entries(macro)
  .map(
    ([k, v]) =>
      '<label>' +
      v +
      '<input type="number" inputmode="decimal" min="0" max="' +
      (k === 'kcal' ? 950 : 100) +
      '" step="any" name="' +
      k +
      '" placeholder="Unknown"></label>',
  )
  .join('');
let stream,
  epoch = 0,
  targetLabel = false,
  facing = 'environment',
  scanData = null,
  original = null,
  originType = 'manual',
  busy = false,
  dirty = false,
  toastTimer;
function toast(message) {
  clearTimeout(toastTimer);
  $('toast').textContent = message;
  $('toast').hidden = false;
  toastTimer = setTimeout(() => ($('toast').hidden = true), 3300);
}
function historyRows() {
  try {
    return JSON.parse(localStorage.getItem('lens.history') || '[]');
  } catch {
    return [];
  }
}
function setHistory(list) {
  try {
    localStorage.setItem('lens.history', JSON.stringify(list));
  } catch {}
  show(
    'recent',
    list.length
      ? '<div class="row shelf"><h2>Recently viewed</h2><button id="clearHistory">Clear</button></div><div class="actions">' +
          list
            .map((p) => '<button data-id="' + esc(p.id) + '">' + esc(p.name) + '</button>')
            .join('') +
          '</div>'
      : '',
  );
}
function remember(p) {
  setHistory(
    [{ id: p.id, name: p.name }, ...historyRows().filter((x) => x.id !== p.id)].slice(0, 8),
  );
}
setHistory(historyRows());
function stopCamera() {
  epoch++;
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  video.srcObject = null;
  camera.classList.remove('running');
  $('activate').disabled = false;
  $('capture').disabled = $('flip').disabled = true;
  $('torch').hidden = true;
}
function hint(message) {
  $('hint').textContent = message;
}
const GUIDE = 'Hold a barcode in the frame. For a label or pack front, take a photo.';
function openScan(label = false) {
  targetLabel = label;
  stopCamera();
  $('digits').value = '';
  $('samples').hidden = $('manual').hidden = label;
  $('scantitle').textContent = label ? 'Photograph the label' : 'Scan a product';
  hint('');
  camera.showModal();
  startCamera();
}
$('cameraBtn').onclick = $('poster').onclick = () => openScan();
$('uploadBtn').onclick = () => {
  targetLabel = false;
  $('photo').click();
};
$('choose').onclick = () => {
  stopCamera();
  $('photo').click();
};
$('attach').onclick = () => openScan(true);
camera.addEventListener('close', stopCamera);
document.addEventListener('visibilitychange', () => {
  if (document.hidden && camera.open) {
    stopCamera();
    hint('Camera paused. Start again when you’re ready.');
  }
});
window.addEventListener('pagehide', stopCamera);
function frame(limit) {
  const { videoWidth: w, videoHeight: h } = video;
  if (!w || !h) throw Error('Waiting for camera…');
  const scale = Math.min(1, limit / Math.max(w, h)),
    canvas = document.createElement('canvas');
  canvas.width = Math.round(w * scale);
  canvas.height = Math.round(h * scale);
  canvas.getContext('2d').drawImage(video, 0, 0, canvas.width, canvas.height);
  return new Promise((resolve, reject) =>
    canvas.toBlob(
      (blob) =>
        blob
          ? resolve(new File([blob], 'capture.jpg', { type: 'image/jpeg' }))
          : reject(Error('Retry capture.')),
      'image/jpeg',
      0.94,
    ),
  );
}
async function sendImage(route, file) {
  if (file.size > 12 * 1024 * 1024) throw Error('Choose an image no larger than 12 MiB.');
  const body = new FormData();
  body.append('file', file);
  return request(route, { method: 'POST', body });
}
// Chrome and Android ship a barcode detector. It reads frames without an upload.
let native;
async function detector() {
  if (native === undefined) {
    native = null;
    try {
      const wanted = ['ean_13', 'ean_8', 'upc_a'],
        have = await BarcodeDetector.getSupportedFormats();
      const formats = wanted.filter((f) => have.includes(f));
      if (formats.includes('ean_13')) native = new BarcodeDetector({ formats });
    } catch {}
  }
  return native;
}
const checksum = (code) =>
  /^(\d{8}|\d{12,13})$/.test(code) &&
  [...code].reverse().reduce((sum, d, i) => sum + d * (i % 2 ? 3 : 1), 0) % 10 === 0;
async function scanLoop(ticket) {
  let prev = null,
    tries = 0;
  const eye = await detector();
  while (epoch === ticket && camera.open && stream) {
    if (!targetLabel && video.readyState >= 2) {
      try {
        let codes = [];
        if (eye) {
          const seen = await eye.detect(video).catch(() => []);
          codes = [...new Set(seen.map((c) => c.rawValue).filter(checksum))];
        }
        // The server decoder is slower but reads harder frames.
        if (!codes.length && (!eye || tries % 4 === 3)) {
          const r = await sendImage('decode', await frame(1440));
          codes = r.multiple ? ['', ''] : r.barcode ? [r.barcode] : [];
        }
        if (ticket !== epoch || !camera.open) return;
        const code = codes.length === 1 ? codes[0] : null;
        if (code && code === prev) return readPhoto(await frame(1800));
        prev = code;
        tries++;
        hint(
          codes.length > 1
            ? 'Several barcodes in view. Move closer to one.'
            : code
              ? 'Barcode found. Hold still.'
              : tries > 25
                ? 'No clear barcode yet. Add light, or take a photo of the label.'
                : GUIDE,
        );
      } catch (e) {
        if (ticket === epoch) {
          stopCamera();
          hint(e.message);
        }
        return;
      }
    }
    await new Promise((done) => setTimeout(done, eye ? 90 : 200));
  }
}
async function startCamera() {
  stopCamera();
  const ticket = epoch;
  if (!navigator.mediaDevices?.getUserMedia) {
    hint('Camera access needs localhost or HTTPS. You can upload a photo instead.');
    return;
  }
  $('activate').disabled = true;
  hint('Waiting for camera access…');
  try {
    const incoming = await navigator.mediaDevices.getUserMedia({
      audio: false,
      video: { facingMode: { ideal: facing }, width: { ideal: 1920 }, height: { ideal: 1080 } },
    });
    if (epoch !== ticket || !camera.open) {
      incoming.getTracks().forEach((t) => t.stop());
      return;
    }
    stream = incoming;
    video.srcObject = incoming;
    await video.play();
    if (ticket !== epoch) return;
    incoming.getVideoTracks()[0].onended = () => {
      if (epoch === ticket) {
        stopCamera();
        hint('Camera disconnected. Reconnect or upload a photo.');
      }
    };
    camera.classList.add('running');
    $('capture').disabled = $('flip').disabled = false;
    $('torch').hidden = !incoming.getVideoTracks()[0].getCapabilities?.().torch;
    $('torch').setAttribute('aria-pressed', 'false');
    hint(targetLabel ? 'Fit the whole nutrition table in the frame, then take the photo.' : GUIDE);
    scanLoop(ticket);
  } catch (e) {
    if (ticket !== epoch) return;
    stopCamera();
    hint(
      e.name === 'NotAllowedError'
        ? 'Camera permission denied. Allow access in your browser or upload a photo.'
        : 'Camera unavailable. Close other camera apps or upload a photo.',
    );
  }
}
$('activate').onclick = startCamera;
$('torch').onclick = async () => {
  const on = $('torch').getAttribute('aria-pressed') !== 'true';
  try {
    await stream.getVideoTracks()[0].applyConstraints({ advanced: [{ torch: on }] });
    $('torch').setAttribute('aria-pressed', on);
  } catch {
    hint('The light is not available on this camera.');
  }
};
$('flip').onclick = () => {
  facing = facing === 'environment' ? 'user' : 'environment';
  startCamera();
};
$('capture').onclick = async () => {
  const t = epoch;
  try {
    const f = await frame(2500);
    if (t === epoch) await readPhoto(f);
  } catch (e) {
    hint(e.message);
  }
};
$('manual').onsubmit = (e) => {
  e.preventDefault();
  const code = cleanDigits($('digits').value).replace(/[ -]/g, '');
  if (!/^\d{8,14}$/.test(code)) {
    hint('Enter the 8 to 14 digits printed under the barcode.');
    return;
  }
  camera.close();
  run(code, { ctx: [] });
};
document.querySelectorAll('[data-sample]').forEach(
  (b) =>
    (b.onclick = async () => {
      const t = epoch;
      try {
        const r = await fetch('/static/samples/' + b.dataset.sample + '.png');
        if (!r.ok) throw Error('Sample unavailable.');
        const blob = await r.blob();
        if (t === epoch && camera.open)
          readPhoto(new File([blob], 'sample.png', { type: 'image/png' }));
      } catch (e) {
        hint(e.message);
      }
    }),
);
$('photo').onchange = () => {
  const f = $('photo').files[0];
  $('photo').value = '';
  if (f) readPhoto(f);
};
function scanHTML(d) {
  const low = Object.entries(d.confidence || {})
    .filter(([, c]) => c < 0.5)
    .map(([k]) => MACRO[k][0].toLowerCase());
  const known = Object.keys(MACRO).filter((k) => d.fields[k] != null);
  return `<h2>${known.length ? 'Nutrition label' : 'No nutrition values found'}</h2>${
    known.length
      ? `<p>Per ${esc(d.fields.basis)}${d.portion ? ', converted from a ' + esc(d.portion) + ' serving' : ''}</p><table><tbody>${known
          .map((k) => {
            const level = d.levels?.[k];
            return `<tr class="${MACRO[k][2] ? 'sub' : ''}"><th scope="row">${MACRO[k][0]}${level ? `<span class="level ${level}">${level}</span>` : ''}</th><td>${amount(d.fields[k], MACRO[k][1])}</td></tr>`;
          })
          .join('')}</tbody></table>`
      : ''
  }<p class="note">${esc([...(d.checks || []), low.length ? 'Uncertain: ' + low.join(', ') + '.' : '', ...d.warnings].filter(Boolean).join(' '))}</p>${
    d.text
      ? `<details><summary>Text read from the photo</summary><pre dir="auto">${esc(d.text)}</pre></details>`
      : ''
  }`;
}

// Reading screen. The photo stays in place while a beam passes over it, then the
// regions that produced the answer light up before the result opens.
const reading = $('reading'),
  calm = matchMedia('(prefers-reduced-motion: reduce)');
const wait = (ms) => new Promise((done) => setTimeout(done, ms));
let readTicket = 0,
  readURL;
$('readcancel').onclick = () => reading.close();
reading.addEventListener('close', () => {
  readTicket++;
  $('readimg').removeAttribute('src');
  $('marks').replaceChildren();
  if (readURL) URL.revokeObjectURL(readURL);
  readURL = null;
});
// Outline the regions that produced the answer.
function markup(regions) {
  const pct = (v) => (100 * Math.min(1, Math.max(0, v))).toFixed(2) + '%';
  return regions
    .map(
      ({ key, box: [l, t, r, b] }, i) =>
        `<i class="${key === 'barcode' ? 'code' : ''}" style="left:${pct(l)};top:${pct(t)};width:${pct(r - l)};height:${pct(b - t)};animation-delay:${i * 45}ms"></i>`,
    )
    .join('');
}
async function perform(file, work, outcome) {
  if (reading.open) reading.close();
  const ticket = ++readTicket,
    img = $('readimg');
  readURL = URL.createObjectURL(file);
  img.hidden = false;
  reading.className = '';
  $('readtext').textContent = 'Reading your photo';
  img.src = readURL;
  reading.showModal();
  // Browsers that cannot draw HEIC still get the scan, without the picture.
  await img.decode().catch(() => (img.hidden = true));
  if (ticket !== readTicket) return null;
  reading.classList.add('scanning');
  // One full pass always shows, even when the answer is ready first.
  const pass = wait(calm.matches ? 0 : 1150);
  const settled = await work.then(
    (value) => ({ value }),
    (error) => ({ error }),
  );
  await pass;
  if (ticket !== readTicket) return null;
  reading.classList.remove('scanning');
  if (settled.error) {
    reading.close();
    throw settled.error;
  }
  const { value } = settled;
  $('marks').innerHTML = markup(value.regions);
  reading.classList.add('done');
  $('readtext').textContent = outcome(value);
  await wait(calm.matches ? 350 : value.regions.length ? 750 : 450);
  return ticket === readTicket ? value : null;
}
function outcome(d) {
  const name = d.product?.results[0]?.name;
  if (name) return name;
  if (d.barcode) return 'Barcode ' + d.barcode;
  const n = Object.keys(d.fields).length - 1;
  if (n > 0) return `${n} nutrition value${n === 1 ? '' : 's'} read`;
  if (d.matches?.length) return 'Reading the name on the pack';
  return 'Nothing readable found';
}
// Move the photo into the product page where the browser supports it.
function reveal(update) {
  const swap = () => {
    reading.close();
    update();
  };
  if (!document.startViewTransition || calm.matches) return swap();
  $('readimg').style.viewTransitionName = 'pack';
  const move = document.startViewTransition(() => {
    swap();
    $('readimg').style.viewTransitionName = '';
    const target = $('stage') || $('shot') || $('scan');
    if (target && !target.hidden) target.style.viewTransitionName = 'pack';
  });
  move.finished.finally(() => {
    for (const id of ['stage', 'shot', 'scan']) if ($(id)) $(id).style.viewTransitionName = '';
  });
}
let shotURL;
function showShot(file) {
  if (shotURL) URL.revokeObjectURL(shotURL);
  const img = $('shot').firstElementChild;
  img.onerror = () => $('shot').remove();
  img.src = shotURL = URL.createObjectURL(file);
}
async function readPhoto(file) {
  const attach = targetLabel;
  stopCamera();
  camera.close();
  if (attach) {
    busy = true;
    $('save').disabled = $('attach').disabled = true;
    try {
      const d = await perform(file, sendImage('scan?mode=label', file), outcome);
      if (!d) return;
      reading.close();
      if (d.barcode && field('barcode').value && key(d.barcode) !== key(field('barcode').value))
        throw Error('The photo shows another barcode. Check the package and try again.');
      if (d.multiple) throw Error('Crop to a single product.');
      releasePreview();
      d.preview = previewUrl = URL.createObjectURL(file);
      applyScan(d);
      packs.panel = file;
      showPacks();
    } catch (e) {
      show('evidence', esc(e.message));
    } finally {
      busy = false;
      $('save').disabled = $('attach').disabled = false;
    }
    return;
  }
  const ticket = ++sequence;
  setLab(false);
  try {
    const d = await perform(file, sendImage('scan?home=' + (store('lens.country') || ''), file), outcome);
    if (!d || ticket !== sequence) return;
    if (d.multiple) {
      reading.close();
      throw Error(d.warnings[0]);
    }
    reveal(() => {
      context = [];
      last = '';
      statusText('');
      show('scan', '');
      show('results', '');
      if (d.product) {
        scanData = { ...d, file };
        last = d.barcode;
        return render([d.product], { q: d.barcode });
      }
      if (d.matches?.length) {
        const page = { method: 'photo', results: d.matches, context: [], ms: '' };
        page.answer = `No barcode in this photo. The pack reads “${d.headline}”. Pick your product, or scan its barcode for an exact match.`;
        render([page], { q: d.headline });
        scanData = { ...d, file };
        return;
      }
      scanData = { ...d, file };
      $('q').value = '';
      $('start').hidden = true;
      document.body.classList.add('compact');
      show(
        'scan',
        `<div class="row head"><button data-home>${icon('back')}Home</button></div><div class="read"><figure class="plate" id="shot"><img alt="Your photo"><div>${markup(d.regions)}</div></figure><div>${scanHTML(d)}<div class="actions">${Object.keys(d.fields).length ? '<button class="primary" data-contribute="">Add this product</button><button data-fromscan>Save it only for me</button>' : ''}<button data-rescan>${icon('camera')}Take another photo</button></div></div></div>`,
      );
      showShot(file);
      window.scrollTo(0, 0);
    });
  } catch (e) {
    if (ticket === sequence) statusText(e.message);
  }
}

// Photos of the user's own package, uploaded after the record is saved.
const PACKS = { front: 'Front of pack', back: 'Ingredients side', panel: 'Nutrition side' };
let packs = {},
  packURLs = [];
function showPacks() {
  packURLs.forEach((u) => URL.revokeObjectURL(u));
  packURLs = [];
  $('packs').innerHTML = Object.entries(PACKS)
    .map(([k, title]) => {
      let src = '';
      if (packs[k]) packURLs.push((src = URL.createObjectURL(packs[k])));
      else if (original?.photos?.[k]) src = photoURL(original, k);
      return `<label class="pack">${src ? `<img src="${src}" alt="">` : icon('camera')}<span>${title}</span><input type="file" accept="image/*,.heic,.heif" data-pack="${k}"></label>`;
    })
    .join('');
}
$('packs').onchange = (e) => {
  const file = e.target.files[0];
  if (!file) return;
  packs[e.target.dataset.pack] = file;
  dirty = true;
  showPacks();
};
async function uploadPacks(code) {
  for (const [kind, file] of Object.entries(packs))
    await sendImage(`products/${encodeURIComponent(code)}/photo?kind=${kind}`, file);
  packs = {};
}
function cleanDigits(code) {
  return code.replace(/[٠-٩]/g, (c) => String(c.charCodeAt(0) - 1632));
}
const key = (code) => cleanDigits(code).replace(/[ -]/g, '').padStart(14, '0');
let saved = [];
async function fetchLibrary() {
  const data = await request('products');
  saved = data.items;
  $('categories').innerHTML = data.categories
    .map((x) => '<option value="' + esc(x) + '">')
    .join('');
  saved.forEach((x) => products.set(x.id, x));
}
$('libraryBtn').onclick = async () => {
  $('library').showModal();
  show('mine', 'Loading…');
  try {
    await fetchLibrary();
    $('export').disabled = !saved.length;
    show(
      'mine',
      saved
        .map(
          (p) =>
            '<div class="saved"><button data-id="' +
            esc(p.id) +
            '">' +
            esc(p.name) +
            '<small>' +
            esc(p.brand) +
            ' · ' +
            esc(p.barcode) +
            '</small></button><button data-edit="' +
            esc(p.id) +
            '">Edit</button></div>',
        )
        .join('') || '<p>Scan a new barcode or add your first label by hand.</p>',
    );
  } catch (e) {
    show('mine', esc(e.message));
  }
};
$('export').onclick = () => {
  const link = document.createElement('a');
  link.href = URL.createObjectURL(
    new Blob([JSON.stringify(saved, null, 2)], { type: 'application/json' }),
  );
  link.download = 'pantry-lens-products.json';
  link.click();
  setTimeout(() => URL.revokeObjectURL(link.href), 5000);
};
let previewUrl;
function releasePreview() {
  if (previewUrl) URL.revokeObjectURL(previewUrl);
  previewUrl = null;
  $('preview').replaceChildren();
}
editor.addEventListener('close', releasePreview);
function applyScan(d) {
  if (d.barcode && !field('barcode').value) {
    field('barcode').value = d.barcode;
    field('barcode').readOnly = true;
  }
  if (d.preview) {
    const box = document.createElement('details'),
      summary = document.createElement('summary'),
      img = new Image();
    summary.textContent = 'Inspect original photo';
    img.alt = 'Uploaded nutrition panel';
    img.src = d.preview;
    img.onerror = () => box.remove();
    box.append(summary, img);
    $('preview').replaceChildren(box);
  }
  const conflict =
    d.fields.basis && field('basis').value && field('basis').value !== d.fields.basis;
  show(
    'evidence',
    scanHTML(d) +
      '<p>' +
      (conflict
        ? 'Different measurement basis. No values copied.'
        : 'Check the suggested values. Existing entries stay unchanged.') +
      '</p>',
  );
  if (!conflict) {
    for (const k of ['basis', ...Object.keys(macro)])
      if (d.fields[k] != null && !field(k).value) field(k).value = d.fields[k];
  }
  if (originType !== 'online') originType = 'label';
  dirty = true;
  field('reviewed').checked = false;
}
// Set while the editor holds an entry for everyone instead of a private product.
let shared = null;
function openEditor(row = {}, reading = null, everyone = null) {
  $('library').close();
  form.reset();
  shared = everyone;
  original = row.local || shared?.revision ? row : null;
  packs = shared?.photos || {};
  originType = row.local ? row.origin : row.barcode && row.name ? 'online' : 'manual';
  dirty = false;
  $('more').open = false;
  form.querySelectorAll('.doubt').forEach((f) => f.classList.remove('doubt'));
  $('entryError').textContent = '';
  show('evidence', '');
  for (const k of [
    'barcode',
    'name',
    'brand',
    'category',
    'quantity',
    'basis',
    'aliases',
    'ingredients',
    'allergens',
    'serving',
    ...Object.keys(macro),
  ])
    field(k).value = Array.isArray(row[k]) ? row[k].join(', ') : (row[k] ?? '');
  field('barcode').readOnly = !!(original || row.barcode);
  $('sharedFields').hidden = !shared;
  field('country').required = !!shared;
  field('country').value = shared?.country || '';
  field('country').disabled = !!shared?.revision;
  $('ednote').textContent = shared
    ? 'Compare each value with the package. Everyone will see what you save.'
    : 'Use one package. Check its barcode and nutrition column before saving.';
  $('remove').hidden = !original;
  $('edtitle').textContent = original ? 'Edit product' : shared ? 'Check the details' : row.name ? 'Correct this record' : 'Add a product';
  $('save').textContent = original ? 'Save changes' : shared ? 'Add for everyone' : 'Save product';
  if (shared?.reading) {
    const seen = shared.reading,
      sure = Object.keys(macro).filter((k) => seen.confidence[k] >= 0.9);
    for (const [k, v] of Object.entries(seen.fields)) if (v != null) field(k).value = v;
    const doubt = Object.keys(macro).filter((k) => seen.fields[k] != null && !sure.includes(k));
    for (const k of [...doubt, ...seen.doubt]) field(k).classList.add('doubt');
    show(
      'evidence',
      `<b>${seen.missing.length ? 'Not found: ' + esc(seen.missing.join(', ')) + '.' : 'All parts were read.'}</b><p>${
        doubt.length
          ? 'Check these first: ' + esc(doubt.map((k) => MACRO[k][0].toLowerCase()).join(', ')) + '.'
          : Object.keys(seen.fields).length ? 'Two readers agree on every nutrition value.' : ''
      } ${
        seen.doubt.length
          ? '<b>Compare the ingredients word by word.</b> The two readers disagree, and allergens depend on them.'
          : ''
      } ${esc(seen.warnings.join(' '))}</p>`,
    );
    $('more').open = true;
    dirty = true;
  }
  if (reading) {
    applyScan({ ...reading, preview: (previewUrl = URL.createObjectURL(reading.file)) });
    if (Object.keys(reading.fields).length) packs.panel = reading.file;
  }
  showPacks();
  editor.showModal();
  editor.scrollTop = 0;
  fetchLibrary().catch((e) => ($('entryError').textContent = e.message));
}
function mayClose() {
  return !busy && (!dirty || confirm('Discard your unsaved changes?'));
}
editor.oncancel = (e) => {
  if (!mayClose()) e.preventDefault();
};
form.oninput = (e) => {
  dirty = true;
  e.target.classList.remove('doubt');
  if (e.target !== field('reviewed')) field('reviewed').checked = false;
};
document.addEventListener('click', (e) => {
  const b = e.target.closest('button');
  if (!b) return;
  const data = b.dataset;
  if ('close' in data) {
    const d = b.closest('dialog');
    if (d !== editor || mayClose()) d.close();
  }
  if ('id' in data) $('library').close();
  if ('edit' in data || 'import' in data) openEditor(products.get(data.edit || data.import));
  if ('add' in data)
    openEditor({ barcode: data.add }, data.add && scanData?.barcode === data.add ? scanData : null);
  if ('fromscan' in data) openEditor({}, scanData);
  if ('rescan' in data) openScan();
  if (b.id === 'clearHistory') setHistory([]);
});
async function commit(remove = false) {
  if (busy) return;
  if (
    remove &&
    (!original ||
      !confirm(
        shared
          ? 'Delete this entry and its photos for everyone? This cannot be undone.'
          : 'Delete this local product and remove it from search?',
      ))
  )
    return;
  const data = Object.fromEntries(new FormData(form));
  data.reviewed = field('reviewed').checked;
  data.barcode = cleanDigits(data.barcode).replace(/[ -]/g, '');
  data.origin = originType;
  for (const k of Object.keys(macro)) data[k] = data[k] === '' ? null : Number(data[k]);
  for (const k of ['aliases', 'allergens'])
    data[k] = data[k]
      .split(/[,،]/)
      .map((t) => t.trim())
      .filter(Boolean);
  if (shared) return commitShared(data, remove);
  delete data.country;
  delete data.serving;
  const path = original
    ? 'products/' + original.id + '?revision=' + encodeURIComponent(original.revision)
    : 'products';
  busy = true;
  $('entryError').textContent = '';
  form.inert = true;
  try {
    const { item } = await request(path, {
      method: remove ? 'DELETE' : original ? 'PUT' : 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: remove ? undefined : JSON.stringify(data),
    });
    if (!remove) {
      dirty = false;
      await uploadPacks(item.barcode).catch((e) => toast('Saved, but a photo failed: ' + e.message));
    }
    editor.close();
    dirty = false;
    scanData = null;
    refreshCount();
    pins.delete(data.barcode);
    showPins();
    setHistory(historyRows().filter((p) => p.id !== data.barcode));
    products.delete(data.barcode);
    if (remove) {
      goHome();
      toast('Product removed');
    } else {
      await run('id:' + item.id, { ctx: [] });
      toast('Saved ' + item.name);
    }
  } catch (e) {
    $('entryError').textContent = e.message;
    $('entryError').scrollIntoView({ block: 'nearest' });
  } finally {
    busy = false;
    form.inert = false;
  }
}
async function commitShared(data, remove) {
  data.country = shared.country || data.country;
  if (!shared.revision) data.country = field('country').value;
  const path = shared.revision
    ? `contributions/${original.barcode}/${shared.country}?revision=${encodeURIComponent(shared.revision)}`
    : 'contributions';
  const body = new FormData();
  body.append('entry', JSON.stringify(data));
  for (const [kind, file] of Object.entries(packs)) body.append(kind, file);
  busy = true;
  $('entryError').textContent = '';
  form.inert = true;
  try {
    const reply = await request(path, {
      method: remove ? 'DELETE' : shared.revision ? 'PUT' : 'POST',
      body: remove ? undefined : body,
    });
    dirty = false;
    packs = {};
    editor.close();
    if (shared.back) return location.assign(remove ? '/admin' : shared.back);
    refreshCount();
    if (remove) {
      goHome();
      toast('Entry deleted');
    } else if (reply.visible) {
      await run('id:' + reply.item.id, { ctx: [] });
      toast('Added ' + reply.item.name + ' for everyone');
    } else {
      goHome();
      toast('Thank you. The owner checks it before others see it.');
    }
  } catch (e) {
    $('entryError').textContent = e.message;
    $('entryError').scrollIntoView({ block: 'nearest' });
  } finally {
    busy = false;
    form.inert = false;
  }
}
form.onsubmit = (e) => {
  e.preventDefault();
  commit();
};
$('remove').onclick = () => commit(true);

if (location.hash && !location.hash.startsWith('#edit=')) followRoute();
