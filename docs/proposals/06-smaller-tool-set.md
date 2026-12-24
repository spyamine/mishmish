# Proposal 06 · Fewer tools in the prompt

**Status:** proposal · **Source:** Pi (Earendil, MIT): a "minimal, extensible agent harness" with four core tools (`read`,
`write`, `edit`, `bash`) and everything else as extensions · **Written:** 24 December 2026

## The idea

Every tool's name, description and schema is sent with every turn. Many tools cost context, slow small models and make them
pick the wrong tool. Pi ships four core tools and loads the rest only when an extension is installed.

## What mishmish does today

About 30 tools for the main brain, defined in:

- `tools.py`: bash, read_file, write_file, edit_file, delete_file, list_dir, web_fetch, notify, setup_channel, channel_status
- `experience.py`: record_lesson, recall_lessons, lesson_applied, share_experience
- `skills.py`: create_skill, use_skill
- `chats.py`: new_chat, recall_chats
- `chat_settings.py`: show_settings, change_settings, undo_settings_change
- `voice.py`: transcribe_audio, manage_voice
- `delegate.py`, `mission_view.py`, `watch_view.py`, `statusline.py`, `whatsnew.py`: propose_delegation, draft_mission,
  draft_watch, set_statusline, whats_new

Legume mode already uses its own short list (`legume.py`, 7 tools). With Claude Code and Codex, mishmish exposes its extra
tools over its MCP server (`mcp_server.py`, `EXPOSED_TOOLS`), and the program brings its own file and shell tools.

## Proposed design

1. Core set always sent: read_file, write_file, edit_file, bash, list_dir, notify.
2. Everything else grouped (settings, voice, channels, learning, missions) and sent only when the turn needs it: the
   message starts with a slash command, mentions the area, or the brain asks for it with one small `more_tools(area)` tool.
3. Measure first: tokens per turn and wrong-tool rate on a few fixed tasks, before and after (the brain comparison from
   section 08D gives a harness for this).

Files: `tools.py`, `agent.py` (tool selection per turn), `mcp_server.py`, `legume.py` (reuse), tests.

## Effort

Two days, plus a day to measure.

## Risks

- A tool that isn't sent can't be used. The brain may fail to ask for it, and the owner gets "I can't do that".
- Tests and help text that assume every tool is always present.

## Open questions

- How many tokens do the tool schemas cost per turn today? If it's small next to the workspace files in the prompt, this
  is the wrong place to save.

## Case against

For Claude Code and Codex the cost is mostly theirs, and strong models handle 30 tools fine. The real prompt weight may be the
Markdown memory files, not the tools. Without a measurement this is a guess.

**Verdict:** measure tokens per turn first. Do it only if the tool schemas are a large share.
