"""Capability-based adapters. No fork is assumed to expose private hooks. MPL-2.0."""
import base64
import ctypes
from ctypes import wintypes
import io
import json
import os
from pathlib import Path
import queue
import re
import subprocess
import threading
import time

from PIL import Image, ImageGrab
from managed import atomic_json, prepare_adb


class Blocked(RuntimeError):
    pass


class Exited(RuntimeError):
    pass


class Adapter:
    capabilities = {'capture': False, 'pointer': False, 'multitouch': False,
                    'keyboard': False, 'gamepad': False, 'snapshot': False, 'metrics': False}
    capture_space = 'unknown'

    def __init__(self, target, directory, app, options, timeout):
        self.target, self.directory = target, directory
        self.deadline = time.monotonic() + timeout
        self.process, self.logs = None, []
        self.app, self.options = app, options

    def check(self):
        if time.monotonic() >= self.deadline:
            raise TimeoutError('Total run budget exhausted')
        if self.process is not None and self.process.poll() is not None:
            raise Exited(f'Owned emulator exited with code {self.process.returncode}')

    def wait(self, seconds):
        end = time.monotonic() + seconds
        while time.monotonic() < end:
            self.check()
            time.sleep(min(.03, max(0, end-time.monotonic())))

    def launch(self):
        for name in ('stdout.log', 'stderr.log'):
            self.logs.append((self.directory / name).open('xb'))
        command = [self.target['exe'], str(self.app), *self.options]
        self.process = subprocess.Popen(command, cwd=self.directory, env=self.environment(),
            stdout=self.logs[0], stderr=self.logs[1],
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0))

    def environment(self):
        return os.environ.copy()

    def close(self):
        if self.process is not None and self.process.poll() is None:
            self.process.terminate()
            try:
                self.process.wait(timeout=5)
            except subprocess.TimeoutExpired:
                self.process.kill()
                self.process.wait(timeout=5)
        for log in self.logs:
            log.close()

    def require(self, feature):
        if not self.capabilities.get(feature):
            raise Blocked('Adapter does not provide capability: ' + feature)

    def perform(self, step):
        action = step['action']
        if action in ('wait', 'capture'):
            self.wait(step.get('seconds', 0))
        elif action == 'tap':
            self.require('pointer')
            self.pointer('down', *step['at'])
            self.wait(step.get('holdSeconds', .15))
            self.pointer('up', *step['at'])
        elif action in ('hold', 'swipe'):
            self.require('pointer')
            start = step.get('from', step.get('at'))
            end = step.get('to', start)
            self.pointer('down', *start)
            began, duration = time.monotonic(), step.get('seconds', 1)
            while time.monotonic() - began < duration:
                self.check()
                amount = min(1, (time.monotonic()-began)/duration)
                self.pointer('move', *(a+(b-a)*amount for a,b in zip(start,end)))
                self.wait(.03)
            self.pointer('up', *end)
        elif action == 'events':
            began = time.monotonic()
            for event in step['events']:
                self.wait(max(0, event['atMs']/1000 - (time.monotonic()-began)))
                if event['channel'] == 'pointer':
                    data = event['data']
                    if data.get('finger', 0):
                        self.require('multitouch')
                    self.pointer(data['phase'], data['x'], data['y'], data.get('finger',0))
                elif event['channel'] == 'gamepad':
                    self.require('gamepad')
                    self.gamepad(event['data'])
                else:
                    raise ValueError('Unknown event channel')
        elif action == 'key':
            self.require('keyboard')
            self.key(step['key'])
        else:
            raise ValueError('Unsupported action: ' + action)
        self.wait(step.get('settleSeconds', .1))


