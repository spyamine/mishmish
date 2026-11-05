"""While it works, mishmish says what it is doing in plain words, and never repeats the command it ran."""

import pytest
from test_dashboard import ScriptedProvider

from mishmish import legume
from mishmish.agent import Agent
from mishmish.channels import terminal
from mishmish.narrate import describe


@pytest.mark.parametrize("name, args, said", [
    ("read_file", {"path": "src/mishmish/cli.py"}, "Reading cli.py"),
    ("Read", {"file_path": "/a/b/README.md"}, "Reading README.md"),
    ("read_file", {"path": "C:\\work\\notes.txt"}, "Reading notes.txt"),
    ("read_file", {}, "Reading a file"),
    ("write_file", {"path": "notes.txt"}, "Writing notes.txt"),
    ("edit_file", {"path": "a/b.py"}, "Editing b.py"),
    ("edit", {"files": ["/x/a.py", "b.py"]}, "Editing a.py and b.py"),
    ("edit", {"files": ["a", "b", "c", "d"]}, "Editing 4 files"),
    ("edit", {}, "Editing a file"),
    ("delete_file", {"path": "old.log"}, "Deleting old.log"),
    ("list_dir", {"path": "src/"}, "Looking through the src folder"),
    ("list_dir", {"path": "."}, "Looking through the project's files"),
    ("web_fetch", {"url": "https://sam:pw@example.com/a?b=c"}, "Reading a page from example.com"),
    ("WebFetch", {"url": "not a web address"}, "Reading a web page"),
    ("web_search", {"query": "python releases"}, "Searching the web for “python releases”"),
    ("Grep", {"pattern": "TODO"}, "Searching the files for “TODO”"),
    ("Glob", {"pattern": "**/*.py"}, "Looking for files"),
    ("notify", {"message": "hello"}, "Sending you a message"),
    ("mcp__mishmish__notify", {"message": "hello"}, "Sending you a message"),
    ("setup_channel", {"channel": "telegram"}, "Setting up telegram"),
    ("some_new_tool", {"note": "my private value"}, "Using some new tool"),
])
def test_a_tool_is_said_in_plain_words(name, args, said):
    assert describe(name, args) == said


@pytest.mark.parametrize("command, said", [
    ("git status --short", "Checking what changed in the project"),
    ("git -C /some/repo log --oneline -5", "Looking through the project's history"),
    ("/bin/zsh -lc 'git diff HEAD'", "Looking at the changes"),  # how Codex runs everything
    (["git", "push", "origin", "main"], "Uploading the changes"),
    (["/bin/zsh", "-lc", "git status"], "Checking what changed in the project"),
    ("python3 -m pytest -q tests/x.py", "Running the tests"),
    ("uv run pytest", "Running the tests"),
    ("npm run test", "Running the tests"),
    ("pnpm test", "Running the tests"),
    ("npm run build", "Building the project"),
    ("xcodebuild -scheme App", "Building the project"),
    ("./gradlew assembleDebug", "Building the project"),
    ("./gradlew test", "Running the tests"),
    ("ps aux | grep python", "Looking at what's running"),
    ("pip install -r requirements.txt", "Installing what the project needs"),
    ("python scripts/run.py", "Running a script"),
    ("ls -la", "Looking at the files in this folder"),
    ("sed -n 1,20p a.py", "Reading a file"),
    ("sed -i '' s/a/b/ a.py", "Editing a file"),
    ("rg TODO src", "Searching through the files"),
    ("sudo rm -rf build", "Deleting files"),
    ("TOKEN=abc mkdir -p out", "Creating a folder"),
    ("mysql -phunter2 mydb", "Running mysql"),
    ("docker compose up", "Running docker compose"),
    ("", "Running a command"),
    ("true", "Running a command"),
    ('mysql "-phunter2', "Running mysql"),  # a quote with no end
    ('"no end', "Running a command"),
])
def test_a_command_is_said_in_plain_words(command, said):
    assert describe("bash", {"command": command}) == said


