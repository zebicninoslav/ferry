"""File tools on the second ring: compress, resize, rotate, merge, split, strip metadata, read text (OCR).

A tool either works on each file on its own, or (merge) on all of them together.
"""
import re
import shutil
import tempfile
from dataclasses import dataclass, field
from pathlib import Path

from .convert import _ffmpeg, _magick, _pages_to_images, _readable_image, category, extension
from .runner import ConversionError, Job, stem_of, unique_path, which


@dataclass
class Tool:
    id: str
    label: str
    kinds: tuple           # categories it accepts
    run: object            # (job, path, folder) -> [paths], or (job, paths, folder) when together=True
    needs: tuple = ()
    together: bool = False  # takes all files at once (merging)
    min_files: int = 1

    def missing(self):
        return [n.split('|')[0] for n in self.needs if not which(*n.split('|'))]


def _out(src, folder, suffix, ext=None):
    ext = ext or extension(src)
    return unique_path(Path(folder) / f'{stem_of(src)} {suffix}.{ext}')


# --------------------------------------------------------------------------- compress

def compress(job, src, folder):
    cat = category(src)
    if cat == 'image':
        ext = extension(src)
        if ext in ('jpg', 'jpeg', 'webp', 'heic', 'avif', 'png', 'tif', 'tiff', 'bmp'):
            out_ext = {'tif': 'jpg', 'tiff': 'jpg', 'bmp': 'jpg', 'heic': 'jpg', 'avif': 'avif'}.get(ext, ext)
            out = _out(src, folder, '(compressed)', out_ext)
            tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
            try:
                source = _readable_image(job, src, tmp) + '[0]'
                cmd = [_magick(), source, '-auto-orient', '-strip', '-resize', '2560x2560>']
                if out_ext == 'png':
                    cmd += ['-define', 'png:compression-level=9', '-define', 'png:compression-filter=5']
                    if which('pngquant'):
                        cmd.append(tmp / 'q.png')
                        job.run(cmd, timeout=300)
                        job.run(['pngquant', '--quality=65-85', '--speed', '3', '--force', '--output', out, tmp / 'q.png'], timeout=300)
                        return [out]
                else:
                    cmd += ['-quality', '72']
                cmd.append(out)
                job.run(cmd, timeout=300)
            finally:
                shutil.rmtree(tmp, ignore_errors=True)
            return [_keep_smaller(src, out)]
    if cat == 'video':
        out = _out(src, folder, '(compressed)', 'mp4')
        _ffmpeg(job, src, str(out), ['-map', '0:v:0', '-map', '0:a?', '-vf', "scale='min(1920,iw)':-2", '-c:v', 'libx264', '-preset', 'slow', '-crf', '28',
                                     '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '128k', '-movflags', '+faststart'])
        return [_keep_smaller(src, out)]
    if cat == 'audio':
        out = _out(src, folder, '(compressed)', 'mp3')
        _ffmpeg(job, src, str(out), ['-vn', '-map', '0:a:0', '-c:a', 'libmp3lame', '-b:a', '128k'])
        return [_keep_smaller(src, out)]
    if cat == 'pdf':
        out = _out(src, folder, '(compressed)')
        if which('gs'):
            job.run(['gs', '-sDEVICE=pdfwrite', '-dCompatibilityLevel=1.6', '-dPDFSETTINGS=/ebook', '-dNOPAUSE', '-dQUIET', '-dBATCH', f'-sOutputFile={out}', src], timeout=1800)
        else:
            job.run(['qpdf', '--compress-streams=y', '--recompress-flate', '--compression-level=9', '--object-streams=generate', src, out], timeout=1800)
        return [_keep_smaller(src, out)]
    raise ConversionError('This file type cannot be compressed')


def _keep_smaller(src, out):
    """A 'compressed' file bigger than the original helps nobody."""
    if Path(out).stat().st_size >= Path(src).stat().st_size:
        Path(out).unlink()
        raise ConversionError('Already as small as it gets: the result was not smaller')
    return out


# --------------------------------------------------------------------------- images

def resize_half(job, src, folder):
    out = _out(src, folder, '(50%)')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        job.run([_magick(), _readable_image(job, src, tmp), '-auto-orient', '-resize', '50%', out], timeout=300)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return [out]


def resize_web(job, src, folder):
    out = _out(src, folder, '(1920px)')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        job.run([_magick(), _readable_image(job, src, tmp), '-auto-orient', '-resize', '1920x1920>', out], timeout=300)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    return [out]


def _rotate(degrees):
    def run(job, src, folder):
        cat = category(src)
        out = _out(src, folder, '(rotated)')
        if cat == 'image':
            job.run([_magick(), src, '-auto-orient', '-rotate', str(degrees), out], timeout=300)
        elif cat == 'video':
            transpose = 'transpose=1' if degrees == 90 else 'transpose=2'
            _ffmpeg(job, src, str(out), ['-vf', transpose, '-c:a', 'copy', '-c:v', 'libx264', '-crf', '18', '-pix_fmt', 'yuv420p'])
        elif cat == 'pdf':
            job.run(['qpdf', src, f'--rotate={"+90" if degrees == 90 else "-90"}', '--', out], timeout=600)
        return [out]
    return run


# --------------------------------------------------------------------------- metadata

def strip_metadata(job, src, folder):
    cat = category(src)
    out = _out(src, folder, '(clean)')
    if cat == 'image':
        if which('exiftool'):
            job.run(['exiftool', '-all=', '-tagsfromfile', '@', '-Orientation', '-o', out, src], timeout=120)
        else:
            job.run([_magick(), src, '-auto-orient', '-strip', out], timeout=300)
    elif cat in ('video', 'audio'):
        _ffmpeg(job, src, str(out), ['-map', '0', '-map_metadata', '-1', '-map_chapters', '-1', '-c', 'copy'])
    elif cat == 'pdf':
        if which('exiftool'):
            job.run(['exiftool', '-all:all=', '-o', out, src], timeout=120)
        else:
            _pdf_strip_qpdf(job, src, out)
    else:
        raise ConversionError('No metadata tool for this file type')
    return [out]


def _pdf_strip_qpdf(job, src, out):
    """Drops the document info (title, author, software…) and XMP metadata with qpdf's JSON round trip.

    Only the references are removed; qpdf writes just the objects still reachable, so the
    old values do not stay hidden in the file.
    """
    import json
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        dump = tmp / 'in.json'
        job.run(['qpdf', '--json-output', '--decode-level=none', '--json-stream-data=inline', src, dump], timeout=600)
        data = json.loads(dump.read_text())
        objects = data['qpdf'][1]
        trailer = objects['trailer']['value']
        trailer.pop('/Info', None)
        root = objects.get('obj:' + trailer['/Root'], {}).get('value')
        if isinstance(root, dict):
            root.pop('/Metadata', None)
        dump.write_text(json.dumps(data))
        job.run(['qpdf', '--json-input', dump, out], timeout=600)
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


_qpdf_opts = {}


def _qpdf_has(opt):
    if opt not in _qpdf_opts:
        try:
            Job().run(['qpdf', f'--help={opt}'], timeout=10)
            _qpdf_opts[opt] = True
        except ConversionError:
            _qpdf_opts[opt] = False
    return _qpdf_opts[opt]


# --------------------------------------------------------------------------- PDF

def split_pdf(job, src, folder):
    outdir = unique_path(Path(folder) / f'{stem_of(src)} (pages)')
    outdir.mkdir()
    job.run(['qpdf', '--split-pages', src, outdir / f'{stem_of(src)}-%d.pdf'], timeout=1800)
    return [outdir]


def pdf_pages_png(job, src, folder):
    return _pages_to_images(job, src, 'png', folder, stem_of(src), dpi=150)


def merge(job, paths, folder):
    """PDFs into one PDF, images into one PDF, videos into one MP4, audio into one MP3, in the given order."""
    cats = {category(p) for p in paths}
    first = Path(paths[0])
    name = f'{stem_of(first)} (merged)'
    if cats <= {'pdf', 'image'}:
        out = unique_path(Path(folder) / f'{name}.pdf')
        tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
        try:
            pdfs = []
            for i, p in enumerate(paths):
                job.check()
                job.report(i / len(paths))
                if category(p) == 'pdf':
                    pdfs.append(p)
                else:
                    page = tmp / f'{i:04d}.pdf'
                    from .convert import image_to
                    made = image_to(job, p, 'pdf', str(tmp))[0]
                    Path(made).rename(page)
                    pdfs.append(str(page))
            job.run(['qpdf', '--empty', '--pages', *pdfs, '--', out], timeout=1800)
        finally:
            shutil.rmtree(tmp, ignore_errors=True)
        return [out]
    if cats == {'video'} or cats == {'audio'}:
        video = cats == {'video'}
        out = unique_path(Path(folder) / f'{name}.{"mp4" if video else "mp3"}')
        exe = which('ffmpeg')
        inputs = []
        for p in paths:
            inputs += ['-i', p]
        n = len(paths)
        if video:
            # Same size for every clip (the first one's), so clips from different cameras join cleanly.
            probe = Job().run(['ffprobe', '-v', 'error', '-select_streams', 'v:0', '-show_entries', 'stream=width,height', '-of', 'csv=p=0', paths[0]], timeout=30).strip()
            w, h = (int(x) for x in probe.split(',')[:2])
            w, h = w - w % 2, h - h % 2
            parts = ''.join(f'[{i}:v:0]scale={w}:{h}:force_original_aspect_ratio=decrease,pad={w}:{h}:(ow-iw)/2:(oh-ih)/2,setsar=1,fps=30[v{i}];'
                            f'[{i}:a:0]aresample=44100,aformat=channel_layouts=stereo[a{i}];' for i in range(n))
            joined = ''.join(f'[v{i}][a{i}]' for i in range(n))
            flt = f'{parts}{joined}concat=n={n}:v=1:a=1[v][a]'
            args = ['-filter_complex', flt, '-map', '[v]', '-map', '[a]', '-c:v', 'libx264', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart']
        else:
            flt = ''.join(f'[{i}:a:0]' for i in range(n)) + f'concat=n={n}:v=0:a=1[a]'
            args = ['-filter_complex', flt, '-map', '[a]', '-c:a', 'libmp3lame', '-q:a', '2']
        total = sum(filter(None, (_duration_safe(p) for p in paths))) or None

        def on_line(line):
            if total and line.startswith('out_time_us='):
                try:
                    job.report(int(line.split('=')[1]) / 1e6 / total)
                except ValueError:
                    pass

        job.run([exe, '-hide_banner', '-nostdin', '-y', *inputs, *args, '-progress', 'pipe:1', '-nostats', out], timeout=6 * 3600, on_line=on_line)
        return [out]
    raise ConversionError('Merge works on PDFs and images, on videos, or on audio files')


def _duration_safe(p):
    from .convert import _duration
    return _duration(p)


# --------------------------------------------------------------------------- OCR

def ocr(job, src, folder):
    """Reads the text in an image or a scanned PDF into a .txt file."""
    out = unique_path(Path(folder) / f'{stem_of(src)} (text).txt')
    langs = _ocr_langs()
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        images = []
        if category(src) == 'pdf':
            job.run(['pdftoppm', '-r', '300', '-png', src, tmp / 'p'], timeout=1800)
            images = sorted(tmp.glob('p*.png'), key=lambda p: int(re.findall(r'\d+', p.stem)[-1]))
        else:
            png = tmp / 'img.png'
            job.run([_magick(), _readable_image(job, src, tmp) + '[0]', '-auto-orient', png], timeout=300)
            images = [png]
        texts = []
        for i, img in enumerate(images):
            job.check()
            job.report(i / len(images))
            texts.append(job.run(['tesseract', img, '-', '-l', langs], timeout=600))
        out.write_text('\n\f'.join(t.strip() for t in texts) + '\n', encoding='utf-8')
    finally:
        shutil.rmtree(tmp, ignore_errors=True)
    if not out.read_text(encoding='utf-8').strip():
        out.unlink()
        raise ConversionError('No text found')
    return [out]


def _ocr_langs():
    """English plus Serbian (Latin and Cyrillic) when those language packs are installed."""
    try:
        have = set(Job().run(['tesseract', '--list-langs'], timeout=10).split()[1:])
    except ConversionError:
        return 'eng'
    wanted = [l for l in ('eng', 'srp_latn', 'srp', 'hrv', 'bos') if l in have]
    return '+'.join(wanted) or 'eng'


# --------------------------------------------------------------------------- registry

IM = 'magick|convert'

TOOLS = [
    Tool('compress', 'Compress', ('image', 'video', 'audio', 'pdf'), compress),
    Tool('merge', 'Merge', ('pdf', 'image', 'video', 'audio'), merge, ('qpdf|ffmpeg',), together=True, min_files=2),
    Tool('resize-web', 'Resize 1920px', ('image',), resize_web, (IM,)),
    Tool('resize-half', 'Resize 50%', ('image',), resize_half, (IM,)),
    Tool('rotate-right', 'Rotate right', ('image', 'video', 'pdf'), _rotate(90)),
    Tool('rotate-left', 'Rotate left', ('image', 'video', 'pdf'), _rotate(-90)),
    Tool('split', 'Split pages', ('pdf',), split_pdf, ('qpdf',)),
    Tool('pages', 'Pages to PNG', ('pdf',), pdf_pages_png, ('pdftoppm',)),
    Tool('strip', 'Remove metadata', ('image', 'video', 'audio', 'pdf'), strip_metadata),
    Tool('ocr', 'Read text (OCR)', ('image', 'pdf'), ocr, ('tesseract', 'pdftoppm', IM)),
]

NEEDS_BY_KIND = {'image': (IM,), 'video': ('ffmpeg',), 'audio': ('ffmpeg',), 'pdf': ('qpdf',)}


def tools_for(paths):
    kinds = {category(p) for p in paths}
    if None in kinds or 'folder' in kinds:
        return []
    out = []
    for t in TOOLS:
        if not kinds <= set(t.kinds) or len(paths) < t.min_files:
            continue
        if t.id == 'merge' and not (kinds <= {'pdf', 'image'} or kinds == {'video'} or kinds == {'audio'}):
            continue
        needs = set(t.needs)
        for k in kinds:
            needs.update(NEEDS_BY_KIND.get(k, ()))
        out.append(Tool(t.id, t.label, t.kinds, t.run, tuple(sorted(needs)), t.together, t.min_files))
    return out
