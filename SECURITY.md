# Security

mishmish runs commands and edits files on your computer on your behalf, so security reports matter.

## Reporting a problem

Please report privately, not in a public issue: use **Report a vulnerability** on the repository's
**Security** tab (GitHub private vulnerability reporting). Say what you found, how to reproduce it and what it could do.

You'll get an answer as soon as I can manage; this is a small project, so please be patient. Once a fix is out, I'm happy to credit you.

## Supported versions

Only the newest release gets fixes. Run `mishmish update` to get it.

## What is and isn't a vulnerability

Worth reporting: a way around `careful` mode or the sandbox, a way to read or leak credentials, pairing a stranger to a
Telegram or Discord channel, or a project's files making mishmish run something you didn't approve.

Expected behaviour, not a vulnerability: in `trusting` mode or with `--codex-full-access on`, mishmish can do what your
user account can do. That is what you asked for. The README's "security is yours" section explains the modes.
