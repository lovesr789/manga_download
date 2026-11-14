import base64
import json
import importlib.util
from io import BytesIO
from pathlib import Path
import tempfile
import unittest
import zlib
from unittest.mock import patch

from video_downloader import (download_video, download_series, normalize_url, parse_video,
                              parse_series, player_response, unwrap_png, Episode, Series, main)


URL = "https://rouvb1.xyz/v/test123"
SERIES_URL = "https://rouvb1.xyz/s/series123"


def series_page():
    return ('series:$R[1]={id:"series123",name:"測試劇集",status:"COMPLETED",episodeCount:2},'
            'episodes:$R[2]=[$R[3]={id:"ep2",name:"第2集 [特別篇]",episode:2,sources:$R[4]=[]},'
            '$R[5]={id:"ep1",name:"第1集",episode:1,sources:$R[6]=[]}],'
            'related:[{id:"ad",name:"推薦",episode:3}]')


def page(payload, title="測試影片"):
    raw = json.dumps(payload)
    encoded = base64.b64encode(bytes(ord(c) + 27 for c in raw)).decode()
    return ('video:$R[12]={id:"test123",vid:null,name:' + json.dumps(title) +
            '},ev:$R[104]={d:"' + encoded + '",k:27}')


def png(payload, compressed=True):
    data = bytes([int(compressed)]) + (zlib.compress(payload) if compressed else payload)
    return (b"\x89PNG\r\n\x1a\n" + len(data).to_bytes(4, "big") +
            b"roUd" + data + b"\0" * 4)


class VideoTests(unittest.TestCase):
    def test_series_order_and_array_boundary(self):
        series = parse_series(series_page(), SERIES_URL)
        self.assertEqual(series.title, "測試劇集")
        self.assertEqual([ep.number for ep in series.episodes], [1, 2])
        self.assertEqual(series.episodes[1].title, "第2集 [特別篇]")
        self.assertEqual(series.episodes[0].url, "https://rouvb1.xyz/v/ep1")
        self.assertEqual(normalize_url(SERIES_URL + '/?x=1'), SERIES_URL)

    def test_series_rejects_incomplete_or_duplicate_entries(self):
        for source in ('verification', series_page().replace('episodeCount:2', 'episodeCount:3'),
                       series_page().replace('episode:2', 'episode:1'),
                       series_page().replace('id:"ep2"', 'id:"ep1"'),
                       series_page().split('],related:')[0]):
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse_series(source, SERIES_URL)

    def test_batch_continues_failure_and_reports_failure_status(self):
        series = parse_series(series_page(), SERIES_URL)
        with tempfile.TemporaryDirectory() as folder, \
                patch('video_downloader.fetch_video', side_effect=[ValueError('失敗'), 'second']) as fetch, \
                patch('video_downloader.download_video') as download:
            result = download_series(series, Path(folder))
            self.assertEqual(result, 1)
            self.assertEqual(fetch.call_count, 2)
            download.assert_called_once_with('second', Path(folder) / '測試劇集 [series123]', None)

    def test_batch_success_and_cancellation(self):
        series = parse_series(series_page(), SERIES_URL)
        with patch('video_downloader.fetch_video', return_value='video'), \
                patch('video_downloader.download_video') as download:
            self.assertEqual(download_series(series, Path('videos')), 0)
            self.assertEqual(download.call_count, 2)
            download.side_effect = KeyboardInterrupt
            with self.assertRaises(KeyboardInterrupt):
                download_series(series, Path('videos'))

    def test_series_info_does_not_download(self):
        with patch('video_downloader.fetch_page', return_value=series_page()), \
                patch('video_downloader.download_series') as download:
            self.assertEqual(main([SERIES_URL, '--info']), 0)
            download.assert_not_called()

    def test_public_player_metadata(self):
        video = parse_video(page({"videoUrl": "/api/hls/test123"}), URL)
        self.assertEqual(video.title, "測試影片")
        self.assertEqual(video.stream_url, "https://rouvb1.xyz/api/hls/test123")

    def test_reject_invalid_page_urls(self):
        for url in ("http://rouvb1.xyz/v/test123", "https://evil.test/v/test123",
                    "https://rouvb1.xyz@evil.test/v/test123", "https://rouvb1.xyz/v/../x"):
            with self.subTest(url=url), self.assertRaises(ValueError):
                normalize_url(url)

    def test_missing_or_invalid_player_data(self):
        for source in ("<html>Verification required</html>",
                       page({"videoUrl": "javascript:alert(1)"}),
                       page({"videoUrl": "https://user:pass@example.com/v"}),
                       page({"other": "missing stream"})):
            with self.subTest(source=source), self.assertRaises(ValueError):
                parse_video(source, URL)

    def test_external_https_stream_and_escaped_title(self):
        video = parse_video(page({"videoUrl": "https://cdn.example.com/v.m3u8"},
                                 '名稱 "ABC"'), URL)
        self.assertEqual(video.title, '名稱 "ABC"')
        self.assertEqual(video.stream_url, "https://cdn.example.com/v.m3u8")

    def test_png_wrapped_playlist_and_segment(self):
        for payload in (b"#EXTM3U\n#EXTINF:5,\nsegment.png", b"\x47" * 188):
            for compressed in (True, False):
                self.assertEqual(unwrap_png(png(payload, compressed)), payload)
        self.assertEqual(unwrap_png(b"#EXTM3U"), b"#EXTM3U")
        with self.assertRaises(ValueError):
            unwrap_png(b"\x89PNG\r\n\x1a\n")
        with self.assertRaises(ValueError):
            unwrap_png(png(b"payload")[:-5])
        damaged = bytearray(png(b"payload"))
        damaged[17] = 0
        with self.assertRaises(ValueError):
            unwrap_png(bytes(damaged))

    @unittest.skipUnless(importlib.util.find_spec("yt_dlp"), "影片專用依賴尚未安裝")
    def test_player_response_updates_mime_and_length(self):
        from yt_dlp.networking import Response
        payload = b"#EXTM3U\n"
        response = Response(BytesIO(png(payload)), "https://cdn.example/index.png",
                            {"Content-Type": "image/png", "Content-Length": "999"})
        decoded = player_response(response)
        self.assertEqual(decoded.read(), payload)
        self.assertEqual(decoded.headers["Content-Length"], str(len(payload)))
        self.assertEqual(decoded.headers["Content-Type"], "application/vnd.apple.mpegurl")

    @unittest.skipUnless(importlib.util.find_spec("yt_dlp"), "影片專用依賴尚未安裝")
    def test_download_options_keep_resume_and_literal_percent(self):
        import yt_dlp
        video = parse_video(page({"videoUrl": "/api/hls/test123"}, "100%"), URL)
        with tempfile.TemporaryDirectory() as folder, \
                patch.object(yt_dlp, "YoutubeDL") as downloader, \
                patch("video_downloader.shutil.which", return_value="ffmpeg"):
            download_video(video, Path(folder))
        options = downloader.call_args.args[0]
        self.assertIn("100%%", options["outtmpl"])
        self.assertTrue(options["continuedl"])
        self.assertEqual(options["http_headers"]["Referer"], URL)
        downloader.return_value.__enter__.return_value.download.assert_called_once_with(
            [video.stream_url])


if __name__ == "__main__":
    unittest.main()
