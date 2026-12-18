#!/usr/bin/env python3
"""Install the verified skill and preserve previous versions. MPL-2.0."""
import argparse
import importlib.util
import json
import os
from pathlib import Path
import shutil
import uuid

SOURCE=Path(__file__).resolve().parents[1]


def install(source,skills_root):
    spec=importlib.util.spec_from_file_location('install_verifier',source/'scripts/verify-package.py')
    verifier=importlib.util.module_from_spec(spec);spec.loader.exec_module(verifier)
    verifier.verify(source)
    skills_root=skills_root.expanduser().resolve()
    if skills_root==Path(skills_root.anchor) or skills_root==Path.home().resolve():
        raise ValueError('Choose a dedicated skills directory')
    target=skills_root/'charlotka-game-testing'
    if target.resolve()==source.resolve():
        return {'status':'already_installed','skill':str(target)}
    skills_root.mkdir(parents=True,exist_ok=True)
    if target.exists() and not target.is_symlink():
        try:
            verifier.verify(target)
            if (source/'references/package-manifest.json').read_bytes()==(target/'references/package-manifest.json').read_bytes():
                return {'status':'already_installed','skill':str(target)}
        except (ValueError,OSError):
            pass
    staging=skills_root.parent/'skill-staging'/uuid.uuid4().hex
    manifest=json.loads((source/'references/package-manifest.json').read_text())
    for relative in [*manifest['files'],'references/package-manifest.json']:
        destination=staging/relative
        destination.parent.mkdir(parents=True,exist_ok=True)
        shutil.copyfile(source/relative,destination)
    verifier.verify(staging)
    backup=None
    if target.exists():
        if target.is_symlink() or 'name: charlotka-game-testing' not in (target/'SKILL.md').read_text(encoding='utf-8'):
            raise ValueError('Existing destination is not the expected skill; no files replaced')
        backup=skills_root.parent/'skill-backups'/('charlotka-game-testing-'+uuid.uuid4().hex)
        backup.parent.mkdir(parents=True,exist_ok=True)
        # Exact resolved target is one named skill, not the skills root or user home.
        if target.resolve().parent!=skills_root or backup.resolve().parent!=backup.parent.resolve():
            raise ValueError('Unsafe backup path')
        target.rename(backup)
    try:
        staging.rename(target)
    except Exception:
        if backup and not target.exists(): backup.rename(target)
        raise
    return {'status':'installed','skill':str(target),'backup':str(backup) if backup else None,
            'availability':'available on the next Codex turn'}


def main():
    p=argparse.ArgumentParser(description=__doc__)
    p.add_argument('--dest',type=Path,default=Path(os.environ.get('CODEX_HOME',Path.home()/'.codex'))/'skills')
    args=p.parse_args()
    print(json.dumps(install(SOURCE,args.dest),indent=2))


if __name__=='__main__': main()
