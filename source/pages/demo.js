'use strict';
// GitHub Pages demonstration: sends REST calls to the Python backend in worker.mjs.
(() => {
  const network = window.fetch.bind(window);
  const waiting = new Map();
  let next = 0;
  const notice = document.createElement('div');
  notice.setAttribute('role', 'status');
  notice.style.cssText =
    'padding:9px 16px;background:#fff4d9;color:#5e3c0c;font-size:.86rem;text-align:center';
  notice.textContent =
    'Downloading and starting the Python backend. The first visit can take two minutes on a slow connection.';
  document.body.prepend(notice);

  const worker = new Worker(new URL('./worker.mjs', document.baseURI), { type: 'module' });
  worker.onmessage = ({ data }) => {
    if (data.ready) {
      notice.textContent =
        'GitHub Pages demonstration. The Python backend runs in this browser, and its data stays on this device.';
    } else if (data.failed) {
      notice.textContent = 'The Python backend could not start in this browser. ' + data.failed.slice(0, 200);
    } else {
      waiting.get(data.id)(
        new Response(data.body, {
          status: data.status,
          headers: { 'Content-Type': 'application/json' },
        }),
      );
      waiting.delete(data.id);
    }
  };

  window.fetch = (input, options = {}) => {
    if (typeof input !== 'string' || !input.startsWith('/api/')) return network(input, options);
    // Behave like a remote server, so that the offline workflow can be demonstrated.
    if (!navigator.onLine) return Promise.reject(new TypeError('Offline'));
    return new Promise((resolve) => {
      const id = ++next;
      waiting.set(id, resolve);
      worker.postMessage({
        id,
        path: input,
        method: options.method || 'GET',
        token: options.headers?.Authorization || '',
        body: options.body || '',
      });
    });
  };
})();
