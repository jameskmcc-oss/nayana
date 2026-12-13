import { createVolunteerPortal } from './volunteer-portal.js';
import { createCallerPortal } from './caller-portal.js';

const byId = (id) => document.getElementById(id);
const accessDialog = byId('access-dialog');
const callDialog = byId('call-dialog');
const callHeading = byId('call-heading');
const callDescription = byId('call-description');
const callOptions = byId('call-options');
const callTarget = byId('call-target');
const callProvider = byId('call-provider');
const callContact = byId('call-contact');
const externalCall = byId('external-call');
const savedSettings = byId('saved-volunteer-settings');
const savedForm = byId('saved-volunteer-form');
const removeSaved = byId('remove-saved-volunteer');
const savedStatus = byId('saved-volunteer-status');
const confirmCall = byId('confirm-call');
const modeButton = byId('switch-mode');
const playAudio = byId('play-audio');
const endCall = byId('end-call');
const muteButton = byId('toggle-mic');
const callMedia = byId('call-media');
const localVideo = byId('local-video');
const remoteVideo = byId('remote-video');
const volunteerToggle = byId('volunteer-toggle');
const incoming = byId('incoming');
const notification = byId('notification');
const installButton = byId('install-app');
const installDialog = byId('install-dialog');
const preview = document.querySelector('meta[name="nayana-mode"]').content === 'preview';
const apiOrigin = document.querySelector('meta[name="nayana-api-origin"]')?.content;
const apiBase = apiOrigin ? `${apiOrigin}/api/` : './api/';
const pages = { home: 'Nayana', register: 'Register', caller: 'Caller registration', volunteer: 'Volunteer availability', read: 'Read text', history: 'Call history', settings: 'Settings', admin: 'Volunteer review' };
const providers = { browser: 'Nayana', phone: 'Mobile SIM', signal: 'Signal', whatsapp: 'WhatsApp' };

let session;
let sessionPromise;
let activeCall = null;
let online = false;
let changingAvailability = false;
let incomingKey;
let callTrigger;
let installPrompt;
let volunteerApproved = false;
let savedVolunteer = readSetting('nayana-saved-volunteer', null);
let registeredRole = readSetting('nayana-registered-role', '');

const callerPortal = createCallerPortal(send, preview, readSetting, saveSetting, () => rememberRegistration('caller'));
const volunteerPortal = createVolunteerPortal(send, preview, (approved, status) => {
  if (status && status !== 'signed_out') rememberRegistration('volunteer');
  volunteerApproved = approved;
  if (!approved) {
    online = false;
    renderVolunteer([]);
  }
});

for (const icon of document.querySelectorAll('svg')) icon.setAttribute('aria-hidden', 'true');

function readSetting(key, fallback) {
  try {
    return JSON.parse(localStorage.getItem(key)) ?? fallback;
  } catch {
    return fallback;
  }
}

function saveSetting(key, value) {
  try {
    localStorage.setItem(key, JSON.stringify(value));
    return true;
  } catch {
    return false;
  }
}

function rememberRegistration(role) {
  if (registeredRole === role) return;
  registeredRole = role;
  saveSetting('nayana-registered-role', role);
}

function normalizeSavedContact(provider, value) {
  if (provider === 'browser' || typeof value !== 'string') return '';
  const contact = value.trim();
  if (provider === 'signal') {
    return /^https:\/\/signal\.me\/#eu\/[A-Za-z0-9_-]+$/.test(contact) ? contact : '';
  }
  const phone = contact.replace(/[ .()-]/g, '');
  return /^\+[1-9][0-9]{6,14}$/.test(phone) ? phone : '';
}

function renderSavedVolunteer() {
  for (const input of savedForm.querySelectorAll('input')) {
    input.value = savedVolunteer?.[input.name] ?? '';
  }
  removeSaved.hidden = !savedVolunteer;
}

