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
