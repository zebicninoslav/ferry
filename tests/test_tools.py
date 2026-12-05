"""Runs every tool on the sample files (tests/make_samples.sh first)."""
import subprocess
import sys
import tempfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ferry.runner import ConversionError, Job  # noqa: E402
from ferry.tools import tools_for  # noqa: E402

S = Path(sys.argv[1] if len(sys.argv) > 1 else '/tmp/ferry-samples')
fails = 0


def mime(p):
    return subprocess.run(['file', '--mime-type', '-b', str(p)], capture_output=True, text=True).stdout.strip()


def run(paths, tool_id, expect=None, expect_error=None):
    global fails
    paths = [str(S / p) for p in paths]
    tool = next((t for t in tools_for(paths) if t.id == tool_id), None)
    if tool is None:
        print(f'FAIL {tool_id} not offered for {paths}')
        fails += 1
        return
    if tool.missing():
        print(f'skip {tool_id}: needs {tool.missing()}')
        return
    out = Path(tempfile.mkdtemp())
    try:
        made = tool.run(Job(), paths, str(out)) if tool.together else [m for p in paths for m in tool.run(Job(), p, str(out))]
    except ConversionError as e:
        if expect_error and expect_error in str(e):
            print(f'ok   {tool_id:12} {Path(paths[0]).name}: refused as expected ({e})')
            return
        print(f'FAIL {tool_id} {paths}: {e}')
        fails += 1
        return
    info = ', '.join(f'{Path(m).name} [{mime(m)}]' for m in made)
    ok = all(Path(m).exists() for m in made) and (expect is None or all(expect in mime(m) or Path(m).is_dir() for m in made))
    print(f'{"ok  " if ok else "FAIL"} {tool_id:12} {Path(paths[0]).name}: {info}')
    fails += 0 if ok else 1
    return made


run(['photo.png'], 'compress', 'image/png')
run(['photo.jpg'], 'compress', 'image/jpeg')
run(['clip.mp4'], 'compress', 'video/mp4')
run(['transparent.png'], 'compress', 'image/png', expect_error='Already as small')
run(['photo.png'], 'resize-half', 'image/png')
run(['photo.jpg'], 'resize-web', 'image/jpeg')
run(['photo.jpg'], 'rotate-right', 'image/jpeg')
run(['clip.mp4'], 'rotate-left', 'video/mp4')
run(['doc.pdf'], 'rotate-right', 'application/pdf')
run(['doc.pdf'], 'split')
run(['doc.pdf'], 'pages')
run(['photo.jpg'], 'strip', 'image/jpeg')
run(['tone.mp3'], 'strip', 'audio/mpeg')
made = run(['doc.pdf'], 'strip', 'application/pdf')
info = subprocess.run(['pdfinfo', str(made[0])], capture_output=True, text=True).stdout if made else ''
if 'Producer' not in info and 'Creator' not in info:
    print('ok   PDF info removed')
else:
    print('FAIL PDF info removed')
    fails += 1
run(['doc.pdf', 'doc.pdf', 'photo.jpg'], 'merge', 'application/pdf')
run(['clip.mp4', 'clip.webm'], 'merge', 'video/mp4')
run(['tone.mp3', 'tone.wav'], 'merge', 'audio/mpeg')
subprocess.run(['convert', '-size', '900x200', 'xc:white', '-fill', 'black', '-font', 'DejaVu-Sans', '-pointsize', '64', '-annotate', '+40+120', 'Drina river 2026', str(S / 'textimg.png')])
made = run(['textimg.png'], 'ocr', 'text/plain')
text = Path(made[0]).read_text() if made else ''
if 'Drina' in text:
    print('ok   OCR reads the words')
else:
    print(f'FAIL OCR reads the words (got {text.strip()[:60]!r})')
    fails += 1
run(['doc.pdf'], 'ocr', 'text/plain')
offered = [t.id for t in tools_for([str(S / 'photo.png'), str(S / 'tone.mp3')])]
if 'merge' not in offered:
    print('ok   merge not offered for image + audio')
else:
    print('FAIL merge offered for image + audio')
    fails += 1
print('\nALL PASSED' if not fails else f'\n{fails} FAILED')
sys.exit(1 if fails else 0)
