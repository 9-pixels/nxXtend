"""Rebuild root regression tests.

``nixos-rebuild switch --flake <dir>`` must receive the directory that holds
``flake.nix``. The edited file is not that directory in general: package
lists and Home Manager files routinely live in subdirectories of the root, so
deriving it from the edited file points the rebuild at a directory with no
``flake.nix`` — the edit is written, the rebuild fails, and the system is
left half-applied.

The root also may not be guessed from ``flake_path`` when flake management is
off: the setup wizard only asks for ``flake_path`` when flakes are enabled,
so the stored value is just the default ``/etc/nixos/flake.nix`` and using it
would rebuild a different system than the one that was edited.
"""
import io
from contextlib import redirect_stdout
from unittest.mock import MagicMock, patch

import main as main_mod
from core.config import rebuild_root
from core.target import Target
from core.writer import add_flake
from flakes.executor import execute
from flakes.models import FlakeOutput, FlakeSource, InstallationPlan

FLAKE_NIX = (
    '{\n  inputs = {\n    nixpkgs.url = "github:NixOS/nixpkgs";\n  };\n'
    '  outputs = { nixpkgs, ... }: {\n  };\n}\n'
)

SYS = "{\n  environment.systemPackages = with pkgs; [\n    git\n  ];\n}\n"


def _layout(tmp_path):
    """A flake root whose package list lives in a subdirectory."""
    root = tmp_path / "nixos"
    packages = root / "packages"
    packages.mkdir(parents=True)
    (root / "flake.nix").write_text(FLAKE_NIX)
    target = packages / "packages.nix"
    target.write_text(SYS)
    return root, target


def _config(root, target, flake_enabled=True):
    return {"setup": {
        "configuration_path": str(target),
        "flake_enabled": flake_enabled,
        "flake_path": str(root / "flake.nix"),
        "home_manager_enabled": False,
        "home_manager_path": str(root / "home" / "home.nix"),
        "unstable_variable": "unstable",
    }}


def _rebuild_dirs(mock_run):
    """Every directory passed to ``nixos-rebuild --flake``."""
    dirs = []
    for call in mock_run.call_args_list:
        argv = call[0][0]
        if argv and argv[0] == "nixos-rebuild":
            dirs.append(argv[argv.index("--flake") + 1])
    return dirs


def _plan(action="install", name="vim"):
    source = FlakeSource(url="github:user/repo", revision="abc123")
    output = FlakeOutput(
        name=name, type="packages", attribute=f"packages.x86_64-linux.{name}"
    )
    return InstallationPlan(
        source=source,
        output=output,
        action=action,
        system="x86_64-linux",
        flake_name="repo",
    )


def _pkg(name="vim"):
    pkg = MagicMock()
    pkg.name = name
    pkg.attribute = name
    pkg.source = "stable"
    pkg.version = "9.0"
    return pkg


# ── the helper ──────────────────────────────────────────────────────────────

def test_rebuild_root_uses_the_flake_directory_when_flakes_are_managed(tmp_path):
    root, target = _layout(tmp_path)
    assert rebuild_root(_config(root, target, flake_enabled=True)) == root


def test_rebuild_root_uses_the_configuration_directory_when_flakes_are_off(tmp_path):
    """flake_path is only the untouched default when the wizard never asked."""
    root, target = _layout(tmp_path)
    config = _config(root, target, flake_enabled=False)
    config["setup"]["flake_path"] = "/etc/nixos/flake.nix"

    assert rebuild_root(config) == target.parent


# ── the call sites ──────────────────────────────────────────────────────────

def test_install_rebuilds_the_flake_root_not_the_target_directory(tmp_path):
    root, target = _layout(tmp_path)
    config = _config(root, target)

    with patch("main.resolve_packages", return_value=([_pkg()], [])), \
         patch("main.show_searching"), patch("main.show_done"), \
         patch("main.show_source_select", return_value=1), \
         patch("main.show_summary", return_value=True), \
         patch("main.backup_files"), patch("main.restore_files"), \
         patch("main.subprocess.run") as mock_run, \
         redirect_stdout(io.StringIO()):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_install(["vim"], config)

    assert _rebuild_dirs(mock_run) == [str(root)]


def test_remove_rebuilds_the_flake_root_not_the_target_directory(tmp_path):
    root, target = _layout(tmp_path)
    config = _config(root, target)

    with patch("main.subprocess.run") as mock_run, \
         patch("main.backup_files"), \
         patch("builtins.input", side_effect=["y"]), \
         redirect_stdout(io.StringIO()):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_remove("git", config)

    assert _rebuild_dirs(mock_run) == [str(root)]


def test_upgrade_rebuilds_the_flake_root_not_the_target_directory(tmp_path):
    root, target = _layout(tmp_path)
    config = _config(root, target)

    with patch("main.subprocess.run") as mock_run, \
         redirect_stdout(io.StringIO()):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_upgrade(config)

    assert _rebuild_dirs(mock_run) == [str(root)]


