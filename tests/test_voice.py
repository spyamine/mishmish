"""Voice messages: choosing Whisper for the device, the one-time setup, and every channel, against fakes (no downloads)."""

import json
import subprocess
import sys
import types
from pathlib import Path

import pytest

from conftest import as_owner, link
from mishmish import safety, skills, voice, voice_worker
from mishmish.channels import terminal
from mishmish.channels.telegram_bot import TelegramBot
from mishmish.cli import main
from mishmish.tools import BUILTIN_TOOLS, ToolBox

from test_channels import FakeAgent, FakeTelegramAPI, _msg

REAL_BUILTINS = Path(skills.__file__).with_name("builtin_skills")


@pytest.fixture(autouse=True)
def _a_computer_with_eight_cores(monkeypatch):
    """The model depends on the cores (small from 8 up, base below), and a CI runner has fewer than a laptop."""
    monkeypatch.setattr(voice.os, "cpu_count", lambda: 8)


# ----------------------------------------------------------------------------- choosing for the device
@pytest.mark.parametrize("gpu, cores, system, model, device", [
    (("NVIDIA RTX 4070", 12282), 8, "Windows", "large-v3-turbo", "cuda"),
    (("NVIDIA GTX 1650", 4096), 8, "Linux", "small", "cuda"),
    (("NVIDIA GT 710", 1024), 12, "Windows", "small", "cpu"),  # too little memory to be worth it
    (None, 12, "Windows", "small", "cpu"),
    (None, 4, "Linux", "base", "cpu"),
    (("NVIDIA eGPU", 8000), 10, "Darwin", "small", "cpu"),  # faster-whisper can't use a card on a Mac
])
def test_the_model_is_picked_for_the_device(gpu, cores, system, model, device):
    p = voice.choose(dict(voice.DEFAULTS), gpu, cores, system)
    assert (p.model, p.device) == (model, device)
    assert p.compute == ("float16" if device == "cuda" else "int8")
    assert ("nvidia-cudnn-cu12==9.*" in p.packages) == (device == "cuda")
    assert "faster-whisper>=1.1" in p.packages and "sounddevice>=0.4.6" in p.packages


def test_choices_win_over_auto_and_a_failed_card_is_remembered():
    gpu = ("NVIDIA RTX 4070", 12282)
    assert voice.choose({**voice.DEFAULTS, "model": "tiny"}, gpu, 8, "Windows").model == "tiny"
    assert voice.choose({**voice.DEFAULTS, "device": "cpu"}, gpu, 8, "Windows").device == "cpu"
    assert voice.choose({**voice.DEFAULTS, "gpu_failed": True}, gpu, 8, "Windows").device == "cpu"
    assert voice.choose({**voice.DEFAULTS, "device": "cuda"}, None, 8, "Windows").device == "cpu"  # no card to use
    openai = voice.choose({**voice.DEFAULTS, "engine": "openai"}, gpu, 8, "Windows")
    assert openai.engine == "openai" and "faster-whisper>=1.1" not in openai.packages and openai.download_mb == 0


def test_the_first_time_message_says_what_downloads_and_the_alternatives():
    text = voice.first_time_message(voice.choose(dict(voice.DEFAULTS), None, 12, "Windows"))
    assert "Whisper" in text and "small" in text and "465 MB" in text and "processor (12 cores)" in text
    assert "/voice model base" in text and "/voice engine openai" in text and "/voice off" in text
    assert "needs an OpenAI API key" in text
    gpu = voice.first_time_message(voice.choose(dict(voice.DEFAULTS), ("NVIDIA RTX 4070", 12282), 12, "Windows"))
    assert "graphics card (NVIDIA RTX 4070, 12 GB)" in gpu and "NVIDIA libraries" in gpu


