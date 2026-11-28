"""Qwen3-TTS worker. Runs in the Qwen environment, not the app's.

This file is started by path with the engine environment's Python, so it must
not import anything from the app. It reads one JSON command per line on stdin
and writes one JSON reply per line on stdout:

  {"cmd": "design", "description", "text", "language", "out"}
  {"cmd": "prepare", "engine", "ref_clip", "out"}         speaker vector for the xvec engine
  {"cmd": "synth", "engine", "voice": {"key", "ref_clip", "ref_text", "xvec"},
   "text", "instruction", "language", "out"}
  {"cmd": "synth_batch", "engine", "language", "items": [{"voice", "text", "instruction", "out"}]}
                       several lines in one call, which is about three times faster
  {"cmd": "unload"}    free the GPU but stay alive
  {"cmd": "status"}

Replies are {"ok": true, ...} or {"ok": false, "error": "..."}, and every
reply carries "loaded": the model now on the GPU, or null.

Only one model is ever loaded: 8 GB of VRAM holds a single 1.7B model, and a
second one silently spills into system RAM and slows generation to a crawl.
"""
import gc
import json
import os
import sys
import time
import traceback

MODELS = {
    "design": "Qwen/Qwen3-TTS-12Hz-1.7B-VoiceDesign",
    "base": "Qwen/Qwen3-TTS-12Hz-1.7B-Base",
    "custom": "Qwen/Qwen3-TTS-12Hz-1.7B-CustomVoice",
}

# Libraries print to stdout as they load; keep the reply channel to ourselves.
_reply = os.fdopen(os.dup(sys.stdout.fileno()), "w", encoding="utf-8", newline="\n")
os.dup2(sys.stderr.fileno(), sys.stdout.fileno())
sys.stdout = sys.stderr


class Worker:
    def __init__(self):
        self.model = None
        self.loaded = None          # key into MODELS
        self.prompts = {}           # voice key -> clone prompt, for the loaded Base model
        self.xvecs = {}             # path -> tensor
        self.load_seconds = 0.0     # time spent loading models during the current command

    def ensure(self, which):
        if self.loaded == which:
            return self.model
        self.unload()
        started = time.time()
        import torch
        from qwen_tts import Qwen3TTSModel
        self.model = Qwen3TTSModel.from_pretrained(MODELS[which], device_map="cuda:0", dtype=torch.bfloat16)
        self.loaded = which
        self.load_seconds += time.time() - started
        return self.model

    def unload(self):
        if self.model is None:
            return
        import torch
        # Every reference has to go before the memory is really released.
        self.model = None
        self.loaded = None
        self.prompts.clear()
        gc.collect()
        torch.cuda.empty_cache()

    def write(self, path, wav, sr):
        import soundfile as sf
        os.makedirs(os.path.dirname(path), exist_ok=True)
        sf.write(path, wav, sr)
        return {"duration": len(wav) / sr, "sample_rate": sr}

    def design(self, c):
        model = self.ensure("design")
        wavs, sr = model.generate_voice_design(text=c["text"], language=c.get("language", "English"),
                                               instruct=c["description"])
        return self.write(c["out"], wavs[0], sr)

    def prepare(self, c):
        """Extract a speaker vector with Base, for CustomVoice to speak with."""
        import torch
        base = self.ensure("base")
        item = base.create_voice_clone_prompt(ref_audio=c["ref_clip"], x_vector_only_mode=True)[0]
        os.makedirs(os.path.dirname(c["out"]), exist_ok=True)
        torch.save(item.ref_spk_embedding.detach().float().cpu(), c["out"])
        return {}

    def synth(self, c):
        item = {k: c.get(k) for k in ("voice", "text", "instruction", "out")}
        return self.synth_batch({"engine": c["engine"], "language": c.get("language"), "items": [item]})["clips"][0]

    def synth_batch(self, c):
        """Speak several lines in one call. Each has its own voice, words and
        direction; the engine works on them side by side."""
        items, language = c["items"], c.get("language") or "English"
        if c["engine"] == "qwen_clone":
            model = self.ensure("base")
            prompts = []
            for item in items:
                voice = item["voice"]
                if voice["key"] not in self.prompts:
                    self.prompts[voice["key"]] = model.create_voice_clone_prompt(
                        ref_audio=voice["ref_clip"], ref_text=voice["ref_text"])[0]
                prompts.append(self.prompts[voice["key"]])
            wavs, sr = model.generate_voice_clone(text=[i["text"] for i in items], language=[language] * len(items),
                                                  voice_clone_prompt=prompts)
        elif c["engine"] == "qwen_customvoice_xvec":
            import torch
            cv = self.ensure("custom")
            xvecs = []
            for item in items:
                path = item["voice"]["xvec"]
                if path not in self.xvecs:
                    self.xvecs[path] = torch.load(path)
                xvecs.append(self.xvecs[path].to(cv.model.talker.dtype))
            wavs, sr = self.with_xvec(cv, [i["text"] for i in items], xvecs,
                                      [i.get("instruction") for i in items], language)
        else:
            raise ValueError("unknown engine " + c["engine"])
        return {"clips": [self.write(item["out"], wav, sr) for item, wav in zip(items, wavs)]}

    @staticmethod
    def with_xvec(cv, texts, xvecs, instructs, language):
        """CustomVoice generation with transplanted speaker vectors, through
        the low-level generate (the public API only takes built-in speakers).
        A line with no direction passes None for its instruction."""
        inner, n = cv.model, len(texts)
        prompt = {"ref_code": [None] * n, "ref_spk_embedding": list(xvecs),
                  "x_vector_only_mode": [True] * n, "icl_mode": [False] * n}
        input_ids = cv._tokenize_texts([cv._build_assistant_text(t) for t in texts])
        instruct_ids = [cv._tokenize_texts([cv._build_instruct_text(i)])[0] if i else None for i in instructs]
        codes, _ = inner.generate(input_ids=input_ids, instruct_ids=instruct_ids, voice_clone_prompt=prompt,
                                  languages=[language] * n, non_streaming_mode=True, **cv._merge_generate_kwargs())
        return inner.speech_tokenizer.decode([{"audio_codes": c} for c in codes])

    def status(self, _c):
        out = {"loaded": MODELS.get(self.loaded)}
        if self.model is not None:
            import torch
            out["vram_allocated_gb"] = round(torch.cuda.memory_allocated() / 2**30, 2)
        return out


def main():
    worker = Worker()
    handlers = {"design": worker.design, "prepare": worker.prepare, "synth": worker.synth,
                "synth_batch": worker.synth_batch,
                "status": worker.status, "unload": lambda c: worker.unload() or {}}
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
            worker.load_seconds = 0.0
            reply = {"ok": True, **(handlers[cmd["cmd"]](cmd) or {})}
            if worker.load_seconds:
                reply["load_seconds"] = round(worker.load_seconds, 1)
        except Exception as exc:
            traceback.print_exc()
            reply = {"ok": False, "error": f"{type(exc).__name__}: {exc}"}
        reply["loaded"] = MODELS.get(worker.loaded)     # every reply says what is on the GPU
        _reply.write(json.dumps(reply) + "\n")
        _reply.flush()


if __name__ == "__main__":
    main()
