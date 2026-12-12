# AGENTS.md — agent context for `project-setup-tool`

A Python tool that scaffolds a new Python project from one of 20 profiles: a directory, a uv virtual environment, a Git repository, ruff, VS Code settings, a Dockerfile and the dependencies installed. It ships as a PyQt6 window (`pst`) and as a command line program (`pst-cli`), and both drive the same pipeline in `setup_service.py`.

This file is what a session needs to work on the project without reading all of it.

## Run / build / test

```bash
uv sync                  # install
uv run ruff check .      # lint
uv run --dev pytest -v   # run the tests, 170 of them
uv run pst               # run the window
uv run pst-cli --list    # list the profiles
uv run pst-cli my-api fastapi --no-editor   # scaffold one project
```

Python 3.10 or newer. There is no build step: `pyproject.toml` uses setuptools, and `pst` and `pst-cli` come from `[project.scripts]`.

## Where things live

| Path | What it holds |
| --- | --- |
| `app.py` | The PyQt6 window: the form, the profile drop-down, the output console, the progress bar. |
| `cli.py` | The argparse front end: `--list`, `--no-editor`, `--dir`, and the positional `NAME` and `PROFILE`. |
| `setup_service.py` | The pipeline. Nine steps, no Qt import, and the only module that runs `uv`, `git` and `requests`. |
| `profiles.py` | The 20 profile classes, `BaseProfile`, `ProfileContext` and the `ALL_PROFILES` list. |
| `generators.py` | The writers the profiles share: README, Dockerfile, compose file, requirements, ruff, VS Code. |
| `editor.py` | The editor search and the file explorer fallback. |
| `tests/` | 170 tests over the profiles, the generators, the CLI and the subprocess calls. |
| `run.sh`, `run.bat` | Launchers that call `uv run pst`. |
| `.github/workflows/ci.yml` | The CI: install uv, run ruff, then `uv run --dev pytest -v`. |

## Traps

- **Subprocess steps are cancellable.** `_run_command` polls the cancel event
  via `communicate(timeout=...)` and kills the child on cancel, so Abort and
  Ctrl-C stop a long `uv pip install` instead of waiting for it. The tests
  mock `subprocess.Popen`, not `subprocess.run`; keep it that way.
- **Profile numbers are pinned to slugs.** `PROFILE_NUMBERS` in
  `profiles.py` maps each slug to its stable user-facing number, independent
  of its position in `ALL_PROFILES`. A new profile gets the next free number
  there, wherever its class sits in the list.
- **Test packages live in `requirements-dev.txt`.** Every profile writes its
  runtime deps to `requirements.txt` and `_BASE_TEST_DEPS` to
  `requirements-dev.txt`; the pipeline installs both into the venv, Docker
  images only ever copy `requirements.txt`.
- **Cleanup only removes what the run created.** `SetupService.run` deletes
  the project directory on failure/cancel only when that run created it
  (`_created_dir`) and it sits directly inside the base path. A pre-existing
  directory is never removed; it fails fast with `FileExistsError` instead.
- **`SetupService.run` returns a bool.** `True` on success, `False` on failure
  or cancel. `cli.main` turns that into exit codes 0/1 (130 on Ctrl-C); the
  window only shows the emitted `ERROR:`/`INFO:` messages.
- **The `.gitignore` download has an offline fallback.** A network error or a
  non-200 response writes the built-in `FALLBACK_GITIGNORE` template in
  `setup_service.py` and the run continues; only a clean 200 replaces it.
- **Widget state is snapshotted before the worker thread starts.** `run_setup`
  runs off the UI thread and must never read widgets; `create_project`
  captures name/profile/base path/editor flag into `_run_*` attributes.

## Style / safety rails

- **Keep `setup_service.py` free of Qt.** The command line and the tests
  import it without a display, and the pipeline is the unit both front ends
  share.
- **Profiles write files, they do not run commands.** Every subprocess call
  lives in `setup_service.py`, and `tests/test_subprocess_calls.py` patches
  them there.
- **A profile carries a label, a slug and a list of dependencies.** The tests
  require the slug to be unique, lowercase, and alphanumeric apart from
  hyphens.
- **The GUI hints must name real packages.** `PROFILE_HINTS` in `app.py` is
  pinned by `tests/test_reliability.py` against the actual profile deps.
- **Comments explain why, never what.**
- **No emoji in any file.**

## Where the product truth lives

`PRODUCT.md` holds it. Read it before changing what the tool produces, and
write the change there when the behaviour changes.
