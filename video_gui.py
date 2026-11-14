"""Desktop episode selection for the video downloader."""
import os
import importlib.util
from pathlib import Path
import queue
import re
import subprocess
import sys
import threading
import tkinter as tk
from tkinter import filedialog, messagebox, ttk

from manga_downloader.download import safe_name
from video_downloader import Episode, fetch_page, normalize_url, parse_series, parse_video
from video_downloader import completed_episode_ids, save_series_source, series_url_from_folder
from video_downloader import find_series_folders


class VideoCancelled(Exception):
    pass


def check_video_dependencies():
    missing = [name for name in ("yt_dlp", "imageio_ffmpeg")
               if importlib.util.find_spec(name) is None]
    if missing:
        requirements = Path(__file__).with_name("requirements-video.txt")
        raise RuntimeError(
            "目前的 Python 缺少影片下載套件，請先執行：\n"
            f'"{sys.executable}" -m pip install -r "{requirements}"\n'
            "安裝後可直接重新下載。")


def run_video_job(url, output, cancel, on_line):
    """Isolate downloads so cancellation also stops an active FFmpeg child."""
    if cancel.is_set():
        raise VideoCancelled()
    env = dict(os.environ, PYTHONUTF8="1", PYTHONUNBUFFERED="1")
    process = subprocess.Popen(
        [sys.executable, str(Path(__file__).with_name("video_downloader.py")), url,
         "--output", str(output)], stdout=subprocess.PIPE, stderr=subprocess.STDOUT,
        text=True, encoding="utf-8", errors="replace", env=env,
        creationflags=subprocess.CREATE_NO_WINDOW if os.name == "nt" else 0)

    def read_output():
        for line in process.stdout:
            if line.strip():
                on_line(line.strip())

    reader = threading.Thread(target=read_output, daemon=True)
    reader.start()
    try:
        while process.poll() is None:
            if cancel.wait(0.1):
                if os.name == "nt":
                    subprocess.run(["taskkill", "/PID", str(process.pid), "/T", "/F"],
                                   capture_output=True, creationflags=subprocess.CREATE_NO_WINDOW)
                else:
                    process.terminate()
                try:
                    process.wait(timeout=5)
                except subprocess.TimeoutExpired:
                    process.kill()
                    process.wait()
                raise VideoCancelled()
        reader.join(timeout=5)
        if cancel.is_set():
            raise VideoCancelled()
        if process.returncode:
            raise RuntimeError("下載失敗，請查看下方紀錄。")
    finally:
        if process.poll() is None:
            process.kill()
            process.wait()
        reader.join(timeout=5)
        process.stdout.close()


