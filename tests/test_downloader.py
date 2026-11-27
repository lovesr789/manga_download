import json
from http.client import IncompleteRead
from pathlib import Path
import tempfile
import threading
import unittest
from unittest.mock import patch

from manga_downloader.download import (
    Cancelled, Client, book_folder, download_chapter, image_extension, safe_name)
from manga_downloader.reader import write_reader
from manga_downloader.site import Book, Chapter, SiteError, book_url, parse_catalog, parse_images


BASE = "https://roum29.xyz/books/test-id"
CHAPTER = Chapter(9, "章節 / 十", BASE + "/9")
BOOK = Book("test-id", "測試作品", BASE, (CHAPTER,))
URLS = ("https://cdn.example/z.jpg", "https://cdn.example/a.png")
JPEG = b"\xff\xd8\xff" + b"test-image" * 20
PNG = b"\x89PNG\r\n\x1a\n" + b"second-image" * 20


class FakeClient(Client):
    def __init__(self):
        super().__init__(threading.Event(), delay=0)
        self.downloads = []
        self.urls = URLS

    def images(self, chapter):
        return self.urls

    def request(self, url, referer, target=None):
        self.check()
        self.downloads.append(url)
        target.write_bytes(JPEG if url == URLS[0] else PNG)
        return b""


class ParserTests(unittest.TestCase):
    def test_url_normalization_and_rejection(self):
        self.assertEqual(book_url(BASE + "/9?test=1#x"), BASE)
        self.assertEqual(book_url("https://www.roum29.xyz/books/test-id/9"), BASE)
        self.assertEqual(book_url("https://rouman5.com/books/test-id/9"), BASE)
        for url in ("http://roum29.xyz/books/test", "https://roum29.xyz.evil/books/id",
                    "https://roum29.xyz@evil/books/id", "https://roum29.xyz/books/../id"):
            with self.assertRaises(SiteError):
                book_url(url)

    def test_catalog_numeric_order_ignores_navigation_and_decodes(self):
        source = r'''<script>book:$R[1]={id:"test-id",name:"\u6e2c\u8a66"}</script>
        <a href="/books/test-id/0">開始閱讀</a>
        <a class="site-chapter-link" href="/books/test-id/10"><b>第十一話</b></a>
        <a class="site-chapter-link active" href="/books/test-id/2">第三話 &amp; 後續</a>'''
        book = parse_catalog(source, BASE + "/9")
        self.assertEqual(book.title, "測試")
        self.assertEqual([c.index for c in book.chapters], [2, 10])
        self.assertEqual(book.chapters[0].title, "第三話 & 後續")

    def test_images_preserve_order_and_duplicates_exclude_ad(self):
        source = 'ads:["https://ad.example/a"],imagePaths:$R[25]=' + json.dumps([*URLS, URLS[0]])
        self.assertEqual(parse_images(source), (*URLS, URLS[0]))
        for invalid in ('imagePaths:[]', 'imagePaths:["/loading.jpg"]',
                        'imagePaths:["javascript:alert(1)"]', 'imagePaths:[1]', 'no list'):
            with self.assertRaises(SiteError):
                parse_images(invalid)

    def test_safe_names_and_non_image_rejection(self):
        self.assertEqual(safe_name('../CON:foo? '), '_CON_foo_')
        self.assertEqual(safe_name('CON'), '_CON')
        self.assertNotIn('/', safe_name('a/b'))
        with self.assertRaises(SiteError):
            image_extension(b'<html>blocked</html>')


