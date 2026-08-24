# 流光影匣 / Lumenbox

本機個人備份工具。貼上公開連結，解析後選畫質，下載到這台電腦。

不是雲端服務。程式跑在 `127.0.0.1:8787`，畫面用獨立視窗（Windows WebView2）。關掉視窗就停止服務。

僅供個人備份你有權存取的內容。不支援 Netflix、Disney+ 等 DRM。

## 支援平台

| 平台 | 影片 | 圖片／圖集 |
| --- | --- | --- |
| YouTube | 單一影片 | — |
| Bilibili | 可以 | — |
| X | 可以 | 可以 |
| Threads | 可以 | 可以 |
| TikTok | 可以 | 可以（`/photo/`） |
| 抖音 | 可以 | 可以（`/note/`） |
| Instagram | 可以 | 可以 |
| 小紅書 | 可以 | 可以 |
| Facebook | 可以 | 看貼文 |

Threads、Facebook、抖音，以及部分 Instagram／X，通常需要 cookies。

---

## How to install（Windows）

需要：

1. [Python 3.12+](https://www.python.org/downloads/)（安裝時勾選 **Add python.exe to PATH**）
2. [ffmpeg](https://www.gyan.dev/ffmpeg/builds/) 加入 PATH（合併影音會用到）
3. 已安裝 Microsoft Edge（獨立視窗用 WebView2）

步驟：

```powershell
cd path\to\lumenbox
python -m venv .venv
.\.venv\Scripts\python.exe -m pip install -r requirements.txt
```

第一次也可以直接雙擊 `start.bat`，它會建 venv、裝套件、啟動服務。

### 日常開啟（獨立視窗）

```powershell
wscript .\open-lumenbox.vbs
```

或建立桌面捷徑：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\make_shortcut.ps1
```

關掉視窗即結束。備用結束捷徑：

```powershell
powershell -NoProfile -ExecutionPolicy Bypass -File .\scripts\make_stop_shortcut.ps1
```

下載目錄：`%USERPROFILE%\LumenBox-DL`

### Cookies（可選）

1. Chrome 安裝擴充功能 **Get cookies.txt LOCALLY**
2. 匯出 Netscape 格式的 `cookies.txt`
3. 在 app 裡按「匯入cookie」

不要把 `cookies.txt` 提交到 Git。

---

## How to install（macOS / Linux，開發用）

目前啟動腳本以 Windows 為主。其他系統可手動：

```bash
python3 -m venv .venv
source .venv/bin/activate
pip install -r requirements.txt
uvicorn app:app --host 127.0.0.1 --port 8787
```

瀏覽器開 http://127.0.0.1:8787

---

## 上傳 GitHub 前請確認

- 沒有 `.venv/`
- 沒有 `cookies.txt`、沒有 `*.log`
- 沒有本機路徑（下載目錄用 `~/LumenBox-DL`）

建議：

```powershell
git init
git add .
git status
```

看過沒有個資再 commit、在 GitHub 建空 repo 後 `git remote add` + `git push`。

---

## 技術

- FastAPI + uvicorn + yt-dlp（`yt-dlp-threads`）
- Windows 視窗：pywebview（Edge WebView2）
- 前端：`static/`
- 同時下載最多 2 個

## 授權

MIT。yt-dlp 及其外掛各依原專案授權。
