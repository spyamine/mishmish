"""Voice messages: hear what you said, show what was heard, then answer it.

Speech becomes text with Whisper, on this computer (faster-whisper), or with OpenAI's transcription API if you prefer.
Everything voice needs is kept once per computer, outside every project, so every mishmish shares it:

    ~/.mishmish-voice/           (or $MISHMISH_VOICE_HOME)
    ├── settings.json            engine, model, device, language (the choices `/voice …` makes)
    ├── env/                     a private Python with faster-whisper and sounddevice, kept out of mishmish's own install
    │                            so `mishmish update` can't remove it and mishmish stays light without it
    └── models/                  downloaded Whisper models, plus ready.json: the ones that have worked here

The model is picked for the device: an NVIDIA graphics card with room gets large-v3-turbo, a smaller card or a processor
with 8 cores or more gets small, anything else gets base. The first time, the person is told what is being downloaded,
how big it is, and what else they could use instead. `voice_worker.py` does the listening and transcribing inside env/.
"""

from __future__ import annotations

import glob
import json
import os
import platform
import shutil
import subprocess
import sys
import tempfile
import threading
import time
from dataclasses import dataclass, field
from pathlib import Path
from typing import Callable

from .compat import getenv

DEFAULT_HOME = "~/.mishmish-voice"
ENGINES = ("local", "openai", "off")
MODELS = {"tiny": 75, "base": 145, "small": 465, "medium": 1500, "large-v3-turbo": 1600, "large-v3": 3100}  # download, MB
DEVICES = ("auto", "cpu", "cuda")
DEFAULTS = {"engine": "local", "model": "auto", "device": "auto", "language": ""}
OPENAI_MODEL = "gpt-4o-mini-transcribe"
LOCAL_PACKAGES = ["faster-whisper>=1.1", "sounddevice>=0.4.6", "numpy"]
RECORD_PACKAGES = ["sounddevice>=0.4.6", "numpy"]  # the microphone, for /voice with the OpenAI engine
GPU_PACKAGES = ["nvidia-cublas-cu12", "nvidia-cudnn-cu12==9.*"]  # what faster-whisper needs on an NVIDIA card
GPU_LIBRARIES_MB = 1100
TIMEOUT = 1800  # seconds: a first download on a slow line plus a long message on a slow processor
QUIET_PEAK = 300  # loudest sample (of 32767) below which a recording is silence
WORKER = Path(__file__).with_name("voice_worker.py")

Say = Callable[[str], None]
Run = Callable[[list[str]], subprocess.CompletedProcess]
_setup_lock = threading.Lock()
_gpu_cache: list = []


class VoiceError(RuntimeError):
    pass


# ----------------------------------------------------------------------------- where things live
def home() -> Path:
    return Path(getenv("VOICE_HOME") or DEFAULT_HOME).expanduser()


def shown(path: Path) -> str:
    """A path as people read it: ~/.mishmish-voice/env rather than the whole home folder."""
    try:
        return "~/" + path.relative_to(Path.home()).as_posix()
    except ValueError:
        return str(path)


def env_dir() -> Path:
    return home() / "env"


def env_python() -> Path:
    return env_dir() / ("Scripts/python.exe" if os.name == "nt" else "bin/python")


def models_dir() -> Path:
    return home() / "models"


def settings() -> dict:
    try:
        saved = json.loads((home() / "settings.json").read_text(encoding="utf-8"))
    except (OSError, json.JSONDecodeError, UnicodeDecodeError):
        saved = {}
    return {**DEFAULTS, **(saved if isinstance(saved, dict) else {})}


def save_settings(changes: dict) -> dict:
    current = settings()
    current.update(changes)
    home().mkdir(parents=True, exist_ok=True)
    (home() / "settings.json").write_text(json.dumps(current, indent=1) + "\n", encoding="utf-8")
    return current


def enabled() -> bool:
    return settings()["engine"] != "off"


# ----------------------------------------------------------------------------- choosing for the device
@dataclass
class Plan:
    engine: str  # "local" or "openai"
    model: str  # Whisper model, or the OpenAI model
    device: str  # "cpu" or "cuda"
    compute: str  # "int8" on a processor, "float16" on a graphics card
    hardware: str  # what was found, in words
    chosen: bool = False  # True when you picked the model yourself, rather than "auto"
    packages: list[str] = field(default_factory=list)

    @property
    def download_mb(self) -> int:
        return MODELS.get(self.model, 0) if self.engine == "local" else 0

    @property
    def where(self) -> str:
        return f"your graphics card ({self.hardware})" if self.device == "cuda" else f"your processor ({self.hardware})"


