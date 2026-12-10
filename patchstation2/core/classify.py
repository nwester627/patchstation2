"""Decide which patches can be built into the disc, and explain why not.

A patch line can be built in when it writes a fixed value into the part of
the game's main program that is stored on the disc. Codes that depend on the
running game (conditions, pointers, counters, memory searches, writes to
memory the game fills in itself) only work while an emulator applies them.
"""

from __future__ import annotations

from dataclasses import dataclass, field
from enum import Enum

from .elf import Elf
from .pnach import SIMPLE_TYPES, PatchLine, PnachSection


class Verdict(Enum):
    BUILT_IN = "built-in"
    PARTIAL = "partly"
    RUNTIME_ONLY = "runtime only"


R_ZEROED = (
    "This code changes a value the game sets while running, so it can't be stored on the disc."
)
R_OUTSIDE = (
    "This code changes memory outside the game's main program (for example data the game "
    "loads later), so it only works while the game runs."
)
R_IOP = (
    "This code changes the PS2's input/output processor, which isn't part of the game's "
    "main program."
)
R_CONDITIONAL = (
    "This code only applies when a condition is met while the game runs, "
    "so it can't be stored on the disc."
)
R_DYNAMIC = (
    "This code searches memory for a pattern while the game runs, "
    "so it can't be stored on the disc."
)
R_INCDEC = "This code adds to or subtracts from a value while the game runs."
R_COPY = "This code copies memory while the game runs."
R_POINTER = "This code follows a pointer the game sets while running."
R_BOOLEAN = "This code switches individual bits of a value while the game runs."
R_UNKNOWN_CODE = "This code uses a type PatchStation2 doesn't understand yet."
R_INCOMPLETE = "This code is missing a line it needs."
R_NO_CHANGES = "This patch has no memory changes to build in."


@dataclass(frozen=True)
class Write:
    vaddr: int
    file_offset: int
    data: bytes
    line_no: int


@dataclass
class LineResult:
    line: PatchLine
    writes: list[Write]
    reason: str | None  # None: can be built in

    @property
    def built_in(self) -> bool:
        return self.reason is None


@dataclass
class SectionReport:
    section: PnachSection
    results: list[LineResult]
    notes: list[str] = field(default_factory=list)

    @property
    def name(self) -> str:
        return self.section.name

    @property
    def built_in_results(self) -> list[LineResult]:
        return [r for r in self.results if r.built_in]

    @property
    def skipped(self) -> list[LineResult]:
        return [r for r in self.results if not r.built_in]

    @property
    def writes(self) -> list[Write]:
        return [w for r in self.results if r.built_in for w in r.writes]

    @property
    def verdict(self) -> Verdict:
        built = len(self.built_in_results)
        if built and built == len(self.results):
            return Verdict.BUILT_IN
        if built:
            return Verdict.PARTIAL
        return Verdict.RUNTIME_ONLY

    @property
    def reasons(self) -> list[str]:
        out: list[str] = []
        if not self.results:
            out.append(R_NO_CHANGES)
        for r in self.skipped:
            if r.reason and r.reason not in out:
                out.append(r.reason)
        return out


def _map(elf: Elf, line: PatchLine, items: list[tuple[int, bytes]]) -> LineResult:
    """Turn (address, bytes) pairs into file writes, or explain why they can't be."""
    writes: list[Write] = []
    for vaddr, data in items:
        offset = elf.file_offset(vaddr, len(data))
        if offset is None:
            reason = R_ZEROED if elf.in_zeroed_memory(vaddr) else R_OUTSIDE
            return LineResult(line, [], reason)
        writes.append(Write(vaddr, offset, data, line.line_no))
    return LineResult(line, writes, None)


def _encode_simple(line: PatchLine) -> bytes:
    if line.type == "bytes":
        return bytes.fromhex(line.value)
    size, order = SIMPLE_TYPES[line.type]
    value = int(line.value, 16) & ((1 << (8 * size)) - 1)
    return value.to_bytes(size, order)


def _ext_value(line: PatchLine) -> int:
    return int(line.value, 16) & 0xFFFFFFFF


def _pointer_lines(second: PatchLine) -> int:
    count = second.address & 0xFFFF
    return 2 + count // 2  # line 2 holds one offset, later lines two each


