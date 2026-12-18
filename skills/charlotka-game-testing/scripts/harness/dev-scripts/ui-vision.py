"""Offline OCR observations and log diagnostics shared by discovery and route verification."""
import atexit
import json
from pathlib import Path
import queue
import re
import subprocess
import threading
import time
from difflib import SequenceMatcher
from PIL import Image, ImageChops, ImageStat


_WORKERS = {}
_WORKER_LOCK = threading.Lock()


class _OcrWorker:
    """Persistent PowerShell WinRT OCR worker (avoids cold-starting PS/WinRT per frame)."""

    def __init__(self, language):
        self.language = language
        self.process = None
        self._lines = queue.Queue()
        self._reader = None

    def _start(self, timeout):
        self.close()
        script = str(Path(__file__).with_name('windows-ocr.ps1'))
        self.process = subprocess.Popen(
            ['powershell.exe', '-NoProfile', '-ExecutionPolicy', 'RemoteSigned',
             '-File', script, '-Language', self.language, '-Worker'],
            stdin=subprocess.PIPE, stdout=subprocess.PIPE, stderr=subprocess.PIPE,
            encoding='utf-8', errors='replace', bufsize=1,
            creationflags=getattr(subprocess, 'CREATE_NO_WINDOW', 0),
        )
        self._lines = queue.Queue()

        def _pump():
            try:
                for raw in self.process.stdout:
                    self._lines.put(raw.rstrip('\r\n'))
            except Exception:
                pass
            finally:
                self._lines.put(None)

        self._reader = threading.Thread(target=_pump, daemon=True)
        self._reader.start()
        try:
            ready = self._lines.get(timeout=min(20.0, max(1.0, timeout)))
        except queue.Empty as exc:
            self.close()
            raise TimeoutError('Windows OCR worker startup timed out') from exc
        if ready != 'READY':
            err = ''
            if self.process and self.process.stderr:
                try:
                    err = self.process.stderr.read()[-2000:]
                except Exception:
                    pass
            self.close()
            raise OSError('Windows OCR worker failed to start: ' + err)

    def recognize(self, image_path, timeout):
        if self.process is None or self.process.poll() is not None:
            self._start(timeout)
        try:
            self.process.stdin.write(str(image_path) + '\n')
            self.process.stdin.flush()
            raw = self._lines.get(timeout=min(20.0, max(0.5, timeout)))
        except queue.Empty as exc:
            self.close()
            raise TimeoutError('Windows OCR worker request timed out') from exc
        except OSError:
            self._start(timeout)
            self.process.stdin.write(str(image_path) + '\n')
            self.process.stdin.flush()
            raw = self._lines.get(timeout=min(20.0, max(0.5, timeout)))
        if raw is None:
            self.close()
            raise OSError('Windows OCR worker exited unexpectedly')
        payload = json.loads(raw)
        if 'error' in payload:
            raise OSError('Windows OCR failed: ' + str(payload['error']))
        return payload

    def close(self):
        proc = self.process
        self.process = None
        if proc is not None:
            try:
                if proc.stdin and not proc.stdin.closed:
                    proc.stdin.write('QUIT\n')
                    proc.stdin.flush()
                    proc.stdin.close()
            except Exception:
                pass
            try:
                proc.wait(timeout=1.5)
            except Exception:
                try:
                    proc.kill()
                except Exception:
                    pass


def close_workers():
    with _WORKER_LOCK:
        for worker in list(_WORKERS.values()):
            worker.close()
        _WORKERS.clear()


atexit.register(close_workers)


def _get_worker(language):
    with _WORKER_LOCK:
        worker = _WORKERS.get(language)
        if worker is None:
            worker = _OcrWorker(language)
            _WORKERS[language] = worker
        return worker


def normalize(text):
    return ' '.join(re.findall(r'[^\W_]+', text.casefold())).replace('0k', 'ok')


def signature(lines):
    return sorted({normalize(line['text']).replace(' ', '') for line in lines if len(normalize(line['text'])) >= 2})


def same_label(left, right):
    a, b = normalize(left).replace(' ', ''), normalize(right).replace(' ', '')
    return a == b if min(len(a), len(b)) <= 4 else SequenceMatcher(None, a, b).ratio() >= .88


def near(left, right):
    return abs((left[0] + left[2] - right[0] - right[2]) / 2) <= 14 and abs((left[1] + left[3] - right[1] - right[3]) / 2) <= 8


def stable_lines(previous, current, size):
    stable = [line for line in current if any(near(line['box'], other['box']) and same_label(line['text'], other['text']) for other in previous)]
    stable = [line for line in stable if len(normalize(line['text'])) >= 2 and line['box'][3] - line['box'][1] <= size[1] * .07]
    if not stable:
        return []
    column = max(([other for other in stable if abs((other['box'][0] + other['box'][2] - line['box'][0] - line['box'][2]) / 2) < size[0] * .07] for line in stable), key=len)
    return column if len(column) >= 3 else stable


def anchors_match(expected, found):
    return all(any(near(anchor['box'], line['box']) and same_label(anchor['text'], line['text']) for line in found) for anchor in expected)


