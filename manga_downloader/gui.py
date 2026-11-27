import os
from pathlib import Path
import queue
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from .download import (Cancelled, Client, book_folder, book_url_from_folder,
                       download_chapter, save_book_source)
from .site import SITE_HOST


class App(tk.Tk):
    def __init__(self):
        super().__init__()
        self.title("漫畫下載工具")
        self.geometry("960x730")
        self.minsize(760, 580)
        self.book = None
        self.update_folder = None
        self.busy = False
        self.cancel = threading.Event()
        self.events = queue.Queue()
        self.url = tk.StringVar()
        self.destination = tk.StringVar(value=str(Path.cwd() / "downloads"))
        self.status = tk.StringVar(value=f"貼上 {SITE_HOST} 作品或章節網址，取得目錄。")
        self.caption = tk.StringVar(value="尚未載入作品")
        self.total_progress = tk.StringVar(value="")
        style = ttk.Style(self)
        style.theme_use("vista" if "vista" in style.theme_names() else "clam")
        style.configure("TButton", padding=(10, 6))
        style.configure("Title.TLabel", font=("Microsoft JhengHei UI", 17, "bold"))
        frame = ttk.Frame(self, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="漫畫下載工具", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="取得章節・依序儲存・本機等寬閱讀").pack(anchor="w", pady=(3, 16))
        row = ttk.Frame(frame)
        row.pack(fill="x")
        self.url_entry = ttk.Entry(row, textvariable=self.url)
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.load_button = ttk.Button(row, text="取得目錄", command=self.load)
        self.load_button.pack(side="right")
        self.url_entry.bind("<Return>", lambda _: self.load() if not self.busy else None)
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=12)
        ttk.Label(row, text="儲存位置").pack(side="left", padx=(0, 8))
        self.path_entry = ttk.Entry(row, textvariable=self.destination)
        self.path_entry.pack(side="left", fill="x", expand=True)
        self.browse_button = ttk.Button(row, text="選擇資料夾", command=self.browse)
        self.browse_button.pack(side="left", padx=(8, 0))
        self.update_button = ttk.Button(frame, text="更新已下載作品", command=self.update_book)
        self.update_button.pack(anchor="w", pady=(0, 10))
        ttk.Label(frame, textvariable=self.caption, wraplength=850).pack(anchor="w", pady=(0, 8))
        table = ttk.Frame(frame)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("number", "title", "state"),
                                 show="headings", selectmode="extended", height=12)
        for col, label, width in (("number", "順序", 65), ("title", "章節", 600), ("state", "狀態", 115)):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, stretch=col == "title")
        scrollbar = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=10)
        self.all_button = ttk.Button(row, text="全選", command=lambda: self.tree.selection_set(self.tree.get_children()))
        self.all_button.pack(side="left")
        self.none_button = ttk.Button(row, text="取消選取", command=lambda: self.tree.selection_remove(self.tree.selection()))
        self.none_button.pack(side="left", padx=6)
        ttk.Label(row, text="Ctrl / Shift 可複選章節").pack(side="left")
        self.start_button = ttk.Button(row, text="下載所選章節", command=self.download)
        self.start_button.pack(side="right")
        self.cancel_button = ttk.Button(row, text="取消工作", command=self.stop, state="disabled")
        self.cancel_button.pack(side="right", padx=8)
        self.progress = ttk.Progressbar(frame, maximum=100)
        self.progress.pack(fill="x")
        ttk.Label(frame, textvariable=self.total_progress).pack(anchor="w", pady=(4, 0))
        ttk.Label(frame, textvariable=self.status, wraplength=850).pack(anchor="w", pady=4)
        self.log = tk.Text(frame, height=5, state="disabled", wrap="word", font=("Microsoft JhengHei UI", 9))
        self.log.pack(fill="x", pady=6)
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Button(row, text="開啟下載資料夾", command=self.open_folder).pack(side="left")
        ttk.Button(row, text="開啟本機閱讀器", command=self.open_reader).pack(side="left", padx=8)
        ttk.Button(row, text="選擇圖片資料夾閱讀", command=self.choose_reader).pack(side="left")
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.url.trace_add("write", self.invalidate)
        self.poll_timer = self.after(100, self.poll)

    def invalidate(self, *_):
        self.book = None
        self.update_folder = None
        self.caption.set("網址已變更，請重新取得目錄。")

    def browse(self):
        folder = filedialog.askdirectory(initialdir=self.destination.get())
        if folder:
            self.destination.set(folder)

    def append_log(self, value):
        self.log.configure(state="normal")
        self.log.insert("end", value + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 300:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def set_busy(self, value):
        self.busy = value
        for widget in (self.load_button, self.update_button, self.url_entry, self.path_entry, self.browse_button,
                       self.start_button, self.all_button, self.none_button):
            widget.configure(state="disabled" if value else "normal")
        self.cancel_button.configure(state="normal" if value else "disabled")

    def run(self, job):
        self.cancel.clear()
        self.set_busy(True)
        def worker():
            try:
                job(Client(self.cancel))
            except Cancelled:
                self.events.put(("status", "已取消；已完成的圖片可在下次下載時續傳。"))
            except Exception as exc:
                self.events.put(("error", str(exc)))
            finally:
                self.events.put(("done",))
        threading.Thread(target=worker, daemon=True).start()

    def load(self):
        if self.busy:
            return
        self.book = None
        self.update_folder = None
        url = self.url.get().strip()
        self.status.set("正在取得作品目錄…")
        self.progress["value"] = 0
        self.total_progress.set("")
        def job(client):
            book = client.catalog(url)
            self.events.put(("book", book))
        self.run(job)

    def update_book(self):
        if self.busy:
            return
        selected = filedialog.askdirectory(title="選擇要更新的漫畫作品資料夾",
                                           initialdir=self.destination.get())
        if not selected:
            return
        folder = Path(selected).expanduser().resolve()
        self.book = None
        self.update_folder = None
        self.tree.delete(*self.tree.get_children())
        self.caption.set("正在檢查作品更新…")
        self.status.set("正在取得最新目錄，接著檢查並補齊各章圖片…")
        self.progress["value"] = 0
        self.total_progress.set("")

        def job(client):
            url = book_url_from_folder(folder)
            client.check()
            book = client.catalog(url)
            client.check()
            save_book_source(folder, book)
            self.events.put(("book", book, folder))
            self.download_chapters(client, book, book.chapters, folder.parent,
                                   parent=folder, updating=True)
        self.run(job)

    def download(self):
        if self.busy or not self.book:
            return
        selected = set(self.tree.selection())
        chapters = [chapter for chapter in self.book.chapters if str(chapter.index) in selected]
        if not chapters:
            messagebox.showinfo("選取章節", "請先選取要下載的章節。")
            return
        if not self.destination.get().strip():
            messagebox.showerror("儲存位置", "請選擇下載資料夾。")
            return
        root = Path(self.destination.get()).expanduser().resolve()
        parent = self.update_folder if root == self.update_folder else None
        book = self.book
        for chapter in chapters:
            self.tree.set(str(chapter.index), "state", "等待中")
        self.progress["value"] = 0
        self.status.set("開始下載…")
        def job(client):
            self.download_chapters(client, book, chapters, root, parent=parent)
        self.run(job)

    def download_chapters(self, client, book, chapters, root, *, parent=None, updating=False):
        failures = updated = 0
        for position, chapter in enumerate(chapters, 1):
            client.check()
            self.events.put(("chapter", chapter.index, "檢查中" if updating else "下載中"))
            downloaded = False
            try:
                def progress(current, total, text):
                    nonlocal downloaded
                    downloaded = downloaded or text.startswith("已下載：")
                    self.events.put(("progress", (position - 1 + current / total) / len(chapters) * 100,
                                     f"章節 {position}/{len(chapters)} · 圖片 {current}/{total}",
                                     f"{chapter.title} · {text}"))
                if parent is None:
                    download_chapter(client, book, chapter, root, progress)
                else:
                    download_chapter(client, book, chapter, root, progress, parent=parent)
                updated += int(downloaded)
                state = "已完整" if updating and not downloaded else "完成"
                self.events.put(("chapter", chapter.index, state))
                self.events.put(("log", f"{state}：{chapter.title}"))
            except Cancelled:
                self.events.put(("chapter", chapter.index, "已取消"))
                raise
            except Exception as exc:
                failures += 1
                self.events.put(("chapter", chapter.index, "失敗"))
                self.events.put(("log", f"失敗：{chapter.title}：{exc}"))
            self.events.put(("progress", position / len(chapters) * 100,
                             f"已處理 {position}/{len(chapters)} 章", f"已處理：{chapter.title}"))
        if updating:
            text = ("已是最新，所有章節圖片均完整。" if not updated and not failures else
                    f"更新結束：{updated} 章新增或補齊，{len(chapters) - updated - failures} 章已完整，{failures} 章失敗。")
        else:
            text = f"下載結束：{len(chapters) - failures} 章完成，{failures} 章失敗。"
        self.events.put(("status", text))

    def stop(self):
        self.cancel.set()
        self.cancel_button.configure(state="disabled")
        self.status.set("正在取消，等待目前連線結束…")

    def poll(self):
        try:
            for _ in range(200):
                event = self.events.get_nowait()
                kind, *values = event
                if kind == "book":
                    if len(values) > 1:
                        self.url.set(values[0].url)
                        self.update_folder = values[1]
                        self.destination.set(str(values[1]))
                    self.book = values[0]
                    self.tree.delete(*self.tree.get_children())
                    for chapter in self.book.chapters:
                        self.tree.insert("", "end", iid=str(chapter.index),
                                         values=(chapter.index + 1, chapter.title, "尚未下載"))
                    self.caption.set(f"{self.book.title} · {len(self.book.chapters)} 章")
                    self.status.set("目錄已載入，請選取要下載的章節。")
                elif kind == "chapter":
                    self.tree.set(str(values[0]), "state", values[1])
                elif kind == "progress":
                    self.progress["value"] = values[0]
                    self.total_progress.set(values[1])
                    self.status.set(values[2])
                elif kind == "status":
                    self.status.set(values[0])
                elif kind == "log":
                    self.append_log(values[0])
                elif kind == "error":
                    self.status.set("工作失敗。")
                    self.append_log(values[0])
                    messagebox.showerror("工作失敗", values[0])
                elif kind == "done":
                    for iid in self.tree.get_children():
                        if self.tree.set(iid, "state") in ("等待中", "下載中", "檢查中"):
                            self.tree.set(iid, "state", "未完成")
                    self.set_busy(False)
        except queue.Empty:
            pass
        self.poll_timer = self.after(100, self.poll)

    def destroy(self):
        if hasattr(self, "poll_timer"):
            self.after_cancel(self.poll_timer)
        super().destroy()

    def output_folder(self):
        root = Path(self.destination.get()).expanduser().resolve()
        if root == self.update_folder:
            return root
        return book_folder(root, self.book) if self.book else root

    def open_folder(self):
        folder = self.output_folder()
        if folder.is_dir():
            os.startfile(str(folder))
        else:
            messagebox.showinfo("下載資料夾", "尚未建立下載資料夾。")

    def open_reader(self):
        if self.busy:
            messagebox.showinfo("本機閱讀", "請等候目前工作完成，或先取消工作後再開啟閱讀器。")
            return
        self.read_folder(self.output_folder())

    def choose_reader(self):
        if self.busy:
            messagebox.showinfo("本機閱讀", "請等候目前工作完成，或先取消工作後再開啟閱讀器。")
            return
        folder = filedialog.askdirectory(title="選擇圖片、作品或下載資料夾", initialdir=self.destination.get())
        if folder:
            self.read_folder(Path(folder))

    def read_folder(self, folder):
        try:
            from .desktop_reader import DesktopReader
            DesktopReader(self, folder)
        except ImportError:
            messagebox.showerror("本機閱讀", "缺少圖片套件。請執行 python -m pip install -r requirements.txt")
        except (OSError, ValueError) as exc:
            messagebox.showerror("本機閱讀", str(exc))

    def close(self):
        self.cancel.set()
        self.destroy()


def main():
    App().mainloop()
