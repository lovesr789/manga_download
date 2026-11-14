from pathlib import Path
import tempfile
import subprocess
import sys
import threading
import time
import unittest
from unittest.mock import patch

from video_gui import VideoApp, VideoCancelled, run_video_job


URL = "https://rouvb1.xyz/s/series123"
SOURCE = ('series:{id:"series123",name:"測試劇集",episodeCount:3},episodes:['
          '{id:"ep1",name:"第一集",episode:1},'
          '{id:"ep2",name:"第二集",episode:2},'
          '{id:"ep3",name:"第三集",episode:3}]')


class VideoGuiTests(unittest.TestCase):
    def setUp(self):
        self.app = VideoApp()
        self.app.withdraw()
        self.addCleanup(self.app.destroy)
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.app.destination.set(temporary.name)

    def finish_work(self):
        deadline = time.monotonic() + 5
        while self.app.busy and time.monotonic() < deadline:
            self.app.update()
            time.sleep(0.01)
        self.assertFalse(self.app.busy)

    def load_series(self):
        self.app.url.set(URL)
        with patch('video_gui.fetch_page', return_value=SOURCE):
            self.app.load()
            self.finish_work()

    def test_load_and_download_only_selected_in_episode_order(self):
        self.load_series()
        self.assertEqual(self.app.tree.get_children(), ('1', '2', '3'))
        self.assertFalse(self.app.tree.selection())
        self.app.tree.selection_set('3', '1')
        with tempfile.TemporaryDirectory() as folder, patch('video_gui.run_video_job') as job:
            self.app.destination.set(folder)
            self.app.download()
            self.finish_work()
            self.assertEqual([call.args[0] for call in job.call_args_list],
                             ['https://rouvb1.xyz/v/ep1', 'https://rouvb1.xyz/v/ep3'])
            self.assertEqual(job.call_args.args[1], Path(folder) / '測試劇集 [series123]')
        self.assertEqual(self.app.tree.set('1', 'state'), '完成')
        self.assertEqual(self.app.tree.set('2', 'state'), '尚未下載')
        self.assertEqual(self.app.tree.set('3', 'state'), '完成')

    def test_select_all_and_invalidate_old_catalog(self):
        self.load_series()
        self.app.select_all(True)
        self.assertEqual(len(self.app.tree.selection()), 3)
        self.app.select_all(False)
        self.assertFalse(self.app.tree.selection())
        self.app.url.set('https://rouvb1.xyz/s/other')
        with patch('video_gui.run_video_job') as job:
            self.app.download()
            job.assert_not_called()
        self.assertFalse(self.app.loaded)

    def test_failure_continues_and_updates_state(self):
        self.load_series()
        self.app.select_all(True)
        with patch('video_gui.run_video_job', side_effect=[RuntimeError('失敗'), None, None]):
            self.app.download()
            self.finish_work()
        self.assertEqual(self.app.tree.set('1', 'state'), '失敗')
        self.assertEqual(self.app.tree.set('3', 'state'), '完成')
        self.assertIn('1 集失敗', self.app.status.get())

    def test_cancel_stops_batch_before_remaining_episodes(self):
        self.load_series()
        self.app.select_all(True)

        def wait_for_cancel(url, output, cancel, on_line):
            cancel.wait(2)
            raise VideoCancelled()

        with patch('video_gui.run_video_job', side_effect=wait_for_cancel) as job:
            self.app.download()
            self.app.stop()
            self.finish_work()
            self.assertLessEqual(job.call_count, 1)
        self.assertNotEqual(self.app.tree.set('3', 'state'), '完成')
        self.assertIn('已取消', self.app.status.get())

    def test_empty_selection_does_not_download(self):
        self.load_series()
        with patch('video_gui.messagebox.showinfo') as dialog, patch('video_gui.run_video_job') as job:
            self.app.download()
            dialog.assert_called_once()
            job.assert_not_called()

    def test_missing_dependencies_prevent_entire_batch(self):
        self.load_series()
        self.app.select_all(True)
        with patch('video_gui.check_video_dependencies', side_effect=RuntimeError('缺少套件')), \
                patch('video_gui.messagebox.showerror') as dialog, \
                patch('video_gui.run_video_job') as job:
            self.app.download()
            dialog.assert_called_once()
            job.assert_not_called()
        self.assertFalse(self.app.busy)
        self.assertEqual(self.app.tree.set('1', 'state'), '尚未下載')

    def test_update_folder_automatically_downloads_only_missing_episodes(self):
        folder = Path(self.app.destination.get()) / '舊劇名 [series123]'
        folder.mkdir()
        (folder / '第一集 [ep1].mp4').write_bytes(b'video')
        (folder / '第二集 [ep2].mp4.part').write_bytes(b'partial')
        with patch('video_gui.filedialog.askdirectory', return_value=str(folder)), \
                patch('video_gui.fetch_page', return_value=SOURCE), \
                patch('video_gui.run_video_job') as job:
            self.app.update_series()
            self.finish_work()
            self.assertEqual([call.args[0] for call in job.call_args_list],
                             ['https://rouvb1.xyz/v/ep2', 'https://rouvb1.xyz/v/ep3'])
            self.assertTrue(all(call.args[1] == folder for call in job.call_args_list))
        self.assertEqual(self.app.tree.set('1', 'state'), '已下載')
        self.assertEqual(self.app.tree.set('3', 'state'), '完成')
        self.assertTrue((folder / '.video-series.json').is_file())

    def test_update_all_current_does_not_start_downloader(self):
        folder = Path(self.app.destination.get()) / '劇集 [series123]'
        folder.mkdir()
        for number in (1, 2, 3):
            (folder / f'影片 [ep{number}].mp4').write_bytes(b'video')
        with patch('video_gui.filedialog.askdirectory', return_value=str(folder)), \
                patch('video_gui.fetch_page', return_value=SOURCE), \
                patch('video_gui.run_video_job') as job:
            self.app.update_series()
            self.finish_work()
            job.assert_not_called()
        self.assertIn('已是最新', self.app.status.get())

    def test_update_unknown_folder_reports_error(self):
        with patch('video_gui.filedialog.askdirectory', return_value=self.app.destination.get()), \
                patch('video_gui.messagebox.showerror') as dialog, \
                patch('video_gui.fetch_page') as fetch:
            self.app.update_series()
            self.finish_work()
            dialog.assert_called_once()
            fetch.assert_not_called()
        self.assertFalse(self.app.loaded)

    def batch_folder(self, name, completed=()):
        folder = Path(self.app.destination.get()) / name
        folder.mkdir()
        for number in completed:
            (folder / f'影片 [ep{number}].mp4').write_bytes(b'video')
        return folder

    def test_batch_updates_missing_and_latest_and_continues_bad_source(self):
        bad = self.batch_folder('A [broken]')
        (bad / '.video-series.json').write_text('{bad', encoding='utf-8')
        latest = self.batch_folder('B [latest]', (1, 2, 3))
        missing = self.batch_folder('C [missing]', (1,))
        self.batch_folder('其他資料夾')

        def fetch(url):
            return SOURCE.replace('series123', url.rsplit('/', 1)[-1])

        with patch('video_gui.filedialog.askdirectory', return_value=self.app.destination.get()), \
                patch('video_gui.fetch_page', side_effect=fetch) as page, \
                patch('video_gui.run_video_job') as download:
            self.app.update_all_series()
            self.finish_work()
        self.assertEqual(page.call_count, 2)
        self.assertEqual([call.args[0] for call in download.call_args_list],
                         ['https://rouvb1.xyz/v/ep2', 'https://rouvb1.xyz/v/ep3'])
        self.assertTrue(all(call.args[1] == missing for call in download.call_args_list))
        self.assertEqual(self.app.tree.get_children(), ('1', '2', '3'))
        self.assertEqual(self.app.tree.set('1', 'state'), '失敗')
        self.assertEqual(self.app.tree.set('2', 'state'), '已是最新')
        self.assertEqual(self.app.tree.set('3', 'state'), '補齊 2 集')
        self.assertIn('1 部失敗；共補下載 2 集', self.app.status.get())
        self.assertEqual(self.app.last_folder, missing.parent)
        self.assertFalse(self.app.loaded)
        self.assertTrue((latest / '.video-series.json').exists())

    def test_batch_episode_failure_continues_remaining_episodes_and_series(self):
        self.batch_folder('A [series123]', (1,))
        self.batch_folder('B [series456]', (1, 2))
        with patch('video_gui.filedialog.askdirectory', return_value=self.app.destination.get()), \
                patch('video_gui.fetch_page', side_effect=lambda url: SOURCE.replace(
                    'series123', url.rsplit('/', 1)[-1])), \
                patch('video_gui.run_video_job', side_effect=[RuntimeError('下載失敗'), None, None]) as download:
            self.app.update_all_series()
            self.finish_work()
        self.assertEqual(download.call_count, 3)
        self.assertEqual(self.app.tree.set('1', 'state'), '1 集失敗')
        self.assertEqual(self.app.tree.set('2', 'state'), '補齊 1 集')
        self.assertIn('共補下載 2 集', self.app.status.get())

    def test_batch_cancel_stops_before_next_series(self):
        self.batch_folder('A [series123]')
        self.batch_folder('B [series456]')
        started = threading.Event()

        def download(url, output, cancel, on_line):
            started.set()
            cancel.wait(2)
            raise VideoCancelled()

        with patch('video_gui.filedialog.askdirectory', return_value=self.app.destination.get()), \
                patch('video_gui.fetch_page', return_value=SOURCE) as fetch, \
                patch('video_gui.run_video_job', side_effect=download) as job:
            self.app.update_all_series()
            self.assertTrue(started.wait(2))
            self.app.stop()
            self.finish_work()
        self.assertEqual(fetch.call_count, 1)
        self.assertEqual(job.call_count, 1)
        self.assertEqual(self.app.tree.set('1', 'state'), '已取消')
        self.assertEqual(self.app.tree.set('2', 'state'), '未完成')
        self.assertIn('已取消', self.app.status.get())

    def test_batch_empty_folder_does_not_download(self):
        self.batch_folder('無來源資料夾')
        with patch('video_gui.filedialog.askdirectory', return_value=self.app.destination.get()), \
                patch('video_gui.run_video_job') as download:
            self.app.update_all_series()
            self.finish_work()
        download.assert_not_called()
        self.assertIn('找不到可更新的劇集', self.app.status.get())

    def test_batch_cancel_folder_picker_preserves_catalog(self):
        self.load_series()
        with patch('video_gui.filedialog.askdirectory', return_value=''):
            self.app.update_all_series()
        self.assertTrue(self.app.loaded)
        self.assertEqual(self.app.tree.get_children(), ('1', '2', '3'))

    def test_open_player_uses_downloaded_series_folder(self):
        folder = self.batch_folder('劇集 [series123]')
        self.app.last_folder = folder
        with patch('video_gui.importlib.util.find_spec', return_value=object()), \
                patch('video_gui.subprocess.Popen') as process:
            self.app.open_player()
        command = process.call_args.args[0]
        self.assertEqual(command[0], sys.executable)
        self.assertTrue(command[1].endswith('video_player.py'))
        self.assertEqual(command[2], str(folder))

    def test_open_player_reports_missing_dependency_without_launching(self):
        with patch('video_gui.importlib.util.find_spec', return_value=None), \
                patch('video_gui.messagebox.showerror') as dialog, \
                patch('video_gui.subprocess.Popen') as process:
            self.app.open_player()
        dialog.assert_called_once()
        process.assert_not_called()


