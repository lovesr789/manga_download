"""Standalone local reader launcher; accepts an optional folder argument."""
from pathlib import Path
import sys
import tkinter as tk
from tkinter import filedialog, messagebox


def main():
    root = tk.Tk()
    root.withdraw()
    try:
        from manga_downloader.desktop_reader import DesktopReader, find_chapters
        trial = '--trial' in sys.argv[1:]
        folder = find_chapters(Path(__file__).parent / 'downloads')[0][0] if trial else (
            sys.argv[1] if len(sys.argv) > 1 else filedialog.askdirectory(
            title="選擇圖片、作品或下載資料夾", initialdir=Path(__file__).parent / "downloads")
        )
        if folder:
            reader = DesktopReader(root, Path(folder))
            root.wait_window(reader)
    except ImportError:
        messagebox.showerror('本機閱讀器', '缺少圖片套件。請執行 python -m pip install -r requirements.txt')
    except (OSError, ValueError) as exc:
        messagebox.showerror("本機閱讀器", str(exc))
    finally:
        root.destroy()


if __name__ == "__main__":
    main()
