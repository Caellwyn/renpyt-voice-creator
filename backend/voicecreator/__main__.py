"""Start the app:      uv run voicecreator [--host 127.0.0.1] [--port 8765] [--open] [--reload]
Set up the machine:  uv run voicecreator setup [--check] [--skip-models] [--whisper]"""
import argparse
import os
import json
import sys
import threading
import time
import urllib.request
import webbrowser

import uvicorn


def running_at(url: str) -> bool:
    """Whether this app is already answering at url."""
    try:
        with urllib.request.urlopen(url + "/api/health", timeout=2) as resp:
            return json.loads(resp.read()).get("status") == "ok"
    except Exception:
        return False


def open_when_ready(url: str, wait_seconds: float = 120):
    """Open the browser once the app answers, the first time it is started."""
    end = time.time() + wait_seconds
    while time.time() < end:
        if running_at(url):
            webbrowser.open(url)
            return
        time.sleep(0.5)


def serve(args):
    url = f"http://{args.host}:{args.port}"
    # Started again while it's running (a second double-click on the starter):
    # show the one that's running rather than fail on a busy port.
    if running_at(url):
        print(f"Ren'Py Voice Creator is already running at {url}")
        if args.open:
            webbrowser.open(url)
        return
    print(f"Ren'Py Voice Creator on {url}")
    if args.open:
        threading.Thread(target=open_when_ready, args=(url,), daemon=True).start()
    uvicorn.run("voicecreator.app:app", host=args.host, port=args.port, reload=args.reload)


def setup(args):
    from . import setup as machine
    if args.check:
        for line in machine.report(machine.check()):
            print(line)
        return
    sys.exit(0 if machine.run(skip_models=args.skip_models, whisper=args.whisper) else 1)


def main():
    ap = argparse.ArgumentParser(prog="voicecreator")
    ap.add_argument("--host", default="127.0.0.1")
    ap.add_argument("--port", type=int, default=int(os.environ.get("RVC_PORT") or 8765),
                    help="port to serve on (default 8765, or RVC_PORT)")
    ap.add_argument("--open", action="store_true", help="open the app in the browser once it's ready")
    ap.add_argument("--reload", action="store_true", help="restart on code changes (development)")
    ap.set_defaults(func=serve)
    sub = ap.add_subparsers(title="commands")
    p = sub.add_parser("setup", help="create the engine environments, download models, check Ollama")
    p.add_argument("--check", action="store_true", help="only report what is in place; change nothing")
    p.add_argument("--skip-models", action="store_true", help="don't download models now")
    p.add_argument("--whisper", action="store_true", help="also set up Whisper, which checks clips (optional)")
    p.set_defaults(func=setup)
    args = ap.parse_args()
    args.func(args)


if __name__ == "__main__":
    main()
