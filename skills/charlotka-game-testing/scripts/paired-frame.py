#!/usr/bin/env python3
"""Request and verify one direct-ES1 guest/host capture from your process. MPL-2.0."""
import argparse
import hashlib
import json
import os
from pathlib import Path
import re
import shutil
import time
import tempfile


def digest(path):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, 'sha256').hexdigest()


def validate(manifest, output, capture_id):
    data = json.loads(manifest.read_text(encoding='utf-8'))
    if (data.get('captureProtocol') != 'paired-es1-v1' or data.get('id') != capture_id
            or data.get('route') != 'direct-es1' or type(data.get('frameId')) is not int):
        raise ValueError('capture identity/protocol/route is invalid')
    files = [manifest]
    for kind in ('guest', 'host'):
        entry = data[kind]
        name = entry['fileName']
        if name != f'{output.stem}.{capture_id}.{kind}.ppm':
            raise ValueError('unexpected image filename')
        image = manifest.parent / name
        if not image.resolve().is_relative_to(manifest.parent.resolve()):
            raise ValueError('image escaped capture directory')
        if digest(image) != entry['sha256']:
            raise ValueError('capture image hash mismatch')
        from PIL import Image
        with Image.open(image) as frame:
            frame.load()
            if frame.size != (entry['width'], entry['height']):
                raise ValueError('capture image dimensions mismatch')
        files.append(image)
    state_name = data.get('stateFile')
    if state_name:
        if state_name != f'{output.stem}.{capture_id}.state.json':
            raise ValueError('unexpected state filename')
        state = manifest.parent / state_name
        payload = json.loads(state.read_text(encoding='utf-8'))
        if any(payload.get(k) != data.get(k) for k in ('id', 'frameId', 'route', 'captureProtocol')):
            raise ValueError('state belongs to another frame')
        files.append(state)
    return data, files


def capture(request, output, capture_id, destination, timeout):
    if not re.fullmatch(r'[A-Za-z0-9_-]{1,64}', capture_id):
        raise ValueError('invalid capture ID')
    request, output, destination = request.resolve(), output.resolve(), destination.resolve()
    if not 0 < timeout <= 120 or destination.exists() or not request.parent.is_dir():
        raise ValueError('new output directory, existing marker parent, and timeout in (0,120] required')
    manifest = output.with_name(f'{output.stem}.{capture_id}.json')
    error = output.with_name(f'{output.stem}.{capture_id}.error.json')
    # A previous partial pair must not be mistaken for this request.
    if any(output.with_name(f'{output.stem}.{capture_id}.{suffix}').exists()
           for suffix in ('json', 'error.json', 'state.json', 'guest.ppm', 'host.ppm')):
        raise ValueError('capture ID already has evidence; choose a fresh ID')
    # Publish a complete marker without overwriting another pending request.
    with tempfile.NamedTemporaryFile(dir=request.parent, delete=False) as marker:
        staged = Path(marker.name)
        marker.write(f'paired-es1 {capture_id}\n'.encode('ascii'))
    try:
        os.link(staged, request)
    finally:
        staged.unlink()
    deadline = time.monotonic() + timeout
    while not manifest.exists():
        if error.exists():
            raise ValueError('runtime rejected this capture route; inspect ' + str(error))
        if time.monotonic() >= deadline:
            raise TimeoutError('no completed pair; marker may remain, do not count as a passed capture')
        time.sleep(.05)
    while True:
        try:
            data, files = validate(manifest, output, capture_id)
            break
        except (json.JSONDecodeError, FileNotFoundError):
            if time.monotonic() >= deadline:
                raise TimeoutError('capture manifest remained incomplete')
            time.sleep(.05)
    destination.mkdir(parents=True, exist_ok=False)
    for source in files:
        shutil.copyfile(source, destination / source.name)
    from PIL import Image
    for kind in ('guest', 'host'):
        source = destination / data[kind]['fileName']
        with Image.open(source) as image:
            image.save(source.with_suffix('.png'))
    print('Verified pair; host GL errors:', data.get('hostErrorsBeforeRead', []))
    return data


def main():
    p = argparse.ArgumentParser(description=__doc__)
    p.add_argument('--request', type=Path, required=True)
    p.add_argument('--output', type=Path, required=True)
    p.add_argument('--id', required=True)
    p.add_argument('--out', type=Path, required=True)
    p.add_argument('--timeout', type=float, default=15)
    a = p.parse_args()
    try:
        capture(a.request, a.output, a.id, a.out, a.timeout)
    except (OSError, ValueError, KeyError, TimeoutError) as error:
        p.error(str(error))


if __name__ == '__main__':
    main()
