"""Every conversion Ferry can do, and the code that does it.

Each conversion is a Target: what it turns a file into, which programs it needs and the
function that does the work. targets_for(path) lists what fits a file; convert() runs one.
Results are saved next to the original, never over it.
"""
import csv
import io
import os
import re
import shutil
import tarfile
import tempfile
import threading
import zipfile
from dataclasses import dataclass, field
from pathlib import Path

from .runner import ConversionError, Job, stem_of, unique_path, which

# --------------------------------------------------------------------------- file types

RAW = {'dng', 'cr2', 'cr3', 'nef', 'arw', 'raf', 'orf', 'rw2', 'pef', 'srw', 'nrw', 'raw', 'rwl', '3fr', 'erf', 'kdc', 'mrw', 'x3f'}
IMAGE = {'jpg', 'jpeg', 'png', 'webp', 'heic', 'heif', 'tif', 'tiff', 'avif', 'bmp', 'gif', 'svg', 'ico', 'jxl', 'tga', 'psd'} | RAW
VIDEO = {'mp4', 'mov', 'mkv', 'webm', 'avi', 'wmv', 'm4v', 'flv', 'mpeg', 'mpg', 'ts', 'mts', 'm2ts', '3gp', 'ogv'}
AUDIO = {'mp3', 'm4a', 'aac', 'wav', 'flac', 'ogg', 'oga', 'opus', 'aiff', 'aif', 'wma', 'amr', 'alac'}
DOCUMENT = {'docx', 'doc', 'odt', 'rtf', 'txt', 'md', 'markdown', 'html', 'htm', 'epub', 'pages'}
PDF = {'pdf'}
PRESENTATION = {'pptx', 'ppt', 'odp', 'key'}
SPREADSHEET = {'xlsx', 'xls', 'ods', 'csv', 'tsv', 'numbers'}
SUBTITLE = {'srt', 'vtt'}
ARCHIVE = {'zip', 'tar', 'tgz', 'gz', 'tar.gz', 'tbz2', 'tar.bz2', 'txz', 'tar.xz', 'bz2', 'xz', '7z', 'rar'}

CATEGORIES = [
    ('image', IMAGE), ('video', VIDEO), ('audio', AUDIO), ('document', DOCUMENT), ('pdf', PDF),
    ('presentation', PRESENTATION), ('spreadsheet', SPREADSHEET), ('subtitle', SUBTITLE), ('archive', ARCHIVE),
]


def extension(path):
    name = Path(path).name.lower()
    for double in ('tar.gz', 'tar.bz2', 'tar.xz'):
        if name.endswith('.' + double):
            return double
    return Path(name).suffix.lstrip('.')


def category(path):
    if Path(path).is_dir():
        return 'folder'
    ext = extension(path)
    for name, exts in CATEGORIES:
        if ext in exts:
            return name
    return None


# --------------------------------------------------------------------------- helpers

_lo_lock = threading.Lock()


def _soffice(job, src, fmt, outdir, infilter=None):
    """LibreOffice in the background. One at a time: it shares a profile folder."""
    exe = which('soffice', 'libreoffice')
    if not exe:
        raise ConversionError('LibreOffice is not installed')
    profile = Path(tempfile.gettempdir()) / f'ferry-lo-{os.getuid()}'
    cmd = [exe, f'-env:UserInstallation=file://{profile}', '--headless', '--norestore', '--nologo', '--convert-to', fmt, '--outdir', outdir]
    if infilter:
        cmd.append(f'--infilter={infilter}')
    cmd.append(src)
    with _lo_lock:
        job.run(cmd, timeout=600)
    want = Path(outdir) / (Path(src).stem + '.' + fmt.split(':')[0])
    if not want.exists():
        found = [p for p in Path(outdir).iterdir() if p.stem == Path(src).stem]
        if not found:
            raise ConversionError('LibreOffice could not convert this file')
        want = found[0]
    return want


def _pandoc(job, src, dst, src_fmt=None, dst_fmt=None, extra=()):
    exe = which('pandoc')
    if not exe:
        raise ConversionError('pandoc is not installed')
    cmd = [exe, str(src), '-o', str(dst), '--standalone']
    if src_fmt:
        cmd += ['-f', src_fmt]
    if dst_fmt:
        cmd += ['-t', dst_fmt]
    cmd += list(extra)
    job.run(cmd, timeout=300, cwd=str(Path(src).parent))
    return Path(dst)


def _duration(path):
    probe = which('ffprobe')
    if not probe:
        return None
    try:
        out = Job().run([probe, '-v', 'error', '-show_entries', 'format=duration', '-of', 'default=nw=1:nk=1', path], timeout=30)
        return float(out.strip())
    except (ConversionError, ValueError):
        return None


