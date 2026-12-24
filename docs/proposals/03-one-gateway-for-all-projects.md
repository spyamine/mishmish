# Proposal 03 · One chat gateway for every project

**Status:** proposal · **Sources:** Hermes Agent (MIT), OpenClaw (both run one gateway for many chat apps) · **Written:** 24 December 2026

## The idea

Hermes runs Telegram, Discord, Slack, WhatsApp, Signal and the CLI through one gateway process. OpenClaw does the same for its
single assistant. For mishmish the useful version is: **one bot on your phone that reaches every project**, instead of one
bot per project.

## What mishmish does today

- Each project's `.mishmish/` folder holds its own Telegram and Discord settings and token (`credentials.json`,
  `channels/telegram_bot.py`, `channels/discord_bot.py`, `channels/manager.py`).
- `mishmish serve` runs the channels of one project (`cli.py`, `cmd_serve`). Only one program can read a Telegram bot at a
  time, so two projects need two bots.
- The Garden (`registry.py`, `garden_view.py`, `~/.mishmish-brains/projects.json`) already knows every project on this
  computer, its identity and its open questions. It is shown on the dashboard and with `mishmish garden`, not in chats.

## Proposed design

1. A computer-level gateway: `mishmish gateway` reads the Garden's list and owns one Telegram bot and one Discord bot,
   with the token stored once in the computer-level store (`homestore.py`), not in any project.
2. Each chat has a current project. `/projects` lists them (names and the counts the Garden already shows), `/use NAME`
   switches, and a message can name its project with a prefix (`@shop fix the coupon test`).
3. The gateway hands each message to that project's agent in-process, or to its running `serve` over a local socket.
4. Owner identity (`owner.py`, `pairing.py`) is checked once at the gateway and again by the project, which keeps its own
   permissions. A project the owner hasn't linked to the gateway is invisible from it.
5. Garden questions ("needs you") arrive as one stream with the project's name in front.

Files: new `src/mishmish/gateway.py`, changes in `channels/manager.py`, `channels/telegram_bot.py`, `channels/discord_bot.py`,
`homestore.py`, `registry.py`, `cli.py`, `help.py`, docs, tests.

## Effort

About a week. Routing is simple; owner identity, per-project permissions and two processes wanting the same bot are not.

## Risks

- A wrong current project means a command runs in the wrong place. Every reply must name its project.
- A leak between projects: a guest allowed in one project must see nothing of another. The Garden rule "listing a project
  gives no authority over it" (plan section 07) must hold in chat too.
- It only covers one computer, like the Garden.

## Open questions

- Keep per-project bots as an option, for teams that share one project's bot?
- What happens when a project's own `serve` is running too?

## Case against

It makes mishmish more like a general assistant (OpenClaw, Hermes), which is the crowded part of the market. It is a week
of work on routing and permissions, not on missions or proof. And most users of a new tool start with one project.

**Verdict:** the most useful idea for daily life with several projects. Do it after missions-plus-proof is solid, not before launch.
