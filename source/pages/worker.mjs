// Web worker of the GitHub Pages demonstration: Python runtime, backend and database.
import { loadPyodide } from './runtime/pyodide.mjs';

const ready = (async () => {
  const python = await loadPyodide({ indexURL: new URL('./runtime/', import.meta.url).href });
  // The database file is kept in this browser's IndexedDB between visits.
  python.FS.mkdir('/data');
  python.FS.mount(python.FS.filesystems.IDBFS, {}, '/data');
  const sync = (load) => new Promise((done) => python.FS.syncfs(load, () => done()));
  await sync(true);
  const source = await fetch(new URL('./backend.zip', import.meta.url));
  python.unpackArchive(await source.arrayBuffer(), 'zip', { extractDir: '/app' });
  python.runPython("import sys; sys.path.insert(0, '/app')");
  const handle = python.pyimport('bridge').handle;
  await sync(false);
  return { handle, sync };
})();

let queue = ready.then(
  () => postMessage({ ready: true }),
  (error) => postMessage({ failed: String(error) }),
);

onmessage = ({ data }) => {
  // One request at a time, like the write lock of the database.
  queue = queue.then(async () => {
    try {
      const { handle, sync } = await ready;
      const reply = handle(data.method, data.path, data.token, data.body);
      const [status, body] = reply.toJs();
      reply.destroy();
      if (data.method === 'POST') await sync(false);
      postMessage({ id: data.id, status, body });
    } catch (error) {
      postMessage({ id: data.id, status: 500, body: JSON.stringify({ error: String(error) }) });
    }
  });
};
