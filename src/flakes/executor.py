# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 9-pixels

import subprocess
from dataclasses import dataclass
from pathlib import Path
from flakes.models import InstallationPlan
from core.config import rebuild_root
from core.target import Target, SYSTEM_BLOCK, HOME_BLOCK
from ui.display import show_error, show_rebuild_start, show_unsupported_format
from core.writer import (
    read_config, backup_files, restore_files, write_config,
    add_flake, add_flake_overlay, add_package, build_package_reference,
    detect_format, resolve_package_block,
)

# Actions with no execution path. The CLI filters these out before planning;
# the guard keeps a hand-built plan from silently doing nothing.
_UNEXECUTABLE = {"unsupported", "configure_home"}


@dataclass(frozen=True)
class ExecutionResult:
    """What the transaction did, in terms the caller can report honestly.

    ``succeeded`` is the rebuild result. ``unrestored`` lists the files a
    rollback could not return to their original content because no backup
    existed for them: after a failed rebuild they still hold this run's edits,
    so the caller must not describe the rollback as clean.

    ``reason`` is set only when the transaction never started — no plan to run,
    a missing flake, a missing target file. Without it those refusals reached
    the caller as a bare ``False``, which the UI could not tell apart from a
    failed rebuild and therefore reported as one.
    """

    succeeded: bool
    unrestored: tuple[Path, ...] = ()
    reason: str | None = None