class Diagnostic(Adapter):
    capabilities = {**Adapter.capabilities, 'capture': True, 'pointer': True,
                    'multitouch': True, 'keyboard': True, 'gamepad': True}
    capture_space = 'guest-renderbuffer'

    def environment(self):
        env = super().environment()
        source=self.target.get('captureSource','auto')
        self.capture_space={'eagl':'guest-renderbuffer','composition':'host-compositor','auto':'renderer-auto'}[source]
        for key in ('SUPERDUPER_FRAME_CAPTURE_EAGL_ONLY','SUPERDUPER_FRAME_CAPTURE_COMPOSITION_ONLY'):
            env.pop(key,None)
        if source!='auto':
            env['SUPERDUPER_FRAME_CAPTURE_'+source.upper()+'_ONLY']='1'
        for key, name in (('SUPERDUPER_DIAGNOSTIC_POINTER_REQUEST','pointer.json'),
                          ('SUPERDUPER_DIAGNOSTIC_GAMEPAD_REQUEST','gamepad.json'),
                          ('SUPERDUPER_FRAME_CAPTURE_REQUEST','frame.request'),
                          ('SUPERDUPER_FRAME_CAPTURE_OUTPUT','frame.ppm')):
            env[key] = str(self.directory/name)
        return env

    def submit(self, name, data):
        path = self.directory / name
        if path.exists():
            raise Blocked('Another diagnostic request is still pending')
        atomic_json(path, data)
        end = min(self.deadline, time.monotonic()+8)
        while path.exists():
            self.check()
            if time.monotonic() > end:
                raise Blocked('Diagnostic hook unavailable or request not consumed')
            time.sleep(.02)

    def pointer(self, phase, x, y, finger=0):
        self.submit('pointer.json', {'phase': phase, 'x': x, 'y': y, 'finger': finger, 'space': 'host'})

    def key(self, key):
        if key not in ('return', 'backspace'):
            raise Blocked('Diagnostic keyboard supports return/backspace only')
        self.pointer(key,0,0)

    def gamepad(self, data):
        self.submit('gamepad.json', data)

    def capture(self):
        output, marker = self.directory/'frame.ppm', self.directory/'frame.request'
        output.unlink(missing_ok=True)
        if marker.exists():
            raise Blocked('Frame marker already pending')
        marker.write_text('capture\n')
        end = min(self.deadline, time.monotonic()+8)
        while marker.exists() or not output.exists():
            self.check()
            if time.monotonic() > end:
                raise Blocked('Frame capture hook is unavailable')
            time.sleep(.003)
        with Image.open(output) as frame:
            frame.load()
            result = frame.convert('RGB')
        rotation = self.target.get('captureRotation', 0)
        return result.rotate(-rotation, expand=True) if rotation else result


class DesktopWindow(Adapter):
    capabilities = {**Adapter.capabilities, 'capture': True, 'pointer': True, 'keyboard': True}
    capture_space = 'host-client'

    def launch(self):
        if os.name != 'nt':
            raise Blocked('Native external desktop adapter currently requires Windows; use a JSON driver on other hosts')
        # DPI awareness changes only this test process, not system settings.
        ctypes.windll.user32.SetProcessDPIAware()
        self.api = ctypes.windll.user32
        self.api.GetForegroundWindow.restype = wintypes.HWND
        self.api.GetAncestor.restype = wintypes.HWND
        self.api.GetAncestor.argtypes = [wintypes.HWND, wintypes.UINT]
        self.api.GetWindowThreadProcessId.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.DWORD)]
        self.api.IsWindowVisible.argtypes = [wintypes.HWND]
        self.api.GetClientRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.api.ClientToScreen.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.POINT)]
        self.api.GetWindowRect.argtypes = [wintypes.HWND, ctypes.POINTER(wintypes.RECT)]
        self.api.SetForegroundWindow.argtypes = [wintypes.HWND]
        self.api.PostMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        super().launch()
        self.window, self.down = None, False
        self.initial_activation_attempted = False
        if self.target.get('allowBackground'):
            self.capture_space='host-client-offscreen'

    def geometry(self):
        self.check()
        matches = []
        callback = ctypes.WINFUNCTYPE(wintypes.BOOL, wintypes.HWND, wintypes.LPARAM)
        @callback
        def each(hwnd, _):
            owner = wintypes.DWORD()
            self.api.GetWindowThreadProcessId(hwnd, ctypes.byref(owner))
            if owner.value == self.process.pid and self.api.IsWindowVisible(hwnd):
                rect = wintypes.RECT()
                if self.api.GetClientRect(hwnd, ctypes.byref(rect)) and rect.right > 0 and rect.bottom > 0:
                    matches.append((hwnd, rect))
            return True
        self.api.EnumWindows(each, 0)
        if len(matches) != 1:
            raise Blocked('Expected exactly one visible window owned by the launched emulator')
        hwnd, rect = matches[0]
        if not self.initial_activation_attempted:
            self.initial_activation_attempted=True
            if self.api.SetForegroundWindow(hwnd):
                time.sleep(.1)
        if self.api.GetForegroundWindow() != hwnd and not self.target.get('allowBackground'):
            raise Blocked('Owned emulator window is not foreground; input/capture stopped')
        point = wintypes.POINT(0,0)
        self.api.ClientToScreen(hwnd, ctypes.byref(point))
        return hwnd, (point.x,point.y,point.x+rect.right,point.y+rect.bottom)

    def capture(self):
        hwnd, box = self.geometry()
        if self.target.get('allowBackground'):
            # Explicit owned-window mode does not read other apps or bypass focus restrictions.
            whole=ImageGrab.grab(window=hwnd).convert('RGB')
            rect=wintypes.RECT()
            if not self.api.GetWindowRect(hwnd,ctypes.byref(rect)):
                raise Blocked('Cannot resolve owned-window capture geometry')
            x,y=box[0]-rect.left,box[1]-rect.top
            result=whole.crop((x,y,x+box[2]-box[0],y+box[3]-box[1]))
        else:
            result = ImageGrab.grab(bbox=box, all_screens=True).convert('RGB')
        self.geometry()  # Reject a focus change during capture.
        return result

    def pointer(self, phase, x, y, finger=0):
        if finger:
            raise Blocked('External mouse adapter cannot supply multitouch')
        hwnd, box = self.geometry()
        x,y = int(x),int(y)
        if not 0 <= x < box[2]-box[0] or not 0 <= y < box[3]-box[1]:
            raise Blocked('Pointer is outside the actual client area')
        if phase not in ('down','move','up'):
            raise ValueError('Unsupported pointer phase')
        self.down = phase == 'down' or (self.down and phase != 'up')
        message = {'down': 0x0201, 'move': 0x0200, 'up': 0x0202}[phase]
        if not self.api.PostMessageW(hwnd, message, int(self.down), (y << 16) | x):
            raise Blocked('Owned window rejected pointer message')

    def key(self, key):
        hwnd,_ = self.geometry()
        codes = {'return':13, 'backspace':8, 'escape':27, 'left':37, 'up':38, 'right':39, 'down':40}
        if key not in codes:
            raise Blocked('Unsupported external keyboard key')
        self.api.PostMessageW(hwnd,0x0100,codes[key],0)
        self.api.PostMessageW(hwnd,0x0101,codes[key],0)


