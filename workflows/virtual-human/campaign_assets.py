#!/usr/bin/env python3
"""Install the immutable Virtual Human inputs from verified ZIP archives."""

import argparse
import hashlib
import json
import os
from pathlib import Path
import subprocess
import tempfile
import zipfile


HERE = Path(__file__).resolve().parent
RELEASE = "https://github.com/dealii-X/dealii-X/releases/download/assets/"
MANIFEST = json.loads((HERE / "assets.json").read_text())


def sha256(path):
    digest = hashlib.sha256()
    with path.open("rb") as stream:
        for chunk in iter(lambda: stream.read(1024 * 1024), b""):
            digest.update(chunk)
    return digest.hexdigest()


def installed(directory, files):
    return all(
        (directory / name).is_file() and sha256(directory / name) == digest
        for name, digest in files.items()
    )


def install(section, directory, source=None):
    spec = MANIFEST[section]
    files = spec["files"]
    if installed(directory, files):
        print(f"{section}: verified {directory}")
        return
    if source is None and "sha256" not in spec:
        raise ValueError(f"{section}: supply the project input ZIP with --restricted")
    with tempfile.TemporaryDirectory() as work:
        if source is None:
            source = Path(work) / spec["filename"]
            subprocess.run(
                ["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
                 "--max-time", "120", "--output", source, RELEASE + spec["filename"]],
                check=True,
            )
        if "sha256" in spec and sha256(source) != spec["sha256"]:
            raise ValueError(f"Archive checksum mismatch: {source}")

        with zipfile.ZipFile(source) as archive:
            members = archive.namelist()
            if len(members) != len(files) or set(members) != files.keys():
                raise ValueError(f"Unexpected archive members: {source}")
            payloads = {name: archive.read(name) for name in files}
        for name, payload in payloads.items():
            if hashlib.sha256(payload).hexdigest() != files[name]:
                raise ValueError(f"Input checksum mismatch: {name}")
            target = directory / name
            if target.is_symlink() or (target.exists() and sha256(target) != files[name]):
                raise ValueError(f"Existing input differs from the snapshot: {target}")

        for name, payload in payloads.items():
            target = directory / name
            if target.is_file():
                continue
            target.parent.mkdir(parents=True, exist_ok=True)
            with tempfile.NamedTemporaryFile(dir=target.parent, delete=False) as pending:
                pending.write(payload)
            try:
                os.link(pending.name, target)
            finally:
                Path(pending.name).unlink()
        print(f"{section}: installed {directory}")


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--restricted", type=Path, help="ZIP supplied through the project input channel")
    parser.add_argument("--check", action="store_true", help="Verify all inputs required for the full network")
    options = parser.parse_args()
    state = HERE.parents[1] / ".dealiix-tutorial/virtual-human"
    campaign = Path(os.environ.get("VH_CAMPAIGN_DIR", state / "campaign"))
    driver = Path(os.environ.get("VH_IRCAD11_CONTEXT", state / "ircad11-source"))
    try:
        if options.check:
            for section, directory in (("driver", driver), ("pulmonary", campaign), ("restricted", campaign)):
                if not installed(directory, MANIFEST[section]["files"]):
                    raise ValueError(f"Missing or changed {section} inputs in {directory}")
                print(f"{section}: verified {directory}")
        else:
            install("driver", driver)
            install("pulmonary", campaign)
            if options.restricted:
                install("restricted", campaign, options.restricted)
    except (OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
