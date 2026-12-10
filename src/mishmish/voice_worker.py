"""Records and transcribes speech. Runs inside the voice environment (~/.mishmish-voice/env), never inside mishmish.

mishmish starts it as `<voice python> -I voice_worker.py COMMAND …` and reads one JSON object per line from its stdout.
It imports nothing from mishmish, so the heavy packages (faster-whisper, sounddevice) stay out of mishmish's own install
and survive `mishmish update`.

    probe                                   {"event": "probe", "cuda": 1}
    transcribe FILE --model M --device D --compute C --models DIR [--language L]
                                            {"event": "loading"} … {"event": "text", "text": "…", "language": "fr", "seconds": 4.2}
    record OUT.wav [--max-seconds N]        {"event": "listening"} … {"event": "recorded", "seconds": 3.1}
                                            stops at a line (or end of input) on stdin, or after N seconds

Anything that goes wrong is {"event": "error", "message": "…"} and exit code 1.
"""

from __future__ import annotations

import argparse
import json
import os
import sys
import threading
import time
import wave

RATE = 16000  # what Whisper wants: 16 kHz mono


def emit(event: str, **data) -> None:
    sys.stdout.write(json.dumps({"event": event, **data}, ensure_ascii=False) + "\n")
    sys.stdout.flush()


def _gpu_libraries() -> None:
    """The CUDA libraries pip installs (nvidia-cublas-cu12, nvidia-cudnn-cu12) aren't on any search path by themselves."""
    for folder in filter(None, os.environ.get("MISHMISH_VOICE_DLL_DIRS", "").split(os.pathsep)):
        if os.path.isdir(folder) and hasattr(os, "add_dll_directory"):
            try:
                os.add_dll_directory(folder)
            except OSError:
                pass


def _av_compat() -> None:
    """faster-whisper (1.2.1 at least) passes metadata_errors= to av.open, which PyAV 15+ no longer accepts."""
    try:
        import av
    except ImportError:
        return
    original = av.open
    if getattr(original, "_mishmish", False):
        return

    def open_(*args, **kwargs):
        try:
            return original(*args, **kwargs)
        except TypeError as e:
            if "metadata_errors" not in str(e):
                raise
            kwargs.pop("metadata_errors", None)
            return original(*args, **kwargs)

    open_._mishmish = True
    av.open = open_


def probe(_args) -> int:
    try:
        import ctranslate2

        count = ctranslate2.get_cuda_device_count()
    except Exception:
        count = 0
    emit("probe", cuda=int(count))
    return 0


def _load(model: str, device: str, compute: str, models: str):
    from faster_whisper import WhisperModel

    return WhisperModel(model, device=device, compute_type=compute, download_root=models)


def transcribe(args) -> int:
    _gpu_libraries()
    _av_compat()
    emit("loading", model=args.model, device=args.device)
    started = time.monotonic()
    device, compute = args.device, args.compute
    try:
        model = _load(args.model, device, compute, args.models)
    except Exception as e:
        if device == "cpu":
            raise
        emit("fallback", message=f"{type(e).__name__}: {e}"[:300])  # the graphics card didn't work: use the processor
        device, compute = "cpu", "int8"
        model = _load(args.model, device, compute, args.models)
    try:
        segments, info = model.transcribe(args.file, language=args.language or None, vad_filter=True, beam_size=5)
        text = " ".join(s.text.strip() for s in segments).strip()
    except Exception as e:
        if device == "cpu":
            raise
        emit("fallback", message=f"{type(e).__name__}: {e}"[:300])  # e.g. cuDNN missing only shows up here
        model = _load(args.model, "cpu", "int8", args.models)
        device = "cpu"
        segments, info = model.transcribe(args.file, language=args.language or None, vad_filter=True, beam_size=5)
        text = " ".join(s.text.strip() for s in segments).strip()
    emit("text", text=text, language=getattr(info, "language", "") or "", duration=round(float(getattr(info, "duration", 0) or 0), 1),
         seconds=round(time.monotonic() - started, 1), device=device)
    return 0


def _open_microphone(sd, callback):
    """The default microphone at 16 kHz, else at its own rate, else the other inputs. (stream, rate, name, problem)."""
    try:
        default = sd.query_devices(kind="input")
        inputs = [i for i, d in enumerate(sd.query_devices()) if d.get("max_input_channels", 0) > 0 and i != default.get("index")]
    except Exception as e:
        return None, 0, "", str(e)[:200]
    tries = [(None, RATE), (None, int(default.get("default_samplerate") or 0))]
    for index in inputs[:8]:
        try:
            tries.append((index, int(sd.query_devices(index).get("default_samplerate") or 0)))
        except Exception:
            continue
    problem = ""
    for device, rate in tries:
        if not rate:
            continue
        stream = None
        try:
            stream = sd.InputStream(device=device, samplerate=rate, channels=1, dtype="int16", callback=callback)
            stream.start()
            name = sd.query_devices(device if device is not None else default["index"]).get("name", "")
            return stream, rate, str(name), ""
        except Exception as e:
            problem = problem or str(e)[:200]
            if stream is not None:
                try:
                    stream.close()
                except Exception:
                    pass
    return None, 0, "", problem or "no input device"


def record(args) -> int:
    import numpy as np
    import sounddevice as sd

    chunks: list = []
    stop = threading.Event()

    def on_audio(data, frames, when, status) -> None:
        chunks.append(data.copy())

    def wait_for_enter() -> None:
        try:
            sys.stdin.readline()
        finally:
            stop.set()

    stream, rate, name, problem = _open_microphone(sd, on_audio)
    if stream is None:
        emit("error", message=f"No microphone I can use ({problem}). Check one is plugged in and that this computer lets "
                              "programs use it (Windows: Settings › Privacy › Microphone; macOS: System Settings › Privacy › "
                              "Microphone, for your terminal).")
        return 1
    threading.Thread(target=wait_for_enter, daemon=True).start()
    try:
        emit("listening", device=name)
        stop.wait(args.max_seconds)
    finally:
        stream.stop()
        stream.close()
    audio = np.concatenate(chunks)[:, 0] if chunks else np.zeros(0, dtype="int16")
    if rate != RATE and len(audio):  # the microphone only does its own rate: bring it to Whisper's
        positions = np.linspace(0, len(audio) - 1, int(len(audio) * RATE / rate))
        audio = np.interp(positions, np.arange(len(audio)), audio.astype("float32")).astype("int16")
    with wave.open(args.out, "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(RATE)
        out.writeframes(audio.tobytes())
    emit("recorded", seconds=round(len(audio) / RATE, 1), peak=int(np.abs(audio.astype("int32")).max()) if len(audio) else 0)
    return 0


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(prog="voice_worker")
    sub = parser.add_subparsers(dest="command", required=True)
    sub.add_parser("probe").set_defaults(func=probe)
    t = sub.add_parser("transcribe")
    t.add_argument("file")
    t.add_argument("--model", default="small")
    t.add_argument("--device", default="cpu")
    t.add_argument("--compute", default="int8")
    t.add_argument("--models", required=True)
    t.add_argument("--language", default="")
    t.set_defaults(func=transcribe)
    r = sub.add_parser("record")
    r.add_argument("out")
    r.add_argument("--max-seconds", type=float, default=300)
    r.set_defaults(func=record)
    args = parser.parse_args(argv)
    try:
        return args.func(args)
    except Exception as e:
        emit("error", message=f"{type(e).__name__}: {e}"[:500])
        return 1


if __name__ == "__main__":
    sys.exit(main())
