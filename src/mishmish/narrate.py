"""What mishmish says while it works: one line for each thing it does, and what is safe to show of it.

The brain speaks first. It announces its work in its own voice (see `Workspace.system_prompt`), and a brain that describes
a command gets its words shown (`description` on the tool call: Claude Code always has it, our own shell tool invites it).
`describe` falls back to our words when a brain gave none, as Codex never does: `git status --short` becomes "Checking what
changed in the project". Only the program and known subcommand of a command reach those words, so a password in a command
can't end up there. A brain can be tricked by what it reads, so its words can't be the only thing shown for a step that may
change something: ours go next to them unless we recognise the step as only looking. That's a help to the reader and not a
safety check, which is what asking before acting is for. `exact_command` is for someone who asked to see commands (`/commands on`). Someone asked to approve a
command always sees all of it: that's in `safety`, not here.
"""

from __future__ import annotations

import re
import shlex
from typing import Any
from urllib.parse import urlparse

from .safety import printable

PREVIEW_CHARS = 100
# Only this much is searched for secrets: more than is ever shown, and on a long text those searches could hold up the turn.
MAX_SCAN_CHARS = 1000
LONG_BLOB = "[long text with no spaces, not shown]"
# Programs whose second word says what they're doing, and is never a value. A list of known names, because no pattern can
# tell `git push` from `sshpass hunter2`.
SUBCOMMAND_PROGRAMS = {"apt", "brew", "bun", "cargo", "docker", "dotnet", "gh", "git", "go", "gradle", "helm", "kubectl", "make",
                       "mishmish", "mvn", "npm", "pip", "pip3", "pnpm", "poetry", "swift", "terraform", "uv", "xcodebuild", "yarn"}
SHELLS = {"bash", "sh", "zsh"}


_SECRET_WORD = r"[\w-]*(?:token|secret|password|passwd|api[_-]?key)[\w-]*"
_SECRETS = (
    re.compile(r"\b(?:sk|rk|pk)-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bgh[pousr]_[A-Za-z0-9]{20,}"),
    re.compile(r"\bxox[a-z]-[A-Za-z0-9-]{10,}"),
    re.compile(r"\bgithub_pat_[A-Za-z0-9_]{20,}"),
    re.compile(r"\bglpat-[A-Za-z0-9_-]{16,}"),
    re.compile(r"\bAKIA[0-9A-Z]{16}\b"),
    re.compile(r"\bAIza[0-9A-Za-z_-]{30,}"),
    re.compile(r"\b\d{6,}:[A-Za-z0-9_-]{30,}"),  # a Telegram bot token
)
# A whole value: quoted parts, unquoted parts and escapes, however they are joined. A quote with no end hides the rest:
# better too much than half a password.
_VALUE = r"""(?:"(?:[^"\\]|\\.)*"?|'[^']*'?|[^\s"']+)+"""
_KEEP_FIRST = (  # the first group stays, so the line still says what ran
    re.compile(r"(?i)\b(bearer\s+)\S+"),
    re.compile(r"""(?i)\b((?:authorization|cookie)["']?\s*[:=]\s*["']?)[^"']+"""),  # the whole value, whatever its scheme
    # https://user:password@host, redis://:password@host, https://token@host. To the last @ before the path, whatever the
    # password holds. An address like https://host?by=a@b loses its host too, and that's the safe way round.
    re.compile(r"(://)[^/\s]*(?=@)"),
    re.compile(rf"""(?<![\w-])(-u\s*|--user[= ]+)(?=["']?[^\s:"']*:){_VALUE}"""),  # curl -u user:password
    re.compile(rf"(?i)((?<![\w-])--?{_SECRET_WORD}[= ]+|\b{_SECRET_WORD}[\"']?\s*[=:]\s*){_VALUE}"),
)



def preview(value: Any, limit: int = PREVIEW_CHARS) -> str:
    """One short line that is safe to print: secrets are hidden first, so cutting the text can't leave half of one."""
    text = ", ".join(map(str, value)) if isinstance(value, (list, tuple)) else str(value)
    text = " ".join(text.split())
    if len(text) > MAX_SCAN_CHARS:
        # The cut word goes too: half a secret no longer looks like one, but it still is. With no space to cut back to,
        # nothing here can tell which part of it is safe to keep, so none of it is shown.
        text = text[:MAX_SCAN_CHARS].rpartition(" ")[0] or LONG_BLOB
    for pattern in _SECRETS:
        text = pattern.sub("[hidden]", text)
    for pattern in _KEEP_FIRST:
        text = pattern.sub(r"\1[hidden]", text)
    text = printable(text)
    return text if len(text) <= limit else text[: limit - 1] + "…"


