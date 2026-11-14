"""Download a public rouvb1 video using its page's player metadata."""
import argparse
import base64
from dataclasses import dataclass
import json
from io import BytesIO
from pathlib import Path
import re
import shutil
import sys
import zlib
from urllib.error import URLError
from urllib.parse import urljoin, urlsplit
from urllib.request import Request, urlopen

from manga_downloader.download import safe_name


USER_AGENT = "Mozilla/5.0"


def unwrap_png(data: bytes) -> bytes:
    """Unpack the roUd chunk exactly as the public player does."""
    if not data.startswith(b"\x89PNG\r\n\x1a\n"):
        return data
    position = 8
    while position + 12 <= len(data):
        size = int.from_bytes(data[position:position + 4], "big")
        end = position + 8 + size
        if end + 4 > len(data):
            break
        if data[position + 4:position + 8] == b"roUd" and size:
            payload = data[position + 8:end]
            if payload[0] & 1:
                decoder = zlib.decompressobj()
                try:
                    result = decoder.decompress(payload[1:], 64 * 1024 * 1024)
                except zlib.error as exc:
                    raise ValueError("影片資料解壓縮失敗。") from exc
                if not decoder.eof or decoder.unused_data:
                    raise ValueError("影片資料壓縮格式錯誤或超過大小上限。")
                return result
            return payload[1:]
        position = end + 4
    raise ValueError("PNG 回應缺少播放器的 roUd 資料。")


def player_response(response):
    """Give yt-dlp the actual playlist/segment instead of its PNG container."""
    from yt_dlp.networking import Response
    if ("image/png" not in response.headers.get("Content-Type", "") and
            not urlsplit(response.url).path.endswith(".png")):
        return response
    try:
        raw = response.read(64 * 1024 * 1024 + 1)
        if len(raw) > 64 * 1024 * 1024:
            raise ValueError("影片分段超過大小上限。")
        data = unwrap_png(raw)
        headers = dict(response.headers)
        for key in list(headers):
            if key.lower() in {"content-length", "content-type", "content-encoding"}:
                del headers[key]
        headers["Content-Length"] = str(len(data))
        headers["Content-Type"] = ("application/vnd.apple.mpegurl"
                                   if data.startswith(b"#EXTM3U") else "video/mp2t")
        return Response(BytesIO(data), response.url, headers, status=response.status)
    finally:
        response.close()


@dataclass(frozen=True)
class Video:
    id: str
    title: str
    page_url: str
    stream_url: str


@dataclass(frozen=True)
class Episode:
    number: int
    title: str
    url: str


@dataclass(frozen=True)
class Series:
    id: str
    title: str
    episodes: tuple[Episode, ...]


def normalize_url(value: str) -> str:
    parts = urlsplit(value.strip())
    match = re.fullmatch(r"/(v|s)/([A-Za-z0-9_-]+)/?", parts.path)
    if (parts.scheme != "https" or parts.netloc.lower() not in
            {"rouvb1.xyz", "www.rouvb1.xyz"} or not match):
        raise ValueError("請輸入 https://rouvb1.xyz/v/影片ID 或 /s/劇集ID 的網址。")
    return f"https://rouvb1.xyz/{match[1]}/{match[2]}"


