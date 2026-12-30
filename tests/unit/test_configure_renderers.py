"""Unit tests for buttress configure Rich table renderers."""

from __future__ import annotations

from pathlib import Path

import pytest
from click.testing import CliRunner

from buttress.cli.entrypoint import cli
from buttress.configuration.loader import load_config, load_raw_toml


@pytest.fixture
def sample_config_repo(tmp_path: Path):
    repo = tmp_path / "project"
    repo.mkdir()

    (repo / "buttress.toml").write_text("""
source_roots = ["src"]
project_packages = ["app"]

[[modules]]
path = "app.presentation"
depends_on = ["app.domain"]
cannot_depend_on = ["app.data"]
public_interface = ["render_view", "get_handler"]
exclusive_interface = true
domain = "frontend"

[[modules]]
path = "app.utils"
is_utility = true

[[contracts]]
name = "strict_layers"
type = "layers"
layers = ["app.presentation", "app.domain", "app.data"]
containers = ["app"]
closed = true
severity = "error"

[[contracts]]
name = "multidim_layers"
type = "layers"

[contracts.dimensions.technical]
layers = ["presentation", "domain", "data"]
containers = ["app"]

[contracts.dimensions.domain]
layers = ["billing", "common"]
containers = ["app"]

[[contracts]]
name = "no_data_in_web"
type = "forbidden"
source_modules = ["app.presentation"]
forbidden_modules = ["app.data"]
allow_indirect = false
as_packages = true
severity = "error"
""")
    return repo


class TestConfigureRenderers:
    """Verify table rendering for all configure sections."""

    def test_configure_modules(self, sample_config_repo: Path) -> None:
        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(cli, ["--root", str(sample_config_repo), "configure", "--section", "modules", "--non-interactive"])
        assert res.exit_code == 0
        assert "Configured Modules and Policies" in res.output
        assert "app.presentation" in res.output
        assert "app.domain" in res.output
        assert "frontend" in res.output

    def test_configure_contracts(self, sample_config_repo: Path) -> None:
        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(cli, ["--root", str(sample_config_repo), "configure", "--section", "contracts", "--non-interactive"])
        assert res.exit_code == 0
        assert "Configured Architectural Contracts" in res.output
        assert "strict_layers" in res.output
        assert "multidim_layers" in res.output
        assert "no_data_in_web" in res.output

    def test_configure_layers(self, sample_config_repo: Path) -> None:
        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(cli, ["--root", str(sample_config_repo), "configure", "--section", "layers", "--non-interactive"])
        assert res.exit_code == 0
        assert "Layer Hierarchy: 'strict_layers'" in res.output
        assert "app.presentation" in res.output
        assert "app.domain" in res.output
        assert "Layer Hierarchy: 'multidim_layers'" in res.output
        assert "technical" in res.output
        assert "domain" in res.output

    def test_configure_interfaces(self, sample_config_repo: Path) -> None:
        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(cli, ["--root", str(sample_config_repo), "configure", "--section", "interfaces", "--non-interactive"])
        assert res.exit_code == 0
        assert "Configured Public Module Interfaces" in res.output
        assert "app.presentation" in res.output
        assert "render_view, get_handler" in res.output
        assert "Yes" in res.output  # exclusive_interface

    def test_configure_forbidden(self, sample_config_repo: Path) -> None:
        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(cli, ["--root", str(sample_config_repo), "configure", "--section", "forbidden", "--non-interactive"])
        assert res.exit_code == 0
        assert "Forbidden Dependency Rules" in res.output
        assert "no_data_in_web" in res.output
        assert "app.presentation" in res.output
        assert "app.data" in res.output

    def test_configure_dimensions(self, sample_config_repo: Path) -> None:
        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(cli, ["--root", str(sample_config_repo), "configure", "--section", "dimensions", "--non-interactive"])
        assert res.exit_code == 0
        assert "Orthogonal Architectural Dimensions" in res.output
        assert "multidim_layers" in res.output
        assert "technical" in res.output
        assert "presentation -> domain -> data" in res.output


