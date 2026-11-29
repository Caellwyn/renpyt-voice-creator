"""Make a release zip: what someone downloads to run the app without a
command line or Node.js.

    python scripts/make_release.py

It builds the frontend, then zips every file git tracks plus the built pages
(frontend/dist), under one folder named for the version, into release/. Users
unzip it and double-click "Start Voice Creator.bat".
"""
import re
import subprocess
import sys
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def run(cmd: list[str], cwd: Path) -> str:
    # npm is npm.cmd on Windows, which only the shell finds.
    done = subprocess.run(cmd, cwd=cwd, capture_output=True, text=True, shell=sys.platform == "win32")
    if done.returncode != 0:
        sys.exit(f"{' '.join(cmd)} failed:\n{done.stdout}\n{done.stderr}")
    return done.stdout


def main():
    version = re.search(r'__version__ = "([^"]+)"',
                        (ROOT / "backend" / "voicecreator" / "__init__.py").read_text(encoding="utf-8")).group(1)
    if run(["git", "status", "--porcelain"], ROOT).strip():
        print("Note: there are uncommitted changes; the zip has the files as they are on disk.")
    print("Building the frontend...")
    run(["npm", "install"], ROOT / "frontend")
    run(["npm", "run", "build"], ROOT / "frontend")

    tracked = [line for line in run(["git", "ls-files"], ROOT).splitlines() if line]
    built = [p.relative_to(ROOT).as_posix() for p in (ROOT / "frontend" / "dist").rglob("*") if p.is_file()]
    name = f"RenpyVoiceCreator-{version}"
    out = ROOT / "release" / f"{name}.zip"
    out.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED) as z:
        for rel in tracked + built:
            path = ROOT / rel
            if path.is_file():          # a tracked file deleted on disk is left out
                z.write(path, f"{name}/{rel}")
    print(f"Wrote {out} ({out.stat().st_size / 1024 / 1024:.1f} MB, {len(tracked) + len(built)} files).")


if __name__ == "__main__":
    main()
