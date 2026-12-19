"""Refresh public, hash-pinned dependency metadata. No binaries are published."""
import json
from pathlib import Path
import urllib.request
import xml.etree.ElementTree as ET

ROOT = Path(__file__).resolve().parents[1] / 'skills/charlotka-game-testing'


def get(url):
    with urllib.request.urlopen(urllib.request.Request(url, headers={'User-Agent': 'charlotka-test-kit'}), timeout=30) as r:
        return r.read()


def main():
    pillow = json.loads(get('https://pypi.org/pypi/Pillow/json'))
    hashes = sorted({item['digests']['sha256'] for item in pillow['urls'] if item['packagetype'] == 'bdist_wheel'})
    requirement = 'Pillow==' + pillow['info']['version'] + ' \\\n' + '\n'.join('    --hash=sha256:' + h + (' \\' if i < len(hashes)-1 else '') for i, h in enumerate(hashes)) + '\n'
    encoder = json.loads(get('https://pypi.org/pypi/imageio-ffmpeg/0.6.0/json'))
    wheels = sorted(item['digests']['sha256'] for item in encoder['urls'] if item['packagetype']=='bdist_wheel')
    pin = 'imageio-ffmpeg==0.6.0; sys_platform != "win32" or platform_machine != "ARM64"'
    lock = ' \\\n    '.join([pin] + ['--hash=sha256:' + h for h in wheels])
    (ROOT / 'requirements.lock').write_text(lock + '\n' + requirement, encoding='utf-8')
    tree = ET.fromstring(get('https://dl.google.com/android/repository/repository2-1.xml'))
    package = next(p for p in tree if p.tag.endswith('remotePackage') and p.get('path') == 'platform-tools')
    platforms = {}
    for archive in package.findall('./archives/archive'):
        host, complete = archive.findtext('host-os'), archive.find('complete')
        if host not in ('windows', 'linux', 'macosx'):
            continue
        checksum = complete.find('checksum')
        platforms[host] = {'url': 'https://dl.google.com/android/repository/' + complete.findtext('url'),
                           'checksum': checksum.text, 'algorithm': checksum.get('type', 'sha1'),
                           'size': int(complete.findtext('size'))}
    (ROOT / 'references/platform-tools.lock.json').write_text(json.dumps({
        'source': 'https://dl.google.com/android/repository/repository2-1.xml', 'platforms': platforms}, indent=2) + '\n')
    print('Locked Pillow', pillow['info']['version'], 'and official platform-tools for', sorted(platforms))


if __name__ == '__main__':
    main()
