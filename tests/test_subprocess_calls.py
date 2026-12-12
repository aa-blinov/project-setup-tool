import os
import subprocess
import sys
import threading
import time
from unittest.mock import patch, MagicMock

import pytest


def _mock_proc(stdout="", stderr="", returncode=0):
    proc = MagicMock()
    proc.communicate.return_value = (stdout, stderr)
    proc.returncode = returncode
    return proc


class TestDownloadGitignore:
    def test_success_writes_file(self, service, tmp_path):
        service._project_dir = str(tmp_path)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "*.pyc\n__pycache__/\n.env\n"
        with patch("setup_service.requests.get", return_value=mock_response):
            service._download_gitignore()
        assert (tmp_path / ".gitignore").exists()
        assert "*.pyc" in (tmp_path / ".gitignore").read_text()

    def test_timeout_is_set(self, service, tmp_path):
        service._project_dir = str(tmp_path)
        mock_response = MagicMock()
        mock_response.status_code = 200
        mock_response.text = "*.pyc\n"
        with patch(
            "setup_service.requests.get", return_value=mock_response
        ) as mock_get:
            service._download_gitignore()
        _args, kwargs = mock_get.call_args
        assert "timeout" in kwargs

    def test_http_failure_writes_fallback(self, service, tmp_path):
        service._project_dir = str(tmp_path)
        mock_response = MagicMock()
        mock_response.status_code = 404
        mock_response.text = "Not Found"
        with patch("setup_service.requests.get", return_value=mock_response):
            service._download_gitignore()
        content = (tmp_path / ".gitignore").read_text()
        assert ".venv/" in content
        assert "Not Found" not in content

    def test_network_error_writes_fallback(self, service, tmp_path):
        import requests

        service._project_dir = str(tmp_path)
        with patch(
            "setup_service.requests.get",
            side_effect=requests.ConnectionError("offline"),
        ):
            service._download_gitignore()
        assert ".venv/" in (tmp_path / ".gitignore").read_text()


class TestInitGit:
    def test_runs_git_init(self, service, tmp_path):
        service._project_dir = str(tmp_path)
        proc = _mock_proc(stdout="Initialized empty Git repository")
        with patch("setup_service.subprocess.Popen", return_value=proc) as mock_popen:
            service._init_git()
        cmd = mock_popen.call_args[0][0]
        assert cmd == ["git", "init"]

    def test_uses_correct_cwd(self, service, tmp_path):
        service._project_dir = str(tmp_path)
        proc = _mock_proc()
        with patch("setup_service.subprocess.Popen", return_value=proc) as mock_popen:
            service._init_git()
        kwargs = mock_popen.call_args[1]
        assert kwargs.get("cwd") == str(tmp_path)

    def test_pipes_and_text(self, service, tmp_path):
        service._project_dir = str(tmp_path)
        proc = _mock_proc()
        with patch("setup_service.subprocess.Popen", return_value=proc) as mock_popen:
            service._init_git()
        kwargs = mock_popen.call_args[1]
        assert kwargs.get("stdout") == subprocess.PIPE
        assert kwargs.get("stderr") == subprocess.PIPE
        assert kwargs.get("text") is True


