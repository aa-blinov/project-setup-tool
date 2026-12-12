"""Pure file-generation helpers.

All functions are stateless and have no Qt or subprocess dependency.
They can be imported by profiles, SetupService, and tests alike.
"""

from __future__ import annotations

import json
import os


def _write(project_dir: str, relative_path: str, content: str) -> None:
    """Write *content* to *relative_path* inside *project_dir*, creating parents."""
    full = os.path.join(project_dir, *relative_path.split("/"))
    os.makedirs(os.path.dirname(full), exist_ok=True)
    with open(full, "w", encoding="utf-8") as fh:
        fh.write(content)


def create_ruff_config(project_dir: str) -> None:
    """Write ruff.toml with standard lint rules."""
    _write(
        project_dir,
        "ruff.toml",
        'line-length = 88\n\n[lint]\nselect = ["E", "F", "W", "B", "C"]\nignore = []\n',
    )


def _write_requirements(project_dir: str, filename: str, packages: list[str]) -> None:
    """Write *packages* to *filename*, one per line, duplicates removed."""
    seen: set[str] = set()
    unique: list[str] = []
    for pkg in packages:
        pkg = pkg.strip()
        if pkg and pkg not in seen:
            seen.add(pkg)
            unique.append(pkg)
    content = "\n".join(unique) + ("\n" if unique else "")
    _write(project_dir, filename, content)


def create_requirements(project_dir: str, packages: list[str]) -> None:
    """Write runtime dependencies to requirements.txt."""
    _write_requirements(project_dir, "requirements.txt", packages)


def create_dev_requirements(project_dir: str, packages: list[str]) -> None:
    """Write test/dev dependencies to requirements-dev.txt.

    Kept out of requirements.txt so Docker images built from the generated
    project do not carry test tooling; the setup pipeline still installs
    both files into the project venv.
    """
    _write_requirements(project_dir, "requirements-dev.txt", packages)


def create_readme(project_dir: str, project_name: str, run_command: str) -> None:
    """Write README.md with How-to-Run and Docker sections."""
    if "streamlit" in run_command:
        docker_run = f"docker run -p 8501:8501 {project_name}\n"
    elif "uvicorn" in run_command:
        docker_run = f"docker run -p 8000:8000 {project_name}\n"
    elif "jupyter" in run_command:
        docker_run = f"docker run -p 8888:8888 {project_name}\n"
    elif "flask" in run_command:
        docker_run = f"docker run -p 5000:5000 {project_name}\n"
    else:
        docker_run = f"docker run --rm {project_name}\n"

    content = (
        f"# {project_name}\n\n"
        "## How to Run\n"
        "\n"
        f"{run_command}\n"
        "\n"
        "## How to Run Tests\n"
        "\n"
        "pip install -r requirements-dev.txt\n"
        "\n"
        "pytest\n"
        "\n"
        "## Docker Usage\n"
        "### Build Docker Image\n"
        "\n"
        f"docker build -t {project_name} .\n"
        "\n"
        "### Run Docker Container\n"
        "\n" + docker_run + "\n"
        "## Docker Compose Usage\n"
        "\n"
        "docker-compose up --build\n"
        "\n"
    )
    _write(project_dir, "README.md", content)


def create_docker_files(
    project_dir: str,
    command: str | None,
    is_data_project: bool = False,
    is_fastapi: bool = False,
    port: int | None = None,
) -> None:
    """Write Dockerfile and docker-compose.yml."""
    if is_data_project:
        _write(
            project_dir,
            "Dockerfile",
            "FROM jupyter/base-notebook:python-3.11.6\n"
            "COPY notebooks/ /home/jovyan/work/\n",
        )
        _write(
            project_dir,
            "docker-compose.yml",
            "services:\n"
            "  jupyter:\n"
            "    build: .\n"
            "    ports:\n"
            '      - "8888:8888"\n'
            "    volumes:\n"
            "      - ./notebooks:/home/jovyan/work\n",
        )
        return

    if command:
        cmd_list = command.split()
        cmd_part = "CMD [" + ", ".join(f'"{a}"' for a in cmd_list) + "]\n"
    else:
        cmd_part = 'CMD ["python", "app/main.py"]\n'

    _write(
        project_dir,
        "Dockerfile",
        "FROM python:3.12-slim\n"
        "COPY --from=ghcr.io/astral-sh/uv:latest /uv /usr/local/bin/uv\n"
        "WORKDIR /app\n"
        "COPY requirements.txt .\n"
        "RUN uv pip install --system --no-cache -r requirements.txt\n"
        "COPY . .\n" + cmd_part,
    )

    compose = "services:\n  app:\n    build: .\n"
    effective_port = port if port is not None else (8000 if is_fastapi else None)
    if effective_port is not None:
        compose += f'    ports:\n      - "{effective_port}:{effective_port}"\n'
    if command:
        compose += f"    command: {command}\n"
    _write(project_dir, "docker-compose.yml", compose)


def setup_vscode(project_dir: str) -> None:
    """Write .vscode/settings.json with Python, ruff, and pytest settings."""
    settings: dict = {
        "python.defaultInterpreterPath": (
            ".venv\\Scripts\\python.exe" if os.name == "nt" else ".venv/bin/python"
        ),
        "editor.formatOnSave": True,
        "[python]": {"editor.defaultFormatter": "charliermarsh.ruff"},
        "ruff.enable": True,
        "python.testing.pytestEnabled": True,
        "python.testing.pytestArgs": ["tests"],
    }
    vscode_dir = os.path.join(project_dir, ".vscode")
    os.makedirs(vscode_dir, exist_ok=True)
    with open(os.path.join(vscode_dir, "settings.json"), "w", encoding="utf-8") as f:
        json.dump(settings, f, indent=4)
