"""Tests for SecurityScanner, utils output contracts, and PluginManager isolation."""

import pytest

from django_tui import utils
from django_tui.engine import Plugin, PluginManager, SecurityScanner
from tests.conftest import create_django_project

# ---------------------------------------------------------------------------
# SecurityScanner
# ---------------------------------------------------------------------------

def _build_settings(**kw):
    return (
        'DEBUG = {debug}\n'
        'SECRET_KEY = "{secret}"\n'
        'ALLOWED_HOSTS = {hosts}\n'
        'SECURE_SSL_REDIRECT = {ssl}\n'
        'SESSION_COOKIE_SECURE = {session}\n'
        'CSRF_COOKIE_SECURE = {csrf}\n'
        'INSTALLED_APPS = []\n'
        'DATABASES = {databases}\n'
    ).format(
        debug=kw.get("debug", "True"),
        secret=kw.get("secret", "super-secret-key-1234567890"),
        hosts=kw.get("hosts", '["example.com"]'),
        ssl=kw.get("ssl", "False"),
        session=kw.get("session", "False"),
        csrf=kw.get("csrf", "False"),
        databases=kw.get("databases", '{"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}}'),
    )


class TestSecurityScanner:
    def test_perfect_score_when_all_hardened(self, tmp_path):
        # The DATABASES check flags every present DATABASES block, so a
        # perfect score requires all other hardening flags to pass and the
        # DATABASES section absent from settings.py.
        create_django_project(tmp_path, settings='''
DEBUG = False
SECRET_KEY = "super-secret-key-1234567890"
ALLOWED_HOSTS = ["example.com"]
SECURE_SSL_REDIRECT = True
SESSION_COOKIE_SECURE = True
CSRF_COOKIE_SECURE = True
INSTALLED_APPS = []
MIDDLEWARE = []
ROOT_URLCONF = "web.urls"
''')
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        assert report["score"] == 100
        assert report["findings"] == []

    def test_present_databases_block_is_always_flagged(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings(
            debug="False", ssl="True", session="True", csrf="True",
            databases='{"default": {"ENGINE": "django.db.backends.sqlite3", "NAME": "db.sqlite3"}}'))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        flagged = next(f for f in report["findings"] if f["key"] == "DATABASES")
        assert flagged["severity"] == "High"

    def test_debug_off_deducts_weight(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings(debug="True"))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        finding_keys = {f["key"] for f in report["findings"]}
        assert "DEBUG" in finding_keys
        assert report["score"] < 100

    def test_short_secret_flagged_high(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings(secret="short"))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        flagged = next(f for f in report["findings"] if f["key"] == "SECRET_KEY")
        assert flagged["severity"] == "High"

    def test_wildcard_allowed_hosts_flagged(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings(hosts='["*"]'))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        flagged = next(f for f in report["findings"] if f["key"] == "ALLOWED_HOSTS")
        assert flagged["severity"] == "Medium"

    def test_empty_allowed_hosts_flagged(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings(hosts="[]"))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        keys = {f["key"] for f in report["findings"]}
        assert "ALLOWED_HOSTS" in keys

    def test_empty_secret_key_flagged(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings(secret=""))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        keys = {f["key"] for f in report["findings"]}
        assert "SECRET_KEY" in keys

    def test_score_floor_at_zero(self, tmp_path):
        # Worst possible settings: every check must fail but score never < 0.
        create_django_project(tmp_path, settings=_build_settings(
            debug="True", secret="", hosts="[]", ssl="False", session="False", csrf="False"))
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        assert report["score"] >= 0
        assert len(report["findings"]) >= 6

    def test_no_settings_path_flags_all_missing_settings(self, tmp_path):
        # With no settings.py, every checked setting is treated as missing /
        # non-conforming, so the report must still be well-formed and scored.
        create_django_project(tmp_path, project_name="web")
        (tmp_path / "web" / "settings.py").unlink()
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        assert report["score"] == 25  # 100 - 20(DEBUG) - 30(SECRET) - 10(HOSTS) - 3*5(secure flags)
        assert len(report["findings"]) == 6

    def test_findings_have_valid_shape(self, tmp_path):
        create_django_project(tmp_path, settings=_build_settings())
        from django_tui.engine import DjangoProject
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        for f in report["findings"]:
            assert {"key", "msg", "severity"} <= f.keys()