class TestConfigureInteractiveSections:
    """Verify section-aware interactive editing and display-only messaging."""

    def test_interactive_layers_updates_contract_and_preserves_unrelated_fields(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        raw_before = cfg_path.read_text(encoding="utf-8")
        # Add an unrelated field on strict_layers to verify preservation
        cfg_path.write_text(
            raw_before.replace(
                'severity = "error"\n\n[[contracts]]\nname = "multidim_layers"',
                'severity = "error"\nguidance = "Keep layers clean"\n\n[[contracts]]\nname = "multidim_layers"',
            ),
            encoding="utf-8",
        )
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        user_input = "\n".join(
            [
                "y",
                "strict_layers",
                "app.api, app.domain, app.infra",
                "app",
                "n",
                "warning",
            ]
        ) + "\n"

        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input=user_input,
        )
        assert res.exit_code == 0, res.output
        assert "Saved layer contract 'strict_layers'" in res.output
        assert "module boundary policy" not in res.output

        loaded = load_config(cfg_path)
        strict_layers = next(c for c in loaded.contracts if c.get("name") == "strict_layers")
        assert strict_layers["type"] == "layers"
        assert strict_layers["layers"] == ["app.api", "app.domain", "app.infra"]
        assert strict_layers["containers"] == ["app"]
        assert strict_layers["closed"] is False
        assert strict_layers["severity"] == "warning"
        assert strict_layers["guidance"] == "Keep layers clean"

        # Unrelated contracts and modules remain intact
        assert any(c.get("name") == "multidim_layers" for c in loaded.contracts)
        assert any(c.get("name") == "no_data_in_web" for c in loaded.contracts)
        pres = next(m for m in loaded.modules if m.path == "app.presentation")
        assert pres.public_interface == ["render_view", "get_handler"]

    def test_interactive_layers_rejects_fewer_than_two_layers(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_text = cfg_path.read_text(encoding="utf-8")
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input="y\nnew_layers\napp.only_one\n",
        )
        assert res.exit_code == 1
        assert "at least 2 layers" in res.output
        assert cfg_path.read_text(encoding="utf-8") == before_text

    def test_interactive_layers_rejects_non_layers_contract_name(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_text = cfg_path.read_text(encoding="utf-8")
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input="y\nno_data_in_web\n",
        )
        assert res.exit_code == 1
        assert "not 'layers'" in res.output
        assert cfg_path.read_text(encoding="utf-8") == before_text

    def test_interactive_interfaces_edits_public_interface_and_preserves_module_fields(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        user_input = "\n".join(
            [
                "y",
                "app.presentation",
                "render_view, create_router",
                "n",
            ]
        ) + "\n"

        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "interfaces"],
            input=user_input,
        )
        assert res.exit_code == 0, res.output
        assert "Saved public interface for 'app.presentation'" in res.output
        assert "module boundary policy" not in res.output

        loaded = load_config(cfg_path)
        pres = next(m for m in loaded.modules if m.path == "app.presentation")
        assert pres.public_interface == ["render_view", "create_router"]
        assert pres.exclusive_interface is False
        assert pres.depends_on == ["app.domain"]
        assert pres.cannot_depend_on == ["app.data"]
        assert pres.domain == "frontend"

        # Other modules and contracts remain intact
        assert any(m.path == "app.utils" and m.is_utility for m in loaded.modules)
        assert len(loaded.contracts) == 3

    def test_interactive_modules_preserves_unrelated_module_fields(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        user_input = "\n".join(
            [
                "y",
                "app.presentation",
                "app.domain, app.utils",
                "app.data",
            ]
        ) + "\n"

        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "modules"],
            input=user_input,
        )
        assert res.exit_code == 0, res.output
        loaded = load_config(cfg_path)
        pres = next(m for m in loaded.modules if m.path == "app.presentation")
        assert pres.depends_on == ["app.domain", "app.utils"]
        assert pres.cannot_depend_on == ["app.data"]
        assert pres.public_interface == ["render_view", "get_handler"]
        assert pres.exclusive_interface is True
        assert pres.domain == "frontend"

    @pytest.mark.parametrize("section", ["contracts", "forbidden", "dimensions"])
    def test_interactive_display_only_sections_do_not_enter_module_editor(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        section: str,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_raw = load_raw_toml(cfg_path)
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", section],
            input="y\nshould.not.be.written\n",
        )
        assert res.exit_code == 0, res.output
        assert "display-only" in res.output
        assert "module boundary policy" not in res.output
        assert load_raw_toml(cfg_path) == before_raw

    def test_interactive_layers_preserves_nested_sibling_groups_on_default(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        cfg_path.write_text(
            """
source_roots = ["src"]
project_packages = ["app"]

[[contracts]]
name = "sibling_layers"
type = "layers"
layers = ["app.api", ["app.billing", "app.orders"], "app.data"]
containers = ["app"]
closed = false
severity = "error"
""",
            encoding="utf-8",
        )
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        # Accept default layers and containers, flip closed to True, switch severity to warning
        user_input = "\n".join(["y", "sibling_layers", "", "", "y", "warning"]) + "\n"
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input=user_input,
        )
        assert res.exit_code == 0, res.output

        loaded = load_config(cfg_path)
        contract = next(c for c in loaded.contracts if c.get("name") == "sibling_layers")
        assert contract["layers"] == ["app.api", ["app.billing", "app.orders"], "app.data"]
        assert contract["containers"] == ["app"]
        assert contract["closed"] is True
        assert contract["severity"] == "warning"

    @pytest.mark.parametrize(
        ("layers_input", "expected_snippet"),
        [
            ("app.api, app.billing | , app.data", "Empty module name in sibling layer group"),
            ("app.api, app.billing | app.api, app.data", "Duplicate layer names are not allowed"),
        ],
    )
    def test_interactive_layers_rejects_invalid_sibling_groups(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
        layers_input: str,
        expected_snippet: str,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_text = cfg_path.read_text(encoding="utf-8")
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input=f"y\nnew_layers\n{layers_input}\n",
        )
        assert res.exit_code == 1
        assert expected_snippet in res.output
        assert cfg_path.read_text(encoding="utf-8") == before_text

    def test_interactive_layers_rejects_multidimensional_contract(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_text = cfg_path.read_text(encoding="utf-8")
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input="y\nmultidim_layers\n",
        )
        assert res.exit_code == 1
        assert "multi-dimensional" in res.output
        assert cfg_path.read_text(encoding="utf-8") == before_text

    def test_interactive_layers_escapes_bracketed_contract_name(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_text = cfg_path.read_text(encoding="utf-8")
        cfg_path.write_text(
            before_text
            + '\n[[contracts]]\nname = "bad[/tag]"\ntype = "forbidden"\n'
            + 'source_modules = ["app.a"]\nforbidden_modules = ["app.b"]\n',
            encoding="utf-8",
        )
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "layers"],
            input="y\nbad[/tag]\n",
        )
        assert res.exit_code == 1
        assert "bad[/tag]" in res.output
        assert "not 'layers'" in res.output

    def test_interactive_layers_and_interfaces_support_pyproject_toml(
        self,
        tmp_path: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        repo = tmp_path / "pyproj"
        repo.mkdir()
        cfg_path = repo / "pyproject.toml"
        cfg_path.write_text(
            """
[project]
name = "demo"
version = "0.1.0"

[tool.ruff]
line-length = 100

[tool.buttress]
source_roots = ["src"]
project_packages = ["app"]

[[tool.buttress.modules]]
path = "app.service"
domain = "core"
depends_on = ["app.repo"]
""",
            encoding="utf-8",
        )
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)
        runner = CliRunner(env={"COLUMNS": "200"})

        res_layers = runner.invoke(
            cli,
            ["--root", str(repo), "configure", "--section", "layers"],
            input="y\ncore_layers\napp.api, app.service | app.worker, app.repo\napp\ny\nerror\n",
        )
        assert res_layers.exit_code == 0, res_layers.output

        res_ifaces = runner.invoke(
            cli,
            ["--root", str(repo), "configure", "--section", "interfaces"],
            input="y\napp.service\nrun_job\ny\n",
        )
        assert res_ifaces.exit_code == 0, res_ifaces.output

        raw = load_raw_toml(cfg_path)
        assert raw["project"]["name"] == "demo"
        assert raw["tool"]["ruff"]["line-length"] == 100
        loaded = load_config(cfg_path)
        svc = next(m for m in loaded.modules if m.path == "app.service")
        assert svc.public_interface == ["run_job"]
        assert svc.exclusive_interface is True
        assert svc.domain == "core"
        assert svc.depends_on == ["app.repo"]
        contract = next(c for c in loaded.contracts if c.get("name") == "core_layers")
        assert contract["layers"] == ["app.api", ["app.service", "app.worker"], "app.repo"]

    def test_interactive_interfaces_blank_symbols_clears_public_and_exclusive(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        # Single space clears the default public_interface (empty Enter accepts default)
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "interfaces"],
            input="y\napp.presentation\n \n",
        )
        assert res.exit_code == 0, res.output
        loaded = load_config(cfg_path)
        pres = next(m for m in loaded.modules if m.path == "app.presentation")
        assert pres.public_interface is None
        assert pres.exclusive_interface is False
        assert pres.depends_on == ["app.domain"]

    def test_interactive_modules_rejects_overlapping_depends_and_cannot_depend(
        self,
        sample_config_repo: Path,
        monkeypatch: pytest.MonkeyPatch,
    ) -> None:
        cfg_path = sample_config_repo / "buttress.toml"
        before_text = cfg_path.read_text(encoding="utf-8")
        monkeypatch.setattr("buttress.cli.commands.configure_cmd._is_interactive_tty", lambda: True)

        runner = CliRunner(env={"COLUMNS": "200"})
        res = runner.invoke(
            cli,
            ["--root", str(sample_config_repo), "configure", "--section", "modules"],
            input="y\napp.presentation\napp.data\napp.data\n",
        )
        assert res.exit_code == 1
        assert "Configuration Conflict" in res.output
        assert cfg_path.read_text(encoding="utf-8") == before_text