function storeVolunteer(volunteer) {
  if (!saveSetting('nayana-saved-volunteer', volunteer)) {
    setText(savedStatus, 'This browser blocked local storage. Your changes could not be saved.');
    return false;
  }
  savedVolunteer = volunteer;
  renderSavedVolunteer();
  return true;
}

savedForm.addEventListener('input', (event) => {
  event.target.setCustomValidity('');
  setText(savedStatus, '');
});
savedForm.addEventListener('submit', (event) => {
  event.preventDefault();
  const name = savedForm.elements.namedItem('name');
  const volunteer = { name: name.value.trim() };
  if (!volunteer.name) {
    name.setCustomValidity('Enter the volunteer’s name.');
    name.reportValidity();
    return;
  }
  for (const provider of ['phone', 'signal', 'whatsapp']) {
    const input = savedForm.elements.namedItem(provider);
    volunteer[provider] = normalizeSavedContact(provider, input.value);
    if (input.value.trim() && !volunteer[provider]) {
      input.setCustomValidity(provider === 'signal' ? 'Enter a Signal username share link.' : 'Enter a phone number with its country code.');
      input.reportValidity();
      return;
    }
  }
  if (!(volunteer.phone || volunteer.signal || volunteer.whatsapp)) {
    setText(savedStatus, 'Enter at least one way to reach the volunteer.');
    savedForm.elements.namedItem('phone').focus();
    return;
  }
  if (storeVolunteer(volunteer)) setText(savedStatus, `${volunteer.name} saved on this device.`);
});
removeSaved.addEventListener('click', () => {
  if (!storeVolunteer(null)) return;
  for (const input of savedForm.querySelectorAll('input')) input.setCustomValidity('');
  setText(savedStatus, 'Saved volunteer removed from this device.');
  savedForm.elements.namedItem('name').focus();
});
renderSavedVolunteer();

function setText(element, value) {
  if (element.textContent !== value) element.textContent = value;
}

function route(focus = false) {
  const hash = location.hash.slice(1);
  if (hash === 'main') return;
  const requested = Object.hasOwn(pages, hash) ? hash : 'home';
  const page = requested === 'home' && !registeredRole ? 'register' : requested;
  for (const link of document.querySelectorAll('[data-page]')) {
    if (link.dataset.page === page) link.setAttribute('aria-current', 'page');
    else link.removeAttribute('aria-current');
  }
  for (const name of Object.keys(pages)) byId(`page-${name}`).hidden = name !== page;
  document.title = page === 'home' ? 'Nayana' : `${pages[page]} — Nayana`;
  if (page === 'history') renderHistory();
  if (page === 'caller') void callerPortal.refresh();
  if (page === 'volunteer') void volunteerPortal.refreshApplication();
  if (page === 'admin') {
    if (apiOrigin) {
      const link = byId('backend-admin');
      link.href = `${apiOrigin}/#admin`;
      link.hidden = false;
      byId('review-status').hidden = true;
    } else {
      void volunteerPortal.refreshAdmin();
    }
  }
  if (focus) {
    const heading = byId(`page-${page}`).querySelector('h1');
    heading.tabIndex = -1;
    heading.focus();
  }
}

window.addEventListener('hashchange', () => route(true));
document.querySelector('.skip-link').addEventListener('click', (event) => {
  event.preventDefault();
  byId('main').focus();
});
for (const control of document.querySelectorAll('[data-access]')) {
  control.addEventListener('click', () => accessDialog.showModal());
}
for (const control of document.querySelectorAll('dialog [data-close]')) {
  control.addEventListener('click', () => control.closest('dialog').close());
}
for (const key of ['large-text', 'high-contrast']) {
  const control = byId(key);
  control.checked = readSetting(`nayana-${key}`, false);
  document.documentElement.classList.toggle(key, control.checked);
  control.addEventListener('change', () => {
    document.documentElement.classList.toggle(key, control.checked);
    saveSetting(`nayana-${key}`, control.checked);
  });
}