def _extended(
    lines: list[PatchLine], i: int, elf: Elf, conditional: bool
) -> tuple[int, LineResult, int]:
    """Handle one extended (CodeBreaker-style) code starting at ``lines[i]``.

    Returns (number of lines the code uses, result for its first line,
    number of following lines it puts under a condition; -1 means the rest).
    """
    head = lines[i]
    op = head.address >> 28
    addr = head.address & 0x0FFFFFFF
    value = _ext_value(head)

    def follower(n: int) -> PatchLine | None:
        nxt = i + n
        if nxt < len(lines) and lines[nxt].type == "extended" and lines[nxt].error is None:
            return lines[nxt]
        return None

    if op in (0, 1, 2):  # 8/16/32-bit constant write
        if conditional:
            return 1, LineResult(head, [], R_CONDITIONAL), 0
        size = {0: 1, 1: 2, 2: 4}[op]
        data = (value & ((1 << (8 * size)) - 1)).to_bytes(size, "little")
        return 1, _map(elf, head, [(addr, data)]), 0
    if op == 4:  # serial write: n words, address step and value step on line 2
        second = follower(1)
        if second is None:
            return 1, LineResult(head, [], R_INCOMPLETE), 0
        if conditional:
            return 2, LineResult(head, [], R_CONDITIONAL), 0
        count, step = value >> 16, value & 0xFFFF
        start, inc = second.address, _ext_value(second)
        items = [
            (addr + k * step * 4, ((start + k * inc) & 0xFFFFFFFF).to_bytes(4, "little"))
            for k in range(count)
        ]
        return 2, _map(elf, head, items), 0
    if op == 3:  # increment/decrement; 32-bit forms carry the amount on line 2
        two_lines = ((head.address >> 20) & 0xF) in (4, 5)
        if two_lines and follower(1) is None:
            return 1, LineResult(head, [], R_INCOMPLETE), 0
        return (2 if two_lines else 1), LineResult(head, [], R_INCDEC), 0
    if op == 5:  # copy
        if follower(1) is None:
            return 1, LineResult(head, [], R_INCOMPLETE), 0
        return 2, LineResult(head, [], R_COPY), 0
    if op == 6:  # pointer write
        second = follower(1)
        if second is None:
            return 1, LineResult(head, [], R_INCOMPLETE), 0
        used = _pointer_lines(second)
        available = 1
        while available < used and follower(available) is not None:
            available += 1
        reason = R_POINTER if available == used else R_INCOMPLETE
        return available, LineResult(head, [], reason), 0
    if op == 7:  # bitwise OR/AND
        return 1, LineResult(head, [], R_BOOLEAN), 0
    if op == 0xC:  # 32-bit compare: governs every following line
        return 1, LineResult(head, [], R_CONDITIONAL), -1
    if op == 0xD:  # 16/8-bit compare: governs the next line
        return 1, LineResult(head, [], R_CONDITIONAL), 1
    if op == 0xE:  # compare: governs the next N lines
        return 1, LineResult(head, [], R_CONDITIONAL), (head.address >> 16) & 0xFF
    return 1, LineResult(head, [], R_UNKNOWN_CODE), 0


def classify_section(section: PnachSection, elf: Elf) -> SectionReport:
    report = SectionReport(section=section, results=[])
    lines = section.lines
    governed = 0  # following extended lines still under a runtime condition; -1 = all
    i = 0
    while i < len(lines):
        line = lines[i]
        if line.error:
            reason = f"This line couldn't be read: {line.error}."
            report.results.append(LineResult(line, [], reason))
            i += 1
            continue
        if line.kind == "dpatch":
            report.results.append(LineResult(line, [], R_DYNAMIC))
            i += 1
            continue
        if line.cpu != "EE":
            report.results.append(LineResult(line, [], R_IOP))
            i += 1
            continue
        if line.type != "extended":
            report.results.append(_map(elf, line, [(line.address, _encode_simple(line))]))
            i += 1
            continue

        used, result, new_governed = _extended(lines, i, elf, conditional=governed != 0)
        report.results.append(result)
        for k in range(1, used):  # the code's extra lines share its result
            report.results.append(LineResult(lines[i + k], [], result.reason))
        if governed > 0:
            governed = max(0, governed - used)
        if new_governed == -1 or governed == -1:
            governed = -1
        else:
            governed = max(governed, new_governed)
        i += used

    for key, value in section.settings.items():
        report.notes.append(
            f"This patch also sets {key}={value} in PCSX2. "
            "Set the matching option in your emulator yourself."
        )
    return report
