"""Windows desktop entry point. Open the browser only once the local API is ready."""
from threading import Thread
import time
import webbrowser

import httpx
import uvicorn

from app.config import config


def ready(url):
    try:
        result = httpx.get(url + "/api/health", timeout=1, trust_env=False).json()
        return result.get("ok") and "templates_count" in result
    except (httpx.HTTPError, ValueError, AttributeError):
        return False


def open_when_ready(url):
    for _ in range(80):
        if ready(url):
            webbrowser.open(url + "/#quick")
            return
        time.sleep(.25)


if __name__ == "__main__":
    address = f"http://127.0.0.1:{config.port}"
    if ready(address):
        webbrowser.open(address + "/#quick")
    else:
        Thread(target=open_when_ready, args=(address,), daemon=True).start()
        uvicorn.run("app.main:app", host="127.0.0.1", port=config.port, access_log=False)
