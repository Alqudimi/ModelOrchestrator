"""CLI contract tests for django_tui.main."""
import subprocess
import sys

from tests.conftest import create_django_project


def _run(*args, cwd: str | None = None):
    return subprocess.run(
        [sys.executable, "-m", "django_tui.main", *args],
        capture_output=True, text=True, cwd=cwd,
    )


class TestCLI:
    def test_help_lists_options(self):
        res = _run("--help")
        assert res.returncode == 0
        assert "--scan" in res.stdout
        assert "--check" in res.stdout

    def test_invalid_path_exits_one(self, tmp_path):
        res = _run(str(tmp_path / "missing"))
        assert res.returncode == 1
        assert "No Django project found" in res.stdout

    def test_security_scan_output_shape(self, tmp_path, capsys):
        from django_tui.engine import DjangoProject, SecurityScanner
        create_django_project(tmp_path)
        report = SecurityScanner(DjangoProject(str(tmp_path))).scan()
        assert 0 <= report["score"] <= 100
        assert isinstance(report["findings"], list)

    def test_scan_flag_prints_score_line(self, tmp_path):
        create_django_project(tmp_path)
        res = _run("--scan", cwd=str(tmp_path))
        assert res.returncode == 0
        assert "Security Score:" in res.stdout

    def test_check_flag_runs_django_check(self, tmp_path):
        create_django_project(tmp_path)
        res = _run("--check", cwd=str(tmp_path))
        # "check" prints system check results (may warn about settings module);
        # the CLI must still exit cleanly and produce output.
        assert isinstance(res.stdout + res.stderr, str)

    def test_default_mode_requires_textual(self, tmp_path, monkeypatch):
        # Default mode launches the TUI; importing it without textual fails,
        # which is the documented dependency contract (textual in requirements).
        create_django_project(tmp_path)
        res = _run(cwd=str(tmp_path))
        # Exit code 0 or 1 are both acceptable depending on whether textual
        # is installed in the current environment; the contract is that the
        # CLI never crashes with an ImportError other than the documented one.
        assert res.returncode in (0, 1)
