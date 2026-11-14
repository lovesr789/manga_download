import importlib.util
from pathlib import Path
import os
import subprocess
import tempfile
import unittest

from video_library import PlaybackMemory

HAS_PLAYER = importlib.util.find_spec('PySide6') is not None
HAS_FFMPEG = importlib.util.find_spec('imageio_ffmpeg') is not None

if HAS_PLAYER:
    from PySide6.QtWidgets import QApplication
    from PySide6.QtCore import QEventLoop, QTimer
    from PySide6.QtMultimedia import QMediaPlayer
    from video_player import VideoPlayer


@unittest.skipUnless(HAS_PLAYER and HAS_FFMPEG, '需要播放器與 FFmpeg 套件')
class PlayerTests(unittest.TestCase):
    @classmethod
    def setUpClass(cls):
        from imageio_ffmpeg import get_ffmpeg_exe
        cls.app = QApplication.instance() or QApplication([])
        cls.app.setQuitOnLastWindowClosed(False)
        cls.temp = tempfile.TemporaryDirectory()
        cls.root = Path(cls.temp.name)
        for name, duration in [('short.mp4', 1), ('long.mp4', 12)]:
            subprocess.run([get_ffmpeg_exe(), '-hide_banner', '-loglevel', 'error', '-f', 'lavfi',
                            '-i', 'color=c=black:s=160x90:r=10', '-f', 'lavfi', '-i', 'sine=frequency=440',
                            '-t', str(duration), '-c:v', 'libx264', '-pix_fmt', 'yuv420p', '-c:a', 'aac',
                            str(cls.root / name)], check=True, capture_output=True,
                           creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)

    @classmethod
    def tearDownClass(cls):
        cls.temp.cleanup()

    def setUp(self):
        temporary = tempfile.TemporaryDirectory()
        self.addCleanup(temporary.cleanup)
        self.folder = Path(temporary.name)
        self.memory = PlaybackMemory(self.folder / 'state.json')
        self.memory.settings['volume'] = 0
        self.window = VideoPlayer(memory=self.memory)
        self.addCleanup(self.cleanup_window)

    def cleanup_window(self):
        self.window.close()
        loop = QEventLoop()
        QTimer.singleShot(50, loop.quit)
        loop.exec()

    def wait_for(self, predicate, timeout=5):
        # Run a real Qt event loop: qWait can hold the GIL while FFmpeg emits signals.
        if predicate():
            return
        loop = QEventLoop()
        poll = QTimer()
        poll.setInterval(30)
        poll.timeout.connect(lambda: loop.quit() if predicate() else None)
        poll.start()
        deadline = QTimer()
        deadline.setSingleShot(True)
        deadline.timeout.connect(loop.quit)
        deadline.start(round(timeout * 1000))
        loop.exec()
        poll.stop()
        deadline.stop()
        self.assertTrue(predicate(), self.window.statusBar().currentMessage())

    def clips(self, short=False):
        library = self.folder / 'library'
        library.mkdir()
        data = (self.root / ('short.mp4' if short else 'long.mp4')).read_bytes()
        for name in ['第1集 [one].mp4', '第2集 [two].mp4']:
            (library / name).write_bytes(data)
        return library

    def test_volume_mute_speed_and_auto_next_restore_on_relaunch(self):
        self.window.volume.setValue(23)
        self.window.mute.setChecked(True)
        self.window.speed.setCurrentIndex(self.window.speed.findData(1.5))
        self.window.auto_next.setChecked(False)
        self.window.close()
        loaded = PlaybackMemory(self.memory.path)
        self.window = VideoPlayer(memory=loaded)
        self.assertEqual(self.window.volume.value(), 23)
        self.assertAlmostEqual(self.window.audio.volume(), .23, places=2)
        self.assertTrue(self.window.audio.isMuted())
        self.assertEqual(self.window.player.playbackRate(), 1.5)
        self.assertFalse(self.window.auto_next.isChecked())

    def test_real_playback_pause_seek_and_resume_after_relaunch(self):
        library = self.clips()
        self.assertTrue(self.window.open_path(library))
        self.wait_for(lambda: self.window.player.isSeekable() and self.window.pending_seek is None)
        self.window.player.pause()
        self.window.player.setPosition(4500)
        self.wait_for(lambda: self.window.player.position() >= 4500)
        self.window.close()
        self.window = VideoPlayer(memory=PlaybackMemory(self.memory.path))
        self.wait_for(lambda: self.window.pending_seek is None and self.window.player.position() >= 4500)
        self.window.player.pause()
        self.window.seek_relative(1000)
        self.assertGreaterEqual(self.window.player.position(), 5500)
        self.window.restart()
        self.wait_for(lambda: self.window.pending_seek is None and self.window.player.position() < 2000)

    def test_real_end_of_media_advances_and_stops_at_series_boundary(self):
        library = self.clips(short=True)
        other = library / '另一部劇'
        other.mkdir()
        (other / '第1集 [other].mp4').write_bytes((self.root / 'short.mp4').read_bytes())
        self.window.open_path(library)
        self.wait_for(lambda: self.window.current_path and '[two]' in self.window.current_path.name)
        self.assertTrue(self.memory.entry(library / '第1集 [one].mp4').get('finished'))
        self.wait_for(lambda: self.window.finished)
        self.assertEqual(self.window.current_path.parent, library)
        self.assertEqual(self.window.player.playbackState(), QMediaPlayer.PlaybackState.StoppedState)

    def test_auto_next_can_be_disabled(self):
        self.window.auto_next.setChecked(False)
        library = self.clips(short=True)
        self.window.open_path(library)
        self.wait_for(lambda: self.window.finished)
        self.assertEqual(self.window.current_path.name, '第1集 [one].mp4')

    def test_reopen_series_after_finishing_resumes_next_episode(self):
        library = self.clips()
        first = library / '第1集 [one].mp4'
        self.memory.record(first, 12000, 12000, finished=True)
        self.memory.settings['series_last'] = {str(library): str(first)}
        self.memory.settings['last_root'] = str(library)
        self.window.open_path(library)
        self.assertEqual(self.window.current_path.name, '第2集 [two].mp4')

    def test_refresh_preserves_pause_and_position_and_discovers_new_episode(self):
        library = self.clips()
        self.window.open_path(library)
        self.wait_for(lambda: self.window.pending_seek is None and self.window.player.isSeekable())
        self.window.player.pause()
        self.window.player.setPosition(3000)
        (library / '第3集 [three].mp4').write_bytes((self.root / 'long.mp4').read_bytes())
        self.window.refresh_library()
        self.wait_for(lambda: self.window.pending_seek is None and self.window.player.position() >= 3000)
        self.assertEqual(len(self.window.group.videos), 3)
        self.assertNotEqual(self.window.player.playbackState(), QMediaPlayer.PlaybackState.PlayingState)

    def test_empty_folder_keeps_current_playlist_and_fullscreen_exits(self):
        library = self.clips()
        self.window.open_path(library, autoplay=False)
        empty = self.folder / 'empty'
        empty.mkdir()
        self.assertFalse(self.window.open_path(empty))
        self.assertEqual(self.window.group.folder, library)
        self.window.show()
        self.window.toggle_fullscreen()
        self.assertTrue(self.window.isFullScreen())
        self.window.exit_fullscreen()
        self.assertFalse(self.window.isFullScreen())


if __name__ == '__main__':
    unittest.main()
