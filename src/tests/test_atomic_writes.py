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


def test_a_symlinked_target_is_written_through_not_replaced(tmp_path):
    """NixOS configurations are routinely symlinks into a dotfiles checkout.

    write_text followed the link; replacing the link with a regular file
    detaches the configuration from its source repo, and rollback cannot undo
    it because copy2 writes content, not link structure.
    """
    real = tmp_path / "dotfiles" / "configuration.nix"
    real.parent.mkdir()
    real.write_text("ORIGINAL")
    link = tmp_path / "configuration.nix"
    link.symlink_to(real)

    write_config(link, "NEW EDIT")

    assert link.is_symlink(), "the symlink must survive the write"
    assert real.read_text() == "NEW EDIT", "the edit must land in the real file"
    assert link.read_text() == "NEW EDIT"


def test_a_dangling_symlink_creates_its_target(tmp_path):
    """write_text followed a dangling link and created the file it named."""
    real = tmp_path / "dotfiles" / "configuration.nix"
    real.parent.mkdir()
    link = tmp_path / "configuration.nix"
    link.symlink_to(real)

    write_config(link, "CREATED THROUGH THE LINK")

    assert link.is_symlink()
    assert real.read_text() == "CREATED THROUGH THE LINK"


def test_ownership_is_preserved(tmp_path):
    """mkstemp creates as the writing process; a root write must not re-own the file."""
    target = tmp_path / "configuration.nix"
    target.write_text("ORIGINAL")
    before = target.stat()

    write_config(target, "NEW")

    after = target.stat()
    assert (after.st_uid, after.st_gid) == (before.st_uid, before.st_gid)