# ----------------------------------------------------------------------------- settings
def test_settings_from_any_chat(ws):
    assert "Engine: Whisper" in voice.chat_command(ws, "/voice")
    assert "Model: base" in voice.chat_command(ws, "/voice model base") and voice.settings()["model"] == "base"
    assert "Choose auto" in voice.chat_command(ws, "/voice model enormous") and voice.settings()["model"] == "base"
    assert "fr" in voice.chat_command(ws, "/voice language FR") and voice.settings()["language"] == "fr"
    assert "language code" in voice.chat_command(ws, "/voice language french!")
    assert voice.chat_command(ws, "/voice language auto") and voice.settings()["language"] == ""
    assert "needs an OpenAI API key" in voice.chat_command(ws, "/voice engine openai") and voice.settings()["engine"] == "local"
    ws.save_credentials(openai_api_key="sk-test")
    assert "OpenAI" in voice.chat_command(ws, "/voice engine openai") and voice.settings()["engine"] == "openai"
    voice.chat_command(ws, "/voice off")
    assert not voice.enabled() and "Voice is off" in voice.chat_command(ws, "/voice")
    voice.chat_command(ws, "/voice on")
    assert voice.settings()["engine"] == "openai"  # back to what it was, not the default


# ----------------------------------------------------------------------------- setting up (once per computer)
class FakeInstaller:
    def __init__(self, fail_gpu=False):
        self.commands, self.fail_gpu = [], fail_gpu

    def __call__(self, command):
        self.commands.append(command)
        if "venv" in command:
            voice.env_python().parent.mkdir(parents=True, exist_ok=True)
            voice.env_python().write_text("", encoding="utf-8")
        if self.fail_gpu and any("nvidia" in part for part in command):
            return subprocess.CompletedProcess(command, 1, "", "no matching distribution for nvidia-cudnn-cu12")
        return subprocess.CompletedProcess(command, 0, "", "")


def test_setup_makes_a_private_environment_once(monkeypatch):
    monkeypatch.setattr(voice, "_gpu_cache", [None])
    run, said = FakeInstaller(), []
    p = voice.ensure(voice.plan(), said.append, run)
    assert voice.env_ready(p) and len(run.commands) == 2  # make the environment, then install
    assert voice.env_dir().parent == voice.home()  # outside every project, shared by all of them
    assert any("faster-whisper>=1.1" in c for c in run.commands[1])
    voice.ensure(voice.plan(), said.append, run)
    assert len(run.commands) == 2  # already there: nothing runs


def test_a_graphics_card_whose_libraries_wont_install_falls_back_to_the_processor(monkeypatch):
    monkeypatch.setattr(voice, "_gpu_cache", [("NVIDIA RTX 4070", 12282)])
    # Pin the system: on a Mac the card is never used, so the fallback would never run.
    real_choose = voice.choose
    monkeypatch.setattr(voice, "choose", lambda conf, gpu, cores, system="Linux": real_choose(conf, gpu, cores, system))
    run, said = FakeInstaller(fail_gpu=True), []
    p = voice.ensure(voice.plan(), said.append, run)
    assert p.device == "cpu" and voice.settings()["gpu_failed"] is True
    assert any("processor instead" in line for line in said)
    assert voice.env_ready(p)


def _fake_worker(monkeypatch, events, calls=None):
    def run(command, **kwargs):
        if calls is not None:
            calls.append(command)
        return subprocess.CompletedProcess(command, 0, "\n".join(json.dumps(e) for e in events), "")

    monkeypatch.setattr(voice.subprocess, "run", run)


def _ready_env(monkeypatch, gpu=None):
    monkeypatch.setattr(voice, "_gpu_cache", [gpu])
    voice.ensure(voice.plan(), lambda line: None, FakeInstaller())


def test_the_first_voice_message_says_its_downloading_then_transcribes(monkeypatch, tmp_path):
    _ready_env(monkeypatch)
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"OggS")
    calls = []
    _fake_worker(monkeypatch, [{"event": "loading"}, {"event": "text", "text": "hello there", "language": "en", "duration": 1.5}], calls)
    said = []
    heard = voice.transcribe(audio, say=said.append)
    assert heard.text == "hello there" and heard.language == "en" and heard.engine == "local"
    assert any("Downloading the Whisper model small" in line for line in said)
    assert "--models" in calls[0] and str(voice.models_dir()) in calls[0] and "-I" in calls[0]
    assert voice.is_ready()
    said.clear()
    voice.transcribe(audio, say=said.append)
    assert not said  # the second time, nothing to announce


def test_a_card_that_fails_while_transcribing_is_not_tried_again(monkeypatch, tmp_path):
    _ready_env(monkeypatch, gpu=("NVIDIA RTX 4070", 12282))
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"OggS")
    _fake_worker(monkeypatch, [{"event": "fallback", "message": "cudnn missing"}, {"event": "text", "text": "hi"}])
    said = []
    assert voice.transcribe(audio, say=said.append).text == "hi"
    assert voice.settings()["gpu_failed"] is True and voice.plan().device == "cpu"
    assert any("processor" in line for line in said)


