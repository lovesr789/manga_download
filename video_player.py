"""Desktop local series player with automatic next episode and playback memory."""
import sys
from pathlib import Path

try:
    from PySide6.QtCore import Qt, QTimer, QUrl, Signal, QByteArray
    from PySide6.QtGui import QShortcut, QKeySequence, QFont
    from PySide6.QtMultimedia import QAudioOutput, QMediaPlayer, QMediaMetaData
    from PySide6.QtMultimediaWidgets import QVideoWidget
    from PySide6.QtWidgets import (QApplication, QMainWindow, QWidget, QVBoxLayout,
                                  QHBoxLayout, QPushButton, QLabel, QSlider, QComboBox,
                                  QCheckBox, QListWidget, QListWidgetItem, QFileDialog,
                                  QSplitter)
except ImportError:
    raise SystemExit('請先安裝播放器套件：python -m pip install -r requirements-player.txt')

from video_library import PlaybackMemory, scan_library, time_label


class VideoSurface(QVideoWidget):
    double_clicked = Signal()
    clicked = Signal()
    volume_step = Signal(int)

    def __init__(self):
        super().__init__()
        self.click_timer = QTimer(self)
        self.click_timer.setSingleShot(True)
        self.click_timer.setInterval(QApplication.doubleClickInterval())
        self.click_timer.timeout.connect(self.clicked)
        self.ignore_release = False

    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            self.click_timer.stop()
            self.ignore_release = True
            self.double_clicked.emit()
        event.accept()

    def mouseReleaseEvent(self, event):
        if event.button() == Qt.MouseButton.LeftButton:
            if self.ignore_release:
                self.ignore_release = False
            else:
                self.click_timer.start()
        event.accept()

    def wheelEvent(self, event):
        self.volume_step.emit(5 if event.angleDelta().y() > 0 else -5)
        event.accept()


