#!/usr/bin/env python3
"""Emulator-neutral scenarios and fork matrices. MPL-2.0."""
import argparse
from datetime import datetime, timezone
import html
import json
import math
from pathlib import Path
import platform
import plistlib
import subprocess
import sys
import time
import xml.etree.ElementTree as ET
import zipfile

from PIL import Image, ImageChops, ImageStat
from adapters import ADAPTERS, Blocked, Exited
from managed import SKILL, atomic_json, prepare_adb, sha
from runtimes import local_target, prepare, profiles, stage


def identity(app):
    result = {'name':app.name}
    if app.is_dir():
        if app.suffix != '.app':
            raise ValueError('Application directories must be .app bundles')
        info=plistlib.loads((app/'Info.plist').read_bytes())
        import hashlib
        digest=hashlib.sha256()
        for item in sorted(app.rglob('*')):
            if item.is_symlink(): raise ValueError('Bundle symlinks require an explicit packaged input')
            if item.is_file():
                digest.update(item.relative_to(app).as_posix().encode())
                digest.update(bytes.fromhex(sha(item)))
        result.update(sha256=digest.hexdigest(),identifier=info.get('CFBundleIdentifier'),version=info.get('CFBundleVersion'))
    if app.is_file():
        result['sha256'] = sha(app)
        if app.suffix.lower() == '.ipa':
            with zipfile.ZipFile(app) as source:
                names = [name for name in source.namelist() if len(name.split('/')) == 3 and name.startswith('Payload/') and name.endswith('.app/Info.plist')]
                if len(names) != 1:
                    raise ValueError('IPA must contain one top-level application')
                if source.getinfo(names[0]).file_size > 4*1024*1024:
                    raise ValueError('Oversized IPA metadata')
                info = plistlib.loads(source.read(names[0]))
                result.update(identifier=info.get('CFBundleIdentifier'),version=info.get('CFBundleVersion'))
    return result


def load_scenario(path):
    data = json.loads(path.read_text(encoding='utf-8-sig'))
    if data.get('scenarioVersion') != 2 or not isinstance(data.get('steps'),list) or not 1 <= len(data['steps']) <= 256:
        raise ValueError('Expected scenarioVersion 2 and 1..256 steps')
    size = tuple(data['window'][key] for key in ('width','height'))
    if any(type(n) is not int or not 1 <= n <= 8192 for n in size):
        raise ValueError('Invalid logical window dimensions')
    ids = set()
    for index,step in enumerate(data['steps']):
        step.setdefault('id',f'step-{index}')
        if not isinstance(step['id'],str) or not step['id'] or step['id'] in ids:
            raise ValueError('Step IDs must be unique nonempty strings')
        ids.add(step['id'])
        if step.get('action') not in ('wait','capture','tap','hold','swipe','key','events'):
            raise ValueError('Unsupported scenario action')
        for field in ('seconds','settleSeconds','holdSeconds'):
            value = step.get(field,0)
            if type(value) not in (int,float) or not math.isfinite(value) or not 0 <= value <= 60:
                raise ValueError('Step durations must be finite and within 0..60 seconds')
        for field in ('at','from','to'):
            if field in step and (len(step[field]) != 2 or any(type(n) not in (int,float) or not math.isfinite(n) or not 0 <= n < maximum for n,maximum in zip(step[field],size))):
                raise ValueError('Pointer coordinates must be inside the logical window')
        if step['action'] in ('tap','hold') and 'at' not in step:
            raise ValueError('Tap/hold requires at')
        if step['action'] == 'swipe' and (not step.get('seconds',0) or 'from' not in step or 'to' not in step):
            raise ValueError('Swipe requires endpoints and positive duration')
        if step['action'] == 'events':
            # Reuse the proven release-event and duration invariants.
            import importlib.util
            module = SKILL/'scripts/harness/dev-scripts/run-clickmap.py'
            spec = importlib.util.spec_from_file_location('scenario_event_validator',module)
            validator = importlib.util.module_from_spec(spec)
            spec.loader.exec_module(validator)
            validator.validate_events([{'at_ms':e['atMs'],'channel':e['channel'],'data':e['data']} for e in step['events']],size)
        if 'checkpoint' in step:
            check = step['checkpoint']
            timeout = check.get('timeoutSeconds',10)
            if type(timeout) not in (int,float) or not math.isfinite(timeout) or not 0 < timeout <= 120:
                raise ValueError('Checkpoint timeout must be within (0,120]')
            reference = (path.parent / check['reference']).resolve(strict=True)
            with Image.open(reference) as frame:
                frame.load()
                if frame.size != size:
                    raise ValueError('Reference dimensions differ from the logical window')
                crop = check.get('crop',[0,0,*size])
                if len(crop) != 4 or any(type(n) is not int for n in crop) or not (0 <= crop[0] < crop[2] <= size[0] and 0 <= crop[1] < crop[3] <= size[1]):
                    raise ValueError('Invalid reference crop')
                if all(low == high for low,high in frame.convert('RGB').crop(crop).getextrema()) and not check.get('allowUniform',False):
                    raise ValueError('Uniform reference is not a meaningful default oracle')
            check['_reference'] = str(reference)
            check['_crop'] = crop
            threshold = check.get('threshold',5)
            if type(threshold) not in (int,float) or not math.isfinite(threshold) or not 0 <= threshold <= 255:
                raise ValueError('Invalid pixel difference threshold')
    return data,size


