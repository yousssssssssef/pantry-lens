(() => {
  'use strict';
  // Keep app history and preferences in this stage tab, away from normal Nutri.
  const memory = new Map();
  Object.defineProperty(window, 'localStorage', { configurable: true, value: {
    getItem: key => memory.get(key) ?? null,
    setItem: (key, value) => memory.set(key, String(value)),
    removeItem: key => memory.delete(key),
  }});
  const style = document.createElement('style');
  style.textContent = `
    html:not(.on-air), html:not(.on-air) body { background: #0a3023; overflow:hidden }
    html:not(.on-air) body > :not(#show-frame) { visibility:hidden }
    #show-frame { position:fixed; inset:0; width:100%; height:100%; z-index:9999;
      border:none; background:#0a3023; display:block }
    #show-frame[inert] { opacity:0; pointer-events:none; z-index:-1 }
    html.on-air { scroll-padding-top:52px }
    @media(min-width:761px) and (max-height:900px) {
      .on-air .compact nav { height:54px }
      .on-air .compact main { padding-top:10px }
      .on-air .compact .head { margin:5px 0 }
      .on-air .compact .answer:not(.unknown) { margin-bottom:12px; padding:10px 16px }
      .on-air .sheet .by, .on-air .sheet .score { margin:6px 0 }
      .on-air .sheet .portion { padding:6px 16px; margin:6px 0 }
      .on-air .sheet tbody :is(th,td) { padding-block:5px }
      .on-air .gallery .stage { height:42vh }
    }
    .on-air body { padding-top:46px }
    #show-strip { display:flex; position:fixed; inset:0 0 auto; z-index:50; align-items:center;
      justify-content:space-between; height:46px; background:#093629; color:#fffdf1;
      padding:0 max(2.5vw, 10px); gap:5px; font-size:14px }
    #show-strip:focus { outline:none }
    #show-strip button,#show-sample-12 { min-height:32px; padding:5px 13px;
      font-size:14px; font-weight:650; border-radius:9px; line-height:1.25 }
    #show-strip button { color:#fffdf1; background:#ffffff13 }
    #show-strip button:hover { background:#ffffff28 }
    #show-strip #show-back { background:#fada81; color:#093629 }
    #show-strip #show-back:hover { background:#ffecb6 }
    #show-live { display:flex; align-items:center; gap:8px; margin-right:auto;
      font-weight:600; color:#e2eedc; padding-left:6px }
    #show-live::before { content:''; width:7px; height:7px; border-radius:50%; background:#b3e797 }
    #show-sample-12 { justify-self:start; background:#ffe6a0; color:#183e2d }
    #show-sample-12:hover { background:#ffdb73 }
    @media(max-width:640px) { #show-live { display:none } #show-strip button { font-size:12px; padding:4px 8px } }
  `;
  document.head.append(style);
  window.addEventListener('DOMContentLoaded', () => {
    const id = name => document.getElementById(name);
    const frame = document.createElement('iframe');
    frame.id = 'show-frame';
    frame.title = 'Nutri presentation';
    frame.src = '/Nutri.html';
    frame.setAttribute('allow', 'fullscreen');
    frame.addEventListener('load', () => {
      if (!frame.inert) frame.contentWindow.focus();
    });
    const strip = document.createElement('div');
    strip.id = 'show-strip';
    strip.hidden = true;
    strip.tabIndex = -1;
    strip.innerHTML = `
      <button id="show-back" type="button" title="Return to show (R outside an input)">← Return to show</button>
      <span id="show-live">Live demo</span>
      <button id="show-action" type="button"></button>`;
    document.body.append(strip, frame);
    const usePhoto = document.createElement('button');
    usePhoto.id = 'show-sample-12';
    usePhoto.type = 'button';
    usePhoto.textContent = 'Use sample 12 · Egypt';
    id('views').before(usePhoto);
    const code = '9799999999914';
    // Never attach fictional data to an audience member's barcode.
    function sampleVisibility() {
      usePhoto.hidden = id('addCode').value !== code || !id('addCode').readOnly;
    }
    new MutationObserver(sampleVisibility).observe(id('contribute'), { attributes: true, attributeFilter:['open'] });
    sampleVisibility();

    const action = id('show-action');
    const labels = {
      snack:'Scan 01 · TODO brownie', lab:'Run “faragello magno”',
      add:'Scan 11 · Test code', rescan:'Rescan 11 · Test code',
    };
    let mode, token = 0;
    function clean() {
      closeSuggestions();
      id('clear').click();
      if (!id('filters').hidden) id('filtersBtn').click();
      goHome();
    }
    function runLab() {
      clean();
      id('labBtn').click();
      id('q').value = 'faragello magno';
      id('search').requestSubmit();
    }
    function live(next) {
      if (!Object.hasOwn(labels, next) || frame.inert) return;
      mode = next;
      frame.inert = true;
      action.textContent = labels[mode];
      strip.hidden = false;
      document.documentElement.classList.add('on-air');
      if (mode === 'lab') runLab();
      else if (mode !== 'add' || !document.querySelector('[data-contribute="9799999999914"]')?.getClientRects().length) clean();
      strip.focus({ preventScroll:true });
    }
    function back() {
      if (!frame.inert || document.querySelector('dialog[open]')) return;
      ++token;
      mode = null;
      strip.hidden = true;
      document.documentElement.classList.remove('on-air');
      frame.inert = false;
      frame.focus({ preventScroll:true });
      frame.contentWindow.focus();
      frame.contentWindow.postMessage({nutri:'back'}, location.origin);
    }
    async function fullscreen() {
      try {
        const root = document.documentElement;
        if (document.fullscreenElement || document.webkitFullscreenElement) {
          await (document.exitFullscreen || document.webkitExitFullscreen).call(document);
        } else await (root.requestFullscreen || root.webkitRequestFullscreen).call(root);
      } catch {
        frame.contentWindow.postMessage({nutri:'fullscreen-unavailable'}, location.origin);
      }
    }
    window.addEventListener('message', event => {
      if (event.origin !== location.origin || event.source !== frame.contentWindow || frame.inert) return;
      if (event.data?.nutri === 'demo') live(event.data.mode);
      else if (event.data?.nutri === 'fullscreen') fullscreen();
    });
    id('show-back').onclick = back;
    document.addEventListener('keydown', event => {
      if (!frame.inert || event.defaultPrevented || event.repeat || event.ctrlKey ||
          event.altKey || event.metaKey || event.isComposing || event.key.toLowerCase() !== 'r' ||
          event.target.closest('input,select,textarea,[contenteditable],dialog') ||
          document.querySelector('dialog[open]')) return;
      event.preventDefault();
      back();
    });
    document.querySelector('nav .logo').addEventListener('click', event => {
      event.preventDefault();
      clean();
    });
    id('adminLink').target = '_blank';
    id('adminLink').rel = 'noopener';

    async function photo(n) {
      const response = await fetch('/samples/' + n + '.png');
      if (!response.ok) throw new Error('Choose the file in Scan samples.');
      return new File([await response.blob()], 'sample-' + n + '.png', {type:'image/png'});
    }
    function putFile(input, file) {
      const transfer = new DataTransfer();
      transfer.items.add(file);
      input.files = transfer.files;
      input.dispatchEvent(new Event('change', { bubbles:true }));
    }
    action.onclick = async () => {
      if (mode === 'lab') return runLab();
      const turn = ++token;
      action.disabled = true;
      try {
        const file = await photo(mode === 'snack' ? '01' : '11');
        if (turn !== token || document.querySelector('dialog[open]')) return;
        clean();
        targetLabel = false;
        putFile(id('photo'), file);
      } catch {
        statusText('Use Upload photo and choose the file in Scan samples.');
      } finally { action.disabled = false; }
    };
    usePhoto.onclick = async () => {
      if (id('addCode').value !== code || !id('addCode').readOnly) return;
      const ticket = addTicket;
      usePhoto.disabled = true;
      try {
        const file = await photo('12');
        await countryList;
        if (ticket !== addTicket || !id('contribute').open) return;
        id('addCountry').value = 'EG';
        id('addCountry').dispatchEvent(new Event('change', {bubbles:true}));
        for (const kind of ['front', 'panel']) {
          if (ticket !== addTicket || !id('contribute').open) return;
          // Nutri replaces the input after each preview. Wait for the replacement.
          const selector = '[data-view="' + kind + '"]';
          const input = document.querySelector(selector);
          putFile(input, file);
          for (let n=0; n<100 && input.isConnected; ++n) {
            await new Promise(done => setTimeout(done, 30));
          }
          if (input.isConnected) throw new Error('Missing preview');
        }
        if (ticket === addTicket && id('contribute').open) id('readPack').focus();
      } catch {
        id('addNote').textContent = 'Choose Egypt and upload sample 12 in both photo slots.';
      } finally { usePhoto.disabled = false; }
    };
  }, { once:true });
})();
