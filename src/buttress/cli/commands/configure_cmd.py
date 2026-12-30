"""Interactive and terminal configuration editor CLI command (`buttress configure`)."""

from __future__ import annotations

import sys
from pathlib import Path
from typing import Any

import click
from pydantic import ValidationError
from rich.console import Console
from rich.prompt import Confirm, Prompt
from rich.table import Table

from buttress.application.context import ApplicationContext
from buttress.configuration.discovery import (
    find_config_file,
)
from buttress.configuration.loader import load_config, load_raw_toml
from buttress.configuration.models import LayersContractConfig, ModuleConfig
from buttress.domain.exceptions import ConfigurationError
from buttress.domain.finding import Severity
from buttress.utils.atomic_write import update_toml_transaction

console = Console()
err_console = Console(stderr=True)


@click.command(name="configure")
@click.option(
    "--section",
    type=click.Choice(
        ["modules", "contracts", "layers", "interfaces", "forbidden", "policies", "dimensions"],
        case_sensitive=False,
    ),
    default="modules",
    help="Target configuration section to inspect or configure.",
)
@click.option(
    "--non-interactive",
    is_flag=True,
    help="Display configuration overview without interactive prompts.",
)
@click.pass_obj
def configure_cmd(
    ctx: ApplicationContext,
    section: str,
    non_interactive: bool,
) -> None:
    """Interactively inspect and configure project module boundaries and contracts."""
    config_file = find_config_file(ctx.project_root, ctx.config_path)
    if not config_file:
        err_console.print(
            "[bold red]Error:[/bold red] No Buttress configuration file found. Run 'buttress init' first."
        )
        raise click.exceptions.Exit(3)

    config = load_config(config_file)

    console.print(f"\n[bold cyan]Buttress Configuration Editor ({config_file.name})[/bold cyan]\n")
    console.print(f"Target Section: [bold magenta]{section.upper()}[/bold magenta]\n")

    section = section.lower()

    if section in ("modules", "policies"):
        table = Table(title="Configured Modules and Policies", header_style="bold cyan")
        table.add_column("Module Path", style="yellow")
        table.add_column("Allowed Dependencies (depends_on)")
        table.add_column("Forbidden Dependencies (cannot_depend_on)")
        table.add_column("Domain", style="blue")
        table.add_column("Utility?", style="magenta")
        table.add_column("Public Interface?", style="green")

        if not config.modules:
            console.print("[yellow]No module boundaries or policies configured.[/yellow]")
        else:
            for mod in config.modules:
                table.add_row(
                    mod.path,
                    ", ".join(mod.depends_on) if mod.depends_on else "[dim]<none>[/dim]",
                    ", ".join(mod.cannot_depend_on) if mod.cannot_depend_on else "[dim]<none>[/dim]",
                    mod.domain or "[dim]<none>[/dim]",
                    "Yes" if mod.is_utility else "No",
                    ", ".join(mod.public_interface) if mod.public_interface else "[dim]All[/dim]",
                )
            console.print(table)

    elif section == "contracts":
        table = Table(title="Configured Architectural Contracts", header_style="bold cyan")
        table.add_column("ID / Name", style="yellow")
        table.add_column("Contract Type", style="magenta")
        table.add_column("Severity", style="red")
        table.add_column("Details", style="cyan")

        if not config.contracts:
            console.print("[yellow]No architectural contracts configured.[/yellow]")
        else:
            for c in config.contracts:
                c_type = c.get("type", "unknown")
                details = ""
                if c_type == "layers":
                    if "dimensions" in c:
                        details = f"{len(c['dimensions'])} orthogonal dimensions"
                    else:
                        details = f"{len(c.get('layers', []))} layers"
                elif c_type == "forbidden":
                    details = f"{len(c.get('source_modules', []))} sources -> {len(c.get('forbidden_modules', []))} forbidden"
                elif c_type == "protected":
                    details = f"{len(c.get('packages', []))} packages"
                elif c_type == "independence":
                    details = f"{len(c.get('modules', []))} independent modules"
                elif c_type == "acyclic_siblings":
                    details = f"parent={c.get('parent_package', '<root>')}, recursive={c.get('recursive', True)}"

                table.add_row(
                    c.get("name", c.get("id", "unnamed")),
                    c_type,
                    str(c.get("severity", "error")).upper(),
                    details or "[dim]<none>[/dim]",
                )
            console.print(table)

    elif section == "layers":
        layer_contracts = [c for c in config.contracts if c.get("type") == "layers"]
        if not layer_contracts:
            console.print("[yellow]No layered architecture contracts configured.[/yellow]")
        else:
            for c in layer_contracts:
                c_name = c.get("name", "unnamed")
                table = Table(title=f"Layer Hierarchy: '{c_name}'", header_style="bold cyan")
                table.add_column("Dimension", style="blue")
                table.add_column("Index", style="dim", justify="right")
                table.add_column("Layer Module / Submodules", style="yellow")
                table.add_column("Containers", style="cyan")
                table.add_column("Closed?", style="magenta")
                table.add_column("Optional?", style="green")

                if "dimensions" in c and c["dimensions"]:
                    dims = c["dimensions"]
                    dim_entries = (
                        list(dims.items())
                        if isinstance(dims, dict)
                        else [(d.get("name", f"dim_{i}"), d) for i, d in enumerate(dims)]
                    )
                    for dim_name, dim_data in dim_entries:
                        dim_layers = dim_data.get("layers", []) if isinstance(dim_data, dict) else dim_data
                        dim_containers = ", ".join(dim_data.get("containers", [])) if isinstance(dim_data, dict) and dim_data.get("containers") else "[dim]<root>[/dim]"
                        dim_closed = "Yes" if isinstance(dim_data, dict) and dim_data.get("closed") else "No"
                        dim_optional = set(dim_data.get("optional_layers", [])) if isinstance(dim_data, dict) else set()
                        for idx, layer_item in enumerate(dim_layers):
                            l_name = ", ".join(layer_item) if isinstance(layer_item, list) else str(layer_item)
                            is_opt = "Yes" if l_name in dim_optional else "No"
                            table.add_row(dim_name, str(idx), l_name, dim_containers, dim_closed, is_opt)
                else:
                    layers_list = c.get("layers", [])
                    containers = ", ".join(c.get("containers", [])) or "[dim]<root>[/dim]"
                    closed = "Yes" if c.get("closed") else "No"
                    opt_set = set(c.get("optional_layers", []))
                    for idx, layer_item in enumerate(layers_list):
                        l_name = ", ".join(layer_item) if isinstance(layer_item, list) else str(layer_item)
                        is_opt = "Yes" if l_name in opt_set else "No"
                        table.add_row("1D (default)", str(idx), l_name, containers, closed, is_opt)

                console.print(table)
                console.print()

    elif section == "interfaces":
        table = Table(title="Configured Public Module Interfaces", header_style="bold cyan")
        table.add_column("Module Path", style="yellow")
        table.add_column("Public Interface Symbols", style="green")
        table.add_column("Exclusive (Strict)?", style="magenta")
        table.add_column("Utility?", style="cyan")
        table.add_column("Domain", style="blue")
        table.add_column("Deprecated Dependencies", style="red")

        modules_with_interfaces = [
            m for m in config.modules
            if m.public_interface is not None or m.exclusive_interface or m.is_utility or m.domain or m.deprecated_dependencies
        ]

        if not modules_with_interfaces:
            console.print("[yellow]No explicit public module interfaces configured.[/yellow]")
            console.print("[dim]Use 'buttress mod <path>' or edit buttress.toml to configure public interfaces.[/dim]")
        else:
            for mod in modules_with_interfaces:
                pub = ", ".join(mod.public_interface) if mod.public_interface else "[dim]All public symbols[/dim]"
                excl = "Yes" if mod.exclusive_interface else "No"
                util = "Yes" if mod.is_utility else "No"
                dom = mod.domain or "[dim]<none>[/dim]"
                deprec = f"{len(mod.deprecated_dependencies)} target(s)" if mod.deprecated_dependencies else "[dim]<none>[/dim]"
                table.add_row(mod.path, pub, excl, util, dom, deprec)
            console.print(table)

    elif section == "forbidden":
        table = Table(title="Forbidden Dependency Rules", header_style="bold cyan")
        table.add_column("Contract Name", style="yellow")
        table.add_column("Source Modules", style="cyan")
        table.add_column("Forbidden Target Modules", style="red")
        table.add_column("Allow Indirect?", style="magenta")
        table.add_column("As Packages?", style="blue")
        table.add_column("Severity", style="red")

        forbidden_contracts = [c for c in config.contracts if c.get("type") == "forbidden"]
        if not forbidden_contracts:
            console.print("[yellow]No forbidden dependency contracts configured.[/yellow]")
        else:
            for c in forbidden_contracts:
                table.add_row(
                    c.get("name", "unnamed"),
                    ", ".join(c.get("source_modules", [])),
                    ", ".join(c.get("forbidden_modules", [])),
                    "Yes" if c.get("allow_indirect") else "No",
                    "Yes" if c.get("as_packages", True) else "No",
                    str(c.get("severity", "error")).upper(),
                )
            console.print(table)

    elif section == "dimensions":
        layer_contracts = [c for c in config.contracts if c.get("type") == "layers" and "dimensions" in c]
        if not layer_contracts:
            console.print("[yellow]No multi-dimensional layer contracts configured.[/yellow]")
        else:
            table = Table(title="Orthogonal Architectural Dimensions", header_style="bold cyan")
            table.add_column("Contract Name", style="yellow")
            table.add_column("Dimension", style="blue")
            table.add_column("Layers (Top -> Bottom)", style="green")
            table.add_column("Containers", style="cyan")
            table.add_column("Closed?", style="magenta")
            table.add_column("Exhaustive?", style="red")

            for c in layer_contracts:
                dims = c["dimensions"]
                dim_entries = (
                    list(dims.items())
                    if isinstance(dims, dict)
                    else [(d.get("name", f"dim_{i}"), d) for i, d in enumerate(dims)]
                )
                for dim_name, dim_data in dim_entries:
                    raw_layers = dim_data.get("layers", []) if isinstance(dim_data, dict) else dim_data
                    layers_str = " -> ".join(
                        ", ".join(layer_item) if isinstance(layer_item, list) else str(layer_item)
                        for layer_item in raw_layers
                    )
                    containers_str = ", ".join(dim_data.get("containers", [])) if isinstance(dim_data, dict) and dim_data.get("containers") else "[dim]<root>[/dim]"
                    closed_str = "Yes" if isinstance(dim_data, dict) and dim_data.get("closed") else "No"
                    exh_str = "Yes" if isinstance(dim_data, dict) and dim_data.get("exhaustive") else "No"
                    table.add_row(
                        c.get("name", "unnamed"),
                        dim_name,
                        layers_str,
                        containers_str,
                        closed_str,
                        exh_str,
                    )
            console.print(table)

    if non_interactive:
        console.print("\n[dim]Run without --non-interactive in a terminal for interactive editing.[/dim]\n")
        return

    if not _is_interactive_tty():
        console.print("\n[green]Use 'buttress sync' to automatically align declared dependencies with code imports.[/green]\n")
        return

    _run_interactive_configure(config_file, section)


