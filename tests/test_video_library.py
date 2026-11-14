import json
from pathlib import Path
import tempfile
import unittest

from video_library import PlaybackMemory, scan_library, history_key, time_label


class LibraryTests(unittest.TestCase):
    def setUp(self):
        temp = tempfile.TemporaryDirectory()
        self.addCleanup(temp.cleanup)
        self.root = Path(temp.name)

    def video(self, folder, name):
        path = folder / name
        path.write_bytes(b'video')
        return path

    def test_natural_episode_sort_and_exclude_unfinished_files(self):
        folder = self.root / '劇集'
        folder.mkdir()
        for name in ('劇 · 第10集 [xyz1].mp4', '劇 · 第2集 [abc99].mp4',
                     '劇 · 第1集 [zz12].mp4', '劇 · 第3集.mp4.part', '劇.f137.mp4'):
            self.video(folder, name)
        (folder / '空白.mp4').touch()
        groups = scan_library(self.root)
        self.assertEqual(len(groups), 1)
        self.assertEqual([p.name.split('第')[1].split('集')[0] for p in groups[0].videos], ['1', '2', '10'])

    def test_source_metadata_orders_titles_without_episode_numbers(self):
        first = self.video(self.root, 'Z 開始 [one].mp4')
        second = self.video(self.root, 'A 結尾 [two].mp4')
        (self.root / '.video-series.json').write_text(json.dumps({
            'title': '正式劇名', 'episodes': [{'number': 1, 'url': 'https://rouvb1.xyz/v/one'},
                                          {'number': 2, 'url': 'https://rouvb1.xyz/v/two'}]}), encoding='utf-8')
        group = scan_library(self.root)[0]
        self.assertEqual(group.title, '正式劇名')
        self.assertEqual(group.videos, (first, second))

    def test_corrupt_source_and_single_file_still_load(self):
        self.video(self.root, 'Episode 10.mp4')
        first = self.video(self.root, 'Episode 2.mp4')
        (self.root / '.video-series.json').write_text('{bad', encoding='utf-8')
        self.assertEqual(scan_library(first)[0].videos[0], first)

    def test_settings_and_progress_persist_and_follow_download_id_after_move(self):
        state = self.root / 'state.json'
        memory = PlaybackMemory(state)
        self.assertEqual(memory.settings['volume'], 65)
        memory.settings.update(volume=27, muted=True, rate=1.5, auto_next=False)
        video = self.video(self.root, '第1集 [episode123].mp4')
        memory.record(video, 45678, 100000)
        memory.save()
        loaded = PlaybackMemory(state)
        self.assertEqual(loaded.settings['volume'], 27)
        self.assertTrue(loaded.settings['muted'])
        self.assertEqual(loaded.settings['rate'], 1.5)
        self.assertFalse(loaded.settings['auto_next'])
        renamed = self.root / '搬家' / '新標題 [episode123].mp4'
        self.assertEqual(loaded.resume_position(renamed), 45678)
        loaded.record(video, 100000, 100000, finished=True)
        self.assertEqual(loaded.resume_position(video), 0)
        self.assertTrue(loaded.entry(video)['finished'])

    def test_bad_settings_recover_without_crashing(self):
        state = self.root / 'state.json'
        state.write_text('{invalid', encoding='utf-8')
        self.assertTrue(PlaybackMemory(state).warning)
        for settings in ([], {'volume': 'loud', 'rate': None},
                         {'volume': -5, 'rate': float('nan'), 'muted': 'yes'}):
            with self.subTest(settings=settings):
                state.write_text(json.dumps({'settings': settings, 'history': []}), encoding='utf-8')
                memory = PlaybackMemory(state)
                self.assertGreaterEqual(memory.settings['volume'], 0)
                self.assertLessEqual(memory.settings['volume'], 100)
                self.assertEqual(memory.settings['rate'], 1)
                self.assertIsInstance(memory.history, dict)

    def test_plain_files_have_distinct_history_and_time_format(self):
        self.assertNotEqual(history_key(self.root / 'A.mp4'), history_key(self.root / 'B.mp4'))
        self.assertEqual(time_label(65000), '01:05')
        self.assertEqual(time_label(3665000), '1:01:05')


if __name__ == '__main__':
    unittest.main()