def _ffmpeg(job, src, dst, args, duration=None):
    exe = which('ffmpeg')
    if not exe:
        raise ConversionError('ffmpeg is not installed')
    duration = duration if duration is not None else _duration(src)

    def on_line(line):
        if duration and line.startswith('out_time_us='):
            try:
                job.report(int(line.split('=')[1]) / 1e6 / duration)
            except ValueError:
                pass

    job.run([exe, '-hide_banner', '-nostdin', '-y', '-i', src, *args, '-progress', 'pipe:1', '-nostats', dst], timeout=6 * 3600, on_line=on_line)
    return Path(dst)


def _pages_to_images(job, pdf, ext, folder, base, dpi=150):
    """PDF pages to images: a single file for one page, a folder for more."""
    exe = which('pdftoppm')
    if not exe:
        raise ConversionError('poppler-utils is not installed')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    flag = '-jpeg' if ext == 'jpg' else '-png'
    extra = ['-jpegopt', 'quality=90'] if ext == 'jpg' else []
    job.run([exe, flag, *extra, '-r', str(dpi), pdf, tmp / 'page'], timeout=1200)
    pages = sorted(tmp.glob('page*'), key=lambda p: int(re.findall(r'\d+', p.stem)[-1]))
    if not pages:
        raise ConversionError('No pages found')
    if len(pages) == 1:
        out = unique_path(Path(folder) / f'{base}.{ext}')
        shutil.move(pages[0], out)
        shutil.rmtree(tmp, ignore_errors=True)
        return [out]
    outdir = unique_path(Path(folder) / f'{base} ({ext.upper()})')
    outdir.mkdir()
    width = len(str(len(pages)))
    for i, page in enumerate(pages, 1):
        shutil.move(page, outdir / f'{base}-{str(i).zfill(width)}.{ext}')
    shutil.rmtree(tmp, ignore_errors=True)
    return [outdir]


# --------------------------------------------------------------------------- images

_im_formats = None


def _im_can_write(fmt):
    """Whether this ImageMagick build writes a format (Ubuntu's often only reads HEIC/AVIF)."""
    global _im_formats
    if _im_formats is None:
        _im_formats = {}
        exe = which('magick', 'convert')
        if exe:
            try:
                out = Job().run([exe, '-list', 'format'], timeout=30)
                for line in out.splitlines():
                    m = re.match(r'\s*([A-Z0-9-]+)\*?\s+(?:\S+\s+)?([r-][w-][+-])', line)
                    if m:
                        _im_formats[m.group(1).lower()] = 'w' in m.group(2)
            except ConversionError:
                pass
    return _im_formats.get(fmt, False)


def _magick():
    exe = which('magick', 'convert')
    if not exe:
        raise ConversionError('ImageMagick is not installed')
    return exe


def _raw_to_tiff(job, src, tmp):
    out = tmp / 'raw.tif'
    if which('darktable-cli'):
        job.run(['darktable-cli', src, out, '--core', '--conf', 'plugins/imageio/format/tiff/bpp=16'], timeout=600)
    elif which('rawtherapee-cli'):
        job.run(['rawtherapee-cli', '-o', out, '-t', '-Y', '-c', src], timeout=600)
    elif which('dcraw_emu'):
        job.run(['dcraw_emu', '-T', '-w', '-Z', out, src], timeout=600)
    elif which('dcraw'):
        data = tmp / 'dcraw.tif'
        job.run(['sh', '-c', 'dcraw -c -w -T "$1" > "$2"', 'sh', src, data], timeout=600)
        out = data
    else:
        raise ConversionError('Install libraw-bin (or darktable) to open camera RAW photos')
    if not out.exists():
        raise ConversionError('Could not read this RAW photo')
    return out


def _readable_image(job, src, tmp):
    """A path ImageMagick can read: SVG, RAW and HEIC/AVIF are decoded first when needed."""
    ext = extension(src)
    if ext in RAW:
        return str(_raw_to_tiff(job, src, tmp))
    if ext == 'svg' and which('rsvg-convert'):
        out = tmp / 'svg.png'
        job.run(['rsvg-convert', '--keep-aspect-ratio', '--width', '2048', '-o', out, src], timeout=120)
        return str(out)
    if ext in ('heic', 'heif') and which('heif-dec', 'heif-convert') and not _im_reads(ext):
        out = tmp / 'heic.png'
        job.run([which('heif-dec', 'heif-convert'), src, out], timeout=120)
        return str(out)
    if ext == 'avif' and not _im_reads('avif') and which('ffmpeg'):
        out = tmp / 'avif.png'
        job.run(['ffmpeg', '-v', 'error', '-y', '-i', src, '-frames:v', '1', out], timeout=120)
        return str(out)
    return str(src)


