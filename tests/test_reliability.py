"""Regression tests for production-reliability fixes.

Covers: cleanup of a half-created directory, non-zero CLI exit codes,
offline .gitignore fallback, stricter name validation, GUI hints matching
the profiles, compose ports, and requirements deduplication.
"""

import threading
from unittest.mock import MagicMock, patch

import pytest

import cli
from app import PROFILE_HINTS
from generators import create_requirements
from profiles import StreamlitProfile
from setup_service import SetupService, validate_project_name


def _service(tmp_path, name="demo", cancel=None, messages=None):
    return SetupService(
        project_name=name,
        profile_index=0,
        on_message=(messages.append if messages is not None else lambda m: None),
        on_progress=lambda v: None,
        cancel_event=cancel or threading.Event(),
        open_editor=False,
        base_path=str(tmp_path),
    )


class TestCleanupOnFailure:
    def test_failed_run_removes_created_directory_and_returns_false(self, tmp_path):
        messages: list[str] = []
        svc = _service(tmp_path, messages=messages)
        proc = MagicMock()
        proc.communicate.return_value = ("", "")
        proc.returncode = 0
        with (
            patch("setup_service.subprocess.Popen", return_value=proc),
            patch("setup_service.requests.get") as mock_get,
            patch.object(
                SetupService,
                "_install_dependencies",
                side_effect=RuntimeError("boom"),
            ),
        ):
            mock_get.return_value = MagicMock(status_code=200, text="*.pyc\n")
            assert svc.run() is False
        assert not (tmp_path / "demo").exists()
        assert any("Removed incomplete" in m for m in messages)
        assert any(m.startswith("ERROR:") for m in messages)

    def test_preexisting_directory_is_never_removed(self, tmp_path):
        (tmp_path / "demo").mkdir()
        (tmp_path / "demo" / "keep.txt").write_text("mine")
        svc = _service(tmp_path)
        assert svc.run() is False
        assert (tmp_path / "demo" / "keep.txt").read_text() == "mine"

    def test_successful_run_returns_true_and_reaches_100(self, tmp_path, ctx):
        progress: list[int] = []
        svc = SetupService(
            project_name="demo",
            profile_index=0,
            on_message=lambda m: None,
            on_progress=progress.append,
            cancel_event=threading.Event(),
            open_editor=False,
            base_path=str(tmp_path),
        )
        proc = MagicMock()
        proc.communicate.return_value = ("", "")
        proc.returncode = 0
        with (
            patch("setup_service.subprocess.Popen", return_value=proc),
            patch("setup_service.requests.get") as mock_get,
            patch(
                "setup_service.SetupService._install_dependencies",
                lambda self: None,
            ),
        ):
            mock_get.return_value = MagicMock(status_code=200, text="*.pyc\n")
            # The mocked subprocess.run does not create a real venv, so the
            # dependency step is stubbed above; everything else runs for real.
            assert svc.run() is True
        assert progress[-1] == 100
        assert (tmp_path / "demo" / "requirements.txt").exists()
        assert (tmp_path / "demo" / ".gitignore").exists()


class TestValidation:
    @pytest.mark.parametrize(
        "name", ["CON", "con.txt", "PRN", "AUX", "NUL", "COM1", "lpt9"]
    )
    def test_reserved_device_names_rejected(self, name):
        assert validate_project_name(name) is not None

    @pytest.mark.parametrize("name", [" name", "name ", "name.", ".", "a" * 129])
    def test_whitespace_dot_and_length_rejected(self, name):
        assert validate_project_name(name) is not None

    def test_service_rejects_invalid_name(self):
        with pytest.raises(ValueError):
            SetupService(
                project_name="../evil",
                profile_index=0,
                on_message=lambda m: None,
                on_progress=lambda v: None,
                cancel_event=threading.Event(),
            )

    def test_service_rejects_unknown_profile_index(self):
        with pytest.raises(ValueError):
            SetupService(
                project_name="demo",
                profile_index=999,
                on_message=lambda m: None,
                on_progress=lambda v: None,
                cancel_event=threading.Event(),
            )


class TestCliExitCodes:
    def test_main_returns_1_when_setup_fails(self, monkeypatch):
        monkeypatch.setattr(
            cli.sys, "argv", ["pst-cli", "demo", "basic", "--no-editor"]
        )
        fake = MagicMock()
        fake.run.return_value = False
        monkeypatch.setattr(cli, "SetupService", lambda **kw: fake)
        assert cli.main() == 1

    def test_main_returns_0_on_success(self, monkeypatch):
        monkeypatch.setattr(
            cli.sys, "argv", ["pst-cli", "demo", "basic", "--no-editor"]
        )
        fake = MagicMock()
        fake.run.return_value = True
        monkeypatch.setattr(cli, "SetupService", lambda **kw: fake)
        assert cli.main() == 0

    def test_dir_option_is_passed_to_service(self, monkeypatch, tmp_path):
        monkeypatch.setattr(
            cli.sys, "argv", ["pst-cli", "demo", "basic", "--dir", str(tmp_path)]
        )
        captured: dict = {}
        fake = MagicMock()
        fake.run.return_value = True

        def factory(**kw):
            captured.update(kw)
            return fake

        monkeypatch.setattr(cli, "SetupService", factory)
        assert cli.main() == 0
        assert captured["base_path"] == str(tmp_path)