class VideoProcessTests(unittest.TestCase):
    def test_cancel_terminates_running_download_process(self):
        cancel = threading.Event()
        original_popen = subprocess.Popen
        children = []

        def start_fake_download(*args, **kwargs):
            process = original_popen(
                [sys.executable, '-u', '-c',
                 "import time; print('ready', flush=True); time.sleep(30)"], **kwargs)
            children.append(process)
            return process

        with patch('video_gui.subprocess.Popen', side_effect=start_fake_download):
            # taskkill uses Popen internally too; retain the real implementation there.
            original_run = subprocess.run

            def run_taskkill(*args, **kwargs):
                with patch('subprocess.Popen', original_popen):
                    return original_run(*args, **kwargs)

            with patch('video_gui.subprocess.run', side_effect=run_taskkill):
                with self.assertRaises(VideoCancelled):
                    run_video_job(URL, Path('videos'), cancel, lambda line: cancel.set())
        self.assertEqual(len(children), 1)
        self.assertIsNotNone(children[0].poll())

    def test_cancelled_job_never_launches_a_process(self):
        cancel = threading.Event()
        cancel.set()
        with patch('video_gui.subprocess.Popen') as process:
            with self.assertRaises(VideoCancelled):
                run_video_job(URL, Path('videos'), cancel, lambda line: None)
            process.assert_not_called()


if __name__ == '__main__':
    unittest.main()