def _im_reads(fmt):
    _im_can_write('png')
    return fmt in (_im_formats or {})


SINGLE_FRAME = {'jpg', 'png', 'bmp', 'heic', 'avif', 'ico', 'tiff'}


def image_to(job, src, ext, folder):
    base = stem_of(src)
    out = unique_path(Path(folder) / f'{base}.{ext}')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        readable = _readable_image(job, src, tmp)
        animated = extension(src) in ('gif', 'webp') and ext in ('gif', 'webp')
        source = readable if animated or ext not in SINGLE_FRAME else readable + '[0]'

        if ext == 'heic':
            enc = which('heif-enc')
            if _im_can_write('heic'):
                job.run([_magick(), source, '-auto-orient', '-quality', '85', out], timeout=300)
            elif enc:
                png = tmp / 'in.png'
                job.run([_magick(), source, '-auto-orient', png], timeout=300)
                job.run([enc, '-q', '85', png, '-o', out], timeout=300)
            else:
                raise ConversionError('Install libheif-examples to save HEIC')
        elif ext == 'avif' and not _im_can_write('avif'):
            png = tmp / 'in.png'
            job.run([_magick(), source, '-auto-orient', png], timeout=300)
            if which('avifenc'):
                job.run(['avifenc', '-q', '70', png, out], timeout=300)
            else:
                _ffmpeg(job, str(png), str(out), ['-c:v', 'libaom-av1', '-still-picture', '1', '-crf', '30', '-pix_fmt', 'yuv420p'], duration=0)
        elif ext == 'pdf':
            try:
                job.run([_magick(), source, '-auto-orient', out], timeout=300)
            except ConversionError:
                # Ubuntu's ImageMagick policy can forbid PDF; LibreOffice Draw can do it.
                png = tmp / f'{base}.png'
                job.run([_magick(), source, '-auto-orient', png], timeout=300)
                made = _soffice(job, str(png), 'pdf', str(tmp))
                shutil.move(made, out)
        else:
            cmd = [_magick(), source, '-auto-orient']
            if ext in ('jpg', 'bmp'):
                cmd += ['-background', 'white', '-alpha', 'remove', '-alpha', 'off']
            if ext == 'jpg':
                cmd += ['-quality', '90', '-sampling-factor', '4:2:0', '-strip']
            if ext == 'webp':
                cmd += ['-quality', '85']
            if ext == 'ico':
                cmd += ['-resize', '256x256>', '-define', 'icon:auto-resize=256,128,64,48,32,16']
            if ext == 'gif' and not animated:
                cmd += ['+dither', '-colors', '256']
            cmd.append(out)
            job.run(cmd, timeout=600)
        if not Path(out).exists():
            raise ConversionError('The image could not be saved')
        return [out]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- video and audio

VIDEO_ARGS = {
    'mp4': ['-c:v', 'libx264', '-preset', 'medium', '-crf', '22', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '160k', '-movflags', '+faststart'],
    'mov': ['-c:v', 'libx264', '-preset', 'medium', '-crf', '20', '-pix_fmt', 'yuv420p', '-c:a', 'aac', '-b:a', '192k'],
    'mkv': ['-c:v', 'libx264', '-preset', 'medium', '-crf', '21', '-c:a', 'aac', '-b:a', '192k', '-c:s', 'copy'],
    'webm': ['-c:v', 'libvpx-vp9', '-crf', '33', '-b:v', '0', '-row-mt', '1', '-deadline', 'good', '-cpu-used', '4', '-c:a', 'libopus', '-b:a', '128k'],
    'avi': ['-c:v', 'mpeg4', '-q:v', '4', '-c:a', 'libmp3lame', '-q:a', '3'],
    'wmv': ['-c:v', 'wmv2', '-q:v', '4', '-c:a', 'wmav2', '-b:a', '192k'],
}

AUDIO_ARGS = {
    'mp3': ['-c:a', 'libmp3lame', '-q:a', '2'],
    'm4a': ['-c:a', 'aac', '-b:a', '192k', '-movflags', '+faststart'],
    'wav': ['-c:a', 'pcm_s16le'],
    'flac': ['-c:a', 'flac'],
    'ogg': ['-c:a', 'libvorbis', '-q:a', '5'],
    'opus': ['-c:a', 'libopus', '-b:a', '128k'],
    'aiff': ['-c:a', 'pcm_s16be'],
    'wma': ['-c:a', 'wmav2', '-b:a', '192k'],
}


