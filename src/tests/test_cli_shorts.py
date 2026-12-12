"""CLI composition & validation tests.

All tests mock handlers and subprocess — no real nixos-rebuild, no real
nix flake update, no file changes. Verifies:
  - short forms -i/-r/-u/-f and compositions
  - -f defaults to install
  - long-form compatibility (incl. 'flake install')
  - -H placement flexibility
  - invalid combinations rejected (exit 2)
  - upgrade -H / flake upgrade -H / flake update -H rejected BEFORE
    any external command runs (exit 1)
  - the retired 'flakes' spelling still dispatches, and never reaches help

Migrated from the original script harness; every ``check`` maps 1:1 to a
collected pytest test instance.
"""
import contextlib
import io
import sys

import pytest

from core.target import Target

# Python 3.11's argparse cannot bind the second nargs="?" positional when -H
# sits between it and the first. Only the three flakes-removal compositions
# below are affected; strict=True turns an unexpected pass into a failure so
# the workaround is removed as soon as the behaviour is fixed upstream.
_PY311_XFAIL = pytest.mark.xfail(
    sys.version_info[:2] == (3, 11),
    reason="Known argparse positional parsing incompatibility on Python 3.11",
    strict=True,
)


# ── [1] Short commands reach the canonical handlers ─────────────────────────

@pytest.mark.parametrize("argv,op,expected", [
    (["nx", "-i", "firefox"], "install", ["firefox"]),
    (["nx", "-r", "firefox"], "remove", "firefox"),
], ids=[
    "-i firefox → handle_install([firefox])",
    "-r firefox → handle_remove(firefox)",
])
def test_short_commands_reach_canonical_handlers(argv, op, expected, run_cli, cli_config):
    _, calls, _ = run_cli(argv)
    assert calls == [(op, (expected, cli_config), {"requested": None})]


def test_short_install_accepts_several_names(run_cli, cli_config):
    """`nx -i a b c` carries every name to the handler in order."""
    _, calls, _ = run_cli(["nx", "-i", "btop", "firefox", "git"])
    assert calls == [("install", (["btop", "firefox", "git"], cli_config),
                               {"requested": None})]


def test_long_install_accepts_several_names(run_cli, cli_config):
    _, calls, _ = run_cli(["nx", "install", "btop", "firefox"])
    assert calls == [("install", (["btop", "firefox"], cli_config),
                               {"requested": None})]


def test_short_upgrade_reaches_handler(run_cli, cli_config):
    _, calls, _ = run_cli(["nx", "-u"])
    assert calls == [("upgrade", (cli_config,), {})]


# ── [2] -f compositions ────────────────────────────────────────────────────

@pytest.mark.parametrize("argv,op,name", [
    (["nx", "-f", "github:user/repo"], "flakes_install", "github:user/repo"),
    (["nx", "-f", "-i", "github:user/repo"], "flakes_install", "github:user/repo"),
    (["nx", "-f", "-r", "github:user/repo"], "flakes_remove", "github:user/repo"),
], ids=[
    "-f <url> → handle_flakes_install(url) (default install)",
    "-f -i <url> → handle_flakes_install(url) (explicit install)",
    "-f -r <name> → handle_flakes_remove(name)",
])
def test_flake_flag_compositions(argv, op, name, run_cli, cli_config):
    _, calls, _ = run_cli(argv)
    assert calls == [(op, (name, cli_config), {"requested": None})]


def test_flake_upgrade_short_flag(run_cli, cli_config):
    _, calls, _ = run_cli(["nx", "-f", "-u"])
    assert calls == [("flakes_upgrade", (cli_config,), {})]


# ── [3] Long-form compatibility ─────────────────────────────────────────────

