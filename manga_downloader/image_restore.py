"""Reproduce the site's public canvas strip layout, using local metadata only."""
import base64
import binascii
import hashlib
import json
from pathlib import Path
from urllib.parse import urlsplit

from PIL import Image


def source_url(path: Path) -> str:
    try:
        manifest = json.loads((path.parent / 'manifest.json').read_text(encoding='utf-8'))
        pages = manifest.get('pages', {})
        if not isinstance(pages, dict):
            return ''
        for entry in pages.values():
            if isinstance(entry, dict) and entry.get('file') == path.name:
                url = entry.get('url', '')
                return url if isinstance(url, str) else ''
    except (OSError, ValueError, AttributeError):
        pass
    return ''


def strip_count(url: str) -> int | None:
    path = urlsplit(url).path
    if 'sr:1' not in path.split('/'):
        return None
    encoded = path.rsplit('/', 1)[-1].rsplit('.', 1)[0]
    try:
        raw = base64.b64decode(encoded + '=' * (-len(encoded) % 4), validate=True)
    except (binascii.Error, ValueError) as exc:
        raise ValueError('圖片還原資訊無法辨識，請重新取得此章節的下載清單。') from exc
    # The site's md5(atob(...)) hashes the UTF-8 encoding of the binary JS string.
    digest = hashlib.md5(raw.decode('latin-1').encode('utf-8'), usedforsecurity=False).hexdigest()
    return int(digest[-2:], 16) % 10 + 5


def restore_image(image: Image.Image, url: str) -> Image.Image:
    count = strip_count(url)
    if count is None:
        return image
    width, height = image.size
    band, remainder = divmod(height, count)
    result = Image.new(image.mode, image.size)
    for index in range(count):
        source_y = height - band * (index + 1) - remainder
        target_y = band * index + (remainder if index else 0)
        size = band + (remainder if index == 0 else 0)
        if size:
            result.paste(image.crop((0, source_y, width, source_y + size)), (0, target_y))
    return result