def save_reports(out,report):
    atomic_json(out/'report.json',report)
    title = html.escape(report.get('target',{}).get('profile','emulator'))
    items = ''.join('<li>'+html.escape(str(s))+'</li>' for s in report.get('steps',[]))
    (out/'report.html').write_text('<!doctype html><meta charset="utf-8"><title>Emulator test</title><h1>'+title+'</h1><p>'+html.escape(report['status'])+'</p><ul>'+items+'</ul>',encoding='utf-8')
    suite = ET.Element('testsuite',name=title,tests=str(len(report.get('steps',[]))))
    for row in report.get('steps',[]):
        case = ET.SubElement(suite,'testcase',name=row['id'])
        if row.get('status') not in ('verified','observed'):
            ET.SubElement(case,'failure',message=row.get('detail',row.get('status','unknown')))
    if not report.get('steps') or report['status'] in ('blocked','crashed','error','timeout'):
        case = ET.SubElement(suite,'testcase',name='run')
        ET.SubElement(case,'failure',message=report.get('detail',report['status']))
    suite.set('tests',str(len(suite)))
    suite.set('failures',str(sum(1 for case in suite if case.find('failure') is not None)))
    ET.ElementTree(suite).write(out/'junit.xml',encoding='utf-8',xml_declaration=True)


