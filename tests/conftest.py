"""Shared fixtures: build realistic Django project scaffolds in tmp dirs."""
from pathlib import Path

SETTINGS_TEMPLATE = '''
DEBUG = True
SECRET_KEY = "{secret}"
ALLOWED_HOSTS = {allowed_hosts}
SECURE_SSL_REDIRECT = False
SESSION_COOKIE_SECURE = False
CSRF_COOKIE_SECURE = False
INSTALLED_APPS = {installed_apps}
DATABASES = {databases}
MIDDLEWARE = []
ROOT_URLCONF = "myproj.urls"
'''


def create_django_project(
    tmp_path: Path,
    project_name: str | None = None,
    settings: str | None = None,
    manage_content: str | None = None,
    use_dotted_module: bool = True,
) -> Path:
    """Create a minimal Django project layout and return the project root.

    Layout:
        <root>/
            manage.py            (declares DJANGO_SETTINGS_MODULE)
            <project_name>/
                settings.py      (single-file settings)
                settings/        (optional multi-profile dir)
                    base.py / production.py
                apps.py
    """
    if manage_content is None:
        module = f"{project_name}.settings" if use_dotted_module else project_name
        manage_content = (
            "#!/usr/bin/env python\n"
            "import os, sys\n"
            f'os.environ.setdefault("DJANGO_SETTINGS_MODULE", "{module}")\n'
            'from django.core.management import execute_from_command_line\n'
            "execute_from_command_line(sys.argv)\n"
        )
    (tmp_path / "manage.py").write_text(manage_content)

    if project_name is None:
        project_name = tmp_path.name
    proj = tmp_path / project_name
    proj.mkdir()
    (proj / "__init__.py").touch()
    (proj / "settings.py").write_text(
        settings or SETTINGS_TEMPLATE.format(
            secret="super-secret-key-1234567890",
            allowed_hosts='["example.com"]',
            installed_apps="[\"django.contrib.contenttypes\", \"django.contrib.auth\"]",
            databases="{'default': {'ENGINE': 'django.db.backends.sqlite3', 'NAME': 'db.sqlite3'}}",
        )
    )
    return tmp_path


def add_app(tmp_path: Path, app_name: str, commands: list[str] | None = None, has_apps_py: bool = True) -> Path:
    app = tmp_path / app_name
    app.mkdir()
    (app / "__init__.py").touch()
    if has_apps_py:
        (app / "apps.py").write_text(f'from django.apps import AppConfig\nclass Config(AppConfig):\n    name = \'{app_name}\'\n')
    if commands:
        cmds_dir = app / "management" / "commands"
        cmds_dir.mkdir(parents=True)
        (cmds_dir / "__init__.py").touch()
        for cmd in commands:
            (cmds_dir / f"{cmd}.py").write_text("from django.core.management.base import BaseCommand\nclass Command(BaseCommand):\n    pass\n")
    return app
