"""The installed desktop app only gets the files listed in package.json. Copies just those
somewhere else and runs them."""
import json
import os
import shutil
import socket
import subprocess
import sys
import time
import urllib.request
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent


def test_packaged_files_are_enough_to_run(tmp_path):
    build = json.loads((ROOT / "package.json").read_text())["build"]
    rule = next(r for r in build["extraResources"] if r["to"] == "backend")
    target = tmp_path / "backend"
    for pattern in rule["filter"]:
        found = [p for p in ROOT.glob(pattern) if p.is_file()]
        assert found, f"{pattern} matches nothing"
        for f in found:
            to = target / f.relative_to(ROOT)
            to.parent.mkdir(parents=True, exist_ok=True)
            shutil.copy(f, to)
    before = sorted(p for p in target.rglob("*"))
    with socket.socket() as s:
        s.bind(("127.0.0.1", 0))
        port = s.getsockname()[1]
    env = {**os.environ, "HOST": "127.0.0.1", "PORT": str(port), "PGSTOCK_DATA_DIR": str(tmp_path / "data"),
           "PYTHONDONTWRITEBYTECODE": "1", "PGSTOCK_EXIT_ON_EOF": "1"}
    del env["DATABASE_URL"]
    server = subprocess.Popen([sys.executable, "app.py"], cwd=target, env=env, stdin=subprocess.PIPE,
                              stdout=subprocess.PIPE, stderr=subprocess.STDOUT)
    try:
        get = lambda path: urllib.request.urlopen(f"http://127.0.0.1:{port}{path}", timeout=5).read()
        for _ in range(120):
            try:
                assert json.loads(get("/api/health"))["ok"]
                break
            except OSError:
                assert server.poll() is None, server.stdout.read().decode()
                time.sleep(0.25)
        assert b"<html" in get("/") and get("/manifest.webmanifest") and get("/sw.js")
        assert (tmp_path / "data" / "terminal.db").exists()
        assert sorted(target.rglob("*")) == before, "it wrote into its own install folder"
        server.stdin.close()               # what happens when the desktop app closes or crashes
        assert server.wait(timeout=10) == 0
    finally:
        server.kill()


def test_electron_files_exist():
    build = json.loads((ROOT / "package.json").read_text())
    assert (ROOT / build["main"]).exists() and (ROOT / build["build"]["icon"]).exists()
    assert (ROOT / "electron/assets/tray-icon.png").exists()
