"""What each engine can do: the facts the rest of the app reasons with, and
which environment and worker script run it."""

ENGINES = {
    "qwen_clone": {
        "label": "Qwen3-TTS clone",
        "summary": "Clones the reference clip. The most consistent voice; ignores directions.",
        "env": "qwen", "worker": "qwen_worker.py",
        "model": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
        "design_model": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
        "capabilities": {"design", "clone"},
        # Characters of text one call may carry on 8 GB. Cloning carries the
        # reference clip with every line, so it fills memory sooner.
        "batch_chars": 320,
    },
    "qwen_customvoice_xvec": {
        "label": "Qwen3-TTS CustomVoice with the voice transplanted (experimental)",
        "summary": "Speaks with the reference clip's voice and follows each line's direction.",
        "env": "qwen", "worker": "qwen_worker.py",
        "model": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
        "capabilities": {"clone", "instruct"},
        "batch_chars": 640,
    },
}


def uses_instructions(engine: str) -> bool:
    """Whether a line's direction changes what this engine produces. Base
    cloning ignores instructions, so editing a direction must not make its
    takes out of date."""
    return "instruct" in ENGINES.get(engine, {}).get("capabilities", ())
