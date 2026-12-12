"""Project setup pipeline.

SetupService is a plain Python class with no Qt dependency.
The GUI wires Qt signals in as ``on_message`` / ``on_progress`` callbacks.
"""

from __future__ import annotations

import os
import re
import shutil
import subprocess
import threading
from typing import Callable

import requests

from editor import open_in_editor
from generators import create_ruff_config, setup_vscode
from profiles import ALL_PROFILES, ProfileContext

GITIGNORE_URL = (
    "https://raw.githubusercontent.com/github/gitignore/main/Python.gitignore"
)

# Built-in template used when the network download is unavailable, so a
# missing connection never aborts an otherwise reproducible setup run.
FALLBACK_GITIGNORE = """\
# Python
__pycache__/
*.py[cod]
*$py.class
.Python
.venv/
venv/
ENV/
.env
*.log

# Packaging / build
build/
dist/
*.egg-info/
.eggs/

# Test / tooling caches
.pytest_cache/
.mypy_cache/
.ruff_cache/
.coverage
htmlcov/

# Editors
.idea/
.vscode/
"""

_INVALID_NAME_RE = re.compile(r'[\\/:*?"<>|\x00-\x1f]')
_MAX_NAME_LENGTH = 128
_RESERVED_NAMES = (
    {"CON", "PRN", "AUX", "NUL"}
    | {f"COM{i}" for i in range(1, 10)}
    | {f"LPT{i}" for i in range(1, 10)}
)


def default_base_path() -> str:
    """Return the base directory, reading the environment at call time."""
    return os.environ.get(
        "PROJECT_BASE_PATH", os.path.join(os.path.expanduser("~"), "projects")
    )


# Kept for backwards compatibility with existing imports.
BASE_PATH: str = default_base_path()


def validate_project_name(name: str) -> str | None:
    """Return an error message when *name* cannot be used, else ``None``."""
    if not name or not name.strip():
        return "Project name cannot be empty."
    if name != name.strip():
        return "Project name must not have leading or trailing whitespace."
    if name.endswith("."):
        return "Project name must not end with a dot."
    if _INVALID_NAME_RE.search(name) or ".." in name:
        return 'Project name contains invalid characters (\\/:*?"<>| or ..).'
    if len(name) > _MAX_NAME_LENGTH:
        return f"Project name is too long (maximum {_MAX_NAME_LENGTH} characters)."
    if name.split(".")[0].upper() in _RESERVED_NAMES:
        return f'Project name "{name}" is a reserved device name.'
    return None


