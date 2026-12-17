"""Backup and restore isolation tests.

Every call passes an explicit ``backup_dir`` from the shared fixture, which
lives under ``tmp_path``. The writer's production default
(``/etc/nixos/.nx-backup``) is a root-owned system directory that does not
exist on a CI runner — even ``mkdir(exist_ok=True)`` there would fail.
"""
from unittest.mock import patch

from core.writer import _backup_path, backup_files, restore_files


def test_backup_creates_backup_dir(tmp_path, backup_dir):
    """backup_files() copies an existing file into the isolated dir."""
    test_file = tmp_path / "test.nix"
    test_file.write_text("content")

    with patch("core.writer.shutil.copy2") as mock_copy:
        backup_files([test_file], backup_dir=backup_dir)

    mock_copy.assert_called_once()
    assert mock_copy.call_args[0][0] == test_file
    assert mock_copy.call_args[0][1] == _backup_path(test_file, backup_dir)


def test_backup_with_missing_file(tmp_path, backup_dir):
    """backup_files() ignores a source that does not exist."""
    missing_file = tmp_path / "nonexistent.nix"

    with patch("core.writer.shutil.copy2") as mock_copy:
        backup_files([missing_file], backup_dir=backup_dir)

    mock_copy.assert_not_called()


def test_restore_from_backup(tmp_path, backup_dir):
    """restore_files() copies the saved content back from the isolated dir."""
    test_file = tmp_path / "test.nix"
    original = "original content"
    _backup_path(test_file, backup_dir).write_text(original)
    test_file.write_text("modified content")

    restore_files([test_file], backup_dir=backup_dir)

    assert test_file.read_text() == original


def test_restore_with_missing_backup(tmp_path, backup_dir):
    """restore_files() ignores a file that has no backup."""
    test_file = tmp_path / "test.nix"
    test_file.write_text("content")

    with patch("core.writer.shutil.copy2") as mock_copy:
        restore_files([test_file], backup_dir=backup_dir)

    mock_copy.assert_not_called()


def test_same_basename_files_get_separate_backups(tmp_path, backup_dir):
    """Two files named configuration.nix must not share one backup slot.

    A flat directory keyed on the basename let the second backup overwrite the
    first, so rolling back the system file wrote the home file's content into it.
    """
    system_dir = tmp_path / "system"
    home_dir = tmp_path / "home"
    system_dir.mkdir()
    home_dir.mkdir()
    system_file = system_dir / "configuration.nix"
    home_file = home_dir / "configuration.nix"
    system_file.write_text("SYSTEM")
    home_file.write_text("HOME")

    backup_files([system_file, home_file], backup_dir=backup_dir)

    assert _backup_path(system_file, backup_dir) != _backup_path(home_file, backup_dir)

    system_file.write_text("damaged")
    home_file.write_text("damaged")
    restore_files([system_file, home_file], backup_dir=backup_dir)

    assert system_file.read_text() == "SYSTEM"
    assert home_file.read_text() == "HOME"


def test_restore_files_names_the_files_it_could_not_restore(tmp_path, backup_dir):
    """A missing backup must be reported, not passed over as a clean rollback.

    flake.lock may legitimately have no backup, but any other file left
    unrestored still holds the edit that could not be built.
    """
    backed_up = tmp_path / "configuration.nix"
    backed_up.write_text("ORIGINAL")
    never_backed_up = tmp_path / "flake.nix"
    never_backed_up.write_text("EDITED")

    backup_files([backed_up], backup_dir=backup_dir)

    unrestored = restore_files([backed_up, never_backed_up], backup_dir=backup_dir)

    assert unrestored == [never_backed_up]
    assert backed_up.read_text() == "ORIGINAL"
    assert never_backed_up.read_text() == "EDITED"
