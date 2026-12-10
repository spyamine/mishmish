---
name: voice-messages
description: Understand speech: voice messages, audio or video recordings, the /voice microphone, and choosing the Whisper model for this computer (CPU or GPU). Use when someone sends or mentions audio, asks you to listen or transcribe, or voice isn't working.
---

# Voice messages

You understand speech with Whisper. Everything voice needs is installed once per computer, in `~/.mishmish-voice/`, and
every mishmish in every project shares it.

## What already happens by itself
- **Telegram and Discord:** a voice message (or audio file, or Telegram round video) is written down before you see it.
  The person is shown `🎙 I heard: «…»`, and you get the text as `(voice message, transcribed) …`, followed by the saved
  file's path. Answer what was said. A transcript can mishear a word: if something looks odd (a name, a number), say what
  you understood and check, rather than guessing.
- **Terminal:** `/voice` listens on the microphone until Enter, shows what was heard, and sends it to you the same way.
- **The first time on a computer**, the person is told Whisper is being downloaded, how big it is, and the alternatives.

## Transcribing any other recording
Call the `transcribe_audio` tool with the file's path (`.ogg`, `.mp3`, `.wav`, `.m4a`, `.mp4`…). From a shell, or from
another program or project, the same thing is:

    mishmish voice transcribe path/to/file.ogg     # prints the text
    mishmish voice listen                          # records from the microphone until Enter, prints the text

## Choosing for the device
The model is picked for the computer when it's `auto`:

| Computer | Model | Download |
|---|---|---|
| NVIDIA graphics card with 5 GB or more | large-v3-turbo (on the card) | ~1.6 GB + ~1 GB NVIDIA libraries |
| NVIDIA card with 2 to 5 GB | small (on the card) | ~465 MB + ~1 GB NVIDIA libraries |
| Processor with 8 cores or more | small | ~465 MB |
| Smaller processor (and Apple computers) | base | ~145 MB |

If the graphics card fails, it falls back to the processor by itself and remembers that.

The person changes it with `/voice …` in any chat, or `mishmish voice …` in a terminal:
- `/voice` or `/voice status`: engine, model, device, whether it's downloaded
- `/voice model auto|tiny|base|small|medium|large-v3-turbo|large-v3`: bigger is more accurate and slower
- `/voice language auto|en|fr|ar…`: fixing the language helps short messages
- `/voice device auto|cpu|cuda`
- `/voice engine openai`: nothing to download; OpenAI transcribes with their OpenAI API key (paid per minute).
  `/voice engine local` goes back to Whisper on this computer.
- `/voice off` / `/voice on`
- `mishmish voice setup`: download everything now rather than at the first message.

## Doing it yourself, when asked
The `manage_voice` tool does all of this from the chat, so don't send people to a terminal for it:
- `status`: what voice uses and how much space it takes. Call it first when asked about voice or disk space.
- `setup`: install and download now ("get voice ready").
- `remove_models` / `remove_all`: free the space. It's shared by every project on the computer: say how much it frees
  and that first. The next voice message downloads again what it needs, so if they don't want voice any more, also
  `set` `off` (ask which they want).
- `set` with `setting` and `value`: `model`, `language`, `device`, `engine`, `on`, `off`.
Everything except `status` asks your human for an OK (unless they chose free mode); if they say no, don't retry.
Some brains (Codex) stop waiting for a tool after 10 minutes. On a slow line the first setup can take longer: your
human is then told while it runs. If `setup` comes back as timed out or failed, don't start it again in a loop: say
that what's downloaded is kept and that `mishmish voice setup` in a terminal, or the dashboard's “Download it now”, finishes it.
People can also do it themselves: `/voice remove`, `/voice remove models|all`, or the dashboard's Voice card.

## When it doesn't work
- "No microphone I can use": check one is plugged in, and that the system lets programs use it (Windows: Settings ›
  Privacy › Microphone; macOS: System Settings › Privacy › Microphone, for the terminal app).
- Too slow: `/voice model base` (or `tiny`). Wrong words: a bigger model, or set the language.
- Installing failed: it needs internet the first time. `mishmish voice status` says what's missing; deleting
  `~/.mishmish-voice/env` makes the next message install it again.
