"""The bake pipeline: inspect -> plan -> preview -> apply -> verify.

The original game file is never modified. A patched copy is built in a hidden
folder next to the output, checked, and only then moved into place. With
``replace``, the original is first renamed to "<name> (original)<ext>".
"""

from __future__ import annotations

import os
import re
import shutil
import tempfile
from collections.abc import Callable, Iterator, Sequence
from contextlib import ExitStack, contextmanager
from dataclasses import dataclass, field
from pathlib import Path

from .cancel import CancelToken, check
from .chd import Chdman, chd_logical_size, find_chdman, is_chd
from .classify import LineResult, SectionReport, Verdict, classify_section
from .crc import elf_crc, find_compensation_offset
from .disc import read_boot_info
from .elf import Elf
from .errors import (
    InsufficientSpace,
    NotPS2Image,
    OutputError,
    SelectionError,
    UnsupportedImage,
    VerifyFailed,
    VersionMismatch,
)
from .iso9660 import Iso9660, IsoEntry
from .pnach import PnachFile, PnachSection
from .sectors import SectorImage, raw_sector_ok

Progress = Callable[[str], None]
# Either a patch file, or a function that finds patches once the game is identified
# (used to look up PCSX2's patch collection without unpacking a CHD twice).
PnachSource = PnachFile | Callable[["GameInfo"], PnachFile]

_SPACE_MARGIN = 64 * 1024 * 1024
_CUE_FILE = re.compile(r'^(?P<pre>\s*FILE\s+)(?:"(?P<q>[^"]*)"|(?P<u>\S+))(?P<post>\s+.*)?$', re.I)


def _quiet(_message: str) -> None:
    pass


@dataclass(frozen=True)
class GameInfo:
    source: Path
    container: str  # "ISO", "BIN", "BIN/CUE", "CHD (DVD)" or "CHD (CD)"
    sector_format: str
    volume_id: str
    boot_path: str
    serial: str | None
    crc: int  # the "ID code"
    elf_size: int


@dataclass(frozen=True)
class Change:
    section: str
    line_no: int
    vaddr: int
    file_offset: int
    old: bytes
    new: bytes


@dataclass
class Analysis:
    info: GameInfo
    pnach: PnachFile
    reports: list[SectionReport]
    version_problem: str | None


@dataclass
class Plan:
    info: GameInfo
    pnach: PnachFile
    reports: list[SectionReport]
    changes: list[Change]
    skipped: list[tuple[str, LineResult]]
    warnings: list[str]
    crc_fix_offset: int | None
    crc_fix_word: int | None
    boot_entry: IsoEntry
    original_elf: bytes = field(repr=False)
    patched_elf: bytes = field(repr=False)

    @property
    def already_applied(self) -> bool:
        return self.patched_elf == self.original_elf


@dataclass
class BakeOptions:
    output: Path | None = None
    replace: bool = False
    dry_run: bool = False
    allow_partial: bool = False
    ignore_version: bool = False
    chdman: Sequence[str] | str | None = None
    temp_dir: Path | None = None


@dataclass
class BakeResult:
    plan: Plan
    output: Path | None  # None when nothing was written
    backup: Path | None
    written: bool


# --- Inputs -----------------------------------------------------------------


def _input_kind(path: Path) -> str:
    if not path.exists():
        raise NotPS2Image(f"The file {path.name} doesn't exist.")
    if path.is_dir():
        raise NotPS2Image(f"{path.name} is a folder, not a disc image.")
    if is_chd(path):
        return "chd"
    if path.suffix.lower() == ".cue":
        return "cue"
    return "image"


