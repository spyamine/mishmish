# HEARTBEAT.md: what to check on each heartbeat

<!--
When the heartbeat is on (`mishmish heartbeat --on`), the mishmish wakes up on its own every
`heartbeat.every_minutes` minutes (inside `heartbeat.active_hours`), reads this list and does
what it says. It only messages its human when something needs their attention.

While this file has no checks (only comments like this one), heartbeats are skipped and cost nothing.

Write one check per line, in plain words. Examples:

- Run the tests in the project (pytest -q). Tell me only if they fail.
- Check the disk space with `df -h /`. Tell me if any disk is over 90% full.
- Look at https://status.example.com and tell me if anything is down.
- Every morning around 9:00, send me a 3-line summary of yesterday's daily note.
- Remind me on Fridays after 16:00 to write the weekly update.

The mishmish may add checks here itself when you say things like "keep an eye on…".
-->