def test_worker_errors_become_plain_errors(monkeypatch, tmp_path):
    _ready_env(monkeypatch)
    audio = tmp_path / "voice.ogg"
    audio.write_bytes(b"OggS")
    _fake_worker(monkeypatch, [{"event": "error", "message": "RuntimeError: out of memory"}])
    with pytest.raises(voice.VoiceError, match="out of memory"):
        voice.transcribe(audio, say=lambda line: None)
    with pytest.raises(voice.VoiceError, match="no audio file"):
        voice.transcribe(tmp_path / "missing.ogg", say=lambda line: None)
    voice.save_settings({"engine": "off"})
    with pytest.raises(voice.VoiceError, match="Voice is off"):
        voice.transcribe(audio, say=lambda line: None)


def test_the_worker_copes_with_newer_pyav(monkeypatch):
    def strict_open(path, mode="r", **kwargs):
        if "metadata_errors" in kwargs:
            raise TypeError("open() got an unexpected keyword argument 'metadata_errors'")
        return ("opened", path)

    fake_av = types.SimpleNamespace(open=strict_open)
    monkeypatch.setitem(sys.modules, "av", fake_av)
    voice_worker._av_compat()
    assert fake_av.open("a.ogg", metadata_errors="ignore") == ("opened", "a.ogg")
    voice_worker._av_compat()  # twice is harmless
    assert fake_av.open("b.ogg") == ("opened", "b.ogg")


# ----------------------------------------------------------------------------- freeing the space
def _downloaded(monkeypatch):
    _ready_env(monkeypatch)
    (voice.env_dir() / "pyvenv.cfg").write_text("home = x", encoding="utf-8")
    (voice.env_dir() / "Lib").mkdir()
    (voice.env_dir() / "Lib" / "ctranslate2.dll").write_bytes(b"x" * 3_000_000)
    model = voice.models_dir() / "models--Systran--faster-whisper-small" / "snapshots"
    model.mkdir(parents=True)
    (model / "model.bin").write_bytes(b"x" * 5_000_000)
    voice._mark_model_ready("small")


def test_removing_shows_the_sizes_first_then_frees_them(ws, monkeypatch):
    _downloaded(monkeypatch)
    assert "On disk: 7.6 MB" in "\n".join(voice.status_lines(ws)) or "On disk: 8 MB" in "\n".join(voice.status_lines(ws))
    shown = voice.chat_command(ws, "/voice remove")
    assert "/voice remove models" in shown and "/voice remove all" in shown and voice.disk_usage()["models"]  # nothing deleted yet
    assert "Freed 5 MB" in voice.chat_command(ws, "/voice remove models") and "/voice off" in voice.chat_command(ws, "/voice remove")
    assert not voice.model_ready("small") and voice.env_ready(voice.plan())  # the Python is still there
    voice.save_settings({"engine": "off"})
    freed = voice.chat_command(ws, "/voice remove all")
    assert "Freed 3 MB" in freed and "downloads" not in freed  # voice is off: nothing will come back
    assert not voice.env_dir().exists() and not voice.is_ready() and voice.settings()["engine"] == "off"
    assert voice.chat_command(ws, "/voice remove") == "Voice takes no space on this computer yet."
    assert "Say models" in voice.chat_command(ws, "/voice remove everything")


def test_removing_never_touches_what_voice_didnt_make(monkeypatch, tmp_path):
    shared = tmp_path / "shared"
    monkeypatch.setenv("MISHMISH_VOICE_HOME", str(shared))
    (shared / "env").mkdir(parents=True)
    (shared / "env" / "notes.txt").write_text("someone else's", encoding="utf-8")  # no pyvenv.cfg: not voice's Python
    (shared / "models").mkdir()
    (shared / "models" / "my-model.bin").write_text("someone else's", encoding="utf-8")
    (shared / "models" / "models--Systran--faster-whisper-base").mkdir()
    voice.remove("all")
    assert (shared / "env" / "notes.txt").exists() and (shared / "models" / "my-model.bin").exists()
    assert not (shared / "models" / "models--Systran--faster-whisper-base").exists()


