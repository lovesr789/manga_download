"""Native Tk reader. Images are decoded from disk; no browser or server is used."""
from concurrent.futures import ThreadPoolExecutor
from collections import Counter
from contextlib import closing
from pathlib import Path
import math
import os
import sqlite3
import time
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from PIL import Image, ImageOps, ImageTk

from .reader import local_images, natural_key
from .image_restore import restore_image, source_url


SCROLL_STEP_INTERVAL = .09
POSITION_DB = (Path(os.getenv('LOCALAPPDATA') or Path.home() / '.local' / 'share')
               / 'MangaDownloader' / 'positions.sqlite3')
READING_MODES = ('兩張合併', '合併逐張', '逐張播放', '長圖捲動')
IMAGE_SIZES = ('原圖寬度', '適合寬度', '完整顯示')


def load_position(folder):
    if not POSITION_DB.is_file():
        return None
    try:
        with closing(sqlite3.connect(POSITION_DB)) as db:
            return db.execute('SELECT chapter, image, offset, mode, sizing FROM positions WHERE folder = ?',
                              (str(folder),)).fetchone()
    except sqlite3.Error:
        return None


def save_position(folder, position):
    try:
        POSITION_DB.parent.mkdir(parents=True, exist_ok=True)
        with closing(sqlite3.connect(POSITION_DB, timeout=.1)) as db, db:
            db.execute('CREATE TABLE IF NOT EXISTS positions ('
                       'folder TEXT PRIMARY KEY, chapter TEXT, image TEXT, offset REAL, mode TEXT, sizing TEXT)')
            db.execute('REPLACE INTO positions VALUES (?, ?, ?, ?, ?, ?)', (str(folder), *position))
        return True
    except (OSError, sqlite3.Error):
        return False


def viewport_page(image_height, viewport_height, index):
    """Fixed screen anchors; in-page scrolling never changes the next screen's anchor."""
    viewport_height = max(1, viewport_height)
    count = max(1, math.ceil(image_height / viewport_height))
    index = max(0, min(count - 1, index))
    anchor = index * viewport_height
    end = max(anchor, min(anchor + viewport_height * .2, image_height - viewport_height))
    return anchor, end, count * viewport_height, count


def find_chapters(folder: Path) -> list[tuple[Path, list[str]]]:
    folder = folder.resolve()
    chapters = []
    candidates = [folder, *(p for p in folder.rglob('*') if p.is_dir() and not p.is_symlink())]
    for candidate in sorted(candidates, key=natural_key):
        files = local_images(candidate)
        if files:
            chapters.append((candidate, files))
    if not chapters:
        raise ValueError('這個資料夾中沒有可閱讀的圖片。')
    return chapters


def decode_image(path: Path, width: int, height: int, fit_width: bool) -> Image.Image:
    with Image.open(path) as source:
        restored = restore_image(source, source_url(path))
        image = ImageOps.exif_transpose(restored).convert('RGB')
    ratio = width / image.width
    if not fit_width:
        ratio = min(ratio, height / image.height)
    size = (max(1, round(image.width * ratio)), max(1, round(image.height * ratio)))
    return image.resize(size, Image.Resampling.LANCZOS)


def group_fragments(paths):
    """Infer fixed-height cuts; shorter tails terminate a source image.

    Exact multiples have no size-based boundary, so groups remain editable.
    Ordinary, irregular image collections are left as individual pictures.
    """
    sizes = []
    for path in paths:
        with Image.open(path) as image:
            w, h = image.size
            sizes.append((h, w) if image.getexif().get(274) in (5, 6, 7, 8) else (w, h))
    if not sizes:
        return []
    (width, cut), count = Counter(sizes).most_common(1)[0]
    if (count < 3 or count < len(sizes) * .5
            or not any(w == width and h < cut for w, h in sizes)
            or any(w == width and h > cut for w, h in sizes)):
        return [(p,) for p in paths]
    groups, pending = [], []
    for path, (w, h) in zip(paths, sizes):
        if w != width:
            if pending:
                groups.append(tuple(pending))
                pending = []
            groups.append((path,))
            continue
        pending.append(path)
        if h < cut:
            groups.append(tuple(pending))
            pending = []
    if pending:
        groups.append(tuple(pending))
    return groups


def pair_pages(paths):
    """Two consecutive files form one page; retain an unpaired final file."""
    return [tuple(paths[i:i + 2]) for i in range(0, len(paths), 2)]