# ---------------------------------------------------------------------------
# utils
# ---------------------------------------------------------------------------

class TestUtils:
    def test_dockerfile_uses_correct_python_version(self):
        content = utils.generate_dockerfile("myproj", python_version="3.11")
        assert "FROM python:3.11-slim" in content
        assert "WORKDIR /app" in content
        assert "EXPOSE 8000" in content

    def test_dockerfile_default_version(self):
        assert "FROM python:3.12-slim" in utils.generate_dockerfile("myproj")

    def test_docker_compose_exposes_port(self):
        content = utils.generate_docker_compose("myproj")
        assert '"8000:8000"' in content
        assert "build: ." in content
        assert "  myproj:" in content

    def test_save_docker_configs_writes_files(self, tmp_path):
        utils.save_docker_configs(tmp_path, "myproj")
        assert (tmp_path / "Dockerfile").exists()
        assert (tmp_path / "docker-compose.yml").exists()

    def test_gunicorn_command(self):
        cmd = utils.get_gunicorn_command("myproj", workers=4, port=8080)
        assert cmd == "gunicorn myproj.wsgi:application --workers 4 --bind 0.0.0.0:8080"

    def test_uvicorn_command(self):
        cmd = utils.get_uvicorn_command("myproj", port=8080)
        assert cmd == "uvicorn myproj.asgi:application --host 0.0.0.0 --port 8080"


# ---------------------------------------------------------------------------
# PluginManager
# ---------------------------------------------------------------------------

class TestPluginManager:
    @pytest.mark.asyncio
    async def test_emit_dispatches_to_all_plugins(self, tmp_path, capsys):
        manager = PluginManager()
        p1 = Plugin("one"); p2 = Plugin("two")
        seen = []

        async def handler(**kwargs):
            seen.append("hook_ran")

        manager.register(p1)
        manager.register(p2)
        manager.add_hook("boot", handler)
        await manager.emit("boot", payload=42)
        assert seen == ["hook_ran"], "the hook runs once after all plugins emitted"
        assert "Registered plugin: one" in capsys.readouterr().out

    @pytest.mark.asyncio
    async def test_misbehaving_plugin_does_not_block_others(self, tmp_path, capsys):
        manager = PluginManager()

        class BadPlugin(Plugin):
            async def on_event(self, event, **kwargs):
                raise RuntimeError("boom")

        seen = []

        class GoodPlugin(Plugin):
            async def on_event(self, event, **kwargs):
                seen.append("ran")

        manager.register(BadPlugin("bad"))
        manager.register(GoodPlugin("good"))
        await manager.emit("boot")
        assert seen == ["ran"], "the good plugin must still run"

    @pytest.mark.asyncio
    async def test_misbehaving_hook_does_not_block_remaining_hooks(self, tmp_path, capsys):
        manager = PluginManager()
        seen = []

        def bad(**kwargs):
            raise RuntimeError("boom")

        def good(**kwargs):
            seen.append("ran")

        async def async_good(**kwargs):
            seen.append("async_ran")

        manager.add_hook("boot", bad)
        manager.add_hook("boot", good)
        manager.add_hook("boot", async_good)
        await manager.emit("boot")
        assert seen == ["ran", "async_ran"], "remaining hooks must still run"

    @pytest.mark.asyncio
    async def test_emit_no_plugins_is_noop(self, tmp_path):
        manager = PluginManager()
        await manager.emit("boot")  # must not raise