class VideoApp(tk.Tk):
    def __init__(self, initial_url=""):
        super().__init__()
        self.title("影片下載工具")
        self.geometry("960x730")
        self.minsize(760, 580)
        self.busy = False
        self.closing = False
        self.cancel = threading.Event()
        self.events = queue.Queue()
        self.episodes = ()
        self.series = None
        self.loaded = False
        self.last_folder = None
        self.update_folder = None
        self.pending_update = False
        self.url = tk.StringVar(value=initial_url)
        self.destination = tk.StringVar(value=str(Path(__file__).resolve().parent / "downloads" / "videos"))
        self.caption = tk.StringVar(value="尚未載入影片")
        self.status = tk.StringVar(value="貼上單集或劇集網址，按「取得集數」。")
        self.total_progress = tk.StringVar()
        style = ttk.Style(self)
        style.theme_use("vista" if "vista" in style.theme_names() else "clam")
        style.configure("TButton", padding=(10, 6))
        style.configure("Title.TLabel", font=("Microsoft JhengHei UI", 17, "bold"))
        frame = ttk.Frame(self, padding=20)
        frame.pack(fill="both", expand=True)
        ttk.Label(frame, text="影片下載工具", style="Title.TLabel").pack(anchor="w")
        ttk.Label(frame, text="選擇集數・依序下載・儲存 MP4").pack(anchor="w", pady=(3, 16))
        row = ttk.Frame(frame)
        row.pack(fill="x")
        self.url_entry = ttk.Entry(row, textvariable=self.url)
        self.url_entry.pack(side="left", fill="x", expand=True, padx=(0, 8))
        self.load_button = ttk.Button(row, text="取得集數", command=self.load)
        self.load_button.pack(side="right")
        self.url_entry.bind("<Return>", lambda _: self.load())
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=12)
        ttk.Label(row, text="儲存位置").pack(side="left", padx=(0, 8))
        self.path_entry = ttk.Entry(row, textvariable=self.destination)
        self.path_entry.pack(side="left", fill="x", expand=True)
        self.browse_button = ttk.Button(row, text="選擇資料夾", command=self.browse)
        self.browse_button.pack(side="left", padx=(8, 0))
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=(0, 10))
        self.update_button = ttk.Button(row, text="更新已下載劇集", command=self.update_series)
        self.update_button.pack(side="left")
        self.batch_update_button = ttk.Button(row, text="批量更新劇集", command=self.update_all_series)
        self.batch_update_button.pack(side="left", padx=8)
        ttk.Label(frame, textvariable=self.caption, wraplength=850).pack(anchor="w", pady=(0, 8))
        table = ttk.Frame(frame)
        table.pack(fill="both", expand=True)
        self.tree = ttk.Treeview(table, columns=("number", "title", "state"),
                                 show="headings", selectmode="extended", height=12)
        for col, label, width in (("number", "集數", 65), ("title", "影片", 600), ("state", "狀態", 115)):
            self.tree.heading(col, text=label)
            self.tree.column(col, width=width, stretch=col == "title")
        scrollbar = ttk.Scrollbar(table, command=self.tree.yview)
        self.tree.configure(yscrollcommand=scrollbar.set)
        self.tree.pack(side="left", fill="both", expand=True)
        scrollbar.pack(side="right", fill="y")
        row = ttk.Frame(frame)
        row.pack(fill="x", pady=10)
        self.all_button = ttk.Button(row, text="全選", command=lambda: self.select_all(True))
        self.all_button.pack(side="left")
        self.none_button = ttk.Button(row, text="取消選取", command=lambda: self.select_all(False))
        self.none_button.pack(side="left", padx=6)
        ttk.Label(row, text="Ctrl / Shift 可複選集數").pack(side="left")
        self.start_button = ttk.Button(row, text="下載所選集數", command=self.download, state="disabled")
        self.start_button.pack(side="right")
        self.cancel_button = ttk.Button(row, text="取消工作", command=self.stop, state="disabled")
        self.cancel_button.pack(side="right", padx=8)
        self.progress = ttk.Progressbar(frame, maximum=100)
        self.progress.pack(fill="x")
        ttk.Label(frame, textvariable=self.total_progress).pack(anchor="w", pady=(4, 0))
        ttk.Label(frame, textvariable=self.status, wraplength=850).pack(anchor="w", pady=4)
        self.log = tk.Text(frame, height=7, state="disabled", wrap="word", font=("Microsoft JhengHei UI", 9))
        self.log.pack(fill="x", pady=6)
        row = ttk.Frame(frame)
        row.pack(fill="x")
        ttk.Button(row, text="開啟下載資料夾", command=self.open_folder).pack(side="left")
        ttk.Button(row, text="開啟劇集播放器", command=self.open_player).pack(side="left", padx=8)
        self.url.trace_add("write", self.invalidate)
        self.protocol("WM_DELETE_WINDOW", self.close)
        self.poll_timer = self.after(100, self.poll)

    def invalidate(self, *_):
        self.loaded = False
        self.update_folder = None
        self.start_button.configure(state="disabled")
        self.caption.set("網址已變更，請重新取得集數。")

    def browse(self):
        folder = filedialog.askdirectory(initialdir=self.destination.get())
        if folder:
            self.destination.set(folder)

    def update_series(self):
        if self.busy:
            return
        selected = filedialog.askdirectory(title="選擇要更新的劇集資料夾",
                                           initialdir=self.destination.get())
        if not selected:
            return
        folder = Path(selected).resolve()
        self.loaded = False
        self.pending_update = False
        self.tree.delete(*self.tree.get_children())
        self.status.set("正在檢查劇集更新…")
        self.progress["value"] = 0
        self.total_progress.set("")

        def job():
            url = series_url_from_folder(folder)
            series = parse_series(fetch_page(url), url)
            completed = completed_episode_ids(folder)
            if self.cancel.is_set():
                raise VideoCancelled()
            save_series_source(series, folder)
            self.events.put(("update_catalog", series, folder, completed))
        self.run(job)

    def update_all_series(self):
        if self.busy:
            return
        selected = filedialog.askdirectory(title="選擇包含各部劇集的影片總資料夾",
                                           initialdir=self.destination.get())
        if not selected:
            return
        root = Path(selected).resolve()
        self.loaded = False
        self.pending_update = False
        self.update_folder = None
        self.series = None
        self.episodes = ()
        self.last_folder = root
        self.tree.delete(*self.tree.get_children())
        self.caption.set("批量更新劇集")
        self.status.set("正在掃描劇集資料夾…")
        self.progress["value"] = 0
        self.total_progress.set("")

        def job():
            folders = find_series_folders(root)
            if self.cancel.is_set():
                raise VideoCancelled()
            self.events.put(("batch_catalog", folders))
            if not folders:
                self.events.put(("status", "找不到可更新的劇集，請選擇包含「劇名 [ID]」或來源記錄的資料夾。"))
                return
            updated = current = failed = downloaded = 0
            dependencies_checked = False
            for index, folder in enumerate(folders, 1):
                if self.cancel.is_set():
                    raise VideoCancelled()
                iid = str(index)
                label = f"劇集 {index}/{len(folders)} · {folder.name}"
                self.events.put(("episode", iid, "檢查中"))
                self.events.put(("progress", (index - 1) / len(folders) * 100, label))
                try:
                    url = series_url_from_folder(folder)
                    series = parse_series(fetch_page(url), url)
                    if self.cancel.is_set():
                        raise VideoCancelled()
                    completed = completed_episode_ids(folder)
                    missing = [ep for ep in series.episodes if ep.url.rsplit('/', 1)[-1] not in completed]
                    save_series_source(series, folder)
                    if not missing:
                        current += 1
                        self.events.put(("episode", iid, "已是最新"))
                    else:
                        if not dependencies_checked:
                            check_video_dependencies()
                            dependencies_checked = True
                        errors = 0
                        for position, ep in enumerate(missing, 1):
                            if self.cancel.is_set():
                                raise VideoCancelled()
                            self.events.put(("episode", iid, f"下載 {position}/{len(missing)}"))
                            self.events.put(("progress", (index - 1 + (position - 1) / len(missing)) /
                                             len(folders) * 100, f"{label} · {ep.title}"))

                            def on_line(line):
                                match = re.search(r'\[download\]\s+([\d.]+)%', line)
                                if match:
                                    fraction = min(float(match[1]) / 100, 1)
                                    self.events.put(("progress", (index - 1 + (position - 1 + fraction) /
                                                     len(missing)) / len(folders) * 100,
                                                     f"{label} · {ep.title} · {match[1]}%"))
                                else:
                                    self.events.put(("log", f"{folder.name} · {ep.title}：{line}"))
                            try:
                                run_video_job(ep.url, folder, self.cancel, on_line)
                            except VideoCancelled:
                                raise
                            except Exception as exc:
                                errors += 1
                                self.events.put(("log", f"{folder.name} · {ep.title}：{exc}"))
                            else:
                                downloaded += 1
                        if errors:
                            failed += 1
                            self.events.put(("episode", iid, f"{errors} 集失敗"))
                        else:
                            updated += 1
                            self.events.put(("episode", iid, f"補齊 {len(missing)} 集"))
                except VideoCancelled:
                    self.events.put(("episode", iid, "已取消"))
                    raise
                except Exception as exc:
                    failed += 1
                    self.events.put(("episode", iid, "失敗"))
                    self.events.put(("log", f"{folder.name}：{exc}"))
                self.events.put(("progress", index / len(folders) * 100, f"已處理 {index}/{len(folders)} 部劇集"))
            self.events.put(("status", f"批量更新結束：{updated} 部已更新，{current} 部已是最新，"
                             f"{failed} 部失敗；共補下載 {downloaded} 集。"))
        self.run(job)

    def select_all(self, selected):
        if not self.busy:
            if selected:
                self.tree.selection_set(self.tree.get_children())
            else:
                self.tree.selection_remove(self.tree.selection())

    def set_busy(self, value):
        self.busy = value
        for widget in (self.url_entry, self.load_button, self.path_entry,
                       self.browse_button, self.update_button, self.batch_update_button,
                       self.all_button, self.none_button):
            widget.configure(state="disabled" if value else "normal")
        self.start_button.configure(state="normal" if not value and self.loaded else "disabled")
        self.cancel_button.configure(state="normal" if value else "disabled")

    def run(self, job):
        self.cancel.clear()
        self.set_busy(True)

        def worker():
            try:
                job()
            except VideoCancelled:
                self.events.put(("status", "已取消；保留已完成影片與下載暫存檔，可再次選取集數續傳。"))
            except Exception as exc:
                self.events.put(("error", str(exc)))
            finally:
                self.events.put(("done",))
        threading.Thread(target=worker, daemon=True).start()

    def load(self):
        if self.busy:
            return
        self.update_folder = None
        url = self.url.get().strip()
        self.loaded = False
        self.tree.delete(*self.tree.get_children())
        self.status.set("正在取得影片集數…")
        self.caption.set("正在載入…")
        self.progress["value"] = 0
        self.total_progress.set("")

        def job():
            normalized = normalize_url(url)
            source = fetch_page(normalized)
            if self.cancel.is_set():
                raise VideoCancelled()
            if "/s/" in normalized:
                series = parse_series(source, normalized)
                self.events.put(("catalog", series, series.episodes, series.title))
            else:
                video = parse_video(source, normalized)
                self.events.put(("catalog", None, (Episode(1, video.title, video.page_url),), video.title))
        self.run(job)

    def download(self):
        if self.busy or not self.loaded:
            return
        selected = set(self.tree.selection())
        episodes = [ep for ep in self.episodes if str(ep.number) in selected]
        folder = Path(self.destination.get()).expanduser().resolve()
        updating = self.update_folder is not None and folder == self.update_folder
        if updating:
            completed = completed_episode_ids(folder)
            episodes = [ep for ep in episodes if ep.url.rsplit('/', 1)[-1] not in completed]
        if not episodes:
            messagebox.showinfo("選取集數", "請先選取要下載的集數。", parent=self)
            return
        if not self.destination.get().strip():
            messagebox.showerror("儲存位置", "請選擇下載資料夾。", parent=self)
            return
        try:
            check_video_dependencies()
        except RuntimeError as exc:
            messagebox.showerror("缺少下載套件", str(exc), parent=self)
            self.append_log(str(exc))
            self.status.set("缺少下載套件，尚未開始下載。")
            return
        if self.series and not updating:
            folder /= f"{safe_name(self.series.title)} [{self.series.id}]"
        self.last_folder = folder
        for ep in episodes:
            self.tree.set(str(ep.number), "state", "等待中")
        self.progress["value"] = 0
        self.status.set("正在下載所選集數…")

        def job():
            if self.series:
                save_series_source(self.series, folder)
            failures = 0
            for position, ep in enumerate(episodes, 1):
                if self.cancel.is_set():
                    raise VideoCancelled()
                self.events.put(("episode", ep.number, "下載中"))
                self.events.put(("progress", (position - 1) / len(episodes) * 100,
                                 f"影片 {position}/{len(episodes)} · {ep.title}"))

                def on_line(line):
                    match = re.search(r'\[download\]\s+([\d.]+)%', line)
                    if match:
                        fraction = min(float(match[1]) / 100, 1)
                        self.events.put(("progress", (position - 1 + fraction) / len(episodes) * 100,
                                         f"影片 {position}/{len(episodes)} · {ep.title} · {match[1]}%"))
                    else:
                        self.events.put(("log", line))
                try:
                    run_video_job(ep.url, folder, self.cancel, on_line)
                except VideoCancelled:
                    self.events.put(("episode", ep.number, "已取消"))
                    raise
                except Exception as exc:
                    failures += 1
                    self.events.put(("episode", ep.number, "失敗"))
                    self.events.put(("log", f"{ep.title}：{exc}"))
                else:
                    self.events.put(("episode", ep.number, "完成"))
                self.events.put(("progress", position / len(episodes) * 100,
                                 f"已處理 {position}/{len(episodes)} 集"))
            self.events.put(("status", f"下載結束：{len(episodes) - failures} 集完成，{failures} 集失敗。"))
        self.run(job)

    def stop(self):
        self.cancel.set()
        self.cancel_button.configure(state="disabled")
        self.status.set("正在取消，請稍候…")

    def append_log(self, value):
        self.log.configure(state="normal")
        self.log.insert("end", value + "\n")
        if int(self.log.index("end-1c").split(".")[0]) > 300:
            self.log.delete("1.0", "100.0")
        self.log.see("end")
        self.log.configure(state="disabled")

    def poll(self):
        try:
            for _ in range(200):
                kind, *values = self.events.get_nowait()
                if kind == "batch_catalog":
                    folders = values[0]
                    self.tree.delete(*self.tree.get_children())
                    for index, folder in enumerate(folders, 1):
                        self.tree.insert("", "end", iid=str(index), values=(index, folder.name, "等待中"))
                    self.caption.set(f"批量更新 · {len(folders)} 部劇集")
                elif kind == "catalog":
                    self.series, self.episodes, title = values
                    self.tree.delete(*self.tree.get_children())
                    for ep in self.episodes:
                        self.tree.insert("", "end", iid=str(ep.number), values=(ep.number, ep.title, "尚未下載"))
                    self.loaded = True
                    self.caption.set(f"{title} · {len(self.episodes)} 集")
                    self.status.set("集數已載入，請選取要下載的集數。")
                elif kind == "update_catalog":
                    self.series, folder, completed = values
                    self.url.set(f"https://rouvb1.xyz/s/{self.series.id}")
                    self.update_folder = folder
                    self.destination.set(str(folder))
                    self.last_folder = folder
                    self.episodes = self.series.episodes
                    self.tree.delete(*self.tree.get_children())
                    missing = []
                    for ep in self.episodes:
                        exists = ep.url.rsplit('/', 1)[-1] in completed
                        self.tree.insert("", "end", iid=str(ep.number),
                                         values=(ep.number, ep.title, "已下載" if exists else "尚未下載"))
                        if not exists:
                            missing.append(str(ep.number))
                    self.tree.selection_set(missing)
                    self.loaded = True
                    self.caption.set(f"{self.series.title} · {len(self.episodes)} 集")
                    self.status.set(f"發現 {len(missing)} 集待補下載。" if missing else "已是最新，沒有缺少的集數。")
                    self.pending_update = bool(missing)
                elif kind == "episode":
                    self.tree.set(str(values[0]), "state", values[1])
                elif kind == "progress":
                    self.progress["value"] = values[0]
                    self.total_progress.set(values[1])
                elif kind == "status":
                    self.status.set(values[0])
                elif kind == "log":
                    self.append_log(values[0])
                elif kind == "error":
                    self.status.set("工作失敗，請查看紀錄。")
                    self.append_log(values[0])
                    if not self.closing:
                        messagebox.showerror("工作失敗", values[0], parent=self)
                elif kind == "done":
                    for iid in self.tree.get_children():
                        if (self.tree.set(iid, "state") in ("等待中", "下載中", "檢查中") or
                                self.tree.set(iid, "state").startswith("下載 ")):
                            self.tree.set(iid, "state", "未完成")
                    self.set_busy(False)
                    if self.closing:
                        self.destroy()
                        return
                    if self.pending_update:
                        self.pending_update = False
                        if not self.cancel.is_set():
                            self.download()
        except queue.Empty:
            pass
        self.poll_timer = self.after(100, self.poll)

    def destroy(self):
        if hasattr(self, "poll_timer"):
            self.after_cancel(self.poll_timer)
        super().destroy()

    def open_folder(self):
        folder = self.last_folder or Path(self.destination.get()).expanduser().resolve()
        if folder.is_dir():
            os.startfile(str(folder))
        else:
            messagebox.showinfo("下載資料夾", "尚未建立下載資料夾。", parent=self)

    def open_player(self):
        if importlib.util.find_spec('PySide6') is None:
            messagebox.showerror('缺少播放器套件',
                                 f'請先執行：\n"{sys.executable}" -m pip install -r requirements-player.txt', parent=self)
            return
        folder = self.last_folder or Path(self.destination.get()).expanduser().resolve()
        if not self.last_folder and self.series:
            candidate = folder / f'{safe_name(self.series.title)} [{self.series.id}]'
            if candidate.is_dir():
                folder = candidate
        try:
            subprocess.Popen([sys.executable, str(Path(__file__).with_name('video_player.py')), str(folder)],
                             env=dict(os.environ, PYTHONUTF8='1'),
                             creationflags=subprocess.CREATE_NO_WINDOW if os.name == 'nt' else 0)
        except OSError as exc:
            messagebox.showerror('無法開啟播放器', str(exc), parent=self)

    def close(self):
        if self.busy:
            self.closing = True
            self.stop()
            self.status.set("正在停止工作，完成後關閉視窗…")
        else:
            self.destroy()


if __name__ == "__main__":
    VideoApp(sys.argv[1] if len(sys.argv) > 1 else "").mainloop()
