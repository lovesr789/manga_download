import json
from pathlib import Path
import tempfile
import threading
import time
import unittest
from unittest.mock import patch

from manga_downloader.download import (BOOK_METADATA, Cancelled, Client, book_folder,
                                      book_url_from_folder, chapter_folder, download_chapter)
from manga_downloader.gui import App
from manga_downloader.site import Book, Chapter, SITE_HOST, SiteError


BASE = f'https://{SITE_HOST}/books/test-id'
CHAPTERS = tuple(Chapter(i, f'第{i + 1}話', f'{BASE}/{i}') for i in range(3))
BOOK = Book('test-id', '測試漫畫', BASE, CHAPTERS)
JPEG = b'\xff\xd8\xff' + b'valid-image' * 20


class UpdateClient(Client):
    def __init__(self, cancel=None):
        super().__init__(cancel if cancel is not None else threading.Event(), delay=0)
        self.downloads = []
        self.catalog_calls = []
        self.failing = set()

    def catalog(self, url):
        self.catalog_calls.append(url)
        return BOOK

    def images(self, chapter):
        self.check()
        if chapter.index in self.failing:
            raise SiteError('模擬章節讀取失敗')
        return tuple(f'https://cdn.example/{chapter.index}/{page}.jpg' for page in (1, 2))

    def request(self, url, referer, target=None):
        self.check()
        self.downloads.append(url)
        target.write_bytes(JPEG)
        return b''


class UpdateSourceTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.client = UpdateClient()

    def download(self, chapter=CHAPTERS[0], parent=None):
        return download_chapter(self.client, BOOK, chapter, self.root, lambda *args: None, parent=parent)

    def test_legacy_folder_name_and_renamed_manifest_source(self):
        folder = self.download()
        parent = folder.parent
        (parent / BOOK_METADATA).unlink()
        self.assertEqual(book_url_from_folder(parent), BASE)
        manifest = folder / 'manifest.json'
        value = json.loads(manifest.read_text(encoding='utf-8'))
        value['chapter_url'] = 'https://rouman5.com/books/test-id/0'
        manifest.write_text(json.dumps(value), encoding='utf-8')
        renamed = parent.rename(self.root / '自訂作品名稱')
        self.assertEqual(book_url_from_folder(renamed), BASE)
        self.client.downloads.clear()
        new_title = Chapter(0, '網站修改後的標題', CHAPTERS[0].url)
        updated = self.download(new_title, parent=renamed)
        self.assertEqual(updated.name, folder.name)
        self.assertEqual(updated.parent, renamed)
        self.assertFalse(self.client.downloads)
        self.assertTrue((renamed / BOOK_METADATA).is_file())

    def test_name_only_folder_is_supported_and_chapter_folder_is_rejected(self):
        parent = self.root / '舊作品 [test-id]'
        parent.mkdir()
        self.assertEqual(book_url_from_folder(parent), BASE)
        chapter = self.download(parent=parent)
        with self.assertRaisesRegex(SiteError, '單一章節'):
            book_url_from_folder(chapter)

    def test_mixed_or_corrupt_sources_are_reported(self):
        folder = self.download()
        foreign = folder.parent / 'other'
        foreign.mkdir()
        (foreign / 'manifest.json').write_text(json.dumps({
            'chapter_url': f'https://{SITE_HOST}/books/other/0'}), encoding='utf-8')
        with self.assertRaisesRegex(SiteError, '不同作品'):
            book_url_from_folder(folder.parent)
        (folder.parent / BOOK_METADATA).write_text('{bad', encoding='utf-8')
        with self.assertRaisesRegex(SiteError, '來源記錄損壞'):
            book_url_from_folder(folder.parent)

    def test_duplicate_chapter_folders_do_not_overwrite(self):
        folder = self.download()
        duplicate = folder.parent / '複製章節'
        duplicate.mkdir()
        (duplicate / 'manifest.json').write_bytes((folder / 'manifest.json').read_bytes())
        with self.assertRaisesRegex(SiteError, '多個資料夾'):
            chapter_folder(folder.parent, CHAPTERS[0])