def _is_interactive_tty() -> bool:
    """Return True when standard input is attached to an interactive terminal."""
    return bool(sys.stdin.isatty())


def _extract_target_section(
    raw: dict[str, Any],
    config_file: Path,
    *,
    create: bool = False,
) -> dict[str, Any]:
    """Return the Buttress configuration table from raw TOML data."""
    if config_file.name != "pyproject.toml":
        return raw

    tool_section = raw.setdefault("tool", {}) if create else raw.get("tool", {})
    if not isinstance(tool_section, dict):
        raise ConfigurationError(
            f"[tool] in '{config_file}' must be a TOML table.",
            resource=str(config_file),
        )

    buttress_section = tool_section.setdefault("buttress", {}) if create else tool_section.get("buttress", {})
    if not isinstance(buttress_section, dict):
        raise ConfigurationError(
            f"[tool.buttress] in '{config_file}' must be a TOML table.",
            resource=str(config_file),
        )
    return buttress_section


def _load_target_section(config_file: Path) -> dict[str, Any]:
    """Load the Buttress configuration table from disk."""
    raw = load_raw_toml(config_file)
    return _extract_target_section(raw, config_file, create=False)


def _parse_csv(raw_value: str) -> list[str]:
    """Parse a comma-separated string into stripped non-empty items."""
    return [item.strip() for item in raw_value.split(",") if item.strip()]