def run(target,scenario_path,app,out,timeout=120,seed=None,video=False):
    if not math.isfinite(timeout) or not 0 < timeout <= 1800:
        raise ValueError('Run timeout must be in (0,1800]')
    scenario,size = load_scenario(scenario_path)
    out = out.resolve()
    out.mkdir(parents=True,exist_ok=False)
    report = {'schemaVersion':2,'status':'running','target':target,'app':identity(app),
              'scenarioSha256':sha(scenario_path),'host':{'os':platform.system(),'architecture':platform.machine()},
              'steps':[],'fixture':target.get('fixture',False),'scope':'selected scenario only; no automatic whole-game or audio verdict',
              'startedUtc':datetime.now(timezone.utc).isoformat()}
    backend = None
    try:
        work = stage(target,out/'runtime',seed)
        kind = target['adapter']
        if kind not in ADAPTERS:
            raise Blocked('Unknown adapter: '+kind)
        backend = ADAPTERS[kind](target,work,app,scenario.get('options',[]),timeout)
        if video:
            if kind != 'diagnostic':
                raise Blocked('Live capture requires an owned diagnostic bridge')
            from footage import shoot, encoder
            encoder()
            duration = scenario.get('clipSeconds')
            split = scenario.get('clipStart')
            if type(duration) not in (int,float) or not 1 <= duration <= 90 or type(split) is not int or not 0 <= split < len(scenario['steps']):
                raise ValueError('Set clipSeconds (1..90) and zero-based clipStart')
            if any('checkpoint' in step for step in scenario['steps'][split:]):
                raise ValueError('Put automatic checkpoints before the clip; review footage independently')
        backend.launch()
        report['capabilities'] = backend.capabilities
        report['captureSpace'] = backend.capture_space
        backend.wait(scenario.get('startupSeconds',.5))
        for index,step in enumerate(scenario['steps']):
            if video and index == split:
                report['clip'] = shoot(backend,scenario['steps'][split:],size,out,duration)
                report['steps'].append({'id':'clip','status':'observed','detail':'Video requires manual review'})
                break
            row = {'id':step['id'],'status':'running'}
            report['steps'].append(row)
            save_reports(out,report)
            before = backend.capture()
            if before.size != size:
                raise Blocked(f'Actual frame {before.size} differs from scenario {size}; refusing to remap input')
            backend.perform(step)
            check = step.get('checkpoint')
            deadline = min(backend.deadline,time.monotonic()+(check.get('timeoutSeconds',10) if check else 1))
            while True:
                frame = backend.capture()
                if frame.size != size:
                    raise Blocked('Frame geometry changed during the scenario')
                screenshot = f'{index:03d}.png'
                frame.save(out/screenshot)
                row.update(screenshot=screenshot,screenshotSha256=sha(out/screenshot))
                if not check:
                    row['status']='observed'
                    break
                with Image.open(check['_reference']) as expected:
                    score = sum(ImageStat.Stat(ImageChops.difference(frame.crop(check['_crop']),expected.convert('RGB').crop(check['_crop']))).mean)/3
                row['difference']=round(score,4)
                if score <= check.get('threshold',5):
                    row['status']='verified'
                    break
                if time.monotonic() >= deadline:
                    row.update(status='failed',detail='Visual checkpoint did not match')
                    raise AssertionError('Visual checkpoint failed: '+step['id'])
                backend.wait(.1)
            save_reports(out,report)
        report['status'] = 'verified' if not video and all(s['status']=='verified' or scenario['steps'][i]['action']=='wait' for i,s in enumerate(report['steps'])) and any(s['status']=='verified' for s in report['steps']) else 'needs_review'
    except Blocked as error:
        report.update(status='blocked',detail=str(error))
    except Exited as error:
        report.update(status='crashed',detail=str(error))
    except TimeoutError as error:
        report.update(status='timeout',detail=str(error))
    except AssertionError as error:
        report.update(status='failed',detail=str(error))
    except Exception as error:
        report.update(status='error',detail=type(error).__name__+': '+str(error))
    finally:
        if backend:
            try:
                backend.close()
            except Exception as error:
                report.update(status='error',detail='Cleanup was not verified: '+str(error))
        report['finishedUtc']=datetime.now(timezone.utc).isoformat()
        save_reports(out,report)
    return report


def matrix(targets,scenario,app,out,timeout):
    out.mkdir(parents=True,exist_ok=False)
    rows=[]
    for index,target in enumerate(targets):
        result=run(target,scenario,app,out/f'{index:02d}',timeout)
        rows.append({'profile':target.get('profile','custom'),'status':result['status'],
                     'mode':target.get('mode','custom'),'captureSpace':result.get('captureSpace'),
                     'report':f'{index:02d}/report.json','exeSha256':target.get('exeSha256')})
    result={'schemaVersion':1,'app':identity(app),'scenarioSha256':sha(scenario), 'targets':rows,
            'sameCaptureSpace':len({r['captureSpace'] for r in rows})==1,
            'performanceComparable':False,
            'scope':'Same app/scenario, not a normalized FPS/audio benchmark; missing capabilities stay blocked.'}
    atomic_json(out/'matrix.json',result)
    (out/'matrix.html').write_text('<!doctype html><meta charset="utf-8"><h1>Emulator matrix</h1>'+''.join('<p><a href="'+r['report']+'">'+html.escape(r['profile'])+'</a>: '+r['status']+'</p>' for r in rows))
    return result