class VideoPlayer(QMainWindow):
    def __init__(self, initial_path=None, memory=None):
        super().__init__()
        self.memory = memory if memory is not None else PlaybackMemory()
        self.groups = []
        self.group = None
        self.current_path = None
        self.finished = False
        self.pending_seek = None
        self.library_root = None
        self._closing = False
        self.resize(1200, 800)
        self.setFont(QFont('Microsoft JhengHei UI', 10))
        self.setMinimumSize(860, 540)
        self.setWindowTitle('劇集播放器')
        self.player = QMediaPlayer(self)
        self.audio = QAudioOutput(self)
        self.player.setAudioOutput(self.audio)

        central = QWidget()
        self.setCentralWidget(central)
        layout = QVBoxLayout(central)
        self.toolbar = QWidget()
        top = QHBoxLayout(self.toolbar)
        top.setContentsMargins(0, 0, 0, 0)
        for text, command in [('開啟資料夾', self.choose_folder), ('開啟影片', self.choose_file),
                              ('重新掃描', self.refresh_library), ('顯示／隱藏集數', self.toggle_sidebar)]:
            button = QPushButton(text)
            button.clicked.connect(command)
            top.addWidget(button)
        top.addStretch()
        layout.addWidget(self.toolbar)
        self.splitter = QSplitter()
        self.sidebar = QWidget()
        side = QVBoxLayout(self.sidebar)
        side.setContentsMargins(0, 0, 6, 0)
        side.addWidget(QLabel('劇集與播放清單（雙擊集數播放）'))
        self.series_box = QComboBox()
        side.addWidget(self.series_box)
        self.episode_list = QListWidget()
        side.addWidget(self.episode_list)
        resume = QPushButton('繼續上次觀看')
        resume.clicked.connect(self.continue_series)
        side.addWidget(resume)
        self.splitter.addWidget(self.sidebar)
        self.surface = VideoSurface()
        self.surface.setStyleSheet('background: black;')
        self.splitter.addWidget(self.surface)
        self.splitter.setSizes([280, 900])
        self.splitter.setStretchFactor(1, 1)
        self.player.setVideoOutput(self.surface)
        layout.addWidget(self.splitter, 1)
        self.now_playing = QLabel('選擇劇集資料夾或影片開始播放')
        self.now_playing.setWordWrap(True)
        layout.addWidget(self.now_playing)

        timeline = QHBoxLayout()
        self.clock = QLabel('00:00 / 00:00')
        self.seek = QSlider(Qt.Orientation.Horizontal)
        self.seek.setRange(0, 0)
        self.seek.setTracking(False)
        self.seek.sliderReleased.connect(self.seek_to_slider)
        self.seek.valueChanged.connect(self.slider_changed)
        timeline.addWidget(self.clock)
        timeline.addWidget(self.seek, 1)
        layout.addLayout(timeline)
        controls = QHBoxLayout()
        self.previous_button = QPushButton('上一集')
        self.previous_button.clicked.connect(lambda: self.change_episode(-1))
        controls.addWidget(self.previous_button)
        self.play_button = QPushButton('播放')
        self.play_button.clicked.connect(self.toggle_play)
        controls.addWidget(self.play_button)
        self.next_button = QPushButton('下一集')
        self.next_button.clicked.connect(lambda: self.change_episode(1))
        controls.addWidget(self.next_button)
        for text, command in [('−10 秒', lambda: self.seek_relative(-10000)),
                              ('＋10 秒', lambda: self.seek_relative(10000)),
                              ('從頭播放', self.restart)]:
            button = QPushButton(text)
            button.clicked.connect(command)
            controls.addWidget(button)
        self.mute = QCheckBox('靜音')
        self.mute.setChecked(self.memory.settings['muted'])
        controls.addWidget(self.mute)
        self.volume_text = QLabel()
        controls.addWidget(self.volume_text)
        self.volume = QSlider(Qt.Orientation.Horizontal)
        self.volume.setRange(0, 100)
        self.volume.setFixedWidth(110)
        self.volume.setValue(self.memory.settings['volume'])
        controls.addWidget(self.volume)
        full = QPushButton('全螢幕')
        full.clicked.connect(self.toggle_fullscreen)
        controls.addWidget(full)
        layout.addLayout(controls)

        options = QHBoxLayout()
        self.auto_next = QCheckBox('自動播放下一集')
        self.auto_next.setChecked(self.memory.settings['auto_next'])
        options.addWidget(self.auto_next)
        options.addWidget(QLabel('速度'))
        self.speed = QComboBox()
        for rate in (.5, .75, 1, 1.25, 1.5, 1.75, 2):
            self.speed.addItem(f'{rate:g}×', rate)
        rate = self.memory.settings['rate']
        if self.speed.findData(rate) == -1:
            self.speed.addItem(f'{rate:g}×', rate)
        self.speed.setCurrentIndex(self.speed.findData(rate))
        options.addWidget(self.speed)
        options.addWidget(QLabel('音軌'))
        self.audio_tracks = QComboBox()
        options.addWidget(self.audio_tracks, 1)
        options.addWidget(QLabel('字幕'))
        self.subtitle_tracks = QComboBox()
        options.addWidget(self.subtitle_tracks, 1)
        layout.addLayout(options)
        help_text = QLabel('空白鍵：播放／暫停　← →：10 秒　↑ ↓：音量　M：靜音　F：全螢幕　Esc：退出全螢幕　PgUp / PgDn：換集')
        help_text.setWordWrap(True)
        layout.addWidget(help_text)
        self.setStyleSheet('QMainWindow {background: #20242b;} QWidget {color: #e4e8ef;}'
                           'QPushButton, QComboBox {padding: 6px; background: #343c49; border: 1px solid #4a5565; border-radius: 4px;}'
                           'QPushButton:hover {background: #47566d;} QListWidget {background: #171c24; border: 0;}'
                           'QComboBox QAbstractItemView {background: #171c24; color: #e4e8ef;}'
                           'QListWidget::item {padding: 8px;} QListWidget::item:selected {background: #285c99;}'
                           'QLabel, QCheckBox {background: transparent;}')

        self.save_timer = QTimer(self)
        self.save_timer.setSingleShot(True)
        self.save_timer.setInterval(350)
        self.save_timer.timeout.connect(self.save_memory)
        self.checkpoint_timer = QTimer(self)
        self.checkpoint_timer.setInterval(5000)
        self.checkpoint_timer.timeout.connect(self.checkpoint)
        self.checkpoint_timer.start()
        self.volume.valueChanged.connect(self.apply_preferences)
        self.mute.toggled.connect(self.apply_preferences)
        self.speed.currentIndexChanged.connect(self.apply_preferences)
        self.auto_next.toggled.connect(self.apply_preferences)
        self.series_box.currentIndexChanged.connect(self.select_series)
        self.episode_list.itemActivated.connect(self.play_selected)
        self.surface.double_clicked.connect(self.toggle_fullscreen)
        self.surface.clicked.connect(self.toggle_play)
        self.surface.volume_step.connect(self.adjust_volume)
        self.player.positionChanged.connect(self.position_changed)
        self.player.durationChanged.connect(self.duration_changed)
        self.player.seekableChanged.connect(lambda _: self.apply_resume())
        self.player.mediaStatusChanged.connect(self.media_status_changed)
        self.player.playbackStateChanged.connect(self.playback_state_changed)
        self.player.errorOccurred.connect(self.playback_error)
        self.player.tracksChanged.connect(self.populate_tracks)
        self.audio_tracks.currentIndexChanged.connect(lambda _: self.player.setActiveAudioTrack(
            self.audio_tracks.currentData() if self.audio_tracks.currentData() is not None else -1))
        self.subtitle_tracks.currentIndexChanged.connect(lambda _: self.player.setActiveSubtitleTrack(
            self.subtitle_tracks.currentData() if self.subtitle_tracks.currentData() is not None else -1))
        self.shortcuts = []
        for key, command in [('Space', self.toggle_play), ('Left', lambda: self.seek_relative(-10000)),
                             ('Right', lambda: self.seek_relative(10000)), ('Up', lambda: self.adjust_volume(5)),
                             ('Down', lambda: self.adjust_volume(-5)), ('M', lambda: self.mute.toggle()),
                             ('F', self.toggle_fullscreen), ('Escape', self.exit_fullscreen),
                             ('PgUp', lambda: self.change_episode(-1)), ('PgDown', lambda: self.change_episode(1)),
                             ('Ctrl+O', self.choose_file), ('Ctrl+L', self.choose_folder)]:
            shortcut = QShortcut(QKeySequence(key), self)
            shortcut.activated.connect(command)
            self.shortcuts.append(shortcut)
        self.apply_preferences()
        geometry = self.memory.settings.get('geometry')
        if isinstance(geometry, str):
            self.restoreGeometry(QByteArray.fromBase64(geometry.encode('ascii', errors='ignore')))
        self.statusBar().showMessage(self.memory.warning or '就緒；播放進度會每 5 秒自動儲存。')
        candidate = initial_path or self.memory.settings.get('last_root')
        if candidate:
            self.open_path(Path(candidate))

    def choose_folder(self):
        folder = QFileDialog.getExistingDirectory(self, '選擇劇集資料夾或影片總資料夾',
                                                  str(self.library_root or Path(__file__).parent / 'downloads' / 'videos'))
        if folder:
            self.open_path(Path(folder))

    def choose_file(self):
        path, _ = QFileDialog.getOpenFileName(self, '選擇影片', str(self.library_root or Path.home()),
                                             '影片 (*.mp4 *.mkv *.webm *.mov *.avi *.m4v *.ts)')
        if path:
            self.open_path(Path(path))

    def open_path(self, path, autoplay=True):
        try:
            groups = scan_library(path)
        except (OSError, ValueError) as exc:
            self.statusBar().showMessage(str(exc))
            return False
        if not groups:
            self.statusBar().showMessage('找不到已完成的影片；下載中的 .part 檔不會加入播放清單。')
            return False
        self.checkpoint()
        self.player.stop()
        self.current_path = None
        self.group = None
        self.pending_seek = None
        self.groups = groups
        self.library_root = path.resolve().parent if path.is_file() else path.resolve()
        self.memory.settings['last_root'] = str(self.library_root)
        desired = str(path.resolve()) if path.is_file() else self.memory.settings.get('last_video', '')
        group_index = next((i for i, group in enumerate(groups) if any(str(p) == desired for p in group.videos)), 0)
        self.series_box.blockSignals(True)
        self.series_box.clear()
        for group in groups:
            self.series_box.addItem(f'{group.title}（{len(group.videos)} 集）')
        self.series_box.setCurrentIndex(group_index)
        self.series_box.blockSignals(False)
        self.select_series(group_index, autoplay=False)
        if autoplay:
            index = (next((i for i, p in enumerate(self.group.videos) if str(p) == desired), 0)
                     if path.is_file() else self.resume_index())
            self.play_index(index)
        return True

    def refresh_library(self):
        if not self.library_root:
            self.choose_folder()
            return
        path = self.current_path
        position = self.player.position()
        playing = self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState
        if self.open_path(self.library_root, autoplay=False) and self.group:
            if path in self.group.videos:
                self.play_index(self.group.videos.index(path), autoplay=playing)
                self.pending_seek = position
                self.apply_resume()

    def select_series(self, index, autoplay=False):
        if index < 0 or index >= len(self.groups):
            return
        self.checkpoint()
        self.player.stop()
        self.current_path = None
        self.pending_seek = None
        self.player.setSource(QUrl())
        self.group = self.groups[index]
        self.populate_episodes()
        self.episode_list.setCurrentRow(self.resume_index())
        self.now_playing.setText(f'{self.group.title} · 選擇集數，或按「繼續上次觀看」。')
        if autoplay:
            self.continue_series()

    def populate_episodes(self):
        self.episode_list.clear()
        if self.group:
            for path in self.group.videos:
                entry = self.memory.entry(path)
                state = '已看完' if entry.get('finished') else (
                    f'續播 {time_label(self.memory.resume_position(path))}' if self.memory.resume_position(path) else '尚未觀看')
                item = QListWidgetItem(f'{path.stem}\n{state}')
                item.setToolTip(str(path))
                self.episode_list.addItem(item)

    def resume_index(self):
        if not self.group:
            return 0
        remembered = self.memory.settings.get('series_last', {})
        last = remembered.get(str(self.group.folder), '') if isinstance(remembered, dict) else ''
        for i, path in enumerate(self.group.videos):
            if str(path) == last:
                if self.memory.entry(path).get('finished') and i + 1 < len(self.group.videos):
                    return i + 1
                return i
        return next((i for i, path in enumerate(self.group.videos) if not self.memory.entry(path).get('finished')), 0)

    def continue_series(self):
        if self.group:
            self.play_index(self.resume_index())

    def play_selected(self, *_):
        self.play_index(self.episode_list.currentRow())

    def play_index(self, index, autoplay=True, from_start=False):
        if not self.group or not 0 <= index < len(self.group.videos):
            return
        self.checkpoint()
        self.player.stop()
        self.current_path = self.group.videos[index]
        self.finished = False
        self.pending_seek = 0 if from_start else self.memory.resume_position(self.current_path)
        self.episode_list.setCurrentRow(index)
        self.now_playing.setText(f'{self.group.title} · {self.current_path.stem}')
        self.setWindowTitle(f'{self.current_path.stem} — 劇集播放器')
        remembered = self.memory.settings.setdefault('series_last', {})
        if not isinstance(remembered, dict):
            remembered = self.memory.settings['series_last'] = {}
        remembered[str(self.group.folder)] = str(self.current_path)
        self.memory.settings['last_video'] = str(self.current_path)
        self.player.setSource(QUrl.fromLocalFile(str(self.current_path)))
        self.player.setPlaybackRate(self.speed.currentData())
        self.statusBar().showMessage('正在載入影片…')
        if autoplay:
            self.player.play()
        self.save_timer.start()

    def apply_resume(self):
        ready = self.player.mediaStatus() in (QMediaPlayer.MediaStatus.LoadedMedia,
                                             QMediaPlayer.MediaStatus.BufferingMedia,
                                             QMediaPlayer.MediaStatus.BufferedMedia)
        if ready and self.pending_seek is not None and self.player.duration() > 0 and self.player.isSeekable():
            position = min(self.pending_seek, max(0, self.player.duration() - 1000))
            self.pending_seek = None
            self.player.setPosition(position)

    def toggle_play(self):
        if self.player.playbackState() == QMediaPlayer.PlaybackState.PlayingState:
            self.player.pause()
        elif self.current_path:
            if self.finished:
                self.restart()
            else:
                self.player.play()
        else:
            self.play_selected()

    def change_episode(self, delta):
        if not self.group:
            return
        index = self.group.videos.index(self.current_path) if self.current_path in self.group.videos else self.episode_list.currentRow()
        target = index + delta
        if 0 <= target < len(self.group.videos):
            self.play_index(target)
        else:
            self.statusBar().showMessage('已是這部劇的第一集。' if delta < 0 else '已是這部劇的最後一集。')

    def restart(self):
        if self.group and self.current_path in self.group.videos:
            self.play_index(self.group.videos.index(self.current_path), from_start=True)

    def seek_relative(self, delta):
        if self.player.isSeekable():
            self.pending_seek = None
            self.finished = False
            self.player.setPosition(max(0, min(self.player.duration(), self.player.position() + delta)))

    def seek_to_slider(self):
        if self.player.isSeekable():
            self.pending_seek = None
            self.finished = False
            self.player.setPosition(self.seek.value())
            self.checkpoint()

    def slider_changed(self, value):
        if self.seek.isSliderDown():
            self.clock.setText(f'{time_label(value)} / {time_label(self.player.duration())}')
        elif self.current_path and self.pending_seek is None and self.player.isSeekable():
            self.finished = False
            self.player.setPosition(value)

    def position_changed(self, position):
        if not self.seek.isSliderDown():
            self.seek.blockSignals(True)
            self.seek.setValue(position)
            self.seek.blockSignals(False)
            self.clock.setText(f'{time_label(position)} / {time_label(self.player.duration())}')

    def duration_changed(self, duration):
        self.seek.setRange(0, duration)
        self.apply_resume()

    def playback_state_changed(self, state):
        self.play_button.setText('暫停' if state == QMediaPlayer.PlaybackState.PlayingState else '播放')
        if state == QMediaPlayer.PlaybackState.PausedState:
            self.checkpoint()

    def media_status_changed(self, status):
        if status in (QMediaPlayer.MediaStatus.LoadedMedia, QMediaPlayer.MediaStatus.BufferedMedia):
            self.apply_resume()
            self.statusBar().showMessage('播放進度與設定會自動儲存。')
        elif status == QMediaPlayer.MediaStatus.EndOfMedia and self.current_path:
            ended = self.current_path
            self.pending_seek = None
            self.finished = True
            self.checkpoint()
            self.populate_episodes()
            self.episode_list.setCurrentRow(self.group.videos.index(ended))
            if self.auto_next.isChecked() and self.group.videos.index(ended) + 1 < len(self.group.videos):
                QTimer.singleShot(0, lambda: self.change_episode(1) if not self._closing and
                                  self.current_path == ended and self.finished else None)
            else:
                self.statusBar().showMessage('本集播放完畢。' if not self.auto_next.isChecked() else '這部劇已播放完畢。')

    def playback_error(self, error, message):
        if error != QMediaPlayer.Error.NoError:
            self.statusBar().showMessage(f'無法播放：{message}。可選擇其他集數繼續觀看。')
            self.now_playing.setText(f'播放失敗：{self.current_path.name if self.current_path else ""} · {message}')

    def populate_tracks(self):
        for combo, tracks, active, subtitles in [
                (self.audio_tracks, self.player.audioTracks(), self.player.activeAudioTrack(), False),
                (self.subtitle_tracks, self.player.subtitleTracks(), self.player.activeSubtitleTrack(), True)]:
            combo.blockSignals(True)
            combo.clear()
            if subtitles:
                combo.addItem('關閉字幕', -1)
            for i, track in enumerate(tracks):
                title = track.stringValue(QMediaMetaData.Key.Title) or track.stringValue(QMediaMetaData.Key.Language)
                combo.addItem(title or f'{"字幕" if subtitles else "音軌"} {i + 1}', i)
            combo.setCurrentIndex(combo.findData(active))
            combo.setEnabled(bool(tracks))
            combo.blockSignals(False)

    def apply_preferences(self, *_):
        self.audio.setVolume(self.volume.value() / 100)
        self.audio.setMuted(self.mute.isChecked())
        self.player.setPlaybackRate(self.speed.currentData())
        self.volume_text.setText(f'音量 {self.volume.value()}%')
        self.memory.settings.update(volume=self.volume.value(), muted=self.mute.isChecked(),
                                    rate=self.speed.currentData(), auto_next=self.auto_next.isChecked())
        self.save_timer.start()

    def adjust_volume(self, step):
        self.volume.setValue(self.volume.value() + step)

    def toggle_sidebar(self):
        self.sidebar.setVisible(not self.sidebar.isVisible())

    def toggle_fullscreen(self):
        if self.isFullScreen():
            self.exit_fullscreen()
        else:
            self.showFullScreen()
            self.sidebar.hide()
            self.toolbar.hide()

    def exit_fullscreen(self):
        if self.isFullScreen():
            self.showNormal()
            self.sidebar.show()
            self.toolbar.show()

    def checkpoint(self):
        if self.current_path and self.pending_seek is None and self.player.duration() > 0:
            self.memory.record(self.current_path, self.player.position(), self.player.duration(), self.finished)
        self.save_memory()

    def save_memory(self):
        try:
            self.memory.save()
        except OSError as exc:
            self.statusBar().showMessage(f'無法儲存播放記錄：{exc}')

    def closeEvent(self, event):
        self.checkpoint_timer.stop()
        self.save_timer.stop()
        self.memory.settings['geometry'] = bytes(self.saveGeometry().toBase64()).decode('ascii')
        self.checkpoint()
        self._closing = True
        self.player.stop()
        self.player.setSource(QUrl())
        event.accept()


def main():
    app = QApplication(sys.argv)
    app.setApplicationName('劇集播放器')
    window = VideoPlayer(Path(sys.argv[1]) if len(sys.argv) > 1 else None)
    window.show()
    return app.exec()


if __name__ == '__main__':
    sys.exit(main())