def _run_interactive_configure(config_file: Path, section: str = "modules") -> None:
    """Dispatch interactive configuration editing for the selected section."""
    normalized = section.lower()

    if normalized in ("modules", "policies"):
        _configure_modules_interactive(config_file)
    elif normalized == "layers":
        _configure_layers_interactive(config_file)
    elif normalized == "interfaces":
        _configure_interfaces_interactive(config_file)
    elif normalized == "contracts":
        console.print(
            "[yellow]The 'contracts' overview is display-only in 'buttress configure'.[/yellow]\n"
            "[dim]Use 'buttress configure --section layers' to edit layer contracts, "
            "'buttress contracts list' / 'buttress contracts audit' to inspect contracts, "
            f"or edit {config_file.name} directly.[/dim]\n"
        )
    elif normalized == "forbidden":
        console.print(
            "[yellow]The 'forbidden' section is display-only in 'buttress configure'.[/yellow]\n"
            f"[dim]Edit [[contracts]] with type = \"forbidden\" in {config_file.name}, "
            "or use 'buttress mod <path> --cannot-depend-on <target>' for module-level rules.[/dim]\n"
        )
    elif normalized == "dimensions":
        console.print(
            "[yellow]The 'dimensions' section is display-only in 'buttress configure'.[/yellow]\n"
            f"[dim]Edit [contracts.dimensions] in {config_file.name} directly.[/dim]\n"
        )