def main():
    legacy={'record','explore','replay','discover','validate','audit','validate-save',
            'performance','compare-logs','sweep','save-state','selftest','clickmap'}
    helpers={'evidence':'evidence.py','core-gates':'core-gates.py','paired-frame':'paired-frame.py','verify':'verify-package.py'}
    if len(sys.argv)>1 and sys.argv[1] in legacy:
        return subprocess.call([sys.executable,str(SKILL/'scripts/testing.py'),*sys.argv[1:]])
    if len(sys.argv)>1 and sys.argv[1] in helpers:
        return subprocess.call([sys.executable,str(SKILL/'scripts'/helpers[sys.argv[1]]),*sys.argv[2:]])
    p=argparse.ArgumentParser(description=__doc__)
    sub=p.add_subparsers(dest='command',required=True)
    sub.add_parser('profiles')
    sub.add_parser('doctor')
    prep=sub.add_parser('prepare')
    prep.add_argument('profile',choices=list(profiles()))
    sub.add_parser('prepare-adb')
    register=sub.add_parser('register')
    register.add_argument('--profile',default='custom')
    register.add_argument('--exe',type=Path,required=True)
    register.add_argument('--root',type=Path,required=True)
    register.add_argument('--adapter',choices=list(ADAPTERS),default=None)
    register.add_argument('--out',type=Path,required=True)
    for name in ('run','matrix'):
        runner=sub.add_parser(name)
        if name == 'run':
            runner.add_argument('--video',action='store_true',help='Capture a silent diagnostic clip; no automatic verdict')
            runner.add_argument('--seed',type=Path,help='Copy an isolated test sandbox, not live saves')
        runner.add_argument('--target',type=Path,action='append',default=[])
        runner.add_argument('--profile',action='append',default=[])
        runner.add_argument('--scenario',type=Path,required=True)
        runner.add_argument('--app',type=Path,required=True)
        runner.add_argument('--out',type=Path,required=True)
        runner.add_argument('--timeout',type=float,default=120)
    a=p.parse_args()
    if a.command=='doctor':
        from managed import home,platform_key
        data={'python':sys.version.split()[0],'platform':platform_key(),
              'managedHome':str(home()),'profiles':list(profiles()),
              'adapters':{name:{'declaredCapabilities':kind.capabilities} for name,kind in ADAPTERS.items()},
              'scope':'Environment inventory only; no runtime or game acceptance'}
        print(json.dumps(data,indent=2)); return 0
    if a.command=='profiles':
        print(json.dumps(profiles(),indent=2)); return 0
    if a.command=='prepare':
        print(json.dumps(prepare(a.profile),indent=2)); return 0
    if a.command=='prepare-adb':
        print(prepare_adb()); return 0
    if a.command=='register':
        if a.out.exists(): p.error('Target file already exists')
        atomic_json(a.out,local_target(a.profile,a.exe,a.root,a.adapter)); return 0
    if not a.app.exists(): p.error('Application does not exist; game files are never downloaded by the toolkit')
    targets=[json.loads(path.read_text(encoding='utf-8-sig')) for path in a.target]+[prepare(name) for name in a.profile]
    if not targets: p.error('Choose an explicit --target or --profile')
    if a.command=='run':
        if len(targets)!=1: p.error('run accepts one target; use matrix for several')
        result=run(targets[0],a.scenario.resolve(),a.app.resolve(),a.out,a.timeout,a.seed,a.video)
        print(result['status']); return 0 if result['status']=='verified' else 2
    result=matrix(targets,a.scenario.resolve(),a.app.resolve(),a.out,a.timeout)
    print(json.dumps(result,indent=2)); return 0 if all(r['status']=='verified' for r in result['targets']) else 2


if __name__=='__main__':
    raise SystemExit(main())
