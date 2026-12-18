#!/usr/bin/env python3
"""Verify the installed skill snapshot, without executing emulator/device code. MPL-2.0."""
import hashlib
import json
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]


def verify(root):
    root = root.resolve()
    manifest = json.loads((root / 'references/package-manifest.json').read_text(encoding='utf-8'))
    expected = manifest['files']
    actual = {p.relative_to(root).as_posix() for p in root.rglob('*')
              if p.is_file() and '__pycache__' not in p.parts and p.suffix != '.pyc'
              and p != root / 'references/package-manifest.json'}
    if actual != set(expected):
        raise ValueError('package file set differs from seal')
    for relative, digest in expected.items():
        source = (root / relative).resolve(strict=True)
        if not source.is_relative_to(root):
            raise ValueError('package path escapes skill')
        with source.open('rb') as stream:
            if hashlib.file_digest(stream, 'sha256').hexdigest() != digest:
                raise ValueError('package hash mismatch: ' + relative)
    return len(expected)


if __name__ == '__main__':
    print('Verified', verify(ROOT), 'skill files; no emulator or phone operation.')