if ('serviceWorker' in navigator && window.isSecureContext) {
  void navigator.serviceWorker.register('./sw.js').catch(() => {});
  installButton.hidden = window.matchMedia('(display-mode: standalone)').matches || navigator.standalone === true;
}
window.addEventListener('beforeinstallprompt', (event) => {
  event.preventDefault();
  installPrompt = event;
});
window.addEventListener('appinstalled', () => {
  installButton.hidden = true;
  if (installDialog.open) installDialog.close();
  byId('main').focus();
  setText(notification, 'Nayana is installed.');
});
installButton.addEventListener('click', async () => {
  if (installPrompt) {
    const prompt = installPrompt;
    installPrompt = null;
    try {
      await prompt.prompt();
      return;
    } catch {
      // The browser menu remains available if the native prompt expires.
    }
  }
  installDialog.showModal();
});

function callingUnavailable() {
  if (preview) return 'Automatic volunteer matching is unavailable in this preview.';
  if (!navigator.onLine) return 'You’re offline. Reconnect to request or answer a call.';
  return '';
}

function updateConnectionNote() {
  const message = callingUnavailable();
  volunteerToggle.setAttribute('aria-disabled', String(Boolean(message)));
  if (message) renderAvailability(null);
}

window.addEventListener('online', updateConnectionNote);
window.addEventListener('offline', updateConnectionNote);

function historyItems() {
  return readSetting('nayana-history', []);
}

function renderHistory() {
  const list = byId('history-list');
  list.replaceChildren();
  const items = historyItems();
  if (!items.length) {
    list.append(Object.assign(document.createElement('p'), { textContent: 'No calls yet.' }));
    return;
  }
  for (const item of items) {
    const entry = document.createElement('div');
    entry.className = 'history-entry';
    const label = Object.assign(document.createElement('strong'), { textContent: item.topic });
    const date = new Date(item.date).toLocaleString([], { dateStyle: 'medium', timeStyle: 'short' });
    const mode = item.mode === 'video' ? 'Video' : 'Audio';
    const type = item.provider && Object.hasOwn(providers, item.provider) ? `${providers[item.provider]} opened for ${mode.toLowerCase()}` : mode;
    const detail = Object.assign(document.createElement('p'), { textContent: `${type} · ${date}` });
    entry.append(label, detail);
    list.append(entry);
  }
}

async function send(action, data) {
  const response = await fetch(`${apiBase}${action}`, {
    method: 'POST',
    credentials: 'include',
    headers: { 'Content-Type': 'application/json' },
    body: JSON.stringify(data),
    signal: AbortSignal.timeout(action.includes('/') ? 30000 : 8000),
  });
  const result = await response.json();
  if (!response.ok) throw Object.assign(new Error(result.error), { status: response.status });
  return result;
}

async function api(action, data = {}) {
  if (!session) {
    sessionPromise ??= send('session', {});
    try {
      session = await sessionPromise;
    } finally {
      sessionPromise = null;
    }
  }
  const currentSession = session;
  try {
    return await send(action, { ...data, token: currentSession.token });
  } catch (error) {
    if (error.status === 401 && session === currentSession) {
      session = null;
      online = false;
      renderVolunteer([]);
      if (activeCall?.id) finishCall('The connection to Nayana expired. Start a new call to try again.');
    }
    throw error;
  }
}

function renderAvailability(count) {
  const connected = Number.isInteger(count);
  byId('availability-chip').dataset.online = String(connected && count > 0);
  setText(byId('availability-badge'), !connected ? 'Unavailable' : count > 0 ? 'Available' : 'None online');
  let message = callingUnavailable() || 'Nayana is reconnecting.';
  if (connected) {
    message = count === 0 ? 'No volunteers are free right now. You can still request a call.' :
      count === 1 ? '1 volunteer is ready to take a call.' : `${count} volunteers are ready to take a call.`;
  }
  setText(byId('availability-copy'), message);
}