def detect_gpu(run: Callable[..., subprocess.CompletedProcess] = subprocess.run) -> tuple[str, int] | None:
    """An NVIDIA card and its memory in MB, from nvidia-smi. Apple and AMD chips aren't used by faster-whisper."""
    if not shutil.which("nvidia-smi"):
        return None
    try:
        out = run(["nvidia-smi", "--query-gpu=name,memory.total", "--format=csv,noheader,nounits"],
                  capture_output=True, text=True, timeout=15).stdout
        name, memory = out.strip().splitlines()[0].rsplit(",", 1)
        return name.strip(), int(float(memory))
    except (OSError, subprocess.SubprocessError, ValueError, IndexError):
        return None


def _gpu() -> tuple[str, int] | None:
    if not _gpu_cache:
        _gpu_cache.append(detect_gpu())
    return _gpu_cache[0]


def choose(conf: dict, gpu: tuple[str, int] | None, cores: int, system: str = platform.system()) -> Plan:
    """What to run, from the settings and the hardware. Pure, so it's easy to test."""
    if conf.get("engine") == "openai":
        return Plan("openai", OPENAI_MODEL, "cpu", "", "OpenAI's servers", True, list(RECORD_PACKAGES))
    device = conf.get("device") if conf.get("device") in ("cpu", "cuda") else "auto"
    usable_gpu = gpu if (gpu and system != "Darwin" and not conf.get("gpu_failed")) else None
    if device == "auto":
        device = "cuda" if usable_gpu and usable_gpu[1] >= 2000 else "cpu"
    if device == "cuda" and not gpu:
        device = "cpu"  # you asked for the card, but there's none to use
    if device == "cuda":
        name, memory = gpu
        hardware = f"{name}, {round(memory / 1024)} GB"
        model = "large-v3-turbo" if memory >= 5000 else "small"
    else:
        hardware = f"{cores} cores"
        model = "small" if cores >= 8 else "base"
    chosen = conf.get("model") in MODELS
    if chosen:
        model = conf["model"]
    packages = list(LOCAL_PACKAGES) + (GPU_PACKAGES if device == "cuda" else [])
    return Plan("local", model, device, "float16" if device == "cuda" else "int8", hardware, chosen, packages)


def plan() -> Plan:
    return choose(settings(), _gpu(), os.cpu_count() or 2)


# ----------------------------------------------------------------------------- is it ready?
def _env_marker() -> Path:
    return env_dir() / "mishmish-voice.json"


def installed_packages() -> list[str]:
    try:
        return list(json.loads(_env_marker().read_text(encoding="utf-8")).get("packages") or [])
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, AttributeError):
        return []


def env_ready(p: Plan) -> bool:
    return env_python().is_file() and set(p.packages) <= set(installed_packages())


def _ready_models() -> list[str]:
    try:
        return list(json.loads((models_dir() / "ready.json").read_text(encoding="utf-8")).get("models") or [])
    except (OSError, json.JSONDecodeError, UnicodeDecodeError, AttributeError):
        return []


def model_ready(model: str) -> bool:
    return model in _ready_models()


def _mark_model_ready(model: str) -> None:
    models_dir().mkdir(parents=True, exist_ok=True)
    found = sorted({*_ready_models(), model})
    (models_dir() / "ready.json").write_text(json.dumps({"models": found}) + "\n", encoding="utf-8")


def is_ready(p: Plan | None = None) -> bool:
    """Nothing left to install or download: transcribing now costs nothing but time."""
    p = p or plan()
    return env_ready(p) and (p.engine == "openai" or model_ready(p.model))


def openai_key(ws=None) -> str | None:
    if ws is not None:
        return ws.credential("openai_api_key")
    return os.environ.get("OPENAI_API_KEY") or None


# ----------------------------------------------------------------------------- what to tell people
def first_time_message(p: Plan, ws=None) -> str:
    if p.engine == "openai":
        return ("🎙 Getting the microphone ready (a few MB, once for this computer). OpenAI's servers do the transcribing, "
                "with your OpenAI API key.")
    extra = f", plus about {GPU_LIBRARIES_MB // 1000} GB of NVIDIA libraries" if p.device == "cuda" else ""
    others = []
    if MODELS.get(p.model, 0) > MODELS["base"]:
        others.append("/voice model base (smaller and faster, a little less accurate)")
    elif p.model != "small":
        others.append("/voice model small (more accurate, about 465 MB)")
    others.append("/voice engine openai (nothing to download: OpenAI transcribes it with your API key, paid per minute"
                  + (")" if openai_key(ws) else "; needs an OpenAI API key)"))
    others.append("/voice off")
    return (f"🎙 First voice message on this computer, so I'm downloading Whisper to understand speech.\n"
            f"   Model: {p.model}, about {p.download_mb} MB{extra}, running on {p.where}. "
            f"It downloads once, and every project on this computer shares it.\n"
            f"   Other choices: {'; '.join(others)}.")


