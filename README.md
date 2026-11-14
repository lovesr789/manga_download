# Windows 漫畫下載工具

## 影片下載

新增獨立的 `video_downloader.py`，支援 `rouvb1.xyz/v/影片ID` 的單集，以及 `rouvb1.xyz/s/劇集ID` 的全集下載。預設儲存至 `downloads/videos`，以影片名稱與 ID 命名，並合併為 MP4。全集會按集數依序下載，存放於 `downloads/videos/劇集名稱 [劇集ID]/`。

首次使用先安裝影片專用依賴（含 FFmpeg，無須另外手動安裝）：

```powershell
python -m pip install -r requirements-video.txt
```

雙擊 `downlad_video.bat` 開啟影片下載視窗：

1. 貼上單集或劇集網址，按「取得集數」。
2. 在清單中選取要下載的集數；Ctrl / Shift 可複選，也可按「全選」。
3. 選擇儲存位置，按「下載所選集數」。視窗會顯示進度及每集狀態。
4. 可按「取消工作」停止下載，保留已完成的影片與續傳暫存檔。按「開啟下載資料夾」查看影片。

也可執行 `python video_gui.py` 開啟視窗。原有命令列操作仍可使用（劇集網址會下載全集）：

```powershell
python video_downloader.py "https://rouvb1.xyz/v/cmv7lm724000xmuxwd7i8fwgq"
python video_downloader.py "https://rouvb1.xyz/v/cmv7lm724000xmuxwd7i8fwgq" -o "D:\Videos"
python video_downloader.py "https://rouvb1.xyz/v/cmv7lm724000xmuxwd7i8fwgq" --info
python video_downloader.py "https://rouvb1.xyz/s/cmur6r3tn0000s60sjultt3eu"
python video_downloader.py "https://rouvb1.xyz/s/cmur6r3tn0000s60sjultt3eu" --info
```

若使用專案 `.venv`，請用 `.venv\Scripts\python.exe -m pip install -r requirements-video.txt` 安裝至同一環境。可用 `--ffmpeg "C:\工具\ffmpeg.exe"` 指定現有 FFmpeg。

`downlad_video.bat` 會優先使用影片專用環境 `.venv-video`，其次才是 `.venv` 與系統 Python。若要建立影片專用環境，執行 `python -m venv .venv-video`，再執行 `.venv-video\Scripts\python.exe -m pip install -r requirements-video.txt`。若環境已存在，要更新影片套件也請使用這個 Python；命令列下載可用 `.venv-video\Scripts\python.exe video_downloader.py "影片或劇集網址"`。

全集下載時，某集失敗會顯示原因並繼續其他集數，最後列出失敗集數。重新執行同一劇集網址會略過劇集資料夾內已完成的影片，並嘗試續傳或重試其餘集數。先前單集下載在 `downloads/videos` 根目錄的影片不會自動搬進劇集資料夾。

下載會顯示進度、重試暫時性錯誤；按 Ctrl+C 可中止，保留 `.part` 與分段進度檔，再執行相同指令可嘗試續傳。完成的檔案會略過。網站更換播放來源或暫存檔損壞時，可能需要重新下載。腳本只讀取公開播放資料，不處理登入、驗證或 DRM。原有漫畫工具的操作方式不變。

Python 3.11 以上的 Windows 桌面應用程式，使用 Tkinter 視窗與 Pillow 圖片解碼。漫畫下載工具本身只使用標準函式庫；桌面閱讀器需要 Pillow。

## 啟動

安裝含 Tcl/Tk 的 Python，先執行 `python -m pip install -r requirements.txt`。雙擊 `download_manga.bat`，或在專案目錄執行：

```powershell
python main.py
```

1. 貼上 `https://rouman5.com/books/作品ID` 或其章節網址，按「取得目錄」。
2. 選擇儲存位置與章節；Ctrl / Shift 可複選，也可按「全選」。
3. 按「下載所選章節」。圖片按照網站清單的閱讀順序，以 `0001.jpg` 等補零檔名儲存。
4. 下載完成後按「開啟本機閱讀器」，直接在桌面視窗中閱讀。也可按「選擇圖片資料夾閱讀」，閱讀其他已下載的圖片。

## 本機閱讀器

`download_manga.bat` 和 `reader.bat` 會透過 `run_python.bat` 自動尋找已安裝 Tk 與 Pillow 的 Python 3.11 以上版本，優先使用專案的 `.venv`。電腦有多個 Python 版本時，可直接使用這兩個啟動檔，避免誤用缺少套件的版本。

