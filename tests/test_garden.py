import io

from mishmish import garden


class Clock:
    def __init__(self):
        self.t = 0.0

    def __call__(self):
        return self.t


def test_tool_verbs_and_puns():
    assert garden.tool_verb("bash")[0] == "digging in the soil"
    assert garden.tool_verb("mystery")[0] == "tending the garden"
    assert garden.tool_status("edit_file") == "Pruning · edit_file"
    for mood in ("waking", "working", "done", "oops", "idle"):
        assert garden.pun(mood) in garden.PUNS[mood]


def test_paint_respects_no_color(monkeypatch):
    assert garden.paint("hi", "sky", enabled=True) == "\033[38;2;27;155;216mhi\033[0m"
    assert garden.paint("hi", "sky", enabled=False) == "hi"
    monkeypatch.setenv("NO_COLOR", "1")
    assert not garden.colors_enabled(io.StringIO())


def test_banner_plain_text():
    text = garden.banner("Mishmish", "codex · /help", color=False)
    assert "Mishmish is awake" in text and "✿" in text and "\033" not in text


def test_spinner_on_pipe_just_prints_lines():
    out = io.StringIO()
    spinner = garden.Spinner(stream=out).start()
    spinner.print_above("  ✾ digging in the soil  bash ls")
    spinner.stop()
    assert out.getvalue() == "  ✾ digging in the soil  bash ls\n"


def test_chat_status_lifecycle_and_throttle():
    clock = Clock()
    sent, edits, deleted = [], [], []
    status = garden.ChatStatus(
        send=lambda t: sent.append(t) or "msg-1",
        edit=lambda h, t: edits.append((h, t)),
        delete=lambda h: deleted.append(h),
        min_interval=2.5, refresh=0, clock=clock,
    ).start()
    assert sent[0].startswith("🌱") and sent[0][2:] in garden.PUNS["waking"]
    status.tool("bash")  # too soon after start: throttled
    assert edits == []
    clock.t = 3
    status.tool("read_file")
    assert len(edits) == 1 and edits[0][1].endswith("Smelling the roses · read_file")
    status.finish()
    assert deleted == ["msg-1"]
    status.update(force=True)  # nothing after finish
    assert len(edits) == 1


def test_chat_status_survives_send_failure():
    def boom(t):
        raise RuntimeError("chat down")

    status = garden.ChatStatus(send=boom, edit=lambda h, t: None, delete=lambda h: None, refresh=0).start()
    status.tool("bash")
    status.finish()  # no exception


def test_banner_draws_the_real_logo_when_the_terminal_has_room(monkeypatch):
    import os
    monkeypatch.setattr(garden.shutil, "get_terminal_size", lambda fallback=None: os.terminal_size((100, 40)))
    text = garden.banner("Mishmish", "codex · /help", color=True)
    assert "Mishmish is awake" in text and "▀" in text
    assert len(text.splitlines()) == 15 and "255;255;255" not in text  # no white tile
    monkeypatch.setattr(garden.shutil, "get_terminal_size", lambda fallback=None: os.terminal_size((100, 20)))
    assert "▀" not in garden.banner("Mishmish", "codex · /help", color=True)  # too short: the small bouquet


def test_logo_art_is_a_clean_grid():
    from mishmish import garden_art
    assert len({len(row) for row in garden_art.LOGO}) == 1 and len(garden_art.LOGO) % 2 == 0
    assert set("".join(garden_art.LOGO)) <= set(garden_art.PIXELS)
    assert all(len(line.replace("\033[0m", "")) > 0 for line in garden_art.render())


def test_the_logo_is_see_through_and_compact():
    from mishmish import garden_art
    assert garden_art.WIDTH <= 32 and garden_art.HEIGHT <= 16
    assert "." in "".join(garden_art.LOGO) and "W" not in "".join(garden_art.LOGO)
    top_row = garden_art.render()[0]
    assert top_row.startswith("\033[0m    ") and "255;255;255" not in top_row  # the empty corner draws nothing, not a white block