def video_to(job, src, ext, folder):
    out = unique_path(Path(folder) / f'{stem_of(src)}.{ext}')
    if ext == 'gif':
        # Two-pass palette keeps colours clean; 12 fps and up to 720 px wide keep the size sane.
        flt = "fps=12,scale='min(720,iw)':-2:flags=lanczos,split[a][b];[a]palettegen=stats_mode=diff[p];[b][p]paletteuse=dither=sierra2_4a"
        return [_ffmpeg(job, src, str(out), ['-filter_complex', flt, '-loop', '0'])]
    args = ['-map', '0:v:0', '-map', '0:a?', *VIDEO_ARGS[ext]]
    if ext == 'mkv':
        args = ['-map', '0:v:0', '-map', '0:a?', '-map', '0:s?', *VIDEO_ARGS[ext]]
    return [_ffmpeg(job, src, str(out), args)]


def audio_to(job, src, ext, folder):
    out = unique_path(Path(folder) / f'{stem_of(src)}.{ext}')
    return [_ffmpeg(job, src, str(out), ['-vn', '-map', '0:a:0', '-map_metadata', '0', *AUDIO_ARGS[ext]])]


def gif_to_video(job, src, ext, folder):
    out = unique_path(Path(folder) / f'{stem_of(src)}.{ext}')
    args = {'mp4': ['-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-crf', '20', '-movflags', '+faststart', '-vf', 'scale=trunc(iw/2)*2:trunc(ih/2)*2'],
            'webm': ['-c:v', 'libvpx-vp9', '-crf', '30', '-b:v', '0', '-pix_fmt', 'yuv420p']}[ext]
    return [_ffmpeg(job, src, str(out), args)]


# --------------------------------------------------------------------------- documents

PANDOC_READS = {'md': 'markdown', 'markdown': 'markdown', 'txt': 'markdown', 'html': 'html', 'htm': 'html', 'epub': 'epub', 'docx': 'docx', 'odt': 'odt', 'rtf': 'rtf'}
PANDOC_WRITES = {'md': 'gfm', 'txt': 'plain', 'html': 'html', 'epub': 'epub', 'docx': 'docx', 'odt': 'odt', 'rtf': 'rtf'}
OFFICE_READS = {'doc', 'docx', 'odt', 'rtf', 'pages', 'txt', 'html', 'htm'}


def document_to(job, src, ext, folder):
    src_ext = extension(src)
    out = unique_path(Path(folder) / f'{stem_of(src)}.{ext}')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        if ext == 'pdf':
            if src_ext in OFFICE_READS - {'txt', 'html', 'htm'}:
                made = _soffice(job, src, 'pdf', str(tmp))
            else:
                # Markdown, text, HTML and EPUB: pandoc lays it out as a document, LibreOffice prints it.
                docx = _pandoc(job, src, tmp / f'{stem_of(src)}.docx', PANDOC_READS[src_ext])
                made = _soffice(job, str(docx), 'pdf', str(tmp))
            shutil.move(made, out)
        elif ext in ('docx', 'odt') and src_ext in OFFICE_READS - {'txt', 'html', 'htm'}:
            shutil.move(_soffice(job, src, ext, str(tmp)), out)
        elif ext == 'rtf' and src_ext in ('doc', 'docx', 'odt', 'rtf', 'pages', 'txt'):
            shutil.move(_soffice(job, src, 'rtf', str(tmp)), out)
        else:
            source, fmt = src, PANDOC_READS.get(src_ext)
            if not fmt:
                # Old .doc and Apple Pages: open with LibreOffice first.
                source, fmt = _soffice(job, src, 'docx', str(tmp)), 'docx'
            extra = ['--wrap=none'] if ext in ('md', 'txt') else []
            if ext == 'epub':
                extra += ['--metadata', f'title={stem_of(src)}']
            if ext == 'html':
                extra += ['--embed-resources', '--metadata', f'pagetitle={stem_of(src)}']
            _pandoc(job, source, out, fmt, PANDOC_WRITES[ext], extra)
        return [out]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- PDF

def _pdftotext(job, src, layout=True):
    exe = which('pdftotext')
    if not exe:
        raise ConversionError('poppler-utils is not installed')
    args = [exe, '-enc', 'UTF-8'] + (['-layout'] if layout else []) + [src, '-']
    return job.run(args, timeout=600)