def _cue_bin(cue: Path) -> tuple[str, Path]:
    try:
        text = cue.read_text(encoding="utf-8-sig", errors="replace")
    except OSError as exc:
        raise NotPS2Image(f"The .cue sheet couldn't be read ({exc.strerror}).") from None
    names: list[str] = []
    for line in text.splitlines():
        match = _CUE_FILE.match(line)
        if match:
            names.append(match.group("q") if match.group("q") is not None else match.group("u"))
    if not names:
        raise NotPS2Image("This .cue sheet doesn't name a disc image file.")
    if len(names) > 1:
        raise UnsupportedImage(
            f"This .cue sheet uses {len(names)} separate track files. PatchStation2 can only "
            "change .cue/.bin images stored in a single .bin file for now."
        )
    bin_path = cue.parent / names[0]
    if not bin_path.is_file():
        raise NotPS2Image(f"The .cue sheet points to {names[0]}, which isn't in the same folder.")
    return text, bin_path


def _rewrite_cue(text: str, new_name: str) -> str:
    out: list[str] = []
    for line in text.splitlines():
        match = _CUE_FILE.match(line)
        if match:
            line = f'{match.group("pre")}"{new_name}"{match.group("post") or ""}'
        out.append(line)
    return "\n".join(out) + "\n"


@dataclass
class _Work:
    image: Path
    cue: Path | None
    cue_text: str | None
    container: str | None  # None: decided from the image layout
    chd_kind: str | None = None


def _require_space(folder: Path, needed: int) -> None:
    try:
        free = shutil.disk_usage(folder).free
    except OSError:
        return  # can't tell; the write itself will report a problem
    if free < needed + _SPACE_MARGIN:
        raise InsufficientSpace(
            f"Not enough free space in {folder}: this needs about {_size(needed + _SPACE_MARGIN)} "
            f"and {_size(free)} is free. Free up space or choose another folder."
        )


def _same_drive(a: Path, b: Path) -> bool:
    try:
        return os.stat(a).st_dev == os.stat(b).st_dev
    except OSError:
        return True


def _make_temp_dir(folder: Path) -> Path:
    if not folder.is_dir():
        raise OutputError(f"The folder {folder} doesn't exist.")
    try:
        return Path(tempfile.mkdtemp(prefix=".patchstation2-", dir=folder))
    except OSError:
        raise OutputError(
            f"PatchStation2 can't write to {folder}. If it's read-only or a cloud-synced "
            "folder, choose another folder.",
            cli_hint="Use --output to pick one.",
        ) from None


@contextmanager
def _working_image(
    source: Path,
    kind: str,
    chdman_command: Sequence[str] | str | None,
    work_root: Path,
    output_dir: Path | None,
    say: Progress,
    cancel: CancelToken | None = None,
) -> Iterator[_Work]:
    """Yield an uncompressed image to read (and, for CHD, to change in place)."""
    if kind == "image":
        yield _Work(image=source, cue=None, cue_text=None, container=None)
        return
    if kind == "cue":
        text, bin_path = _cue_bin(source)
        yield _Work(image=bin_path, cue=source, cue_text=text, container="BIN/CUE")
        return

    chdman = Chdman(find_chdman(chdman_command), cancel)
    chd_kind = chdman.kind(source)
    unpacked = chd_logical_size(source) or source.stat().st_size * 3
    needed = unpacked
    if output_dir is not None and _same_drive(work_root, output_dir):
        needed += source.stat().st_size  # the new CHD is written there too
    _require_space(work_root, needed)
    temp = _make_temp_dir(work_root)
    try:
        say("Unpacking the CHD (this can take a few minutes)...")
        image, cue = chdman.extract(source, chd_kind, temp)
        yield _Work(
            image=image,
            cue=cue,
            cue_text=None,
            container="CHD (DVD)" if chd_kind == "dvd" else "CHD (CD)",
            chd_kind=chd_kind,
        )
    finally:
        shutil.rmtree(temp, ignore_errors=True)


def _read_game(work: _Work, source: Path) -> tuple[GameInfo, bytes, IsoEntry, Elf]:
    with SectorImage(work.image) as image:
        iso = Iso9660(image)
        boot = read_boot_info(iso)
        data = iso.read_file(boot.entry)
        container = work.container or ("BIN" if image.raw else "ISO")
        info = GameInfo(
            source=source,
            container=container,
            sector_format=image.format_name,
            volume_id=iso.volume_id,
            boot_path=boot.path,
            serial=boot.serial,
            crc=elf_crc(data),
            elf_size=len(data),
        )
    return info, data, boot.entry, Elf(data)