def _configure_modules_interactive(config_file: Path) -> None:
    """Interactive prompt workflow for adding or updating module policies."""
    if not Confirm.ask("\nWould you like to add or update a module boundary policy?", default=False):
        console.print("\n[green]Use 'buttress sync' to automatically align declared dependencies with code imports.[/green]\n")
        return

    mod_path = Prompt.ask("Module path (e.g. myapp.services)").strip()
    if not mod_path:
        console.print("[yellow]Aborted: empty module path.[/yellow]")
        return

    target_data = _load_target_section(config_file)
    existing_modules = [m for m in target_data.get("modules", []) if isinstance(m, dict)]
    existing = next((m for m in existing_modules if m.get("path") == mod_path), None)

    curr_depends = ", ".join(str(x) for x in existing.get("depends_on", [])) if existing else ""
    curr_cannot = ", ".join(str(x) for x in existing.get("cannot_depend_on", [])) if existing else ""

    raw_depends = Prompt.ask("Allowed depends_on (comma-separated, leave blank for none)", default=curr_depends)
    depends_on = _parse_csv(raw_depends)
    raw_forbidden = Prompt.ask("Forbidden cannot_depend_on (comma-separated, leave blank for none)", default=curr_cannot)
    cannot_depend = _parse_csv(raw_forbidden)

    conflict = set(depends_on).intersection(set(cannot_depend))
    if conflict:
        err_console.print(
            f"[bold red]Configuration Conflict:[/bold red] Dependencies {sorted(conflict)} cannot be in both 'depends_on' and 'cannot_depend_on'."
        )
        raise click.exceptions.Exit(1)

    updated: dict[str, Any] = dict(existing) if existing else {}
    updated["path"] = mod_path
    updated["depends_on"] = depends_on
    updated["cannot_depend_on"] = cannot_depend

    def _apply(raw: dict[str, Any]) -> None:
        target = _extract_target_section(raw, config_file, create=True)
        mods: list[dict[str, Any]] = [
            m for m in target.get("modules", []) if not (isinstance(m, dict) and m.get("path") == mod_path)
        ]
        mods.append(updated)
        target["modules"] = mods

    update_toml_transaction(config_file, _apply)
    console.print(f"[bold green]✓ Saved module policy '{mod_path}' to {config_file.name}.[/bold green]\n")


