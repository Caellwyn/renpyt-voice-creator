# -*- coding: utf-8 -*-
"""Run inside a game's own Ren'Py by test_real_renpy.py, never imported.

After the game's init code has run, it records, for every line, the file
auto-voice would play and whether Ren'Py can load it, and writes that as JSON:
    python renpy_check.py <launcher.py> <output.json>
"""
from __future__ import print_function

import io
import json
import os
import sys

launcher = os.path.abspath(sys.argv[1])
output = os.path.abspath(sys.argv[2])
game_root = os.path.dirname(launcher)
sys.path[0] = game_root

import renpy.arguments  # noqa: E402


def check():
    import renpy
    config = renpy.store.config
    auto = config.auto_voice
    lines = []
    translator = renpy.game.script.translator
    for filename in list(translator.file_translates):
        for label, t in translator.file_translates[filename]:
            block = [t] if isinstance(t, getattr(renpy.ast, "TranslateSay", ())) else t.block
            for n in block:
                if isinstance(n, renpy.ast.Say):
                    fn = auto(t.identifier) if callable(auto) else (auto.format(id=t.identifier) if auto else None)
                    lines.append({"id": t.identifier, "file": fn,
                                  "loadable": bool(fn and renpy.exports.loadable(fn))})
    with io.open(output, "w", encoding="utf-8") as f:
        f.write(u"%s" % json.dumps({"has_voice": config.has_voice, "lines": lines}))
    return False        # don't go on to run the game


renpy.arguments.register_command("rvc_check", check)
sys.argv = [launcher, game_root, "rvc_check"]
with io.open(launcher, "rb") as f:
    code = compile(f.read(), launcher, "exec")
main_globals = sys.modules["__main__"].__dict__
main_globals["__file__"] = launcher
exec(code, main_globals)