def decode_page(paths, width, height, fit_width, sizing='完整顯示'):
    if isinstance(paths, Path):
        return decode_image(paths, width, height, fit_width)
    # Restore each file before joining. Scale all fragments by the same ratio.
    images = []
    for path in paths:
        with Image.open(path) as source:
            image = ImageOps.exif_transpose(restore_image(source, source_url(path))).convert('RGB')
        images.append(image)
    native_width = max(im.width for im in images)
    heights = [max(1, round(im.height * native_width / im.width)) for im in images]
    native_height = sum(heights)
    ratio = width / native_width
    if sizing == '原圖寬度':
        ratio = min(1, ratio)
    if not fit_width:
        ratio = min(ratio, height / native_height)
    target_width = max(1, round(native_width * ratio))
    boundaries = [0]
    for h in heights:
        boundaries.append(boundaries[-1] + h)
    ys = [round(y * ratio) for y in boundaries]
    result = Image.new('RGB', (target_width, max(1, ys[-1])))
    for i, image in enumerate(images):
        h = ys[i + 1] - ys[i]
        if h:
            result.paste(image.resize((target_width, h), Image.Resampling.LANCZOS), (0, ys[i]))
    return result


class DesktopReader(tk.Toplevel):
    def __init__(self, master, folder: Path | None = None):
        super().__init__(master)
        self.title('本機圖片閱讀器')
        self.geometry('1100x820')
        self.minsize(760, 500)
        self.chapters = []
        self.groups = {}
        self.chapter = 0
        self.page = 0
        self.screen = 0
        self.pending_screen = 0
        self.pending_offset = None
        self.folder = None
        self.position = None
        self.saved_position = None
        self.scroll_height = 1
        self.running = False
        self.loading = False
        self.closed = False
        self.photo = None
        self.display_key = None
        self.pending_key = None
        self.future = None
        self.prefetch = None
        self.prefetch_key = None
        self.pool = ThreadPoolExecutor(max_workers=1, thread_name_prefix='local-image')
        self.mode = tk.StringVar(value='兩張合併')
        self.sizing = tk.StringVar(value='原圖寬度')
        self.seconds = tk.StringVar(value='1')
        self.speed = tk.DoubleVar(value=200)
        self.status = tk.StringVar(value='選擇本機圖片資料夾開始閱讀。')
        self.progress = tk.StringVar()
        self.resize_job = None
        self.deadline = 0
        self.scroll_start = 0
        self.scroll_origin = 0.0
        self.next_scroll_draw = 0.0
        self.last_tick = time.monotonic()
        self.scroll_position = 0.0
        self.rowconfigure(0, weight=1)
        self.columnconfigure(1, weight=1)
        self.sidebar = ttk.Frame(self, padding=12, width=260)
        self.sidebar.grid(row=0, column=0, sticky='ns')
        self.sidebar.grid_propagate(False)
        self.sidebar.columnconfigure(0, weight=1)
        self.sidebar.rowconfigure(5, weight=1)
        bar = ttk.Frame(self.sidebar)
        bar.grid(row=0, column=0, sticky='ew')
        ttk.Button(bar, text='選擇資料夾', command=self.choose_folder).pack(side='left')
        ttk.Button(bar, text='全螢幕 F', command=self.fullscreen).pack(side='right')
        self.chapter_box = ttk.Combobox(self.sidebar, state='readonly', width=24)
        self.chapter_box.grid(row=1, column=0, sticky='ew', pady=(8, 12))
        self.chapter_box.bind('<<ComboboxSelected>>', self.select_chapter)
        controls = ttk.Frame(self.sidebar)
        controls.grid(row=2, column=0, sticky='ew')
        controls.columnconfigure((0, 1), weight=1)
        self.previous = ttk.Button(controls, text='上一頁 ←', command=lambda: self.navigate(-1))
        self.previous.grid(row=0, column=0, sticky='ew', padx=(0, 4))
        self.play = ttk.Button(controls, text='自動播放', command=self.toggle)
        self.play.grid(row=1, column=0, columnspan=2, sticky='ew', pady=6)
        self.next = ttk.Button(controls, text='下一頁 →', command=lambda: self.navigate(1))
        self.next.grid(row=0, column=1, sticky='ew')
        ttk.Label(controls, text='閱讀模式').grid(row=2, column=0, sticky='w', pady=6)
        modes = ttk.Combobox(controls, textvariable=self.mode, values=READING_MODES,
                             width=10, state='readonly')
        modes.grid(row=2, column=1, sticky='ew')
        modes.bind('<<ComboboxSelected>>', lambda _: self.change_mode())
        settings = ttk.Frame(self.sidebar)
        settings.grid(row=3, column=0, sticky='ew', pady=(8, 12))
        settings.columnconfigure(0, weight=1)
        timing = ttk.Frame(settings)
        timing.grid(row=0, column=0, sticky='ew')
        ttk.Label(timing, text='每頁總時間').pack(side='left')
        ttk.Label(timing, text='秒').pack(side='right')
        interval = ttk.Spinbox(timing, textvariable=self.seconds, from_=0.1, to=300,
                               increment=0.1, width=5)
        interval.pack(side='right', padx=4)
        ttk.Label(settings, text='捲動速度（自動配合換頁時間）', wraplength=232).grid(
            row=1, column=0, sticky='w', pady=(10, 4))
        ttk.Scale(settings, variable=self.speed, from_=10, to=200).grid(row=2, column=0, sticky='ew')
        corrections = ttk.Frame(self.sidebar)
        corrections.grid(row=4, column=0, sticky='ew')
        corrections.columnconfigure((0, 1), weight=1)
        ttk.Label(corrections, text='合併圖大小').grid(row=0, column=0, sticky='w', pady=6)
        sizing = ttk.Combobox(corrections, textvariable=self.sizing,
                             values=IMAGE_SIZES, width=10, state='readonly')
        sizing.grid(row=0, column=1, sticky='ew')
        sizing.bind('<<ComboboxSelected>>', lambda _: self.change_mode())
        self.merge_button = ttk.Button(corrections, text='合併下一張', command=self.merge_next, state='disabled')
        self.merge_button.grid(row=1, column=0, sticky='ew', padx=(0, 4))
        self.split_button = ttk.Button(corrections, text='拆開此張', command=self.split_current, state='disabled')
        self.split_button.grid(row=1, column=1, sticky='ew')
        ttk.Label(corrections, text='「合併逐張」模式可修正自動分組。', wraplength=232).grid(
            row=2, column=0, columnspan=2, sticky='w', pady=(8, 0))
        ttk.Label(self.sidebar, textvariable=self.progress).grid(row=6, column=0, sticky='w', pady=(12, 4))
        ttk.Label(self.sidebar, textvariable=self.status, wraplength=232).grid(row=7, column=0, sticky='w')
        ttk.Label(self.sidebar, text='空白鍵：播放／暫停\n← →：換圖　F：全螢幕', wraplength=232).grid(
            row=8, column=0, sticky='w', pady=(12, 0))
        viewport = ttk.Frame(self)
        viewport.grid(row=0, column=1, sticky='nsew')
        self.viewport = viewport
        self.canvas = tk.Canvas(viewport, bg='#15191f', highlightthickness=0, yscrollincrement=1)
        scrollbar = ttk.Scrollbar(viewport, orient='vertical', command=self.manual_scroll)
        self.scrollbar = scrollbar
        self.canvas.configure(yscrollcommand=scrollbar.set)
        scrollbar.pack(side='right', fill='y')
        self.canvas.pack(side='left', fill='both', expand=True)
        self.canvas.bind('<Configure>', self.resize)
        self.canvas.bind('<MouseWheel>', self.wheel)
        self.bind('<KeyPress>', self.key)
        self.protocol('WM_DELETE_WINDOW', self.close)
        self.tick_job = self.after(30, self.tick)
        self.position_job = self.after(5000, self.autosave_position)
        self.update_idletasks()
        if folder is not None:
            self.load_folder(folder)

    def interval(self):
        try:
            return max(0.1, min(300.0, float(self.seconds.get())))
        except ValueError:
            return 1.0

    def start_page_timer(self):
        self.scroll_start = time.monotonic()
        self.deadline = self.scroll_start + self.interval()
        self.scroll_origin = self.scroll_position
        self.next_scroll_draw = self.scroll_start + SCROLL_STEP_INTERVAL

    def reset_page_scroll(self):
        """Each image has its own origin; scrolling never changes the next page's origin."""
        self.scroll_position = 0.0
        self.scroll_origin = 0.0
        self.screen = 0
        self.canvas.yview_moveto(0)

    def screen_count(self):
        if not self.photo or not self.scrolls_current():
            return 1
        return viewport_page(self.photo.height(), self.canvas.winfo_height(), 0)[3]

    def show_screen(self, index, *, offset=None):
        count = self.screen_count()
        self.screen = count - 1 if index < 0 else min(index, count - 1)
        anchor, _, self.scroll_height, _ = viewport_page(
            self.photo.height(), self.canvas.winfo_height(), self.screen)
        self.scroll_position = anchor if self.scrolls_current() else 0
        if offset is not None and self.scrolls_current():
            height = max(1, self.canvas.winfo_height())
            self.scroll_position = max(0, min(self.scroll_height - height, round(offset * self.photo.height())))
            self.screen = int(self.scroll_position // height)
        self.canvas.yview_moveto(self.scroll_position / self.scroll_height)
        self.start_page_timer()
        self.update_page_controls()

    def update_page_controls(self):
        count = self.screen_count()
        text = f'{self.page + 1} / {self.page_count()} 張'
        if count > 1:
            text += f' · {self.screen + 1} / {count} 頁'
        self.progress.set(text)
        self.previous.configure(state='disabled' if self.page == 0 and self.screen == 0 else 'normal')
        self.next.configure(state='disabled' if self.page == self.page_count() - 1 and self.screen == count - 1 else 'normal')

    def choose_folder(self):
        folder = filedialog.askdirectory(parent=self, title='選擇圖片、作品或下載資料夾')
        if folder:
            self.load_folder(Path(folder))

    def load_folder(self, folder):
        try:
            chapters = find_chapters(folder)
            selected = folder.resolve()
            if local_images(selected) and (selected / 'manifest.json').is_file():
                chapters = find_chapters(selected.parent)
        except (OSError, ValueError) as exc:
            messagebox.showerror('本機閱讀器', str(exc), parent=self)
            return
        self.pause()
        self.flush_position()
        self.folder = selected
        self.position = self.saved_position = load_position(selected)
        self.display_key = None
        self.chapters = chapters
        self.groups = {}
        chapter_path = self.position[0] if self.position else str(selected)
        default_chapter = next((i for i, (p, _) in enumerate(chapters) if p == selected), 0)
        self.chapter = next((i for i, (p, _) in enumerate(chapters) if str(p) == chapter_path), default_chapter)
        root = selected.parent if any(not p.is_relative_to(selected) for p, _ in chapters) else selected
        self.chapter_box['values'] = [str(path.relative_to(root)) if path != root else path.name
                                      for path, _ in chapters]
        self.chapter_box.current(self.chapter)
        page, offset = 0, None
        if self.position:
            _, image, fraction, mode, sizing = self.position
            if mode in READING_MODES and sizing in IMAGE_SIZES:
                self.mode.set(mode)
                self.sizing.set(sizing)
                self.update_merge_buttons()
            if str(chapters[self.chapter][0]) == chapter_path and image in chapters[self.chapter][1]:
                try:
                    page = next(i for i, paths in enumerate(self.page_groups()) if any(p.name == image for p in paths))
                    offset = fraction if isinstance(fraction, (int, float)) and 0 <= fraction <= 1 else None
                except (OSError, ValueError, StopIteration):
                    pass
        self.show(page, offset=offset)

    def select_chapter(self, _=None):
        self.pause()
        self.chapter = self.chapter_box.current()
        self.show(0)

    def change_mode(self):
        self.pause()
        self.update_merge_buttons()
        self.show(self.page)

    def update_merge_buttons(self):
        state = 'normal' if self.mode.get() == '合併逐張' else 'disabled'
        self.merge_button.configure(state=state)
        self.split_button.configure(state=state)

    def navigate(self, direction):
        if self.chapters:
            target = self.screen + direction
            if not self.loading and 0 <= target < self.screen_count():
                self.show_screen(target)
            elif 0 <= self.page + direction < self.page_count():
                self.show(self.page + direction, screen=-1 if direction < 0 else 0)

    def page_groups(self):
        folder, files = self.chapters[self.chapter]
        if self.mode.get() == '兩張合併':
            return pair_pages([folder / name for name in files])
        if self.mode.get() != '合併逐張':
            return [(folder / name,) for name in files]
        if folder not in self.groups:
            self.groups[folder] = group_fragments([folder / name for name in files])
        return self.groups[folder]

    def page_count(self):
        return len(self.page_groups())

    def merge_next(self):
        if not self.chapters or self.mode.get() != '合併逐張':
            return
        groups = self.page_groups()
        if self.page + 1 < len(groups):
            self.pause()
            groups[self.page:self.page + 2] = [groups[self.page] + groups[self.page + 1]]
            self.show(self.page)

    def split_current(self):
        if not self.chapters or self.mode.get() != '合併逐張':
            return
        groups = self.page_groups()
        if len(groups[self.page]) > 1:
            self.pause()
            groups[self.page:self.page + 1] = [(path,) for path in groups[self.page]]
            self.show(self.page)

    def render_key(self, page):
        paths = self.page_groups()[page]
        merged = self.mode.get() in ('兩張合併', '合併逐張')
        return (paths if merged else paths[0], max(1, self.canvas.winfo_width()),
                max(1, self.canvas.winfo_height()),
                self.mode.get() == '長圖捲動' or (merged and self.sizing.get() != '完整顯示'),
                self.sizing.get() if merged else '完整顯示')

    def show(self, page, *, screen=0, offset=None):
        if not self.chapters:
            return
        self.remember_position()
        try:
            files = self.page_groups()
        except (OSError, ValueError) as exc:
            self.pause()
            if self.future:
                self.future.cancel()
            self.future = None
            self.display_key = None
            self.loading = False
            self.status.set(f'無法分析圖片：{exc}')
            return
        self.page = max(0, min(len(files) - 1, page))
        self.progress.set(f'{self.page + 1} / {len(files)} 張')
        self.previous.configure(state='disabled' if self.page == 0 else 'normal')
        self.next.configure(state='disabled' if self.page == len(files) - 1 else 'normal')
        self.title(f'{self.chapters[self.chapter][0].name} — 本機圖片閱讀器')
        self.loading = True
        self.reset_page_scroll()
        self.pending_screen = screen
        self.pending_offset = offset
        self.canvas.delete('all')
        self.canvas.create_text(30, 30, anchor='nw', fill='white', text='讀取本機圖片…')
        self.pending_key = self.render_key(self.page)
        if self.future:
            self.future.cancel()
        if self.prefetch is not None and self.prefetch_key == self.pending_key:
            self.future = self.prefetch
            self.prefetch = None
        else:
            if self.prefetch:
                self.prefetch.cancel()
            self.prefetch = None
            self.future = self.pool.submit(decode_page, *self.pending_key)
        self.status.set(' + '.join(p.name for p in files[self.page]))

    def finish_render(self):
        future, self.future = self.future, None
        try:
            image = future.result()
            self.photo = ImageTk.PhotoImage(image, master=self)
            self.canvas.delete('all')
            width = self.canvas.winfo_width()
            self.canvas.create_image(width // 2, 0, anchor='n', image=self.photo)
            self.scroll_height = viewport_page(image.height, self.canvas.winfo_height(), 0)[2]
            self.canvas.configure(scrollregion=(0, 0, width, self.scroll_height))
            self.reset_page_scroll()
            self.display_key = self.pending_key
            self.display_mode = self.mode.get(), self.sizing.get()
            self.show_screen(self.pending_screen, offset=self.pending_offset)
            self.status.set(' + '.join(p.name for p in self.page_groups()[self.page]))
            if self.page + 1 < self.page_count():
                self.prefetch_key = self.render_key(self.page + 1)
                self.prefetch = self.pool.submit(decode_page, *self.prefetch_key)
        except Exception as exc:
            self.pause()
            self.canvas.delete('all')
            self.canvas.create_text(30, 30, anchor='nw', width=650, fill='#ffb5a9',
                                    text=f'無法讀取圖片：{exc}\n可按「下一張」繼續。')
            self.status.set('圖片讀取失敗')
            self.display_key = None
        self.loading = False

    def resize(self, _):
        if self.resize_job:
            self.after_cancel(self.resize_job)
        self.resize_job = self.after(180, self.rerender)

    def rerender(self):
        self.resize_job = None
        if self.chapters and self.render_key(self.page) != self.pending_key:
            if self.loading:
                self.show(self.page, screen=self.pending_screen, offset=self.pending_offset)
            else:
                self.show(self.page, offset=self.image_offset() if self.display_key else None)

    def image_offset(self):
        return min(1., self.canvas.yview()[0] * self.scroll_height / self.photo.height())

    def remember_position(self):
        if self.loading or self.display_key is None:
            return
        paths = self.display_key[0]
        image = paths[0] if isinstance(paths, tuple) else paths
        self.position = (str(image.parent), image.name, self.image_offset(), *self.display_mode)

    def flush_position(self):
        self.remember_position()
        if self.position is not None and self.position != self.saved_position:
            if save_position(self.folder, self.position):
                self.saved_position = self.position

    def autosave_position(self):
        self.flush_position()
        self.position_job = self.after(5000, self.autosave_position)

    def pause(self):
        self.running = False
        self.play.configure(text='自動播放')

    def toggle(self):
        if not self.chapters:
            self.choose_folder()
            return
        if self.running:
            self.pause()
            return
        if not self.loading and self.display_key is None:
            return
        if self.page == self.page_count() - 1 and self.chapter == len(self.chapters) - 1:
            if self.screen == self.screen_count() - 1 and (not self.scrolls_current() or self.canvas.yview()[1] >= .99999):
                self.show(0)
        self.running = True
        self.start_page_timer()
        self.play.configure(text='暫停')

    def scrolls_current(self):
        return self.mode.get() == '長圖捲動' or (
            self.mode.get() in ('兩張合併', '合併逐張') and self.sizing.get() != '完整顯示')

    def advance(self):
        if self.screen + 1 < self.screen_count():
            self.show_screen(self.screen + 1)
        elif self.page + 1 < self.page_count():
            self.show(self.page + 1)
        elif self.chapter + 1 < len(self.chapters) and self.chapters[self.chapter + 1][0].parent == self.chapters[self.chapter][0].parent:
            self.chapter += 1
            self.chapter_box.current(self.chapter)
            self.show(0)
        else:
            self.pause()
            self.status.set('已播放到最後一話。')

    def tick(self):
        if self.closed:
            return
        now = time.monotonic()
        dt = min(now - self.last_tick, .1)
        self.last_tick = now
        if self.future is not None and self.future.done():
            self.finish_render()
            # The elapsed time above belongs to the previous image/loading frame.
            # Give the new page a clean first frame at its own origin.
            self.last_tick = time.monotonic()
            self.tick_job = self.after(30, self.tick)
            return
        if self.running and not self.loading:
            if self.scrolls_current():
                height = max(1, self.photo.height())
                _, bottom, scroll_height, _ = viewport_page(height, self.canvas.winfo_height(), self.screen)
                bottom = max(self.scroll_origin, bottom)
                # Fit scrolling into this page's time, reserving the last 15% at the bottom.
                # Long images must not keep pushing the page deadline further into the future.
                duration = max(.01, (self.deadline - self.scroll_start) * .85)
                fraction = max(0, min(1, (now - self.scroll_start) / duration))
                scheduled = self.scroll_origin + (bottom - self.scroll_origin) * fraction
                self.scroll_position = min(bottom, max(scheduled,
                    self.scroll_position + float(self.speed.get()) * dt))
                # Accumulate movement into larger visible steps without changing page timing.
                if now + 1e-9 >= self.next_scroll_draw or now >= self.deadline:
                    self.canvas.yview_moveto(self.scroll_position / scroll_height)
                    self.next_scroll_draw = now + SCROLL_STEP_INTERVAL
            if now >= self.deadline:
                self.advance()
        self.tick_job = self.after(30, self.tick)

    def manual_scroll(self, *args):
        self.pause()
        self.canvas.yview(*args)
        self.sync_scroll()

    def sync_scroll(self):
        if self.photo:
            self.scroll_position = self.canvas.yview()[0] * self.scroll_height
            self.screen = min(self.screen_count() - 1, int((self.scroll_position + .001) / max(1, self.canvas.winfo_height())))
            self.update_page_controls()

    def wheel(self, event):
        self.pause()
        self.canvas.yview_scroll(-int(event.delta / 120) * 80, 'units')
        self.sync_scroll()
        return 'break'

    def fullscreen(self):
        self.attributes('-fullscreen', not self.attributes('-fullscreen'))

    def key(self, event):
        if isinstance(event.widget, (ttk.Entry, ttk.Spinbox, ttk.Combobox)):
            return
        if event.keysym == 'space':
            self.toggle()
        elif event.keysym == 'Left':
            self.navigate(-1)
        elif event.keysym == 'Right':
            self.navigate(1)
        elif event.keysym.lower() == 'f':
            self.fullscreen()
        elif event.keysym == 'Escape':
            self.attributes('-fullscreen', False)
        else:
            return
        return 'break'

    def close(self):
        self.destroy()

    def destroy(self):
        self.flush_position()
        self.closed = True
        if self.resize_job:
            self.after_cancel(self.resize_job)
        self.after_cancel(self.tick_job)
        self.after_cancel(self.position_job)
        self.pool.shutdown(wait=False, cancel_futures=True)
        super().destroy()
