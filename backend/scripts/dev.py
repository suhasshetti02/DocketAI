"""One foreground API and one loopback Vite child with a private shutdown pipe."""
import os
from pathlib import Path
import socket
import subprocess
import time

import uvicorn

HOST = "127.0.0.1"
FRONTEND = Path(__file__).resolve().parents[2] / "frontend"


def main():
    for port in (8000, 5174):
        with socket.socket() as probe:
            try:
                probe.bind((HOST, port))
            except OSError:
                raise SystemExit(f"Port {port} unavailable. Existing processes were left running.") from None
    if not (FRONTEND / "node_modules/vite").is_dir():
        raise SystemExit("Run npm ci in frontend first.")
    env = {k:v for k,v in os.environ.items() if not k.upper().startswith(("GOOGLE_", "GEMINI_", "DOCKET_"))}
    with subprocess.Popen(["node", "dev.mjs"], cwd=FRONTEND, env=env, stdin=subprocess.PIPE) as vite:
        try:
            for _ in range(100):
                if vite.poll() is not None:
                    raise SystemExit("Vite exited during startup.")
                try:
                    with socket.create_connection((HOST, 5174), timeout=.2):
                        break
                except OSError:
                    time.sleep(.15)
            else:
                raise SystemExit("Vite did not start.")
            print("Open http://127.0.0.1:5174 after API startup. Press Ctrl+C here to stop.", flush=True)
            uvicorn.run("app.main:app", host=HOST, port=8000, access_log=False, timeout_graceful_shutdown=15)
        finally:
            vite.stdin.close()


if __name__ == "__main__":
    main()