def _text_to_markdown(text):
    """PDF text into Markdown: joins wrapped lines into paragraphs and marks short title lines as headings.

    A line much shorter than the longest line around it ends a paragraph, which is how
    paragraphs look in most PDFs even when there is no blank line between them.
    """
    out = []
    for block in re.split(r'\n\s*\n|\f', text):
        lines = [l.strip() for l in block.splitlines() if l.strip()]
        if not lines:
            continue
        width = max(len(l) for l in lines)
        para = []
        for line in lines:
            para.append(line)
            if len(line) < width * 0.6 or line.endswith(('.', ':', '!', '?')) and len(line) < width * 0.85:
                out.append(para)
                para = []
        if para:
            out.append(para)
    md = []
    for para in out:
        txt = re.sub(r'(\w)- (\w)', r'\1\2', ' '.join(para))
        if len(para) == 1 and len(txt) < 60 and txt[:1].isupper() and not re.search(r'[.,;:!?]$', txt):
            md.append('## ' + txt)
        else:
            md.append(txt)
    return '\n\n'.join(md) + '\n'


def pdf_to(job, src, ext, folder):
    base = stem_of(src)
    out = unique_path(Path(folder) / f'{base}.{ext}')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        if ext in ('jpg', 'png'):
            return _pages_to_images(job, src, ext, folder, base)
        if ext == 'txt':
            out.write_text(_pdftotext(job, src), encoding='utf-8')
        elif ext == 'md':
            out.write_text(_text_to_markdown(_pdftotext(job, src, layout=False)), encoding='utf-8')
        elif ext == 'epub':
            md = tmp / f'{base}.md'
            md.write_text(_text_to_markdown(_pdftotext(job, src, layout=False)), encoding='utf-8')
            _pandoc(job, md, out, 'markdown', 'epub', ['--metadata', f'title={base}'])
        elif ext == 'docx':
            shutil.move(_soffice(job, src, 'docx:MS Word 2007 XML', str(tmp), infilter='writer_pdf_import'), out)
        elif ext == 'pptx':
            shutil.move(_soffice(job, src, 'pptx', str(tmp), infilter='impress_pdf_import'), out)
        elif ext == 'xlsx':
            # Table-like text: columns are split where the layout has 2 or more spaces.
            rows = []
            for line in _pdftotext(job, src).splitlines():
                if line.strip():
                    rows.append([c.strip() for c in re.split(r'\s{2,}', line.strip())])
            csv_path = tmp / f'{base}.csv'
            with open(csv_path, 'w', newline='', encoding='utf-8') as f:
                csv.writer(f).writerows(rows)
            shutil.move(_soffice(job, str(csv_path), 'xlsx', str(tmp), infilter='CSV:44,34,76,1'), out)
        elif ext == 'svg':
            exe = which('pdftocairo')
            if not exe:
                raise ConversionError('poppler-utils is not installed')
            pages = int(re.search(r'Pages:\s+(\d+)', job.run(['pdfinfo', src], timeout=60)).group(1))
            if pages == 1:
                job.run([exe, '-svg', src, out], timeout=300)
            else:
                outdir = unique_path(Path(folder) / f'{base} (SVG)')
                outdir.mkdir()
                for i in range(1, pages + 1):
                    job.check()
                    job.report((i - 1) / pages)
                    job.run([exe, '-svg', '-f', str(i), '-l', str(i), src, outdir / f'{base}-{i}.svg'], timeout=300)
                return [outdir]
        elif ext == 'html':
            exe = which('pdftohtml')
            if not exe:
                raise ConversionError('poppler-utils is not installed')
            job.run([exe, '-s', '-noframes', '-q', '-enc', 'UTF-8', src, tmp / base], timeout=600)
            made = next(tmp.glob('*.html'))
            shutil.move(made, out)
        return [out]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- presentations and spreadsheets

def presentation_to(job, src, ext, folder):
    base = stem_of(src)
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        if ext in ('jpg', 'png'):
            pdf = _soffice(job, src, 'pdf', str(tmp))
            return _pages_to_images(job, str(pdf), ext, folder, base)
        out = unique_path(Path(folder) / f'{base}.{ext}')
        shutil.move(_soffice(job, src, ext, str(tmp)), out)
        return [out]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def spreadsheet_to(job, src, ext, folder):
    base = stem_of(src)
    src_ext = extension(src)
    out = unique_path(Path(folder) / f'{base}.{ext}')
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        infilter = {'csv': 'CSV:44,34,76,1', 'tsv': 'CSV:9,34,76,1'}.get(src_ext)
        source = src
        if src_ext == 'tsv':
            # LibreOffice picks its import by extension, so a TSV goes in as .csv with the tab filter.
            source = str(tmp / f'{base}.csv')
            shutil.copy(src, source)
        if ext in ('csv', 'tsv'):
            sep = '44' if ext == 'csv' else '9'
            if src_ext in ('csv', 'tsv'):
                # Text to text: just change the separator.
                with open(src, newline='', encoding='utf-8-sig') as f:
                    rows = list(csv.reader(f, delimiter=',' if src_ext == 'csv' else '\t'))
                with open(out, 'w', newline='', encoding='utf-8') as f:
                    csv.writer(f, delimiter=',' if ext == 'csv' else '\t').writerows(rows)
                return [out]
            outdir = tmp / 'out'
            outdir.mkdir()
            # Tokens: separator, quote, UTF-8, from line 1, default formats, language, don't quote every text cell.
            made = _soffice(job, source, f'csv:Text - txt - csv (StarCalc):{sep},34,76,1,,0,false,true,true', str(outdir), infilter)
            shutil.move(made, out)
        else:
            shutil.move(_soffice(job, source, ext, str(tmp), infilter), out)
        return [out]
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


