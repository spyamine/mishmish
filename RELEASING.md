# Releasing mishmish

Installers and `mishmish update` follow the newest tag named `vX.Y.Z`. Testers who want the newest code use
`MISHMISH_CHANNEL=main` (installer) or `mishmish update --main`.

1. **Bump the version** in `pyproject.toml` and `src/mishmish/__init__.py` (they must match).
2. **Update the changelog:** add an entry at the top of `src/mishmish/assets/CHANGELOG.md`
   (`## YYYY-MM-DD · A short title`), written for people who use mishmish.
3. **Run the tests** (`pytest`) and make sure they pass on `main`.
4. **Tag it:** `git tag vX.Y.Z` on the commit you tested, then `git push origin vX.Y.Z`.
   The tag workflow builds the package and attaches it to the run.
5. **Make a GitHub release** from that tag (this is also what the installer falls back to without git).
6. **PyPI** is a manual step: `python -m build && twine upload dist/*`.

Tags are never moved or deleted once pushed. Fix a bad release with a new version.