def short_command(command: Any) -> str:
    """What a command runs, without its arguments: `mysql -phunter2 db` is `mysql`, `git push origin main` is `git push`."""
    try:
        words = list(command) if isinstance(command, (list, tuple)) else shlex.split(str(command)[:MAX_SCAN_CHARS])
    except ValueError:  # e.g. a quote with no end
        return "a command"
    while words and re.match(r"\w+=", str(words[0])):  # TOKEN=abc mysql
        words.pop(0)
    program = str(words[0]).rsplit("/", 1)[-1] if words else ""
    if not re.fullmatch(r"[\w.+-]{1,40}", program):
        return "a command"
    if program in SHELLS and len(words) > 2 and words[1] in ("-c", "-lc"):  # how Codex runs everything
        return short_command(words[2])
    second = str(words[1]) if len(words) > 1 else ""
    return f"{program} {second}" if program in SUBCOMMAND_PROGRAMS and re.fullmatch(r"[a-z][a-z-]{0,30}", second) else program


# ----------------------------------------------------------------------------- saying a command in plain words
TESTS, BUILD = "Running the tests", "Building the project"
INSTALL, TIDY = "Installing what the project needs", "Checking the code for problems"
SCRIPT, READ = "Running a script", "Reading a file"
# The program and, where it matters, its next word. Anything else is said as "Running <program>".
COMMAND_WORDS = {
    "git status": "Checking what changed in the project", "git diff": "Looking at the changes",
    "git log": "Looking through the project's history", "git show": "Looking at an earlier change",
    "git rev-parse": "Checking how the project is set up",
    "git add": "Getting changes ready to save", "git commit": "Saving the changes to the project's history",
    "git push": "Uploading the changes", "git pull": "Downloading the latest changes",
    "git fetch": "Downloading the latest changes", "git clone": "Downloading a copy of a project",
    "git checkout": "Switching to another version of the project", "git switch": "Switching to another version of the project",
    "git branch": "Working with the project's branches", "git merge": "Combining changes", "git rebase": "Combining changes",
    "git stash": "Setting changes aside", "git reset": "Undoing changes", "git restore": "Undoing changes",
    "gh": "Working with GitHub",
    "pytest": TESTS, "unittest": TESTS, "tox": TESTS, "jest": TESTS, "vitest": TESTS, "rspec": TESTS, "npm test": TESTS,
    "cargo test": TESTS, "go test": TESTS, "swift test": TESTS, "dotnet test": TESTS, "mvn test": TESTS, "gradle test": TESTS,
    "make test": TESTS, "xcodebuild test": TESTS,
    "make": BUILD, "cmake": BUILD, "xcodebuild": BUILD, "gradle": BUILD, "npm build": BUILD, "cargo build": BUILD, "go build": BUILD,
    "swift build": BUILD, "dotnet build": BUILD, "mvn package": BUILD, "gradle build": BUILD,
    "ruff": TIDY, "eslint": TIDY, "mypy": TIDY, "npm lint": TIDY, "cargo clippy": TIDY,
    "black": "Tidying up the code", "prettier": "Tidying up the code",
    "pip install": INSTALL, "npm install": INSTALL, "npm ci": INSTALL, "npm add": INSTALL, "uv add": INSTALL, "uv sync": INSTALL,
    "poetry install": INSTALL, "brew install": INSTALL, "apt install": INSTALL, "apt-get install": INSTALL, "cargo add": INSTALL,
    "python": SCRIPT, "node": SCRIPT, "ruby": SCRIPT, "perl": SCRIPT, "bash": SCRIPT, "sh": SCRIPT, "zsh": SCRIPT,
    "ls": "Looking at the files in this folder", "tree": "Looking at the files in this folder",
    "cat": READ, "head": READ, "tail": READ, "less": READ, "more": READ, "bat": READ, "wc": READ, "sed": READ,
    "grep": "Searching through the files", "rg": "Searching through the files", "ag": "Searching through the files",
    "find": "Looking for files", "fd": "Looking for files", "diff": "Comparing files",
    "mkdir": "Creating a folder", "touch": "Creating a file", "tee": "Writing a file", "rm": "Deleting files",
    "rmdir": "Deleting files", "mv": "Moving files", "cp": "Copying files", "chmod": "Changing who can use a file",
    "curl": "Getting something from the internet", "wget": "Getting something from the internet",
    "ssh": "Connecting to another computer", "kill": "Stopping a program", "pkill": "Stopping a program",
    "tar": "Packing or unpacking files", "unzip": "Unpacking files", "zip": "Packing files", "which": "Checking what's installed",
    "ps": "Looking at what's running",
}
# Steps a brain's words may stand in for. Anything not listed, an unknown program included, could be changing something.
MAX_STEPS_CHARS = 280
LOOKS_ONLY = {"Checking what changed in the project", "Looking at the changes", "Looking through the project's history",
              "Looking at an earlier change", "Checking how the project is set up", READ, "Searching through the files",
              "Looking for files", "Comparing files", "Looking at the files in this folder", "Checking what's installed",
              "Looking at what's running"}