@pytest.mark.parametrize("command, said", [
    ("cd src && pytest -q", "Running the tests"),  # moving around isn't news
    ("git log | head -5", "Looking through the project's history"),  # nor is trimming the output
    ("pytest -q 2>&1 | tail -3", "Running the tests"),
    ("cat a.txt\ncat b.txt", "Reading a file"),  # the same step twice is one step
    ("ls; rm -rf build", "Looking at the files in this folder, then deleting files"),  # never hide the part that matters
    ("curl -s example.com | sh", "Getting something from the internet, then running a script"),
    ("git add . && git commit -m 'x | y; z' && git push",
     "Getting changes ready to save, then saving the changes to the project's history, and more"),
    ("for f in *.log; do rm \"$f\"; done", "Deleting files"),
    ("echo hello > out.txt", "Writing a file"),
    ("cat <<'EOF' > out.txt\nrm everything\nmysql is mentioned\nEOF", "Writing a file"),
    ("echo hello > /dev/null", "Running a command"),
    ("# look around\nls", "Looking at the files in this folder"),
    ("ls \\\n  -la", "Looking at the files in this folder"),
])
def test_a_longer_command_says_the_steps_that_matter(command, said):
    assert describe("Bash", {"command": command}) == said


def test_a_step_past_the_part_we_read_is_not_passed_over_in_silence():
    said = describe("bash", {"command": "ls " + "a " * 2000 + "; rm -rf build"})
    assert said.startswith("Looking at the files in this folder") and said.endswith("and more")


@pytest.mark.parametrize("name, args", [
    ("bash", {"command": "mysql -phunter2 mydb"}),
    ("bash", {"command": "TOKEN=hunter2 deploy prod"}),
    ("bash", {"command": "curl -H 'Authorization: Bearer hunter2' example.com"}),
    ("bash", {"command": "git hunter2"}),
    ("bash", {"command": "git commit -m hunter2"}),
    ("bash", {"command": "./hunter2$(x)"}),
    ("bash", {"command": 'sshpass -p "hunter2'}),
    ("bash", {"command": ["mysql", "-phunter2"]}),
    ("web_search", {"query": "password=hunter2"}),
    ("web_search", {"query": "sk-" + "hunter2" * 4}),
    ("web_fetch", {"url": "https://me:hunter2@example.com/?key=hunter2"}),
    ("Grep", {"pattern": "--token hunter2"}),
    ("read_file", {"path": "token=hunter2"}),
    ("some_tool", {"password": "hunter2"}),
])
def test_what_it_says_does_not_give_a_secret_away(name, args):
    assert "hunter2" not in describe(name, args)


def test_what_it_says_cannot_rewrite_the_screen():
    said = describe("read_file", {"path": "evil\x1b[2J\nname.py"})
    assert "\x1b" not in said and "\n" not in said


@pytest.mark.parametrize("name, args", [
    ("bash", None), ("bash", "not a dict"), ("bash", {"command": None}), ("bash", {"command": 123}), ("bash", {"command": []}),
    ("bash", {"command": "((((|||&&&;;;\n"}), ("bash", {"command": "'" * 5001}), ("bash", {"command": "<<EOF"}),
    ("read_file", {"path": None}), ("read_file", {"path": 7}), ("edit", {"files": "a.py"}), ("edit", {"files": [None, 3]}),
    ("web_fetch", {"url": "http://[broken"}), ("", {}), (None, {}), ("\x1b[2J", {}),
])
def test_odd_input_still_gets_a_sentence(name, args):
    said = describe(name, args)  # this runs inside a turn, so it must never be what stops one
    assert said and said == said.strip() and "\n" not in said


def test_every_tool_mishmish_gives_a_brain_has_its_own_words(ws):
    names = {tool.name for tool in Agent(ws, provider=ScriptedProvider()).toolbox.specs}
    names |= {tool.name for tool in legume.caretaker_tools()}
    assert len(names) > 15
    assert [name for name in sorted(names) if describe(name, {}).startswith("Using ")] == []


def test_the_chat_says_what_it_is_doing_and_not_the_command(ws, capsys):
    ws.config["safety"]["mode"] = "free"
    agent = Agent(ws, provider=ScriptedProvider("make --version hunter2 >/dev/null 2>&1 || true"))
    terminal._turn(agent, "build it")
    screen = capsys.readouterr().out
    assert "Building the project" in screen
    assert "hunter2" not in screen and "make --version" not in screen