function renderVolunteer(requests) {
  volunteerToggle.setAttribute('aria-pressed', String(online));
  setText(volunteerToggle, online ? 'Go offline' : 'Go online');
  setText(byId('volunteer-status'), online ? 'You’re online and can receive requests.' : 'You’re offline.');
  const key = JSON.stringify({ online, requests, busy: Boolean(activeCall) });
  if (key === incomingKey) return;
  incomingKey = key;
  const incomingLink = byId('incoming-link');
  const count = online && !activeCall ? requests.length : 0;
  if (count && incomingLink.hidden && location.hash !== '#volunteer') {
    setText(notification, 'Incoming assistance call. Open Volunteer availability to answer.');
  }
  if (!count && notification.textContent.startsWith('Incoming assistance call')) notification.textContent = '';
  incomingLink.hidden = !count;
  setText(incomingLink.querySelector('span'), count > 1 ? `${count} incoming calls` : 'Incoming call');
  const focusedRequest = incoming.contains(document.activeElement);
  incoming.replaceChildren();
  if (!requests.length) {
    const message = online ? 'No incoming calls right now.' : 'Go online to see incoming calls.';
    incoming.append(Object.assign(document.createElement('p'), { textContent: message }));
  }
  for (const request of requests) {
    const entry = document.createElement('div');
    entry.className = 'incoming-entry';
    const label = Object.assign(document.createElement('strong'), { textContent: `${request.topic} · ${providers[request.provider]}` });
    const answer = Object.assign(document.createElement('button'), {
      className: 'button primary', type: 'button', textContent: 'Answer', disabled: Boolean(activeCall),
    });
    answer.setAttribute('aria-label', `Answer ${request.mode} call for ${request.topic.toLowerCase()}`);
    answer.addEventListener('click', () => showCall({ ...request, role: 'volunteer', requestId: request.id, id: null }, answer));
    entry.append(label, answer);
    incoming.append(entry);
  }
  if (focusedRequest) (incoming.querySelector('button:not(:disabled)') || volunteerToggle).focus();
}

volunteerToggle.addEventListener('click', async () => {
  if (callingUnavailable() || !volunteerApproved) return;
  changingAvailability = true;
  volunteerToggle.disabled = true;
  try {
    const state = await api('availability', { online: !online });
    online = state.online;
    renderVolunteer(state.incoming);
  } catch (error) {
    notification.textContent = 'Couldn’t update your availability. Try again.';
    if (error.status === 403) void volunteerPortal.refreshApplication();
  } finally {
    changingAvailability = false;
    volunteerToggle.disabled = false;
    if (!callDialog.open) volunteerToggle.focus();
  }
});

function showCall(call, trigger) {
  if (activeCall || callDialog.open) return;
  callTrigger = trigger;
  const unavailable = callingUnavailable();
  const volunteering = call.role === 'volunteer';
  if (unavailable && volunteering) {
    finishCall(unavailable, 'Calling unavailable');
    callDialog.showModal();
    confirmCall.focus();
    return;
  }
  const saved = !volunteering && Boolean(savedVolunteer || unavailable);
  activeCall = { provider: 'browser', ...call, saved, ack: 0, candidates: [], connected: false };
  callHeading.textContent = volunteering ? 'Answer assistance call' : 'Call a volunteer';
  confirmCall.disabled = false;
  confirmCall.hidden = false;
  modeButton.disabled = false;
  playAudio.hidden = true;
  muteButton.hidden = true;
  muteButton.setAttribute('aria-pressed', 'false');
  endCall.hidden = true;
  callMedia.hidden = true;
  externalCall.hidden = true;
  externalCall.removeAttribute('href');
  callContact.value = '';
  callTarget.disabled = false;
  callProvider.disabled = false;
  callContact.disabled = false;
  callTarget.value = saved ? 'saved' : 'match';
  callTarget.querySelector('[value="match"]').disabled = Boolean(unavailable);
  updateCallOptions(activeCall);
  callDialog.showModal();
  (volunteering ? (callContact.required ? callContact : confirmCall) : callTarget).focus();
}

