"""Start the app:      uv run voicecreator [--host 127.0.0.1] [--port 8765] [--reload]
Set up the machine:  uv run voicecreator setup [--check] [--skip-models]"""
import argparse
import sys

import uvicorn


def serve(args):
    print(f"Ren'Py Voice Creator on http://{args.host}:{args.port}")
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
    ap.add_argument("--port", type=int, default=8765)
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
