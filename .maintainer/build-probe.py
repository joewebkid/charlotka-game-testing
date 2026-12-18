"""Rebuild the original probe with an existing developer SDK, never distribute that SDK."""
import argparse
from pathlib import Path
import subprocess
import os

p=argparse.ArgumentParser()
p.add_argument('--project',type=Path,required=True)
a=p.parse_args()
root=Path(__file__).resolve().parents[1]/'skills/charlotka-game-testing'
tools=a.project.resolve()/'tests'
clang=tools/'llvm/bin'/('clang.exe' if os.name=='nt' else 'clang')
command=[str(clang),'--target=arm-apple-ios','-miphoneos-version-min=2.0','-arch','armv6',
         '-nodefaultlibs','-fno-stack-protector','-B'+str(tools/'common-3.0.sdk/usr/bin'),
         '--sysroot='+str(tools/'common-3.0.sdk'),'-lSystem','-framework','Foundation','-framework','UIKit',
         '-Wl,-undefined,dynamic_lookup',str(root/'fixtures/ui-probe.m'),'-o',str(root/'fixtures/UIProbe.app/UIProbe')]
subprocess.run(command,check=True)