# --- Public API ---------------------------------------------------------------


def inspect(
    source: str | Path,
    *,
    chdman: Sequence[str] | str | None = None,
    temp_dir: Path | None = None,
    progress: Progress | None = None,
) -> GameInfo:
    """Identify a game: serial, ID code (CRC) and main program."""
    with GameSession(source, chdman=chdman, temp_dir=temp_dir, progress=progress) as session:
        return session.info


def version_problem(info: GameInfo, pnach: PnachFile) -> str | None:
    """Explain why a patch file doesn't match this disc, or return None."""
    if pnach.crc is not None and pnach.crc != info.crc:
        return (
            f"This patch file is for the version of the game with ID code {pnach.crc:08X}, "
            f"but your disc's ID code is {info.crc:08X}. Patches made for another version "
            "can crash the game or damage saves."
        )
    if pnach.crc is None and pnach.serial and info.serial and pnach.serial != info.serial:
        return f"This patch file is for {pnach.serial}, but your disc is {info.serial}."
    return None


def _resolve(pnach: PnachSource, info: GameInfo) -> PnachFile:
    return pnach if isinstance(pnach, PnachFile) else pnach(info)


def analyze(
    source: str | Path,
    pnach_source: PnachSource,
    *,
    chdman: Sequence[str] | str | None = None,
    temp_dir: Path | None = None,
    progress: Progress | None = None,
) -> Analysis:
    """Classify every patch in ``pnach`` against the game."""
    with GameSession(source, chdman=chdman, temp_dir=temp_dir, progress=progress) as session:
        return session.analyze(pnach_source)


