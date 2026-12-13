"""Download and verify archives from the Virtual Human assets release."""

import argparse
import hashlib
from pathlib import Path
import subprocess
from urllib.parse import quote


RELEASE = 'https://github.com/dealii-X/dealii-X/releases/download/assets/'


def digest(path):
    value = hashlib.sha256()
    with path.open('rb') as stream:
        for block in iter(lambda: stream.read(1024 * 1024), b''):
            value.update(block)
    return value.hexdigest()


def verify_archive(path, size, sha256):
    if path.stat().st_size != size or digest(path) != sha256:
        raise ValueError(f'The archive disagrees with the pinned asset catalog: {path.name}')


def download_archive(path, filename, size, sha256):
    subprocess.run(
        ['curl', '--fail', '--location', '--silent', '--show-error', '--retry', '3',
         '--connect-timeout', '20', '--speed-time', '60', '--speed-limit', '1',
         '--output', str(path), RELEASE + quote(filename, safe='')],
        check=True,
    )
    verify_archive(path, size, sha256)


if __name__ == '__main__':
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument('destination', type=Path)
    parser.add_argument('filename')
    parser.add_argument('bytes', type=int)
    parser.add_argument('sha256')
    args = parser.parse_args()
    download_archive(args.destination, args.filename, args.bytes, args.sha256)
