"""Runs every conversion on every sample file and checks what comes out.

    tests/make_samples.sh && python3 tests/test_convert.py
"""
import shutil
import subprocess
import sys
import tempfile
import time
from concurrent.futures import ThreadPoolExecutor
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ferry.convert import ConversionError, targets_for  # noqa: E402
from ferry.runner import Job  # noqa: E402

SAMPLES = Path(sys.argv[1] if len(sys.argv) > 1 else '/tmp/ferry-samples')

# What `file --mime-type` should say about each kind of result.
MIME = {
    'jpg': 'image/jpeg', 'png': 'image/png', 'webp': 'image/webp', 'heic': 'image/hei', 'avif': 'image/avif',
    'tiff': 'image/tiff', 'bmp': 'image/', 'gif': 'image/gif', 'ico': 'image/vnd.microsoft.icon', 'pdf': 'application/pdf',
    'svg': 'image/svg', 'mp4': 'video/mp4', 'mov': 'video/quicktime', 'mkv': 'video/x-matroska', 'webm': 'video/webm',
    'avi': 'video/x-msvideo', 'wmv': 'video/x-ms-asf', 'mp3': 'audio/mpeg', 'm4a': 'audio/', 'wav': 'audio/', 'flac': 'audio/flac',
    'ogg': 'audio/ogg', 'opus': 'audio/ogg', 'aiff': 'audio/', 'wma': 'video/x-ms-asf',
    'docx': 'officedocument.wordprocessingml', 'odt': 'opendocument.text', 'rtf': 'text/rtf', 'md': 'text/', 'txt': 'text/',
    'html': 'text/html', 'epub': 'application/epub', 'pptx': 'officedocument.presentationml', 'odp': 'opendocument.presentation',
    'xlsx': 'officedocument.spreadsheetml', 'ods': 'opendocument.spreadsheet', 'csv': 'text/', 'tsv': 'text/',
    'srt': 'text/', 'vtt': 'text/', 'zip': 'application/zip', 'tar': 'application/x-tar', 'tar.gz': 'application/gzip',
}
# A few formats `file` reports in more than one way.
ALT = {'docx': ['application/zip', 'application/octet-stream'], 'xlsx': ['application/zip', 'application/octet-stream'], 'pptx': ['application/zip', 'application/octet-stream'],
       'wav': ['audio/x-wav'], 'aiff': ['audio/x-aiff'], 'm4a': ['video/mp4'], 'opus': ['audio/x-opus'], 'md': ['application/'], 'csv': ['application/csv'],
       'heic': ['application/octet-stream'], 'avif': ['application/octet-stream'], 'svg': ['text/xml'], 'srt': ['application/x-subrip'], 'vtt': ['text/vtt']}


def mime(p):
    return subprocess.run(['file', '--mime-type', '-b', str(p)], capture_output=True, text=True).stdout.strip()


def check_output(path, ext):
    paths = [path]
    if Path(path).is_dir():
        if ext == 'extract':
            return any(Path(path).rglob('*'))
        paths = sorted(Path(path).iterdir())
        if len(paths) < 2:
            return False
    if ext == 'extract':
        return Path(path).exists() and Path(path).stat().st_size > 0
    for p in paths:
        if Path(p).stat().st_size == 0:
            return False
        m = mime(p)
        want = [MIME[ext]] + ALT.get(ext, [])
        if not any(w in m for w in want):
            print(f'      {Path(p).name}: mime {m}')
            return False
    return True


def run_one(sample, target):
    out = Path(tempfile.mkdtemp(prefix='ferry-test-'))
    t0 = time.time()
    try:
        made = target.run(Job(), str(sample), str(out))
        ok = all(check_output(m, target.ext) for m in made)
        return ok, f'{time.time() - t0:4.1f}s', made
    except ConversionError as e:
        return False, str(e)[:120], []


def main():
    samples = sorted(p for p in SAMPLES.iterdir())
    results = []
    jobs = []
    for s in samples:
        for t in targets_for(s):
            if not t.available():
                results.append((s.name, t.label, 'skip', 'needs ' + ', '.join(t.missing())))
                continue
            jobs.append((s, t))
    with ThreadPoolExecutor(max_workers=4) as pool:
        futures = [(s, t, pool.submit(run_one, s, t)) for s, t in jobs]
        for s, t, f in futures:
            ok, info, _ = f.result()
            results.append((s.name, t.label, 'ok' if ok else 'FAIL', info))
    fails = [r for r in results if r[2] == 'FAIL']
    skips = [r for r in results if r[2] == 'skip']
    for r in results:
        if r[2] != 'ok':
            print(f'{r[2]:5} {r[0]:20} -> {r[1]:10} {r[3]}')
    print(f'\n{len(results) - len(fails) - len(skips)} passed, {len(fails)} failed, {len(skips)} skipped')
    return 1 if fails else 0


if __name__ == '__main__':
    sys.exit(main())
