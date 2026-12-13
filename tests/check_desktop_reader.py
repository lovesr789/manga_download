"""Optional native-window smoke test using generated, non-network images."""
from pathlib import Path
import sys
import tempfile
import time
import tkinter as tk
from unittest.mock import patch

sys.path.insert(0, str(Path(__file__).resolve().parents[1]))
from PIL import Image
from manga_downloader.desktop_reader import DesktopReader


def main():
    with tempfile.TemporaryDirectory(prefix='desktop-reader-') as temp, patch(
            'manga_downloader.desktop_reader.POSITION_DB', Path(temp) / 'positions.sqlite3'):
        folder = Path(temp)
        for i in range(3):
            Image.new('RGB', (200, 1600), (40 + i * 30, 80, 140)).save(folder / f'{i}.jpg')
        root = tk.Tk()
        root.withdraw()
        reader = DesktopReader(root, folder)
        reader.withdraw()
        reader.sizing.set('完整顯示')
        reader.change_mode()

        def wait_for(condition, timeout=8):
            end = time.monotonic() + timeout
            while time.monotonic() < end:
                root.update()
                if condition():
                    return
                time.sleep(.01)
            raise AssertionError('Timed out waiting for the reader')

        def ready():
            return not reader.loading and reader.display_key is not None

        try:
            wait_for(ready)
            assert reader.interval() == 1
            assert reader.speed.get() == 200
            reader.deiconify()
            root.update_idletasks()
            assert reader.viewport.winfo_x() >= reader.sidebar.winfo_width()
            assert reader.canvas.winfo_y() == 0
            assert reader.canvas.winfo_height() >= reader.winfo_height() - 2
            reader.withdraw()
            assert reader.mode.get() == '兩張合併'
            assert reader.page_count() == 2
            assert [p.name for p in reader.page_groups()[0]] == ['0.jpg', '1.jpg']
            reader.navigate(1)
            wait_for(ready)
            assert reader.page == 1
            assert [p.name for p in reader.page_groups()[1]] == ['2.jpg']
            reader.navigate(-1)
            wait_for(ready)
            assert reader.page == 0
            reader.mode.set('逐張播放')
            reader.change_mode()
            wait_for(ready)
            assert reader.photo.height() <= reader.canvas.winfo_height()
            reader.show(1)
            wait_for(ready)
            assert reader.page == 1
            reader.toggle()
            reader.deadline = time.monotonic() - 1
            wait_for(lambda: reader.page == 2)
            wait_for(ready)
            reader.deadline = time.monotonic() - 1
            wait_for(lambda: not reader.running)
            assert reader.page == 2
            reader.mode.set('長圖捲動')
            reader.change_mode()
            reader.show(0)
            wait_for(ready)
            assert reader.photo.height() > reader.canvas.winfo_height()
            reader.toggle()
            started = time.monotonic()
            wait_for(lambda: reader.canvas.yview()[0] > 0)
            assert reader.page == 0
            wait_for(lambda: reader.screen == 1, timeout=2)
            assert .8 <= time.monotonic() - started < 2
            reader.pause()
            screen_height = reader.canvas.winfo_height()
            assert reader.page == 0
            assert reader.scroll_origin == screen_height
            assert abs(reader.canvas.canvasy(0) - screen_height) <= 1
            # Scrolling an extra 20% does not add that distance to the next page anchor.
            reader.manual_scroll('moveto', screen_height * 1.2 / reader.scroll_height)
            reader.navigate(1)
            assert reader.screen == 2 and reader.scroll_position == screen_height * 2
            assert abs(reader.canvas.canvasy(0) - screen_height * 2) <= 1
            # Advance through the last partial screen without losing the image's bottom.
            reader.show_screen(reader.screen_count() - 1)
            assert reader.scroll_position < reader.photo.height()
            assert reader.scroll_position + screen_height >= reader.photo.height()
            reader.advance()
            wait_for(ready)
            assert reader.page == 1
            assert reader.scroll_position == 0 and reader.canvas.canvasy(0) == 0
            reader.manual_scroll('moveto', '0.5')
            assert not reader.running
            assert reader.scroll_position > 0
            reader.show(2)
            # Reset at the page boundary, including the asynchronous loading period.
            assert reader.scroll_position == 0 and reader.scroll_origin == 0
            assert reader.canvas.canvasy(0) == 0
            wait_for(ready)
            assert reader.scroll_position == 0 and reader.canvas.canvasy(0) == 0
            # Two chapters, each with two pictures split into four fragments.
            book = folder / 'book'
            for chapter in ('1', '2'):
                chapter_dir = book / chapter
                chapter_dir.mkdir(parents=True)
                (chapter_dir / 'manifest.json').write_text('{}')
                for i, height in enumerate((800, 800, 800, 200) * 2):
                    Image.new('RGB', (720, height), (i * 20, 80, 140)).save(chapter_dir / f'{i}.png')
            reader.mode.set('合併逐張')
            reader.load_folder(book / '1')
            wait_for(ready)
            assert len(reader.chapters) == 2 and reader.page_count() == 2
            assert reader.photo.height() <= reader.canvas.winfo_height()
            assert len(reader.page_groups()[0]) == 4
            reader.sizing.set('原圖寬度')
            reader.change_mode()
            wait_for(ready)
            assert reader.photo.width() == min(720, reader.canvas.winfo_width())
            assert reader.photo.height() > reader.canvas.winfo_height()
            reader.toggle()
            reader.scroll_start = time.monotonic() - 1
            wait_for(lambda: reader.scroll_position > 0)
            assert reader.page == 0
            reader.manual_scroll('moveto', '0.5')
            assert not reader.running
            reader.sizing.set('適合寬度')
            reader.change_mode()
            wait_for(ready)
            assert reader.photo.width() == reader.canvas.winfo_width()
            reader.sizing.set('完整顯示')
            reader.change_mode()
            wait_for(ready)
            reader.split_current()
            wait_for(ready)
            assert reader.page_count() == 5
            reader.merge_next()
            wait_for(ready)
            assert reader.page_count() == 4 and len(reader.page_groups()[0]) == 2
            reader.select_chapter()
            wait_for(ready)
            reader.show(reader.page_count() - 1)
            wait_for(ready)
            reader.toggle()
            assert reader.page == reader.page_count() - 1
            reader.deadline = time.monotonic() - 1
            wait_for(lambda: reader.chapter == 1 and ready())
            assert reader.running and reader.page == 0 and reader.page_count() == 2
            assert reader.chapter_box.current() == 1
            reader.show(1)
            wait_for(ready)
            reader.deadline = time.monotonic() - 1
            wait_for(lambda: not reader.running)
            assert reader.chapter == 1 and reader.page == 1
            reader.mode.set('長圖捲動')
            reader.change_mode()
            reader.deiconify()
            reader.show(4)
            wait_for(ready)
            reader.manual_scroll('moveto', 220 / reader.scroll_height)
            last_offset = reader.image_offset()
            assert last_offset > 0
            reader.close()
            reader = DesktopReader(root, book / '1')
            wait_for(ready)
            assert not reader.running
            assert reader.chapter == 1 and reader.page == 4
            assert reader.mode.get() == '長圖捲動'
            assert abs(reader.image_offset() - last_offset) <= 1 / reader.photo.height()
            print('PASS: merged width, whole-picture fit, scrolling, manual pause, corrections, autoplay, and reopening at the saved position')
        finally:
            reader.close()
            root.destroy()


if __name__ == '__main__':
    main()
