# The demo GIFs

`docs/demo.gif` (terminal) and `docs/dashboard.gif` show the real app at work in a small world of its own: a home folder with
three sample projects. The files, tests, questions, permissions and buttons are Mishmish's own. What isn't real:

- the brain's words come from `brain.py`, and the missions' worker is `worker.py`, which stands in for the `claude` program. Both follow
  a script, so no account is used and nothing is sent anywhere;
- the "test site" is a script that only prints a line;
- the terminal plays 1.25 times faster, and the waits on the dashboard are set by the recorder;
- `~` is shown in place of the folder the world was made in.

## Make them again

On macOS or Linux, after a change to what they show. You need ffmpeg, npm, and gstack's `browse` (or its path in `BROWSE`).

```bash
W=$(mktemp -d); PY=.venv/bin/python
(cd "$W" && npm pack --silent @xterm/xterm@5.5.0 && tar xzf xterm-xterm-5.5.0.tgz)   # the terminal the recording is played in
$PY docs/demo/brain.py 7791 & BRAIN=$!

$PY docs/demo/world.py "$W/home"
$PY docs/demo/terminal.py "$W/home" "$W/cast.json"
$PY docs/demo/render_terminal.py "$W/cast.json" "$W/package" "$W/terminal" docs/demo.gif

$PY docs/demo/world.py "$W/home" --fixed
$PY docs/demo/render_dashboard.py "$W/home" "$W/dashboard" docs/dashboard.gif
kill $BRAIN
```

Look at the GIFs before you commit them: no path, name or key of yours should be in them.