def status_lines(ws=None) -> list[str]:
    conf, p = settings(), plan()
    if conf["engine"] == "off":
        return ["Voice is off. /voice on (or `mishmish voice on`) turns it back on.", disk_line()]
    if p.engine == "openai":
        lines = [f"Engine: OpenAI ({OPENAI_MODEL}), with your API key" + ("" if openai_key(ws) else " (✗ no OpenAI API key found)")]
    else:
        how = "you chose it" if p.chosen else "picked for this computer"
        lines = [f"Engine: Whisper on this computer · model {p.model} ({how}) · on {p.where}"]
    if is_ready(p):
        lines.append("Ready: yes")
    else:
        size = f"about {p.download_mb + (GPU_LIBRARIES_MB if p.device == 'cuda' else 0) + 60} MB" if p.engine == "local" else "a few MB"
        lines.append(f"Ready: not yet. The first voice message downloads it ({size}), or `mishmish voice setup` does it now.")
    lines.append(f"Language: {conf['language'] or 'recognised automatically'}")
    lines.append(disk_line())
    return lines


# ----------------------------------------------------------------------------- freeing the space
def size_text(size: int) -> str:
    if size >= 1024 ** 3:
        return f"{size / 1024 ** 3:.1f} GB"
    return f"{max(1, round(size / 1024 ** 2))} MB" if size else "nothing"


def _size(path: Path) -> int:
    if path.is_symlink() or path.is_file():
        try:
            return path.lstat().st_size
        except OSError:
            return 0
    total = 0
    for root, _, files in os.walk(path):  # os.walk doesn't follow links to folders
        for name in files:
            try:
                total += os.lstat(os.path.join(root, name)).st_size
            except OSError:
                pass
    return total


def _model_entries() -> list[Path]:
    """Only what voice put in models/: the downloads (models--…), their locks and ready.json. Nothing else in the folder,
    in case $MISHMISH_VOICE_HOME points somewhere shared."""
    folder = models_dir()
    if not folder.is_dir():
        return []
    return [p for p in folder.iterdir() if p.name.startswith("models--") or p.name in (".locks", "ready.json", "CACHEDIR.TAG")]


def _env_is_ours() -> bool:
    return (env_dir() / "pyvenv.cfg").is_file()  # a Python environment, not some other folder that happens to be called env


def disk_usage() -> dict:
    """Bytes voice uses on this computer: the downloaded models and its private Python."""
    models = sum(_size(p) for p in _model_entries())
    env = _size(env_dir()) if _env_is_ours() else 0
    return {"models": models, "env": env, "total": models + env}


def disk_line() -> str:
    used = disk_usage()
    if not used["total"]:
        return f"On disk: nothing yet (it would go in {shown(home())}, shared by every project)"
    parts = ", ".join(f"{label} {size_text(used[key])}" for key, label in (("models", "models"), ("env", "its Python")) if used[key])
    return f"On disk: {size_text(used['total'])} in {shown(home())} ({parts}). /voice remove frees it."


def _delete(path: Path, problems: list[str]) -> None:
    def failed(function, name, error) -> None:
        problems.append(str(name))

    try:
        if path.is_dir() and not path.is_symlink():
            shutil.rmtree(path, **({"onexc": failed} if sys.version_info >= (3, 12) else {"onerror": failed}))
        else:
            path.unlink()
    except OSError:
        problems.append(str(path))


def remove(what: str) -> tuple[int, list[str]]:
    """Delete the models ("models") or the models and the private Python ("all"). Returns (bytes freed, what couldn't go).
    Settings stay, so a voice that's off stays off. The next voice message downloads again what it needs."""
    if what not in ("models", "all"):
        raise VoiceError("Say models (the downloaded Whisper models) or all (the models and voice's own Python).")
    with _setup_lock:  # never in the middle of an install
        before = disk_usage()
        problems: list[str] = []
        for entry in _model_entries():
            _delete(entry, problems)
        if what == "all" and _env_is_ours():
            _delete(_env_marker(), problems)  # first, so a half-deleted environment never counts as ready
            _delete(env_dir(), problems)
        freed = before["total"] - disk_usage()["total"]
    return max(freed, 0), problems


def removal_text(what: str = "") -> str:
    """`/voice remove [models|all]`: without a word, what there is to free; with one, free it."""
    used = disk_usage()
    if not what:
        if not used["total"]:
            return "Voice takes no space on this computer yet."
        return (f"Voice uses {size_text(used['total'])} on this computer, shared by every project:\n"
                f"  /voice remove models   deletes the Whisper models ({size_text(used['models'])})\n"
                f"  /voice remove all      also deletes voice's own Python ({size_text(used['total'])} in all)\n"
                "The next voice message downloads what it needs again. /voice off first stops that.")
    try:
        freed, problems = remove(what)
    except VoiceError as e:
        return str(e)
    text = f"Freed {size_text(freed)}." if freed else "There was nothing to delete."
    if problems:
        text += (f" {len(problems)} file(s) are in use and stayed (a voice message being transcribed?). "
                 "Try again when it's done.")
    if settings()["engine"] != "off":
        text += " The next voice message downloads what it needs again; /voice off stops that."
    return text