def frame_mean_luma(frame):
    gray = frame.convert('L').resize((64, 64))
    return ImageStat.Stat(gray).mean[0]


def frame_visual_diff(left, right):
    if left is None or right is None:
        return 255.0
    a = left.convert('RGB').resize((64, 64))
    b = right.convert('RGB').resize((64, 64))
    diff = ImageChops.difference(a, b)
    means = ImageStat.Stat(diff).mean
    return sum(means) / len(means)


_OCR_SEQ = 0


def read(frame, directory, deadline, language='en-US'):
    global _OCR_SEQ
    remaining = deadline - time.monotonic()
    if remaining <= 0:
        raise TimeoutError('OCR deadline expired')
    _OCR_SEQ += 1
    path = Path(directory) / f'ocr-input-{_OCR_SEQ}.png'
    scale = 2
    resample = getattr(getattr(Image, 'Resampling', Image), 'LANCZOS', Image.BICUBIC)
    frame.resize((frame.width * scale, frame.height * scale), resample=resample).save(path)
    old_path = Path(directory) / f'ocr-input-{_OCR_SEQ - 4}.png'
    try:
        if old_path.exists():
            old_path.unlink()
    except OSError:
        pass
    result = _get_worker(language).recognize(path, remaining)
    lines = []
    for line in result['lines']:
        if not line['words']:
            continue
        boxes = [word['box'] for word in line['words']]
        box = [min(b[0] for b in boxes), min(b[1] for b in boxes),
               max(b[0] + b[2] for b in boxes), max(b[1] + b[3] for b in boxes)]
        lines.append({'text': line['text'], 'box': [round(value / scale) for value in box]})
    if time.monotonic() >= deadline:
        raise TimeoutError('OCR completed after deadline')
    return lines


def candidates(lines, size):
    items = []
    for line in lines:
        label = normalize(line['text'])
        if not label or len(label) > 55 or not any(c.isalpha() for c in label):
            continue
        if re.search(r'\b(delete|erase|purchase|buy|quit|exit|login|share|store)\b', label) or label.replace(' ', '') in {'moregames', 'openfeint'}:
            continue
        left, top, right, bottom = line['box']
        x, y = round((left + right) / 2), round((top + bottom) / 2)
        if not (0 <= x < size[0] and 0 <= y < size[1]):
            continue
        priority = 0
        compact = label.replace(' ', '')
        if any(word in compact for word in ('continue', 'resume', 'start', 'new', 'skip')) or label in {'ok', 'yes', 'next', 'play'}:
            priority += 100
        if label == 'touch':
            priority += 80
        if re.search(r'\b(back|cancel|no)\b', label):
            priority -= 30
        if len(label.split()) > 5 or line['text'].endswith('?'):
            priority -= 60
        items.append({'label': label, 'text': line['text'], 'box': line['box'], 'at': [x, y],
                      'priority': priority, 'source': 'ocr', 'confirmed': False})
    return sorted(items, key=lambda item: (-item['priority'], item['at'][1], item['at'][0]))


def merge_candidates(lines, size):
    merged = []
    for candidate in candidates(lines, size):
        if not any(near(candidate['box'], other['box']) for other in merged):
            merged.append(candidate)
    return merged


def classify_emulator_log(text):
    """Classify emulator stdout/stderr into structured failure categories."""
    if not text:
        return {'category': 'none', 'missing_symbols': [], 'summary': None}
    missing = sorted(set(re.findall(
        r'(?:unimplemented function|missing (?:symbol|import)|unresolved symbol)\s+(_[A-Za-z0-9_$]+)',
        text,
        re.IGNORECASE,
    )))
    if missing:
        return {
            'category': 'missing_symbol',
            'missing_symbols': missing,
            'summary': 'Missing host symbols: ' + ', '.join(missing[:8]),
        }
    patterns = [
        ('invalid_ipa', r'(Could not open IPA archive:[^\r\n]+|invalid Zip archive[^\r\n]*)'),
        ('dynarmic_trap', r'(ARM_UnpredictableInstruction|UndefinedInstruction|Dynarmic[^\r\n]*exception)'),
        ('rust_panic', r'(panicked at [^\r\n]+|overflow when adding duration to [^\r\n]+)'),
        ('guest_abort', r'(Guest called abort\(\)|SIGABRT|terminating with uncaught exception)'),
        ('objc_unrecognized_selector', r'(unrecognized selector sent to [^\r\n]+)'),
        ('fs_access_denied', r'(remove\([^\r\n]+failed: AccessDenied)'),
        ('dns_failed', r'(CFHost: DNS lookup for [^\r\n]+failed[^\r\n]*)'),
        ('system_alert', r'(UIAlertView[^\r\n]*show|system dialog)'),
        ('gles_error', r'(GL_INVALID_[A-Z_]+|TEXTURE_2D[^\r\n]*(?:error|panic|assert))'),
    ]
    for category, pattern in patterns:
        match = re.search(pattern, text, re.IGNORECASE)
        if match:
            return {
                'category': category,
                'missing_symbols': [],
                'summary': match.group(0).strip()[:200],
            }
    return {'category': 'unknown', 'missing_symbols': [], 'summary': None}
