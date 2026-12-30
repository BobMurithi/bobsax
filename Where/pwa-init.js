// BobSave Beta PWA: install experience and safe service-worker registration.
(() => {
  if ('serviceWorker' in navigator) {
    window.addEventListener('load', () => {
      navigator.serviceWorker.register('/service-worker.js', { scope: '/' })
        .then((registration) => {
          registration.update().catch(() => {});
          console.info('BobSave beta service worker ready.', registration.scope);
        })
        .catch((error) => console.warn('BobSave offline support unavailable:', error));
    });
  }

  let deferredPrompt = null;
  let panel;
  let message;
  let actionButton;
  const DISMISS_KEY = 'bobsave-beta-install-dismissed';
  const wasDismissed = () => {
    try { return sessionStorage.getItem(DISMISS_KEY) === '1'; }
    catch (_) { return false; }
  };

  const isInstalled = () =>
    window.matchMedia('(display-mode: standalone)').matches ||
    window.navigator.standalone === true;

  function createPanel(force = false) {
    if (panel && panel.isConnected) return;
    panel = null;
    if (isInstalled() || (!force && wasDismissed())) return;
    panel = document.createElement('section');
    panel.id = 'bobsave-beta-install';
    panel.setAttribute('role', 'region');
    panel.setAttribute('aria-label', 'Install BobSave Beta');
    panel.innerHTML = `
      <div class="bobsave-beta-copy">
        <strong>BobSave Beta</strong>
        <span id="bobsave-beta-message">Install BobSave on this device for quick access.</span>
      </div>
      <div class="bobsave-beta-actions">
        <button type="button" id="bobsave-beta-install-action">Install app</button>
        <button type="button" id="bobsave-beta-dismiss" aria-label="Dismiss install panel">×</button>
      </div>`;
    const style = document.createElement('style');
    style.textContent = `
      #bobsave-beta-install{position:fixed;z-index:2147483000;left:16px;right:16px;bottom:16px;
        max-width:560px;margin:0 auto;padding:13px 14px;border:1px solid rgba(14,165,233,.45);
        border-radius:14px;background:#102a35;color:#f4fbff;box-shadow:0 8px 32px rgba(0,0,0,.35);
        display:flex;align-items:center;justify-content:space-between;gap:14px;font:14px/1.4 system-ui,sans-serif}
      #bobsave-beta-install .bobsave-beta-copy{display:flex;flex-direction:column;gap:3px;min-width:0}
      #bobsave-beta-install strong{color:#38bdf8;font-size:14px}
      #bobsave-beta-install span{color:#d2e3e9;font-size:12px}
      #bobsave-beta-install .bobsave-beta-actions{display:flex;align-items:center;gap:8px;flex-shrink:0}
      #bobsave-beta-install button{border:0;border-radius:8px;padding:9px 12px;font-weight:650;cursor:pointer}
      #bobsave-beta-install #bobsave-beta-install-action{background:#0ea5e9;color:#06202b}
      #bobsave-beta-install #bobsave-beta-dismiss{background:transparent;color:#d2e3e9;font-size:20px;padding:4px 8px}
      @media(max-width:420px){#bobsave-beta-install{align-items:flex-start}#bobsave-beta-install .bobsave-beta-actions{flex-direction:column-reverse}}
    `;
    document.head.appendChild(style);
    document.body.appendChild(panel);
    message = panel.querySelector('#bobsave-beta-message');
    actionButton = panel.querySelector('#bobsave-beta-install-action');
    actionButton.addEventListener('click', installOrExplain);
    panel.querySelector('#bobsave-beta-dismiss').addEventListener('click', () => {
      try { sessionStorage.setItem(DISMISS_KEY, '1'); } catch (_) {}
      panel.remove();
      panel = null;
    });
  }

  function manualInstructions() {
    const ua = navigator.userAgent || '';
    if (/iphone|ipad|ipod/i.test(ua) || (navigator.platform === 'MacIntel' && navigator.maxTouchPoints > 1)) {
      return 'In Safari, tap Share, then choose “Add to Home Screen”.';
    }
    if (/android/i.test(ua)) {
      return 'In Chrome, open the ⋮ menu and choose “Install app” or “Add to Home screen”.';
    }
    return 'In Chrome or Edge, use the install icon in the address bar or choose “Install BobSave” from the browser menu.';
  }

  async function installOrExplain() {
    if (deferredPrompt) {
      const promptEvent = deferredPrompt;
      deferredPrompt = null;
      try {
        await promptEvent.prompt();
        const choice = await promptEvent.userChoice;
        if (choice && choice.outcome === 'accepted') {
          if (panel) panel.remove();
        } else {
          if (message) message.textContent = 'Installation was not completed. ' + manualInstructions();
          if (actionButton) actionButton.textContent = 'Installation help';
        }
      } catch (error) {
        console.warn('BobSave install prompt was not completed:', error);
        if (message) message.textContent = manualInstructions();
        if (actionButton) actionButton.textContent = 'Installation help';
      }
      return;
    }
    if (message) message.textContent = manualInstructions();
    if (actionButton) {
      actionButton.textContent = 'Got it';
      actionButton.onclick = () => panel && panel.remove();
    }
  }

  window.addEventListener('beforeinstallprompt', (event) => {
    event.preventDefault();
    deferredPrompt = event;
    createPanel();
    if (message) message.textContent = 'Install the beta app on this device. You can remove it at any time.';
    if (actionButton) actionButton.textContent = 'Install app';
  });

  window.addEventListener('appinstalled', () => {
    deferredPrompt = null;
    if (panel) panel.remove();
    panel = null;
    console.info('BobSave Beta was installed.');
  });

  window.addEventListener('load', () => {
    if (isInstalled()) return;
    createPanel();
    if (deferredPrompt) {
      if (message) message.textContent = 'Install the beta app on this device. You can remove it at any time.';
      if (actionButton) actionButton.textContent = 'Install app';
    } else {
      if (message) message.textContent = 'Add BobSave Beta to your home screen for app-style access.';
      if (actionButton) actionButton.textContent = 'How to install';
    }
  });

  // Landing-page CTA shares the same install action.
  document.addEventListener('click', (event) => {
    if (event.target && event.target.closest('#bobsave-install-trigger')) {
      event.preventDefault();
      createPanel(true);
      installOrExplain();
    }
  });
})();