def execute(plans: list[InstallationPlan], config: dict,
            target: Target | None = None) -> ExecutionResult:
    """Execute one or more installation plans as a single transaction.

    This is the top-level entry point for the execution phase. Its job is to
    coordinate backup → modify → rebuild → rollback (if needed). It does not
    perform the modifications itself — that's delegated to writer functions.

    Every plan is applied to the same in-memory content, so a flake input is
    declared once and each selected output adds its own reference. There is
    exactly one backup, one write, one rebuild and one rollback for the whole
    set: rebuilding per plan would run `nixos-rebuild` N times for what the
    user asked for as one operation.

    Returns an :class:`ExecutionResult`, not a bare boolean: a failed rollback
    is a distinct outcome from a failed rebuild, and collapsing both into
    ``False`` is what let the UI claim a clean rollback for a file it left
    modified.

    The transactional contract:
    1. Back up every file that will be touched
    2. Apply every plan
    3. Attempt the rebuild
    4. If anything fails, restore ALL backed-up files

    This means that a failure at any point after backup leaves the system in
    its pre-transaction state — a partial install is never written.

    `target` (from -H/--home/-home via the CLI) selects WHERE package
    references are written. It overrides the legacy home_manager_enabled
    inference. None preserves the legacy behavior exactly.
    """
    plans = [plan for plan in plans if plan.action not in _UNEXECUTABLE]
    if not plans:
        return ExecutionResult(False, reason="no plan survived filtering")

    flake_enabled = config["setup"]["flake_enabled"]
    home_manager_enabled = config["setup"].get("home_manager_enabled", False)
    unstable_var = config["setup"].get("unstable_variable", "unstable")

    # Target file selection:
    #   explicit target (from CLI)  → its file, always
    #   no target (legacy/default)  → home_manager_enabled inference, unchanged
    if target is Target.HOME:
        target_file = Path(config["setup"]["home_manager_path"])
        target_block = HOME_BLOCK
    elif target is Target.SYSTEM:
        target_file = Path(config["setup"]["configuration_path"])
        target_block = SYSTEM_BLOCK
    else:
        if home_manager_enabled:
            target_file = Path(config["setup"]["home_manager_path"])
            target_block = HOME_BLOCK
        else:
            target_file = Path(config["setup"]["configuration_path"])
            target_block = SYSTEM_BLOCK

    # The rebuild root is the flake directory, never the edited file's
    # directory: package lists may live in a subdirectory of the flake root.
    flake_root = rebuild_root(config)

    if flake_enabled:
        flake_file = Path(config["setup"]["flake_path"])
        flake_lock_file = flake_file.parent / "flake.lock"

        if not flake_file.exists() or not target_file.exists():
            missing = flake_file if not flake_file.exists() else target_file
            return ExecutionResult(False, reason=f"file not found: {missing}")

        files = [flake_file, target_file]
        if flake_lock_file.exists():
            files.append(flake_lock_file)
        backup_files(files)

        flake_content = read_config(flake_file)
        target_content = read_config(target_file)
    else:
        flake_file = None
        flake_lock_file = None

        if not target_file.exists():
            return ExecutionResult(False, reason=f"file not found: {target_file}")

        files = [target_file]
        backup_files(files)

        flake_content = None
        target_content = read_config(target_file)

    # Every plan mutates the same in-memory content. Strings are immutable, so
    # each branch rebinds the variables the next plan reads.
    for plan in plans:
        if plan.action == "install":
            # Flake workflow is decided by flake_enabled alone.
            # home_manager_enabled only describes target availability — it must
            # never turn a package operation into a Flake operation.
            if flake_enabled:
                # Flake-based install: add input + reference
                flake_content, written_target, add_status = add_flake(
                    flake_content=flake_content or "",
                    flake_name=plan.flake_name,
                    flake_url=plan.source.url,
                    pkg_attr=plan.output.name,
                    pkg_type="package",
                    home_content=target_content,
                    block=target_block,
                )
                # add_flake types home_content as Optional, but it returns it
                # unchanged whenever one was supplied — and one always is here.
                if written_target is not None:
                    target_content = written_target
                if add_status != "success":
                    # Unsupported/failed format in the target file: nothing was
                    # written — restore backups and stop before any rebuild.
                    unrestored = restore_files(files)
                    show_unsupported_format(add_status, target_block)
                    return ExecutionResult(False, tuple(unrestored))
            else:
                # Non-flake install: add the package directly to the target file.
                # The block must come from the same decision as the file itself —
                # resolving it here (rather than letting add_package default to the
                # system block) is what makes a home.nix target writable.
                block = resolve_package_block(target_content, target_block)
                fmt = detect_format(target_content, block)
                pkg_ref = build_package_reference(plan.output.name, "stable", fmt, unstable_var)
                result = add_package(target_content, pkg_ref, block)
                if result.status not in ("success", "no_change"):
                    if result.error:
                        show_error("failed to modify the configuration", result.error)
                    else:
                        # An unsupported/missing block must be explained, not
                        # swallowed — the flake path reports it the same way.
                        show_unsupported_format(result.status, block)
                    unrestored = restore_files(files)
                    return ExecutionResult(False, tuple(unrestored))
                target_content = result.content
                flake_content = None

        elif plan.action == "configure":
            if flake_enabled:
                target_config = config.get("setup", {}).get("nixos_configuration")
                flake_content, _, _ = add_flake(
                    flake_content=flake_content or "",
                    flake_name=plan.flake_name,
                    flake_url=plan.source.url,
                    pkg_attr=plan.output.name,
                    pkg_type="nixosModule",
                    module_name=plan.output.name,
                    target_config=target_config,
                )

        elif plan.action == "overlay":
            if flake_enabled:
                flake_content, _, _ = add_flake(
                    flake_content=flake_content or "",
                    flake_name=plan.flake_name,
                    flake_url=plan.source.url,
                    pkg_attr=plan.output.name,
                    pkg_type="overlay",
                    overlay_name=plan.output.name
                )
            target_content = add_flake_overlay(
                target_content,
                plan.flake_name,
                plan.output.name
            )

    try:
        if flake_file and flake_content is not None:
            write_config(flake_file, flake_content)
        write_config(target_file, target_content)
    except Exception as exc:
        unrestored = restore_files(files)
        show_error("failed to write configuration files", repr(exc))
        # The rebuild was never reached, so this is a refusal: without a reason
        # the caller reports it as a failed rebuild and contradicts the error
        # above in the same run.
        return ExecutionResult(False, tuple(unrestored),
                               reason=f"write failed: {exc}")

    # Printed here, after every refusal has already returned, so the line never
    # describes a rebuild that does not run. execute() is the only place that
    # knows whether it will: the caller cannot tell from a failed return alone.
    show_rebuild_start()
    result = subprocess.run(
        ["nixos-rebuild", "switch", "--flake", str(flake_root)]
    )

    if result.returncode != 0:
        return ExecutionResult(False, tuple(restore_files(files)))

    return ExecutionResult(True)
