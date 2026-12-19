"""Silent, wall-clock capture from an owned diagnostic bridge. MPL-2.0."""
from pathlib import Path
import subprocess
import threading
import time
from managed import sha, atomic_json


def encoder():
    try:
        import imageio_ffmpeg
    except ImportError as exc:
        raise RuntimeError('No bundled FFmpeg on this host; check setup and host support') from exc
    # Use the packaged encoder, never a scenario-supplied command.
    folder = Path(imageio_ffmpeg.__file__).parent / 'binaries'
    candidates = [p for p in folder.glob('ffmpeg-*') if p.is_file()]
    if len(candidates) != 1:
        raise RuntimeError('No bundled FFmpeg binary for this host')
    return str(candidates[0])


def shoot(backend, steps, size, out, seconds, fps=30):
    """Run input on its own clock. Capture only the guest surface (no desktop/audio)."""
    if not 0 < seconds <= 90 or not 1 <= fps <= 60:
        raise ValueError('Invalid clip budget')
    path = out / 'gameplay.mp4'
    if path.exists():
        raise FileExistsError(path)
    first = backend.capture()
    if first.size != size or any(n % 2 for n in size):
        raise ValueError('Capture requires matching even dimensions')
    cmd = [encoder(), '-nostdin', '-loglevel', 'error', '-n', '-f', 'rawvideo',
           '-pixel_format', 'rgb24', '-video_size', '%dx%d' % size, '-framerate', str(fps),
           '-i', 'pipe:0', '-an', '-c:v', 'libx264', '-threads', '2', '-preset', 'veryfast',
           '-crf', '16', '-pix_fmt', 'yuv420p', '-movflags', '+faststart', str(path)]
    errors, timeline, actions = [], [], []
    stop = threading.Event()
    start = time.monotonic()
    def inputs():
        try:
            for step in steps:
                if stop.is_set(): return
                actions.append({'id': step['id'], 'at': round(time.monotonic()-start, 4)})
                backend.perform(step)
        except Exception as exc:
            errors.append(exc)
    with (out / 'encoder.log').open('xb') as log:
        proc = subprocess.Popen(cmd, stdin=subprocess.PIPE, stderr=log, stdout=subprocess.DEVNULL)
        thread = threading.Thread(target=inputs, daemon=True)
        sent = 0
        frame = first
        try:
            start = time.monotonic()
            thread.start()
            while sent < round(seconds * fps):
                backend.check()
                if errors: raise errors[0]
                elapsed = time.monotonic()-start
                due = min(round(seconds*fps), int(elapsed * fps)+1)
                if due > sent:
                    if frame.size != size: raise ValueError('Capture geometry changed')
                    pixels = frame.convert('RGB').tobytes()
                    timeline.append([sent, round(elapsed, 4)])
                    while sent < due:
                        proc.stdin.write(pixels)
                        sent += 1
                if sent < round(seconds * fps):
                    backend.wait(max(0, min(.01, sent/fps-(time.monotonic()-start))))
                    frame = backend.capture()
        finally:
            stop.set()
            thread.join(timeout=3)
            try:
                proc.stdin.close()
                proc.wait(timeout=20)
            finally:
                if proc.poll() is None:
                    proc.kill()
                    proc.wait()
        if errors: raise errors[0]
        if thread.is_alive() or len(actions) != len(steps):
            raise TimeoutError('Action sequence exceeds recording budget')
        if proc.returncode or not path.is_file() or not path.stat().st_size:
            raise RuntimeError('Encoding failed; inspect encoder.log')
    result = {'file': path.name, 'sha256': sha(path), 'audio': False,
              'source': backend.capture_space, 'size': list(size), 'encodedFps': fps,
              'frames': sent, 'samples': len(timeline), 'actions': actions,
              'sampling': timeline, 'scope': 'Live samples, repeated to preserve time. Not a game FPS measurement.'}
    atomic_json(out / 'clip.json', result)
    return result
