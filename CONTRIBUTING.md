# Contributing to mishmish

Thanks for wanting to help. mishmish is small and personal, so the bar is simple: keep it understandable.

## Set up

```bash
git clone https://github.com/spyamine/mishmish.git && cd mishmish
python3 -m venv .venv && source .venv/bin/activate    # Windows: .venv\Scripts\activate
pip install -e ".[dev]"
python -m pytest
```

The tests use fake brains and fake chat APIs: no API keys, no internet. The longer guide is
[docs/DEVELOPING.md](docs/DEVELOPING.md) and the code tour is [docs/ARCHITECTURE.md](docs/ARCHITECTURE.md).

## Sending a change

1. Open an issue first for anything big, so we agree before you spend the time.
2. Make a branch, keep the change focused, and add or update a test that fails without it.
3. Run `python -m pytest` and make sure it passes. CI runs it on Linux, macOS and Windows (Python 3.10 and 3.13).
4. Open a pull request and say what changed and why, in plain words.

## House rules

- **Every feature gets a dashboard button too**, and the dashboard shows what is really on disk.
- **Tests must not depend on your computer** (its OS, GPU, installed tools). Pin what they assume.
- **Safety defaults stay safe.** Changes that loosen `careful` mode, the sandbox or the settings guard need a clear reason.
- Keep mishmish's voice in anything users read. Short, warm, no jargon.
- Never commit credentials, `.mishmish/` folders or conversation history.

## Security problems

Don't open a public issue. See [SECURITY.md](SECURITY.md).

By contributing you agree your work is released under the [MIT license](LICENSE).
