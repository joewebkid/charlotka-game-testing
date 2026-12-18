"""Synthetic JSON-driver fixture. It is not an emulator or a compatibility test."""
import base64
import io
import json
import sys
from PIL import Image, ImageDraw

state='menu'
fault='--fault' in sys.argv
for line in sys.stdin:
    request=json.loads(line)
    op=request['operation']
    response={'ok':True}
    if op=='hello':
        response.update(captureSpace='fixture',capabilities={'capture':True,'pointer':True,'keyboard':True})
    elif op=='launch': state='menu'
    elif op=='pointer' and request['phase']=='up': state='game'
    elif op=='key': state='menu'
    elif op=='capture':
        image=Image.new('RGB',(100,80),(18,24,40))
        draw=ImageDraw.Draw(image)
        draw.rectangle((10,10,89,69),fill=(160,20,20) if fault and state=='game' else ((20,160,40) if state=='game' else (30,60,180)))
        draw.text((20,30),state,fill='white')
        stream=io.BytesIO()
        image.save(stream,format='PNG')
        response['pngBase64']=base64.b64encode(stream.getvalue()).decode('ascii')
    elif op not in ('pointer','gamepad'): response={'ok':False,'error':'unsupported operation'}
    print(json.dumps(response),flush=True)
