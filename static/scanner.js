'use strict';
const camera = $('scanner'),
  editor = $('editor'),
  video = $('feed'),
  form = $('entry'),
  field = (k) => form.elements.namedItem(k);
const macro = {
  kcal: 'Energy (kcal)',
  sugar: 'Total sugars (g)',
  protein: 'Protein (g)',
  fat: 'Fat (g)',
};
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
  kind = 'barcode',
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
    return JSON.parse(sessionStorage.getItem('lens.history') || '[]');
  } catch {
    return [];
  }
}
function setHistory(list) {
  try {
    sessionStorage.setItem('lens.history', JSON.stringify(list));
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
    [{ id: p.id, name: p.name }, ...historyRows().filter((x) => x.id !== p.id)].slice(0, 5),
  );
}
setHistory(historyRows());
function stopCamera() {
  epoch++;
  stream?.getTracks().forEach((t) => t.stop());
  stream = null;
  video.srcObject = null;
  camera.classList.remove('running');
  $('activate').hidden = false;
  $('activate').disabled = false;
  $('capture').hidden = $('flip').hidden = true;
}
function hint(message) {
  $('hint').textContent = message;
}
function changeMode(m) {
  kind = m;
  camera.classList.toggle('labelMode', m === 'label');
  $('barcodeMode').setAttribute('aria-pressed', m === 'barcode');
  $('labelMode').setAttribute('aria-pressed', m === 'label');
  hint(
    m === 'barcode'
      ? 'Center one barcode and hold still for two matching reads.'
      : 'Fit one full nutrition column in the frame, then capture.',
  );
}
function openScan(label = false) {
  targetLabel = label;
  stopCamera();
  changeMode(label ? 'label' : 'barcode');
  $('barcodeMode').disabled = label;
  $('digits').value = '';
  $('samples').hidden = label;
  camera.querySelector('.manual').hidden = label;
  $('scantitle').textContent = label ? 'Read nutrition label' : 'Scan a product';
  camera.showModal();
}
$('cameraBtn').onclick = $('poster').onclick = () => openScan();
$('uploadBtn').onclick = () => {
  targetLabel = false;
  kind = 'barcode';
  $('photo').click();
};
$('choose').onclick = () => {
  stopCamera();
  $('photo').click();
};
$('attach').onclick = () => openScan(true);
$('barcodeMode').onclick = () => changeMode('barcode');
$('labelMode').onclick = () => changeMode('label');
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
async function scanLoop(ticket) {
  let prev = null,
    tries = 0;
  while (epoch === ticket && camera.open && stream) {
    if (kind === 'barcode' && video.readyState >= 2) {
      try {
        const r = await sendImage('decode', await frame(1440));
        if (ticket !== epoch || !camera.open) return;
        if (kind === 'barcode') {
          if (r.barcode && r.barcode === prev) {
            stopCamera();
            camera.close();
            return identify(r.barcode);
          }
          prev = r.barcode;
          tries++;
          hint(
            r.multiple
              ? 'Several barcodes in view. Move closer to one.'
              : prev
                ? 'Code detected. Hold steady…'
                : tries > 12
                  ? 'No clear code yet. Try more light or enter the digits below.'
                  : 'Center one barcode and hold still.',
          );
        }
      } catch (e) {
        if (ticket === epoch) {
          stopCamera();
          hint(e.message);
        }
        return;
      }
    } else prev = null;
    await new Promise((done) => setTimeout(done, 230));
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
    $('activate').hidden = true;
    $('capture').hidden = $('flip').hidden = false;
    changeMode(kind);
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
$('checkCode').onclick = () => {
  const code = $('digits').value.trim();
  if (!/^[0-9٠-٩ -]+$/.test(code)) {
    hint('Enter the printed barcode digits.');
    return;
  }
  stopCamera();
  camera.close();
  identify(code);
};
$('digits').onkeydown = (e) => {
  if (e.key === 'Enter') $('checkCode').click();
};
function identify(code) {
  scanData = null;
  setLab(false);
  toast('Barcode read · ' + code);
  return run(code, { ctx: [] });
}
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
  return (
    '<b>Unverified label reading</b><p>' +
    esc(d.warnings.join(' ')) +
    '</p>' +
    (d.fields.basis ? esc(d.fields.basis) + facts(d.fields) : '') +
    (d.text
      ? '<details><summary>Extracted text</summary><pre>' + esc(d.text) + '</pre></details>'
      : '')
  );
}
async function readPhoto(file) {
  const attach = targetLabel,
    mode = kind;
  stopCamera();
  camera.close();
  if (attach) {
    busy = true;
    $('save').disabled = $('attach').disabled = true;
    show('evidence', 'Reading the label…');
    try {
      const d = await sendImage('scan', file);
      if (d.barcode && field('barcode').value && key(d.barcode) !== key(field('barcode').value))
        throw Error('The photo shows another barcode. Check the package and try again.');
      if (d.warnings.some((w) => w.includes('Multiple barcodes')))
        throw Error('Crop to a single product.');
      releasePreview();
      d.preview = previewUrl = URL.createObjectURL(file);
      applyScan(d);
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
  context = [];
  scanData = null;
  last = '';
  previous = null;
  show('results', '');
  show('scan', '');
  $('q').value = '';
  $('start').hidden = true;
  document.body.classList.add('compact');
  statusText('Reading the package…');
  try {
    let quick = await sendImage('decode', file);
    if (ticket !== sequence) return;
    if (quick.multiple) throw Error('Several barcodes found. Crop to one product and try again.');
    if (quick.barcode && mode !== 'label') {
      statusText('');
      return identify(quick.barcode);
    }
    const d = await sendImage('scan', file);
    if (ticket !== sequence) return;
    scanData = { ...d, file };
    statusText('');
    show(
      'scan',
      scanHTML(d) +
        (!d.barcode
          ? '<div class="actions"><button class="primary" data-fromscan>Review and add product</button><button data-reset>Cancel</button></div>'
          : ''),
    );
    if (d.barcode) await run(d.barcode, { ctx: [], keepScan: true });
    else $('scan').scrollIntoView({ block: 'nearest' });
  } catch (e) {
    if (ticket === sequence) {
      statusText(e.message);
      $('start').hidden = false;
      document.body.classList.remove('compact');
    }
  }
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
function openEditor(row = {}, reading = null) {
  $('library').close();
  form.reset();
  original = row.local ? row : null;
  originType = row.live ? 'online' : row.origin || 'manual';
  dirty = false;
  $('more').open = false;
  $('entryError').textContent = '';
  show('evidence', '');
  for (const k of [
    'barcode',
    'name',
    'brand',
    'category',
    'basis',
    'aliases',
    'ingredients',
    'allergens',
    ...Object.keys(macro),
  ])
    field(k).value = Array.isArray(row[k]) ? row[k].join(', ') : (row[k] ?? '');
  field('barcode').readOnly = !!(original || row.live || row.barcode);
  $('remove').hidden = !original;
  $('edtitle').textContent = original ? 'Edit product' : 'Add a product';
  $('save').textContent = original ? 'Save changes' : 'Save product';
  if (reading) applyScan({ ...reading, preview: (previewUrl = URL.createObjectURL(reading.file)) });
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
  if (b.id === 'clearHistory') setHistory([]);
});
async function commit(remove = false) {
  if (busy) return;
  if (remove && (!original || !confirm('Delete this local product and remove it from search?')))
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
    editor.close();
    dirty = false;
    scanData = null;
    refreshCount();
    pins.delete(data.barcode);
    showPins();
    setHistory(historyRows().filter((p) => p.id !== data.barcode));
    products.delete(data.barcode);
    if (remove) {
      sequence++;
      context = [];
      last = '';
      previous = null;
      setLab(false);
      show('results', '');
      show('scan', '');
      $('start').hidden = false;
      document.body.classList.remove('compact');
      $('q').value = '';
      $('q').placeholder = 'Name or barcode';
      toast('Product removed');
    } else {
      last = '';
      previous = null;
      await run('id:' + item.id, { ctx: [] });
      toast('Saved and indexed · ' + item.name);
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