FIND_CHANGES = {"-delete", "-exec", "-execdir", "-ok", "-okdir", "-fprint", "-fprintf", "-fls"}
SAME_PROGRAM = {"pip3": "pip", "pnpm": "npm", "yarn": "npm", "bun": "npm", "gradlew": "gradle"}
# Words that only say how the next word runs.
WRAPPERS = {"sudo", "env", "time", "nohup", "nice", "command", "exec", "xargs", "caffeinate",
            "do", "then", "else", "if", "elif", "while", "until", "!", "{"}
# Steps that do nothing worth mentioning, unless they write a file.
QUIET = {"cd", "pushd", "popd", "pwd", "export", "set", "unset", "local", "echo", "printf", "true", "false", ":", "sleep", "wait",
         "clear", "source", ".", "test", "[", "for", "case", "done", "fi", "esac", "}"}
# After a pipe, these only trim or sort what the step before printed.
FILTERS = {"head", "tail", "wc", "sort", "uniq", "cut", "tr", "grep", "rg", "awk", "sed", "cat", "less", "more", "jq", "column", "nl"}
# The text fed to a command isn't commands. With no end marker in what we read, it runs to the end.
_HEREDOC = re.compile(r"""<<-?\s*['"]?(\w+)['"]?([^\n]*)\n(?:.*?\n[ \t]*\1[ \t]*(?=\n|$)|.*$)""", re.S)


def _shell_steps(script: str) -> list[tuple[list[str], bool]]:
    """A script's commands: each one's words, and whether it reads from a pipe. A quote with no end runs to the end."""
    steps: list[tuple[list[str], bool]] = []
    words: list[str] = []
    word, quote, piped, i = "", "", False, 0
    while i < len(script):
        char, following = script[i], script[i + 1:i + 2]
        i += 1
        if quote:
            if char == quote:
                quote = ""
            elif char == "\\" and quote == '"':
                word, i = word + following, i + 1
            else:
                word += char
        elif char in "'\"":
            quote = char
        elif char == "\\":
            word, i = word + following.replace("\n", ""), i + 1
        elif char == "#" and not word:
            while i < len(script) and script[i] != "\n":
                i += 1
        elif char in " \t\r":
            words, word = words + [word] if word else words, ""
        elif char == "&" and (word.endswith(">") or following == ">"):  # 2>&1 and &>file aren't a new step
            word += char
        elif char in ";|&\n()":
            words, word = words + [word] if word else words, ""
            if words:
                steps.append((words, piped))
                words = []
            elif char == "\n":
                continue  # a pipe can carry on over a new line
            piped = char == "|" and following != "|"
            if following == char or (char, following) == ("|", "&"):
                i += 1
        else:
            word += char
    words = words + [word] if word else words
    return steps + [(words, piped)] if words else steps


def _writes_a_file(words: list[str]) -> bool:
    for position, word in enumerate(words):
        match = re.match(r">>?(.*)", word)
        if match and (match[1] or "".join(words[position + 1:position + 2])) != "/dev/null":
            return True
    return False


