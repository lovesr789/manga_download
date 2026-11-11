# Windows 漫畫下載工具

Python 3.11 以上的 Windows 桌面應用程式，使用內建 Tkinter，執行不需要安裝第三方套件。

## 啟動

安裝含 Tcl/Tk 的 Python，雙擊 `start.bat`，或在專案目錄執行：

```powershell
python main.py
```

1. 貼上 `https://rouman5.com/books/作品ID` 或其章節網址，按「取得目錄」。
2. 選擇儲存位置與章節；Ctrl / Shift 可複選，也可按「全選」。
3. 按「下載所選章節」。圖片按照網站清單的閱讀順序，以 `0001.jpg` 等補零檔名儲存。
4. 下載完成後按「開啟本機閱讀目錄」，用瀏覽器離線閱讀。閱讀頁提供統一顯示寬度與自動捲動速度調整，空白鍵可暫停或繼續。

## 下載行為

- 作品與章節各自建立資料夾，Windows 不支援的檔名字元會替換。
- 依網站章節索引排序；網址最後的 `/9` 是索引 9，對應第 10 個章節。
- 解析章節頁的 `imagePaths`，保留原始陣列順序，不抓廣告、封面或 loading 佔位圖，也不執行網頁腳本。
- 單線依序下載，請求間隔至少 0.3 秒；暫時性網路錯誤最多嘗試 3 次。
- 圖片先寫入 `.part`，確認檔頭格式後才改為正式檔名；保留原圖尺寸、格式與內容。
- 每張圖片記錄 SHA-256；再次下載時檢查來源與雜湊，略過已完成的圖片，損壞的檔案會重新下載。這是逐張續傳，不是單一圖片的位元組續傳。
- 取消後保留完成的圖片；網路讀取逾時設定為 20 秒，取消需等待目前讀取返回。章節失敗會記錄原因並繼續後續章節，可重新選取失敗章節重試。
- 只有下載完成的章節會出現在本機閱讀目錄。`manifest.json` 用於續傳，請與圖片一起保留。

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
python -m PyInstaller --onefile --windowed --name MangaDownloader main.py
```

輸出位於 `dist/MangaDownloader.exe`。請先測試原始碼版本可正常開啟視窗。
