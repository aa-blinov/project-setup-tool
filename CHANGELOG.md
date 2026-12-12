# Changelog

All notable changes to project-setup-tool. Versions are ordered newest first.

<!--
  The format is Keep a Changelog. Each entry says what changed and why it
  was worth changing.

  The traps do not go here. They go in AGENTS.md, because the changelog is
  read by the people who use the software and the traps are read by whoever
  works on the code next.
-->

## [Unreleased]

## 1.0.0 — 2026

### Added

- `--dir` on the command line, so the base directory is settable without the
  environment variable or the window's directory field.
- An offline fallback for the `.gitignore` download: when the network is
  unavailable, a built-in Python template is written and the run continues
  instead of failing.
- Cleanup on failure or cancellation: a run that does not finish removes the
  directory it created, so the same project name can be retried immediately.
  A pre-existing directory is never removed.
- CLI exit codes: 0 on success, 1 when the setup failed, 130 when cancelled.
- Stricter project-name validation (reserved Windows device names, trailing
  dots and whitespace, control characters, length limit), shared by the
  window, the command line and the pipeline itself.
- Ruff linting in the repository and in CI (`uv run ruff check .`), and the
  test suite now runs headless via the offscreen Qt platform by default.
- Test dependencies split out of `requirements.txt` into
  `requirements-dev.txt`. Both files are still installed into the generated
  project's venv, but Docker images built from it no longer carry pytest
  and friends.
- Stable profile numbers: the numbers shown in the command line and the
  window are pinned to profile slugs (`PROFILE_NUMBERS`), so reordering
  `ALL_PROFILES` cannot renumber a profile people already script against.

### Fixed

- Seven profile templates updated to the current library APIs after an
  audit against the latest releases: LangChain (`create_agent` instead of
  the removed `AgentExecutor`), LlamaIndex (`FunctionAgent` instead of
  `ReActAgent`), MCP SDK 2.x (`MCPServer` instead of `FastMCP`), Lambda
  (`aws-lambda-powertools[tracer]`, without which `Tracer` fails to
  import), Django (missing `TEMPLATES` setting, which made even
  `manage.py check` fail), and the PyPI/pytest-plugin templates (src layout
  not on the test path, and a marker test that relied on an old pytest
  internal). Streamlit's deprecated `use_container_width` became
  `width="stretch"`.
- Cancellation now takes effect while a step is running: a long
  `uv pip install` is killed when the run is aborted, instead of running
  to the end and only then stopping.
- The window moved from PyQt5 to PyQt6. PyQt5's Qt libraries have no wheel
  for macOS on Apple Silicon at all, which broke `uv sync` there; PyQt6
  ships native arm64 wheels, and the old `PyQt5-Qt5==5.15.2` override pin is
  gone with it.
- The command line no longer crashes on Windows consoles with a legacy code
  page (such as cp1251) when printing its status symbols.
- The profile hints in the window now name the packages the profiles
  actually install (Typer not Click, aiogram not python-telegram-bot, httpx
  and lxml not requests and Playwright, no seaborn or torch where none is
  installed).
- The progress bar now counts all nine steps instead of jumping from 88% to
  100.
- The Windows dark-mode platform argument is only passed on Windows.
- The Streamlit and Flask compose files now expose the ports those servers
  actually listen on (8501 and 5000).
- Duplicate entries in generated `requirements.txt` files are removed.
- Subprocess failures (missing `uv`/`git`, failed installs) now report the
  captured error output instead of an opaque exit status.
- The emoji in the generated Streamlit dashboard title is removed.
- `run.sh` and `run.bat` document the real positional CLI syntax.

## 0.1.0 — 2026

### Added

- The first release. What it does, in one paragraph, and what a user can
  do with it that they could not do before.