def parse_series(source: str, url: str) -> Series:
    url = normalize_url(url)
    if urlsplit(url).path.split('/')[1] != 's':
        raise ValueError("請輸入劇集網址。")
    series_id = url.rsplit('/', 1)[-1]
    metadata = re.search(
        r'\bseries:\s*(?:\$R\[\d+\]\s*=\s*)?\{id:\s*"' +
        re.escape(series_id) + r'",name:\s*("(?:\\.|[^"\\])*")' +
        r'[^{}]*?\bepisodeCount:\s*(\d+)', source)
    start = re.search(r'\bepisodes:\s*(?:\$R\[\d+\]\s*=\s*)?(?=\[)', source)
    if not metadata or not start:
        raise ValueError("找不到公開劇集清單；頁面可能需要驗證，或網站格式已變更。")
    # Find the array boundary, respecting nested arrays and escaped strings.
    depth, quoted, escaped, end = 0, False, False, None
    for index in range(start.end(), len(source)):
        char = source[index]
        if quoted:
            if escaped:
                escaped = False
            elif char == '\\':
                escaped = True
            elif char == '"':
                quoted = False
        elif char == '"':
            quoted = True
        elif char == '[':
            depth += 1
        elif char == ']':
            depth -= 1
            if depth == 0:
                end = index
                break
    if end is None:
        raise ValueError("劇集清單不完整。")
    entries = re.finditer(
        r'\{id:"([A-Za-z0-9_-]+)",name:("(?:\\.|[^"\\])*")'
        r',episode:(\d+)(?=[,}])', source[start.end():end])
    episodes = tuple(Episode(int(entry[3]), json.loads(entry[2]),
                             f"https://rouvb1.xyz/v/{entry[1]}") for entry in entries)
    if (not episodes or len(episodes) != int(metadata[2]) or
            len({ep.url for ep in episodes}) != len(episodes) or
            len({ep.number for ep in episodes}) != len(episodes)):
        raise ValueError("劇集集數與清單不符或含重複項目，無法確認完整清單。")
    return Series(series_id, json.loads(metadata[1]),
                  tuple(sorted(episodes, key=lambda ep: ep.number)))


def parse_video(source: str, url: str) -> Video:
    url = normalize_url(url)
    if urlsplit(url).path.split('/')[1] != 'v':
        raise ValueError("請輸入單集影片網址。")
    video_id = url.rsplit("/", 1)[-1]
    # Read only serialized strings; never execute JavaScript from the website.
    metadata = re.search(
        r'\bvideo:\s*(?:\$R\[\d+\]\s*=\s*)?\{id:\s*"'
        + re.escape(video_id) + r'"\s*,[^{}]*?\bname:\s*("(?:\\.|[^"\\])*")',
        source)
    encoded = re.search(
        r'\bev:\s*(?:\$R\[\d+\]\s*=\s*)?\{d:\s*"([A-Za-z0-9+/=]+)"\s*,k:\s*(\d+)\s*\}',
        source)
    if not metadata or not encoded:
        raise ValueError("找不到公開播放來源；頁面可能需要驗證，或網站格式已變更。")
    try:
        # Same character offset decoding used by the site's public player.
        offset = int(encoded[2])
        payload = json.loads("".join(chr(c - offset)
                                     for c in base64.b64decode(encoded[1], validate=True)))
        stream = urljoin(url, payload["videoUrl"])
        parts = urlsplit(stream)
        if (parts.scheme != "https" or not parts.hostname or
                parts.username or parts.password):
            raise ValueError("invalid stream URL")
        title = json.loads(metadata[1])
    except (ValueError, TypeError, KeyError, OverflowError) as exc:
        raise ValueError("公開播放資料格式無法辨識。") from exc
    return Video(video_id, title, url, stream)


def fetch_page(url: str) -> str:
    url = normalize_url(url)
    request = Request(url, headers={"User-Agent": USER_AGENT,
                                   "Accept-Encoding": "identity"})
    with urlopen(request, timeout=25) as response:
        source = response.read(16 * 1024 * 1024 + 1)
    if len(source) > 16 * 1024 * 1024:
        raise ValueError("影片頁面超過大小上限。")
    return source.decode("utf-8")


def fetch_video(url: str) -> Video:
    return parse_video(fetch_page(url), url)


SERIES_METADATA = ".video-series.json"


def find_series_folders(root: Path) -> list[Path]:
    """Inspect direct children only, including damaged sources for error reporting."""
    if not root.is_dir():
        raise ValueError("請選擇包含劇集資料夾的影片總資料夾。")
    return sorted((folder for folder in root.iterdir() if folder.is_dir() and
                   ((folder / SERIES_METADATA).exists() or
                    re.search(r"\[([A-Za-z0-9_-]+)\]$", folder.name))),
                  key=lambda folder: folder.name.casefold())