class AndroidAdb(Adapter):
    capabilities = {**Adapter.capabilities, 'capture': True, 'pointer': True, 'keyboard': True}
    capture_space = 'device-screen'

    def adb(self, *args, binary=False):
        result = subprocess.run([str(self.adb_exe),'-s',self.serial,*args], capture_output=True, timeout=15, check=True)
        return result.stdout if binary else result.stdout.decode('utf-8',errors='replace')

    def foreground(self):
        text = self.adb('shell','dumpsys','activity','activities')
        match = re.search(r'(?:topResumedActivity=|ResumedActivity:\s*)ActivityRecord\{[^\n]*?\bu\d+\s+([A-Za-z0-9._]+)/',text)
        if not match or match[1] != self.package:
            raise Blocked('Configured Android package is not foreground')

    def launch(self):
        self.started = False
        self.serial, self.package = self.target.get('serial'), self.target.get('package')
        if not self.serial or not self.package or not re.fullmatch(r'[A-Za-z0-9_.]+',self.package):
            raise Blocked('Android requires an explicitly selected serial and package')
        self.adb_exe = Path(self.target['adb']) if self.target.get('adb') else prepare_adb()
        if self.adb('get-state').strip() != 'device':
            raise Blocked('Selected device is not ready')
        if 'mWakefulness=Awake' not in self.adb('shell','dumpsys','power'):
            raise Blocked('Selected device is asleep')
        trust = self.adb('shell','dumpsys','trust')
        if not re.search(r'\(current\):[^\n]*\bdeviceLocked=0\b', trust):
            raise Blocked('Selected device is locked or lock state is unknown')
        home = self.adb('shell','cmd','package','resolve-activity','--brief','-a','android.intent.action.MAIN','-c','android.intent.category.HOME')
        match = re.search(r'(?m)^([A-Za-z0-9._]+)/[A-Za-z0-9._$]+\s*$',home)
        windows = self.adb('shell','dumpsys','window')
        focused = re.search(r'mCurrentFocus=Window\{[^\n]*\bu\d+\s+([A-Za-z0-9._]+)/',windows)
        if not match or not focused or focused[1] != match[1]:
            raise Blocked('Device is in use: leave the selected phone on its home screen')
        # No automatic APK install, uninstall, permission grant or library import.
        launch = self.target.get('launch')
        if not isinstance(launch,list) or not launch or not all(isinstance(s,str) for s in launch):
            raise Blocked('Android launch intent must be explicitly configured for this fork')
        self.adb('shell','am','start',*launch)
        self.started = True
        self.wait(1)
        self.foreground()
        self.start = None

    def capture(self):
        self.check()
        self.foreground()
        raw = self.adb('exec-out','screencap','-p',binary=True)
        self.foreground()
        with Image.open(io.BytesIO(raw)) as frame:
            frame.load()
            return frame.convert('RGB')

    def pointer(self, phase, x, y, finger=0):
        self.foreground()
        if finger:
            raise Blocked('ADB shell input cannot provide simultaneous fingers')
        if phase == 'down':
            self.start = (x,y,time.monotonic())
        elif phase == 'up':
            if self.start is None:
                raise ValueError('Pointer release without press')
            ax,ay,began = self.start
            milliseconds = max(1,min(10000,int((time.monotonic()-began)*1000)))
            self.adb('shell','input','swipe',str(int(ax)),str(int(ay)),str(int(x)),str(int(y)),str(milliseconds))
            self.start = None

    def key(self,key):
        self.foreground()
        code = {'return':'66','backspace':'67','escape':'4'}.get(key)
        if code is None:
            raise Blocked('Unsupported ADB key')
        self.adb('shell','input','keyevent',code)

    def close(self):
        if getattr(self,'started',False):
            self.adb('shell','am','force-stop',self.package)