def test_flakes_remove_rebuilds_the_flake_root(tmp_path):
    root, target = _layout(tmp_path)
    config = _config(root, target)

    flake_content, _target_content, status = add_flake(
        FLAKE_NIX, "repo", "github:x/y", "default", "nixosModule"
    )
    assert status == "success"
    (root / "flake.nix").write_text(flake_content)

    with patch("main.subprocess.run") as mock_run, \
         patch("main.backup_files"), \
         redirect_stdout(io.StringIO()):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_flakes_remove("repo", config)

    assert _rebuild_dirs(mock_run) == [str(root)]


def test_flakes_upgrade_rebuilds_the_flake_root(tmp_path):
    root, target = _layout(tmp_path)
    config = _config(root, target)

    with patch("main.subprocess.run") as mock_run, \
         redirect_stdout(io.StringIO()):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_flakes_upgrade(config)

    assert _rebuild_dirs(mock_run) == [str(root)]


# ── the pre-flight check ────────────────────────────────────────────────────

def test_install_refuses_before_writing_when_the_root_has_no_flake_nix(tmp_path):
    """A wrong flake_path must not leave a written-but-unbuilt configuration."""
    root, target = _layout(tmp_path)
    (root / "flake.nix").unlink()
    config = _config(root, target)
    before = target.read_text()
    out = io.StringIO()

    with patch("main.resolve_packages", return_value=([_pkg()], [])), \
         patch("main.show_searching"), patch("main.show_done"), \
         patch("main.show_source_select", return_value=1), \
         patch("main.show_summary", return_value=True), \
         patch("main.backup_files"), patch("main.restore_files"), \
         patch("main.subprocess.run") as mock_run, \
         redirect_stdout(out):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_install(["vim"], config)

    assert not mock_run.called, "no rebuild may be issued without a flake.nix"
    assert target.read_text() == before, "the package file must be untouched"
    assert "flake.nix not found" in out.getvalue()
    assert "check flake_path in" in out.getvalue()


def test_upgrade_refuses_when_the_root_has_no_flake_nix(tmp_path):
    root, target = _layout(tmp_path)
    (root / "flake.nix").unlink()
    config = _config(root, target)
    out = io.StringIO()

    with patch("main.subprocess.run") as mock_run, redirect_stdout(out):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_upgrade(config)

    assert not mock_run.called
    assert "flake.nix not found" in out.getvalue()


def test_remove_refuses_when_the_root_has_no_flake_nix(tmp_path):
    root, target = _layout(tmp_path)
    (root / "flake.nix").unlink()
    config = _config(root, target)
    before = target.read_text()
    out = io.StringIO()

    with patch("main.subprocess.run") as mock_run, redirect_stdout(out):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_remove("vim", config)

    assert not mock_run.called
    assert target.read_text() == before
    assert "flake.nix not found" in out.getvalue()


def test_flake_upgrade_refuses_when_the_root_has_no_flake_nix(tmp_path):
    root, target = _layout(tmp_path)
    (root / "flake.nix").unlink()
    config = _config(root, target, flake_enabled=True)
    out = io.StringIO()

    with patch("main.subprocess.run") as mock_run, redirect_stdout(out):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_flakes_upgrade(config)

    assert not mock_run.called, "nix flake update must not run either"
    assert "flake.nix not found" in out.getvalue()


def test_the_refusal_names_the_key_that_produced_the_root(tmp_path):
    """With flakes off the root comes from configuration_path, not flake_path."""
    root, target = _layout(tmp_path)
    (root / "flake.nix").unlink()
    config = _config(root, target, flake_enabled=False)
    out = io.StringIO()

    with patch("main.subprocess.run") as mock_run, redirect_stdout(out):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_upgrade(config)

    printed = out.getvalue()
    assert "check configuration_path in" in printed
    assert "check flake_path in" not in printed


def test_a_missing_target_file_is_reported_before_the_flake_check(tmp_path):
    """The specific problem wins: no flake.nix must not mask a missing file."""
    root, target = _layout(tmp_path)
    (root / "flake.nix").unlink()
    target.unlink()
    config = _config(root, target)
    out = io.StringIO()

    with patch("main.subprocess.run") as mock_run, redirect_stdout(out):
        mock_run.return_value = MagicMock(returncode=0)
        main_mod.handle_remove("vim", config)

    assert not mock_run.called
    assert "configuration file not found" in out.getvalue()
    assert "flake.nix not found" not in out.getvalue()


def test_executor_rebuilds_the_configuration_root_not_the_home_directory(tmp_path):
    """With flakes off, a home.nix in a subdirectory must not become the root."""
    root, target = _layout(tmp_path)
    home_dir = root / "home"
    home_dir.mkdir()
    home_file = home_dir / "home.nix"
    home_file.write_text("{\n  home.packages = [ pkgs.git ];\n}\n")

    config = _config(root, target, flake_enabled=False)
    config["setup"]["configuration_path"] = str(root / "configuration.nix")
    config["setup"]["home_manager_enabled"] = True
    config["setup"]["home_manager_path"] = str(home_file)

    with patch("flakes.executor.subprocess.run") as mock_run, \
         patch("flakes.executor.backup_files"):
        mock_run.return_value = MagicMock(returncode=0)
        assert execute([_plan()], config, target=Target.HOME).succeeded is True

    assert _rebuild_dirs(mock_run) == [str(root)]
