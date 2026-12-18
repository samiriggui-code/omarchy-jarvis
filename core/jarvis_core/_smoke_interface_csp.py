"""L'interface est servie avec sa politique de contenu : le vrai serveur d'overlay.py (lancé par le même Python que
le service jarvis-interface, /usr/bin/python3 : GTK et cairo n'existent pas dans le venv du Core), sur un port libre.

Prouve aussi que la politique ne casse pas la page : tout script de index.html vient de l'interface elle-même."""
from __future__ import annotations

import re
import socket
import subprocess
import time
import urllib.request
from pathlib import Path

INTERFACE = Path(__file__).resolve().parents[2] / "omarchy" / "interface"
PYTHON = "/usr/bin/python3"
# Le serveur, tel que serve_static() le monte, sur le port reçu ; il écrit la politique puis sert.
SERVEUR = """
import functools, http.server, importlib.util, sys
spec = importlib.util.spec_from_file_location("overlay", sys.argv[1])
ov = importlib.util.module_from_spec(spec); spec.loader.exec_module(ov)
h = functools.partial(ov._Handler, directory=str(ov.OUT)); h.log_message = lambda *a, **k: None
srv = http.server.HTTPServer(("127.0.0.1", int(sys.argv[2])), h)
print(ov.CSP, flush=True)
srv.serve_forever()
"""


def _port() -> int:
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        return s.getsockname()[1]


def main() -> None:
    port = _port()
    proc = subprocess.Popen([PYTHON, "-c", SERVEUR, str(INTERFACE / "overlay.py"), str(port)], cwd=INTERFACE,
                            stdout=subprocess.PIPE, stderr=subprocess.PIPE, text=True)
    try:
        csp = proc.stdout.readline().strip()  # type: ignore[union-attr]
        assert csp, proc.stderr.read() if proc.poll() is not None else "pas de politique"  # type: ignore[union-attr]
        for d in ("script-src 'self' 'unsafe-inline'", "object-src 'none'", "base-uri 'self'", "frame-ancestors 'self'"):
            assert d in csp, d
        assert "unsafe-eval" not in csp
        fin = time.monotonic() + 3
        while True:
            try:
                r = urllib.request.urlopen(f"http://127.0.0.1:{port}/", timeout=2)
                break
            except OSError:
                if time.monotonic() > fin:
                    raise
                time.sleep(0.05)
        with r:
            assert r.headers["Content-Security-Policy"] == csp
            assert r.headers["X-Content-Type-Options"] == "nosniff"
            page = r.read().decode("utf-8", "ignore")
        with urllib.request.urlopen(f"http://127.0.0.1:{port}/_pont", timeout=2) as r:
            assert r.headers["Content-Security-Policy"] == csp
    finally:
        proc.kill()
        proc.wait()
    sources = re.findall(r"<script[^>]*\bsrc=\"([^\"]+)\"", page)
    assert sources, "l'export n'a pas de script ?"
    etrangers = [s for s in sources if re.match(r"^(https?:)?//", s)]
    assert not etrangers, f"scripts venus d'ailleurs, bloqués par la politique : {etrangers}"
    print(f"interface_csp OK ({len(sources)} scripts, tous de l'interface)")


if __name__ == "__main__":
    main()
