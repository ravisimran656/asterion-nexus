#!/bin/sh
# Builds the GitHub Pages demonstration into source/_site. Run from source/.
set -e
rm -rf _site .pages && mkdir -p _site/runtime .pages
npm install --silent --no-audit --no-fund --prefix .pages pyodide@314.0.8
cd .pages/node_modules/pyodide
cp pyodide.mjs pyodide.asm.mjs pyodide.asm.wasm python_stdlib.zip pyodide-lock.json ../../../_site/runtime/
cd ../../..
cp frontend/app.js frontend/styles.css frontend/icon.svg pages/demo.js pages/worker.mjs pages/sw.js _site/
# Pages serves this site from a sub-folder, so use relative addresses.
sed -e 's#="/#="./#g' -e '/rel="manifest"/d' \
    -e 's#<script src="./app.js" defer></script>#<script src="./demo.js" defer></script><script src="./app.js" defer></script>#' \
    frontend/index.html > _site/index.html
sed -i "s#register('/sw.js')#register('./sw.js')#" _site/app.js
python3 - <<'PY'
import pathlib
import zipfile
with zipfile.ZipFile("_site/backend.zip", "w", zipfile.ZIP_DEFLATED) as archive:
    for folder in ("model", "backend"):
        for path in sorted(pathlib.Path(folder).glob("*")):
            if path.suffix in (".py", ".sql") and not path.name.startswith("test_"):
                archive.write(path)
    archive.write("pages/bridge.py", "bridge.py")
PY
grep -q demo.js _site/index.html
touch _site/.nojekyll