def _configure_layers_interactive(config_file: Path) -> None:
    """Interactive prompt workflow for adding or updating a 1D layer contract."""
    if not Confirm.ask("\nWould you like to add or update a layer contract?", default=False):
        console.print(f"\n[dim]Edit [[contracts]] in {config_file.name} directly for advanced layer options.[/dim]\n")
        return

    contract_name = Prompt.ask("Layer contract name (e.g. architecture_layers)").strip()
    if not contract_name:
        console.print("[yellow]Aborted: empty contract name.[/yellow]")
        return

    target_data = _load_target_section(config_file)
    existing_contracts = [c for c in target_data.get("contracts", []) if isinstance(c, dict)]
    existing = next((c for c in existing_contracts if c.get("name") == contract_name), None)

    if existing is not None and existing.get("type") != "layers":
        err_console.print(
            f"[bold red]Error:[/bold red] Contract '{contract_name}' already exists with type '{existing.get('type')}', not 'layers'."
        )
        raise click.exceptions.Exit(1)

    if existing is not None and "dimensions" in existing and not existing.get("layers"):
        err_console.print(
            f"[bold red]Error:[/bold red] Contract '{contract_name}' is a multi-dimensional layer contract. "
            f"Edit [contracts.dimensions] in {config_file.name} directly."
        )
        raise click.exceptions.Exit(1)

    curr_layers = (
        ", ".join(", ".join(str(sub) for sub in item) if isinstance(item, list) else str(item) for item in existing.get("layers", []))
        if existing
        else ""
    )
    curr_containers = ", ".join(str(x) for x in existing.get("containers", [])) if existing else ""
    curr_closed = bool(existing.get("closed", False)) if existing else False
    curr_severity = str(existing.get("severity", Severity.ERROR.value)).lower() if existing else Severity.ERROR.value
    severity_choices = [s.value for s in Severity]
    if curr_severity not in severity_choices:
        curr_severity = Severity.ERROR.value

    raw_layers = Prompt.ask("Layers from top to bottom (comma-separated, at least 2)", default=curr_layers)
    layers_list = _parse_csv(raw_layers)
    if len(layers_list) < 2:
        err_console.print("[bold red]Error:[/bold red] A layer contract must define at least 2 layers.")
        raise click.exceptions.Exit(1)
    if len(layers_list) != len(set(layers_list)):
        err_console.print(f"[bold red]Error:[/bold red] Duplicate layer names are not allowed: {layers_list}")
        raise click.exceptions.Exit(1)

    raw_containers = Prompt.ask("Containers (comma-separated, leave blank for project root)", default=curr_containers)
    containers = _parse_csv(raw_containers)
    closed = Confirm.ask("Enforce closed layers (only adjacent lower layer imports allowed)?", default=curr_closed)
    severity = Prompt.ask("Severity", choices=severity_choices, default=curr_severity)

    updated: dict[str, Any] = dict(existing) if existing else {}
    updated["name"] = contract_name
    updated["type"] = "layers"
    updated["layers"] = layers_list
    if containers:
        updated["containers"] = containers
    else:
        updated.pop("containers", None)
    updated["closed"] = closed
    updated["severity"] = severity

    try:
        LayersContractConfig.model_validate(updated)
    except ValidationError as exc:
        err_console.print(f"[bold red]Validation Error:[/bold red] {exc}")
        raise click.exceptions.Exit(1) from exc

    def _apply(raw: dict[str, Any]) -> None:
        target = _extract_target_section(raw, config_file, create=True)
        contracts: list[dict[str, Any]] = [
            c for c in target.get("contracts", []) if not (isinstance(c, dict) and c.get("name") == contract_name)
        ]
        contracts.append(updated)
        target["contracts"] = contracts

    update_toml_transaction(config_file, _apply)
    console.print(f"[bold green]✓ Saved layer contract '{contract_name}' to {config_file.name}.[/bold green]\n")


def _configure_interfaces_interactive(config_file: Path) -> None:
    """Interactive prompt workflow for editing a module's public interface."""
    if not Confirm.ask("\nWould you like to configure a module's public interface?", default=False):
        console.print("\n[green]Use 'buttress mod <path> -p <symbol>' to configure public interfaces non-interactively.[/green]\n")
        return

    mod_path = Prompt.ask("Module path (e.g. myapp.services)").strip()
    if not mod_path:
        console.print("[yellow]Aborted: empty module path.[/yellow]")
        return

    target_data = _load_target_section(config_file)
    existing_modules = [m for m in target_data.get("modules", []) if isinstance(m, dict)]
    existing = next((m for m in existing_modules if m.get("path") == mod_path), None)

    curr_pub = (
        ", ".join(str(s) for s in existing.get("public_interface", []))
        if existing and existing.get("public_interface")
        else ""
    )
    curr_excl = bool(existing.get("exclusive_interface", True)) if existing else True

    raw_pub = Prompt.ask("Exposed public symbols (comma-separated, leave blank for all public symbols)", default=curr_pub)
    pub_symbols = _parse_csv(raw_pub)

    updated: dict[str, Any] = dict(existing) if existing else {}
    updated["path"] = mod_path
    if pub_symbols:
        exclusive = Confirm.ask(
            "Enforce exclusive public interface (unlisted symbols are private)?",
            default=curr_excl,
        )
        updated["public_interface"] = pub_symbols
        updated["exclusive_interface"] = exclusive
    else:
        updated.pop("public_interface", None)
        updated["exclusive_interface"] = False

    try:
        ModuleConfig.model_validate(updated)
    except ValidationError as exc:
        err_console.print(f"[bold red]Validation Error:[/bold red] {exc}")
        raise click.exceptions.Exit(1) from exc

    def _apply(raw: dict[str, Any]) -> None:
        target = _extract_target_section(raw, config_file, create=True)
        mods: list[dict[str, Any]] = [
            m for m in target.get("modules", []) if not (isinstance(m, dict) and m.get("path") == mod_path)
        ]
        mods.append(updated)
        target["modules"] = mods

    update_toml_transaction(config_file, _apply)
    console.print(f"[bold green]✓ Saved public interface for '{mod_path}' to {config_file.name}.[/bold green]\n")