@pytest.mark.parametrize("argv,op", [
    (["nx", "install", "firefox"], "install"),
    (["nx", "remove", "firefox"], "remove"),
    (["nx", "upgrade"], "upgrade"),
    (["nx", "flake", "github:user/repo"], "flakes_install"),
    (["nx", "flake", "remove", "x"], "flakes_remove"),
    (["nx", "flake", "upgrade"], "flakes_upgrade"),
    (["nx", "flake", "update"], "flakes_upgrade"),
], ids=[
    "install firefox → handle_install",
    "remove firefox → handle_remove",
    "upgrade → handle_upgrade",
    "flake <url> → handle_flakes_install",
    "flake remove x → handle_flakes_remove",
    "flake upgrade → handle_flakes_upgrade",
    "flake update → handle_flakes_upgrade (alias)",
])
def test_long_forms_reach_canonical_handlers(argv, op, run_cli):
    _, calls, _ = run_cli(argv)
    assert calls[0][0] == op


def test_flakes_install_explicit_form(run_cli, cli_config):
    _, calls, _ = run_cli(["nx", "flake", "install", "github:user/repo"])
    assert calls == [("flakes_install", ("github:user/repo", cli_config), {"requested": None})]


# ── [4] -H composition ──────────────────────────────────────────────────────

@pytest.mark.parametrize("argv,op,name", [
    pytest.param(["nx", "-i", "-H", "firefox"], "install", ["firefox"],
                 id="-i -H firefox → install with requested=HOME"),
    pytest.param(["nx", "-r", "-H", "firefox"], "remove", "firefox",
                 id="-r -H firefox → remove with requested=HOME"),
    pytest.param(["nx", "-f", "-H", "github:user/repo"], "flakes_install", "github:user/repo",
                 id="-f -H <url> → flakes install with requested=HOME"),
    pytest.param(["nx", "-f", "-r", "-H", "github:user/repo"], "flakes_remove", "github:user/repo",
                 id="-f -r -H <url> → flakes remove with requested=HOME", marks=_PY311_XFAIL),
    pytest.param(["nx", "-f", "-H", "-r", "github:user/repo"], "flakes_remove", "github:user/repo",
                 id="-f -H -r <url> → same (-H between flags)", marks=_PY311_XFAIL),
    pytest.param(["nx", "-H", "-f", "-r", "github:user/repo"], "flakes_remove", "github:user/repo",
                 id="-H -f -r <url> → same (-H first)", marks=_PY311_XFAIL),
    pytest.param(["nx", "install", "firefox", "-H"], "install", ["firefox"],
                 id="long form: -H last still works (no regression)"),
    pytest.param(["nx", "install", "-H", "firefox"], "install", ["firefox"],
                 id="long form: -H before arg still works"),
])
def test_home_flag_composition(argv, op, name, run_cli, cli_config):
    _, calls, _ = run_cli(argv)
    assert calls == [(op, (name, cli_config), {"requested": Target.HOME})]


# ── [5] Invalid combinations → exit 2, no handler runs ──────────────────────

@pytest.mark.parametrize("argv", [
    ["nx", "-i", "-r", "x"],
    ["nx", "-i", "-u"],
    ["nx", "-r", "-u"],
    ["nx", "-i", "install", "x"],
], ids=[
    "-i -r x → exit 2, nothing dispatched",
    "-i -u → exit 2, nothing dispatched",
    "-r -u → exit 2, nothing dispatched",
    "-i install x (short + subcommand) → exit 2",
])
def test_invalid_combinations_rejected(argv, run_cli):
    code, calls, _ = run_cli(argv)
    assert code == 2
    assert calls == []


# ── [6] upgrade -H rejected BEFORE any external command ─────────────────────

@pytest.mark.parametrize("argv,label", [
    (["nx", "upgrade", "-H"], "upgrade -H"),
    (["nx", "upgrade", "--home"], "upgrade --home"),
    (["nx", "upgrade", "-home"], "upgrade -home"),
    (["nx", "-u", "-H"], "-u -H (short form)"),
    (["nx", "flake", "upgrade", "-H"], "flake upgrade -H"),
    (["nx", "flake", "update", "-H"], "flake update -H"),
    (["nx", "-f", "-u", "-H"], "-f -u -H (short form)"),
], ids=[
    "upgrade -H → exit 1, no handler, no subprocess",
    "upgrade --home → exit 1, no handler, no subprocess",
    "upgrade -home → exit 1, no handler, no subprocess",
    "-u -H (short form) → exit 1, no handler, no subprocess",
    "flake upgrade -H → exit 1, no handler, no subprocess",
    "flake update -H → exit 1, no handler, no subprocess",
    "-f -u -H (short form) → exit 1, no handler, no subprocess",
])
def test_home_upgrade_rejected_before_execution(argv, label, run_cli):
    # The subprocess assertion uses the mock owned by ``run_cli``; the
    # original harness checked an outer mock that the inner patch shadowed,
    # making the assertion vacuous. This version actually verifies it.
    code, calls, mock_sub = run_cli(argv)
    assert code == 1, label
    assert calls == [], label
    assert not mock_sub.called, label


