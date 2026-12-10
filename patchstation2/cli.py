"""Command-line interface: ``patchstation2 info|list|bake|update-patches|settings``."""

from __future__ import annotations

import argparse
import sys
from collections.abc import Sequence
from pathlib import Path

from . import __version__
from .core.classify import SectionReport, Verdict
from .core.engine import (
    BakeOptions,
    GameInfo,
    Plan,
    PnachSource,
    Progress,
    analyze,
    bake,
    human_size,
    inspect,
)
from .core.errors import (
    NoPatchesFound,
    PatchDbError,
    PatchStationError,
    SelectionError,
    VersionMismatch,
)
from .core.patchdb import COLLECTION_NAME, PatchDatabase, not_found_message
from .core.pnach import PnachFile, load_pnach
from .core.settings import Settings, display_path, load_settings, save_settings, settings_path

EXIT_OK = 0
EXIT_ERROR = 1
EXIT_USAGE = 2
EXIT_REFUSED = 3

NOTICE = (
    "Not affiliated with Sony Interactive Entertainment or the PCSX2 project. "
    "For use with discs you own."
)

_TAGS = {
    Verdict.BUILT_IN: "[built in]",
    Verdict.PARTIAL: "[partly]",
    Verdict.RUNTIME_ONLY: "[runtime only]",
}


def _print(text: str = "") -> None:
    print(text, flush=True)


def _hex(data: bytes) -> str:
    return " ".join(f"{b:02X}" for b in data)


def _print_info(info: GameInfo) -> None:
    _print(f"Game file:      {info.source}")
    _print(f"Format:         {info.container} ({info.sector_format})")
    _print(f"Serial:         {info.serial or 'unknown'}")
    _print(f"ID code (CRC):  {info.crc:08X}")
    _print(f"Main program:   {info.boot_path} ({human_size(info.elf_size)})")
    if info.volume_id:
        _print(f"Volume name:    {info.volume_id}")


def _print_report(report: SectionReport, verbose: bool) -> None:
    tag = _TAGS[report.verdict]
    by = f"  (by {report.section.author})" if report.section.author else ""
    _print(f"  {tag:<15}{report.name}{by}")
    indent = " " * 17
    for line in report.section.description:
        _print(f"{indent}{line}")
    if report.verdict is Verdict.PARTIAL:
        built, total = len(report.built_in_results), len(report.results)
        _print(f"{indent}{built} of {total} lines can be built in.")
    for reason in report.reasons:
        _print(f"{indent}- {reason}")
    for note in report.notes:
        _print(f"{indent}Note: {note}")
    if verbose:
        for result in report.results:
            mark = "built in" if result.built_in else "skipped "
            _print(f"{indent}  line {result.line.line_no:>4} {mark}  {result.line.raw}")


def _print_plan(plan: Plan, show_changes: bool) -> None:
    for name in dict.fromkeys(c.section for c in plan.changes):
        changes = [c for c in plan.changes if c.section == name]
        _print(f"{name}: {len(changes)} change(s)")
        if show_changes:
            for c in changes:
                same = "  (already this value)" if c.old == c.new else ""
                _print(
                    f"  address {c.vaddr:08X}  file offset {c.file_offset:#08x}  "
                    f"{_hex(c.old)} -> {_hex(c.new)}{same}"
                )
    if plan.skipped:
        _print(f"Skipped {len(plan.skipped)} line(s) that only work while the game runs:")
        for name, result in plan.skipped:
            _print(f"  {name}, line {result.line.line_no}: {result.reason}")
    if plan.crc_fix_offset is not None and plan.crc_fix_word is not None:
        _print(
            f"ID code kept at {plan.info.crc:08X} by writing {plan.crc_fix_word:08X} into unused "
            f"space at file offset {plan.crc_fix_offset:#x} of {plan.info.boot_path}."
        )
    for warning in plan.warnings:
        _print(f"Warning: {warning}")


def _warn(message: str) -> None:
    print(f"Warning: {message}", file=sys.stderr, flush=True)


