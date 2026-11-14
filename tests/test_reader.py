import json
from pathlib import Path
import tempfile
import unittest

from manga_downloader.reader import build_library, local_images


class ReaderTests(unittest.TestCase):
    def test_natural_order_and_nested_catalog_links(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            chapter = root / '作品 & 測試' / '第 2 章'
            chapter.mkdir(parents=True)
            for name in ('10.jpg', '2.png', '1.webp', 'ignore.part'):
                (chapter / name).write_bytes(b'image')
            self.assertEqual(local_images(chapter), ['1.webp', '2.png', '10.jpg'])
            index = build_library(root).read_text(encoding='utf-8')
            self.assertIn('%E4%BD%9C', index)
            self.assertIn('作品 &amp; 測試/第 2 章', index)
            page = (chapter / 'reader.html').read_text(encoding='utf-8')
            self.assertLess(page.index('1.webp'), page.index('2.png'))
            self.assertLess(page.index('2.png'), page.index('10.jpg'))
            self.assertIn('href="../../index.html"', page)

    def test_partial_manifest_order_excludes_stale_missing_and_unsafe_files(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for name in ('first.jpg', 'second.png', 'obsolete.jpg'):
                (root / name).write_bytes(b'image')
            manifest = {'complete': False, 'pages': {
                '10': {'file': 'second.png'}, '2': {'file': 'first.jpg'},
                '3': {'file': '../outside.jpg'}, '4': {'file': 'missing.jpg'},
                '5': {'file': '..\\outside.jpg'}, '6': {'file': 'reader.html'}}}
            source = json.dumps(manifest)
            (root / 'manifest.json').write_text(source, encoding='utf-8')
            self.assertEqual(local_images(root), ['first.jpg', 'second.png'])
            build_library(root)
            page = (root / 'reader.html').read_text(encoding='utf-8')
            self.assertIn('href="index.html"', page)
            self.assertNotIn('obsolete.jpg', page)
            self.assertEqual((root / 'manifest.json').read_text(encoding='utf-8'), source)

    def test_empty_folder_reports_error_without_creating_index(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            with self.assertRaises(ValueError):
                build_library(root)
            self.assertFalse((root / 'index.html').exists())
