'use strict';
// Connecting a phone, and managing phones on the Mac.
const locked = (reason = '') => {
  document.body.classList.add('locked');
  $('connect').hidden = !joining;
  $('joinText').textContent = joining
    ? 'Your photos and searches go to the Mac over an encrypted connection. The products you save are kept there, separate from other people’s, but the owner of the Mac can open its files.'
    : 'On the Mac, open Pantry Lens, choose Phones and scan the code with this phone’s camera.';
  $('joinError').textContent = reason;
  document.querySelectorAll('dialog[open]').forEach((d) => d.close());
};
session.then((s) => {
  if (!s) return;
  if (s.remote) {
    $('standbyNote').textContent = 'Photos are sent to the connected Mac and read there.';
    $('libraryNote').textContent = s.owner
      ? 'Shared with the Mac you are connected to.'
      : `Saved for ${s.name} on the connected Mac.`;
    $('leave').hidden = false;
    if (joining || !s.name) locked();
  } else $('phonesBtn').hidden = false;
});
$('connect').onclick = async () => {
  $('connect').disabled = true;
  try {
    await request('session', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ token: joining }),
    });
    location.replace('/');
  } catch (e) {
    joining = '';
    locked(e.message);
  }
  $('connect').disabled = false;
};
$('leave').onclick = async () => {
  if (!confirm('Disconnect this phone? Your saved products stay on the Mac.')) return;
  try {
    await request('session', { method: 'DELETE' });
    // The next person on this phone should not see this history.
    ['lens.history', 'lens.avoid', 'lens.country'].forEach((k) => localStorage.removeItem(k));
    location.replace('/');
  } catch (e) {
    toast(e.message);
  }
};

let countdown;
const ago = (seconds) => {
  const days = Math.floor((Date.now() / 1000 - seconds) / 86400);
  return days < 1 ? 'used today' : days === 1 ? 'used yesterday' : `used ${days} days ago`;
};
async function showPeople() {
  const { on, people } = await request('people');
  $('phonesOff').hidden = on;
  $('phonesOn').hidden = !on;
  $('people').innerHTML = people
    .map(
      (p) => `<li><div class="row"><b>${esc(p.name)}</b><span>${
        on
          ? `<button data-invite="${esc(p.id)}" data-name="${esc(p.name)}" aria-label="Connect a phone for ${esc(p.name)}">${icon('plus')}Connect</button>`
          : ''
      }${p.owner ? '' : `<button class="danger" data-person="${esc(p.id)}" data-name="${esc(p.name)}" aria-label="Delete ${esc(p.name)}">Delete</button>`}</span></div>${
        p.owner ? '<small>Your own phone shares the products on this Mac.</small>' : ''
      }${p.phones
        .map(
          (d) =>
            `<div class="row phone"><span>${esc(d.device)}, ${ago(d.seen)}</span><button data-phone="${esc(d.id)}">Disconnect</button></div>`,
        )
        .join('')}</li>`,
    )
    .join('');
}
function hideCode() {
  clearInterval(countdown);
  show('code', '');
}
async function showCode(id, name) {
  const d = await request(`people/${encodeURIComponent(id)}/invite`, { method: 'POST' });
  const known = document.querySelectorAll('[data-phone]').length;
  show(
    'code',
    `<img src="${esc(d.qr)}" alt="Connection code" /><div><b>${
      name === 'You' ? 'Scan with your phone' : 'Scan with ' + esc(name) + '’s phone'
    }</b><p>Point the phone’s camera at the code and open the link. It works once.</p><p id="left"></p><details><summary>The link does not open</summary><p>Check that the phone is on the same Wi-Fi. Some Android phones cannot find a Mac by name. Try this address instead:</p><input readonly aria-label="Address for this phone" value="${esc(d.fallback)}" /></details></div>`,
  );
  $('code').scrollIntoView({ block: 'nearest' });
  clearInterval(countdown);
  let tick = 0;
  countdown = setInterval(async () => {
    const left = Math.ceil(d.expires - Date.now() / 1000);
    if (left <= 0 || !$('phones').open) {
      hideCode();
      return;
    }
    $('left').textContent = `Expires in ${Math.ceil(left / 60)} min.`;
    if (++tick % 3) return;
    await showPeople().catch(() => {});
    if (document.querySelectorAll('[data-phone]').length > known && !$('code').hidden) {
      hideCode();
      toast('Phone connected.');
    }
  }, 1000);
}
$('phonesBtn').onclick = async () => {
  hideCode();
  $('phonesError').textContent = '';
  $('phones').showModal();
  await showPeople().catch((e) => ($('phonesError').textContent = e.message));
};
$('phones').addEventListener('close', hideCode);
$('phones').addEventListener('click', async (event) => {
  const b = event.target.closest('button');
  if (!b) return;
  $('phonesError').textContent = '';
  try {
    if (b.dataset.invite) return await showCode(b.dataset.invite, b.dataset.name);
    if (b.dataset.phone) await request('phones/' + b.dataset.phone, { method: 'DELETE' });
    else if (b.dataset.person) {
      if (!confirm(`Delete ${b.dataset.name} and the products and photos they saved for themselves? Products they added for everyone stay. This cannot be undone.`))
        return;
      hideCode();
      await request('people/' + b.dataset.person, { method: 'DELETE' });
    } else return;
    await showPeople();
  } catch (e) {
    $('phonesError').textContent = e.message;
  }
});
$('addPerson').onsubmit = async (event) => {
  event.preventDefault();
  const input = event.target.elements.person;
  $('phonesError').textContent = '';
  try {
    const { id } = await request('people', {
      method: 'POST',
      headers: { 'Content-Type': 'application/json' },
      body: JSON.stringify({ name: input.value }),
    });
    const name = input.value.trim();
    input.value = '';
    await showPeople();
    await showCode(id, name);
  } catch (e) {
    $('phonesError').textContent = e.message;
  }
};
