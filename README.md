# Windows 漫畫下載工具

## 本機劇集播放器

雙擊 `video_player.bat` 開啟獨立桌面播放器，或在影片下載視窗按「開啟劇集播放器」，直接觀看目前下載的劇集。播放器使用 Qt Multimedia，不需要另外安裝 VLC，也不透過網頁或網路播放。首次使用先在影片環境安裝：

```powershell
.venv-video\Scripts\python.exe -m pip install -r requirements-player.txt
```

若沒有 `.venv-video`，使用 `python -m pip install -r requirements-player.txt`。也可執行 `python video_player.py "D:\Videos"`，或將影片／資料夾拖到 `video_player.bat` 開啟。

- 「開啟資料夾」可選單部劇或影片總資料夾；左側可切換劇集，雙擊集數播放。「開啟影片」會載入同資料夾其他影片，從選定影片開始。
- 依來源記錄的集數排序；舊資料夾則辨識「第 N 集」或按檔名數字排序，避免第 10 集排在第 2 集之前。下載暫存檔、空檔與分段檔不列入清單。
- 預設播完自動接同部劇的下一個已下載集數，最後一集播完停止。可取消「自動播放下一集」；不會自動跳到另一部劇。
- 自動記住每集觀看位置與已看完狀態。「繼續上次觀看」接續該劇上次的集數；已看完的影片再次選取時從頭播放。開啟播放器會還原上次的資料夾與影片。
- 音量、靜音、播放速度、自動下一集設定與視窗大小會保留。設定調整後儲存；播放進度每 5 秒儲存，暫停、換集與關閉時也會儲存。
- 支援播放／暫停、上一集／下一集、前後 10 秒、拖曳進度條、從頭播放、0.5～2 倍速、全螢幕，以及影片內嵌音軌／字幕切換。字幕選項只列出影片內嵌的字幕。
- 空白鍵播放／暫停，左右鍵前後 10 秒，上下鍵調整音量，M 靜音，F 或雙擊影片切換全螢幕，Esc 退出全螢幕，PgUp／PgDn 換集，Ctrl+O 開啟影片，Ctrl+L 開啟資料夾；滑鼠滾輪也可調整音量。
- 下載新集數後按「重新掃描」更新播放清單，保留目前觀看位置；播放中可持續下載其他集數。

記憶資料儲存在專案的 `.video-player/state.json`，不會修改影片。保留此檔即可保留設定與觀看進度；刪除它可重設。檔名保留下載器的 `[影片ID]` 時，影片搬移或改標題後仍可辨識該集進度。支援 MP4、MKV、WebM 等本機影片，能否播放仍取決於影片編碼；讀取失敗會顯示原因，可選其他集數繼續觀看。