function updateCallOptions(call) {
  const volunteering = call.role === 'volunteer';
  byId('call-target-label').hidden = volunteering;
  const supported = [...callProvider.options].filter((option) => {
    const provider = option.value;
    option.hidden = call.saved && !normalizeSavedContact(provider, savedVolunteer?.[provider]);
    option.disabled = option.hidden || (provider === 'phone' && call.mode === 'video');
    return !option.disabled;
  });
  if (!supported.some((option) => option.value === call.provider)) call.provider = supported[0]?.value ?? '';
  callProvider.value = call.provider;
  modeButton.textContent = call.mode === 'video' ? 'Use audio only' : 'Use video';
  savedSettings.hidden = true;
  externalCall.hidden = true;
  externalCall.removeAttribute('href');
  if (call.saved) {
    updateSavedCall(call);
    return;
  }
  const external = call.provider !== 'browser';
  const signal = call.provider === 'signal';
  callOptions.hidden = volunteering && !external;
  byId('call-provider-label').hidden = volunteering;
  byId('call-contact-label').hidden = !external;
  byId('call-contact-hint').hidden = !external;
  callContact.required = external;
  callContact.type = signal ? 'url' : 'tel';
  callContact.autocomplete = signal ? 'off' : 'tel';
  byId('call-contact-name').textContent = signal ? 'Your Signal username share link' : 'Your phone number with country code';
  byId('call-contact-hint').textContent = signal ?
    'Copy your username link in Signal from your profile’s QR Code or Link screen. Only the matched participant receives it.' :
    'Only the matched participant receives this number.';
  if (external) {
    callDescription.textContent = `${call.topic}. Use ${providers[call.provider]} for a ${call.mode} call.`;
  } else {
    callDescription.textContent = volunteering ? `The caller needs help with ${call.topic.toLowerCase()}. You’ll share your microphone.` :
      `${call.topic}. Allow access to your ${call.mode === 'video' ? 'camera and microphone' : 'microphone'} to request a call.`;
  }
  confirmCall.hidden = false;
  confirmCall.textContent = volunteering ? 'Answer call' : `Request ${call.mode} call`;
  modeButton.hidden = volunteering || call.provider === 'phone';
}

function updateSavedCall(call) {
  callOptions.hidden = false;
  byId('call-provider-label').hidden = !call.provider;
  byId('call-contact-label').hidden = true;
  byId('call-contact-hint').hidden = true;
  callContact.required = false;
  confirmCall.hidden = true;
  modeButton.hidden = !savedVolunteer || call.provider === 'phone';
  savedSettings.textContent = savedVolunteer ? 'Edit saved volunteer' : 'Add a saved volunteer';
  savedSettings.hidden = false;
  if (!savedVolunteer) {
    setText(callDescription, 'Add a volunteer’s contact details in Settings to call them directly.');
    return;
  }
  if (!call.provider) {
    setText(callDescription, `${savedVolunteer.name} has a SIM number for audio. Add Signal or WhatsApp for video.`);
    return;
  }
  showExternalCall(call, normalizeSavedContact(call.provider, savedVolunteer[call.provider]));
}

callTarget.addEventListener('change', () => {
  if (!activeCall) return;
  activeCall.saved = callTarget.value === 'saved';
  activeCall.provider = 'browser';
  callContact.value = '';
  updateCallOptions(activeCall);
});
savedSettings.addEventListener('click', (event) => {
  event.preventDefault();
  closeCall();
  history.pushState(null, '', '#settings');
  route();
  byId('saved-volunteer-heading').focus();
});

callProvider.addEventListener('change', () => {
  if (!activeCall) return;
  if (callProvider.value === 'signal' || activeCall.provider === 'signal') callContact.value = '';
  activeCall.provider = callProvider.value;
  updateCallOptions(activeCall);
});
callOptions.addEventListener('submit', (event) => {
  event.preventDefault();
  if (!confirmCall.disabled && !confirmCall.hidden) confirmCall.click();
});

