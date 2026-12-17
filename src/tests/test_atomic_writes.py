"""Atomic writes — a write must leave the original or the new content, never a mix.

``Path.write_text`` opens with mode ``"w"``, which truncates the file before
writing. A crash, a full disk or a ``SIGKILL`` in that window leaves a
truncated Nix file, and for ``flake.nix`` or ``configuration.nix`` that means a
system that cannot rebuild at all. The rollback does not cover this: it runs
only if control returns.

These tests assert the observable property, not the mechanism, so they fail if
the helper is ever reverted to ``write_text``.
"""
import stat
from unittest.mock import patch

import pytest

from core.writer import write_config


def test_write_failure_leaves_the_original_content(tmp_path):
    target = tmp_path / "flake.nix"
    target.write_text("ORIGINAL")

    with patch("core.writer.os.replace", side_effect=OSError("boom")):
        with pytest.raises(OSError):
            write_config(target, "NEW CONTENT THAT IS LONGER THAN THE OLD ONE")

    assert target.read_text() == "ORIGINAL"


def test_no_temp_file_is_left_behind(tmp_path):
    target = tmp_path / "flake.nix"
    target.write_text("ORIGINAL")

    with patch("core.writer.os.replace", side_effect=OSError("boom")):
        with pytest.raises(OSError):
            write_config(target, "NEW")

    assert list(tmp_path.iterdir()) == [target]


def test_permissions_are_preserved(tmp_path):
    """These are root-owned system files; 0600 from mkstemp would lock users out."""
    target = tmp_path / "configuration.nix"
    target.write_text("ORIGINAL")
    target.chmod(0o640)

    write_config(target, "NEW")

    assert stat.S_IMODE(target.stat().st_mode) == 0o640


def test_write_config_creates_a_file_that_did_not_exist(tmp_path):
    target = tmp_path / "new.nix"

    write_config(target, "CONTENT")

    assert target.read_text() == "CONTENT"