def test_mishmish_voice_remove(tmp_path, monkeypatch, capsys):
    _downloaded(monkeypatch)
    monkeypatch.chdir(tmp_path)
    assert main(["voice", "remove"]) == 0 and "deletes the Whisper models" in capsys.readouterr().out
    assert main(["voice", "remove", "all"]) == 0 and "Freed" in capsys.readouterr().out
    assert voice.disk_usage()["total"] == 0


# ----------------------------------------------------------------------------- the chat can do it too, asking first
def _careful(ws, monkeypatch, answer):
    asked = []
    ws.save_config({"safety": {"mode": "careful"}})
    as_owner(ws, approver=lambda request: asked.append(request) or answer)
    return asked


def test_the_chat_frees_the_space_after_asking(ws, monkeypatch):
    _downloaded(monkeypatch)
    asked = _careful(ws, monkeypatch, safety.ALLOW)
    status = ToolBox(ws).run("manage_voice", {"action": "status"}).content
    assert not asked and "deletes the Whisper models (5 MB)" in status  # looking needs no OK
    out = ToolBox(ws).run("manage_voice", {"action": "remove_all"}).content
    assert len(asked) == 1 and "deletes voice's downloads (8 MB), shared by every project" in asked[0].reason
    assert "Freed 8 MB" in out and voice.disk_usage()["total"] == 0


def test_a_no_leaves_the_files_alone(ws, monkeypatch):
    _downloaded(monkeypatch)
    asked = _careful(ws, monkeypatch, safety.DENY)
    result = ToolBox(ws).run("manage_voice", {"action": "remove_models"})
    assert asked and "did not approve" in result.content and voice.model_ready("small")


def test_the_chat_installs_and_changes_settings_after_asking(ws, monkeypatch):
    monkeypatch.setattr(voice, "_gpu_cache", [None])
    asked = _careful(ws, monkeypatch, safety.ALLOW)
    monkeypatch.setattr(voice, "prepare", lambda say, ws=None: say("🎙 First voice message…") or voice.plan())
    out = ToolBox(ws).run("manage_voice", {"action": "setup"}).content
    assert "downloads speech-to-text to this computer (about 525 MB)" in asked[0].reason and "Voice is ready" in out
    ToolBox(ws).run("manage_voice", {"action": "set", "setting": "model", "value": "base"})
    assert voice.settings()["model"] == "base" and "every project" in asked[1].reason
    assert "Give a setting" in ToolBox(ws).run("manage_voice", {"action": "set", "setting": "colour"}).content


def test_setting_up_what_is_already_there_needs_no_ok(ws, monkeypatch):
    monkeypatch.setattr(voice, "is_ready", lambda p=None: True)
    assert voice.approval_reason({"action": "setup"}) is None
    assert safety.needs_approval(ws, "manage_voice", {"action": "remove_all"}, "free") is None  # free mode never asks


# ----------------------------------------------------------------------------- a slow download under Codex's time limit
def _watch(target_mb, monkeypatch, start_mb=0):
    monkeypatch.setattr(voice, "disk_usage", lambda: {"total": start_mb * 1024 ** 2, "models": 0, "env": 0})
    monkeypatch.setattr(voice, "expected_bytes", lambda p=None: target_mb * 1024 ** 2)
    said = []
    watch = voice.DownloadWatch(600, said.append, "Codex")
    watch._start_bytes, watch._target = start_mb * 1024 ** 2, target_mb * 1024 ** 2
    return watch, said


def test_a_download_that_will_make_it_says_nothing(monkeypatch):
    watch, _ = _watch(725, monkeypatch)
    assert watch.check(10, 50 * 1024 ** 2) is None  # too early to judge
    assert watch.check(60, 200 * 1024 ** 2) is None  # 3.3 MB/s: done in under 4 minutes


def test_a_slow_download_warns_with_what_to_do(monkeypatch):
    watch, _ = _watch(725, monkeypatch)
    message = watch.check(60, 30 * 1024 ** 2)  # 0.5 MB/s: about 23 more minutes
    assert message.startswith("⏳ Voice is downloading slowly (0.5 MB/s")
    assert "about 23 min left" in message and "Codex stops waiting for a step after 10 min" in message
    assert "mishmish voice setup" in message and "Download it now" in message
    stalled = voice.DownloadWatch(600, lambda t: None, "Codex")
    stalled._target = 725 * 1024 ** 2
    assert "stalled" in stalled.check(90, 0) and "no progress" in stalled.check(90, 0)