# --------------------------------------------------------------------------- subtitles

def _parse_cues(text):
    """Cues from SRT or WebVTT text: (start, end, lines)."""
    text = text.replace('\r\n', '\n').replace('\r', '\n').lstrip('﻿')
    cues = []
    for block in re.split(r'\n{2,}', text.strip()):
        lines = block.split('\n')
        for i, line in enumerate(lines):
            m = re.match(r'\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})\s*-->\s*((?:\d+:)?\d{1,2}:\d{2}[.,]\d{1,3})', line)
            if m:
                cues.append((m.group(1), m.group(2), [l for l in lines[i + 1:] if l.strip()]))
                break
    return cues


def _timestamp(t, sep):
    t = t.replace(',', '.')
    parts = t.split(':')
    if len(parts) == 2:
        parts.insert(0, '0')
    h, m, s = parts
    sec, _, ms = s.partition('.')
    return f'{int(h):02d}:{int(m):02d}:{int(sec):02d}{sep}{ms.ljust(3, "0")[:3]}'


def subtitle_to(job, src, ext, folder):
    out = unique_path(Path(folder) / f'{stem_of(src)}.{ext}')
    cues = _parse_cues(Path(src).read_text(encoding='utf-8-sig', errors='replace'))
    if not cues:
        raise ConversionError('No subtitles found in this file')
    if ext == 'srt':
        body = '\n'.join(f'{i}\n{_timestamp(a, ",")} --> {_timestamp(b, ",")}\n' + '\n'.join(l) + '\n' for i, (a, b, l) in enumerate(cues, 1))
    elif ext == 'vtt':
        body = 'WEBVTT\n\n' + '\n'.join(f'{_timestamp(a, ".")} --> {_timestamp(b, ".")}\n' + '\n'.join(l) + '\n' for a, b, l in cues)
    else:
        body = '\n'.join(re.sub(r'<[^>]+>', '', ' '.join(l)) for _, _, l in cues) + '\n'
    out.write_text(body, encoding='utf-8')
    return [out]


# --------------------------------------------------------------------------- archives

def _safe_target(root, name):
    target = (root / name).resolve()
    if not str(target).startswith(str(root.resolve()) + os.sep) and target != root.resolve():
        raise ConversionError(f'Unsafe path in archive: {name}')
    return target


def extract(job, src, folder):
    """Unpacks into a new folder named after the archive. Paths that leave the folder are refused."""
    ext = extension(src)
    outdir = unique_path(Path(folder) / stem_of(src))
    outdir.mkdir()
    try:
        if ext == 'zip':
            with zipfile.ZipFile(src) as z:
                members = z.infolist()
                for i, info in enumerate(members):
                    job.check()
                    _safe_target(outdir, info.filename)
                    z.extract(info, outdir)
                    job.report((i + 1) / len(members))
        elif ext in ('tar', 'tgz', 'tar.gz', 'tbz2', 'tar.bz2', 'txz', 'tar.xz'):
            with tarfile.open(src) as t:
                t.extractall(outdir, filter='data')
        elif ext in ('gz', 'bz2', 'xz'):
            import bz2
            import gzip
            import lzma
            opener = {'gz': gzip.open, 'bz2': bz2.open, 'xz': lzma.open}[ext]
            shutil.rmtree(outdir)
            out = unique_path(Path(folder) / Path(src).stem)
            with opener(src, 'rb') as fin, open(out, 'wb') as fout:
                shutil.copyfileobj(fin, fout, 1 << 20)
            return [out]
        else:
            if which('7z', '7zz', '7za'):
                job.run([which('7z', '7zz', '7za'), 'x', '-y', f'-o{outdir}', src], timeout=3600)
            elif which('bsdtar'):
                job.run(['bsdtar', '-xf', src, '-C', outdir], timeout=3600)
            elif which('unar'):
                job.run(['unar', '-q', '-f', '-D', '-o', outdir, src], timeout=3600)
            else:
                raise ConversionError('Install 7zip or libarchive-tools to open .7z and .rar files')
        # A folder that only holds one folder: use that one instead.
        inner = list(outdir.iterdir())
        if len(inner) == 1 and inner[0].is_dir():
            target = unique_path(Path(folder) / inner[0].name) if inner[0].name != outdir.name else None
            if target:
                shutil.move(str(inner[0]), target)
                outdir.rmdir()
                return [target]
            tmpname = outdir.with_name(outdir.name + '.ferry-tmp')
            inner[0].rename(tmpname)
            outdir.rmdir()
            tmpname.rename(outdir)
        return [outdir]
    except Exception:
        if outdir.exists() and not any(outdir.iterdir()):
            outdir.rmdir()
        raise