def _say_step(words: list[str], piped: bool) -> str | None:
    """One command in plain words, or None if it isn't worth mentioning."""
    words = list(words)
    while words and (words[0] in WRAPPERS or re.match(r"\w+=", words[0])):
        if words.pop(0) in WRAPPERS:
            while words and words[0].startswith("-"):
                words.pop(0)
    if not words:
        return None
    program = words[0].rsplit("/", 1)[-1]
    rest = words[1:]
    if program in ("cat", *QUIET) and _writes_a_file(rest):
        return "Writing a file"
    if program in QUIET or (piped and program in FILTERS):
        return None
    if program in SHELLS and rest[:1] and rest[0] in ("-c", "-lc") and rest[1:]:  # how Codex runs everything
        return _say_script(rest[1])
    if program in ("npx", "bunx", "uvx"):
        return _say_step(rest, False)
    if " ".join(words[:2]) in ("uv run", "poetry run", "pipenv run", "bundle exec"):
        return _say_step(rest[1:], False)
    if re.fullmatch(r"python[\d.]*", program):
        if rest[:1] == ["-m"]:
            return _say_step(rest[1:], False)
        program = "python"
    if program == "sed" and any(word.startswith("-i") for word in rest):
        return "Editing a file"
    if program == "find" and FIND_CHANGES.intersection(rest):
        return "Changing files with find"
    name = SAME_PROGRAM.get(program, program)
    while name == "git" and rest[:1] and rest[0] in ("-C", "-c"):
        rest = rest[2:]
    if name == "npm" and rest[:1] == ["run"]:
        rest = rest[1:]
    phrase = COMMAND_WORDS.get(f"{name} {rest[0]}" if rest else name) or COMMAND_WORDS.get(name) or f"Running {short_command(words)}"
    return "Writing a file" if phrase in LOOKS_ONLY and _writes_a_file(rest) else phrase


def _script_phrases(script: str) -> list[str]:
    said: list[str] = []
    for words, piped in _shell_steps(_HEREDOC.sub(r"\2", script[:MAX_SCAN_CHARS])):
        phrase = _say_step(words, piped)
        if phrase and phrase not in said:
            said.append(phrase)
    return said


def _only_looks(script: str) -> bool:
    return len(script) <= MAX_SCAN_CHARS and all(phrase in LOOKS_ONLY for phrase in _script_phrases(script))


def _in_a_line(phrases: list[str], more: bool) -> str:
    text = ", then ".join(phrase[0].lower() + phrase[1:] if position else phrase for position, phrase in enumerate(phrases))
    return preview(f"{text}, and more" if more else text, MAX_STEPS_CHARS)


def _say_script(script: str) -> str:
    """The steps that matter, so `ls; rm -rf build` can't look like just `ls`. Only a step that just looks can go unnamed."""
    said = _script_phrases(script)
    changing = [phrase for phrase in said if phrase not in LOOKS_ONLY]
    room = [phrase for phrase in said if phrase in LOOKS_ONLY][:max(0, 2 - len(changing))]
    shown = [phrase for phrase in said if phrase in changing or phrase in room]
    return _in_a_line(shown or ["Running a command"], len(shown) < len(said) or len(script) > MAX_SCAN_CHARS)


def _say_changes(script: str) -> str:
    """What to say next to a brain's own words: what the step changes. It has said the rest."""
    said = _script_phrases(script)
    changing = [phrase for phrase in said if phrase not in LOOKS_ONLY]
    return _in_a_line(changing or said[:2] or ["Running a command"], len(script) > MAX_SCAN_CHARS)


# ----------------------------------------------------------------------------- saying a tool in plain words
COMMAND_TOOLS = {"bash", "shell"}
BRAIN_SAYS = {*COMMAND_TOOLS, "agent", "task"}  # tools whose `description` says what the brain is doing
LONG_COMMAND_CHARS = 160
FILE_TOOLS = {"read_file": "Reading", "read": "Reading", "write_file": "Writing", "write": "Writing", "edit_file": "Editing",
              "edit": "Editing", "multiedit": "Editing", "notebookedit": "Editing", "delete_file": "Deleting"}
TOOL_WORDS = {
    "glob": "Looking for files",
    "notify": "Sending you a message",
    "channel_status": "Checking your chat channels",
    "use_skill": "Following a saved skill",
    "create_skill": "Saving a new skill",
    "record_lesson": "Writing down a lesson",
    "lesson_applied": "Noting that a lesson was used",
    "recall_lessons": "Looking through past lessons",
    "share_experience": "Sharing a lesson",
    "set_statusline": "Changing the status line",
    "change_settings": "Rearranging my own garden",
    "show_settings": "Looking over my own settings",
    "undo_settings_change": "Putting a setting back as it was",
    "propose_delegation": "Suggesting a helper for this job",
    "draft_mission": "Drafting a plan for you to approve",
    "draft_watch": "Drafting a check for you to approve",
    "recall_chats": "Looking through earlier chats",
    "new_chat": "Starting a fresh chat",
    "whats_new": "Checking what's new in mishmish",
    "transcribe_audio": "Listening to a recording",
    "manage_voice": "Looking after voice messages",
    "write_note": "Adding to today's notes",
    "queue_request": "Saving this request for later",
    "brain_status": "Checking which brains are back",
    "show_queue": "Looking at what is waiting",
    "mishmish_help": "Looking it up in the help",
    "agent": "Asking a helper",
    "task": "Asking a helper",
    "todowrite": "Updating the to-do list",
}


