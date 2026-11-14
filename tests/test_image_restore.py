import base64
import hashlib
import json
from pathlib import Path
import tempfile
import unittest

from PIL import Image

from manga_downloader.desktop_reader import decode_image
from manga_downloader.image_restore import restore_image, source_url, strip_count


def image_url(flag=1):
    raw = b's3://rouman/images/test/freex/51109/3829206.jpg'
    encoded = base64.b64encode(raw).decode().rstrip('=')
    return f'https://cdn.example/m/test/sr:{flag}/{encoded}.jpg', raw


def scrambled_fixture(width, height, count):
    original = Image.new('RGB', (width, height))
    for y in range(height):
        for x in range(width):
            original.putpixel((x, y), (y % 256, x % 256, (x + y) % 256))
    # Independent inverse: place output bands from the bottom up in the source.
    scrambled = Image.new('RGB', original.size)
    band, extra = divmod(height, count)
    top, bottom = 0, height
    for i in range(count):
        size = band + (extra if i == 0 else 0)
        bottom -= size
        scrambled.paste(original.crop((0, top, width, top + size)), (0, bottom))
        top += size
    return original, scrambled


class ImageRestoreTests(unittest.TestCase):
    def test_site_hash_rule_and_unscrambled_flag(self):
        url, raw = image_url()
        expected = int(hashlib.md5(raw).hexdigest()[-2:], 16) % 10 + 5
        self.assertEqual(strip_count(url), expected)
        self.assertIsNone(strip_count(image_url(0)[0]))
        self.assertIsNone(strip_count(''))

    def test_matches_canvas_pixel_layout_with_and_without_remainder(self):
        url, _ = image_url()
        count = strip_count(url)
        for height in (count * 8, count * 8 + 3, 1, count - 1):
            with self.subTest(height=height):
                original, scrambled = scrambled_fixture(7, height, count)
                restored = restore_image(scrambled, url)
                self.assertEqual(restored.tobytes(), original.tobytes())
                self.assertEqual(restored.size, original.size)

    def test_plain_images_are_not_transformed(self):
        source = Image.new('RGB', (5, 12), 'blue')
        self.assertIs(restore_image(source, image_url(0)[0]), source)
        self.assertIs(restore_image(source, ''), source)

    def test_desktop_restores_existing_files_without_modifying_them(self):
        url, _ = image_url()
        original, scrambled = scrambled_fixture(12, 103, strip_count(url))
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / '0001.png'
            scrambled.save(path)
            manifest = root / 'manifest.json'
            manifest.write_text(json.dumps({'pages': {'1': {'file': path.name, 'url': url}}}))
            before = path.read_bytes(), manifest.read_bytes()
            self.assertEqual(source_url(path), url)
            rendered = decode_image(path, 12, 103, False)
            self.assertEqual(rendered.tobytes(), original.tobytes())
            self.assertEqual((path.read_bytes(), manifest.read_bytes()), before)

    def test_missing_or_bad_manifest_does_not_affect_plain_local_images(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            path = root / 'image.jpg'
            for value in ('{}', '[]', '{"pages":[]}', 'invalid'):
                (root / 'manifest.json').write_text(value)
                self.assertEqual(source_url(path), '')

    def test_invalid_scrambling_metadata_reports_error(self):
        with self.assertRaises(ValueError):
            strip_count('https://cdn.example/sr:1/not%base64.jpg')
