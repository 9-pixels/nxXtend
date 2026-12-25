# SPDX-License-Identifier: GPL-3.0-or-later
# Copyright (C) 2026 9-pixels

import curses
import subprocess
import sys
from core import config
from models.package import Package
from rich.console import Console

PAGE_SIZE = 17

console = Console()


def show_running(what: str):
    """Announce a command nx is about to run, by name and nothing more.

    Printed before the process starts: several of these commands take seconds
    to fetch or evaluate, and silence for that long reads as a hang. Flushed
    because stdout is a pipe under sudo and would otherwise hold the line
    until the child writes something of its own.
    """
    print(f"  running {what}...", flush=True)
    print()


def show_output(text: str):
    """Print what a command produced, indented, without dropping any line."""
    body = (text or "").strip()
    if not body:
        return
    rendered = [f"  {line}" if line.strip() else "" for line in body.splitlines()]
    print("\n".join(rendered), flush=True)
    print()


_PROGRESS_WIDTH = 60


def show_progress(done: int, total: int, label: str = ""):
    """Update one line in place while a batch of commands runs.

    The fallback discovery path runs one command per output type; without a
    counter the screen is silent for as long as the whole sweep takes.

    A carriage return only means anything to a terminal. Written to a file or
    a pipe it is an ordinary character, so every update would land on one
    unreadable line; there each step gets a line of its own instead.
    """
    line = f"  {done}/{total} {label}".rstrip()
    if sys.stdout.isatty():
        print(f"\r{line:<{_PROGRESS_WIDTH}}", end="", flush=True)
    else:
        print(line, flush=True)


def show_progress_end():
    """Erase the counter so the next output starts on a clean line."""
    if not sys.stdout.isatty():
        return
    print("\r" + " " * _PROGRESS_WIDTH + "\r", end="", flush=True)


def show_error(title: str, detail: str | None = None):
    """Show an error to the user immediately and completely.

    ``title`` is a one-line summary of what failed. ``detail`` is the raw
    output behind it — command stderr, an exception, a traceback — printed
    verbatim so no part of the error is lost.
    """
    print(f"\n  ✗ {title}\n")
    if detail:
        detail = detail.rstrip("\n")
        if detail:
            for line in detail.splitlines():
                print(f"    {line}")
            print()


def show_command_error(command, result, extra: str | None = None):
    """Show a failed subprocess command together with its full output.

    ``command`` is the argv that was run; ``result`` is the CompletedProcess
    returned by :func:`subprocess.run`. Falls back to ``extra`` when the
    process produced no output at all.
    """
    cmd = " ".join(str(part) for part in command)
    title = f"command failed (exit {result.returncode}): {cmd}"
    detail = (result.stderr or "").strip() or (result.stdout or "").strip()
    show_error(title, detail or extra)


def timeout_detail(exc: subprocess.TimeoutExpired, timeout: int) -> str:
    """Message for a timed-out command, including any partial output.

    ``subprocess.run`` attaches whatever the pipes already held to the
    exception, so a command that printed a diagnostic and then hung can still
    have that diagnostic shown. The value may be bytes or str depending on
    how the call was made.
    """
    message = f"timed out after {timeout}s"
    for value in (exc.stdout, exc.stderr):
        if value is None:
            continue
        if isinstance(value, bytes):
            value = value.decode(errors="replace")
        value = value.strip()
        if value:
            return f"{message}\n\n{value}"
    return message


def show_config_repaired(keys: list[str]):
    """Warn that stored setup values were invalid and reset to their defaults.

    ``core.config`` repairs silently by design, so this is the only place the
    user learns that a value they had set is no longer in effect.
    """
    console.print("\n  ! invalid values in the nx config were reset to defaults:\n")
    for key in keys:
        console.print(f"    {key}")
    # The path goes on its own line: rich wraps long lines mid-word, which
    # would split the path and make it unreadable.
    console.print("\n    edit this file, or run 'nx setup':")
    # markup=False: a path containing '[' would otherwise be parsed as markup
    # and raise instead of printing.
    console.print(f"    {config.CONFIG_FILE}\n", markup=False)


