"""Private entry point for the installed Windows application."""
import hashlib
import json
import os
import sqlite3
import sys
import tempfile
import threading
import time
from pathlib import Path

BASE = Path(__file__).resolve().parent


def digest(file):
    return hashlib.sha256(file.read_bytes()).hexdigest()


def prepare(home):
    data = home/"data"
    data.mkdir(parents=True, exist_ok=True)
    os.environ.update(STUDIO_WORKSPACE=str(home), STUDIO_DATA_DIR=str(data))
    # Refresh unchanged built-ins, keep locally edited files.
    index = data/"studio-defaults.json"
    old = json.loads(index.read_text("utf8")) if index.exists() else {}
    new = {}
    for folder in ("templates","workflows"):
        for file in (BASE/folder).rglob("*"):
            if not file.is_file():
                continue
            key = file.relative_to(BASE).as_posix()
            dest = home/key
            new[key] = digest(file)
            if dest.exists() and digest(dest) != old.get(key):
                continue
            dest.parent.mkdir(parents=True, exist_ok=True)
            if not dest.exists() or old.get(key)!=new[key]:
                with tempfile.NamedTemporaryFile(dir=dest.parent,delete=False) as tmp:
                    tmp.write(file.read_bytes())
                os.replace(tmp.name,dest)
    index.with_suffix(".tmp").write_text(json.dumps(new),"utf8")
    index.with_suffix(".tmp").replace(index)
    from app import __version__
    marker=data/".studio-version"
    if data.joinpath("studio.db").exists() and (not marker.exists() or marker.read_text()!=__version__):
        backup=data/"backups"
        backup.mkdir(exist_ok=True)
        name=backup/f"before-{__version__}-{time.time_ns()}.db"
        with sqlite3.connect(data/"studio.db") as db, sqlite3.connect(name) as dest:
            db.backup(dest)
        db.close()
        dest.close()
    return marker


def main(home, check):
    marker = prepare(home)
    import uvicorn
    from app import __version__
    from app.main import app, worker
    from app.templates import templates
    from app import director, production
    if check:
        from app.selection import Portrait
        from PIL import Image
        Portrait()
        with Image.open(BASE/"web/samples/coffee.png") as img:
            img.load()
        if not templates.list_all() or not (BASE/"web/index.html").exists():
            raise RuntimeError("Missing UI or templates")
        print("STUDIO_OK "+__version__,flush=True)
        return
    import socket
    with socket.socket() as sock:
        sock.setsockopt(socket.SOL_SOCKET, socket.SO_EXCLUSIVEADDRUSE, 1)
        try:
            sock.bind(("127.0.0.1", int(os.environ["STUDIO_PORT"])))
        except OSError:
            sock.bind(("127.0.0.1", 0))
            from app.config import config
            config.port = sock.getsockname()[1]
        server = uvicorn.Server(uvicorn.Config(app,log_config=None,access_log=False,loop="asyncio"))
        def commands():
            while not server.started:
                time.sleep(.1)
            marker.write_text(__version__)
            print("READY", sock.getsockname()[1], flush=True)
            for line in sys.stdin:
                if line.strip()=="exit":
                    if worker._enqueued or production.active or director.inflight.locked() or director.active_render_count():
                        print("BUSY",flush=True)
                        continue
                    break
            server.should_exit=True
        threading.Thread(target=commands,daemon=True).start()
        server.run(sockets=[sock])


if __name__=="__main__":
    if sys.argv[1:]==["--check"]:
        with tempfile.TemporaryDirectory(ignore_cleanup_errors=True) as tmp:
            main(Path(tmp),True)
    else:
        main(Path(os.environ["STUDIO_WORKSPACE"]),False)