# ── [7] Plain upgrade unaffected ─────────────────────────────────────────────

def test_plain_upgrade_unaffected(run_cli, cli_config):
    _, calls, _ = run_cli(["nx", "upgrade"])
    assert calls == [("upgrade", (cli_config,), {})]
    _, calls, _ = run_cli(["nx", "flake", "upgrade"])
    assert calls == [("flakes_upgrade", (cli_config,), {})]


# ── [8] Normalization pure-function checks ───────────────────────────────────

@pytest.mark.parametrize("argv,expected", [
    (["nx", "install", "firefox"], ["nx", "install", "firefox"]),
    (["nx", "-H", "install", "firefox"], ["nx", "-H", "install", "firefox"]),
    (["nx", "-f"], ["nx", "flake"]),
    (["nx", "-f", "--home", "-r", "x"], ["nx", "flake", "remove", "-H", "x"]),
    (["nx", "-f", "-r", "-home", "x"], ["nx", "flake", "remove", "-H", "x"]),
], ids=[
    "no short flags → argv untouched",
    "long form with -H first untouched (argparse handles)",
    "-f alone with no arg → flake",
    "--home alias works in short composition",
    "-home alias works in short composition",
])
def test_normalize_short_args(argv, expected):
    from main import _normalize_short_args
    assert _normalize_short_args(argv) == expected


# ── [9] Command spelling: flake (current) and flakes (retired) ──────────────

@pytest.mark.parametrize("argv,op", [
    (["nx", "flakes", "github:user/repo"], "flakes_install"),
    (["nx", "flakes", "remove", "x"], "flakes_remove"),
    (["nx", "flakes", "upgrade"], "flakes_upgrade"),
    (["nx", "flakes", "update"], "flakes_upgrade"),
], ids=[
    "retired 'flakes <url>' still installs",
    "retired 'flakes remove x' still removes",
    "retired 'flakes upgrade' still upgrades",
    "retired 'flakes update' still upgrades",
])
def test_retired_flakes_spelling_still_dispatches(argv, op, run_cli):
    _, calls, _ = run_cli(argv)
    assert calls[0][0] == op


def test_retired_spelling_matches_current_spelling(run_cli):
    """The alias is a pure rename: same handler, same arguments."""
    _, current, _ = run_cli(["nx", "flake", "remove", "x"])
    _, retired, _ = run_cli(["nx", "flakes", "remove", "x"])
    assert current == retired


def test_normalize_legacy_command_maps_only_the_command_token():
    from main import _normalize_legacy_command
    assert _normalize_legacy_command(["nx", "flakes", "remove", "x"]) == \
        ["nx", "flake", "remove", "x"]
    assert _normalize_legacy_command(["nx", "flake", "remove", "x"]) == \
        ["nx", "flake", "remove", "x"]
    assert _normalize_legacy_command(["nx", "install", "flakes"]) == \
        ["nx", "install", "flakes"]


def test_short_flag_with_retired_spelling_is_a_conflict(run_cli):
    """`nx -f flakes` is a usage error, not a URL to install."""
    code, calls, _ = run_cli(["nx", "-f", "flakes"])
    assert code == 2
    assert calls == []


def test_help_lists_flake_and_hides_the_retired_spelling(monkeypatch):
    """--help renders argparse's choices, so the alias must not be registered."""
    import main as main_mod

    monkeypatch.setattr(sys, "argv", ["nx", "--help"])
    buf = io.StringIO()
    with contextlib.redirect_stdout(buf), pytest.raises(SystemExit):
        main_mod.main()

    out = buf.getvalue()
    assert "flake" in out
    assert "flakes" not in out