def _pnach_source(args: argparse.Namespace) -> PnachSource:
    """The user's own .pnach file, or a lookup in PCSX2's patch collection."""
    if args.pnach:
        return load_pnach(args.pnach)
    db = PatchDatabase()
    # Downloading needs a yes: the saved setting, or --update-patches for this run only.
    allowed = args.update_patches or load_settings().download_patches is True
    for warning in db.ensure(
        offline=args.offline,
        refresh=args.update_patches,
        allow_download=allowed,
        progress=_progress(args),
    ):
        _warn(warning)

    def from_collection(info: GameInfo) -> PnachFile:
        found = db.lookup(info.serial, info.crc)
        if found.pnach is None:
            raise NoPatchesFound(
                not_found_message(info.serial, info.crc, found), cli_hint="Use --pnach FILE."
            )
        return found.pnach

    return from_collection


def _print_source(pnach: PnachFile) -> None:
    if pnach.gametitle:
        _print(f"Game:           {pnach.gametitle}")
    _print(f"Patches from:   {pnach.source_name}")
    if pnach.source_name and pnach.source_name.startswith(COLLECTION_NAME):
        _print("                Made by the PCSX2 community; each patch's author is shown with it.")


def _cmd_info(args: argparse.Namespace) -> int:
    info = inspect(args.game, chdman=args.chdman, temp_dir=args.temp_dir, progress=_progress(args))
    _print_info(info)
    db = PatchDatabase()
    if not db.available:  # info never goes online
        _print("Patches:        run 'patchstation2 list' on this game to look them up")
        return EXIT_OK
    try:
        found = db.lookup(info.serial, info.crc)
    except PatchDbError:
        return EXIT_OK
    if found.pnach is None:
        _print(f"Patches:        none in {COLLECTION_NAME} ({db.describe_age()})")
    else:
        if found.pnach.gametitle:
            _print(f"Game:           {found.pnach.gametitle}")
        count = len(found.pnach.sections)
        _print(f"Patches:        {count} in {COLLECTION_NAME} ({db.describe_age()})")
    return EXIT_OK


def _cmd_list(args: argparse.Namespace) -> int:
    result = analyze(
        args.game,
        _pnach_source(args),
        chdman=args.chdman,
        temp_dir=args.temp_dir,
        progress=_progress(args),
    )
    _print_info(result.info)
    _print_source(result.pnach)
    _print()
    if result.version_problem:
        _print(f"Warning: {result.version_problem}")
        _print()
    for report in result.reports:
        _print_report(report, args.verbose)
    for warning in result.pnach.warnings:
        _print(f"Warning: {warning}")
    return EXIT_OK


def _cmd_bake(args: argparse.Namespace) -> int:
    options = BakeOptions(
        output=Path(args.output) if args.output else None,
        replace=args.replace,
        dry_run=args.dry_run,
        allow_partial=args.allow_partial,
        ignore_version=args.ignore_version,
        chdman=args.chdman,
        temp_dir=Path(args.temp_dir) if args.temp_dir else None,
    )
    names = None if args.all else list(args.patch)
    result = bake(args.game, _pnach_source(args), names, options, progress=_progress(args))
    plan = result.plan
    _print_source(plan.pnach)
    _print_plan(plan, show_changes=args.dry_run or args.verbose)
    if plan.already_applied:
        _print("These patches are already built into this disc. Nothing was written.")
        return EXIT_OK
    if args.dry_run:
        _print("Dry run: nothing was written.")
        return EXIT_OK
    _print(f"ID code unchanged: {plan.info.crc:08X}")
    _print("Checked: every change is on the disc.")
    if result.backup:
        _print(f"Original kept as: {result.backup}")
    _print(f"Saved: {result.output}")
    return EXIT_OK


def _cmd_update_patches(args: argparse.Namespace) -> int:
    db = PatchDatabase()
    db.update(progress=_progress(args))
    _print(f"{COLLECTION_NAME}: {len(db.entries())} patch files, {db.describe_age()}.")
    _print(f"Saved in: {db.cache_dir}")
    return EXIT_OK


def _cmd_settings(args: argparse.Namespace) -> int:
    if args.download_patches is not None:
        save_settings(Settings(download_patches=args.download_patches == "on"))
    current = load_settings().download_patches
    state = "not asked yet (off)" if current is None else ("on" if current else "off")
    _print(f"Download {COLLECTION_NAME}: {state}")
    _print(f"Settings file: {display_path(settings_path())}")
    return EXIT_OK


def _say(message: str) -> None:
    print(message, file=sys.stderr, flush=True)


def _progress(args: argparse.Namespace) -> Progress | None:
    return None if args.quiet else _say


