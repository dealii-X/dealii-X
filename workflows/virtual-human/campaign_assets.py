#!/usr/bin/env python3
"""Install the immutable Virtual Human inputs from verified ZIP archives."""

import argparse
from getpass import getpass
import hashlib
import json
import os
from pathlib import Path
import subprocess
import sys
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


def decrypt_circulation(source, spec, work):
    if not sys.stdin.isatty():
        raise ValueError("Run from a terminal to enter the circulation archive password")
    try:
        import pyzipper
    except ImportError as error:
        raise ValueError("Install pyzipper to open the protected circulation ZIP") from error

    password = getpass("Circulation archive password: ").encode()
    inner = work / spec["filename"]
    try:
        with pyzipper.AESZipFile(source) as archive:
            if archive.namelist() != [inner.name]:
                raise ValueError("Unexpected contents in the protected circulation ZIP")
            archive.setpassword(password)
            inner.write_bytes(archive.read(inner.name))
    except RuntimeError as error:
        raise ValueError("Could not decrypt the circulation ZIP. Check the password and retry.") from error
    return inner


def install(section, directory, source=None):
    spec = MANIFEST[section]
    files = spec["files"]
    if installed(directory, files):
        print(f"{section}: verified {directory}")
        return
    protected = spec.get("protected")
    with tempfile.TemporaryDirectory() as directory_path:
        work = Path(directory_path)
        if source is None:
            download = protected or spec
            source = work / download["filename"]
            subprocess.run(
                ["curl", "--fail", "--location", "--silent", "--show-error", "--retry", "3",
                 "--max-time", "120", "--output", source, RELEASE + download["filename"]],
                check=True,
            )
        digest = sha256(source)
        if protected and digest == protected["sha256"]:
            source = decrypt_circulation(source, spec, work)
            digest = sha256(source)
        if digest != spec["sha256"]:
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
    parser.add_argument("--circulation-archive", type=Path, help="Use a local copy of the protected or decrypted circulation ZIP")
    parser.add_argument("--check", action="store_true", help="Verify all inputs required for the full network")
    options = parser.parse_args()
    state = HERE.parents[1] / ".dealiix-tutorial/virtual-human"
    campaign = Path(os.environ.get("VH_CAMPAIGN_DIR", state / "campaign"))
    driver = Path(os.environ.get("VH_IRCAD11_CONTEXT", state / "ircad11-source"))
    try:
        if options.check:
            for section, directory in (("driver", driver), ("pulmonary", campaign), ("circulation", campaign)):
                if not installed(directory, MANIFEST[section]["files"]):
                    raise ValueError(f"Missing or changed {section} inputs in {directory}")
                print(f"{section}: verified {directory}")
        else:
            install("driver", driver)
            install("pulmonary", campaign)
            install("circulation", campaign, options.circulation_archive)
    except (OSError, ValueError, subprocess.CalledProcessError, zipfile.BadZipFile) as error:
        parser.exit(1, f"{error}\n")


if __name__ == "__main__":
    main()
