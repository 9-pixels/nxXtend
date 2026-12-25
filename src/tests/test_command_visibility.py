# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 9-pixels

"""Tests for the command trail nx prints while it works.

Three behaviours are covered, each of which was a real defect:
  - a command is announced before it runs, not after it finishes
  - a command's stdout is captured while its stderr stays on the terminal
  - the output summary and the eval counter describe what actually happened
"""

import io
import json
import subprocess
from unittest.mock import MagicMock, patch

from flakes import discovery
from flakes.discovery import _summarize_outputs
from flakes.models import FlakeOutput, FlakeSource
from flakes.resolver import get_metadata
from ui import display


def _completed(returncode=0, stdout="", stderr=""):
    result = MagicMock()
    result.returncode = returncode
    result.stdout = stdout
    result.stderr = stderr
    return result


# ── the announcement ──────────────────────────────────────────────────────────


def test_show_running_prints_the_command_name_only(capsys):
    display.show_running("nix flake metadata")

    out = capsys.readouterr().out
    assert "running nix flake metadata..." in out
    # The full argv never reaches this line: the name is the whole announcement.
    assert "--json" not in out
    assert "github:" not in out


def test_metadata_is_announced_before_the_command_runs():
    """The line exists to explain a wait, so it has to precede the wait."""
    seen = {}

    def capture(*args, **kwargs):
        seen["stdout_at_call_time"] = captured.getvalue()
        return _completed(0, json.dumps({"locked": {"rev": "abc123"}}))

    captured = io.StringIO()
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.resolver.subprocess.run", side_effect=capture),          patch("ui.display.sys.stdout", captured):
        get_metadata(source)

    assert "running nix flake metadata..." in seen["stdout_at_call_time"]


# ── stderr stays on the terminal ──────────────────────────────────────────────


def test_metadata_captures_stdout_and_leaves_stderr_alone():
    """nix writes its progress to stderr; capturing it hides every download."""
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.resolver.subprocess.run") as mock_run:
        mock_run.return_value = _completed(0, json.dumps({"locked": {"rev": "abc"}}))
        get_metadata(source)

    kwargs = mock_run.call_args.kwargs
    assert kwargs["stdout"] == subprocess.PIPE
    assert "stderr" not in kwargs, "stderr must stay attached to the terminal"
    assert "capture_output" not in kwargs, "capture_output would swallow stderr"


def test_flake_show_captures_stdout_and_leaves_stderr_alone():
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.discovery.subprocess.run") as mock_run, \
         patch("flakes.discovery.get_current_system", return_value="x86_64-linux"):
        mock_run.return_value = _completed(0, json.dumps({}))
        discovery.discover(source)

    kwargs = mock_run.call_args.kwargs
    assert kwargs["stdout"] == subprocess.PIPE
    assert "stderr" not in kwargs
    assert "capture_output" not in kwargs


def test_flake_show_announces_itself():
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.discovery.subprocess.run") as mock_run, \
         patch("flakes.discovery.get_current_system", return_value="x86_64-linux"):
        mock_run.return_value = _completed(0, json.dumps({}))
        out = io.StringIO()
        with patch("ui.display.sys.stdout", out):
            discovery.discover(source)

    assert "running nix flake show..." in out.getvalue()


def test_metadata_prints_the_revision_it_resolved(capsys):
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.resolver.subprocess.run") as mock_run:
        mock_run.return_value = _completed(
            0, json.dumps({"locked": {"rev": "0cf070f2544b"}}))
        get_metadata(source)

    assert "revision 0cf070f2544b" in capsys.readouterr().out


def test_metadata_prints_nothing_extra_without_a_revision(capsys):
    """A flake with no lock file resolves no revision; there is nothing to say."""
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.resolver.subprocess.run") as mock_run:
        mock_run.return_value = _completed(0, json.dumps({"locked": None}))
        get_metadata(source)

    out = capsys.readouterr().out
    assert "revision" not in out


# ── show_output ───────────────────────────────────────────────────────────────


def test_show_output_indents_and_keeps_every_line(capsys):
    display.show_output("first\n\nthird")

    assert capsys.readouterr().out == "  first\n\n  third\n\n"


def test_show_output_prints_nothing_for_empty_text(capsys):
    display.show_output("")
    display.show_output(None)

    assert capsys.readouterr().out == ""


# ── the summary line ──────────────────────────────────────────────────────────


def _output(kind, name="x"):
    return FlakeOutput(name=name, type=kind, system=None, attribute=f"{kind}.{name}")


def test_summary_counts_each_type():
    outputs = [_output("packages", "a"), _output("packages", "b"),
               _output("overlays", "c")]

    assert _summarize_outputs(outputs, "x86_64-linux") == (
        "3 outputs for x86_64-linux — 2 packages, 1 overlays")