# ----------------------------------------------------------------------------- setting up
def _run_quietly(command: list[str]) -> subprocess.CompletedProcess:
    try:
        return subprocess.run(command, capture_output=True, text=True, errors="replace", timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        return subprocess.CompletedProcess(command, 1, "", "it took too long, so I stopped it")
    except OSError as e:
        return subprocess.CompletedProcess(command, 1, "", str(e))


def _tail(proc: subprocess.CompletedProcess) -> str:
    text = ((proc.stdout or "") + (proc.stderr or "")).strip().splitlines()
    return " / ".join(text[-3:])[-400:]


def _create_env(say: Say, run: Run, python: str | None = None) -> None:
    uv = shutil.which("uv")
    if env_python().is_file():
        return
    say(f"   Making a private Python for voice in {shown(env_dir())}…")
    command = ([uv, "venv", "--python", python or sys.executable, str(env_dir())] if uv
               else [sys.executable, "-m", "venv", str(env_dir())])
    proc = run(command)
    if proc.returncode != 0 or not env_python().is_file():
        raise VoiceError(f"I couldn't make the voice environment: {_tail(proc)}")


def _install(packages: list[str], run: Run) -> subprocess.CompletedProcess:
    uv = shutil.which("uv")
    if uv:
        return run([uv, "pip", "install", "--python", str(env_python()), *packages])
    return run([str(env_python()), "-m", "pip", "install", "--disable-pip-version-check", "--quiet", *packages])


def ensure(p: Plan, say: Say = print, run: Run | None = None) -> Plan:
    """Install what this plan needs (once). A graphics card whose libraries won't install falls back to the processor."""
    run = run or _run_quietly
    with _setup_lock:
        if env_ready(p):
            return p
        home().mkdir(parents=True, exist_ok=True)
        _create_env(say, run)
        missing = [pkg for pkg in p.packages if pkg not in installed_packages()]
        say("   Installing " + ", ".join(pkg.split(">")[0].split("=")[0] for pkg in missing) + "…")
        proc = _install(missing, run)
        if proc.returncode != 0 and p.device == "cuda":
            say("   The NVIDIA libraries didn't install, so I'll use the processor instead.")
            save_settings({"gpu_failed": True})
            p = plan()
            missing = [pkg for pkg in p.packages if pkg not in installed_packages()]
            proc = _install(missing, run)
        if proc.returncode != 0 and shutil.which("uv") and sys.version_info >= (3, 13) and not installed_packages():
            say("   Those packages may not support this Python yet, so I'm trying again with Python 3.12…")
            shutil.rmtree(env_dir(), ignore_errors=True)  # only voice's own environment, which has nothing in it yet
            _create_env(say, run, python="3.12")
            missing = list(p.packages)
            proc = _install(missing, run)
        if proc.returncode != 0:
            raise VoiceError(f"Installing the voice packages failed: {_tail(proc)}")
        _env_marker().write_text(json.dumps({"packages": sorted({*installed_packages(), *missing})}) + "\n", encoding="utf-8")
        return p


def _gpu_library_dirs() -> list[str]:
    found = []
    for pattern in ("Lib/site-packages/nvidia/*/bin", "lib/python*/site-packages/nvidia/*/lib"):
        found += glob.glob(str(env_dir() / pattern))
    return sorted(found)


def _worker_env() -> dict:
    env = {**os.environ, "HF_HUB_DISABLE_PROGRESS_BARS": "1", "HF_HUB_DISABLE_TELEMETRY": "1", "PYTHONIOENCODING": "utf-8"}
    dirs = _gpu_library_dirs()
    if dirs:
        env["MISHMISH_VOICE_DLL_DIRS"] = os.pathsep.join(dirs)
        key = "PATH" if os.name == "nt" else "LD_LIBRARY_PATH"
        env[key] = os.pathsep.join([*dirs, env.get(key, "")]).rstrip(os.pathsep)
    return env


def _worker(*args: str) -> list[str]:
    return [str(env_python()), "-I", str(WORKER), *args]


def _events(lines) -> list[dict]:
    found = []
    for line in lines:
        try:
            event = json.loads(line)
        except (json.JSONDecodeError, TypeError):
            continue
        if isinstance(event, dict):
            found.append(event)
    return found


# ----------------------------------------------------------------------------- transcribing
@dataclass
class Heard:
    text: str
    language: str = ""
    duration: float = 0.0  # seconds of speech
    seconds: float = 0.0  # how long transcribing took
    engine: str = "local"


def prepare(say: Say = print, ws=None, run: Run | None = None) -> Plan:
    """Everything the first message would set up, now: the packages and, for Whisper, the model."""
    p = plan()
    if p.engine == "openai" and not openai_key(ws):
        raise VoiceError("The OpenAI engine needs an OpenAI API key (OPENAI_API_KEY, or a brain set up with one).")
    if not is_ready(p):
        say(first_time_message(p, ws))
    p = ensure(p, say, run)
    if p.engine == "local" and not model_ready(p.model):
        with tempfile.TemporaryDirectory() as folder:  # a moment of silence: loading the model downloads it
            silence = Path(folder) / "silence.wav"
            _write_silence(silence)
            _transcribe_local(silence, p, say)
    return p


def _write_silence(path: Path) -> None:
    import wave

    with wave.open(str(path), "wb") as out:
        out.setnchannels(1)
        out.setsampwidth(2)
        out.setframerate(16000)
        out.writeframes(b"\0\0" * 8000)


def transcribe(path: str | Path, ws=None, say: Say = print) -> Heard:
    """Speech in an audio file (ogg, mp3, wav, m4a…) as text. Sets voice up first if it never was, saying so."""
    conf = settings()
    if conf["engine"] == "off":
        raise VoiceError("Voice is off. /voice on turns it back on.")
    path = Path(path)
    if not path.is_file():
        raise VoiceError(f"There's no audio file at {path}.")
    p = plan()
    if p.engine == "openai":
        from . import presets

        if ws is not None and presets.private_now(ws):
            raise VoiceError("Private is on, so this recording wasn't sent to OpenAI. /voice engine local uses Whisper on this computer.")
        key = openai_key(ws)
        if not key:
            raise VoiceError("The OpenAI engine needs an OpenAI API key. /voice engine local uses Whisper on this computer.")
        return _transcribe_openai(path, key, conf["language"])
    if not env_ready(p):
        say(first_time_message(p, ws))
        p = ensure(p, say)
    elif not model_ready(p.model):
        say(f"⏬ Downloading the Whisper model {p.model} (about {p.download_mb} MB), once for every project on this computer…")
    return _transcribe_local(path, p, say, conf["language"])


def _transcribe_local(path: Path, p: Plan, say: Say, language: str = "") -> Heard:
    command = _worker("transcribe", str(path), "--model", p.model, "--device", p.device, "--compute", p.compute,
                      "--models", str(models_dir()), *(["--language", language] if language else []))
    try:
        proc = subprocess.run(command, capture_output=True, text=True, encoding="utf-8", errors="replace",
                              env=_worker_env(), timeout=TIMEOUT)
    except subprocess.TimeoutExpired:
        raise VoiceError("Transcribing took too long, so I stopped. A smaller model is faster: /voice model base.") from None
    except OSError as e:
        raise VoiceError(f"I couldn't start the voice helper: {e}") from None
    events = _events(proc.stdout.splitlines())
    if any(e.get("event") == "fallback" for e in events):
        save_settings({"gpu_failed": True})  # don't try the card again on every message
        say("   Your graphics card didn't work for this, so I used the processor (and will from now on).")
    for event in events:
        if event.get("event") == "error":
            raise VoiceError(event.get("message") or "the voice helper failed")
        if event.get("event") == "text":
            _mark_model_ready(p.model)
            return Heard(str(event.get("text") or ""), str(event.get("language") or ""), float(event.get("duration") or 0),
                         float(event.get("seconds") or 0), "local")
    raise VoiceError(f"The voice helper stopped without an answer: {_tail(proc) or 'no output'}")


def _transcribe_openai(path: Path, key: str, language: str = "") -> Heard:
    from openai import OpenAI

    started = time.monotonic()
    try:
        with path.open("rb") as audio:
            result = OpenAI(api_key=key).audio.transcriptions.create(
                model=OPENAI_MODEL, file=audio, **({"language": language} if language else {}))
    except Exception as e:
        raise VoiceError(f"OpenAI couldn't transcribe it: {type(e).__name__}: {e}"[:400]) from None
    return Heard((getattr(result, "text", "") or "").strip(), language, 0.0, round(time.monotonic() - started, 1), "openai")


# ----------------------------------------------------------------------------- the microphone
class Recorder:
    """Listens on this computer's microphone until stop(). One recording at a time, in a temporary WAV file."""

    def __init__(self, max_seconds: float = 300) -> None:
        self.max_seconds = max_seconds
        self.proc: subprocess.Popen | None = None
        self.path = Path(tempfile.gettempdir()) / f"mishmish-voice-{os.getpid()}-{int(time.time() * 1000)}.wav"
        self.device = ""

    def start(self) -> "Recorder":
        try:
            self.proc = subprocess.Popen(_worker("record", str(self.path), "--max-seconds", str(self.max_seconds)),
                                         stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
                                         text=True, encoding="utf-8", errors="replace", env=_worker_env())
        except OSError as e:
            raise VoiceError(f"I couldn't start listening: {e}") from None
        line = self.proc.stdout.readline()  # the first event: listening, or why not
        event = (_events([line]) or [{}])[0]
        if event.get("event") != "listening":
            self.cancel()
            raise VoiceError(event.get("message") or f"The microphone didn't start: {self.proc.stderr.read()[-300:] if self.proc.stderr else ''}")
        self.device = str(event.get("device") or "")
        return self

    def stop(self) -> Path:
        """Stop listening and return the recording. Silence is an error, so nobody answers a message that wasn't said."""
        if self.proc is None:
            raise VoiceError("Nothing is being recorded.")
        try:
            self.proc.stdin.write("\n")
            self.proc.stdin.close()
        except (OSError, ValueError):
            pass
        out, _ = self.proc.communicate(timeout=30)
        events = _events(out.splitlines())
        done = next((e for e in events if e.get("event") in ("recorded", "error")), {})
        if done.get("event") != "recorded":
            raise VoiceError(done.get("message") or "The recording didn't finish.")
        if float(done.get("seconds") or 0) < 0.3 or int(done.get("peak") or 0) < QUIET_PEAK:
            self.discard()
            raise VoiceError("I didn't hear anything. Check the microphone, and speak after the 🎙.")
        return self.path

    def cancel(self) -> None:
        if self.proc and self.proc.poll() is None:
            self.proc.kill()
            try:
                self.proc.wait(timeout=5)
            except subprocess.TimeoutExpired:
                pass
        self.discard()

    def discard(self) -> None:
        try:
            self.path.unlink()
        except OSError:
            pass


def get_ready_to_listen(ws=None, say: Say = print) -> Plan:
    """The microphone needs the voice environment even when OpenAI transcribes."""
    conf = settings()
    if conf["engine"] == "off":
        raise VoiceError("Voice is off. /voice on turns it back on.")
    p = plan()
    if p.engine == "openai" and not openai_key(ws):
        raise VoiceError("The OpenAI engine needs an OpenAI API key. /voice engine local uses Whisper on this computer.")
    if not env_ready(p):
        say(first_time_message(p, ws))
        p = ensure(p, say)
    return p


# ----------------------------------------------------------------------------- chats (Telegram, Discord)
def heard_line(text: str) -> str:
    return f"🎙 I heard: «{text}»" if text else "🎙 I couldn't make out any words in that."


def for_chat(path: str | Path, send: Say, ws=None) -> str | None:
    """A voice message in a chat: say what was heard (and the one-time setup), and return the text, or None."""
    if not enabled():
        return None
    try:
        heard = transcribe(path, ws, say=lambda text: send("\n".join(line.strip() for line in text.splitlines())))
    except VoiceError as e:
        send(f"🥀 I couldn't transcribe that voice message: {e}")
        return None
    except Exception as e:  # a chat must never die on a voice message
        send(f"🥀 I couldn't transcribe that voice message: {type(e).__name__}: {e}")
        return None
    send(heard_line(heard.text))
    return heard.text or None


def as_message(text: str) -> str:
    """What the brain reads: what was said, marked as speech, because a transcript can mishear a word."""
    return f"(voice message, transcribed) {text}"


# ----------------------------------------------------------------------------- a slow first download, under a time limit
ENV_DISK_MB = 260  # voice's own Python, installed (measured on Windows, processor only)
GPU_ENV_DISK_MB = 2600  # the NVIDIA libraries, unpacked


def expected_bytes(p: Plan | None = None) -> int:
    """Roughly how big voice will be on disk once this plan is set up: the yardstick for "how far along is it?"."""
    p = p or plan()
    mb = 0
    if not env_ready(p):
        mb += (ENV_DISK_MB + (GPU_ENV_DISK_MB if p.device == "cuda" else 0)) if p.engine == "local" else 30
    if p.engine == "local" and not model_ready(p.model):
        mb += p.download_mb
    return disk_usage()["total"] + mb * 1024 ** 2


def needs_download(tool: str, args: dict | None) -> bool:
    """Is this tool call about to do voice's first-time setup? (Only that can take minutes.)"""
    if isinstance(args, str):
        try:
            args = json.loads(args)
        except json.JSONDecodeError:
            args = {}
    args = args if isinstance(args, dict) else {}
    tool = tool.rsplit("__", 1)[-1]  # mcp__mishmish__manage_voice, as some brains name it
    if tool == "transcribe_audio" or (tool == "manage_voice" and args.get("action") == "setup"):
        return enabled() and not is_ready()
    return False


class DownloadWatch:
    """Watches voice's setup grow on disk while a brain that stops waiting after `limit` seconds runs it (Codex). If it
    won't be done in time, it says so once, with what to do, so a step that times out isn't a mystery."""

    GRACE = 45  # seconds before judging: resolving packages and connecting say little about the speed
    EVERY = 10

    def __init__(self, limit: float, say: Say, brain: str = "your brain") -> None:
        self.limit, self.say, self.brain = limit, say, brain
        self.warned = False
        self._done = threading.Event()
        self._start_bytes = 0
        self._target = 0

    def start(self) -> "DownloadWatch":
        self._start_bytes = disk_usage()["total"]
        self._target = expected_bytes()
        started = time.monotonic()

        def watch() -> None:
            while not self._done.wait(self.EVERY) and not self.warned:
                message = self.check(time.monotonic() - started, disk_usage()["total"])
                if message:
                    self.warned = True
                    try:
                        self.say(message)
                    except Exception:
                        pass  # a message that can't be shown must never break the turn

        threading.Thread(target=watch, daemon=True, name="mishmish-voice-watch").start()
        return self

    def stop(self) -> None:
        self._done.set()

    def check(self, elapsed: float, done_bytes: int) -> str | None:
        """The warning, if at this speed the setup won't finish before the limit. None while it will (or too early)."""
        if self.warned or elapsed < self.GRACE:
            return None
        rate = max(done_bytes - self._start_bytes, 0) / elapsed
        remaining = max(self._target - done_bytes, 0)
        if not remaining:
            return None
        left = remaining / rate if rate > 0 else float("inf")
        if elapsed + left <= self.limit * 0.9:
            return None
        speed = f"{rate / 1024 ** 2:.1f} MB/s" if rate > 0 else "stalled"
        when = f"about {max(1, round(left / 60))} min left" if left != float("inf") else "no progress for a while"
        return (f"⏳ Voice is downloading slowly ({speed}, {size_text(done_bytes)} of about {size_text(self._target)}, {when}). "
                f"{self.brain} stops waiting for a step after {round(self.limit / 60)} min, so it may say the setup failed. "
                "What's downloaded so far is kept. To finish it, run `mishmish voice setup` in a terminal, or press "
                "“Download it now” on the dashboard's Voice card.")


# ----------------------------------------------------------------------------- the tool
def _transcribe_tool(ws, args: dict) -> str:
    path = ws.resolve(str(args.get("path") or ""))
    said: list[str] = []
    try:
        heard = transcribe(path, ws, say=said.append)
    except VoiceError as e:
        return f"Couldn't transcribe {path}: {e}"
    notes = "".join(f"[{line.strip()}]\n" for line in said)
    found = f"language {heard.language}, " if heard.language else ""
    return f"{notes}Transcript of {path.name} ({found}{heard.duration or '?'} s of audio):\n{heard.text or '(no words heard)'}"


MANAGE_ACTIONS = ("status", "setup", "remove_models", "remove_all", "set")
SET_WORDS = ("on", "off", "engine", "model", "language", "device")


def _manage_tool(ws, args: dict) -> str:
    action = str(args.get("action") or "status")
    if action == "status":
        return "\n".join(status_lines(ws)) + "\n\n" + removal_text("")
    if action == "setup":
        said: list[str] = []
        try:
            prepare(said.append, ws)
        except VoiceError as e:
            return "\n".join([*said, f"Setting up voice failed: {e}"])
        return "\n".join([*said, "Voice is ready. " + status_lines(ws)[0]])
    if action in ("remove_models", "remove_all"):
        return removal_text(action.split("_", 1)[1])
    if action == "set":
        word = str(args.get("setting") or "")
        if word not in SET_WORDS:
            return f"Give a setting: one of {', '.join(SET_WORDS)}."
        return change(word, str(args.get("value") or ""), ws)
    return f"Unknown action {action!r}: use one of {', '.join(MANAGE_ACTIONS)}."


def approval_reason(args: dict) -> str | None:
    """What manage_voice is about to do, for "ask before acting". Looking needs no OK; the rest touches every project."""
    action = str(args.get("action") or "status")
    if action == "status":
        return None
    if action == "setup":
        if is_ready():
            return None  # nothing left to do
        p = plan()
        size = p.download_mb + (GPU_LIBRARIES_MB if p.device == "cuda" else 0) + 60 if p.engine == "local" else 10
        return f"downloads speech-to-text to this computer (about {size} MB), for every project"
    if action in ("remove_models", "remove_all"):
        used = disk_usage()
        size = used["models"] if action == "remove_models" else used["total"]
        return f"deletes voice's downloads ({size_text(size)}), shared by every project on this computer"
    return "changes voice for every project on this computer"


def tool_list():
    from .tools import Tool, _schema

    return [Tool(
        "transcribe_audio",
        "Write down the speech in an audio or video file (voice notes, .ogg, .mp3, .wav, .m4a, .mp4) with Whisper. "
        "Voice messages from Telegram and Discord are already transcribed for you; use this for other recordings. "
        "The first use on a computer downloads the speech model (once, shared by every project).",
        _schema({"path": {"type": "string", "description": "the audio file, relative to your folder or absolute"}}, ["path"]),
        _transcribe_tool,
    ), Tool(
        "manage_voice",
        "Voice messages on this computer (Whisper), shared by every project. `status`: what it uses and the space it takes. "
        "`setup`: install and download it now (can take minutes). `remove_models`: delete the downloaded models; "
        "`remove_all`: also its own Python, to free disk space (the next voice message downloads again, unless voice is "
        "off). `set` with `setting` and `value`: on, off, model (auto, tiny, base, small, medium, large-v3-turbo, large-v3), "
        "language (auto, en, fr…), device (auto, cpu, cuda), engine (local, openai). Everything but status asks your human first.",
        _schema({
            "action": {"type": "string", "enum": list(MANAGE_ACTIONS)},
            "setting": {"type": "string", "enum": list(SET_WORDS), "description": "for set"},
            "value": {"type": "string", "description": "for set: the new value (empty for on/off)"},
        }, ["action"]),
        _manage_tool,
    )]


# ----------------------------------------------------------------------------- /voice and `mishmish voice`
SETTING_WORDS = ("on", "off", "engine", "model", "language", "device", "remove")


def change(word: str, value: str = "", ws=None) -> str:
    """One setting (or `remove`), from `/voice WORD VALUE` or `mishmish voice WORD VALUE`. Returns what to tell the person."""
    word, value = word.lower(), value.strip()
    if word == "remove":
        return removal_text(value.lower())
    if word == "off":
        current = settings()["engine"]
        save_settings({"engine": "off", **({"last_engine": current} if current != "off" else {})})
        return "Voice is off: voice messages stay files, and /voice won't listen. /voice on turns it back on."
    if word == "on":
        engine = settings().get("last_engine") or "local"
        save_settings({"engine": engine if engine in ("local", "openai") else "local"})
        return "Voice is on. " + status_lines(ws)[0]
    if word == "engine":
        if value not in ("local", "openai"):
            return "Say /voice engine local (Whisper on this computer) or /voice engine openai (OpenAI, with your API key)."
        if value == "openai" and not openai_key(ws):
            return "The OpenAI engine needs an OpenAI API key first (OPENAI_API_KEY, or a brain set up with one)."
        save_settings({"engine": value, "last_engine": value})
        return status_lines(ws)[0]
    if word == "model":
        if value not in ("auto", *MODELS):
            return f"Choose auto (picked for this computer) or one of: {', '.join(f'{m} ({mb} MB)' for m, mb in MODELS.items())}."
        save_settings({"model": value})
        p = plan()
        return f"Model: {p.model}" + ("" if model_ready(p.model) else f". It downloads (about {p.download_mb} MB) at the next voice message.")
    if word == "device":
        if value not in DEVICES:
            return "Say /voice device auto, cpu or cuda (an NVIDIA graphics card)."
        save_settings({"device": value, **({"gpu_failed": False} if value == "cuda" else {})})
        return status_lines(ws)[0]
    if word == "language":
        value = "" if value in ("", "auto") else value.lower()
        if value and not (2 <= len(value) <= 3 and value.isalpha()):
            return "Give a language code like en, fr or ar, or auto to recognise it."
        save_settings({"language": value})
        return f"Language: {value or 'recognised automatically'}."
    return "\n".join(status_lines(ws))


def chat_command(ws, text: str, shared: bool = False) -> str:
    """`/voice WORD [VALUE]`: settings, from any chat. `/voice` alone is handled by the channel (it listens, or explains).
    `shared`: somebody other than the owner can write there, and these settings count for every project on this computer."""
    parts = text.split(None, 2)
    word = parts[1] if len(parts) > 1 else "status"
    if shared and word.lower() not in ("status", "help"):
        return "Only the owner can change voice settings, on their computer or in a private chat with an account they linked."
    if word.lower() in SETTING_WORDS:
        return change(word, parts[2] if len(parts) > 2 else "", ws)
    if word.lower() not in ("status", "help"):
        return ("Try /voice status, on, off, engine local|openai, model auto|base|small…, language auto|fr|en…, "
                "device auto|cpu|cuda, remove [models|all].")
    return "\n".join(status_lines(ws))
