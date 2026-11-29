"""What each engine can do: the facts the rest of the app reasons with, and
which environment and worker script run it."""

# In the order they are offered. The directable engine comes first: directions
# are what make delivery fit a scene.
ENGINES = {
    "qwen_customvoice_xvec": {
        "label": "Directable voice (Qwen3-TTS CustomVoice)",
        "summary": "Speaks with the reference clip's voice and follows each line's direction. "
                   "The voice can vary a little from line to line.",
        "env": "qwen", "worker": "qwen_worker.py",
        "model": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        "capabilities": {"clone", "instruct"},
        "batch_chars": 640,
    },
    "qwen_clone": {
        "label": "Steady voice (Qwen3-TTS clone)",
        "summary": "Copies the reference clip closely, so the voice stays the same from line to line, "
                   "but ignores directions: the delivery comes from the clip's mood.",
        "env": "qwen", "worker": "qwen_worker.py",
        "model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        "design_model": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
        "capabilities": {"design", "clone"},
        # Characters of text one call may carry on 8 GB. Cloning carries the
        # reference clip with every line, so it fills memory sooner.
        "batch_chars": 320,
    },
}


def uses_instructions(engine: str) -> bool:
    """Whether a line's direction changes what this engine produces. Base
    cloning ignores instructions, so editing a direction must not make its
    takes out of date."""
    return "instruct" in ENGINES.get(engine, {}).get("capabilities", ())