def make_plan(
    info: GameInfo,
    elf_data: bytes,
    entry: IsoEntry,
    elf: Elf,
    pnach: PnachFile,
    names: Sequence[str] | None,
    *,
    allow_partial: bool = False,
    ignore_version: bool = False,
) -> Plan:
    """Plan the named patches, or with ``names=None`` every patch that can be built in."""
    if names is None:
        allowed = {Verdict.BUILT_IN, Verdict.PARTIAL} if allow_partial else {Verdict.BUILT_IN}
        reports = [r for s in pnach.sections if (r := classify_section(s, elf)).verdict in allowed]
        if not reports:
            raise SelectionError("None of the patches for this game can be built into the disc.")
    else:
        if not names:
            raise SelectionError("Choose at least one patch to build in.")
        selected: list[PnachSection] = []
        for name in names:
            found = pnach.find(name)
            if not found:
                available = ", ".join(repr(s.name) for s in pnach.sections)
                raise SelectionError(f"There's no patch named {name!r}. Available: {available}.")
            selected += [s for s in found if s not in selected]
        reports = [classify_section(s, elf) for s in selected]

    warnings: list[str] = []
    problem = version_problem(info, pnach)
    if problem and not ignore_version:
        raise VersionMismatch(
            problem, cli_hint="Use --ignore-version only if you know the patch fits your disc."
        )
    if problem:
        warnings.append(problem)
    elif pnach.crc is None:
        warnings.append(
            "The patch file's name doesn't say which game version it's for (it normally ends "
            "in _<ID code>.pnach), so PatchStation2 can't check that it matches your disc."
        )

    for report in reports:
        reasons = " ".join(report.reasons)
        if report.verdict is Verdict.RUNTIME_ONLY:
            raise SelectionError(f"{report.name!r} can't be built into the disc. {reasons}")
        if report.verdict is Verdict.PARTIAL and not allow_partial:
            raise SelectionError(
                f"Only part of {report.name!r} can be built in "
                f"({len(report.built_in_results)} of {len(report.results)} lines). {reasons}",
                cli_hint="Use --allow-partial only if you know the patch works without the rest.",
            )

    original = bytes(elf_data)
    patched = bytearray(original)
    owner: dict[int, tuple[str, int]] = {}
    changes: list[Change] = []
    for report in reports:
        clashes: set[str] = set()
        for write in report.writes:
            for k, byte in enumerate(write.data):
                previous = owner.get(write.file_offset + k)
                if previous and previous[0] != report.name and previous[1] != byte:
                    clashes.add(previous[0])
                owner[write.file_offset + k] = (report.name, byte)
            end = write.file_offset + len(write.data)
            changes.append(
                Change(
                    section=report.name,
                    line_no=write.line_no,
                    vaddr=write.vaddr,
                    file_offset=write.file_offset,
                    old=original[write.file_offset : end],
                    new=write.data,
                )
            )
            patched[write.file_offset : end] = write.data
        for other in sorted(clashes):
            warnings.append(
                f"{report.name!r} and {other!r} change the same bytes; "
                f"{report.name!r} wins because it comes later."
            )

    fix_offset: int | None = None
    fix_word: int | None = None
    if patched != original:
        fix = elf_crc(patched) ^ info.crc
        if fix:
            fix_offset = find_compensation_offset(elf, patched)
            current = int.from_bytes(patched[fix_offset : fix_offset + 4], "little")
            fix_word = current ^ fix
            patched[fix_offset : fix_offset + 4] = fix_word.to_bytes(4, "little")
        if elf_crc(patched) != info.crc:  # pragma: no cover - arithmetic guarantee
            raise VerifyFailed("The ID code couldn't be kept unchanged, so nothing was written.")

    skipped = [(r.name, lr) for r in reports for lr in r.skipped]
    return Plan(
        info=info,
        pnach=pnach,
        reports=reports,
        changes=changes,
        skipped=skipped,
        warnings=warnings,
        crc_fix_offset=fix_offset,
        crc_fix_word=fix_word,
        boot_entry=entry,
        original_elf=original,
        patched_elf=bytes(patched),
    )


def _apply(image_path: Path, plan: Plan) -> list[int]:
    with SectorImage(image_path, writable=True) as image:
        iso = Iso9660(image)
        boot = read_boot_info(iso)
        current = iso.read_file(boot.entry)
        if boot.entry != plan.boot_entry or current != plan.original_elf:
            raise VerifyFailed(
                "The game file changed while it was being patched. Nothing was kept."
            )
        written = iso.write_file(boot.entry, plan.patched_elf, current)
        image.flush()
    return written


def _verify(image_path: Path, plan: Plan, written: list[int]) -> None:
    with SectorImage(image_path) as image:
        iso = Iso9660(image)
        data = iso.read_file(read_boot_info(iso).entry)
        sectors_ok = not image.raw or all(raw_sector_ok(image.read_raw(lba)) for lba in written)
    if data != plan.patched_elf or not sectors_ok:
        raise VerifyFailed(
            "After writing, the patched copy didn't contain exactly the planned changes, so it "
            "was deleted. Your original game file wasn't changed."
        )
    if elf_crc(data) != plan.info.crc:
        raise VerifyFailed("The patched copy's ID code changed, so it was deleted.")


def default_output(source: Path) -> Path:
    return source.with_name(f"{source.stem} (patched){source.suffix}")


def backup_path(source: Path) -> Path:
    return source.with_name(f"{source.stem} (original){source.suffix}")


def _commit(pairs: list[tuple[Path, Path]], replace: Path | None, backup: Path | None) -> None:
    if replace is not None and backup is not None:
        staged, _final = pairs[0]
        os.replace(replace, backup)
        try:
            os.replace(staged, replace)
        except OSError:
            os.replace(backup, replace)
            raise
        return
    done: list[Path] = []
    try:
        for staged, final in pairs:
            if final.exists():
                raise OutputError(f"{final.name} appeared while patching; it was left alone.")
            os.replace(staged, final)
            done.append(final)
    except BaseException:
        for path in done:
            path.unlink(missing_ok=True)
        raise


