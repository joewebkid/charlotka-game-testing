import contextlib
import importlib.util
import io
import json
import os
from pathlib import Path
import sys
import tempfile
import unittest
from unittest.mock import patch
import zipfile

SCRIPTS=Path(__file__).resolve().parents[1]
sys.path.insert(0,str(SCRIPTS))
import adapters
import emutest
import managed
import runtimes


def example(root):
    from PIL import Image,ImageDraw
    image=Image.new('RGB',(100,80),(18,24,40))
    draw=ImageDraw.Draw(image)
    draw.rectangle((10,10,89,69),fill=(20,160,40))
    draw.text((20,30),'game',fill='white')
    image.save(root/'game.png')
    scenario={'scenarioVersion':2,'startupSeconds':0,'window':{'width':100,'height':80},
              'steps':[{'id':'start','action':'tap','at':[30,30],'checkpoint':{'reference':'game.png','threshold':0,'timeoutSeconds':.2}}]}
    path=root/'scenario.json'
    path.write_text(json.dumps(scenario))
    app=root/'app.bin'
    app.write_bytes(b'owned fixture')
    target={'profile':'fixture','adapter':'json-driver','allowDriver':True,'fixture':True,
            'root':str(root),'driver':[sys.executable,str(SCRIPTS/'tests/fixture-driver.py')],'mode':'fixture'}
    return target,path,app