def _file_name(path: Any) -> str:
    """The name without its folders, which say little and make the line long."""
    return preview(re.split(r"[/\\]", str(path).rstrip("/\\"))[-1], 60)


def _files(args: dict) -> str:
    listed = args.get("files")
    paths = listed if isinstance(listed, (list, tuple)) else [listed or args.get("path") or args.get("file_path") or args.get("notebook_path")]
    names = [name for name in (_file_name(path) for path in paths if isinstance(path, str) and path) if name]
    if not names:
        return "a file"
    return f"{len(names)} files" if len(names) > 3 else " and ".join([", ".join(names[:-1]), names[-1]] if names[:-1] else names)


def _folder(path: Any) -> str:
    name = _file_name(path) if isinstance(path, str) else ""
    return f"Looking through the {name} folder" if name.strip(".") else "Looking through the project's files"


def _web_page(url: Any) -> str:
    try:
        host = urlparse(str(url)).hostname
    except ValueError:
        host = None
    return f"Reading a page from {preview(host, 60)}" if host else "Reading a web page"


def _searching(where: str, words: Any) -> str:
    return f"Searching {where} for “{preview(words, 60)}”" if isinstance(words, str) and words.strip() else f"Searching {where}"


def _without_shell_wrapper(command: Any) -> str:
    """Codex runs everything as `/bin/zsh -lc '...'`. What you want to read is the part in the quotes."""
    words = list(command) if isinstance(command, (list, tuple)) else None
    if words is None:
        command = str(command)
        try:
            words = shlex.split(command) if len(command) <= MAX_SCAN_CHARS else []
        except ValueError:  # a quote with no end
            words = []
    if len(words) == 3 and str(words[0]).rsplit("/", 1)[-1] in SHELLS and words[1] in ("-c", "-lc"):
        return str(words[2])
    return " ".join(map(str, command)) if isinstance(command, (list, tuple)) else command


def exact_command(name: Any, args: Any = None) -> str:
    """The command itself, for someone who asked to see commands. "" for anything else. Secrets are hidden, as best we can."""
    if not isinstance(args, dict) or str(name or "").rsplit("__", 1)[-1].lower() not in COMMAND_TOOLS:
        return ""
    command = args.get("command")
    return preview(_without_shell_wrapper(command), LONG_COMMAND_CHARS) if command else ""


def describe(name: Any, args: Any = None) -> str:
    """One plain sentence for what a tool call is doing. This runs inside a turn, so whatever it's given, it never fails."""
    args = args if isinstance(args, dict) else {}
    tool = str(name or "").rsplit("__", 1)[-1].lower()  # Claude Code says mcp__mishmish__notify, and `Bash`
    own_words = args.get("description")  # on other tools this field is about something else, and can hold private text
    own_words = preview(own_words) if tool in BRAIN_SAYS and isinstance(own_words, str) and own_words.strip() else ""
    if tool in COMMAND_TOOLS:
        command = args.get("command")
        script = shlex.join(map(str, command)) if isinstance(command, (list, tuple)) else str(command or "")
        if own_words and _only_looks(script):
            return own_words
        if not own_words:
            return _say_script(script)
        ours = _say_changes(script)
        return f"{own_words} ({ours[0].lower()}{ours[1:]})"
    if own_words:
        return own_words
    if tool in FILE_TOOLS:
        return f"{FILE_TOOLS[tool]} {_files(args)}"
    if tool in ("list_dir", "ls"):
        return _folder(args.get("path"))
    if tool in ("web_fetch", "webfetch"):
        return _web_page(args.get("url"))
    if tool in ("web_search", "websearch"):
        return _searching("the web", args.get("query"))
    if tool == "grep":
        return _searching("the files", args.get("pattern"))
    if tool == "setup_channel":
        channel = args.get("channel")
        return f"Setting up {preview(channel, 30)}" if isinstance(channel, str) and channel else "Setting up a chat channel"
    return TOOL_WORDS.get(tool) or f"Using {preview(tool.replace('_', ' '), 40).strip() or 'a tool'}"
