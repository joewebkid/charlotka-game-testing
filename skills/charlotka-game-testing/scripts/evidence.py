#!/usr/bin/env python3
"""Create a PRIVATE, explicitly selected evidence bundle. MPL-2.0."""
import argparse
import hashlib
import json
from pathlib import Path
import shutil

ALLOWED = {'.png', '.jpg', '.jpeg', '.webp', '.ppm', '.json', '.jsonl',
           '.log', '.txt', '.xml', '.html', '.md'}


def sha(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def collect(root, output, names, build=None, app=None, note=''):
    root, output = root.resolve(strict=True), output.resolve()
    if not root.is_dir() or output.exists():
        raise ValueError('input must be a directory and output must be new')
    selected, seen = [], set()
    total = 0
    for name in names:
        relative = Path(name)
        if relative.is_absolute() or '..' in relative.parts:
            raise ValueError('files must be relative paths inside input root')
        path = (root / relative).resolve(strict=True)
        if not path.is_relative_to(root) or not path.is_file() or path.suffix.lower() not in ALLOWED:
            raise ValueError('file escaped root, is not a regular file, or has a disallowed type')
        if path in seen:
            raise ValueError('duplicate evidence file')
        seen.add(path)
        size = path.stat().st_size
        total += size
        if size > 32 * 1024 * 1024 or total > 200 * 1024 * 1024:
            raise ValueError('evidence size budget exceeded')
        selected.append((relative, path))
    if not selected:
        raise ValueError('select at least one evidence file')
    identities = {}
    for kind, path in (('build', build), ('app', app)):
        if path is not None:
            path = path.resolve(strict=True)
            if not path.is_file():
                raise ValueError('identity must be a file')
            identities[kind] = {'name': path.name, 'sha256': sha(path)}
    output.mkdir(parents=True, exist_ok=False)
    entries = []
    for relative, source in selected:
        destination = output / 'files' / relative
        destination.parent.mkdir(parents=True, exist_ok=True)
        # Hash the copy too: a file still being written cannot silently be sealed.
        before = sha(source)
        shutil.copyfile(source, destination)
        after = sha(destination)
        if before != after or sha(source) != after:
            raise ValueError('evidence changed during copy; incomplete bundle must not be published')
        entry = {'path': destination.relative_to(output).as_posix(),
                 'sha256': after, 'bytes': destination.stat().st_size}
        if source.suffix.lower() in {'.png', '.jpg', '.jpeg', '.webp', '.ppm'}:
            from PIL import Image
            with Image.open(destination) as frame:
                frame.load()
                entry['image'] = {'width': frame.width, 'height': frame.height}
        entries.append(entry)
    manifest = {'schemaVersion': 1, 'privacy': 'PRIVATE_UNREVIEWED',
                'acceptance': 'manual review required; no compatibility verdict',
                'note': note, 'identities': identities, 'files': entries,
                'screenshots': [entry['path'] for entry in entries if 'image' in entry]}
    with (output / 'evidence.json').open('x', encoding='utf-8') as stream:
        json.dump(manifest, stream, ensure_ascii=False, indent=2)
    return manifest


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--root', type=Path, required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--file', action='append', required=True)
    p.add_argument('--build', type=Path)
    p.add_argument('--app', type=Path)
    p.add_argument('--note', default='')
    args = p.parse_args()
    try:
        collect(args.root, args.out, args.file, args.build, args.app, args.note)
    except (OSError, ValueError) as error:
        p.error(str(error))
    print('Saved PRIVATE evidence.json; no files uploaded.')


if __name__ == '__main__':
    main()
