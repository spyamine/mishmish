import sys

from mishmish.tools import ToolBox


def test_file_roundtrip(ws):
    tb = ToolBox(ws)
    assert not tb.run("write_file", {"path": "notes/a.txt", "content": "hello\nworld\n"}).is_error
    out = tb.run("read_file", {"path": "notes/a.txt"}).content
    assert "1\thello" in out and "2\tworld" in out
    assert not tb.run("edit_file", {"path": "notes/a.txt", "old_text": "world", "new_text": "mishmish"}).is_error
    assert (ws.root / "notes/a.txt").read_text(encoding="utf-8") == "hello\nmishmish\n"
    assert "notes/" in tb.run("list_dir", {}).content
    assert not tb.run("delete_file", {"path": "notes/a.txt"}).is_error
    assert not (ws.root / "notes/a.txt").exists()


def test_edit_requires_unique_match(ws):
    tb = ToolBox(ws)
    tb.run("write_file", {"path": "x.txt", "content": "a a"})
    res = tb.run("edit_file", {"path": "x.txt", "old_text": "a", "new_text": "b"})
    assert res.is_error and "2 times" in res.content
    assert not tb.run("edit_file", {"path": "x.txt", "old_text": "a", "new_text": "b", "replace_all": True}).is_error
    assert (ws.root / "x.txt").read_text(encoding="utf-8") == "b b"


def test_bash_runs_in_workspace(ws):
    res = ToolBox(ws).run("bash", {"command": "pwd && echo oops >&2 && exit 3"})
    shown = str(ws.root)
    if sys.platform == "win32":  # Git Bash prints C:\\x as /c/x
        shown = "/" + shown[0].lower() + shown[2:].replace("\\", "/")
    assert shown in res.content
    assert "[stderr]\noops" in res.content
    assert "[exit code 3]" in res.content


def test_bash_timeout_kills(ws):
    res = ToolBox(ws).run("bash", {"command": "sleep 30", "timeout": 1})
    assert "timed out" in res.content


def test_errors_are_reported_not_raised(ws):
    tb = ToolBox(ws)
    assert tb.run("read_file", {"path": "missing.txt"}).is_error
    assert tb.run("nope", {}).is_error
    assert "Nothing sent" in tb.run("notify", {"message": "hi"}).content
