"""Pinned runtime preparation and declarative profiles. MPL-2.0."""
import json
import os
from pathlib import Path
import shutil
import uuid

from managed import SKILL, atomic_json, download, home, platform_key, safe_extract, sha


def profiles():
    return json.loads((SKILL / 'references/profiles.json').read_text())['profiles']


def executable_in(root, names):
    matches = [p for p in root.rglob('*') if p.is_file() and p.name in names]
    # macOS release archives can include the same executable in multiple app copies.
    if len(matches) != 1:
        raise ValueError(f'Expected one executable, found {len(matches)}; configure exe explicitly')
    return matches[0]


def prepare(name, base=None):
    spec = profiles()[name]
    entry = spec.get('downloads', {}).get(platform_key())
    if not entry:
        raise ValueError(f'No pinned prebuilt for {name} on this platform; a local build can be registered')
    base = base or home()
    destination = base / 'runtimes' / name / entry['sha256'][:16]
    receipt = destination / 'runtime.json'
    if receipt.exists():
        data = json.loads(receipt.read_text())
        if sha(Path(data['exe'])) != data['exeSha256']:
            raise ValueError('Cached executable changed; refusing to run it')
        return data
    archive = download(entry['url'], base / 'downloads' / Path(entry['url']).name, entry['sha256'])
    staging = base / 'staging' / uuid.uuid4().hex
    safe_extract(archive, staging)
    executable = executable_in(staging, spec['executableNames'])
    relative = executable.relative_to(staging)
    destination.parent.mkdir(parents=True, exist_ok=True)
    staging.rename(destination)
    executable = destination / relative
    if os.name != 'nt':
        executable.chmod(0o755)
    # Resources are adjacent to the executable in normal touchHLE distributions.
    root = executable.parent
    if '.app/Contents/MacOS' in root.as_posix():
        root = root.parent / 'Resources'
    data = {**{k: spec[k] for k in ('family', 'adapter', 'resourcePrefix')},
            'profile': name, 'repository': spec['repository'], 'version': spec['version'],
            'mode': 'stock', 'exe': str(executable), 'root': str(root),
            'exeSha256': sha(executable), 'archiveSha256': entry['sha256'], 'source': entry['url']}
    atomic_json(receipt, data)
    return data


def local_target(profile, executable, root, adapter=None):
    spec = profiles().get(profile, {})
    executable, root = executable.resolve(strict=True), root.resolve(strict=True)
    if not executable.is_file() or not root.is_dir():
        raise ValueError('A local executable and runtime directory are required')
    return {'profile': profile, 'family': spec.get('family', 'generic'),
            'exe': str(executable), 'root': str(root),
            'adapter': adapter or spec.get('adapter', 'desktop-window'),
            'resourcePrefix': spec.get('resourcePrefix', ''),
            'exeSha256': sha(executable), 'mode': 'local-unmodified-by-test-kit'}


def stage(target, directory, seed=None):
    directory.mkdir(parents=True, exist_ok=False)
    root = Path(target['root'])
    prefix = target.get('resourcePrefix', '')
    if prefix:
        # A profile declares which resources it owns; do not copy private options/saves.
        for suffix in ('_default_options.txt', '_dylibs', '_fonts'):
            source = root / (prefix + suffix)
            if not source.exists():
                # Some forks keep upstream resource names despite renaming their executable.
                alternatives = [root / (p + suffix) for p in ('touchHLE', 'HyperHLE', 'superduper')]
                found = [p for p in alternatives if p.exists()]
                if len(found) != 1:
                    raise ValueError('Missing or ambiguous runtime resource: ' + prefix + suffix)
                source = found[0]
            destination = directory / source.name
            if source.is_dir():
                shutil.copytree(source, destination)
            else:
                shutil.copyfile(source, destination)
    if seed:
        seed = seed.resolve(strict=True)
        if directory.resolve().is_relative_to(seed):
            raise ValueError('Output may not be inside the seed sandbox')
        if seed.name not in ('touchHLE_sandbox', 'superduper_sandbox', 'HyperHLE_sandbox'):
            raise ValueError('Seed must be an explicitly named test sandbox')
        shutil.copytree(seed, directory / seed.name)
    atomic_json(directory / 'target.json', target)
    return directory