class TestInstallDependencies:
    def _make_venv(self, tmp_path):
        """Create a minimal venv structure so the method can locate the Python binary."""
        venv_dir = tmp_path / ".venv"
        if os.name == "nt":
            bin_dir = venv_dir / "Scripts"
            python_bin = bin_dir / "python.exe"
        else:
            bin_dir = venv_dir / "bin"
            python_bin = bin_dir / "python"
        bin_dir.mkdir(parents=True)
        python_bin.touch()
        return str(venv_dir), str(python_bin)

    def test_calls_uv_pip_install(self, service, tmp_path):
        venv_dir, _python_bin = self._make_venv(tmp_path)
        service._project_dir = str(tmp_path)
        service._venv_dir = venv_dir
        with patch(
            "setup_service.subprocess.Popen", return_value=_mock_proc()
        ) as mock_popen:
            service._install_dependencies()
        cmd = mock_popen.call_args[0][0]
        assert cmd[0] == "uv"
        assert "pip" in cmd
        assert "install" in cmd

    def test_passes_python_binary_not_venv_dir(self, service, tmp_path):
        venv_dir, python_bin = self._make_venv(tmp_path)
        service._project_dir = str(tmp_path)
        service._venv_dir = venv_dir
        with patch(
            "setup_service.subprocess.Popen", return_value=_mock_proc()
        ) as mock_popen:
            service._install_dependencies()
        cmd = mock_popen.call_args[0][0]
        python_arg_index = cmd.index("--python") + 1
        passed = cmd[python_arg_index]
        assert passed == python_bin, (
            "Should pass the Python executable, not the venv directory"
        )

    def test_installs_requirements_txt(self, service, tmp_path):
        venv_dir, _ = self._make_venv(tmp_path)
        service._project_dir = str(tmp_path)
        service._venv_dir = venv_dir
        (tmp_path / "requirements.txt").write_text("pytest\n")
        with patch(
            "setup_service.subprocess.Popen", return_value=_mock_proc()
        ) as mock_popen:
            service._install_dependencies()
        cmd = mock_popen.call_args[0][0]
        assert "-r" in cmd
        assert "requirements.txt" in cmd

    def test_pipes_and_text(self, service, tmp_path):
        venv_dir, _ = self._make_venv(tmp_path)
        service._project_dir = str(tmp_path)
        service._venv_dir = venv_dir
        with patch(
            "setup_service.subprocess.Popen", return_value=_mock_proc()
        ) as mock_popen:
            service._install_dependencies()
        kwargs = mock_popen.call_args[1]
        assert kwargs.get("stdout") == subprocess.PIPE
        assert kwargs.get("stderr") == subprocess.PIPE
        assert kwargs.get("text") is True

    def test_installs_dev_requirements_when_present(self, service, tmp_path):
        venv_dir, _ = self._make_venv(tmp_path)
        service._project_dir = str(tmp_path)
        service._venv_dir = venv_dir
        (tmp_path / "requirements.txt").write_text("flask\n")
        (tmp_path / "requirements-dev.txt").write_text("pytest\n")
        with patch(
            "setup_service.subprocess.Popen", return_value=_mock_proc()
        ) as mock_popen:
            service._install_dependencies()
        cmd = mock_popen.call_args[0][0]
        assert cmd.count("-r") == 2
        assert "requirements-dev.txt" in cmd


class TestCancellableRunCommand:
    def test_cancel_kills_running_process(self, service, tmp_path):
        proc = MagicMock()
        proc.communicate.side_effect = [
            subprocess.TimeoutExpired(cmd="uv", timeout=0.1),
            ("", ""),
        ]
        service._cancel.set()
        with patch("setup_service.subprocess.Popen", return_value=proc):
            with pytest.raises(InterruptedError):
                service._run_command(
                    ["uv", "pip", "install"], str(tmp_path), "Installing dependencies"
                )
        proc.kill.assert_called_once()

    def test_real_sleeping_process_is_killed_on_cancel(self, service, tmp_path):
        timer = threading.Timer(0.3, service._cancel.set)
        timer.start()
        started = time.monotonic()
        try:
            with pytest.raises(InterruptedError):
                service._run_command(
                    [sys.executable, "-c", "import time; time.sleep(30)"],
                    str(tmp_path),
                    "Sleeping",
                )
        finally:
            timer.cancel()
        assert time.monotonic() - started < 10

    def test_failure_includes_stderr(self, service, tmp_path):
        proc = _mock_proc(stdout="", stderr="boom error", returncode=3)
        with patch("setup_service.subprocess.Popen", return_value=proc):
            with pytest.raises(RuntimeError, match="boom error"):
                service._run_command(["uv", "venv"], str(tmp_path), "Creating venv")

    def test_missing_executable_message(self, service, tmp_path):
        with patch("setup_service.subprocess.Popen", side_effect=FileNotFoundError):
            with pytest.raises(RuntimeError, match="was not found"):
                service._run_command(
                    ["uv-nope", "venv"], str(tmp_path), "Creating venv"
                )