def pack(job, sources, ext, folder, name=None):
    """Packs files and folders into zip, tar or tar.gz."""
    sources = [Path(s) for s in sources]
    base = name or (sources[0].name if len(sources) == 1 else 'Archive')
    if len(sources) == 1 and sources[0].is_file() and not name:
        base = stem_of(sources[0])
    out = unique_path(Path(folder) / f'{base}.{ext}')
    files = []
    for s in sources:
        if s.is_dir():
            for p in sorted(s.rglob('*')):
                files.append((p, Path(s.name) / p.relative_to(s)))
        else:
            files.append((s, Path(s.name)))
    total = len(files) or 1
    if ext == 'zip':
        with zipfile.ZipFile(out, 'w', zipfile.ZIP_DEFLATED, compresslevel=6) as z:
            for i, (p, arc) in enumerate(files):
                job.check()
                z.write(p, str(arc))
                job.report((i + 1) / total)
    else:
        mode = {'tar': 'w', 'tar.gz': 'w:gz'}[ext]
        with tarfile.open(out, mode) as t:
            for i, (p, arc) in enumerate(files):
                job.check()
                t.add(p, str(arc), recursive=False)
                job.report((i + 1) / total)
    return [out]


def archive_to(job, src, ext, folder):
    if ext == 'extract':
        return extract(job, src, folder)
    tmp = Path(tempfile.mkdtemp(prefix='ferry-'))
    try:
        inner = extract(Job(), src, tmp)[0]
        return pack(job, [inner], ext, folder, name=stem_of(src))
    finally:
        shutil.rmtree(tmp, ignore_errors=True)


def folder_to(job, src, ext, folder):
    return pack(job, [src], ext, folder)


# --------------------------------------------------------------------------- registry

@dataclass
class Target:
    id: str
    label: str
    ext: str
    run: object
    needs: tuple = ()
    note: str = ''

    def available(self):
        return all(which(*n.split('|')) for n in self.needs)

    def missing(self):
        return [n.split('|')[0] for n in self.needs if not which(*n.split('|'))]


IM = 'magick|convert'
LO = 'soffice|libreoffice'

IMAGE_OUT = ['jpg', 'png', 'webp', 'heic', 'avif', 'tiff', 'bmp', 'gif', 'ico', 'pdf']
VIDEO_OUT = ['mp4', 'mov', 'mkv', 'webm', 'avi', 'wmv', 'gif']
AUDIO_OUT = ['mp3', 'm4a', 'wav', 'flac', 'ogg', 'opus', 'aiff', 'wma']
DOC_OUT = ['pdf', 'docx', 'odt', 'rtf', 'md', 'txt', 'html', 'epub']
PDF_OUT = ['docx', 'pptx', 'xlsx', 'jpg', 'png', 'svg', 'txt', 'md', 'epub', 'html']
PRES_OUT = ['pdf', 'pptx', 'odp', 'jpg', 'png']
SHEET_OUT = ['xlsx', 'ods', 'csv', 'tsv', 'pdf']
SUB_OUT = ['srt', 'vtt', 'txt']
ARCH_OUT = ['extract', 'zip', 'tar.gz', 'tar']

LABELS = {'jpg': 'JPG', 'tar.gz': 'TAR.GZ', 'extract': 'Extract', 'md': 'Markdown'}


def _label(ext):
    return LABELS.get(ext, ext.upper())


def _bind(fn, ext):
    return lambda job, src, folder: fn(job, src, ext, folder)


