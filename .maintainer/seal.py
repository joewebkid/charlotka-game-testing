"""Generate provenance and release payloads from this explicit skill tree."""
import hashlib
import json
from pathlib import Path
import zipfile

ROOT = Path(__file__).resolve().parents[1]
SKILL = ROOT / 'skills/charlotka-game-testing'


def sha(path):
    return hashlib.sha256(path.read_bytes()).hexdigest()


def main():
    provenance = SKILL / 'references/source-manifest.json'
    data = json.loads(provenance.read_text(encoding='utf-8-sig'))
    for entry in data['files']:
        path = SKILL / entry['packaged']
        entry['packagedSha256'] = sha(path)
        entry['adaptedForPackaging'] = entry['sourceSha256'] != entry['packagedSha256']
    provenance.write_text(json.dumps(data, ensure_ascii=False, indent=2) + '\n', encoding='utf-8')
    seal = SKILL / 'references/package-manifest.json'
    files = sorted(p for p in SKILL.rglob('*') if p.is_file()
                   and '__pycache__' not in p.parts and p.suffix != '.pyc' and p != seal)
    manifest = {'schemaVersion': 1, 'release': '0.1.0', 'files':
                {p.relative_to(SKILL).as_posix(): sha(p) for p in files}}
    seal.write_text(json.dumps(manifest, indent=2) + '\n', encoding='utf-8')
    destination = ROOT / 'artifacts/charlotka-game-testing-0.1.0.zip'
    destination.parent.mkdir(exist_ok=True)
    with zipfile.ZipFile(destination, 'x', compression=zipfile.ZIP_DEFLATED) as archive:
        for path in [*files, seal]:
            archive.write(path, 'charlotka-game-testing/' + path.relative_to(SKILL).as_posix())
    print(f'{len(files)} sealed files; {destination.name}, SHA-256 {sha(destination)}')


if __name__ == '__main__':
    main()