for (const control of document.querySelectorAll('[data-request]')) {
  control.addEventListener('click', () => showCall({
    role: 'caller', mode: control.dataset.mode || 'video', topic: control.dataset.topic || 'Visual assistance',
  }, control));
}

function releaseMedia(call) {
  call?.stream?.getTracks().forEach((track) => track.stop());
  call?.peer?.close();
  localVideo.srcObject = null;
  remoteVideo.srcObject = null;
  callMedia.hidden = true;
}

function saveHistory(call) {
  if ((!call.connected && !call.launched) || call.recorded) return;
  call.recorded = true;
  const item = { topic: call.topic, mode: call.mode, date: new Date().toISOString() };
  if (call.launched) item.provider = call.provider;
  saveSetting('nayana-history', [item, ...historyItems()].slice(0, 30));
  if (location.hash === '#history') renderHistory();
}

function finishCall(message, title = 'Call ended') {
  const call = activeCall;
  activeCall = null;
  if (call) saveHistory(call);
  releaseMedia(call);
  callOptions.hidden = true;
  savedSettings.hidden = true;
  externalCall.hidden = true;
  externalCall.removeAttribute('href');
  callContact.value = '';
  callHeading.textContent = title;
  callDescription.textContent = message;
  muteButton.hidden = true;
  modeButton.hidden = true;
  playAudio.hidden = true;
  endCall.hidden = true;
  confirmCall.hidden = false;
  confirmCall.disabled = false;
  confirmCall.textContent = 'Done';
  confirmCall.focus();
}

function closeCall() {
  const call = activeCall;
  activeCall = null;
  if (call) {
    saveHistory(call);
    releaseMedia(call);
    if (call.id) void api('end', { callId: call.id }).catch(() => {});
  }
  externalCall.removeAttribute('href');
  callContact.value = '';
  callDialog.close();
  if (callTrigger?.isConnected && !callTrigger.disabled) callTrigger.focus();
  else if (!byId('page-volunteer').hidden) volunteerToggle.focus();
}

byId('close-call').addEventListener('click', closeCall);
endCall.addEventListener('click', closeCall);
callDialog.addEventListener('cancel', (event) => {
  event.preventDefault();
  closeCall();
});
muteButton.addEventListener('click', () => {
  const muted = muteButton.getAttribute('aria-pressed') === 'true';
  activeCall?.stream?.getAudioTracks().forEach((track) => { track.enabled = muted; });
  muteButton.setAttribute('aria-pressed', String(!muted));
});

modeButton.addEventListener('click', () => {
  const call = activeCall;
  if (!call || call.id || confirmCall.disabled) return;
  call.mode = call.mode === 'video' ? 'audio' : 'video';
  updateCallOptions(call);
});

playAudio.addEventListener('click', async () => {
  try {
    await remoteVideo.play();
    playAudio.hidden = true;
    endCall.focus();
  } catch {
    setText(callDescription, 'Couldn’t play call audio. Try the Play call audio button again.');
  }
});