def targets_for(path):
    """Conversions offered for one file or folder, in wheel order."""
    cat = category(path)
    ext = extension(path)
    out = []

    def add(exts, fn, needs, note=''):
        for e in exts:
            if e == ext or (e == 'jpg' and ext == 'jpeg') or (e == 'tiff' and ext == 'tif') or (e == 'html' and ext == 'htm') or (e == 'aiff' and ext == 'aif') or (e == 'md' and ext == 'markdown'):
                continue
            out.append(Target(f'{cat}:{e}', _label(e), e, _bind(fn, e), needs, note))

    if cat == 'image':
        for e in IMAGE_OUT:
            if e == ext or (e == 'jpg' and ext == 'jpeg') or (e == 'tiff' and ext == 'tif'):
                continue
            extra = ('heif-enc',) if e == 'heic' and not _im_can_write('heic') else ()
            extra += ('avifenc|ffmpeg',) if e == 'avif' and not _im_can_write('avif') else ()
            extra += ('rsvg-convert',) if ext == 'svg' else ()
            out.append(Target(f'image:{e}', _label(e), e, _bind(image_to, e), (IM,) + extra))
        if ext == 'gif':
            add(['mp4', 'webm'], gif_to_video, ('ffmpeg',))
    elif cat == 'video':
        add(VIDEO_OUT, video_to, ('ffmpeg',))
        for e in ('mp3', 'm4a', 'wav'):
            out.append(Target(f'video:audio-{e}', f'{_label(e)} audio', e, _bind(audio_to, e), ('ffmpeg',)))
    elif cat == 'audio':
        add(AUDIO_OUT, audio_to, ('ffmpeg',))
    elif cat == 'document':
        office_src = ext in ('doc', 'docx', 'odt', 'rtf', 'pages')
        for e in DOC_OUT:
            if e == ext or (e == 'html' and ext == 'htm') or (e == 'md' and ext == 'markdown'):
                continue
            if e == 'pdf':
                needs = (LO,) if office_src else (LO, 'pandoc')
            elif e in ('docx', 'odt'):
                needs = (LO,) if office_src else ('pandoc',)
            elif e == 'rtf':
                needs = (LO,) if ext in ('doc', 'docx', 'odt', 'pages', 'txt') else ('pandoc',)
            else:
                needs = ('pandoc',) if ext in PANDOC_READS else (LO, 'pandoc')
            out.append(Target(f'document:{e}', _label(e), e, _bind(document_to, e), needs))
    elif cat == 'pdf':
        for e in PDF_OUT:
            needs = {'docx': (LO,), 'pptx': (LO,), 'xlsx': ('pdftotext', LO), 'epub': ('pdftotext', 'pandoc'), 'jpg': ('pdftoppm',), 'png': ('pdftoppm',), 'svg': ('pdftocairo',), 'html': ('pdftohtml',)}.get(e, ('pdftotext',))
            out.append(Target(f'pdf:{e}', _label(e), e, _bind(pdf_to, e), needs))
    elif cat == 'presentation':
        for e in PRES_OUT:
            if e != ext:
                out.append(Target(f'presentation:{e}', _label(e), e, _bind(presentation_to, e), (LO, 'pdftoppm') if e in ('jpg', 'png') else (LO,)))
    elif cat == 'spreadsheet':
        for e in SHEET_OUT:
            if e != ext:
                text_only = ext in ('csv', 'tsv') and e in ('csv', 'tsv')
                out.append(Target(f'spreadsheet:{e}', _label(e), e, _bind(spreadsheet_to, e), () if text_only else (LO,)))
    elif cat == 'subtitle':
        add(SUB_OUT, subtitle_to, ())
    elif cat == 'archive':
        for e in ARCH_OUT:
            if e == ext or (e == 'tar.gz' and ext == 'tgz'):
                continue
            if e != 'extract' and ext in ('gz', 'bz2', 'xz'):
                continue
            needs = ('7z|7zz|7za|bsdtar|unar',) if ext in ('7z', 'rar') else ()
            out.append(Target(f'archive:{e}', _label(e), e, _bind(archive_to, e), needs))
    elif cat == 'folder':
        for e in ('zip', 'tar.gz', 'tar'):
            out.append(Target(f'folder:{e}', _label(e), e, _bind(folder_to, e), ()))
    return out


def common_targets(paths):
    """Conversions offered for several files: the ones every file has, by output extension."""
    lists = [targets_for(p) for p in paths]
    if not lists:
        return []
    ids = set(t.label for t in lists[0])
    for lst in lists[1:]:
        ids &= set(t.label for t in lst)
    return [t for t in lists[0] if t.label in ids]


def convert(path, target_label, folder=None, job=None):
    """Runs the conversion with the given label (e.g. 'PNG') on one file. Returns the new paths."""
    job = job or Job()
    for t in targets_for(path):
        if t.label == target_label or t.id == target_label:
            missing = t.missing()
            if missing:
                raise ConversionError('Needs ' + ', '.join(missing))
            return t.run(job, str(path), str(folder or Path(path).parent))
    raise ConversionError(f'{Path(path).name} cannot be converted to {target_label}')
