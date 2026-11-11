"""Sequential downloads, cancellable I/O, atomic files and verified resume."""
import hashlib
from http.client import IncompleteRead
import json
from pathlib import Path
import re
import threading
from urllib.error import HTTPError, URLError
from urllib.request import Request, urlopen

from .reader import write_index, write_reader
from .site import Book, Chapter, SiteError, book_url, parse_catalog, parse_images


class Cancelled(Exception):
    pass


def safe_name(value: str) -> str:
    value = re.sub(r'[<>:"/\\|?*\x00-\x1f]', "_", value).strip(" .")
    # Conservative length leaves room for chapter and image names on Windows.
    value = value[:60].rstrip(" .") or "未命名"
    if value.split(".")[0].upper() in {"CON", "PRN", "AUX", "NUL", *(
            f"{prefix}{i}" for prefix in ("COM", "LPT") for i in range(1, 10))}:
        value = "_" + value
    return value


def image_extension(data: bytes) -> str:
    if data.startswith(b"\xff\xd8\xff"):
        return ".jpg"
    if data.startswith(b"\x89PNG\r\n\x1a\n"):
        return ".png"
    if data.startswith((b"GIF87a", b"GIF89a")):
        return ".gif"
    if data[:4] == b"RIFF" and data[8:12] == b"WEBP":
        return ".webp"
    if data[4:8] == b"ftyp" and data[8:12] in (b"avif", b"avis"):
        return ".avif"
    raise SiteError("伺服器未回傳支援的圖片，可能是錯誤或驗證頁面。")


class Client:
    def __init__(self, cancel: threading.Event, delay: float = 0.3):
        self.cancel = cancel
        self.delay = delay

    def check(self):
        if self.cancel.is_set():
            raise Cancelled()

    def request(self, url: str, referer: str, target: Path | None = None) -> bytes:
        for attempt in range(3):
            self.check()
            if self.cancel.wait(self.delay if attempt == 0 else 2 ** attempt):
                raise Cancelled()
            try:
                request = Request(url, headers={"User-Agent": "Mozilla/5.0 MangaDownloader/1.0",
                                               "Referer": referer, "Accept-Encoding": "identity"})
                with urlopen(request, timeout=20) as response:
                    expected = response.headers.get("Content-Length")
                    total = 0
                    chunks = []
                    output = target.open("wb") if target else None
                    try:
                        while True:
                            self.check()
                            chunk = response.read(65536)
                            if not chunk:
                                break
                            total += len(chunk)
                            if total > (100 * 1024 * 1024 if target else 16 * 1024 * 1024):
                                raise SiteError("回應超過大小上限。")
                            if output:
                                output.write(chunk)
                            else:
                                chunks.append(chunk)
                        if expected is not None and total != int(expected):
                            raise URLError("下載未完成，回應長度不符")
                        self.check()
                        return b"" if target else b"".join(chunks)
                    finally:
                        if output:
                            output.close()
            except HTTPError as exc:
                if exc.code not in (408, 429, 500, 502, 503, 504) or attempt == 2:
                    raise SiteError(f"HTTP {exc.code}：無法取得頁面或圖片。") from exc
            except (URLError, TimeoutError, ConnectionError, OSError, IncompleteRead) as exc:
                if attempt == 2:
                    raise SiteError(f"連線失敗：{exc}") from exc
        raise SiteError("下載失敗。")

    def catalog(self, url: str) -> Book:
        base = book_url(url)
        return parse_catalog(self.request(base, base).decode("utf-8"), base)

    def images(self, chapter: Chapter) -> tuple[str, ...]:
        return parse_images(self.request(chapter.url, chapter.url).decode("utf-8"))


def fingerprint(path: Path) -> str:
    with path.open("rb") as stream:
        return hashlib.file_digest(stream, "sha256").hexdigest()


def atomic_json(path: Path, value) -> None:
    temp = path.with_suffix(".json.tmp")
    temp.write_text(json.dumps(value, ensure_ascii=False, indent=2), encoding="utf-8")
    temp.replace(path)


def book_folder(root: Path, book: Book) -> Path:
    return root / f"{safe_name(book.title)} [{book.id}]"


def download_chapter(client: Client, book: Book, chapter: Chapter, root: Path, progress) -> Path:
    urls = client.images(chapter)
    parent = book_folder(root, book)
    folder = parent / f"{chapter.index + 1:04d}_{safe_name(chapter.title)}"
    folder.mkdir(parents=True, exist_ok=True)
    manifest_path = folder / "manifest.json"
    try:
        old = json.loads(manifest_path.read_text(encoding="utf-8"))
        if not isinstance(old, dict) or old.get("chapter_url") != chapter.url:
            old = {}
    except (OSError, ValueError):
        old = {}
    previous = old.get("pages", {})
    if not isinstance(previous, dict):
        previous = {}
    manifest = {"chapter_url": chapter.url, "title": chapter.title,
                "complete": False, "pages": dict(previous)}
    # Hide a previously completed reader until this version is complete.
    (folder / "reader.html").unlink(missing_ok=True)
    write_index(parent, book.title)
    atomic_json(manifest_path, manifest)
    files = []
    for number, url in enumerate(urls, 1):
        client.check()
        key = str(number)
        entry = previous.get(key, {})
        if not isinstance(entry, dict):
            entry = {}
        filename = entry.get("file", "")
        # Only trust names belonging to this page; never join an arbitrary manifest path.
        valid_name = isinstance(filename, str) and re.fullmatch(
            rf"{number:04d}\.(jpg|png|gif|webp|avif)", filename)
        existing = folder / filename if valid_name else None
        if (existing and entry.get("url") == url and existing.is_file() and existing.stat().st_size > 0
                and fingerprint(existing) == entry.get("sha256")):
            files.append(filename)
            manifest["pages"][key] = entry
            atomic_json(manifest_path, manifest)
            progress(number, len(urls), f"續傳略過：{filename}")
            continue
        temp = folder / f"{number:04d}.part"
        try:
            client.request(url, chapter.url, temp)
            with temp.open("rb") as stream:
                extension = image_extension(stream.read(32))
            filename = f"{number:04d}{extension}"
            dest = folder / filename
            digest = fingerprint(temp)
            temp.replace(dest)
        finally:
            temp.unlink(missing_ok=True)
        files.append(filename)
        manifest["pages"][key] = {"file": filename, "sha256": digest, "url": url}
        atomic_json(manifest_path, manifest)
        progress(number, len(urls), f"已下載：{filename}")
    client.check()
    manifest["pages"] = {str(i): manifest["pages"][str(i)] for i in range(1, len(urls) + 1)}
    manifest["complete"] = True
    atomic_json(manifest_path, manifest)
    write_reader(folder, chapter.title, files)
    write_index(parent, book.title)
    return folder