class JsonDriver(Adapter):
    """Explicit local bridge for other emulators; never infer a command from a scene."""
    def launch(self):
        if not self.target.get('allowDriver'):
            raise Blocked('A custom driver requires explicit allowDriver authorization')
        command = self.target.get('driver')
        if not isinstance(command,list) or not command or not all(isinstance(s,str) for s in command):
            raise ValueError('driver must be an explicit argv array')
        self.logs = [(self.directory/'driver.stderr.log').open('xb')]
        self.process = subprocess.Popen(command, cwd=self.directory, stdin=subprocess.PIPE, stdout=subprocess.PIPE,
                                        stderr=self.logs[0], text=True, encoding='utf-8', bufsize=1)
        self.replies = queue.Queue()
        def reader():
            try:
                for line in self.process.stdout:
                    if len(line) > 64*1024*1024:
                        self.replies.put(ValueError('Driver response exceeds limit'))
                        return
                    self.replies.put(json.loads(line))
            except Exception as error:
                self.replies.put(error)
            finally:
                self.replies.put(Exited('Driver output closed'))
        self.reader_thread=threading.Thread(target=reader, daemon=True)
        self.reader_thread.start()
        hello = self.call('hello', protocol='emulator-test-driver-v1')
        self.capabilities = {**Adapter.capabilities, **hello.get('capabilities',{})}
        self.capture_space = hello.get('captureSpace','unknown')
        self.call('launch', app=str(self.app), options=self.options)

    def call(self, operation, **values):
        self.check()
        self.process.stdin.write(json.dumps({'operation':operation,**values})+'\n')
        self.process.stdin.flush()
        try:
            reply = self.replies.get(timeout=max(.01,min(10,self.deadline-time.monotonic())))
        except queue.Empty:
            raise Blocked('Driver response timed out')
        if isinstance(reply,Exception):
            raise reply
        if reply.get('ok') is not True:
            raise Blocked('Driver rejected operation: '+str(reply.get('error','unknown')))
        return reply

    def capture(self):
        reply = self.call('capture')
        raw = base64.b64decode(reply['pngBase64'],validate=True)
        with Image.open(io.BytesIO(raw)) as frame:
            frame.load()
            return frame.convert('RGB')

    def pointer(self,phase,x,y,finger=0):
        self.call('pointer',phase=phase,x=x,y=y,finger=finger)

    def key(self,key):
        self.call('key',key=key)

    def gamepad(self,data):
        self.call('gamepad',data=data)

    def close(self):
        # Windows venv launchers can leave a child holding the log if killed first.
        if self.process is not None and self.process.poll() is None:
            try:
                self.process.stdin.close()
                self.process.wait(timeout=3)
            except (OSError, subprocess.TimeoutExpired):
                pass
        super().close()
        if getattr(self,'reader_thread',None):
            self.reader_thread.join(timeout=3)
        if self.process is not None:
            for stream in (self.process.stdin,self.process.stdout):
                if stream is not None:
                    stream.close()


ADAPTERS = {'diagnostic':Diagnostic, 'desktop-window':DesktopWindow,
            'android-adb':AndroidAdb, 'json-driver':JsonDriver}
