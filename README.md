# Asterion Nexus

Component-based mobile web application for engineering knowledge, specialist coordination and
inspection evidence.

**Live demonstration:** https://ravisimran656.github.io/asterion-nexus/ (choose any demonstration
role). GitHub Pages cannot run a server, so there the Python backend runs inside your browser. The
container image `ghcr.io/ravisimran656/asterion-nexus:latest` runs it as a real REST server.

The application, tests and documentation are in [`source/`](source/README.md).

```sh
cd source
python3 -m backend.server   # then open http://127.0.0.1:8000
```
