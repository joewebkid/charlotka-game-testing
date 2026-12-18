"""User-local paths and verified downloads. No emulator-specific assumptions. MPL-2.0."""
import hashlib
import json
import os
from pathlib import Path, PurePosixPath
import platform
import tarfile
import tempfile
import urllib.request
import uuid
import zipfile

SKILL = Path(__file__).resolve().parents[1]


def home():
    configured = os.environ.get('EMUTEST_HOME')
    base = Path(configured) if configured else (
        Path(os.environ.get('LOCALAPPDATA', Path.home() / 'AppData/Local')) / 'charlotka-test-kit'
        if os.name == 'nt' else Path(os.environ.get('XDG_DATA_HOME', Path.home() / '.local/share')) / 'charlotka-test-kit')
    base = base.expanduser().resolve()
    if base == Path(base.anchor) or base == Path.home().resolve():
        raise ValueError('EMUTEST_HOME must be a dedicated application directory')
    return base


def platform_key():
    system = {'Windows': 'windows', 'Linux': 'linux', 'Darwin': 'darwin'}[platform.system()]
    arch = {'AMD64': 'x86_64', 'x86_64': 'x86_64', 'arm64': 'arm64', 'aarch64': 'arm64'}[platform.machine()]
    return system + '-' + arch


def sha(path, algorithm='sha256'):
    with path.open('rb') as stream:
        return hashlib.file_digest(stream, algorithm).hexdigest()


def atomic_json(path, value):
    path.parent.mkdir(parents=True, exist_ok=True)
    staged = path.with_name(path.name + '.' + uuid.uuid4().hex + '.tmp')
    staged.write_text(json.dumps(value, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    staged.replace(path)


def download(url, destination, expected, algorithm='sha256', limit=512*1024*1024):
    if not url.startswith('https://') or algorithm not in ('sha1', 'sha256'):
        raise ValueError('HTTPS and a supported digest are required')
    expected = expected.lower()
    if len(expected) != (40 if algorithm == 'sha1' else 64) or any(c not in '0123456789abcdef' for c in expected):
        raise ValueError('Invalid expected digest')
    if destination.exists() and sha(destination, algorithm) == expected:
        return destination
    destination.parent.mkdir(parents=True, exist_ok=True)
    staged = destination.with_name(destination.name + '.' + uuid.uuid4().hex + '.part')
    try:
        req = urllib.request.Request(url, headers={'User-Agent': 'charlotka-test-kit/0.2'})
        with urllib.request.urlopen(req, timeout=60) as response, staged.open('xb') as output:
            count = 0
            while chunk := response.read(1024*1024):
                count += len(chunk)
                if count > limit:
                    raise ValueError('Download size limit exceeded')
                output.write(chunk)
        if sha(staged, algorithm) != expected:
            raise ValueError('Download checksum mismatch')
        staged.replace(destination)
    finally:
        staged.unlink(missing_ok=True)
    return destination


def safe_extract(archive, target):
    target.mkdir(parents=True, exist_ok=False)
    def checked(name):
        name = name.replace('\\', '/')
        path = PurePosixPath(name)
        if path.is_absolute() or '..' in path.parts or ':' in name or not name:
            raise ValueError('Archive path escapes installation directory')
        return target / Path(*path.parts)
    total = 0
    if zipfile.is_zipfile(archive):
        with zipfile.ZipFile(archive) as source:
            entries = source.infolist()
            if len(entries) > 20000:
                raise ValueError('Too many archive entries')
            for entry in entries:
                destination = checked(entry.filename)
                if (entry.external_attr >> 16) & 0o170000 == 0o120000:
                    raise ValueError('Archive symlinks are not supported')
                total += entry.file_size
                if total > 2*1024**3:
                    raise ValueError('Expanded archive exceeds budget')
                if entry.is_dir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with source.open(entry) as inp, destination.open('xb') as out:
                        import shutil
                        shutil.copyfileobj(inp, out)
    else:
        with tarfile.open(archive, 'r:*') as source:
            entries = source.getmembers()
            if len(entries) > 20000:
                raise ValueError('Too many archive entries')
            for entry in entries:
                destination = checked(entry.name)
                if not (entry.isfile() or entry.isdir()):
                    raise ValueError('Archive links/devices are not supported')
                total += entry.size
                if total > 2*1024**3:
                    raise ValueError('Expanded archive exceeds budget')
                if entry.isdir():
                    destination.mkdir(parents=True, exist_ok=True)
                else:
                    destination.parent.mkdir(parents=True, exist_ok=True)
                    with source.extractfile(entry) as inp, destination.open('xb') as out:
                        import shutil
                        shutil.copyfileobj(inp, out)
                    destination.chmod(entry.mode & 0o777)
    return target


def prepare_adb(base=None):
    base = base or home()
    lock = json.loads((SKILL / 'references/platform-tools.lock.json').read_text())
    host = {'Windows': 'windows', 'Linux': 'linux', 'Darwin': 'macosx'}[platform.system()]
    if platform.machine() not in ('AMD64', 'x86_64') and host != 'macosx':
        raise ValueError('Official platform-tools for this host architecture are not configured')
    entry = lock['platforms'][host]
    install = base / 'tools' / ('adb-' + entry['checksum'][:12])
    executable = install / 'platform-tools' / ('adb.exe' if os.name == 'nt' else 'adb')
    if not executable.exists():
        archive = download(entry['url'], base / 'downloads' / Path(entry['url']).name,
                           entry['checksum'], entry['algorithm'])
        staging = base / 'staging' / uuid.uuid4().hex
        safe_extract(archive, staging)
        install.parent.mkdir(parents=True, exist_ok=True)
        staging.rename(install)
        if not executable.exists():
            raise ValueError('ADB executable is absent from the verified archive')
        if os.name != 'nt':
            executable.chmod(0o755)
    return executable