def bake(
    source: str | Path,
    pnach_source: PnachSource,
    names: Sequence[str] | None,
    options: BakeOptions | None = None,
    progress: Progress | None = None,
) -> BakeResult:
    """Build the chosen patches into a copy of the game (or preview them).

    ``names=None`` picks every patch that can be fully built in (with
    ``allow_partial``, also those that partly can).
    """
    opts = options or BakeOptions()
    path = Path(source)
    final, _finals, _backup = _targets(path, _input_kind(path), opts)  # fail before unpacking
    with GameSession(
        path,
        chdman=opts.chdman,
        temp_dir=opts.temp_dir,
        output_dir=final.parent,
        progress=progress,
    ) as session:
        return session.bake(pnach_source, names, opts)


def _targets(path: Path, kind: str, opts: BakeOptions) -> tuple[Path, list[Path], Path | None]:
    """Work out (and check) where a bake writes: (output, all output files, backup)."""
    if opts.replace and opts.output:
        raise OutputError("Choose either a new output file or replacing the original, not both.")
    if opts.replace and kind == "cue":
        raise OutputError(
            "Replacing a .cue/.bin pair isn't supported yet. Write a patched copy instead."
        )
    final = path if opts.replace else Path(opts.output) if opts.output else default_output(path)
    backup = backup_path(path) if opts.replace else None
    finals = [final]
    if kind == "cue":
        if final.suffix.lower() != ".cue":
            raise OutputError("The output for a .cue/.bin game must be a .cue file.")
        finals.append(final.with_suffix(".bin"))
    if not opts.dry_run:
        if not opts.replace and final.resolve() == path.resolve():
            raise OutputError(
                "That would overwrite the original.", cli_hint="Use --replace to do that."
            )
        for target in ([backup] if backup else finals):
            if target.exists():
                raise OutputError(
                    f"{target.name} already exists. Delete or rename it first.",
                    cli_hint="Or choose another name with --output.",
                )
    return final, finals, backup