雙擊 `reader.bat`，選擇圖片資料夾、作品資料夾或整個 `downloads`，即可在獨立桌面視窗閱讀。閱讀器只讀取硬碟中的圖片，不使用瀏覽器、不啟動網頁伺服器，也不會發出網路請求。上方選單可以切換章節，或重新選擇資料夾以載入新圖片。選擇作品資料夾後，自動播放會依序接續同作品下一話；選擇附有 manifest.json 的單話資料夾時，也會載入同作品其他話，從選定章節開始。不同作品之間不會自動跳轉。

- **兩張合併（預設）**：按圖片順序，每兩張 JPG 等圖片上下合併為一張畫面；「下一張」依序顯示 1＋2、3＋4、5＋6，最後剩一張時單獨顯示。自動播放與預先載入也按兩張一組處理。原始圖片不會修改。
- **合併逐張**：依固定切片高度與較短尾段推定分組，先還原每個檔案、再合併完整畫面。可用「合併下一張」或「拆開此張」修正分組，修正僅保留至關閉資料夾。
- 兩種合併模式預設使用「原圖寬度」保留文字大小，也可選「適合寬度」或「完整顯示」。較長的合併圖會在頂部停留、依捲動速度往下移動，底部再停留指定秒數後換下一組；也可手動滾輪閱讀，手動操作會暫停播放。
- **逐張播放**：按「自動播放」，預設每 5 秒切換下一張，可調整為 1～300 秒。圖片完整載入後才開始計時，並預先載入下一張。最後一張顯示完畢後自動接續同作品下一話，最後一話結束才停止。
- **長圖捲動**：依視窗寬度顯示圖片，可調整捲動速度，捲到底部後停留指定秒數再換下一張。手動滾輪或拖曳捲軸會暫停播放。
- 支援上一張／下一張、章節切換、全螢幕。空白鍵播放／暫停，左右方向鍵換圖，F 切換全螢幕，Esc 離開全螢幕。
- 下載工具產生的圖片依 `manifest.json` 的頁碼順序閱讀；其他圖片按檔名數字排序（例如 1、2、10）。
- 部分網站圖片以橫向區塊倒序儲存；桌面閱讀器依 `manifest.json` 中的來源網址，自動套用網站相同的區塊還原，再進行縮放。已下載的圖片不需重新下載，也不會修改原始檔或雜湊。請將 `manifest.json` 和圖片放在一起，才能正確還原這些圖片。
- 可閱讀尚未下載完成章節中已存好的圖片，不會更改下載進度或寫入圖片資料夾。舊版產生的 HTML 頁面可保留，桌面閱讀器不使用它們。

## 下載行為

- 作品與章節各自建立資料夾，Windows 不支援的檔名字元會替換。
- 依網站章節索引排序；網址最後的 `/9` 是索引 9，對應第 10 個章節。
- 解析章節頁的 `imagePaths`，保留原始陣列順序，不抓廣告、封面或 loading 佔位圖，也不執行網頁腳本。
- 單線依序下載，請求間隔至少 0.3 秒；暫時性網路錯誤最多嘗試 3 次。
- 圖片先寫入 `.part`，確認檔頭格式後才改為正式檔名；保留原圖尺寸、格式與內容。
- 每張圖片記錄 SHA-256；再次下載時檢查來源與雜湊，略過已完成的圖片，損壞的檔案會重新下載。這是逐張續傳，不是單一圖片的位元組續傳。
- 取消後保留完成的圖片；網路讀取逾時設定為 20 秒，取消需等待目前讀取返回。章節失敗會記錄原因並繼續後續章節，可重新選取失敗章節重試。
- `manifest.json` 用於續傳及圖片排序，請與圖片一起保留。桌面閱讀器也能讀取未完成章節中已存好的圖片。

資料夾範例：

```text
downloads/
  作品名稱 [作品ID]/
    index.html
    0001_章節名稱/
      0001.jpg
      0002.webp
      manifest.json
      reader.html
```

目前支援 `rouman5.com` 的公開頁面格式。網站改版、網址更換或需要登入／驗證時，可能需要更新解析器；程式不處理登入或驗證。

## 測試

```powershell
python -m unittest discover -s tests -v
```

## 打包成 Windows EXE（選用）

在 Windows 上執行：

```powershell
python -m pip install pyinstaller
python -m PyInstaller --onefile --windowed --add-data "manga_downloader/reader.html;manga_downloader" --name MangaDownloader main.py
```

輸出位於 `dist/MangaDownloader.exe`。請先測試原始碼版本可正常開啟視窗。