class MangaUpdateGuiTests(unittest.TestCase):
    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.root = Path(temporary.name)
        self.app = App()
        self.app.withdraw()
        self.addCleanup(self.app.destroy)
        self.app.destination.set(str(self.root))
        self.client = UpdateClient(self.app.cancel)

    def finish(self):
        deadline = time.monotonic() + 5
        while self.app.busy and time.monotonic() < deadline:
            self.app.update()
            time.sleep(.01)
        self.assertFalse(self.app.busy)

    def update(self, parent):
        with patch('manga_downloader.gui.filedialog.askdirectory', return_value=str(parent)), \
                patch('manga_downloader.gui.Client', return_value=self.client):
            self.app.update_book()
            self.finish()

    def test_update_repairs_partial_and_new_chapters_then_reports_latest(self):
        first = download_chapter(self.client, BOOK, CHAPTERS[0], self.root, lambda *args: None)
        second = download_chapter(self.client, BOOK, CHAPTERS[1], self.root, lambda *args: None)
        (second / '0002.jpg').unlink()
        self.client.downloads.clear()
        self.update(first.parent)
        self.assertEqual(self.client.catalog_calls, [BASE])
        self.assertEqual(self.client.downloads, ['https://cdn.example/1/2.jpg',
                                               'https://cdn.example/2/1.jpg', 'https://cdn.example/2/2.jpg'])
        self.assertEqual(self.app.tree.set('0', 'state'), '已完整')
        self.assertEqual(self.app.tree.set('1', 'state'), '完成')
        self.assertIn('2 章新增或補齊', self.app.status.get())
        self.assertEqual(self.app.output_folder(), first.parent)
        self.assertFalse((first.parent / first.parent.name).exists())
        self.client.downloads.clear()
        self.update(first.parent)
        self.assertEqual(self.client.downloads, [])
        self.assertIn('已是最新', self.app.status.get())
        (first / '0001.jpg').write_bytes(b'corrupt')
        self.update(first.parent)
        self.assertEqual(self.client.downloads, ['https://cdn.example/0/1.jpg'])

    def test_failed_chapter_does_not_stop_later_chapters(self):
        parent = book_folder(self.root, BOOK)
        parent.mkdir()
        self.client.failing.add(1)
        self.update(parent)
        self.assertEqual(self.app.tree.set('1', 'state'), '失敗')
        self.assertEqual(self.app.tree.set('2', 'state'), '完成')
        self.assertIn('1 章失敗', self.app.status.get())

    def test_cancel_mid_chapter_and_resume(self):
        parent = book_folder(self.root, BOOK)
        parent.mkdir()
        original_request = self.client.request

        def cancel_after_first(*args, **kwargs):
            result = original_request(*args, **kwargs)
            self.app.cancel.set()
            return result

        with patch.object(self.client, 'request', side_effect=cancel_after_first):
            self.update(parent)
        self.assertIn('已取消', self.app.status.get())
        self.assertEqual(self.app.tree.set('0', 'state'), '已取消')
        self.assertEqual(len(self.client.downloads), 1)
        self.client.downloads.clear()
        self.update(parent)
        self.assertNotIn('https://cdn.example/0/1.jpg', self.client.downloads)
        self.assertEqual(len(self.client.downloads), 5)

    def test_unknown_folder_and_cancelled_picker_do_not_fetch(self):
        with patch('manga_downloader.gui.messagebox.showerror') as dialog:
            self.update(self.root)
        dialog.assert_called_once()
        self.assertEqual(self.client.catalog_calls, [])
        with patch('manga_downloader.gui.filedialog.askdirectory', return_value=''):
            self.app.update_book()
        self.assertFalse(self.app.busy)

    def test_changing_url_invalidates_loaded_book(self):
        self.app.book = BOOK
        self.app.url.set(f'https://{SITE_HOST}/books/other')
        self.assertIsNone(self.app.book)
        with patch('manga_downloader.gui.download_chapter') as download:
            self.app.download()
        download.assert_not_called()


if __name__ == '__main__':
    unittest.main()
