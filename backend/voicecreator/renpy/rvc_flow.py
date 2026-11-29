# -*- coding: utf-8 -*-
"""The order a game's scenes are reached in, starting from `start`.

The app knows scenes by file and line, and file names say little about story
order: the first file alphabetically is often an extra, and `start` itself may
only call the real opening. This runs inside the game's own Ren'Py, after its
scripts have loaded, and walks the script from `start` the way play would:
statement to statement, into every menu choice and both sides of every if,
into called labels and on after them, and along jumps whose target is written
out (a jump to an expression can't be followed). It writes each label in the
order it is first reached, one to a line.

Run by the game's bundled Python (2 or 3), never imported by the app:
    python -EO rvc_flow.py <launcher.py> <file to write>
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


def blocks(node):
    """The blocks play can go into from a statement: each menu choice, each
    branch of an if, a loop's body, and any other statement's own block. A
    label's block is reached through its `next`, which points into it."""
    kind = type(node).__name__
    if kind == "Menu":
        for item in getattr(node, "items", None) or ():
            if len(item) > 2 and item[2]:
                yield item[2]
    elif kind == "If":
        for entry in getattr(node, "entries", None) or ():
            if len(entry) > 1 and entry[1]:
                yield entry[1]
    elif kind != "Label":
        block = getattr(node, "block", None)
        if isinstance(block, list) and block:
            yield block


def successors(node, namemap):
    """Where play can go next from a statement, in the order it would."""
    kind = type(node).__name__
    if kind == "Return":
        return []
    if kind == "Jump":
        # Play never falls through a jump.
        if getattr(node, "expression", False):
            return []
        return [namemap.get(node.target)]
    if kind == "Call":
        # The called label first, then on from here once it returns.
        target = [] if getattr(node, "expression", False) else [namemap.get(node.label)]
        return target + [getattr(node, "next", None)]
    return [block[0] for block in blocks(node)] + [getattr(node, "next", None)]


def walk():
    import renpy
    namemap = renpy.game.script.namemap
    order, labels, seen = [], set(), set()
    # Depth first, without recursion: a long game would overflow the stack.
    stack = [namemap.get("start")]
    while stack:
        node = stack.pop()
        if node is None or id(node) in seen:
            continue
        seen.add(id(node))
        if type(node).__name__ == "Label":
            name = text(getattr(node, "name", None))
            if name and name not in labels:
                labels.add(name)
                order.append(name)
        stack.extend(reversed([n for n in successors(node, namemap) if n is not None]))
    with io.open(output, "w", encoding="utf-8") as f:
        f.write(u"".join(name + u"\n" for name in order))
    print("rvc_flow: %d labels reached from start" % len(order))
    return False        # don't go on to run the game


renpy.arguments.register_command("rvc_flow", walk)

# Start the game's own launcher as if it had been run with this command.
sys.argv = [launcher, game_root, "rvc_flow"]
# The game's trimmed standard library may lack runpy, so run the launcher's code directly.
with io.open(launcher, "rb") as f:
    code = compile(f.read(), launcher, "exec")
# Ren'Py looks up path_to_common and friends on __main__, so the launcher runs in
# this module's namespace, as it would if it had been started itself.
main_globals = sys.modules["__main__"].__dict__
main_globals["__file__"] = launcher
exec(code, main_globals)
