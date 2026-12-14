const statuses = {
  signed_out: 'Register to apply, or sign in to continue an application.',
  pending_review: 'Your identity was verified. An admin is reviewing your application.',
  approved: 'You’re registered. Your mobile number is verified. Go online when you’re ready to answer calls.',
  rejected: 'Your application was declined.',
  suspended: 'Your volunteer access was suspended.',
};

function enableRegistrationDemo(get) {
  const start = get('demo-start');
  const form = get('demo-code-form');
  const input = form.querySelector('input');
  const status = get('demo-status');
  const availability = get('demo-availability');
  const toggle = get('demo-online');
  let online = false;

  get('volunteer-demo').hidden = false;
  start.addEventListener('click', () => {
    start.hidden = true;
    form.hidden = false;
    status.hidden = false;
    input.focus();
  });
  form.addEventListener('submit', (event) => {
    event.preventDefault();
    if (input.value !== get('demo-code').textContent) {
      status.textContent = 'Enter the sample code shown above.';
      input.setAttribute('aria-invalid', 'true');
      input.focus();
      input.select();
      return;
    }
    form.hidden = true;
    availability.hidden = false;
    status.textContent = 'Demo registration complete. You’re offline in the demo.';
    toggle.focus();
  });
  input.addEventListener('input', () => input.removeAttribute('aria-invalid'));
  toggle.addEventListener('click', () => {
    online = !online;
    status.textContent = online ? 'You’re online in the demo. Live call matching is unavailable.' : 'You’re offline in the demo.';
    toggle.textContent = online ? 'Go offline in demo' : 'Go online in demo';
  });
  get('demo-reset').addEventListener('click', () => {
    online = false;
    toggle.textContent = 'Go online in demo';
    form.reset();
    status.hidden = true;
    status.textContent = '';
    availability.hidden = true;
    start.hidden = false;
    start.focus();
  });
}