def build_parser() -> argparse.ArgumentParser:
    parser = argparse.ArgumentParser(
        prog="patchstation2",
        description=(
            "Build PCSX2 .pnach patches (widescreen, 60 fps...) into your own PS2 disc "
            "images, keeping the game's ID code (CRC) unchanged."
        ),
        epilog=NOTICE,
    )
    parser.add_argument("--version", action="version", version=f"%(prog)s {__version__}")
    sub = parser.add_subparsers(dest="command", required=True, metavar="COMMAND")

    quiet = argparse.ArgumentParser(add_help=False)
    quiet.add_argument("-q", "--quiet", action="store_true", help="don't show progress messages")

    common = argparse.ArgumentParser(add_help=False, parents=[quiet])
    common.add_argument("game", help="the game: .iso, .bin, .cue or .chd")
    common.add_argument("--chdman", metavar="PATH", help="chdman program to use for .chd files")
    common.add_argument(
        "--temp-dir", metavar="FOLDER", help="folder for unpacking .chd files (default: beside it)"
    )

    patches = argparse.ArgumentParser(add_help=False)
    patches.add_argument(
        "--pnach",
        metavar="FILE",
        help=f"use this .pnach file instead of looking the game up in {COLLECTION_NAME}",
    )
    patches.add_argument(
        "--offline", action="store_true", help="only use the saved copy of the patch collection"
    )
    patches.add_argument(
        "--update-patches",
        action="store_true",
        help="download the patch collection again first, even if the saved copy is recent",
    )

    sub.add_parser("info", parents=[common], help="show a game's serial and ID code")

    p_list = sub.add_parser(
        "list",
        parents=[common, patches],
        help="show the patches for a game and which can be built in",
    )
    p_list.add_argument("-v", "--verbose", action="store_true", help="show every patch line")

    p_bake = sub.add_parser(
        "bake", parents=[common, patches], help="build patches into a copy of the game"
    )
    which = p_bake.add_mutually_exclusive_group(required=True)
    which.add_argument(
        "--patch", action="append", metavar="NAME", help="patch to build in (repeat for more)"
    )
    which.add_argument("--all", action="store_true", help="every patch that can be fully built in")
    where = p_bake.add_mutually_exclusive_group()
    where.add_argument(
        "-o", "--output", metavar="FILE", help='where to save (default: "<game> (patched).<ext>")'
    )
    where.add_argument(
        "--replace",
        action="store_true",
        help='replace the game file, keeping the original as "<game> (original).<ext>"',
    )
    p_bake.add_argument(
        "--dry-run", action="store_true", help="show every change without writing anything"
    )
    p_bake.add_argument(
        "--allow-partial",
        action="store_true",
        help="also build in patches that only partly can be (the rest is left out)",
    )
    p_bake.add_argument(
        "--ignore-version",
        action="store_true",
        help="apply a patch made for a different ID code (experts only)",
    )
    p_bake.add_argument("-v", "--verbose", action="store_true", help="show every change")

    sub.add_parser(
        "update-patches",
        parents=[quiet],
        help=f"download the latest {COLLECTION_NAME} from GitHub now (this run only)",
    )

    p_settings = sub.add_parser("settings", help="show or change PatchStation2's settings")
    p_settings.add_argument(
        "--download-patches",
        choices=["on", "off"],
        help=f"allow or forbid downloading {COLLECTION_NAME} (off until you turn it on)",
    )
    return parser


_COMMANDS = {
    "settings": _cmd_settings,
    "info": _cmd_info,
    "list": _cmd_list,
    "bake": _cmd_bake,
    "update-patches": _cmd_update_patches,
}


def _with_hint(exc: PatchStationError) -> str:
    return f"{exc} {exc.cli_hint}" if exc.cli_hint else str(exc)


def main(argv: Sequence[str] | None = None) -> int:
    parser = build_parser()
    args = parser.parse_args(argv)
    try:
        return _COMMANDS[args.command](args)
    except (SelectionError, VersionMismatch) as exc:
        print(f"Not done: {_with_hint(exc)}", file=sys.stderr)
        return EXIT_REFUSED
    except PatchStationError as exc:
        print(f"Error: {_with_hint(exc)}", file=sys.stderr)
        return EXIT_ERROR
    except KeyboardInterrupt:
        print("Stopped. Your original game file wasn't changed.", file=sys.stderr)
        return EXIT_ERROR


if __name__ == "__main__":  # pragma: no cover
    sys.exit(main())
