# Making a release

1. Set `version` in `pyproject.toml`, commit, push to `main`, wait for the tests.
2. Tag and push the tag:

       git tag v0.1.0
       git push origin v0.1.0

   `.github/workflows/release.yml` then builds the wheel and source archive, a
   Windows portable build (PyInstaller, a zip holding `qmeld.exe`), smoke-tests the
   portable build, attaches all three to a GitHub release, and publishes the wheel
   and source archive to PyPI.

## One-time setup for PyPI (done on pypi.org, not in this repository)

The workflow publishes with PyPI's trusted publishing, so no token is stored.

1. Create an account on pypi.org and turn on two-factor authentication.
2. Account settings > Publishing > "Add a new pending publisher":
   project name `qmeld`, owner `AI4Engr`, repository `qmeld`, workflow `release.yml`,
   environment `pypi`.
3. In the GitHub repository: Settings > Environments > New environment `pypi`
   (optionally require your approval before it runs).

Until this is done the `pypi` job fails and the GitHub release still works.

## Checking a build by hand

    python -m pip install build twine pyinstaller
    python -m build && python -m twine check dist/*
    pyinstaller --noconfirm --windowed --name qmeld maint/launcher.py

The portable build is windowed: started from a console it prints nothing (use the
`qmeld` command from a pip install for `--help`, scripts and `git mergetool`
output). Its exit code as a Git merge tool has not been tested; use the pip
install for that.