def show_searching(source: str):
    """Show a 'searching...' message with carriage return for in-place update."""
    print(f"  searching in {source}...", end="\r", flush=True)

def show_done(source: str):
    """Show a 'done' checkmark after a search completes."""
    print(f"  searching in {source}...     ✓")

def show_source_select() -> int:
    """Display the source selection menu and return the choice (0, 1, or 2).

    The source is chosen before any search, so a single choice applies to
    every package in the command and the menu cannot show hit counts.
    """
    print()
    print("  [1] Stable")
    print("  [2] Unstable")
    print("  [0] Cancel")
    print()

    while True:
        choice = input("  Choose source: ").strip()
        if choice in ("0", "1", "2"):
            return int(choice)
        print("  invalid — 0, 1, or 2 only")


def show_missing_packages(missing: list[str]):
    """Name every requested package the selected source could not resolve.

    The whole operation is abandoned: installing a partial set would leave
    the configuration in a state the user did not ask for.
    """
    lines = ["\n  The following packages were not found in the selected source:"]
    for name in missing:
        lines.append(f"    - {name}")
    lines.append("\n  No changes were made.\n")
    print("\n".join(lines))

def show_summary(packages: list) -> bool:
    """Display a summary of selected packages/outputs and ask for confirmation."""
    print()
    print("  summary:")
    print()
    for pkg in packages:
        name = pkg.name
        version = getattr(pkg, 'version', None) or '—'
        source = getattr(pkg, 'source', None) or getattr(pkg, 'type', 'flake')
        print(f"    + {name}  {version}  {source}")
    print()

    while True:
        choice = input("  confirm? (y/n): ").strip().lower()
        if choice in ('y', ''):
            return True
        elif choice == 'n':
            return False
            
def show_rebuild_start():
    """Display 'running nixos-rebuild' message."""
    print("\n  running nixos-rebuild switch...\n")

def show_rebuild_done(success: bool, unrestored: list[str] | None = None):
    """Display rebuild result — success, rolled back, or rolled back partially.

    The third case exists because a file with no backup cannot be restored: it
    still holds the edit that the failed rebuild was never able to consume.
    Saying "changes reverted" there would leave the user with a modified file
    they believe is clean.
    """
    if success:
        print("\n  ✓ done.\n")
    elif unrestored:
        print("\n  ✗ nixos-rebuild failed.\n")
        print("    these files had no backup and are still modified:")
        for path in unrestored:
            print(f"      {path}")
        print("\n    revert them by hand before rebuilding again.\n")
    else:
        print("\n  ✗ nixos-rebuild failed — changes reverted.\n")


def show_unsupported_format(status: str, block: str | None = None):
    """Display a clear message for unsupported package-list formats."""
    where = f"`{block}`" if block else "the package list"
    reason = {
        "unsupported_empty": (
            f"The package list {where} is empty. nx cannot add packages to an "
            "empty list in Beta. Add at least one package entry in a supported "
            "format, then run the command again."
        ),
        "unsupported_missing": (
            f"No package list {where} was found. nx does not create package "
            "lists automatically in Beta. Create it in a supported format, "
            "then run the command again."
        ),
        "unsupported_external": (
            f"The package list {where} is defined in an external file. nx "
            "cannot modify external package lists. Manage the packages in "
            "that file directly."
        ),
        "unsupported_unknown": (
            f"The package list {where} uses an unsupported format. Supported "
            "formats: `with pkgs; [ ... ]` and explicit `pkgs.<name>` entries. "
            "Adjust the list, then run the command again."
        ),
        "no_change": "No changes were made to the configuration.",
        "error": "The configuration could not be modified.",
    }.get(status, status)
    print(f"\n  ✗ {reason}\n")


def show_install_conflict(conflicts, unstable_var: str = "unstable"):
    """Display a clear, grouped message when pre-validation finds conflicts.

    ``conflicts`` is the list of PackageIdentity objects already present in
    the configuration.
    """
    lines = ["\n  Cannot install the following packages:"]

    for ident in conflicts:
        src_label = "stable" if ident.source == "stable" else "unstable"
        lines.append(f"\n    {ident.name}")
        lines.append(f"      source: {src_label}")
        lines.append(f"      existing reference: {ident.reference}")

    lines.append("\n  No changes were made.\n")
    print("\n".join(lines))


