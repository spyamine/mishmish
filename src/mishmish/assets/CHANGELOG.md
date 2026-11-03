# What's new in mishmish

Written for people using mishmish. The newest entry goes first, under a heading like `## 2026-11-03 · A short title`.

## 2026-11-03 · A place to write, and pasting that works

- **Your own writing area in the terminal chat.** You write in a box at the bottom. What your mishmish is doing appears above it, so it never gets in the way of your text, and a line under the box shows that it's working.
- **Pasting works.** Paste as many lines as you like: they stay together as one message, and nothing is sent until you press Enter. Before, each line went off as its own message.
- **It shows the brain it's really using.** The chat's opening banner, `mishmish status` and the dashboard could name the brain you first set up (often Codex), even after you moved to another one. They now agree with what actually answers you.
- **Write on several lines.** Press Alt+Enter to start a new line. On a Mac, first set Option to act as Meta in your terminal's settings, or Alt+Enter just sends the message.

## 2026-11-03 · It never goes dead, and it can hand off work

- **Several brains.** When a brain runs out, loses its login or fails, your mishmish keeps answering and tells you what it's running on. See it with `mishmish brain`.
- **You choose how switching works.** `mishmish brain mode auto`, `ask` or `off`. The default is `ask`: it proposes first, and nothing goes to another vendor without your yes.
- **Warnings before you run out.** At 80%, and earlier if your pace would run out before the limit resets.
- **Legume mode.** A small local model that replies, reads project files and queues bigger requests when every real brain is out. Set it up with `mishmish brain add legume`.
- **Your Claude subscription works now,** through Claude Code. Several accounts can stay signed in, and only you ever change which one is used.
- **Hand off a coding job.** `/delegate claude_code fix the flaky tests`, or `mishmish delegate`. A brain can also propose it, showing the usage numbers, and nothing runs without your yes.
- **It keeps learning from helpers.** What a helper learned is saved as private lessons until you check them with `mishmish experience review`.
- **Safer by default.** Telegram, Discord and scheduled check-ins now stay `careful` until you choose a mode. If a check-in needs shell commands, run `mishmish safety free`, or approve them another way.
