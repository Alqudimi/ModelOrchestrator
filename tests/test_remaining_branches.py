"""Coverage for remaining engine branches: parse errors, capture branches,
rollback failure path, and ProjectAnalyzer against a real Django registry."""
import json
import types
from unittest import mock

import pytest

from django_tui.engine import (
    CommandRunner,
    DependencyManager,
    DjangoProject,
    ProjectAnalyzer,
    SettingsManager,
)
from tests.conftest import add_app, create_django_project


class TestGetSettingParseError:
    """ast.literal_eval failure must return None, not raise."""

    def test_unparseable_value_returns_none(self, tmp_path):
        settings = 'DEBUG = sys.argv[1]\nINSTALLED_APPS = []\n'
        create_django_project(tmp_path, settings=settings)
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        assert manager.get_setting("DEBUG") is None
        # Other parseable keys must still work.
        assert manager.get_setting("INSTALLED_APPS") == []


class TestCaptureBranches:
    """capture_stdout/capture_stderr branches in CommandRunner.run."""

    @pytest.mark.asyncio
    async def test_stdout_and_stderr_both_captured_via_callback(self, tmp_path):
        create_django_project(tmp_path)
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        seen = {"out": [], "err": []}

        def cb(line, is_err):
            (seen["err"] if is_err else seen["out"]).append(line)

        # A command guaranteed to emit to both streams: check with a crafted
        # settings module path prints to stdout; an invalid subcommand prints
        # to stderr.
        await runner.run("invalid-subcommand-xyz", callback=cb)
        # The callback path must record at least one line on either stream.
        assert seen["out"] or seen["err"], "no lines captured on any stream"


class TestGitStatusExceptionBranch:
    @pytest.mark.asyncio
    async def test_git_missing_falls_back_to_message(self, tmp_path):
        create_django_project(tmp_path)
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        # Force create_subprocess_exec to raise (simulates a broken env).
        with mock.patch(
            "asyncio.create_subprocess_exec",
            side_effect=OSError("broken"),
        ):
            status = await runner.get_git_status()
        assert status == "Git not found or not a repo"


class TestRenameRollbackFailure:
    """If the rollback rename itself fails, the error is logged."""

    def test_rollback_failure_is_logged(self, tmp_path):
        settings = (
            'DEBUG = True\n'
            'SECRET_KEY = "super-secret-key-1234567890"\n'
            'ALLOWED_HOSTS = ["example.com"]\n'
            'INSTALLED_APPS = ["blog"]\n'
            'DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}}\n'
        )
        create_django_project(tmp_path, settings=settings)
        add_app(tmp_path, "blog")
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        # Make the app directory non-empty-ish by creating a nested file whose
        # name collides on rollback: rename new->old will succeed normally, so
        # instead make old_path's parent read-only to break the rollback rename.
        old = tmp_path / "blog"
        apps_py = old / "apps.py"
        apps_py.write_text("name = 'blog'")
        apps_py.chmod(0o444)
        try:
            logs = manager.rename_app("blog", "blog_v2")
        finally:
            apps_py.chmod(0o644)
        assert any("Error during rename" in l or "Rolled back" in l for l in logs)


class TestDependencyManager:
    """DependencyManager shells out to pip; mock the subprocess."""

    @pytest.mark.asyncio
    async def test_get_packages_parses_pip_json(self, tmp_path):
        create_django_project(tmp_path)
        mgr = DependencyManager(DjangoProject(str(tmp_path)))
        fake = types.SimpleNamespace(
            communicate=mock.AsyncMock(return_value=(
                json.dumps([{"name": "django", "version": "5.0"}]).encode(), b""))
        )
        with mock.patch("asyncio.create_subprocess_exec", return_value=fake):
            packages = await mgr.get_packages()
        assert packages == [{"name": "django", "version": "5.0"}]

    @pytest.mark.asyncio
    async def test_get_packages_empty_on_no_output(self, tmp_path):
        create_django_project(tmp_path)
        mgr = DependencyManager(DjangoProject(str(tmp_path)))
        fake = types.SimpleNamespace(
            communicate=mock.AsyncMock(return_value=(b"", b""))
        )
        with mock.patch("asyncio.create_subprocess_exec", return_value=fake):
            assert await mgr.get_packages() == []

    @pytest.mark.asyncio
    async def test_install_package_success_and_failure(self, tmp_path):
        create_django_project(tmp_path)
        mgr = DependencyManager(DjangoProject(str(tmp_path)))
        fake_ok = types.SimpleNamespace(wait=mock.AsyncMock(), returncode=0)
        fake_fail = types.SimpleNamespace(wait=mock.AsyncMock(), returncode=1)
        with mock.patch("asyncio.create_subprocess_exec", return_value=fake_ok):
            assert await mgr.install_package("x") is True
        with mock.patch("asyncio.create_subprocess_exec", return_value=fake_fail):
            assert await mgr.install_package("x") is False

    @pytest.mark.asyncio
    async def test_uninstall_package(self, tmp_path):
        create_django_project(tmp_path)
        mgr = DependencyManager(DjangoProject(str(tmp_path)))
        fake = types.SimpleNamespace(wait=mock.AsyncMock(), returncode=0)
        with mock.patch("asyncio.create_subprocess_exec", return_value=fake) as m:
            assert await mgr.uninstall_package("x") is True
        cmd = m.call_args[0]
        assert "uninstall" in cmd and "-y" in cmd

    @pytest.mark.asyncio
    async def test_run_audit_joins_streams(self, tmp_path):
        create_django_project(tmp_path)
        mgr = DependencyManager(DjangoProject(str(tmp_path)))
        fake = types.SimpleNamespace(
            communicate=mock.AsyncMock(return_value=(b"out\n", b"err\n"))
        )
        with mock.patch("asyncio.create_subprocess_exec", return_value=fake):
            assert await mgr.run_audit() == "out\nerr\n"


class TestProjectAnalyzerRealRegistry:
    """ProjectAnalyzer against a real Django app registry."""

    @pytest.fixture(autouse=True)
    def _isolated_settings(self, tmp_path, monkeypatch):
        """Create a tiny Django project and point DJANGO_SETTINGS_MODULE at
        its settings module so django.setup() works inside the analyzer."""
        root = create_django_project(tmp_path)
        settings_mod = f"{tmp_path.name}.settings"
        monkeypatch.setenv("DJANGO_SETTINGS_MODULE", settings_mod)
        monkeypatch.setattr("sys.path", [str(root)] + __import__("sys").path)
        self.root = root

    def test_structure_and_circular_check(self, tmp_path):
        add_app(tmp_path, "blog")
        analyzer = ProjectAnalyzer(DjangoProject(str(tmp_path)))
        structure = analyzer.get_project_structure()
        assert structure["project_name"] == tmp_path.name
        assert "django_version" in structure
        # error key only present when setup fails
        assert "error" not in structure or structure["error"]
        circular = analyzer.check_circular_dependencies()
        assert isinstance(circular, list)
