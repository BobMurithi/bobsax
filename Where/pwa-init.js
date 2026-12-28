// PWA Service Worker Registration and Install Prompt
if ('serviceWorker' in navigator) {
  window.addEventListener('load', () => {
    navigator.serviceWorker.register('/service-worker.js').then(reg => {
      console.log('Service Worker registered successfully:', reg);
    }).catch(err => {
      console.log('Service Worker registration failed:', err);
    });
  });
}

// Install Prompt Handler
let deferredPrompt;
window.addEventListener('beforeinstallprompt', (e) => {
  e.preventDefault();
  deferredPrompt = e;
  showInstallPrompt();
});

function showInstallPrompt() {
  const promptDiv = document.getElementById('install-prompt');
  if (promptDiv) {
    promptDiv.style.display = 'flex';
  }
}

function installApp() {
  if (deferredPrompt) {
    deferredPrompt.prompt();
    deferredPrompt.userChoice.then((choiceResult) => {
      if (choiceResult.outcome === 'accepted') {
        console.log('User accepted the install prompt');
      }
      deferredPrompt = null;
      hideInstallPrompt();
    });
  }
}

function hideInstallPrompt() {
  const promptDiv = document.getElementById('install-prompt');
  if (promptDiv) {
    promptDiv.style.display = 'none';
  }
}

// Check if app is in standalone mode
if (window.navigator.standalone === true) {
  console.log('App is running in standalone mode (installed)');
}

// Handle app installed event
window.addEventListener('appinstalled', () => {
  console.log('PWA was successfully installed');
  hideInstallPrompt();
});
