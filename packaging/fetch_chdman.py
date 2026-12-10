"""Download chdman (from MAME's official release) for bundling into the Windows build.

Run:  python packaging/fetch_chdman.py OUT_DIR [--7z PATH]

It downloads the pinned MAME release asset, checks its SHA-256 against the SHA256SUMS file
published next to it (and refuses on a mismatch), then extracts only chdman.exe and the
license text(s) into OUT_DIR, plus a SOURCE.txt pointing at the exact source code.
To move to a newer MAME, change the constants below.
"""

from __future__ import annotations

import argparse
import hashlib
import shutil
import subprocess
import sys
import tempfile
import urllib.request
from pathlib import Path, PurePosixPath

MAME_VERSION = "0.289"
MAME_TAG = "mame0289"
ASSET = "mame0289b_x64.exe"  # a 7-Zip self-extracting archive
SUMS_ASSET = "SHA256SUMS"
BASE_URL = f"https://github.com/mamedev/mame/releases/download/{MAME_TAG}"
SOURCE_URL = f"https://github.com/mamedev/mame/tree/{MAME_TAG}"
USER_AGENT = "PatchStation2-release-build"
LICENSE_PREFIXES = ("copying", "license", "licence", "gpl")


def download(url: str, dest: Path) -> None:
    request = urllib.request.Request(url, headers={"User-Agent": USER_AGENT})
    with urllib.request.urlopen(request, timeout=120) as response, dest.open("wb") as out:
        shutil.copyfileobj(response, out, 1024 * 1024)


def sha256_of(path: Path) -> str:
    digest = hashlib.sha256()
    with path.open("rb") as f:
        for block in iter(lambda: f.read(1024 * 1024), b""):
            digest.update(block)
    return digest.hexdigest()


def expected_hash(sums_text: str, name: str) -> str | None:
    """Find ``name`` in a SHA256SUMS file ("<hash> *<name>" or "<hash>  <name>" lines)."""
    for line in sums_text.splitlines():
        parts = line.strip().split(None, 1)
        if len(parts) == 2 and parts[1].lstrip("*").strip() == name:
            return parts[0].lower()
    return None


def parse_listing(listing: str) -> list[str]:
    """File paths from ``7z l -slt`` output (folders and the archive's own entry left out)."""
    files: list[str] = []
    in_entries = False
    entry: dict[str, str] = {}

    def finish() -> None:
        path = entry.get("Path")
        is_dir = entry.get("Folder", "-") == "+" or entry.get("Attributes", "").startswith("D")
        if path and not is_dir:
            files.append(path.replace("\\", "/"))

    for raw in listing.splitlines():
        line = raw.strip()
        if line == "----------":
            in_entries = True
            continue
        if not in_entries:
            continue
        if not line:
            finish()
            entry = {}
            continue
        key, sep, value = line.partition(" = ")
        if sep:
            entry[key] = value
    finish()
    return files


def pick_wanted(paths: list[str]) -> tuple[str, list[str]]:
    """The chdman.exe path and the license file paths among the archive's files."""
    chdman = [p for p in paths if PurePosixPath(p).name.lower() == "chdman.exe"]
    if not chdman:
        raise SystemExit("chdman.exe was not found in the MAME archive.")
    # Only top-level files: MAME's own license (COPYING), not the many LICENSE files that
    # belong to artwork, shaders and plugins in subfolders and don't cover chdman.
    licenses = [
        p
        for p in paths
        if len(PurePosixPath(p.replace("\\", "/")).parts) == 1
        and PurePosixPath(p).name.lower().startswith(LICENSE_PREFIXES)
        and PurePosixPath(p).suffix.lower() in ("", ".txt", ".md")
    ]
    if not licenses:
        raise SystemExit("No license file was found in the MAME archive; refusing to continue.")
    return chdman[0], licenses


def run(cmd: list[str]) -> str:
    try:
        done = subprocess.run(cmd, capture_output=True, text=True, check=False)
    except FileNotFoundError:
        raise SystemExit(f"Could not run {cmd[0]!r}. Install 7-Zip or pass --7z PATH.") from None
    if done.returncode != 0:
        raise SystemExit(
            f"{' '.join(cmd)} failed ({done.returncode}):\n{done.stdout}\n{done.stderr}"
        )
    return done.stdout


def main(argv: list[str] | None = None) -> int:
    parser = argparse.ArgumentParser(description="Fetch chdman and its license from MAME.")
    parser.add_argument("out_dir", type=Path, help="folder to write chdman.exe and licenses to")
    parser.add_argument("--7z", dest="sevenzip", default="7z", help="the 7z program (default: 7z)")
    args = parser.parse_args(argv)

    out_dir: Path = args.out_dir
    with tempfile.TemporaryDirectory(prefix="patchstation2-mame-") as tmp_name:
        tmp = Path(tmp_name)
        archive = tmp / ASSET
        print(f"Downloading {BASE_URL}/{ASSET} ...", flush=True)
        download(f"{BASE_URL}/{ASSET}", archive)
        sums = tmp / SUMS_ASSET
        download(f"{BASE_URL}/{SUMS_ASSET}", sums)

        want = expected_hash(sums.read_text(encoding="utf-8", errors="replace"), ASSET)
        if want is None:
            raise SystemExit(f"{ASSET} is not listed in {SUMS_ASSET}; refusing to continue.")
        got = sha256_of(archive)
        if got != want:
            raise SystemExit(
                f"CHECKSUM MISMATCH for {ASSET}\n  expected {want}\n  got      {got}\n"
                "Refusing to use it."
            )
        print(f"Checksum OK: {got}", flush=True)

        listing = run([args.sevenzip, "l", "-slt", str(archive)])
        paths = parse_listing(listing)
        chdman, licenses = pick_wanted(paths)
        print(f"Extracting {chdman} and {', '.join(licenses)}", flush=True)
        extracted = tmp / "x"
        run([args.sevenzip, "x", "-y", f"-o{extracted}", str(archive), chdman, *licenses])

        out_dir.mkdir(parents=True, exist_ok=True)
        shutil.copy2(extracted / chdman, out_dir / "chdman.exe")
        used: set[str] = {"chdman.exe"}
        for lic in licenses:
            name = PurePosixPath(lic).name
            if name.lower() in used:
                name = lic.replace("/", "_")
            used.add(name.lower())
            shutil.copy2(extracted / lic, out_dir / name)

    (out_dir / "SOURCE.txt").write_text(
        f"chdman.exe comes from MAME {MAME_VERSION} (release {MAME_TAG}), "
        "licensed GPL-2.0-or-later.\n"
        f"Exact source code: {SOURCE_URL}\n"
        f"Downloaded from: {BASE_URL}/{ASSET}\n",
        encoding="utf-8",
    )
    print(f"Wrote chdman.exe, licenses and SOURCE.txt to {out_dir}")
    return 0


if __name__ == "__main__":
    sys.exit(main())
