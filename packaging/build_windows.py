"""Build the Windows release files: app folder, portable zip, installer and checksums.

Run from anywhere:  python packaging/build_windows.py [--chdman-dir DIR] [--smoke-test]

Steps, in order:
  1. PyInstaller builds dist/PatchStation2 (patchstation2.exe and patchstation2-gui.exe).
  2. --chdman-dir (made by fetch_chdman.py) is copied to dist/PatchStation2/chdman/.
  3. LICENSE, THIRD_PARTY_NOTICES.md and README.md are copied into the app folder.
  4. --smoke-test runs the frozen program on a synthetic disc (see smoke_test below).
  5. The portable zip is written, then the installer if Inno Setup (ISCC.exe) is found.
  6. SHA256SUMS.txt lists the produced files.
Everything ends up in dist/release/.
"""

from __future__ import annotations

import argparse
import hashlib
import os
import shutil
import subprocess
import sys
import tempfile
import zipfile
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
DIST = ROOT / "dist"
APP_DIR = DIST / "PatchStation2"
RELEASE_DIR = DIST / "release"
SPEC = ROOT / "packaging" / "patchstation2.spec"
ISS = ROOT / "packaging" / "installer.iss"
EXTRA_FILES = ["LICENSE", "THIRD_PARTY_NOTICES.md", "README.md"]
ISCC_DEFAULT_PATHS = [
    r"C:\Program Files (x86)\Inno Setup 6\ISCC.exe",
    r"C:\Program Files\Inno Setup 6\ISCC.exe",
]


def read_version() -> str:
    sys.path.insert(0, str(ROOT))
    from patchstation2 import __version__

    return __version__


def banner(text: str) -> None:
    print(f"\n=== {text} ===", flush=True)


def run(cmd: list[str], **kwargs: object) -> None:
    print("> " + " ".join(cmd), flush=True)
    subprocess.run(cmd, check=True, **kwargs)  # type: ignore[call-overload]


def build_app() -> None:
    banner("PyInstaller")
    run(
        [
            sys.executable, "-m", "PyInstaller", str(SPEC), "--noconfirm", "--clean",
            "--distpath", str(DIST), "--workpath", str(ROOT / "build"),
        ],
        cwd=ROOT,
    )  # fmt: skip
    for exe in ("patchstation2.exe", "patchstation2-gui.exe"):
        if not (APP_DIR / exe).is_file():
            raise SystemExit(f"PyInstaller did not produce {exe}")


def add_extras(chdman_dir: Path | None) -> None:
    banner("Adding chdman and license files")
    if chdman_dir is not None:
        if not (chdman_dir / "chdman.exe").is_file():
            raise SystemExit(f"{chdman_dir} has no chdman.exe (run fetch_chdman.py first)")
        target = APP_DIR / "chdman"
        shutil.rmtree(target, ignore_errors=True)
        shutil.copytree(chdman_dir, target)
        print(f"Copied {chdman_dir} -> {target}")
    for name in EXTRA_FILES:
        shutil.copy2(ROOT / name, APP_DIR / name)
        print(f"Copied {name}")


# ---------------------------------------------------------------- smoke test


class SmokeFailure(SystemExit):
    pass


def fail(message: str, **details: str) -> SmokeFailure:
    lines = ["", "!" * 70, f"SMOKE TEST FAILED: {message}"]
    lines += [f"--- {key} ---\n{value}" for key, value in details.items()]
    lines += ["!" * 70]
    print("\n".join(lines), file=sys.stderr, flush=True)
    return SmokeFailure(1)


def smoke_run(cmd: list[str], env: dict[str, str], expect: str | None = None) -> str:
    print("> " + " ".join(cmd), flush=True)
    done = subprocess.run(
        cmd, capture_output=True, text=True, env=env, check=False,
        encoding="utf-8", errors="replace",
    )
    out = done.stdout + done.stderr
    print(out.rstrip() or "(no output)", flush=True)
    if done.returncode != 0:
        raise fail(
            f"exit code {done.returncode} from: {' '.join(cmd)}",
            stdout=done.stdout,
            stderr=done.stderr,
        )
    if expect is not None and expect not in out:
        raise fail(f"expected {expect!r} in the output of: {' '.join(cmd)}", output=out)
    return out