def save_series_source(series: Series, folder: Path) -> None:
    folder.mkdir(parents=True, exist_ok=True)
    target = folder / SERIES_METADATA
    temporary = target.with_suffix(".json.tmp")
    temporary.write_text(json.dumps({"url": f"https://rouvb1.xyz/s/{series.id}",
                                     "title": series.title,
                                     "episodes": [{"number": ep.number, "title": ep.title,
                                                   "url": ep.url} for ep in series.episodes]},
                                    ensure_ascii=False), encoding="utf-8")
    temporary.replace(target)


def series_url_from_folder(folder: Path) -> str:
    if not folder.is_dir():
        raise ValueError("請選擇已下載的劇集資料夾。")
    metadata = folder / SERIES_METADATA
    if metadata.exists():
        try:
            url = normalize_url(json.loads(metadata.read_text(encoding="utf-8"))["url"])
            if "/s/" not in url:
                raise ValueError("not a series")
            return url
        except (ValueError, KeyError, TypeError, AttributeError) as exc:
            raise ValueError("劇集來源記錄損壞，請重新貼上劇集網址下載以建立記錄。") from exc
    # Older versions already included the series ID in the folder name.
    match = re.search(r"\[([A-Za-z0-9_-]+)\]$", folder.name)
    if not match:
        raise ValueError("無法辨識劇集來源，請選擇「劇集名稱 [劇集ID]」資料夾，或先以劇集網址下載。")
    return normalize_url(f"https://rouvb1.xyz/s/{match[1]}")


def completed_episode_ids(folder: Path) -> set[str]:
    """Only final, nonempty MP4s count; partial and fragment files do not."""
    completed = set()
    if folder.is_dir():
        for file in folder.iterdir():
            match = re.search(r"\[([A-Za-z0-9_-]+)\]\.mp4$", file.name, re.IGNORECASE)
            if match and file.is_file() and file.stat().st_size > 0:
                completed.add(match[1])
    return completed


def download_series(series: Series, output: Path, ffmpeg: str | None = None,
                    *, folder: Path | None = None) -> int:
    folder = folder if folder is not None else output / f"{safe_name(series.title)} [{series.id}]"
    save_series_source(series, folder)
    completed = completed_episode_ids(folder)
    failures = []
    for index, episode in enumerate(series.episodes, 1):
        print(f"\n[{index}/{len(series.episodes)}] 第 {episode.number} 集：{episode.title}", flush=True)
        if episode.url.rsplit('/', 1)[-1] in completed:
            print("已下載，略過。", flush=True)
            continue
        try:
            # Refresh each public playback URL immediately before downloading.
            download_video(fetch_video(episode.url), folder, ffmpeg)
        except Exception as exc:
            if not isinstance(exc, (ValueError, URLError, OSError)) and not type(exc).__module__.startswith('yt_dlp'):
                raise
            failures.append(episode)
            print(f"第 {episode.number} 集失敗：{exc}", file=sys.stderr)
    print(f"\n劇集處理完畢：{len(series.episodes) - len(failures)}/{len(series.episodes)} 集成功。")
    print(f"儲存位置：{folder.resolve()}")
    if failures:
        print("失敗集數：" + '、'.join(str(ep.number) for ep in failures), file=sys.stderr)
        print("重新執行相同網址可略過已完成集數，重試失敗項目。", file=sys.stderr)
    return 1 if failures else 0