confirmCall.addEventListener('click', async () => {
  const call = activeCall;
  if (!call) {
    closeCall();
    return;
  }
  const external = call.provider !== 'browser';
  if (external && !callContact.reportValidity()) return;
  confirmCall.disabled = true;
  callTarget.disabled = true;
  modeButton.disabled = true;
  callProvider.disabled = true;
  callContact.disabled = true;
  callDescription.textContent = external ? 'Sending call request…' : 'Waiting for media permission…';
  try {
    const unavailable = callingUnavailable();
    if (unavailable) throw new Error(unavailable);
    const video = call.role === 'caller' && call.mode === 'video';
    if (!external) {
      if (!navigator.mediaDevices?.getUserMedia || !window.RTCPeerConnection) {
        throw new Error('Open Nayana on localhost or over HTTPS in a browser that supports calls.');
      }
      const stream = await navigator.mediaDevices.getUserMedia({ audio: true, video: video ? { facingMode: { ideal: 'environment' } } : false });
      if (activeCall !== call) {
        stream.getTracks().forEach((track) => track.stop());
        return;
      }
      call.stream = stream;
    }
    const contact = external ? callContact.value : undefined;
    const result = call.role === 'caller' ? await api('request', { mode: call.mode, topic: call.topic, provider: call.provider, contact }) :
      await api('accept', { callId: call.requestId, contact });
    if (activeCall !== call) {
      void api('end', { callId: result.id }).catch(() => {});
      return;
    }
    call.id = result.id;
    callOptions.hidden = true;
    callContact.value = '';
    confirmCall.hidden = true;
    modeButton.hidden = true;
    modeButton.disabled = false;
    muteButton.hidden = external;
    endCall.hidden = false;
    endCall.textContent = call.role === 'caller' ? 'Cancel request' : 'End call';
    callDescription.textContent = call.role === 'caller' ? 'Waiting for a volunteer to answer. You can cancel at any time.' : 'Connecting to the caller…';
    endCall.focus();
    if (video && !external) localVideo.srcObject = call.stream;
    localVideo.hidden = !video || external;
  } catch (error) {
    if (activeCall !== call) return;
    releaseMedia(call);
    const mediaErrors = {
      NotAllowedError: 'Media access was blocked. Allow access in your browser and try again.',
      NotFoundError: `No ${call.role === 'caller' && call.mode === 'video' ? 'camera or microphone' : 'microphone'} was found. Connect a device and try again.`,
      NotReadableError: 'The microphone or camera is unavailable. Close other apps using it and try again.',
    };
    callDescription.textContent = mediaErrors[error.name] || (error instanceof TypeError ? 'Couldn’t connect to Nayana. Try again.' : error.message);
    confirmCall.disabled = false;
    modeButton.disabled = false;
    confirmCall.focus();
  } finally {
    if (activeCall === call) {
      callTarget.disabled = false;
      callProvider.disabled = false;
      callContact.disabled = false;
    }
  }
});

function showExternalCall(call, contact) {
  if (!externalCall.hidden || !contact) return;
  externalCall.href = call.provider === 'phone' ? `tel:${contact}` :
    call.provider === 'whatsapp' ? `https://wa.me/${contact.slice(1)}` : contact;
  externalCall.target = call.provider === 'phone' ? '_self' : '_blank';
  externalCall.rel = 'noopener noreferrer';
  externalCall.textContent = call.provider === 'phone' ? 'Open phone dialer' : `Open ${providers[call.provider]}`;
  externalCall.hidden = false;
  const action = call.provider === 'phone' ? 'Place the call from your phone dialer.' :
    `Start a ${call.mode} call from the chat in ${providers[call.provider]}.`;
  setText(callDescription, call.saved ? `${savedVolunteer.name}. ${action}` : `You’ve been matched. ${action} Either participant can call.`);
  if (call.saved) return;
  endCall.textContent = 'Done';
  if (document.activeElement === endCall) externalCall.focus();
}

externalCall.addEventListener('click', () => {
  if (!activeCall || (!activeCall.saved && !activeCall.id)) return;
  activeCall.launched = true;
  saveHistory(activeCall);
});

function signal(call, kind, value) {
  return api('signal', { callId: call.id, signal: { kind, value } });
}

function connectionFailed(call) {
  if (activeCall !== call) return;
  void api('end', { callId: call.id }).catch(() => {});
  finishCall('The call couldn’t connect. Start a new call to try again.');
}