export function createVolunteerPortal(request, preview, onApproval) {
  const get = (id) => document.getElementById(id);
  if (preview) enableRegistrationDemo(get);
  const volunteerForm = get('volunteer-form');
  const codeForm = get('phone-code-form');
  const adminForm = get('admin-form');
  const applicationStatus = get('application-status');
  const reviewStatus = get('review-status');
  const queue = get('review-queue');
  let registering = true;
  let draft;
  let pendingChallenge;

  function setupMode() {
    get('registration-fields').hidden = !registering;
    get('registration-disclosure').hidden = !registering;
    for (const input of get('registration-fields').querySelectorAll('input, textarea')) input.disabled = !registering;
    get('volunteer-mode-switch').textContent = registering ? 'Sign in instead' : 'Register instead';
  }

  function resetChallenge() {
    pendingChallenge = null;
    draft = null;
    codeForm.reset();
    codeForm.hidden = true;
    volunteerForm.hidden = false;
  }

  function renderApplication(result, focus = false) {
    const { status, configured, identityState, identityConfigured } = result;
    get('volunteer-entry').hidden = !configured || status !== 'signed_out';
    get('identity-actions').hidden = status !== 'identity_pending' || !identityConfigured;
    get('start-identity').hidden = identityState === 'processing';
    get('volunteer-account-actions').hidden = !configured || status === 'signed_out';
    get('refresh-application').hidden = status !== 'pending_review';
    get('approved-volunteer-tools').hidden = status !== 'approved';
    onApproval(status === 'approved', status);
    if (!configured) {
      applicationStatus.textContent = preview ? 'Volunteer registration requires the live Nayana service to send and verify the SMS code.' :
        'Volunteer registration is unavailable while verification is being set up.';
    } else if (status === 'identity_pending') {
      if (!identityConfigured) {
        applicationStatus.textContent = 'Mobile number verified. Contact Nayana support to finish your existing application.';
      } else {
        applicationStatus.textContent = identityState === 'processing' ? 'Stripe is reviewing your identity. Check your status again shortly.' :
          'Mobile number verified. Continue to Stripe Identity to submit your existing application for review.';
      }
    } else {
      applicationStatus.textContent = statuses[status];
    }
    if (focus) get('application-heading').focus();
  }

  async function perform(control, status, action) {
    const hadFocus = document.activeElement === control;
    control.disabled = true;
    try {
      await action();
    } catch (error) {
      status.textContent = error.status ? error.message : 'Couldn’t reach Nayana. Try again when you’re connected.';
      control.disabled = false;
      if (hadFocus && document.activeElement === document.body) control.focus();
    } finally {
      control.disabled = false;
    }
  }

  async function refreshApplication(focus = false) {
    if (preview) {
      renderApplication({ configured: false }, focus);
      return;
    }
    try {
      const result = await request('volunteer/status', {});
      if (!pendingChallenge || result.status !== 'signed_out') renderApplication(result, focus);
    } catch (error) {
      applicationStatus.textContent = error.status ? error.message : 'Couldn’t load your application status. Check your connection and try again.';
    }
  }

  get('volunteer-mode-switch').addEventListener('click', () => {
    registering = !registering;
    setupMode();
    volunteerForm.elements[registering ? 'name' : 'phone'].focus();
  });

  volunteerForm.addEventListener('submit', (event) => {
    event.preventDefault();
    const fields = new FormData(volunteerForm);
    const registration = registering ? { register: true, name: fields.get('name'), address: fields.get('address') } : { register: false };
    void perform(event.submitter, applicationStatus, async () => {
      const response = await request('volunteer/send-code', { 'phone number': fields.get('phone') });
      pendingChallenge = response.challenge;
      draft = registration;
      applicationStatus.textContent = 'Enter the one-time code sent by SMS to verify your mobile number.';
      volunteerForm.hidden = true;
      codeForm.hidden = false;
      codeForm.elements.code.focus();
    });
  });

  codeForm.addEventListener('submit', (event) => {
    event.preventDefault();
    void perform(event.submitter, applicationStatus, async () => {
      const result = await request('volunteer/confirm-phone', { ...draft, challenge: pendingChallenge, code: codeForm.elements.code.value });
      resetChallenge();
      volunteerForm.reset();
      renderApplication(result, true);
    });
  });

  get('verification-back').addEventListener('click', () => {
    resetChallenge();
    applicationStatus.textContent = statuses.signed_out;
    volunteerForm.elements.phone.focus();
  });

  get('start-identity').addEventListener('click', (event) => {
    void perform(event.currentTarget, applicationStatus, async () => {
      const result = await request('volunteer/identity', {});
      if (result.url) window.location.assign(result.url);
      else renderApplication(result, true);
    });
  });

  get('refresh-identity').addEventListener('click', (event) => {
    void perform(event.currentTarget, applicationStatus, async () => {
      renderApplication(await request('volunteer/refresh-identity', {}), true);
    });
  });
  get('refresh-application').addEventListener('click', () => void refreshApplication(true));

  get('volunteer-sign-out').addEventListener('click', (event) => {
    void perform(event.currentTarget, applicationStatus, async () => {
      const result = await request('volunteer/sign-out', {});
      registering = false;
      setupMode();
      renderApplication(result, true);
    });
  });

  function textElement(tag, value) {
    const element = document.createElement(tag);
    element.textContent = value;
    return element;
  }

  async function renderQueue(announcement) {
    const { applications } = await request('admin/queue', {});
    queue.replaceChildren();
    const labels = { pending_review: 'Awaiting review', approved: 'Approved', rejected: 'Declined', suspended: 'Suspended' };
    if (!applications.length) queue.append(textElement('p', 'No volunteer registrations yet.'));
    for (const application of applications) {
      const card = document.createElement('article');
      card.className = 'review-card';
      card.append(textElement('h3', application.name), textElement('p', labels[application.status]));
      const details = document.createElement('dl');
      for (const [label, detail] of [
        ['Phone verified by SMS', application.phone], ['Applicant-provided address', application.address],
        ['Stripe verification reference', application.identityReference],
      ]) {
        if (detail) details.append(textElement('dt', label), textElement('dd', detail));
      }
      card.append(details);
      if (application.status === 'pending_review' || application.status === 'approved') {
        const actions = document.createElement('div');
        actions.className = 'form-actions';
        const needsNameReview = application.status === 'pending_review' && !application.nameMatch;
        let checkbox;
        if (needsNameReview) {
          const label = textElement('label', 'I checked the applicant’s name in Stripe.');
          checkbox = document.createElement('input');
          checkbox.type = 'checkbox';
          label.prepend(checkbox);
          card.append(textElement('p', 'The verified name could not be matched automatically.'), label);
        }
        const choices = application.status === 'approved' ? [['suspend', 'Suspend']] : [['approve', 'Approve'], ['reject', 'Decline']];
        for (const [decision, label] of choices) {
          const button = textElement('button', label);
          button.className = `button ${decision === 'approve' ? 'primary' : 'secondary'}`;
          button.setAttribute('aria-label', `${label} ${application.name}`);
          if (decision === 'approve' && checkbox) {
            button.disabled = true;
            checkbox.addEventListener('change', () => { button.disabled = !checkbox.checked; });
          }
          button.addEventListener('click', () => {
            if (decision !== 'approve' && !window.confirm(`${label} ${application.name}?`)) return;
            void perform(button, reviewStatus, async () => {
              const result = await request('admin/decision', { id: application.id, decision, nameReviewed: checkbox?.checked });
              await renderQueue(`${application.name}. ${labels[result.status]}.`);
              get('review-heading').focus();
            });
          });
          actions.append(button);
        }
        card.append(actions);
      }
      queue.append(card);
    }
    const awaitingReview = applications.some((item) => item.status === 'pending_review');
    reviewStatus.textContent = announcement || (awaitingReview ? 'Applications are awaiting review.' : 'No applications are awaiting review.');
  }

  async function refreshAdmin() {
    queue.replaceChildren();
    get('admin-tools').hidden = true;
    try {
      const result = preview ? { configured: false } : await request('admin/status', {});
      adminForm.hidden = !result.configured || result.signedIn;
      if (!result.configured) reviewStatus.textContent = 'Volunteer review is unavailable on this instance.';
      else if (!result.signedIn) reviewStatus.textContent = 'Sign in to access the review queue.';
      else {
        await renderQueue();
        get('admin-tools').hidden = false;
      }
    } catch (error) {
      reviewStatus.textContent = error.status ? error.message : 'Couldn’t load the review queue. Check your connection and try again.';
    }
  }

  adminForm.addEventListener('submit', (event) => {
    event.preventDefault();
    void perform(event.submitter, reviewStatus, async () => {
      await request('admin/sign-in', { 'access key': adminForm.elements.key.value });
      adminForm.reset();
      await refreshAdmin();
      get('review-heading').focus();
    });
  });

  get('refresh-reviews').addEventListener('click', () => {
    void refreshAdmin().then(() => get('review-heading').focus());
  });
  get('admin-sign-out').addEventListener('click', (event) => {
    void perform(event.currentTarget, reviewStatus, async () => {
      await request('admin/sign-out', {});
      await refreshAdmin();
      get('review-heading').focus();
    });
  });

  return { refreshApplication, refreshAdmin };
}