def download_video(video: Video, output: Path, ffmpeg: str | None = None) -> None:
    try:
        from yt_dlp import YoutubeDL
    except ImportError as exc:
        raise ValueError("請先執行：python -m pip install -r requirements-video.txt") from exc
    if ffmpeg:
        if not Path(ffmpeg).is_file() and not shutil.which(ffmpeg):
            raise ValueError("找不到指定的 FFmpeg 執行檔。")
    else:
        ffmpeg = shutil.which("ffmpeg")
        if not ffmpeg:
            try:
                from imageio_ffmpeg import get_ffmpeg_exe
                ffmpeg = get_ffmpeg_exe()
            except (ImportError, RuntimeError) as exc:
                raise ValueError("找不到 FFmpeg，請安裝 requirements-video.txt 或使用 --ffmpeg 指定。") from exc
    output.mkdir(parents=True, exist_ok=True)
    filename = f"{safe_name(video.title)} [{video.id}]"
    options = {
        "outtmpl": str(output.resolve() / (filename.replace("%", "%%") + ".%(ext)s")),
        "http_headers": {"User-Agent": USER_AGENT, "Referer": video.page_url},
        "ffmpeg_location": ffmpeg,
        "format": "bestvideo+bestaudio/best",
        "merge_output_format": "mp4",
        "postprocessors": [{"key": "FFmpegVideoRemuxer", "preferedformat": "mp4"}],
        "continuedl": True,
        "nopart": False,
        "overwrites": False,
        "retries": 3,
        "fragment_retries": 3,
        "concurrent_fragment_downloads": 1,
        "hls_prefer_native": True,
        "skip_unavailable_fragments": False,
        "socket_timeout": 25,
        "noplaylist": True,
    }
    with YoutubeDL(options) as downloader:
        original_urlopen = downloader.urlopen
        downloader.urlopen = lambda request: player_response(original_urlopen(request))
        downloader.download([video.stream_url])


def main(argv=None) -> int:
    parser = argparse.ArgumentParser(description="下載 rouvb1.xyz 的公開免費影片")
    parser.add_argument("url", nargs="?", help="單集 /v/影片ID 或全集 /s/劇集ID 網址")
    parser.add_argument("-o", "--output", type=Path,
                        default=Path(__file__).resolve().parent / "downloads" / "videos",
                        help="儲存資料夾（預設：專案的 downloads/videos）")
    parser.add_argument("--info", action="store_true", help="只檢查影片資訊，不下載")
    parser.add_argument("--ffmpeg", help="指定 ffmpeg.exe 路徑")
    parser.add_argument("--update", type=Path, help="選擇已下載的劇集資料夾，補下載缺少的集數")
    args = parser.parse_args(argv)
    if args.update and args.url:
        parser.error("--update 與影片網址請擇一使用")
    try:
        url = (series_url_from_folder(args.update) if args.update else
               normalize_url(args.url or input("請貼上單集或劇集網址：").strip()))
        print("正在取得影片資訊…", flush=True)
        if urlsplit(url).path.split('/')[1] == 's':
            series = parse_series(fetch_page(url), url)
            print(f"劇集：{series.title}（共 {len(series.episodes)} 集）", flush=True)
            if args.info:
                for episode in series.episodes:
                    print(f"第 {episode.number} 集：{episode.title}\n  {episode.url}")
                return 0
            if args.update:
                return download_series(series, args.output, args.ffmpeg, folder=args.update)
            return download_series(series, args.output, args.ffmpeg)
        video = fetch_video(url)
        print(f"影片：{video.title}\nID：{video.id}", flush=True)
        if not args.info:
            download_video(video, args.output, args.ffmpeg)
            print(f"下載完成：{args.output.resolve()}")
        return 0
    except (KeyboardInterrupt, EOFError):
        print("\n已取消；下載暫存檔會保留供下次續傳。", file=sys.stderr)
        return 130
    except (ValueError, URLError, OSError) as exc:
        print(f"錯誤：{exc}", file=sys.stderr)
        return 1
    except Exception as exc:
        # yt-dlp's DownloadError is only available after the optional import.
        if type(exc).__module__.startswith("yt_dlp"):
            print(f"下載失敗：{exc}", file=sys.stderr)
            return 1
        raise


if __name__ == "__main__":
    sys.exit(main())