class GameSession:
    """An opened game, ready to list patches and bake.

    A CHD is unpacked once, when the session opens, and kept until ``close()``,
    so listing patches and then baking doesn't unpack it twice. Baking a CHD
    changes that unpacked copy, so afterwards the session can't bake again:
    open a new one.
    """

    def __init__(
        self,
        source: str | Path,
        *,
        chdman: Sequence[str] | str | None = None,
        temp_dir: Path | None = None,
        output_dir: Path | None = None,
        progress: Progress | None = None,
        cancel: CancelToken | None = None,
    ) -> None:
        self.source = Path(source)
        self._cancel = cancel
        self.kind = _input_kind(self.source)
        self._chdman = chdman
        self._say = progress or _quiet
        self._used_up = False
        work_root = Path(temp_dir) if temp_dir else output_dir or self.source.parent
        self._stack = ExitStack()
        try:
            self._work = self._stack.enter_context(
                _working_image(
                    self.source, self.kind, chdman, work_root, output_dir, self._say, cancel
                )
            )
            self._say("Reading the game...")
            self.info, self._data, self._entry, self._elf = _read_game(self._work, self.source)
        except BaseException:
            self._stack.close()
            raise

    def close(self) -> None:
        """Delete any unpacked copy. Safe to call more than once."""
        self._stack.close()

    def __enter__(self) -> GameSession:
        return self

    def __exit__(self, *_exc: object) -> None:
        self.close()

    def set_progress(self, progress: Progress | None) -> None:
        self._say = progress or _quiet

    def set_cancel(self, cancel: CancelToken | None) -> None:
        """Use ``cancel`` to stop the next bake (a fresh token per job)."""
        self._cancel = cancel

    def analyze(self, pnach_source: PnachSource) -> Analysis:
        pnach = _resolve(pnach_source, self.info)
        reports = [classify_section(s, self._elf) for s in pnach.sections]
        return Analysis(self.info, pnach, reports, version_problem(self.info, pnach))

    def plan(
        self,
        pnach_source: PnachSource,
        names: Sequence[str] | None,
        *,
        allow_partial: bool = False,
        ignore_version: bool = False,
    ) -> Plan:
        return make_plan(
            self.info,
            self._data,
            self._entry,
            self._elf,
            _resolve(pnach_source, self.info),
            names,
            allow_partial=allow_partial,
            ignore_version=ignore_version,
        )

    def bake(
        self,
        pnach_source: PnachSource,
        names: Sequence[str] | None,
        options: BakeOptions | None = None,
    ) -> BakeResult:
        if self._used_up:
            raise RuntimeError("this session already baked a CHD; open the game again")
        opts = options or BakeOptions()
        say, path, work = self._say, self.source, self._work
        final, finals, backup = _targets(path, self.kind, opts)
        plan = self.plan(
            pnach_source,
            names,
            allow_partial=opts.allow_partial,
            ignore_version=opts.ignore_version,
        )
        if opts.dry_run or plan.already_applied:
            return BakeResult(plan, None, None, False)

        cancel = self._cancel
        check(cancel)
        out_dir = final.parent
        staging = _make_temp_dir(out_dir)
        try:
            pairs: list[tuple[Path, Path]]
            if self.kind == "chd":
                self._used_up = True  # the unpacked copy is about to change
                say("Changing the disc...")
                _verify(work.image, plan, _apply(work.image, plan))
                check(cancel)
                staged = staging / "patched.chd"
                _require_space(out_dir, path.stat().st_size)
                say("Compressing the patched disc into a new CHD (this can take a while)...")
                chdman = Chdman(find_chdman(opts.chdman or self._chdman), cancel)
                assert work.chd_kind is not None
                chdman.create(work.chd_kind, work.cue or work.image, staged)
                say("Checking the new CHD...")
                chdman.verify(staged)
                pairs = [(staged, final)]
            else:
                _require_space(out_dir, work.image.stat().st_size)
                staged = staging / "patched.img"
                _copy(work.image, staged, say, cancel)
                check(cancel)
                say("Changing the copy...")
                _verify(staged, plan, _apply(staged, plan))
                pairs = [(staged, finals[-1])]
                if self.kind == "cue":
                    assert work.cue_text is not None
                    staged_cue = staging / "patched.cue"
                    staged_cue.write_text(
                        _rewrite_cue(work.cue_text, finals[-1].name), encoding="utf-8"
                    )
                    pairs.append((staged_cue, final))
            check(cancel)  # last chance to stop: saving below is never interrupted
            say("Saving...")
            _commit(pairs, path if opts.replace else None, backup)
        finally:
            shutil.rmtree(staging, ignore_errors=True)
        return BakeResult(plan, final, backup, True)


_COPY_CHUNK = 8 * 1024 * 1024


def _copy(src: Path, dst: Path, say: Progress, cancel: CancelToken | None) -> None:
    """Copy a game image in chunks, reporting progress and stopping when asked."""
    total = src.stat().st_size
    done = 0
    last = -1
    with open(src, "rb") as fin, open(dst, "wb") as fout:
        while chunk := fin.read(_COPY_CHUNK):
            check(cancel)
            fout.write(chunk)
            done += len(chunk)
            percent = done * 100 // total if total else 100
            if percent // 5 != last // 5:  # report every 5%
                say(f"Copying the game... {percent}%")
                last = percent
    if done == 0:
        say("Copying the game... 100%")


def _size(n: int) -> str:
    value = float(n)
    for unit in ("bytes", "KB", "MB", "GB"):
        if value < 1024 or unit == "GB":
            return f"{value:.0f} {unit}" if unit == "bytes" else f"{value:.1f} {unit}"
        value /= 1024
    return f"{value:.1f} GB"  # pragma: no cover


human_size = _size
