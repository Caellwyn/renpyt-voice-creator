"""Speech-to-text worker, for checking that a clip says the words it was given.

Started by path with the Whisper environment's Python; imports nothing from the
app. One JSON command per line on stdin, one JSON reply per line on stdout:

  {"cmd": "transcribe", "path", "model", "language"}  ->  {"ok": true, "text": "..."}
  {"cmd": "unload"}

It uses faster-whisper when that is installed (what `voicecreator setup`
installs), and otherwise Whisper through transformers, so an environment that
already has transformers and a cached Whisper model works without installing
anything. Model names are faster-whisper sizes ("small") or Hugging Face IDs
("openai/whisper-large-v2").
"""
import gc
import json
import os
import sys
import traceback

_reply = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
sys.stdout = sys.stderr

LANGUAGE_CODES = {"english": "en", "japanese": "ja", "chinese": "zh", "korean": "ko", "german": "de",
                  "french": "fr", "spanish": "es", "italian": "it", "portuguese": "pt", "russian": "ru"}


class Worker:
    def __init__(self):
        self.model = None
        self.name = None
        self.kind = None

    def ensure(self, name):
        if self.name == name:
            return
        self.unload()
        try:
            from faster_whisper import WhisperModel
            size = name.split("whisper-")[-1] if "/" in name else name
            try:
                self.model = WhisperModel(size, device="cuda", compute_type="float16")
            except Exception:
                self.model = WhisperModel(size, device="cpu", compute_type="int8")
            self.kind = "faster"
        except ImportError:
            import torch
            from transformers import pipeline
            hf = name if "/" in name else "openai/whisper-" + name
            cuda = torch.cuda.is_available()
            self.model = pipeline("automatic-speech-recognition", model=hf,
                                  torch_dtype=torch.float16 if cuda else torch.float32,
                                  device=0 if cuda else -1)
            self.kind = "transformers"
        self.name = name

    def unload(self):
        if self.model is None:
            return
        self.model = None
        self.name = None
        gc.collect()
        try:
            import torch
            torch.cuda.empty_cache()
        except ImportError:
            pass

    def transcribe(self, c):
        self.ensure(c.get("model") or "small")
        language = LANGUAGE_CODES.get((c.get("language") or "English").lower(), "en")
        if self.kind == "faster":
            segments, _ = self.model.transcribe(c["path"], language=language, beam_size=5)
            return {"text": " ".join(s.text.strip() for s in segments).strip()}
        import soundfile as sf
        samples, sr = sf.read(c["path"], dtype="float32", always_2d=False)
        if samples.ndim > 1:
            samples = samples.mean(axis=1)
        out = self.model({"raw": samples, "sampling_rate": sr},
                         generate_kwargs={"language": language, "task": "transcribe"})
        return {"text": out["text"].strip()}


def main():
    worker = Worker()
    handlers = {"transcribe": worker.transcribe, "unload": lambda c: worker.unload() or {}}
    _reply.write(json.dumps({"ok": True, "ready": True}) + "\n")
    _reply.flush()
    for line in sys.stdin:
        line = line.strip()
        if not line:
            continue
        try:
            cmd = json.loads(line)
            if cmd["cmd"] == "shutdown":
                break
            reply = {"ok": True, **(handlers[cmd["cmd"]](cmd) or {})}
        except Exception as exc:
            traceback.print_exc()
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        reply["loaded"] = worker.name
        _reply.write(json.dumps(reply) + "\n")
        _reply.flush()


if __name__ == "__main__":
    main()