播放引擎 API 參考：[Qt for Python QMediaPlayer](https://doc.qt.io/qtforpython-6/PySide6/QtMultimedia/QMediaPlayer.html)。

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

追劇更新時，按「更新已下載劇集」，選擇該劇的資料夾（例如 `downloads/videos/劇集名稱 [劇集ID]`），就會自動取得最新集數並補下載缺少的影片，不必重新尋找網址。已下載的集數會略過；沒有缺集時顯示「已是最新」。未完成的 `.part` 檔仍會嘗試續傳。

要一次更新多部劇，按「批量更新劇集」，選擇影片總資料夾（例如 `downloads/videos`）。程式會辨識其下一層含來源記錄或以「劇名 [ID]」命名的資料夾，依序補下載缺集，並顯示每部劇的處理結果與最後統計。沒有來源的其他資料夾會略過，不會深入掃描更下層；某部劇或某集失敗時會記錄原因並繼續處理其餘項目。可按「取消工作」停止，再次批量更新時會略過已完成影片。

舊版建立的「劇集名稱 [劇集ID]」資料夾也可直接更新。新版會在劇集資料夾內儲存 `.video-series.json` 來源記錄，請保留此檔，之後即使搬移或重新命名資料夾也能更新。單部更新時請選擇該劇資料夾，批量更新時則選擇整個 `videos` 資料夾；先前只下載單集、未保留劇集來源的資料夾，需先以劇集網址下載。

也可執行 `python video_gui.py` 開啟視窗。原有命令列操作仍可使用（劇集網址會下載全集）：

```powershell
python video_downloader.py "https://rouvb1.xyz/v/cmv7lm724000xmuxwd7i8fwgq"
python video_downloader.py "https://rouvb1.xyz/v/cmv7lm724000xmuxwd7i8fwgq" -o "D:\Videos"
python video_downloader.py "https://rouvb1.xyz/v/cmv7lm724000xmuxwd7i8fwgq" --info
python video_downloader.py "https://rouvb1.xyz/s/cmur6r3tn0000s60sjultt3eu"
python video_downloader.py "https://rouvb1.xyz/s/cmur6r3tn0000s60sjultt3eu" --info
python video_downloader.py --update "D:\Videos\劇集名稱 [劇集ID]"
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

1. 貼上 `https://roum29.xyz/books/作品ID` 或其章節網址，按「取得目錄」。
2. 選擇儲存位置與章節；Ctrl / Shift 可複選，也可按「全選」。
3. 按「下載所選章節」。圖片按照網站清單的閱讀順序，以 `0001.jpg` 等補零檔名儲存。
4. 下載完成後按「開啟本機閱讀器」，直接在桌面視窗中閱讀。也可按「選擇圖片資料夾閱讀」，閱讀其他已下載的圖片。

追更或補齊下載進度時，按「更新已下載作品」，選擇現有的作品資料夾（例如 `downloads/作品名稱 [作品ID]`），不必重新尋找網址或選章節。程式會取得最新目錄，依序核對每章最新圖片清單與本機圖片雜湊，新增章節、缺少或損壞的圖片會補下載，完整圖片直接略過。所有章節均完整時顯示「已是最新」；某章失敗會記錄原因並繼續其他章節，可取消後再次更新續傳。

舊版資料夾可依章節的 `manifest.json` 或資料夾名稱中的作品 ID 辨識來源；新版另會儲存 `.manga-book.json` 作品來源記錄，請保留。選定的作品資料夾即為更新位置，即使作品或章節更改標題、資料夾重新命名，也會依來源記錄沿用現有內容。請選擇單一作品資料夾，而非整個 `downloads` 或單一章節資料夾。新舊網站網域會統一辨識，既有圖片符合記錄時可繼續使用。

## 本機閱讀器

`download_manga.bat` 和 `reader.bat` 會透過 `run_python.bat` 自動尋找已安裝 Tk 與 Pillow 的 Python 3.11 以上版本，優先使用專案的 `.venv`。電腦有多個 Python 版本時，可直接使用這兩個啟動檔，避免誤用缺少套件的版本。

雙擊 `reader.bat`，選擇圖片資料夾、作品資料夾或整個 `downloads`，即可在獨立桌面視窗閱讀。閱讀器只讀取硬碟中的圖片，不使用瀏覽器、不啟動網頁伺服器，也不會發出網路請求。左側選單可以切換章節，或重新選擇資料夾以載入新圖片。選擇作品資料夾後，自動播放會依序接續同作品下一話；選擇附有 manifest.json 的單話資料夾時，也會載入同作品其他話，從選定章節開始。不同作品之間不會自動跳轉。

- **兩張合併（預設）**：按圖片順序，每兩張 JPG 等圖片上下合併為一張畫面；「下一張」依序顯示 1＋2、3＋4、5＋6，最後剩一張時單獨顯示。自動播放與預先載入也按兩張一組處理。原始圖片不會修改。
- **合併逐張**：依固定切片高度與較短尾段推定分組，先還原每個檔案、再合併完整畫面。可用「合併下一張」或「拆開此張」修正分組，修正僅保留至關閉資料夾。
- 閱讀控制項、章節選單與狀態資訊集中於左側，右側圖片使用完整視窗高度。兩種合併模式預設使用「原圖寬度」保留文字大小，也可選「適合寬度」或「完整顯示」。自動播放依「每頁總時間」控制完整節奏：切到圖片後往下捲，在底部短暫停留，再切下一組；捲動包含在每頁時間內，不會拖延換頁。基本捲速預設為滑桿最快的每秒 200 像素；長圖會依剩餘時間自動加速，以準時捲到底。手動滾輪閱讀會暫停播放。
- **逐張播放**：按「自動播放」，預設每 1 秒切換下一張，可調整為 0.1～300 秒。合併與長圖模式同樣預設每頁共 1 秒，含捲動及底部停留。圖片完整載入後才開始計時，並預先載入下一張。最後一張顯示完畢後自動接續同作品下一話，最後一話結束才停止。
- **長圖捲動**：依視窗寬度顯示圖片，在每頁設定時間內往下捲動並換下一張。自動捲動採較大的步幅，每次約累積原本三次的小幅移動，保留相同的每頁總時間與捲到底的時間。手動滾輪或拖曳捲軸會暫停播放。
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

目前使用 `roum29.xyz` 下載，舊的 `rouman5.com` 作品或章節網址會自動轉成新網域。網站改版、網址更換或需要登入／驗證時，可能需要更新解析器；程式不處理登入或驗證。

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
