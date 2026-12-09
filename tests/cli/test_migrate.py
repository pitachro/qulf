import builtins
import os
import subprocess
import sys
from pathlib import Path
from types import ModuleType
from typing import Any
from unittest.mock import MagicMock, patch

import pytest
from typer.testing import CliRunner

from qulf.cli.commands.migrate import app

runner = CliRunner()


@pytest.fixture(autouse=True)
def isolate_cli(tmp_path: Path, monkeypatch: pytest.MonkeyPatch) -> None:
    monkeypatch.chdir(tmp_path)


class DummyDB:
    def __init__(self, name: str = "django") -> None:
        self.name = name


class DummyAuth:
    def __init__(self, name: str = "django") -> None:
        self.db = DummyDB(name)


@pytest.fixture(autouse=True)
def setup_dummy_app(monkeypatch: pytest.MonkeyPatch) -> None:
    dummy_module = ModuleType("dummy_app")
    setattr(dummy_module, "auth", DummyAuth("django"))
    monkeypatch.setitem(sys.modules, "dummy_app", dummy_module)
    Path(".qulf.toml").write_text("[qulf]\napp = 'dummy_app:auth'\n")


def _setup_alembic_project(
    revisions: dict[str, str | None] | None = None,
    base_dir: Path = Path("."),
) -> Path:
    config_path = base_dir / "alembic.ini"
    script_dir = base_dir / "alembic"
    versions_dir = script_dir / "versions"
    versions_dir.mkdir(parents=True, exist_ok=True)
    config_path.write_text(f"[alembic]\nscript_location = {script_dir}\n")
    for rev, down_rev in (revisions or {}).items():
        (versions_dir / f"{rev}.py").write_text(
            f'revision = "{rev}"\n'
            f"down_revision = {down_rev!r}\n"
            "branch_labels = None\n"
            "depends_on = None\n"
        )
    return config_path