def smoke_test(version: str, have_chdman: bool) -> None:
    banner("Smoke test of the frozen app")
    sys.path.insert(0, str(ROOT))
    from patchstation2.core.crc import elf_crc
    from tests import synth

    cli = str(APP_DIR / "patchstation2.exe")
    with tempfile.TemporaryDirectory(prefix="patchstation2-smoke-") as tmp_name:
        tmp = Path(tmp_name)
        env = dict(os.environ)
        env["PATCHSTATION2_CACHE"] = str(tmp / "cache")  # never touch a real cache folder
        env.pop("PYTHONPATH", None)

        smoke_run([cli, "--version"], env, expect=version)

        # The windowed program has no console: check it builds its window (offscreen) and
        # exits 0. A crash dialog would hang it, so a timeout counts as a failure too.
        gui = str(APP_DIR / "patchstation2-gui.exe")
        gui_env = {**env, "PATCHSTATION2_SELF_TEST": "1", "QT_QPA_PLATFORM": "offscreen"}
        try:
            code = subprocess.run([gui], env=gui_env, timeout=60, check=False).returncode
        except subprocess.TimeoutExpired:
            raise fail("patchstation2-gui.exe did not exit within 60 seconds") from None
        if code != 0:
            raise fail(f"patchstation2-gui.exe exited with code {code}")
        print("Frozen window starts: OK", flush=True)

        elf = synth.make_elf()
        crc = f"{elf_crc(elf):08X}"
        iso = synth.write(tmp / "Game.iso", synth.make_game_iso(elf))
        smoke_run([cli, "info", str(iso)], env, expect=synth.SERIAL)
        print("Frozen info on the synthetic ISO: OK", flush=True)

        if not have_chdman:
            print("No chdman bundled: skipping the CHD checks.", flush=True)
            return

        chdman = str(APP_DIR / "chdman" / "chdman.exe")
        chd = tmp / "Game.chd"
        smoke_run([chdman, "createdvd", "-i", str(iso), "-o", str(chd)], env)
        if not chd.is_file():
            raise fail("the bundled chdman did not create the .chd")

        smoke_run([cli, "info", str(chd)], env, expect=synth.SERIAL)
        print("Frozen info on the CHD: OK", flush=True)

        # Same text and file naming as tests/test_engine.py: a word write at 00100010.
        pnach = tmp / f"SLUS-12345_{crc}.pnach"
        pnach.write_text(
            "gametitle=Synthetic Game\n[Widescreen 16:9]\nauthor=tester\ndescription=Wider.\n"
            "patch=1,EE,00100010,word,3F400000\n",
            encoding="utf-8",
        )
        patched = tmp / "Game (patched).chd"
        smoke_run(
            [cli, "bake", str(chd), "--pnach", str(pnach), "--patch", "Widescreen 16:9"], env
        )
        if not patched.is_file():
            raise fail(f"the patched CHD was not written: {patched}", files=str(os.listdir(tmp)))
        smoke_run([chdman, "verify", "-i", str(patched)], env)
        smoke_run([cli, "info", str(patched)], env, expect=crc)
        print("Frozen bake on a CHD with the bundled chdman: OK", flush=True)


# ------------------------------------------------------------------ packaging


def make_zip(version: str) -> Path:
    banner("Portable zip")
    RELEASE_DIR.mkdir(parents=True, exist_ok=True)
    out = RELEASE_DIR / f"PatchStation2-{version}-windows-x64-portable.zip"
    out.unlink(missing_ok=True)
    with zipfile.ZipFile(out, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as zf:
        for path in sorted(APP_DIR.rglob("*")):
            if path.is_file():
                zf.write(path, Path("PatchStation2") / path.relative_to(APP_DIR))
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return out


def find_iscc(given: str | None) -> str | None:
    if given:
        return given if Path(given).is_file() else shutil.which(given)
    return shutil.which("ISCC") or next((p for p in ISCC_DEFAULT_PATHS if Path(p).is_file()), None)


def make_installer(version: str, iscc: str | None) -> Path | None:
    banner("Installer")
    if iscc is None:
        print("Inno Setup (ISCC.exe) not found: skipping the installer.")
        return None
    base = f"PatchStation2-{version}-windows-x64-setup"
    run(
        [
            iscc, f"/DAppVersion={version}", f"/DSourceDir={APP_DIR}",
            f"/DRepoDir={ROOT}", f"/DOutputDir={RELEASE_DIR}", f"/DOutputBase={base}", str(ISS),
        ]
    )  # fmt: skip
    out = RELEASE_DIR / f"{base}.exe"
    if not out.is_file():
        raise SystemExit(f"Inno Setup did not produce {out}")
    print(f"Wrote {out} ({out.stat().st_size / 1e6:.1f} MB)")
    return out


def write_checksums(files: list[Path]) -> Path:
    banner("Checksums")
    out = RELEASE_DIR / "SHA256SUMS.txt"
    lines = []
    for path in files:
        digest = hashlib.sha256(path.read_bytes()).hexdigest()
        lines.append(f"{digest} *{path.name}")
    out.write_text("\n".join(lines) + "\n", encoding="utf-8")
    print(out.read_text(encoding="utf-8"), end="")
    return out


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Build the Windows release files.")
    parser.add_argument("--chdman-dir", type=Path, help="folder made by fetch_chdman.py")
    parser.add_argument("--iscc", help="path to Inno Setup's ISCC.exe (default: look for it)")
    parser.add_argument("--smoke-test", action="store_true", help="try the frozen app first")
    args = parser.parse_args(argv)

    version = read_version()
    shutil.rmtree(APP_DIR, ignore_errors=True)
    shutil.rmtree(RELEASE_DIR, ignore_errors=True)
    build_app()
    add_extras(args.chdman_dir)
    if args.smoke_test:
        smoke_test(version, args.chdman_dir is not None)
    produced = [make_zip(version)]
    installer = make_installer(version, find_iscc(args.iscc))
    if installer:
        produced.append(installer)
    write_checksums(produced)
    size = sum(p.stat().st_size for p in APP_DIR.rglob("*") if p.is_file())
    print(f"\nDone. App folder: {size / 1e6:.1f} MB. Release files are in {RELEASE_DIR}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
