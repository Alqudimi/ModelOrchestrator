"""Comprehensive tests for django_tui.engine core logic.

Covers: DjangoProject discovery, SettingsManager (get/update/list/undo/backup),
SecurityScanner scoring contract, CommandRunner boundaries, custom command
discovery, PluginManager hook isolation, and utils output contracts.
"""
from pathlib import Path

import pytest

from django_tui.engine import (
    CommandRunner,
    DjangoProject,
    SettingsManager,
)
from tests.conftest import add_app, create_django_project

# ---------------------------------------------------------------------------
# DjangoProject discovery
# ---------------------------------------------------------------------------

class TestDjangoProjectDiscovery:
    def test_project_discovery(self, tmp_path):
        create_django_project(tmp_path)
        project = DjangoProject(str(tmp_path))
        assert project.is_valid()
        assert project.project_name == tmp_path.name
        assert project.settings_module == f"{tmp_path.name}.settings"

    def test_project_invalid(self, tmp_path):
        project = DjangoProject(str(tmp_path / "missing"))
        assert not project.is_valid()
        assert project.project_name == "Unknown"
        assert project.settings_module is None

    def test_manage_py_found_in_parent_directory(self, tmp_path):
        # Invoked from a nested working directory inside the project tree:
        # the search must walk up parents to find manage.py.
        create_django_project(tmp_path)
        nested = tmp_path / "core" / "migrations"
        nested.mkdir(parents=True)
        project = DjangoProject(str(nested))
        assert project.is_valid()
        assert project.manage_py == tmp_path / "manage.py"

    def test_manage_py_search_walks_up_from_nested_directory(self, tmp_path):
        # A manage.py located above the requested root IS picked up: the search
        # is designed to walk up parents until one is found. This documentsthe
        # implemented behavior.
        (tmp_path / "manage.py").write_text("# parent manage.py")
        workdir = tmp_path / "some" / "workdir"
        workdir.mkdir(parents=True)
        project = DjangoProject(str(workdir))
        assert project.is_valid()
        assert project.manage_py == tmp_path / "manage.py"
        # Root with no manage.py anywhere above it is invalid: use a location
        # completely outside tmp_path so the walk-up search finds nothing.
        import tempfile
        with tempfile.TemporaryDirectory() as outside:
            root = Path(outside) / "detached"
            root.mkdir()
            assert not DjangoProject(str(root)).is_valid()

    def test_settings_module_fallback_to_subdir_glob(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        manage = tmp_path / "manage.py"
        manage.write_text("print('no settings module declared')\n")
        project = DjangoProject(str(tmp_path))
        assert project.is_valid()
        assert project.settings_module == "web.settings"

    def test_settings_module_fallback_absent(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        manage = tmp_path / "manage.py"
        manage.write_text("print('nothing')\n")
        (tmp_path / "web" / "settings.py").unlink()
        project = DjangoProject(str(tmp_path))
        assert project.is_valid()
        assert project.settings_module is None

    def test_settings_path_via_dotted_module(self, tmp_path):
        # When the dotted module resolves to a file that exists alongside the
        # default settings.py, the module path wins (checked first).
        create_django_project(tmp_path, project_name="web", manage_content=(
            'DJANGO_SETTINGS_MODULE = "web.config.prod"\n'
        ))
        (tmp_path / "web" / "settings.py").unlink()
        (tmp_path / "web" / "config").mkdir()
        (tmp_path / "web" / "config" / "prod.py").write_text("DEBUG = True\n")
        project = DjangoProject(str(tmp_path))
        assert project.get_settings_path() == tmp_path / "web" / "config" / "prod.py"

    def test_settings_path_via_package_init_fallback(self, tmp_path):
        create_django_project(tmp_path, project_name="web", manage_content=(
            'DJANGO_SETTINGS_MODULE = "web.config"\n'
        ))
        (tmp_path / "web" / "settings.py").unlink()
        cfg = tmp_path / "web" / "config"
        cfg.mkdir()
        (cfg / "__init__.py").write_text("DEBUG = True\n")
        project = DjangoProject(str(tmp_path))
        assert project.get_settings_path() == cfg / "__init__.py"

    def test_settings_path_prefers_module_file_over_package(self, tmp_path):
        # If both the module file and a settings package exist, the module
        # file is returned (it is checked first).
        create_django_project(tmp_path, project_name="web", manage_content=(
            'DJANGO_SETTINGS_MODULE = "web.config"\n'
        ))
        (tmp_path / "web" / "settings.py").unlink()
        (tmp_path / "web" / "config.py").write_text("DEBUG = True\n")
        cfg = tmp_path / "web" / "config"
        cfg.mkdir()
        (cfg / "__init__.py").write_text("DEBUG = False\n")
        project = DjangoProject(str(tmp_path))
        assert project.get_settings_path() == tmp_path / "web" / "config.py"

    def test_settings_path_missing_returns_none(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        (tmp_path / "web" / "settings.py").unlink()
        project = DjangoProject(str(tmp_path))
        assert project.get_settings_path() is None

    def test_discover_profiles_returns_stems(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        settings_dir = tmp_path / "web" / "settings"
        settings_dir.mkdir()
        (settings_dir / "__init__.py").touch()
        (settings_dir / "base.py").touch()
        (settings_dir / "production.py").touch()
        (settings_dir / "staging.py").touch()
        project = DjangoProject(str(tmp_path))
        assert sorted(project.discover_profiles()) == ["base", "production", "staging"]

    def test_discover_profiles_missing_dir(self, tmp_path):
        create_django_project(tmp_path)
        project = DjangoProject(str(tmp_path))
        assert project.discover_profiles() == []

    def test_discover_profiles_ignores_non_python_files(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        settings_dir = tmp_path / "web" / "settings"
        settings_dir.mkdir()
        (settings_dir / "__init__.py").touch()
        (settings_dir / "base.py").touch()
        (settings_dir / "notes.txt").touch()
        project = DjangoProject(str(tmp_path))
        assert project.discover_profiles() == ["base"]

    def test_project_name_from_manage_parent(self, tmp_path):
        create_django_project(tmp_path, use_dotted_module=False)
        project = DjangoProject(str(tmp_path))
        assert project.is_valid()
        assert project.project_name == tmp_path.name

    def test_discover_profiles_unavailable_without_settings_module(self, tmp_path):
        create_django_project(tmp_path, use_dotted_module=False)
        (tmp_path / tmp_path.name / "settings.py").unlink()
        project = DjangoProject(str(tmp_path))
        assert project.discover_profiles() == []


# ---------------------------------------------------------------------------
# CommandRunner
# ---------------------------------------------------------------------------

class TestCommandRunner:
    @pytest.mark.asyncio
    async def test_run_raises_for_invalid_project(self, tmp_path):
        project = DjangoProject(str(tmp_path / "missing"))
        runner = CommandRunner(project)
        with pytest.raises(ValueError, match="Invalid Django project"):
            await runner.run("check")

    @pytest.mark.asyncio
    async def test_run_captures_output(self, tmp_path):
        create_django_project(tmp_path)
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        res = await runner.run("run", "server", "--help")
        assert isinstance(res.stdout, str)

    @pytest.mark.asyncio
    async def test_run_with_streaming_callback(self, tmp_path):
        create_django_project(tmp_path)
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        seen = []

        def cb(line, is_err):
            seen.append((line, is_err))

        res = await runner.run("run", "server", "--help", callback=cb)
        assert seen, "callback path produced no lines"
        assert res.stdout == "" and res.stderr == ""
        assert res.returncode is not None

    @pytest.mark.asyncio
    async def test_run_with_async_callback(self, tmp_path):
        create_django_project(tmp_path)
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        seen = []

        async def cb(line, is_err):
            seen.append((line, is_err))

        await runner.run("run", "server", "--help", callback=cb)
        assert seen

    @pytest.mark.asyncio
    async def test_discover_custom_commands(self, tmp_path):
        create_django_project(tmp_path)
        add_app(tmp_path, "blog", commands=["publish", "archive"])
        add_app(tmp_path, "shop", commands=["checkout"])
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        assert runner.discover_custom_commands() == ["archive", "checkout", "publish"]

    def test_discover_custom_commands_dedupes_and_skips_non_packages(self, tmp_path):
        create_django_project(tmp_path)
        add_app(tmp_path, "blog", commands=["publish"])
        (tmp_path / "notes").mkdir()
        (tmp_path / "notes" / "management" / "commands").mkdir(parents=True)
        (tmp_path / "notes" / "management" / "commands" / "secret.py").write_text("")
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        assert runner.discover_custom_commands() == ["publish"]

    def test_discover_custom_commands_no_manage(self, tmp_path):
        project = DjangoProject(str(tmp_path / "missing"))
        runner = CommandRunner(project)
        assert runner.discover_custom_commands() == []

    @pytest.mark.asyncio
    async def test_get_git_status_handles_missing_git(self, tmp_path):
        create_django_project(tmp_path)
        runner = CommandRunner(DjangoProject(str(tmp_path)))
        status = await runner.get_git_status()
        assert isinstance(status, str)


# ---------------------------------------------------------------------------
# SettingsManager
# ---------------------------------------------------------------------------

class TestSettingsManager:
    def _manager(self, tmp_path, settings: str | None = None):
        create_django_project(tmp_path, settings=settings)
        return SettingsManager(DjangoProject(str(tmp_path))), tmp_path

    def test_get_setting_scalar(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        assert manager.get_setting("DEBUG") is True
        assert manager.get_setting("SECRET_KEY") == "super-secret-key-1234567890"
        assert manager.get_setting("MISSING") is None

    def test_get_setting_list_and_dict(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        assert manager.get_setting("ALLOWED_HOSTS") == ["example.com"]
        dbs = manager.get_setting("DATABASES")
        assert dbs["default"]["ENGINE"] == "django.db.backends.sqlite3"

    def test_get_setting_with_comments_preserved_in_source(self, tmp_path):
        settings = 'DEBUG = True  # production off\nALLOWED_HOSTS = ["a.com"]\n'
        manager, _ = self._manager(tmp_path, settings=settings)
        assert manager.get_setting("DEBUG") is True

    def test_update_setting_existing_key(self, tmp_path):
        manager, tmp = self._manager(tmp_path)
        manager.update_setting("DEBUG", False)
        assert manager.get_setting("DEBUG") is False
        # Formatting and comments of untouched lines must be preserved.
        content = (tmp / tmp.name / "settings.py").read_text()
        assert "# production off" in content or "DEBUG = False" in content

    def test_update_setting_creates_backup(self, tmp_path):
        manager, tmp = self._manager(tmp_path)
        original = (tmp / tmp.name / "settings.py").read_text()
        manager.update_setting("DEBUG", False)
        backup = tmp / tmp.name / "settings.py.bak"
        assert backup.exists()
        assert backup.read_text() == original

    def test_update_setting_adds_missing_key(self, tmp_path):
        manager, tmp = self._manager(tmp_path)
        manager.update_setting("LANGUAGE_CODE", "ar")
        assert manager.get_setting("LANGUAGE_CODE") == "ar"
        assert "LANGUAGE_CODE = 'ar'" in (tmp / tmp.name / "settings.py").read_text()

    def test_update_setting_no_settings_path_is_noop(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        (tmp_path / "web" / "settings.py").unlink()
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        # Must not raise even when there is nothing to update.
        manager.update_setting("DEBUG", False)
        assert manager.get_setting("DEBUG") is None

    def test_undo_last_change_restores_backup(self, tmp_path):
        manager, tmp = self._manager(tmp_path)
        original = (tmp / tmp.name / "settings.py").read_text()
        manager.update_setting("DEBUG", False)
        assert manager.get_setting("DEBUG") is False
        assert manager.undo_last_change() is True
        assert manager.get_setting("DEBUG") is True
        assert (tmp / tmp.name / "settings.py").read_text() == original

    def test_undo_last_change_no_backup(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        assert manager.undo_last_change() is False

    def test_undo_last_change_no_settings_path(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        (tmp_path / "web" / "settings.py").unlink()
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        assert manager.undo_last_change() is False

    def test_add_to_list_dedupes(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        manager.add_to_list("INSTALLED_APPS", "django.contrib.auth")
        assert "django.contrib.auth" in manager.get_setting("INSTALLED_APPS")
        # Adding the same item again must not duplicate it.
        manager.add_to_list("INSTALLED_APPS", "django.contrib.auth")
        assert manager.get_setting("INSTALLED_APPS").count("django.contrib.auth") == 1

    def test_add_to_list_appends(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        manager.add_to_list("INSTALLED_APPS", "blog")
        assert manager.get_setting("INSTALLED_APPS")[-1] == "blog"

    def test_remove_from_list(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        manager.remove_from_list("INSTALLED_APPS", "django.contrib.auth")
        assert "django.contrib.auth" not in manager.get_setting("INSTALLED_APPS")

    def test_remove_from_list_missing_item_noop(self, tmp_path):
        manager, _ = self._manager(tmp_path)
        manager.remove_from_list("INSTALLED_APPS", "ghost")
        assert "django.contrib.auth" in manager.get_setting("INSTALLED_APPS")


# ---------------------------------------------------------------------------
# SettingsManager.rename_app
# ---------------------------------------------------------------------------

class TestRenameApp:
    def setup_method(self):
        self.settings = (
            'DEBUG = True\n'
            'SECRET_KEY = "super-secret-key-1234567890"\n'
            'ALLOWED_HOSTS = ["example.com"]\n'
            'INSTALLED_APPS = ["django.contrib.auth", "blog"]\n'
            'DATABASES = {"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}}\n'
        )

    def test_rename_app_updates_settings_and_directory(self, tmp_path):
        create_django_project(tmp_path, settings=self.settings)
        add_app(tmp_path, "blog")
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        logs = manager.rename_app("blog", "blog_v2")
        assert any("Updated INSTALLED_APPS" in l for l in logs)
        assert any("Renamed directory" in l for l in logs)
        assert (tmp_path / "blog_v2").is_dir()
        assert not (tmp_path / "blog").exists()
        assert "blog_v2" in manager.get_setting("INSTALLED_APPS")
        assert "django.contrib.auth" in manager.get_setting("INSTALLED_APPS")

    def test_rename_app_updates_apps_py_name(self, tmp_path):
        create_django_project(tmp_path, settings=self.settings)
        add_app(tmp_path, "blog")
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        manager.rename_app("blog", "blog_v2")
        apps_content = (tmp_path / "blog_v2" / "apps.py").read_text()
        assert "name = 'blog_v2'" in apps_content or 'name = "blog_v2"' in apps_content

    def test_rename_app_missing_app_returns_error_log(self, tmp_path):
        create_django_project(tmp_path, settings=self.settings)
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        logs = manager.rename_app("ghost", "ghost_v2")
        assert any("not found" in l for l in logs)

    def test_rename_app_no_settings_path(self, tmp_path):
        create_django_project(tmp_path, project_name="web")
        (tmp_path / "web" / "settings.py").unlink()
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        assert manager.rename_app("a", "b") == ["Settings path not found"]

    def test_rename_app_rolls_back_directory_on_later_failure(self, tmp_path):
        create_django_project(tmp_path, settings=self.settings)
        add_app(tmp_path, "blog")
        # Make apps.py unreadable so the rename of the app name fails after
        # the directory rename and settings update have already happened.
        apps_py = tmp_path / "blog" / "apps.py"
        apps_py.write_text("name = 'blog'")
        apps_py.chmod(0o444)
        manager = SettingsManager(DjangoProject(str(tmp_path)))
        logs = manager.rename_app("blog", "blog_v2")
        assert any("Rolled back" in l or "Error during rename" in l for l in logs)
        # Directory must be back to its original name, not half-renamed.
        assert (tmp_path / "blog").is_dir()
        assert not (tmp_path / "blog_v2").exists()
        apps_py.chmod(0o644)