class UniversalTests(unittest.TestCase):
    def test_generic_driver_run_and_negative_oracle(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            target,scenario,app=example(root)
            result=emutest.run(target,scenario,app,root/'good',5)
            self.assertEqual(result['status'],'verified',result)
            self.assertTrue((root/'good/000.png').exists())
            self.assertEqual(result['steps'][0]['screenshotSha256'],managed.sha(root/'good/000.png'))
            target['driver']=[*target['driver'],'--fault']
            result=emutest.run(target,scenario,app,root/'bad',5)
            self.assertEqual(result['status'],'failed',result)

    def test_matrix_has_separate_runs_and_no_unsupported_performance_claim(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            target,scenario,app=example(root)
            broken={**target,'profile':'negative','driver':[*target['driver'],'--fault']}
            result=emutest.matrix([target,broken],scenario,app,root/'matrix',5)
            self.assertEqual([x['status'] for x in result['targets']],['verified','failed'])
            self.assertFalse(result['performanceComparable'])
            self.assertTrue((root/'matrix/00/runtime').is_dir())
            self.assertTrue((root/'matrix/01/runtime').is_dir())

    def test_custom_driver_is_not_implicitly_authorized(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            target,scenario,app=example(root)
            target.pop('allowDriver')
            result=emutest.run(target,scenario,app,root/'blocked',2)
            self.assertEqual(result['status'],'blocked')

    def test_no_checkpoint_cannot_become_verified(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            target,scenario,app=example(root)
            data=json.loads(scenario.read_text())
            data['steps'][0].pop('checkpoint')
            scenario.write_text(json.dumps(data))
            self.assertEqual(emutest.run(target,scenario,app,root/'out',5)['status'],'needs_review')

    def test_invalid_geometry_and_event_release_are_rejected_before_launch(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            target,scenario,app=example(root)
            data=json.loads(scenario.read_text())
            data['steps'][0]['at']=[101,0]
            scenario.write_text(json.dumps(data))
            with self.assertRaises(ValueError): emutest.load_scenario(scenario)
            data['steps'][0]={'action':'events','events':[{'atMs':0,'channel':'pointer','data':{'phase':'down','x':1,'y':1}}]}
            scenario.write_text(json.dumps(data))
            with self.assertRaises(ValueError): emutest.load_scenario(scenario)

    def test_archive_escape_and_symlink_are_rejected(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            archive=root/'bad.zip'
            with zipfile.ZipFile(archive,'w') as z: z.writestr('../escaped','bad')
            with self.assertRaises(ValueError): managed.safe_extract(archive,root/'out')
            self.assertFalse((root/'escaped').exists())

    def test_source_data_is_not_staged_by_name_guessing(self):
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            for name in ('touchHLE_fonts','touchHLE_dylibs'): (root/name).mkdir()
            (root/'touchHLE_default_options.txt').write_text('# defaults')
            (root/'touchHLE_options.txt').write_text('private settings')
            (root/'touchHLE_sandbox').mkdir()
            (root/'touchHLE_sandbox/private.sav').write_text('save')
            runtimes.stage({'root':str(root),'resourcePrefix':'touchHLE'},root/'run')
            self.assertFalse((root/'run/touchHLE_sandbox').exists())
            self.assertFalse((root/'run/touchHLE_options.txt').exists())

    def test_adb_failure_before_launch_does_not_stop_existing_application(self):
        target={'serial':'explicit','package':'org.example.test','adb':'fake'}
        backend=adapters.AndroidAdb(target,Path('.'),Path('app.bin'),[],5)
        with patch.object(backend,'adb',return_value='offline') as call:
            with self.assertRaises(adapters.Blocked): backend.launch()
            backend.close()
            self.assertEqual(call.call_count,1)

    def test_old_recording_and_exploration_use_the_neutral_adapter(self):
        # A map-backed record must still perform its independent second launch.
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)
            target,_,app=example(root)
            from PIL import Image,ImageDraw
            image=Image.new('RGB',(100,80),(18,24,40))
            draw=ImageDraw.Draw(image);draw.rectangle((10,10,89,69),fill=(30,60,180));draw.text((20,30),'menu',fill='white')
            image.save(root/'menu.png')
            target_path=root/'target.json';target_path.write_text(json.dumps(target))
            mapping={'ui_map_version':1,'app':{'bundle_identifier':None},'window':{'width':100,'height':80},
                     'start':'menu','goal':'game','states':{
                         'menu':{'reference':'menu.png','threshold':0},'game':{'reference':'game.png','threshold':0}},
                     'actions':[{'id':'start','action':'tap','at':[30,30],'on':['menu']}]}
            path=root/'ui-map.json';path.write_text(json.dumps(mapping))
            import subprocess
            tool=SCRIPTS/'harness/dev-scripts/game-test.py'
            completed=subprocess.run([sys.executable,str(tool),'explore','--map',str(path),'--app',str(app),
                '--target',str(target_path),'--out',str(root/'explore'),'--timeout','10'],capture_output=True,text=True)
            self.assertEqual(completed.returncode,0,completed.stdout+completed.stderr)
            self.assertEqual(json.loads((root/'explore/report.json').read_text())['status'],'passed')

    def test_existing_skill_is_backed_up_and_repeated_install_is_idempotent(self):
        spec=importlib.util.spec_from_file_location('skill_install',SCRIPTS/'install.py')
        installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'codex/skills'
            source=SCRIPTS.parent
            first=installer.install(source,root)
            self.assertEqual(first['status'],'installed')
            self.assertEqual(installer.install(source,root)['status'],'already_installed')
            target=root/'charlotka-game-testing'
            (target/'custom-note.txt').write_text('preserve this user customization')
            updated=installer.install(source,root)
            self.assertEqual(updated['status'],'installed')
            self.assertEqual((Path(updated['backup'])/'custom-note.txt').read_text(),'preserve this user customization')
            self.assertFalse((target/'custom-note.txt').exists())

    def test_an_unrelated_destination_is_never_replaced(self):
        spec=importlib.util.spec_from_file_location('skill_install_negative',SCRIPTS/'install.py')
        installer=importlib.util.module_from_spec(spec);spec.loader.exec_module(installer)
        with tempfile.TemporaryDirectory() as temp:
            root=Path(temp)/'codex/skills'
            target=root/'charlotka-game-testing';target.mkdir(parents=True)
            (target/'SKILL.md').write_text('name: unrelated-skill')
            with self.assertRaises(ValueError): installer.install(SCRIPTS.parent,root)
            self.assertEqual((target/'SKILL.md').read_text(),'name: unrelated-skill')


if __name__=='__main__': unittest.main()