def test_the_watch_warns_once_in_the_channel(monkeypatch):
    watch, said = _watch(725, monkeypatch)  # nothing arrives: stalled
    monkeypatch.setattr(voice.DownloadWatch, "GRACE", 0)
    monkeypatch.setattr(voice.DownloadWatch, "EVERY", 0.01)
    watch.start()
    for _ in range(300):
        if said:
            break
        import time

        time.sleep(0.01)
    time.sleep(0.05)
    watch.stop()
    assert len(said) == 1 and said[0].startswith("⏳")


def test_only_the_first_setup_is_watched(monkeypatch):
    monkeypatch.setattr(voice, "is_ready", lambda p=None: False)
    assert voice.needs_download("transcribe_audio", {"path": "a.ogg"})
    assert voice.needs_download("mcp__mishmish__manage_voice", '{"action": "setup"}')
    assert not voice.needs_download("manage_voice", {"action": "status"})
    assert not voice.needs_download("notify", {})
    monkeypatch.setattr(voice, "is_ready", lambda p=None: True)
    assert not voice.needs_download("transcribe_audio", {"path": "a.ogg"})


def test_codex_tells_the_channel_when_voice_setup_is_slow(ws, monkeypatch):
    from mishmish.providers import codex_backend

    as_owner(ws, "telegram")
    started, stopped = [], []

    class FakeWatch:
        def __init__(self, limit, say, brain):
            started.append((limit, brain))
            say("⏳ Voice is downloading slowly")

        def start(self):
            return self

        def stop(self):
            stopped.append(True)

    monkeypatch.setattr(voice, "DownloadWatch", FakeWatch)
    monkeypatch.setattr(voice, "is_ready", lambda p=None: False)
    events = [
        {"type": "thread.started", "thread_id": "t1"},
        {"type": "item.started", "item": {"id": "i1", "type": "mcp_tool_call", "tool": "manage_voice", "arguments": {"action": "setup"}}},
        {"type": "item.completed", "item": {"id": "i1", "type": "mcp_tool_call", "tool": "manage_voice"}},
        {"type": "item.completed", "item": {"type": "agent_message", "text": "Voice is ready."}},
    ]

    class Proc:
        def __init__(self, *a, **k):
            self.stdin = types.SimpleNamespace(write=lambda s: None, close=lambda: None)
            self.stdout = iter(json.dumps(e) + "\n" for e in events)
            self.stderr = None

        def wait(self):
            return 0

    emitted = []
    backend = codex_backend.CodexBackend(ws, runner=Proc)
    assert backend.run_turn("get voice ready", {}, "telegram", lambda kind, data: emitted.append((kind, data))) == "Voice is ready."
    assert started == [(600, "Codex")] and stopped == [True]
    assert ("brain", {"text": "⏳ Voice is downloading slowly"}) in emitted
    assert "mcp_servers.mishmish.tool_timeout_sec=600" in backend.build_command("x", "telegram", None)


# ----------------------------------------------------------------------------- Telegram
@pytest.fixture
def bot(ws):
    link(ws, person=42)
    ws.save_config({"telegram": {"pairing": False}})
    b = TelegramBot(FakeAgent(ws), "tok", api=FakeTelegramAPI())
    b.me = {"id": 999, "username": "mishmish_bot"}
    b.api.download = lambda file_id: b"OggS-voice"
    return b


VOICE = {"voice": {"file_id": "f1", "file_unique_id": "u1", "duration": 3}}


def test_a_telegram_voice_message_is_heard_shown_then_answered(bot, monkeypatch):
    seen = []
    monkeypatch.setattr(voice, "transcribe", lambda path, ws=None, say=print: seen.append(Path(path)) or voice.Heard("what's on my list today", "en"))
    bot.handle(_msg(None, **VOICE))
    assert seen and seen[0].read_bytes() == b"OggS-voice"
    sent = bot.api.sent()
    assert "🎙 I heard: «what's on my list today»" in sent
    assert sent.index("🎙 I heard: «what's on my list today»") < sent.index("hello from mishmish")
    prompt = bot.agent.runs[-1][0]
    assert "(voice message, transcribed) what's on my list today" in prompt and "inbox/voice_u1.ogg" in prompt.replace("\\", "/")


