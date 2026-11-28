# -*- coding: utf-8 -*-
"""A dialogue export for Ren'Py versions whose own one only reads source files.

Ren'Py 6.99's `dialogue` command lists lines only from .rpy files lying in the
game folder, so a game that ships compiled scripts in an archive exports
nothing. This runs inside the game's own Ren'Py, after its scripts have
loaded, and writes the same rows from every loaded script, with the same IDs.
It also writes each speaker's display name and colour, which such a game has
no source for.

Run by the game's bundled Python (2 or 3), never imported by the app:
    python -EO rvc_dialogue.py <launcher.py> <dialogue.tab to write>
"""
from __future__ import print_function

import io
import os
import sys

launcher = os.path.abspath(sys.argv[1])
output = os.path.abspath(sys.argv[2])
game_root = os.path.dirname(launcher)
# A normal launch has the game folder first on the path, ahead of the partial
# renpy package in lib/. Take this script's folder off it, too.
sys.path[0] = game_root

import renpy.arguments  # noqa: E402  (the game's Ren'Py, found through game_root)


def text(value):
    if value is None:
        return u""
    if isinstance(value, bytes):
        return value.decode("utf-8", "replace")
    return u"%s" % (value,)


def starting_value(variable):
    """What a store variable holds now, or what its `default` statement sets
    when a game starts. None when neither gives a string."""
    import renpy
    value = getattr(renpy.store, variable, None)
    if value is None:
        for node in getattr(renpy.ast, "default_statements", []):
            if getattr(node, "varname", None) == variable and getattr(node, "store", "store") == "store":
                try:
                    value = renpy.python.py_eval_bytecode(node.code.bytecode)
                except Exception:
                    value = None
    return value if isinstance(value, (bytes, type(u""))) else None


def export():
    import renpy
    translator = renpy.game.script.translator
    rows = []
    speakers = set()
    for filename in list(translator.file_translates):
        for label, t in translator.file_translates[filename]:
            # Ren'Py 8 folds a lone say statement and its translation block
            # into one TranslateSay node, which has no block.
            block = [t] if isinstance(t, getattr(renpy.ast, "TranslateSay", ())) else t.block
            for n in block:
                if isinstance(n, renpy.ast.Say):
                    who = text(n.who)
                    speakers.add(who)
                    rows.append((text(n.filename), n.linenumber,
                                 [text(t.identifier), who, text(n.what), text(n.filename), text(n.linenumber)]))
    rows.sort(key=lambda r: (r[0], r[1]))
    with io.open(output, "w", encoding="utf-8") as f:
        f.write(u"Identifier\tCharacter\tDialogue\tFilename\tLine Number\n")
        for _, _, row in rows:
            f.write(u"\t".join(cell.replace(u"\t", u" ").replace(u"\n", u" ") for cell in row) + u"\n")

    with io.open(output + ".characters", "w", encoding="utf-8") as f:
        for who in sorted(speakers):
            character = getattr(renpy.store, who, None) if who else None
            name = getattr(character, "name", None)
            if getattr(character, "dynamic", False):
                # DynamicCharacter("s_name"): the name is whatever that variable
                # holds, which may only be set once the game starts.
                name = starting_value(name) if isinstance(name, (bytes, type(u""))) else None
            color = (getattr(character, "who_args", None) or {}).get("color")
            if isinstance(name, (bytes, type(u""))) or color:
                f.write(u"%s\t%s\t%s\n" % (who, text(name) if name else u"", text(color) if color else u""))
    print("rvc_dialogue: wrote %d lines" % len(rows))
    return False        # don't go on to run the game


renpy.arguments.register_command("rvc_dialogue", export)

# Start the game's own launcher as if it had been run with this command.
sys.argv = [launcher, game_root, "rvc_dialogue"]
# The game's trimmed standard library may lack runpy, so run the launcher's code directly.
with io.open(launcher, "rb") as f:
    code = compile(f.read(), launcher, "exec")
# Ren'Py looks up path_to_common and friends on __main__, so the launcher runs in
# this module's namespace, as it would if it had been started itself.
main_globals = sys.modules["__main__"].__dict__
main_globals["__file__"] = launcher
exec(code, main_globals)