class DownloadTests(unittest.TestCase):
    def setUp(self):
        self.temp = tempfile.TemporaryDirectory()
        self.root = Path(self.temp.name)
        self.client = FakeClient()

    def tearDown(self):
        self.temp.cleanup()

    def download(self, callback=lambda *args: None):
        return download_chapter(self.client, BOOK, CHAPTER, self.root, callback)

    def test_order_resume_corruption_and_changed_source(self):
        folder = self.download()
        self.assertEqual(self.client.downloads, list(URLS))
        self.assertEqual((folder / '0001.jpg').read_bytes(), JPEG)
        self.assertEqual((folder / '0002.png').read_bytes(), PNG)
        reader = (folder / 'reader.html').read_text(encoding='utf-8')
        self.assertLess(reader.index('0001.jpg'), reader.index('0002.png'))
        self.client.downloads.clear()
        self.download()
        self.assertEqual(self.client.downloads, [])
        (folder / '0001.jpg').write_bytes(b'corrupt')
        self.download()
        self.assertEqual(self.client.downloads, [URLS[0]])
        self.client.downloads.clear()
        self.client.urls = (URLS[0], 'https://cdn.example/revised.png')
        self.download()
        self.assertEqual(self.client.downloads, [self.client.urls[1]])

    def test_cancel_and_resume(self):
        def cancel_after_first(*args):
            self.client.cancel.set()
        with self.assertRaises(Cancelled):
            self.download(cancel_after_first)
        self.assertFalse(list(self.root.rglob('*.part')))
        self.assertFalse(list(self.root.rglob('reader.html')))
        self.client.cancel.clear()
        self.client.downloads.clear()
        folder = self.download()
        self.assertEqual(self.client.downloads, [URLS[1]])
        self.assertTrue(json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))['complete'])

    def test_resume_after_site_domain_change(self):
        folder = self.download()
        manifest = folder / 'manifest.json'
        data = json.loads(manifest.read_text(encoding='utf-8'))
        data['chapter_url'] = 'https://rouman5.com/books/test-id/9'
        manifest.write_text(json.dumps(data), encoding='utf-8')
        self.client.downloads.clear()
        self.download()
        self.assertEqual(self.client.downloads, [])
        self.assertEqual(json.loads(manifest.read_text(encoding='utf-8'))['chapter_url'], CHAPTER.url)

    def test_invalid_response_not_committed(self):
        def invalid(url, referer, target):
            target.write_bytes(b'<html>captcha</html>')
        self.client.request = invalid
        with self.assertRaises(SiteError):
            self.download()
        self.assertFalse(list(self.root.rglob('*.part')))
        self.assertFalse(list(self.root.rglob('*.jpg')))

    def test_untrusted_manifest_path_not_read(self):
        folder = self.download()
        manifest = folder / 'manifest.json'
        data = json.loads(manifest.read_text(encoding='utf-8'))
        data['pages']['1']['file'] = '../../outside.jpg'
        manifest.write_text(json.dumps(data), encoding='utf-8')
        self.client.downloads.clear()
        self.download()
        self.assertEqual(self.client.downloads, [URLS[0]])

    def test_reader_escapes_title(self):
        write_reader(self.root, '<script>bad</script>', ['0001.jpg'])
        source = (self.root / 'reader.html').read_text(encoding='utf-8')
        self.assertNotIn('<script>bad</script>', source)
        self.assertIn('&lt;script&gt;bad&lt;/script&gt;', source)


class TransportTests(unittest.TestCase):
    def test_truncated_response_retried_then_succeeds(self):
        class Response:
            def __init__(self, body):
                self.body = body
                self.headers = {'Content-Length': str(len(JPEG))}
            def __enter__(self): return self
            def __exit__(self, *args): pass
            def read(self, size):
                body, self.body = self.body, b''
                return body
        client = Client(threading.Event(), delay=0)
        with patch('manga_downloader.download.urlopen', side_effect=[Response(b'bad'), Response(JPEG)]) as request:
            with patch.object(client.cancel, 'wait', return_value=False):
                self.assertEqual(client.request(URLS[0], BASE), JPEG)
        self.assertEqual(request.call_count, 2)

    def test_cancel_prevents_request(self):
        client = Client(threading.Event(), delay=0)
        client.cancel.set()
        with patch('manga_downloader.download.urlopen') as request:
            with self.assertRaises(Cancelled):
                client.request(URLS[0], BASE)
            request.assert_not_called()

    def test_incomplete_read_is_retried(self):
        client = Client(threading.Event(), delay=0)
        with patch('manga_downloader.download.urlopen', side_effect=IncompleteRead(b'partial')) as request:
            with patch.object(client.cancel, 'wait', return_value=False):
                with self.assertRaises(SiteError):
                    client.request(URLS[0], BASE)
        self.assertEqual(request.call_count, 3)


if __name__ == '__main__':
    unittest.main()
