export function createCallerPortal(request, preview, readSetting, saveSetting, onRegistration) {
  const get = (id) => document.getElementById(id);
  const form = get('caller-form');
  const codeForm = get('caller-code-form');
  const status = get('caller-status');
  const retry = get('caller-retry');
  const mode = get('caller-mode');
  let accountName;
  let configured = false;
  let registering = true;
  let challenge;
  let draft;
  let loading = false;

  function render() {
    const localName = !configured && readSetting('nayana-caller-name', '');
    const name = configured ? accountName : localName;
    const showName = !configured || registering;
    if (name) onRegistration();
    form.hidden = Boolean(name || challenge);
    codeForm.hidden = !challenge;
    get('caller-name-label').hidden = !showName;
    form.elements.name.disabled = !showName;
    get('caller-phone-label').hidden = !configured;
    form.elements.phone.disabled = !configured;
    get('caller-submit').textContent = configured ? 'Send text code' : 'Save profile on this device';
    mode.hidden = !configured;
    mode.textContent = registering ? 'Sign in instead' : 'Register instead';
    get('caller-account').hidden = !name;
    get('caller-sign-out').textContent = configured ? 'Sign out' : 'Remove this device profile';
    retry.hidden = true;
    if (name) {
      status.textContent = configured ? `Signed in as ${name}. Your phone is verified.` : `${name}, your profile is saved on this device.`;
    } else if (challenge) {
      status.textContent = 'Enter the code we sent to your phone.';
    } else if (configured) {
      status.textContent = registering ? 'Enter your name and phone number. We’ll verify your phone with a text message.' :
        'Enter your registered phone number to sign in by text message.';
    } else {
      status.textContent = 'Online registration is unavailable here. Enter your name to create a profile on this device and use saved-volunteer calls.';
    }
  }

  async function perform(control, action) {
    if (loading) return;
    loading = true;
    control.disabled = true;
    try {
      await action();
    } catch (error) {
      status.textContent = error.status ? error.message : 'Couldn’t reach Nayana. Check your connection and try again.';
    } finally {
      control.disabled = false;
      loading = false;
    }
  }

  async function refresh() {
    if (loading || challenge) return;
    retry.hidden = true;
    if (preview) {
      render();
      return;
    }
    loading = true;
    try {
      const result = await request('caller/status', {});
      configured = result.configured;
      accountName = result.name;
      render();
    } catch {
      status.textContent = 'Couldn’t load caller registration. Check your connection and try again.';
      retry.hidden = false;
    } finally {
      loading = false;
    }
  }

  mode.addEventListener('click', () => {
    if (loading) return;
    registering = !registering;
    render();
    form.elements[registering ? 'name' : 'phone'].focus();
  });

  form.addEventListener('submit', (event) => {
    event.preventDefault();
    const name = form.elements.name.value.trim();
    if ((!configured || registering) && !name) {
      status.textContent = 'Enter your name.';
      form.elements.name.focus();
      return;
    }
    void perform(event.submitter ?? get('caller-submit'), async () => {
      if (!configured) {
        if (!saveSetting('nayana-caller-name', name)) {
          status.textContent = 'This browser blocked local storage. Enable it to save a device profile.';
          return;
        }
        render();
        get('caller-account').querySelector('a').focus();
        return;
      }
      const result = await request('caller/send-code', { 'phone number': form.elements.phone.value });
      draft = registering ? { register: true, name } : { register: false };
      challenge = result.challenge;
      render();
      codeForm.elements.code.focus();
    });
  });

  codeForm.addEventListener('submit', (event) => {
    event.preventDefault();
    void perform(event.submitter ?? codeForm.querySelector('[type="submit"]'), async () => {
      const result = await request('caller/confirm-phone', { ...draft, challenge, code: codeForm.elements.code.value });
      accountName = result.name;
      challenge = draft = undefined;
      codeForm.reset();
      form.reset();
      render();
      get('caller-account').querySelector('a').focus();
    });
  });

  get('caller-back').addEventListener('click', () => {
    if (loading) return;
    challenge = draft = undefined;
    codeForm.reset();
    render();
    form.elements.phone.focus();
  });

  get('caller-sign-out').addEventListener('click', (event) => {
    void perform(event.currentTarget, async () => {
      if (configured) {
        await request('caller/sign-out', {});
        accountName = null;
        registering = false;
      } else if (!saveSetting('nayana-caller-name', '')) {
        status.textContent = 'This browser blocked removing the device profile.';
        return;
      }
      form.reset();
      render();
      form.elements[configured ? 'phone' : 'name'].focus();
    });
  });

  retry.addEventListener('click', () => void refresh());
  return { refresh };
}
