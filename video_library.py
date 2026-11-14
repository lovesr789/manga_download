"""Local video discovery and persistent playback memory; no network access."""
import json
import math
from pathlib import Path
import re
from dataclasses import dataclass


VIDEO_EXTENSIONS = {'.mp4', '.mkv', '.webm', '.mov', '.avi', '.m4v', '.ts'}
DEFAULT_STATE = Path(__file__).resolve().parent / '.video-player' / 'state.json'


def natural_key(value):
    return tuple((0, int(part)) if part.isdigit() else (1, part.casefold())
                 for part in re.split(r'(\d+)', str(value)))


def video_id(path: Path) -> str:
    match = re.search(r'\[([A-Za-z0-9_-]+)\]$', path.stem)
    return match[1] if match else ''


def history_key(path: Path) -> str:
    identifier = video_id(path)
    return f'video:{identifier}' if identifier else str(path.resolve())


@dataclass(frozen=True)
class LocalSeries:
    folder: Path
    title: str
    videos: tuple[Path, ...]


def local_series(folder: Path) -> LocalSeries | None:
    paths = [p for p in folder.iterdir() if p.is_file() and
             p.suffix.lower() in VIDEO_EXTENSIONS and p.stat().st_size > 0 and
             not re.search(r'\.f\d+\.', p.name)]
    if not paths:
        return None
    title, order = folder.name, {}
    try:
        data = json.loads((folder / '.video-series.json').read_text(encoding='utf-8'))
        if isinstance(data.get('title'), str):
            title = data['title']
        for ep in data.get('episodes', []):
            order[str(ep['url']).rstrip('/').rsplit('/', 1)[-1]] = int(ep['number'])
    except (OSError, ValueError, KeyError, TypeError, AttributeError):
        pass  # Legacy folders and unrelated videos still play using natural order.

    def key(path):
        identifier = video_id(path)
        name = re.sub(r'\s*\[[A-Za-z0-9_-]+\]$', '', path.stem)
        match = re.search(r'第\s*(\d+)\s*[集話章]', name)
        number = order.get(identifier, int(match[1]) if match else None)
        return (0, number, natural_key(name)) if number is not None else (1, 0, natural_key(name))
    return LocalSeries(folder, title, tuple(sorted(paths, key=key)))


def scan_library(root: Path) -> list[LocalSeries]:
    root = root.expanduser().resolve()
    if root.is_file():
        root = root.parent
    if not root.is_dir():
        raise ValueError('找不到影片資料夾。')
    groups = []
    for folder in [root, *sorted((p for p in root.iterdir() if p.is_dir() and not p.is_symlink()),
                                 key=lambda p: natural_key(p.name))]:
        group = local_series(folder)
        if group:
            groups.append(group)
    return groups


def bounded_number(value, default, low, high):
    try:
        value = float(value)
        return max(low, min(high, value)) if math.isfinite(value) else default
    except (ValueError, TypeError):
        return default


class PlaybackMemory:
    def __init__(self, path=DEFAULT_STATE):
        self.path = Path(path)
        self.warning = ''
        try:
            self.data = json.loads(self.path.read_text(encoding='utf-8'))
            if not isinstance(self.data, dict):
                raise ValueError('invalid state')
        except FileNotFoundError:
            self.data = {}
        except (OSError, ValueError):
            self.data = {}
            self.warning = '無法讀取上次播放記錄，這次使用預設設定。'
        settings = self.data.get('settings', {})
        self.settings = settings if isinstance(settings, dict) else {}
        history = self.data.get('history', {})
        self.history = history if isinstance(history, dict) else {}
        self.settings['volume'] = round(bounded_number(self.settings.get('volume'), 65, 0, 100))
        self.settings['rate'] = bounded_number(self.settings.get('rate'), 1, .25, 3)
        for key, default in [('muted', False), ('auto_next', True)]:
            self.settings[key] = self.settings.get(key) if isinstance(self.settings.get(key), bool) else default

    def record(self, path, position, duration, finished=False):
        self.history[history_key(path)] = {'position': max(0, int(position)),
                                         'duration': max(0, int(duration)), 'finished': bool(finished)}
        self.settings['last_video'] = str(path.resolve())

    def entry(self, path):
        value = self.history.get(history_key(path), {})
        return value if isinstance(value, dict) else {}

    def resume_position(self, path):
        entry = self.entry(path)
        if entry.get('finished'):
            return 0
        return int(bounded_number(entry.get('position'), 0, 0, 10**12))

    def save(self):
        self.path.parent.mkdir(parents=True, exist_ok=True)
        temp = self.path.with_suffix('.json.tmp')
        temp.write_text(json.dumps({'settings': self.settings, 'history': self.history},
                                   ensure_ascii=False, indent=2), encoding='utf-8')
        temp.replace(self.path)


def time_label(milliseconds):
    seconds = max(0, int(milliseconds)) // 1000
    hours, remainder = divmod(seconds, 3600)
    minutes, seconds = divmod(remainder, 60)
    return f'{hours}:{minutes:02}:{seconds:02}' if hours else f'{minutes:02}:{seconds:02}'
