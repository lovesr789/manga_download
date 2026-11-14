"""Offline readers for downloaded or existing local images."""
from html import escape
import json
from pathlib import Path
import re
from urllib.parse import quote

IMAGE_EXTENSIONS = {'.jpg', '.jpeg', '.png', '.gif', '.webp', '.avif', '.bmp'}


def natural_key(value):
    return tuple((1, int(p)) if p.isdigit() else (0, p.casefold())
                 for p in re.split(r'(\d+)', str(value)))


def local_images(folder: Path) -> list[str]:
    try:
        pages = json.loads((folder / 'manifest.json').read_text(encoding='utf-8'))['pages']
        if not isinstance(pages, dict):
            raise ValueError('Invalid pages')
    except (OSError, ValueError, KeyError, TypeError):
        pages = None
    if pages is not None:
        names = []
        for key in sorted(pages, key=natural_key):
            entry = pages[key]
            name = entry.get('file') if isinstance(entry, dict) else None
            if (isinstance(name, str) and name and '/' not in name and '\\' not in name
                    and Path(name).suffix.lower() in IMAGE_EXTENSIONS
                    and (folder / name).is_file()):
                names.append(name)
        return names
    return sorted((p.name for p in folder.iterdir()
                   if p.is_file() and p.suffix.lower() in IMAGE_EXTENSIONS), key=natural_key)


def write_reader(folder: Path, title: str, files: list[str], index_href: str = '../index.html') -> None:
    images = '\n'.join(
        f'<img src="{quote(name, safe="")}" alt="第 {i} 張" loading="lazy">'
        for i, name in enumerate(files, 1))
    template = Path(__file__).with_name('reader.html').read_text(encoding='utf-8')
    (folder / 'reader.html').write_text(
        template.replace('__TITLE__', escape(title)).replace('__IMAGES__', images)
        .replace('__INDEX__', escape(index_href, quote=True)), encoding='utf-8')


def write_index(folder: Path, title: str, readers: list[Path] | None = None) -> None:
    if readers is None:
        readers = list(folder.glob('*/reader.html'))
    links = []
    for reader in sorted(readers, key=lambda p: natural_key(p.relative_to(folder))):
        label = reader.parent.relative_to(folder).as_posix()
        links.append(f'<li><a href="{quote(reader.relative_to(folder).as_posix())}">'
                     f'{escape(label if label != "." else title)}</a></li>')
    (folder / 'index.html').write_text(
        '<!doctype html><html lang="zh-Hant"><meta charset="utf-8">'
        '<meta name="viewport" content="width=device-width, initial-scale=1">'
        '<style>body{max-width:900px;margin:40px auto;padding:20px;background:#181b20;'
        'color:#eee;font:18px system-ui}a{color:#9cd6ff}li{margin:14px}</style>'
        f'<title>{escape(title)}</title><h1>{escape(title)}</h1>'
        '<p>選擇章節後，按「自動播放」依序換圖，或切換為連續捲動。</p>'
        f'<ol>{"".join(links)}</ol></html>', encoding='utf-8')


def build_library(folder: Path) -> Path:
    folder = folder.resolve()
    readers = []
    candidates = [folder, *(p for p in folder.rglob('*') if p.is_dir() and not p.is_symlink())]
    for chapter in sorted(candidates, key=natural_key):
        files = local_images(chapter)
        if files:
            depth = len(chapter.relative_to(folder).parts)
            write_reader(chapter, chapter.name, files, '../' * depth + 'index.html')
            readers.append(chapter / 'reader.html')
    if not readers:
        raise ValueError('這個資料夾內找不到可閱讀的圖片，請選擇圖片、作品或下載資料夾。')
    write_index(folder, folder.name, readers)
    return folder / 'index.html'
