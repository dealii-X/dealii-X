#!/usr/bin/env python3
"""Install or verify the pinned demo datasets from the deal.II-X assets release."""

import argparse
import hashlib
import json
from pathlib import Path, PurePosixPath
import shutil
import tarfile
import tempfile
import urllib.request


CATALOG = Path(__file__).with_name('demo-assets.json')
RELEASE = 'https://github.com/dealii-X/dealii-X/releases/download/assets/'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def verify_extracted(destination, catalog):
    index = destination / 'asset-files.json'
    if not index.is_file() or digest(index) != catalog['manifest_sha256']:
        raise ValueError(f'{destination}: expected the asset manifest from {catalog["filename"]}')
    manifest = json.loads(index.read_text())['sha256']
    if len(manifest) != catalog['file_count']:
        raise ValueError(f'{index}: unexpected number of demo assets')
    for name, expected in manifest.items():
        path = destination / name
        if not path.is_file() or digest(path) != expected:
            raise ValueError(f'{path}: missing or changed file in {catalog["filename"]}')
    return set(manifest)


def install(destination, archive=None):
    catalog = json.loads(CATALOG.read_text())
    destination = destination.resolve()
    marker = destination / '.demo-asset-receipt.json'
    if destination.exists():
        if marker.is_file():
            verify_extracted(destination, catalog)
            return
        raise FileExistsError(f'Choose an unused demo asset destination: {destination}')
    destination.parent.mkdir(parents=True, exist_ok=True)
    with tempfile.TemporaryDirectory(prefix='.demo-assets-', dir=destination.parent) as temp:
        staging = Path(temp)
        if archive is None:
            archive = staging / catalog['filename']
            with urllib.request.urlopen(RELEASE + catalog['filename'], timeout=60) as source, archive.open('wb') as stream:
                shutil.copyfileobj(source, stream)
        if archive.stat().st_size != catalog['bytes'] or digest(archive) != catalog['sha256']:
            raise ValueError(f'The demo archive disagrees with the pinned asset catalog: {archive}')
        expanded = staging / 'assets'
        expanded.mkdir()
        with tarfile.open(archive, 'r:gz') as package:
            for member in package:
                name = PurePosixPath(member.name)
                if not member.isfile() or name.is_absolute() or '..' in name.parts:
                    raise ValueError(f'Invalid asset member {member.name}')
                target = expanded / name
                target.parent.mkdir(parents=True, exist_ok=True)
                with package.extractfile(member) as source, target.open('xb') as stream:
                    shutil.copyfileobj(source, stream)
        manifest = verify_extracted(expanded, catalog)
        names = {path.relative_to(expanded).as_posix() for path in expanded.rglob('*') if path.is_file()}
        if names != {*manifest, 'asset-files.json'}:
            raise ValueError('Extracted demo files disagree with the archive manifest')
        (expanded / marker.name).write_text(json.dumps(catalog, indent=2) + '\n')
        expanded.rename(destination)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    source = parser.add_mutually_exclusive_group()
    source.add_argument('--archive', type=Path, help='Use a previously downloaded copy')
    source.add_argument('--verify-only', action='store_true', help='Verify an existing extracted dataset directory')
    args = parser.parse_args()
    if args.verify_only:
        verify_extracted(args.destination, json.loads(CATALOG.read_text()))
    else:
        install(args.destination, args.archive)


if __name__ == '__main__':
    main()