def test_the_first_telegram_voice_message_announces_the_download(bot, monkeypatch):
    monkeypatch.setattr(voice, "_gpu_cache", [None])
    monkeypatch.setattr(voice, "ensure", lambda p, say=print, run=None: p)
    _fake_worker(monkeypatch, [{"event": "text", "text": "bonjour"}])
    bot.handle(_msg(None, **VOICE))
    sent = bot.api.sent()
    assert any(t.startswith("🎙 First voice message on this computer") and "/voice engine openai" in t for t in sent)
    assert "🎙 I heard: «bonjour»" in sent


def test_a_voice_message_that_cant_be_transcribed_still_reaches_the_brain(bot, monkeypatch):
    def broken(path, ws=None, say=print):
        raise voice.VoiceError("Installing the voice packages failed: no internet")

    monkeypatch.setattr(voice, "transcribe", broken)
    bot.handle(_msg(None, **VOICE))
    assert any("couldn't transcribe" in t and "no internet" in t for t in bot.api.sent())
    assert "attachment saved to inbox" in bot.agent.runs[-1][0].replace("\\", "/")


def test_with_voice_off_a_voice_message_is_just_a_file(bot, monkeypatch):
    voice.save_settings({"engine": "off"})
    monkeypatch.setattr(voice, "transcribe", lambda *a, **k: pytest.fail("voice is off"))
    bot.handle(_msg(None, **VOICE))
    assert "transcribed" not in bot.agent.runs[-1][0] and "voice_u1.ogg" in bot.agent.runs[-1][0]


def test_telegram_audio_files_and_round_videos_are_speech_too(bot, monkeypatch):
    monkeypatch.setattr(voice, "transcribe", lambda path, ws=None, say=print: voice.Heard(Path(path).suffix))
    bot.handle(_msg("listen", audio={"file_id": "a", "file_unique_id": "a1", "file_name": "memo.mp3"},
                    video_note={"file_id": "v", "file_unique_id": "v1"}))
    prompt = bot.agent.runs[-1][0]
    assert prompt.count("(voice message, transcribed)") == 2 and ".mp3" in prompt and ".mp4" in prompt


def test_telegram_voice_command(bot):
    bot.handle(_msg("/voice"))
    assert "Send me a voice message" in bot.api.sent()[-1] and "Engine:" in bot.api.sent()[-1]
    bot.handle(_msg("/voice model tiny"))
    assert voice.settings()["model"] == "tiny" and bot.agent.runs == []


# ----------------------------------------------------------------------------- the terminal's /voice
class FakeRecorder:
    def __init__(self, *a, **k):
        self.device, self.cancelled = "Test microphone", False

    def start(self):
        return self

    def stop(self):
        return Path("recording.wav")

    def cancel(self):
        self.cancelled = True

    def discard(self):
        pass


def test_slash_voice_listens_until_enter_and_shows_what_it_heard(ws, monkeypatch):
    monkeypatch.setattr(voice, "is_ready", lambda p=None: True)
    monkeypatch.setattr(voice, "Recorder", FakeRecorder)
    monkeypatch.setattr(voice, "transcribe", lambda path, ws=None, say=print: voice.Heard("run the tests please"))
    out = []
    assert terminal.listen(ws, None, read=lambda: "", say=out.append) == "run the tests please"
    assert any("Listening" in line and "Test microphone" in line for line in out)
    assert any("heard:" in line and "run the tests please" in line for line in out)


def test_slash_voice_sets_up_first_and_can_be_cancelled(ws, monkeypatch):
    prepared = []
    monkeypatch.setattr(voice, "is_ready", lambda p=None: False)
    monkeypatch.setattr(voice, "prepare", lambda say, ws=None: prepared.append(True) or say("🎙 First voice message…"))
    monkeypatch.setattr(voice, "Recorder", FakeRecorder)

    def ctrl_c():
        raise KeyboardInterrupt

    out = []
    assert terminal.listen(ws, None, read=ctrl_c, say=out.append) is None
    assert prepared and any("First voice message" in line for line in out) and any("cancelled" in line for line in out)