class TestQulfMigrateCommand:
    def test_migrate_no_config(self) -> None:
        # Delete the file created by the autouse fixture!
        Path(".qulf.toml").unlink()

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Qulf config not found" in result.stdout

    def test_migrate_pyproject_config(self, monkeypatch: pytest.MonkeyPatch) -> None:
        Path("pyproject.toml").write_text("[tool.qulf]\napp = 'dummy_app:auth'\n")
        dummy_module = ModuleType("dummy_app")
        setattr(dummy_module, "auth", DummyAuth("mongo"))
        monkeypatch.setitem(sys.modules, "dummy_app", dummy_module)
        result = runner.invoke(app)
        assert result.exit_code == 0
        assert "does not require migrations" in result.stdout

    def test_migrate_bad_import(self) -> None:
        Path(".qulf.toml").write_text("[qulf]\napp = 'bad:path'\n")
        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Error loading Qulf instance" in result.stdout

    def test_migrate_mongo_and_memory_skips(self, setup_dummy_app: None) -> None:
        sys.modules["dummy_app"].auth.db.name = "mongo"
        result = runner.invoke(app)
        assert result.exit_code == 0
        assert "does not require migrations" in result.stdout

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_django_success(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        Path("manage.py").touch()
        result = runner.invoke(app, ["--apply"])
        assert result.exit_code == 0
        assert mock_run.call_count == 2
        assert "manage.py" in mock_run.call_args_list[0][0][0]

    def test_migrate_django_missing_manage_py(self, setup_dummy_app: None) -> None:
        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "'manage.py' not found" in result.stdout

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_success(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project({"rev_1": None})

        result = runner.invoke(app, ["-m", "custom_msg", "--apply"])
        assert result.exit_code == 0
        # order: upgrade head (existing) → autogenerate → upgrade head (new)
        assert mock_run.call_count == 3
        first_call, second_call, third_call = (
            mock_run.call_args_list[0][0][0],
            mock_run.call_args_list[1][0][0],
            mock_run.call_args_list[2][0][0],
        )
        assert first_call == ["alembic", "upgrade", "head"]
        assert "custom_msg" in second_call
        assert third_call == ["alembic", "upgrade", "head"]

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_no_apply_only_autogenerates(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        """Without --apply, only autogenerate runs; no upgrade calls."""
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project({"rev_1": None})

        result = runner.invoke(app, ["-m", "my_msg"])
        assert result.exit_code == 0
        assert mock_run.call_count == 1
        assert "revision" in mock_run.call_args_list[0][0][0]
        assert "my_msg" in mock_run.call_args_list[0][0][0]

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_apply_db_at_head(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        """
        --apply with DB already at head: upgrade is a no-op, autogenerate succeeds.
        """
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project({"rev_1": None, "rev_2": "rev_1"})

        result = runner.invoke(app, ["--apply"])
        assert result.exit_code == 0
        assert mock_run.call_count == 3
        assert mock_run.call_args_list[0][0][0] == ["alembic", "upgrade", "head"]
        assert "revision" in mock_run.call_args_list[1][0][0]
        assert mock_run.call_args_list[2][0][0] == ["alembic", "upgrade", "head"]

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_apply_db_behind_head(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        """--apply when the DB is behind head: existing migrations are applied first."""
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project({"rev_1": None, "rev_2": "rev_1"})

        # Simulate the first upgrade (catching up) succeeding, then autogenerate,
        # then the final upgrade for the new migration.
        mock_run.return_value = None

        result = runner.invoke(app, ["--apply"])
        assert result.exit_code == 0
        assert mock_run.call_count == 3
        # First call must be the catch-up upgrade, not autogenerate
        assert mock_run.call_args_list[0][0][0] == ["alembic", "upgrade", "head"]
        assert "--autogenerate" in mock_run.call_args_list[1][0][0]
        assert mock_run.call_args_list[2][0][0] == ["alembic", "upgrade", "head"]

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_zero_heads(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project()

        result = runner.invoke(app)
        assert result.exit_code == 0
        assert mock_run.call_count == 1

    @pytest.mark.parametrize("cli_args", [[], ["--apply"]])
    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_multiple_heads_aborts(
        self,
        mock_run: MagicMock,
        cli_args: list[str],
        setup_dummy_app: None,
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project(
            {
                "rev_base": None,
                "rev_head_a": "rev_base",
                "rev_head_b": "rev_base",
            }
        )

        result = runner.invoke(app, cli_args)
        assert result.exit_code == 1
        assert "Multiple Alembic migration heads detected" in result.stdout
        assert "rev_head_a" in result.stdout
        assert "rev_head_b" in result.stdout
        assert "rev_base" not in result.stdout
        mock_run.assert_not_called()

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_invalid_alembic_config(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        Path("alembic.ini").touch()

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Error reading Alembic configuration" in result.stdout
        mock_run.assert_not_called()

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_alembic_not_installed(
        self,
        mock_run: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        setup_dummy_app: None,
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project({"rev_1": None})

        real_import = builtins.__import__

        def fake_import(name: str, *args: Any, **kwargs: Any) -> Any:
            if name == "alembic" or name.startswith("alembic."):
                raise ImportError("No module named 'alembic'")
            return real_import(name, *args, **kwargs)

        monkeypatch.setattr(builtins, "__import__", fake_import)

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Alembic is not installed" in result.stdout
        assert "pip install qulf[alembic]" in result.stdout
        mock_run.assert_not_called()

    def test_migrate_sqlalchemy_missing_ini(self, setup_dummy_app: None) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "'alembic.ini' not found" in result.stdout

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_subprocess_called_process_error(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        Path("manage.py").touch()
        mock_run.side_effect = subprocess.CalledProcessError(1, "cmd")
        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "failed with exit code 1" in result.stdout

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_subprocess_not_found(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        Path("manage.py").touch()
        mock_run.side_effect = FileNotFoundError()
        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Could not execute" in result.stdout

    def test_migrate_unknown_orm(self, setup_dummy_app: None) -> None:
        sys.modules["dummy_app"].auth.db.name = "fake_orm"
        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Unknown ORM" in result.stdout

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_honors_alembic_config_env(
        self,
        mock_run: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        setup_dummy_app: None,
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        _setup_alembic_project({"root_rev": None})
        custom_cfg = _setup_alembic_project(
            {"rev_base": None, "rev_a": "rev_base", "rev_b": "rev_base"},
            base_dir=Path("custom"),
        )
        monkeypatch.setenv("ALEMBIC_CONFIG", str(custom_cfg))

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "rev_a" in result.stdout
        assert "rev_b" in result.stdout
        mock_run.assert_not_called()

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_alembic_config_env_single_head(
        self,
        mock_run: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        setup_dummy_app: None,
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        custom_cfg = _setup_alembic_project({"rev_1": None}, base_dir=Path("custom"))
        monkeypatch.setenv("ALEMBIC_CONFIG", str(custom_cfg))

        result = runner.invoke(app)
        assert result.exit_code == 0
        assert mock_run.call_count == 1

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_pyproject_toml_script_location(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        Path("alembic.ini").write_text("[alembic]\n")
        versions_dir = Path("migrations/versions")
        versions_dir.mkdir(parents=True)
        (versions_dir / "rev_1.py").write_text(
            'revision = "rev_1"\ndown_revision = None\n'
        )
        Path("pyproject.toml").write_text(
            '[tool.alembic]\nscript_location = "migrations"\n'
        )

        result = runner.invoke(app)
        assert result.exit_code == 0
        assert mock_run.call_count == 1

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_pyproject_only_without_ini(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        versions_dir = Path("migrations/versions")
        versions_dir.mkdir(parents=True)
        (versions_dir / "rev_1.py").write_text(
            'revision = "rev_1"\ndown_revision = None\n'
        )
        Path("pyproject.toml").write_text(
            '[tool.alembic]\nscript_location = "migrations"\n'
        )

        result = runner.invoke(app)
        assert result.exit_code == 0
        assert mock_run.call_count == 1

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_pyproject_unrelated_toml_no_ini_fails(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        Path("pyproject.toml").write_text('[tool.qulf]\napp = "dummy_app:auth"\n')

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "'alembic.ini' not found" in result.stdout
        mock_run.assert_not_called()

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_invalid_pyproject_toml_surfaces_command_error(
        self, mock_run: MagicMock, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        Path("pyproject.toml").write_text('[tool]\nalembic = "invalid"\n')

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "Error reading Alembic configuration" in result.stdout
        assert "Incorrect TOML format" in result.stdout
        mock_run.assert_not_called()

    @patch("qulf.cli.commands.migrate.subprocess.run")
    def test_migrate_sqlalchemy_alembic_config_env_pyproject_toml(
        self,
        mock_run: MagicMock,
        monkeypatch: pytest.MonkeyPatch,
        setup_dummy_app: None,
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        versions_dir = Path("custom/migrations/versions")
        versions_dir.mkdir(parents=True)
        (versions_dir / "rev_base.py").write_text(
            'revision = "rev_base"\ndown_revision = None\n'
        )
        (versions_dir / "rev_a.py").write_text(
            'revision = "rev_a"\ndown_revision = "rev_base"\n'
        )
        (versions_dir / "rev_b.py").write_text(
            'revision = "rev_b"\ndown_revision = "rev_base"\n'
        )
        custom_toml = Path("custom/pyproject.toml")
        custom_toml.write_text(
            '[tool.alembic]\nscript_location = "custom/migrations"\n'
        )
        monkeypatch.setenv("ALEMBIC_CONFIG", str(custom_toml))

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "rev_a" in result.stdout
        assert "rev_b" in result.stdout
        mock_run.assert_not_called()

    def test_migrate_sqlalchemy_alembic_config_env_missing_file(
        self, monkeypatch: pytest.MonkeyPatch, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        monkeypatch.setenv("ALEMBIC_CONFIG", "missing/alembic.ini")

        result = runner.invoke(app)
        assert result.exit_code == 1
        assert "'missing/alembic.ini' not found" in result.stdout

    def test_migrate_sqlalchemy_real_subprocess_pyproject_parity(
        self, monkeypatch: pytest.MonkeyPatch, setup_dummy_app: None
    ) -> None:
        sys.modules["dummy_app"].auth.db.name = "sqlalchemy"
        monkeypatch.setenv(
            "PATH",
            f"{Path(sys.executable).parent}{os.pathsep}{os.environ.get('PATH', '')}",
        )

        subprocess.run(["alembic", "init", "-t", "pyproject", "migrations"], check=True)

        ini_path = Path("alembic.ini")
        ini_path.write_text(
            ini_path.read_text(encoding="utf-8").replace(
                "driver://user:pass@localhost/dbname", "sqlite:///./test.db"
            ),
            encoding="utf-8",
        )

        env_path = Path("migrations/env.py")
        env_path.write_text(
            env_path.read_text(encoding="utf-8").replace(
                "target_metadata = None",
                "from sqlalchemy import MetaData\n\ntarget_metadata = MetaData()",
            ),
            encoding="utf-8",
        )

        subprocess.run(
            ["alembic", "revision", "-m", "base", "--rev-id", "rev_base"], check=True
        )
        subprocess.run(["alembic", "upgrade", "head"], check=True)
        subprocess.run(
            ["alembic", "revision", "-m", "branch_a", "--rev-id", "rev_a"], check=True
        )
        subprocess.run(
            [
                "alembic",
                "revision",
                "-m",
                "branch_b",
                "--head",
                "rev_base",
                "--splice",
                "--rev-id",
                "rev_b",
            ],
            check=True,
        )

        blocked = runner.invoke(app, ["--apply"])
        assert blocked.exit_code == 1
        assert "rev_a" in blocked.stdout
        assert "rev_b" in blocked.stdout

        subprocess.run(["alembic", "merge", "heads", "-m", "merge"], check=True)

        recovered = runner.invoke(app, ["--apply", "-m", "after_merge"])
        assert recovered.exit_code == 0