def show_remove_ambiguous(matches, pkg_name: str, unstable_var: str = "unstable"):
    r"""Display ambiguity when a bare name matches both stable and unstable.

    ``matches`` is a list of PackageIdentity: [stable_id, unstable_id].
    Defaults to stable (removal), and tells the user how to target unstable.
    """
    stable_ref = matches[0].reference if matches[0].source == "stable" else pkg_name
    unstable_ref = matches[1].reference if matches[1].source == "unstable" else f"{unstable_var}.{pkg_name}"
    print()
    print(f"  Multiple packages match '{pkg_name}':")
    print(f"  1. {stable_ref}")
    print(f"  2. {unstable_ref}")
    print()
    print(f"  Default removal target: {stable_ref}")
    print(f"  To remove {unstable_ref} instead, specify the full reference:")
    print(f"  nx remove {unstable_ref}")
    print()


def show_results_flake(packages: list[Package]) -> list[Package]:
    """Open the interactive curses browser for flakes with an 'all' option."""
    return curses.wrapper(_show_results_flake_curses, packages)

def _show_results_flake_curses(stdscr, packages: list[Package]) -> list[Package]:
    curses.use_default_colors()
    curses.curs_set(0)
    stdscr.keypad(True)

    page = 0
    selected = []
    total_pages = (len(packages) + PAGE_SIZE - 1) // PAGE_SIZE
    input_buf = ""

    COL_NUM = 5
    COL_NAME = 32
    COL_TYPE = 16
    TABLE_WIDTH = COL_NUM + COL_NAME + COL_TYPE

    while True:
        stdscr.erase()
        height, width = stdscr.getmaxyx()

        stdscr.addstr(0, 2, f"{'#':<{COL_NUM}}{'Name':<{COL_NAME}}{'Type':<{COL_TYPE}}")
        stdscr.addstr(1, 2, "─" * TABLE_WIDTH)

        start = page * PAGE_SIZE
        end = min(start + PAGE_SIZE, len(packages))

        for i, pkg in enumerate(packages[start:end]):
            num = start + i + 1
            row = i + 2
            if row >= height - 4:
                break
            name = (pkg.name[:28] + "..") if len(pkg.name) > 30 else pkg.name
            line = f"{num:<{COL_NUM}}{name:<{COL_NAME}}{pkg.type:<{COL_TYPE}}"
            if 2 + len(line) < width:
                stdscr.addstr(row, 2, line)

        nav_row = end - start + 3
        stdscr.addstr(nav_row, 2, f"── page {page+1}/{total_pages} ── (n) next  (p) prev")

        selected_row = nav_row + 1
        selected_names = ", ".join(p.name for p in selected) if selected else "none"
        stdscr.addstr(selected_row, 2, f"selected: {selected_names}")

        input_row = selected_row + 2
        stdscr.addstr(input_row, 2, f"select (all / q / 1,2,3): {input_buf}")

        curses.curs_set(1)
        stdscr.move(input_row, 2 + len(f"select (all / q / 1,2,3): {input_buf}"))
        stdscr.refresh()

        key = stdscr.getch()

        if key == ord('n'):
            if page < total_pages - 1:
                page += 1
            input_buf = ""
        elif key == ord('p'):
            if page > 0:
                page -= 1
            input_buf = ""
        elif key == 10 or key == 13:
            if input_buf == "all":
                return packages
            elif input_buf:
                try:
                    nums = [int(x.strip()) for x in input_buf.split(',')]
                    for num in nums:
                        if 1 <= num <= len(packages):
                            pkg = packages[num - 1]
                            if pkg not in selected:
                                selected.append(pkg)
                except ValueError:
                    pass
                input_buf = ""
            else:
                if not selected and packages:
                    selected = [packages[0]]
                break
        elif key == ord('q'):
            selected = []
            break
        elif key == curses.KEY_BACKSPACE or key == 127:
            input_buf = input_buf[:-1]
        elif 32 <= key <= 126:
            input_buf += chr(key)

    return selected