def test_slash_voice_explains_a_missing_microphone(ws, monkeypatch):
    class NoMicrophone(FakeRecorder):
        def start(self):
            raise voice.VoiceError("No microphone I can use (no input device).")

    monkeypatch.setattr(voice, "is_ready", lambda p=None: True)
    monkeypatch.setattr(voice, "Recorder", NoMicrophone)
    out = []
    assert terminal.listen(ws, None, read=lambda: "", say=out.append) is None
    assert any("No microphone" in line for line in out)


def test_the_chat_sends_what_was_heard_as_a_voice_message(ws, monkeypatch):
    agent = FakeAgent(ws)
    agent.cancel = lambda session_id: False
    monkeypatch.setattr(terminal, "listen", lambda ws, live, read=None, say=None: "what changed today?")
    typed = iter(["/voice", "/voice language en"])

    def fake_input(prompt=""):
        try:
            return next(typed)
        except StopIteration:
            raise EOFError

    monkeypatch.setattr("builtins.input", fake_input)
    monkeypatch.setattr(terminal, "_turn", lambda agent, text, *a, **k: agent.runs.append((text, "terminal", "terminal")))
    terminal._chat(agent, None)
    assert agent.runs == [("(voice message, transcribed) what changed today?", "terminal", "terminal")]
    assert voice.settings()["language"] == "en"


# ----------------------------------------------------------------------------- the skill, the tool, the command
def test_every_mishmish_knows_the_voice_skill(ws, monkeypatch):
    monkeypatch.setattr(skills, "builtin_dir", lambda: REAL_BUILTINS)
    found = {s.name: s for s in skills.all_skills(ws)}
    assert found["voice-messages"].source == "built-in"
    assert "transcribe_audio" in found["voice-messages"].read() and "Understand speech" in found["voice-messages"].description
    from mishmish.knowledge import skill_id

    assert "voice-messages" in skills.prompt_block(ws, {skill_id(ws, found["voice-messages"])})
    with pytest.raises(skills.SkillError, match="comes with mishmish"):
        skills.remove(ws, "voice-messages")
    assert skills.install(ws, "voice-messages") == ["voice-messages"]  # a copy of your own to change
    assert {s.name: s.source for s in skills.all_skills(ws)}["voice-messages"] == "own"


def test_the_transcribe_tool(ws, monkeypatch):
    assert "transcribe_audio" in {t.name for t in BUILTIN_TOOLS}
    (ws.root / "inbox").mkdir()
    (ws.root / "inbox" / "memo.ogg").write_bytes(b"OggS")
    monkeypatch.setattr(voice, "transcribe", lambda path, ws=None, say=print: say("⏬ Downloading…") or voice.Heard("buy milk", "en", 2.0))
    monkeypatch.setattr(voice, "is_ready", lambda p=None: True)
    out = ToolBox(ws).run("transcribe_audio", {"path": "inbox/memo.ogg"}).content
    assert "buy milk" in out and "language en" in out and "[⏬ Downloading…]" in out


def test_the_tool_asks_before_its_first_download(ws, monkeypatch):
    monkeypatch.setattr(voice, "is_ready", lambda p=None: False)
    assert "one-time download" in safety.needs_approval(ws, "transcribe_audio", {"path": "x.ogg"}, "careful")
    monkeypatch.setattr(voice, "is_ready", lambda p=None: True)
    assert safety.needs_approval(ws, "transcribe_audio", {"path": "x.ogg"}, "strict") is None


def test_mishmish_voice_works_in_any_folder(tmp_path, monkeypatch, capsys):
    monkeypatch.chdir(tmp_path)  # no project here
    monkeypatch.delenv("MISHMISH_HOME", raising=False)
    assert main(["voice", "model", "base"]) == 0 and voice.settings()["model"] == "base"
    assert main(["voice"]) == 0 and "model base (you chose it)" in capsys.readouterr().out
    (tmp_path / "a.ogg").write_bytes(b"OggS")
    monkeypatch.setattr(voice, "transcribe", lambda path, ws=None, say=print: say("loading…") or voice.Heard("just the words"))
    assert main(["voice", "transcribe", "a.ogg"]) == 0
    captured = capsys.readouterr()
    assert captured.out == "just the words\n" and "loading" in captured.err  # stdout is only the text, for scripts
    assert main(["voice", "transcribe"]) == 1