async function startPeer(call) {
  const peer = new RTCPeerConnection({ iceServers: session.iceServers });
  call.peer = peer;
  const outgoing = [];
  let descriptionSent = false;
  const sendCandidate = (candidate) => void signal(call, 'candidate', candidate).catch(() => connectionFailed(call));
  call.sendDescription = async () => {
    await signal(call, 'description', peer.localDescription.toJSON());
    descriptionSent = true;
    outgoing.splice(0).forEach(sendCandidate);
  };
  peer.onicecandidate = ({ candidate }) => {
    if (!candidate || activeCall !== call) return;
    if (descriptionSent) sendCandidate(candidate.toJSON());
    else outgoing.push(candidate.toJSON());
  };
  peer.ontrack = ({ streams }) => {
    remoteVideo.srcObject = streams[0];
    remoteVideo.play().catch(() => {
      if (activeCall !== call) return;
      playAudio.hidden = false;
      setText(notification, 'Select Play call audio to hear the other participant.');
    });
  };
  peer.onconnectionstatechange = () => {
    if (activeCall !== call) return;
    if (peer.connectionState === 'failed') connectionFailed(call);
    if (peer.connectionState === 'disconnected') setText(callDescription, 'Call connection interrupted. Reconnecting…');
    if (peer.connectionState === 'connected') {
      call.connected = true;
      setText(callDescription, call.role === 'caller' ? 'You’re connected to a volunteer.' : 'You’re connected to the caller.');
      endCall.textContent = 'End call';
      if (call.mode === 'video') callMedia.hidden = false;
    }
  };
  call.stream.getTracks().forEach((track) => peer.addTrack(track, call.stream));
  if (call.role === 'caller') {
    await peer.setLocalDescription(await peer.createOffer());
    await call.sendDescription();
  }
  setTimeout(() => {
    if (!call.connected) connectionFailed(call);
  }, 25000);
}

async function applySignals(call, signals) {
  for (const { id, kind, value } of signals) {
    if (activeCall !== call) return;
    const peer = call.peer;
    if (kind === 'description') {
      await peer.setRemoteDescription(value);
      for (const candidate of call.candidates.splice(0)) await peer.addIceCandidate(candidate);
      if (value.type === 'offer') {
        await peer.setLocalDescription(await peer.createAnswer());
        await call.sendDescription();
      }
    } else if (peer.remoteDescription) await peer.addIceCandidate(value);
    else call.candidates.push(value);
    call.ack = id;
  }
}

async function poll() {
  const call = activeCall;
  try {
    if (!navigator.onLine) return;
    const state = await api('poll', { callId: call?.id, ack: call?.ack });
    renderAvailability(state.available);
    if (state.volunteerAccessRevoked) void volunteerPortal.refreshApplication();
    if (!changingAvailability) {
      online = state.online;
      renderVolunteer(state.incoming);
    }
    if (call?.id && activeCall === call) {
      if (!state.call || state.call.status === 'ended') {
        const message = state.call?.reason === 'timeout' ? 'No volunteer answered in time. You can start another call.' :
          state.call?.reason === 'disconnected' ? 'The other participant disconnected.' :
            state.call?.reason === 'volunteer_unavailable' ? 'The volunteer is no longer available.' : 'The other participant ended the call.';
        finishCall(message);
      } else if (state.call.status === 'matched') {
        if (call.provider !== 'browser') {
          showExternalCall(call, state.call.peerContact);
          return;
        }
        try {
          if (!call.peer) {
            setText(callDescription, 'Connecting your call…');
            endCall.textContent = 'End call';
            await startPeer(call);
          }
          await applySignals(call, state.call.signals);
        } catch {
          connectionFailed(call);
        }
      }
    }
  } catch {
    renderAvailability(null);
  } finally {
    setTimeout(poll, activeCall?.id || online ? 900 : 2600);
  }
}

window.addEventListener('pagehide', (event) => {
  if (event.persisted) return;
  if (activeCall) saveHistory(activeCall);
  if (session) navigator.sendBeacon(`${apiBase}leave`, new Blob([JSON.stringify({ token: session.token })], { type: 'application/json' }));
});

route(!registeredRole && ['', '#home'].includes(location.hash));
updateConnectionNote();
if (!preview) void poll();
