"""Tests for the parts without GTK: wheel geometry, task queue, actions, settings, subtitles, archives."""
import math
import os
import sys
import tempfile
import threading
import time
import unittest
import zipfile
from pathlib import Path

sys.path.insert(0, str(Path(__file__).resolve().parent.parent))
from ferry import actions, geometry, settings  # noqa: E402
from ferry.convert import _parse_cues, category, common_targets, extension, extract, targets_for  # noqa: E402
from ferry.runner import ConversionError, Job, unique_path  # noqa: E402
from ferry.tasks import TaskQueue  # noqa: E402


class Geometry(unittest.TestCase):
    def test_slices_start_at_top(self):
        s = geometry.slices(4)
        self.assertAlmostEqual((s[0][0] + s[0][1]) / 2, -math.pi / 2)
        self.assertEqual(len(s), 4)

    def test_hit_rings(self):
        r = geometry.Rings.for_size(400)
        cx = cy = 200
        self.assertEqual(geometry.hit(r, cx, cy, 200, 200, 3, 8), ('hub', None))
        self.assertEqual(geometry.hit(r, cx, cy, 200, 200 - (r.hub + r.inner) / 2, 3, 8), ('mode', 0))
        self.assertEqual(geometry.hit(r, cx, cy, 200, 200 - (r.inner + r.outer) / 2, 3, 8), ('item', 0))
        # Right of the centre is the 3rd of 8 slices (top = 0, clockwise).
        self.assertEqual(geometry.hit(r, cx, cy, 200 + (r.inner + r.outer) / 2, 200, 3, 8), ('item', 2))
        self.assertEqual(geometry.hit(r, cx, cy, 0, 0, 3, 8), (None, None))

    def test_pages_and_keys(self):
        items = list(range(30))
        p = geometry.pages(items, 12)
        self.assertEqual(sum(len(x) for x in p), 30)
        self.assertTrue(all(len(x) <= 11 for x in p))
        self.assertEqual(geometry.pages(list(range(5))), [list(range(5))])
        self.assertEqual(geometry.next_index(None, 5, 1), 0)
        self.assertEqual(geometry.next_index(4, 5, 1), 0)
        self.assertEqual(geometry.next_index(0, 5, -1), 4)


class Registry(unittest.TestCase):
    def test_categories(self):
        self.assertEqual(category('/a/b.HEIC'), 'image')
        self.assertEqual(category('/a/b.CR3'), 'image')
        self.assertEqual(extension('/a/b.tar.gz'), 'tar.gz')
        self.assertEqual(category('/a/b.tar.gz'), 'archive')
        self.assertIsNone(category('/a/b.xyz'))

    def test_no_same_format_target(self):
        self.assertNotIn('JPG', [t.label for t in targets_for('/x/a.jpeg')])
        self.assertNotIn('MP4', [t.label for t in targets_for('/x/a.mp4')])
        self.assertIn('MP3 audio', [t.label for t in targets_for('/x/a.mp4')])

    def test_common_targets(self):
        labels = [t.label for t in common_targets(['/x/a.png', '/x/b.jpg'])]
        self.assertIn('WEBP', labels)
        self.assertNotIn('PNG', labels)  # a.png can't become PNG
        self.assertEqual(common_targets(['/x/a.png', '/x/b.mp3']), [])


class Queue(unittest.TestCase):
    def test_runs_reports_and_limits(self):
        seen = []
        running = []
        peak = [0]
        lock = threading.Lock()

        def work(job):
            with lock:
                running.append(1)
                peak[0] = max(peak[0], len(running))
            job.report(0.5)
            time.sleep(0.05)
            with lock:
                running.pop()
            return ['/tmp/x']

        q = TaskQueue(lambda fn, t: fn(t), lambda t: seen.append((t.id, t.state)), limit=2)
        tasks = [q.add(f't{i}', work) for i in range(5)]
        for _ in range(100):
            if all(t.state == 'done' for t in tasks):
                break
            time.sleep(0.02)
        self.assertTrue(all(t.state == 'done' for t in tasks))
        self.assertLessEqual(peak[0], 2)
        self.assertIn((1, 'running'), seen)

    def test_errors_and_cancel(self):
        def bad(job):
            raise ConversionError('nope')

        def slow(job):
            job.run(['sleep', '5'])

        q = TaskQueue(lambda fn, t: fn(t), lambda t: None, limit=1)
        t1 = q.add('bad', bad)
        t2 = q.add('slow', slow)
        for _ in range(100):
            if t2.state == 'running' and t2.job:
                break
            time.sleep(0.02)
        q.cancel(t2)
        for _ in range(200):
            if t2.state == 'cancelled':
                break
            time.sleep(0.02)
        self.assertEqual((t1.state, t1.error), ('failed', 'nope'))
        self.assertEqual(t2.state, 'cancelled')


class Files(unittest.TestCase):
    def setUp(self):
        self.dir = Path(tempfile.mkdtemp())

    def test_unique_path(self):
        p = self.dir / 'a.txt'
        p.write_text('x')
        self.assertEqual(unique_path(p).name, 'a (2).txt')
        (self.dir / 'a (2).txt').write_text('x')
        self.assertEqual(unique_path(p).name, 'a (3).txt')
        t = self.dir / 'b.tar.gz'
        t.write_text('x')
        self.assertEqual(unique_path(t).name, 'b (2).tar.gz')

    def test_copy_move_path(self):
        a = self.dir / 'a.txt'
        a.write_text('hi')
        dest = self.dir / 'dest'
        dest.mkdir()
        self.assertEqual(actions.copy_to([a], dest)[0].read_text(), 'hi')
        self.assertEqual(actions.copy_to([a], dest)[0].name, 'a (2).txt')
        moved = actions.move_to([a], dest)[0]
        self.assertFalse(a.exists())
        self.assertEqual(moved.name, 'a (3).txt')
        self.assertEqual(actions.path_text([moved]), str(moved.resolve()))

    def test_zip_slip_refused(self):
        evil = self.dir / 'evil.zip'
        with zipfile.ZipFile(evil, 'w') as z:
            z.writestr('../outside.txt', 'x')
        with self.assertRaises(ConversionError):
            extract(Job(), str(evil), str(self.dir))
        self.assertFalse((self.dir.parent / 'outside.txt').exists())

    def test_settings_roundtrip(self):
        os.environ['XDG_CONFIG_HOME'] = str(self.dir)
        s = settings.load()
        self.assertEqual(s['dock_side'], 'right')
        s['dock_side'] = 'left'
        settings.save(s)
        self.assertEqual(settings.load()['dock_side'], 'left')
        s['output'], s['output_folder'] = 'folder', str(self.dir / 'out')
        self.assertEqual(settings.output_folder(s, '/x/a.png'), self.dir / 'out')

    def test_subtitle_parsing(self):
        cues = _parse_cues('WEBVTT\n\n01:02.500 --> 01:04.000\nHi\n\n1\n00:00:01,000 --> 00:00:02,000\nA\nB\n')
        self.assertEqual(cues[0], ('01:02.500', '01:04.000', ['Hi']))
        self.assertEqual(cues[1][2], ['A', 'B'])


if __name__ == '__main__':
    unittest.main(verbosity=1)
