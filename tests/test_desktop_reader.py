from pathlib import Path
import tempfile
import unittest
from types import SimpleNamespace
from unittest.mock import MagicMock, Mock, patch

from PIL import Image

from manga_downloader.desktop_reader import (
    DesktopReader, decode_image, decode_page, find_chapters, group_fragments,
    load_position, pair_pages, viewport_page)


class DesktopReaderTests(unittest.TestCase):
    def test_reopen_folder_at_saved_chapter_image_and_scroll(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp).resolve()
            book = root / 'book'
            first, second = book / '1', book / '2'
            for folder in (first, second):
                folder.mkdir(parents=True)
                for name in ('1.jpg', '2.jpg', '3.jpg'):
                    (folder / name).touch()

            reader = DesktopReader.__new__(DesktopReader)
            reader.folder = book
            reader.display_key = (second / '3.jpg',)
            reader.display_mode = ('長圖捲動', '原圖寬度')
            reader.loading = False
            reader.saved_position = None
            reader.canvas = Mock()
            reader.canvas.yview.return_value = (.25, .5)
            reader.canvas.winfo_height.return_value = 400
            reader.photo = Mock()
            reader.photo.height.return_value = 1800
            reader.scroll_height = 2000
            reader.pause = Mock()
            reader.chapter_box = MagicMock()
            reader.mode = Mock()
            reader.mode.get.return_value = '長圖捲動'
            reader.sizing = Mock()
            reader.show = Mock()
            reader.update_merge_buttons = Mock()

            with patch('manga_downloader.desktop_reader.POSITION_DB', root / 'positions.sqlite3'):
                reader.flush_position()
                self.assertIsNone(load_position(first))
                reader.load_folder(book)

            self.assertEqual(reader.chapter, 1)
            reader.mode.set.assert_called_once_with('長圖捲動')
            reader.show.assert_called_once_with(2, offset=500 / 1800)
            reader.scrolls_current = lambda: True
            reader.start_page_timer = Mock()
            reader.update_page_controls = Mock()
            reader.show_screen(0, offset=500 / 1800)
            self.assertEqual(reader.screen, 1)
            self.assertEqual(reader.scroll_position, 500)
            reader.canvas.yview_moveto.assert_called_once_with(.25)

    def test_subsecond_playback_interval_and_invalid_input(self):
        class Seconds:
            value = '0.7'

            def get(self):
                return self.value

        class Reader:
            seconds = Seconds()

        reader = Reader()
        self.assertEqual(DesktopReader.interval(reader), .7)
        reader.seconds.value = '0'
        self.assertGreater(DesktopReader.interval(reader), 0)
        reader.seconds.value = 'invalid'
        self.assertEqual(DesktopReader.interval(reader), 1)

    def test_long_page_scrolls_before_advancing_without_extending_deadline(self):
        canvas = Mock()
        canvas.winfo_height.return_value = 1000
        reader = SimpleNamespace(
            closed=False, last_tick=100, future=None, running=True, loading=False, screen=0,
            scroll_start=100, scroll_origin=0, scroll_position=0, deadline=101, next_scroll_draw=100.09,
            photo=SimpleNamespace(height=lambda: 9000), canvas=canvas,
            speed=SimpleNamespace(get=lambda: 200), scrolls_current=lambda: True,
            advance=Mock(), after=Mock(), tick=Mock())
        with patch('manga_downloader.desktop_reader.time.monotonic', return_value=100.2):
            DesktopReader.tick(reader)
        self.assertGreater(reader.scroll_position, 0)
        self.assertLess(reader.scroll_position, 200)
        reader.advance.assert_not_called()
        self.assertEqual(reader.deadline, 101)
        with patch('manga_downloader.desktop_reader.time.monotonic', return_value=100.9):
            DesktopReader.tick(reader)
        self.assertEqual(reader.scroll_position, 200)
        reader.advance.assert_not_called()
        with patch('manga_downloader.desktop_reader.time.monotonic', return_value=101):
            DesktopReader.tick(reader)
        reader.advance.assert_called_once()

    def test_short_and_tall_images_use_same_page_time_and_wait_for_loading(self):
        for height in (500, 12000):
            with self.subTest(height=height):
                canvas = Mock()
                canvas.winfo_height.return_value = 1000
                reader = SimpleNamespace(
                    closed=False, last_tick=0, future=None, running=True, loading=False, screen=0,
                    scroll_start=0, scroll_origin=0, scroll_position=0, deadline=1, next_scroll_draw=.09,
                    photo=SimpleNamespace(height=lambda: height), canvas=canvas,
                    speed=SimpleNamespace(get=lambda: 200), scrolls_current=lambda: True,
                    advance=Mock(), after=Mock(), tick=Mock())
                with patch('manga_downloader.desktop_reader.time.monotonic', return_value=.5):
                    DesktopReader.tick(reader)
                reader.advance.assert_not_called()
                with patch('manga_downloader.desktop_reader.time.monotonic', return_value=1):
                    DesktopReader.tick(reader)
                reader.advance.assert_called_once()
                # Changing images must not advance again while the next image is loading.
                reader.loading = True
                with patch('manga_downloader.desktop_reader.time.monotonic', return_value=2):
                    DesktopReader.tick(reader)
                reader.advance.assert_called_once()

    def test_resume_timer_starts_from_current_scroll_position(self):
        reader = SimpleNamespace(scroll_position=1234, interval=lambda: 1)
        with patch('manga_downloader.desktop_reader.time.monotonic', return_value=10):
            DesktopReader.start_page_timer(reader)
        self.assertEqual(reader.scroll_start, 10)
        self.assertEqual(reader.deadline, 11)
        self.assertEqual(reader.scroll_origin, 1234)

    def test_page_origin_excludes_previous_scroll_distance(self):
        reader = SimpleNamespace(scroll_position=20, scroll_origin=20, canvas=Mock())
        DesktopReader.reset_page_scroll(reader)
        self.assertEqual(reader.scroll_position, 0)
        self.assertEqual(reader.scroll_origin, 0)
        reader.canvas.yview_moveto.assert_called_once_with(0)

    def test_viewport_page_anchors_exclude_in_page_scroll(self):
        self.assertEqual(viewport_page(450, 100, 1), (100, 120, 500, 5))
        self.assertEqual(viewport_page(450, 100, 2), (200, 220, 500, 5))
        self.assertEqual(viewport_page(450, 100, 4), (400, 400, 500, 5))
        canvas = Mock()
        canvas.winfo_height.return_value = 100
        reader = SimpleNamespace(photo=SimpleNamespace(height=lambda: 450), canvas=canvas,
                                 screen_count=lambda: 5, scrolls_current=lambda: True,
                                 scroll_position=120, start_page_timer=Mock(), update_page_controls=Mock())
        DesktopReader.show_screen(reader, 2)
        self.assertEqual(reader.scroll_position, 200)
        canvas.yview_moveto.assert_called_with(200 / 500)
        DesktopReader.show_screen(reader, 1)
        self.assertEqual(reader.scroll_position, 100)

    def test_loaded_page_does_not_receive_previous_frame_scroll(self):
        reader = SimpleNamespace(
            closed=False, last_tick=0, future=Mock(), finish_render=Mock(),
            running=True, loading=False, canvas=Mock(), advance=Mock(),
            after=Mock(), tick=Mock())
        reader.future.done.return_value = True
        with patch('manga_downloader.desktop_reader.time.monotonic', return_value=1):
            DesktopReader.tick(reader)
        reader.finish_render.assert_called_once()
        reader.canvas.yview_moveto.assert_not_called()
        reader.advance.assert_not_called()
        self.assertEqual(reader.last_tick, 1)

    def test_visible_scroll_steps_are_larger_while_page_deadline_stays_fixed(self):
        canvas = Mock()
        canvas.winfo_height.return_value = 1000
        reader = SimpleNamespace(
            closed=False, last_tick=0, future=None, running=True, loading=False, screen=0,
            scroll_start=0, scroll_origin=0, scroll_position=0, deadline=1, next_scroll_draw=.09,
            photo=SimpleNamespace(height=lambda: 9000), canvas=canvas,
            speed=SimpleNamespace(get=lambda: 200), scrolls_current=lambda: True,
            advance=Mock(), after=Mock(), tick=Mock())
        for now in (.03, .06, .09, .12, .15, .18):
            with patch('manga_downloader.desktop_reader.time.monotonic', return_value=now):
                DesktopReader.tick(reader)
        # Six 30ms ticks produce two larger moves instead of six small moves.
        self.assertEqual(canvas.yview_moveto.call_count, 2)
        positions = [call.args[0] * 9000 for call in canvas.yview_moveto.call_args_list]
        self.assertGreater(positions[0], 200 * .03 / .85 * 2.9)
        self.assertGreater(positions[1], positions[0])
        self.assertEqual(reader.deadline, 1)
        reader.advance.assert_not_called()
        with patch('manga_downloader.desktop_reader.time.monotonic', return_value=1):
            DesktopReader.tick(reader)
        self.assertEqual(canvas.yview_moveto.call_args.args[0], 200 / 9000)
        reader.advance.assert_called_once()

    def test_fixed_pairs_keep_order_and_odd_final_image(self):
        paths = [Path(f'{i:04d}.jpg') for i in range(1, 6)]
        self.assertEqual(pair_pages(paths), [tuple(paths[:2]), tuple(paths[2:4]), (paths[4],)])
        self.assertEqual(pair_pages([]), [])
        self.assertEqual(pair_pages(paths[:1]), [(paths[0],)])
        self.assertEqual(pair_pages(paths[:4]), [tuple(paths[:2]), tuple(paths[2:4])])

    def test_pair_mode_joins_top_to_bottom_before_next_pair(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / f'{i}.jpg' for i in range(4)]
            for path, color in zip(paths, ('red', 'blue', 'green', 'white')):
                Image.new('RGB', (40, 60), color).save(path, quality=100, subsampling=0)
            groups = pair_pages(paths)
            first = decode_page(groups[0], 40, 120, False)
            second = decode_page(groups[1], 40, 120, False)
            self.assertEqual(first.size, (40, 120))
            self.assertGreater(first.getpixel((20, 30))[0], 250)
            self.assertGreater(first.getpixel((20, 90))[2], 250)
            self.assertEqual(second.getpixel((20, 90)), (255, 255, 255))

    def test_group_and_join_fragments_then_fit_whole_picture(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / f'{i}.png' for i in range(7)]
            for i, (path, height) in enumerate(zip(paths, (800, 800, 800, 608, 800, 800, 200))):
                Image.new('RGB', (720, height), ('red', 'blue')[i % 2]).save(path)
            groups = group_fragments(paths)
            self.assertEqual(groups, [tuple(paths[:4]), tuple(paths[4:])])
            image = decode_page(groups[0], 720, 3008, False)
            self.assertEqual(image.size, (720, 3008))
            self.assertEqual(image.getpixel((0, 799)), (255, 0, 0))
            self.assertEqual(image.getpixel((0, 800)), (0, 0, 255))
            self.assertEqual(image.getpixel((0, 3007)), (0, 0, 255))
            self.assertEqual(decode_page(groups[0], 1000, 752, False).size, (180, 752))
            self.assertEqual(decode_page(groups[0], 1000, 752, True, '原圖寬度').size, (720, 3008))
            self.assertEqual(decode_page(groups[0], 1000, 752, True, '適合寬度').size, (1000, 4178))
            self.assertEqual(decode_page((paths[0],), 1000, 752, True, '原圖寬度').size, (720, 800))

    def test_uniform_pictures_and_width_changes_do_not_merge_together(self):
        with tempfile.TemporaryDirectory() as temp:
            paths = [Path(temp) / f'{i}.png' for i in range(5)]
            for path in paths:
                Image.new('RGB', (720, 800)).save(path)
            self.assertEqual(group_fragments(paths), [(p,) for p in paths])
            Image.new('RGB', (600, 100)).save(paths[3])
            Image.new('RGB', (720, 200)).save(paths[4])
            self.assertEqual(group_fragments(paths), [tuple(paths[:3]), (paths[3],), (paths[4],)])
    def test_chapters_and_images_follow_numeric_order_without_writes(self):
        with tempfile.TemporaryDirectory() as temp:
            root = Path(temp)
            for chapter in ('10', '2'):
                folder = root / chapter
                folder.mkdir()
                for filename in ('10.jpg', '2.jpg', '1.jpg'):
                    (folder / filename).write_bytes(b'fixture')
            before = set(root.rglob('*'))
            with patch('socket.socket', side_effect=AssertionError('No network allowed')):
                chapters = find_chapters(root)
            self.assertEqual([p.name for p, _ in chapters], ['2', '10'])
            self.assertEqual(chapters[0][1], ['1.jpg', '2.jpg', '10.jpg'])
            self.assertEqual(set(root.rglob('*')), before)

    def test_decode_local_jpeg_png_and_webp_in_both_modes(self):
        with tempfile.TemporaryDirectory() as temp:
            for extension in ('jpg', 'png', 'webp'):
                file = Path(temp) / f'image.{extension}'
                Image.new('RGB', (200, 1000), 'blue').save(file)
                with patch('socket.socket', side_effect=AssertionError('No network allowed')):
                    page = decode_image(file, 800, 600, False)
                    scroll = decode_image(file, 800, 600, True)
                self.assertEqual(page.size, (120, 600))
                self.assertEqual(scroll.size, (800, 4000))
                self.assertEqual(page.getpixel((0, 0))[2], 255 if extension != 'jpg' else 254)

    def test_exif_rotation_is_applied_before_fitting(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'rotated.jpg'
            image = Image.new('RGB', (100, 200))
            exif = image.getexif()
            exif[274] = 6
            image.save(file, exif=exif)
            self.assertEqual(decode_image(file, 800, 600, False).size, (800, 400))

    def test_invalid_image_reports_decode_error(self):
        with tempfile.TemporaryDirectory() as temp:
            file = Path(temp) / 'broken.jpg'
            file.write_bytes(b'broken')
            with self.assertRaises(OSError):
                decode_image(file, 800, 600, False)

    def test_advance_stops_after_last_page(self):
        class Status:
            def set(self, text):
                self.text = text

        class Reader:
            chapters = [(Path('chapter'), ['1.jpg', '2.jpg'])]
            chapter = 0
            page = 0
            screen = 0
            running = True
            status = Status()

            def screen_count(self):
                return 1

            def page_count(self):
                return len(self.chapters[self.chapter][1])

            def show(self, page):
                self.page = page

            def pause(self):
                self.running = False

        reader = Reader()
        DesktopReader.advance(reader)
        self.assertEqual(reader.page, 1)
        self.assertTrue(reader.running)
        DesktopReader.advance(reader)
        self.assertFalse(reader.running)
        self.assertEqual(reader.page, 1)
