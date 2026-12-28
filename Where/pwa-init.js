/* BobSave install and lifecycle bootstrap. This does not run privileged background jobs. */
(() => {
  'use strict';

  const isStandalone = () =>
    window.matchMedia('(display-mode: standalone)').matches ||
    window.navigator.standalone === true;

  const isIOS = /iphone|ipad|ipod/i.test(window.navigator.userAgent) &&
    !window.MSStream;

  let deferredInstallPrompt = null;
  let banner;

  function makeBanner() {
    if (banner || isStandalone()) return banner;
    banner = document.createElement('aside');
    banner.id = 'bobsave-install-banner';
    banner.setAttribute('role', 'region');
    banner.setAttribute('aria-label', 'Install BobSave');
    banner.innerHTML = `
      <div class="bobsave-install-copy">
        <strong>Install BobSave</strong>
        <span id="bobsave-install-help">Add BobSave to your device for an app-like experience.</span>
      </div>
      <div class="bobsave-install-actions">
        <button type="button" id="bobsave-install-action">Install</button>
        <button type="button" id="bobsave-install-dismiss" aria-label="Dismiss install prompt">×</button>
      </div>`;
    const style = document.createElement('style');
    style.textContent = `
      #bobsave-install-banner{position:fixed;z-index:2147483000;left:16px;right:16px;bottom:calc(16px + env(safe-area-inset-bottom));display:flex;align-items:center;justify-content:space-between;gap:14px;padding:14px 16px;background:#102a35;color:#f4fbff;border:1px solid #0ea5e9;border-radius:14px;box-shadow:0 12px 36px rgba(0,0,0,.35);font:14px/1.4 system-ui,-apple-system,Segoe UI,sans-serif}
      #bobsave-install-banner .bobsave-install-copy{display:flex;flex-direction:column;gap:3px;min-width:0}
      #bobsave-install-banner .bobsave-install-copy span{color:#c4d4dc;font-size:12px}
      #bobsave-install-banner .bobsave-install-actions{display:flex;align-items:center;gap:8px;flex-shrink:0}
      #bobsave-install-banner button{border:0;border-radius:8px;padding:9px 12px;font-weight:700;cursor:pointer}
      #bobsave-install-action{background:#0ea5e9;color:#06202b}
      #bobsave-install-dismiss{background:transparent;color:#e2edf2;font-size:20px;padding:4px 8px}
      @media(min-width:700px){#bobsave-install-banner{left:auto;right:24px;max-width:420px}}
    `;
    document.head.appendChild(style);
    document.body.appendChild(banner);
    banner.querySelector('#bobsave-install-dismiss').addEventListener('click', () => banner.remove());
    return banner;
  }

  function showInstallBanner() {
    if (isStandalone()) return;
    const node = makeBanner();
    if (!node) return;
    const help = node.querySelector('#bobsave-install-help');
    const action = node.querySelector('#bobsave-install-action');

    if (deferredInstallPrompt) {
      help.textContent = 'Install BobSave on this device.';
      action.textContent = 'Install';
      action.onclick = async () => {
        deferredInstallPrompt.prompt();
        await deferredInstallPrompt.userChoice.catch(() => null);
        deferredInstallPrompt = null;
        node.remove();
      };
    } else if (isIOS) {
      help.textContent = 'In Safari, tap Share, then “Add to Home Screen”.';
      action.textContent = 'Got it';
      action.onclick = () => node.remove();
    } else {
      help.textContent = 'Use your browser menu and choose “Install app” or “Add to Home Screen”.';
      action.textContent = 'Got it';
      action.onclick = () => node.remove();
    }
  }

  if ('serviceWorker' in navigator && window.isSecureContext) {
    window.addEventListener('load', async () => {
      try {
        const registration = await navigator.serviceWorker.register('/service-worker.js', {
          scope: '/',
          updateViaCache: 'none'
        });
        registration.update().catch(() => {});
      } catch (error) {
        console.warn('BobSave offline support could not be registered:', error);
      }
    });
  }

  window.addEventListener('beforeinstallprompt', event => {
    event.preventDefault();
    deferredInstallPrompt = event;
    showInstallBanner();
  });

  window.addEventListener('appinstalled', () => {
    deferredInstallPrompt = null;
    banner?.remove();
  });

  if (!isStandalone()) {
    window.addEventListener('load', () => {
      if (isIOS || deferredInstallPrompt) showInstallBanner();
    }, { once: true });
  }

  window.addEventListener('online', () => {
    const status = document.getElementById('bobsave-connection-status');
    if (status) status.remove();
  });

  window.addEventListener('offline', () => {
    if (document.getElementById('bobsave-connection-status')) return;
    const status = document.createElement('div');
    status.id = 'bobsave-connection-status';
    status.textContent = 'You are offline. Previously cached app resources may still be available.';
    status.style.cssText = 'position:fixed;top:0;left:0;right:0;z-index:2147483001;padding:9px 12px;text-align:center;background:#7c2d12;color:#fff;font:13px system-ui,sans-serif';
    document.body.appendChild(status);
  });
})();