class SetupService:
    """Executes the full project-setup pipeline step by step."""

    def __init__(
        self,
        project_name: str,
        profile_index: int,
        on_message: Callable[[str], None],
        on_progress: Callable[[int], None],
        cancel_event: threading.Event,
        open_editor: bool = True,
        base_path: str | None = None,
    ) -> None:
        error = validate_project_name(project_name)
        if error:
            raise ValueError(error)
        try:
            self._profile_cls = ALL_PROFILES[profile_index]
        except (IndexError, TypeError):
            raise ValueError(f"Unknown profile index: {profile_index!r}.") from None
        self._name = project_name
        self._emit = on_message
        self._progress = on_progress
        self._cancel = cancel_event
        self._open_editor = open_editor
        self._base_path = (
            os.path.abspath(base_path) if base_path else default_base_path()
        )
        self._project_dir: str = ""
        self._venv_dir: str = ""
        self._created_dir = False

    # ------------------------------------------------------------------
    # Public entry point
    # ------------------------------------------------------------------

    def run(self) -> bool:
        """Run the full setup.

        Returns ``True`` on success and ``False`` when the run failed or was
        cancelled. Exceptions are reported via ``on_message``; a directory
        this run created is removed again so a retry can succeed.
        """
        total = 9
        step = 0

        def advance() -> None:
            nonlocal step
            step += 1
            self._progress(int(step / total * 100))

        def check() -> None:
            if self._cancel.is_set():
                raise InterruptedError("Setup cancelled by user.")

        try:
            os.makedirs(self._base_path, exist_ok=True)
            self._project_dir = os.path.join(self._base_path, self._name)
            if os.path.dirname(os.path.abspath(self._project_dir)) != os.path.abspath(
                self._base_path
            ):
                raise ValueError("Project directory would fall outside the base path.")
            if os.path.exists(self._project_dir):
                raise FileExistsError(
                    f'Project directory "{self._project_dir}" already exists.'
                )
            os.makedirs(self._project_dir)
            self._created_dir = True
            self._emit(f'SUCCESS: Created project directory "{self._project_dir}".')
            advance()
            check()

            self._venv_dir = os.path.join(self._project_dir, ".venv")
            result = self._run_command(
                ["uv", "venv", self._venv_dir],
                self._project_dir,
                "Creating the virtual environment",
            )
            if result.stderr:
                self._emit(result.stderr.strip())
            self._emit("SUCCESS: Virtual environment created.")
            advance()
            check()

            self._download_gitignore()
            advance()
            check()

            self._init_git()
            advance()
            check()

            create_ruff_config(self._project_dir)
            self._emit("SUCCESS: ruff.toml created.")
            advance()
            check()

            ctx = ProfileContext(project_name=self._name, emit=self._emit)
            self._profile_cls().setup(self._project_dir, ctx)
            advance()
            check()

            setup_vscode(self._project_dir)
            self._emit("SUCCESS: VS Code settings configured.")
            advance()
            check()

            self._install_dependencies()
            advance()
            check()

            if self._open_editor:
                _ok, msg = open_in_editor(self._project_dir)
                self._emit(msg)
            advance()
            return True

        except InterruptedError as e:
            self._emit_safely(f"INFO: {e}")
            self._cleanup()
            return False
        except Exception as e:
            self._emit_safely(f"ERROR: {e}")
            self._cleanup()
            return False

    def _emit_safely(self, msg: str) -> None:
        """Report a terminal message without letting the reporter mask cleanup."""
        try:
            self._emit(msg)
        except Exception:
            pass

    # ------------------------------------------------------------------
    # Individual steps — also tested directly in unit tests
    # ------------------------------------------------------------------

    def _cleanup(self) -> None:
        """Remove the project directory, but only one this run created."""
        if not self._created_dir or not self._project_dir:
            return
        target = os.path.abspath(self._project_dir)
        base = os.path.abspath(self._base_path)
        if os.path.dirname(target) != base or not os.path.isdir(target):
            return
        try:
            shutil.rmtree(target)
            self._emit_safely(f'INFO: Removed incomplete project directory "{target}".')
        except OSError as e:
            self._emit_safely(
                f"ERROR: Could not remove incomplete project directory: {e}"
            )

    def _run_command(
        self, args: list[str], cwd: str, label: str
    ) -> subprocess.CompletedProcess:
        """Run a subprocess, honouring cancellation while it runs.

        communicate() is retried on timeout (the documented pattern), which
        both drains the pipes and lets the cancel event kill a long-running
        step such as `uv pip install` instead of waiting for it to finish.
        """
        try:
            proc = subprocess.Popen(
                args,
                cwd=cwd,
                stdout=subprocess.PIPE,
                stderr=subprocess.PIPE,
                text=True,
            )
        except FileNotFoundError as e:
            raise RuntimeError(
                f"{label} failed: '{args[0]}' was not found. "
                "Install uv and Git, then try again."
            ) from e
        while True:
            try:
                stdout, stderr = proc.communicate(timeout=0.1)
                break
            except subprocess.TimeoutExpired:
                if self._cancel.is_set():
                    proc.kill()
                    proc.communicate()
                    raise InterruptedError("Setup cancelled by user.") from None
        if proc.returncode != 0:
            detail = (stderr or stdout or "").strip()
            raise RuntimeError(f"{label} failed: {detail}")
        return subprocess.CompletedProcess(args, proc.returncode, stdout, stderr)

    def _download_gitignore(self) -> None:
        try:
            response = requests.get(
                GITIGNORE_URL, timeout=10, headers={"User-Agent": "project-setup-tool"}
            )
        except requests.RequestException:
            self._write_fallback_gitignore()
            return
        if response.status_code != 200 or not response.text.strip():
            self._write_fallback_gitignore()
            return
        with open(
            os.path.join(self._project_dir, ".gitignore"), "w", encoding="utf-8"
        ) as f:
            f.write(response.text)
        self._emit("SUCCESS: .gitignore downloaded.")

    def _write_fallback_gitignore(self) -> None:
        with open(
            os.path.join(self._project_dir, ".gitignore"), "w", encoding="utf-8"
        ) as f:
            f.write(FALLBACK_GITIGNORE)
        self._emit(
            "INFO: .gitignore download unavailable — "
            "wrote the built-in Python template."
        )

    def _init_git(self) -> None:
        result = self._run_command(
            ["git", "init"], self._project_dir, "Initialising the Git repository"
        )
        if result.stdout:
            self._emit(result.stdout.strip())
        self._emit("SUCCESS: Git repository initialized.")

    def _install_dependencies(self) -> None:
        self._emit("INFO: Installing dependencies...")
        python_bin = (
            os.path.join(self._venv_dir, "Scripts", "python.exe")
            if os.name == "nt"
            else os.path.join(self._venv_dir, "bin", "python")
        )
        if not os.path.exists(python_bin):
            raise RuntimeError(
                f"Virtual environment Python runtime not found: {python_bin}"
            )
        args = [
            "uv",
            "pip",
            "install",
            "--python",
            python_bin,
            "-r",
            "requirements.txt",
        ]
        if os.path.exists(os.path.join(self._project_dir, "requirements-dev.txt")):
            args += ["-r", "requirements-dev.txt"]
        result = self._run_command(args, self._project_dir, "Installing dependencies")
        if result.stderr:
            self._emit(result.stderr.strip())
        self._emit("SUCCESS: Dependencies installed.")