class TestHintsMatchProfiles:
    def test_cli_hint_names_typer_not_click(self):
        assert "Typer" in PROFILE_HINTS["cli"]
        assert "Click" not in PROFILE_HINTS["cli"]

    def test_telegram_hint_names_aiogram(self):
        assert "aiogram" in PROFILE_HINTS["telegram"]
        assert "python-telegram-bot" not in PROFILE_HINTS["telegram"]

    def test_scraper_hint_names_httpx_not_requests_or_playwright(self):
        hint = PROFILE_HINTS["scraper"].lower()
        assert "httpx" in hint
        assert "requests" not in hint
        assert "playwright" not in hint

    def test_data_hint_has_no_seaborn(self):
        assert "seaborn" not in PROFILE_HINTS["data"].lower()

    def test_ml_hint_has_no_torch(self):
        assert "torch" not in PROFILE_HINTS["ml"].lower()

    def test_every_profile_has_a_hint(
        self,
    ):
        from profiles import ALL_PROFILES

        for p in ALL_PROFILES:
            assert PROFILE_HINTS.get(p.slug), f"missing hint for {p.slug}"


class _Cp1251Stdout:
    """Fake stdout whose write() rejects non-cp1251 text like a legacy console."""

    def __init__(self):
        self.written: list[str] = []

    def write(self, text):
        text.encode("cp1251")  # raises UnicodeEncodeError for ✓/✗/█
        self.written.append(text)
        return len(text)

    def flush(self):
        pass


class TestEncodingSafeOutput:
    def test_on_message_survives_legacy_code_page(self, monkeypatch):
        fake = _Cp1251Stdout()
        real_stdout = cli.sys.stdout
        monkeypatch.setattr(cli.sys, "stdout", fake)
        try:
            cli._on_message("SUCCESS: done")
        finally:
            monkeypatch.setattr(cli.sys, "stdout", real_stdout)
        assert any("done" in chunk for chunk in fake.written)

    def test_raising_reporter_still_cleans_up(self, tmp_path):
        def broken_reporter(_msg):
            raise UnicodeEncodeError("cp1251", "✓", 0, 1, "nope")

        svc = SetupService(
            project_name="demo",
            profile_index=0,
            on_message=broken_reporter,
            on_progress=lambda v: None,
            cancel_event=threading.Event(),
            open_editor=False,
            base_path=str(tmp_path),
        )
        assert svc.run() is False
        assert not (tmp_path / "demo").exists()


class TestStableProfileNumbers:
    def test_numbers_are_unique_and_complete(self):
        import profiles as profiles_mod

        slugs = {p.slug for p in profiles_mod.ALL_PROFILES}
        assert set(profiles_mod.PROFILE_NUMBERS) == slugs
        assert sorted(profiles_mod.PROFILE_NUMBERS.values()) == list(
            range(1, len(slugs) + 1)
        )

    def test_number_lookup_survives_list_reorder(self, monkeypatch):
        import profiles as profiles_mod

        original = list(profiles_mod.ALL_PROFILES)
        monkeypatch.setattr(profiles_mod, "ALL_PROFILES", list(reversed(original)))
        idx = profiles_mod.index_for_number(1)
        assert profiles_mod.ALL_PROFILES[idx].slug == "basic"
        idx_last = profiles_mod.index_for_number(len(original))
        assert profiles_mod.ALL_PROFILES[idx_last].slug == "pytest-plugin"
        assert profiles_mod.number_for_slug("basic") == 1

    def test_cli_resolves_number_and_slug_after_reorder(self, monkeypatch):
        import profiles as profiles_mod

        original = list(profiles_mod.ALL_PROFILES)
        monkeypatch.setattr(profiles_mod, "ALL_PROFILES", list(reversed(original)))
        basic_idx = cli._resolve_profile("1")
        assert profiles_mod.ALL_PROFILES[basic_idx].slug == "basic"
        assert cli._resolve_profile("BASIC") == basic_idx
        assert cli._resolve_profile("999") is None


class TestDevRequirementsSplit:
    def test_every_profile_writes_dev_requirements(self, ctx, tmp_path):
        from profiles import ALL_PROFILES, _BASE_TEST_DEPS

        for profile_cls in ALL_PROFILES:
            case_dir = tmp_path / profile_cls.slug
            case_dir.mkdir()
            profile_cls().setup(str(case_dir), ctx)
            dev = (case_dir / "requirements-dev.txt").read_text()
            for pkg in _BASE_TEST_DEPS:
                assert pkg in dev, f"{profile_cls.slug}: {pkg} missing from dev reqs"
            runtime = (case_dir / "requirements.txt").read_text()
            for pkg in _BASE_TEST_DEPS:
                if pkg not in profile_cls.deps:
                    assert pkg not in runtime.splitlines(), (
                        f"{profile_cls.slug}: test dep {pkg} leaked into runtime reqs"
                    )

    def test_pytest_plugin_keeps_pytest_as_runtime_dep(self, ctx, tmp_path):
        from profiles import PytestPluginProfile

        PytestPluginProfile().setup(str(tmp_path), ctx)
        assert "pytest" in (tmp_path / "requirements.txt").read_text().splitlines()


class TestGeneratorsReliability:
    def test_requirements_deduplicated(self, tmp_path):
        create_requirements(str(tmp_path), ["pytest", "requests", "pytest", ""])
        lines = (tmp_path / "requirements.txt").read_text().splitlines()
        assert lines == ["pytest", "requests"]

    def test_streamlit_compose_uses_8501(self, ctx, tmp_path):
        StreamlitProfile().setup(str(tmp_path), ctx)
        content = (tmp_path / "docker-compose.yml").read_text()
        assert "8501" in content
        assert "8000" not in content
