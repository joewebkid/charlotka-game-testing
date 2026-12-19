import json
from pathlib import Path
import sys
import tempfile
import unittest
import platform
from PIL import Image

sys.path.insert(0,str(Path(__file__).resolve().parents[1]))
import adapters, footage, managed


class Fake(adapters.Adapter):
    def capture(self):
        self.wait(.01)
        return Image.new('RGB',(64,48),(10,100,200))


class FootageTest(unittest.TestCase):
    @unittest.skipIf(sys.platform == 'win32' and platform.machine().lower() == 'arm64', 'No Windows ARM64 wheel')
    def test_live_receipt_and_no_overwrite(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            driver=Fake({},out,None,[],10)
            result=footage.shoot(driver,[{'id':'start','action':'wait','seconds':.1}],(64,48),out,1)
            self.assertEqual(result['frames'],30)
            self.assertFalse(result['audio'])
            self.assertEqual(result['sha256'],managed.sha(out/'gameplay.mp4'))
            self.assertEqual(result,json.loads((out/'clip.json').read_text()))
            self.assertGreater(result['samples'],1)
            with self.assertRaises(FileExistsError):
                footage.shoot(driver,[],(64,48),out,1)

    def test_invalid_budget_and_geometry(self):
        with tempfile.TemporaryDirectory() as tmp:
            out=Path(tmp)
            for size,seconds in [((62,48),1),((64,48),91)]:
                with self.assertRaises(ValueError):
                    footage.shoot(Fake({},out,None,[],10),[],size,out,seconds)
            self.assertFalse((out/'gameplay.mp4').exists())