def test_summary_order_follows_the_output_type_order_not_input_order():
    """The same flake has to read the same however the types were listed."""
    outputs = [_output("overlays", "a"), _output("packages", "b")]

    summary = _summarize_outputs(outputs, "aarch64-linux")

    assert summary.index("packages") < summary.index("overlays")


def test_summary_depends_only_on_its_outputs():
    one = _summarize_outputs([_output("packages", "a")], "s")
    again = _summarize_outputs([_output("packages", "z")], "s")

    assert one == again


# ── the eval counter ──────────────────────────────────────────────────────────


def _probe_ok(names):
    return discovery._ProbeResult(names=names)


def _probe_timeout():
    return discovery._ProbeResult(error="timed out", timed_out=True)


def test_counter_reports_the_probes_that_actually_ran(capsys):
    """A timeout breaks the sweep; the counter must not claim the full seven."""
    calls = {"n": 0}

    def probe(url, attr_path):
        calls["n"] += 1
        return _probe_timeout() if calls["n"] == 3 else _probe_ok([])

    with patch("flakes.discovery._probe_output_type", side_effect=probe), \
         patch("flakes.discovery._report_probe_failures"):
        discovery._discover_current_system(FlakeSource(url="github:test/repo"),
                                           "x86_64-linux")

    out = capsys.readouterr().out
    assert "1/7" in out and "2/7" in out and "3/7" in out
    assert "4/7" not in out, "probes after the timeout never ran"
    assert calls["n"] == 3


def test_counter_is_erased_when_the_sweep_ends(capsys):
    with patch("flakes.discovery._probe_output_type", return_value=_probe_ok([])), \
         patch("flakes.discovery._report_probe_failures"):
        discovery._discover_current_system(FlakeSource(url="github:test/repo"),
                                           "x86_64-linux")

    # On a non-terminal each step is a line of its own: no stray carriage
    # returns that would collapse the run into one unreadable line.
    assert "\r" not in capsys.readouterr().out


def test_counter_on_a_terminal_redraws_one_line():
    class Tty(io.StringIO):
        def isatty(self):
            return True

    out = Tty()
    with patch("ui.display.sys.stdout", out):
        display.show_progress(1, 7, "packages")
        display.show_progress(2, 7, "legacyPackages")
        display.show_progress_end()

    written = out.getvalue()
    assert written.count("\r") >= 2
    assert written.count("\n") == 0, "a terminal update never starts a new line"


# ── one summary per discovery call ────────────────────────────────────────────


def test_fallback_path_prints_the_summary_once():
    """Both paths used to print it, which doubled the line for fallback runs."""
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.discovery.subprocess.run") as mock_run, \
         patch("flakes.discovery.get_current_system", return_value="x86_64-linux"), \
         patch("flakes.discovery._discover_current_system",
               return_value=[_output("packages", "a")]):
        mock_run.return_value = _completed(1, "")
        out = io.StringIO()
        with patch("ui.display.sys.stdout", out):
            discovery.discover(source)

    assert out.getvalue().count("1 outputs for x86_64-linux") == 1


def test_progress_end_writes_nothing_when_output_is_not_a_terminal():
    """Redirected runs get one line per step, so there is no line to erase."""
    out = io.StringIO()
    with patch("ui.display.sys.stdout", out):
        display.show_progress_end()

    assert out.getvalue() == ""


def test_summary_names_a_type_it_does_not_order():
    """The total must equal the parts: an unlisted type cannot vanish."""
    outputs = [_output("packages", "a"), _output("mystery", "b"),
               _output("mystery", "c")]

    summary = _summarize_outputs(outputs, "x86_64-linux")

    assert summary.startswith("3 outputs")
    assert "2 mystery" in summary, summary
    assert "1 packages" in summary


def test_current_system_is_announced(capsys):
    """nix eval for the system was the one command still run silently."""
    with patch("flakes.discovery.subprocess.run") as mock_run:
        mock_run.return_value = _completed(0, "x86_64-linux")
        discovery.get_current_system()

    assert "running nix eval..." in capsys.readouterr().out


def test_discover_does_not_refetch_a_system_it_was_given():
    """A caller that already resolved the system must not pay for nix eval twice."""
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.discovery.subprocess.run") as mock_run, \
         patch("flakes.discovery.get_current_system") as refetch:
        mock_run.return_value = _completed(0, json.dumps({}))
        discovery.discover(source, "x86_64-linux")

    assert not refetch.called, "the system was supplied; recomputing it runs nix eval again"


def test_discover_still_resolves_the_system_when_none_is_given():
    """The fallback keeps every other call site working unchanged."""
    source = FlakeSource(url="github:test/repo")

    with patch("flakes.discovery.subprocess.run") as mock_run, \
         patch("flakes.discovery.get_current_system",
               return_value="aarch64-linux") as refetch:
        mock_run.return_value = _completed(0, json.dumps({}))
        discovery.discover(source)

    assert refetch.called
