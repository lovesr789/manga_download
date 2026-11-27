"""Parse the manga site's public HTML without executing page scripts."""
from dataclasses import dataclass
from html.parser import HTMLParser
import json
import re
from urllib.parse import urljoin, urlsplit


SITE_HOST = "roum29.xyz"
LEGACY_SITE_HOST = "rouman5.com"
BOOK_HOSTS = {SITE_HOST, f"www.{SITE_HOST}", LEGACY_SITE_HOST, f"www.{LEGACY_SITE_HOST}"}


class SiteError(ValueError):
    pass


@dataclass(frozen=True)
class Chapter:
    index: int
    title: str
    url: str


@dataclass(frozen=True)
class Book:
    id: str
    title: str
    url: str
    chapters: tuple[Chapter, ...]


def book_url(value: str) -> str:
    parts = urlsplit(value.strip())
    match = re.fullmatch(r"/books/([A-Za-z0-9_-]+)(?:/\d+)?/?", parts.path)
    if parts.scheme != "https" or parts.netloc.lower() not in BOOK_HOSTS or not match:
        raise SiteError(f"請輸入 {SITE_HOST} 的 HTTPS 作品或章節網址。")
    return f"https://{SITE_HOST}/books/{match[1]}"


class CatalogParser(HTMLParser):
    def __init__(self, base: str):
        super().__init__(convert_charrefs=True)
        self.base = base
        self.chapters: dict[int, Chapter] = {}
        self.active: int | None = None
        self.parts: list[str] = []

    def handle_starttag(self, tag, attrs):
        attrs = dict(attrs)
        if tag == "a":
            self.active = None
            href = urljoin(self.base, attrs.get("href", ""))
            match = re.fullmatch(re.escape(self.base) + r"/(\d+)/?", href)
            if match and "site-chapter-link" in attrs.get("class", "").split():
                self.active = int(match[1])
                self.parts = []

    def handle_data(self, data):
        if self.active is not None:
            self.parts.append(data)

    def handle_endtag(self, tag):
        if tag == "a" and self.active is not None:
            title = " ".join("".join(self.parts).split())
            self.chapters[self.active] = Chapter(
                self.active, title or f"第 {self.active + 1} 話",
                f"{self.base}/{self.active}")
            self.active = None


def parse_catalog(source: str, url: str) -> Book:
    base = book_url(url)
    parser = CatalogParser(base)
    parser.feed(source)
    # The server serializes strings as JSON within a JavaScript object graph.
    # Decode only the string itself; never eval remote JavaScript.
    match = re.search(r'\bbook:\s*(?:\$R\[\d+\]\s*=\s*)?\{id:\s*"[^"\\]+",name:\s*("(?:\\.|[^"\\])*")', source)
    if not match or not parser.chapters:
        raise SiteError("找不到作品或章節目錄；網站格式可能已變更，或頁面需要驗證。")
    return Book(base.rsplit("/", 1)[-1], json.loads(match[1]), base,
                tuple(parser.chapters[i] for i in sorted(parser.chapters)))


def parse_images(source: str) -> tuple[str, ...]:
    match = re.search(r'\bimagePaths:\s*(?:\$R\[\d+\]\s*=\s*)?(?=\[)', source)
    if not match:
        raise SiteError("找不到章節圖片清單；網站格式可能已變更，或頁面需要驗證。")
    try:
        paths, _ = json.JSONDecoder().raw_decode(source[match.end():])
    except (ValueError, TypeError) as exc:
        raise SiteError("章節圖片清單格式無法辨識。") from exc
    if not isinstance(paths, list) or not paths:
        raise SiteError("此章節沒有可下載的圖片。")
    for path in paths:
        if not isinstance(path, str):
            raise SiteError("圖片清單含有無效網址。")
        parts = urlsplit(path)
        if parts.scheme != "https" or not parts.hostname or parts.username or parts.password:
            raise SiteError("圖片清單含有不支援的網址。")
    # Preserve the server's array order, including repeated images.
    return tuple(paths)
