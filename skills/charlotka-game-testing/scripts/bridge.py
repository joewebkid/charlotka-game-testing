"""Connect recording/exploration to the neutral adapter interface. MPL-2.0."""
import json
from pathlib import Path
import time

from adapters import ADAPTERS
from emutest import identity
from runtimes import stage


class LegacyDesktop:
    def __init__(self,args,mapping,directory,deadline,runner):
        target=json.loads(args.target.read_text(encoding='utf-8-sig'))
        # The existing controller owns this already-created run directory.
        stage(target,directory/'adapter-runtime',args.sandbox)
        self.size=tuple(mapping.data['window'][key] for key in ('width','height'))
        self.backend=ADAPTERS[target['adapter']](target,directory/'adapter-runtime',args.app,
            mapping.data.get('options',[]),max(.01,deadline-time.monotonic()))
        self.backend.launch()
        self.process=self.backend.process
        self.identity=identity(args.app)
        self.identity.update(exe_sha256=target.get('exeSha256'),adapter=target['adapter'],
                             capture_space=self.backend.capture_space,mode=target.get('mode','custom'),
                             capabilities=self.backend.capabilities)
        outer=self
        class Proxy(runner.Replay):
            def __init__(self):
                self.process=outer.process
                self.directory=directory
                self.deadline=deadline
                self.size=outer.size
                self.rotation=mapping.data.get('capture_rotation',0)
                self.last_frame=None
            def check(self,when,reason):
                outer.backend.check()
                if time.monotonic() >= min(when,self.deadline):
                    raise TimeoutError(reason)
            def frame(self,when):
                self.check(when,'Frame observation timed out')
                result=outer.backend.capture()
                self.last_frame=result.rotate(-self.rotation,expand=True) if self.rotation else result
                return self.last_frame
            def event(self,event):
                data=event['data']
                if event['channel']=='pointer':
                    if data.get('finger',0): outer.backend.require('multitouch')
                    outer.backend.pointer(data['phase'],data['x'],data['y'],data.get('finger',0))
                else:
                    outer.backend.require('gamepad')
                    outer.backend.gamepad(data)
            def act(self,step,defaults):
                action=step['action']
                if action not in runner.INPUT_ACTIONS: return
                if action=='events':
                    start=time.monotonic()
                    for event in step['events']:
                        outer.backend.wait(max(0,event['at_ms']/1000-(time.monotonic()-start)))
                        self.event(event)
                    return
                if action=='type':
                    if target['adapter']!='diagnostic':
                        raise ValueError('This adapter does not provide direct text injection')
                    outer.backend.submit('pointer.json',{'phase':'text','x':0,'y':0,'text':step['text']})
                    return
                translated={'action':action,'settleSeconds':0}
                if action=='tap': translated.update(at=step['at'],holdSeconds=step.get('press_ms',defaults.get('press_ms',150))/1000)
                if action=='swipe': translated.update({'from':step['from_xy'],'to':step['to_xy'],'seconds':step.get('duration_ms',defaults.get('duration_ms',500))/1000})
                if action=='key': translated['key']={14:'backspace',28:'return'}[step['scancode']]
                outer.backend.perform(translated)
        self.replay=Proxy()

    def frame(self,deadline): return self.replay.frame(deadline)
    def act(self,step): self.replay.act(step,{})
    def event(self,event): self.replay.event(event)
    def check(self,deadline): self.replay.check(deadline,'Total timeout')
    def close(self): self.backend.close()


def make_legacy(args,mapping,directory,deadline,runner):
    return LegacyDesktop(args,mapping,directory,deadline,runner)
