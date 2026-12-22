# 股市消息整合（stock-news-digest）

把散落各處的股市消息整理成一個網頁：股癌、游庭皓的公開發文與節目，外資報告與研調的媒體轉述，證交所、Fed 等官方公告，以及主要財經新聞。全部用免費、公開的來源，不需要任何 API 金鑰。

另外會統計股癌 Telegram 貼文引用了哪些來源（FT、X 帳號、公司新聞稿……），回答「他的消息從哪裡來」。

## 分頁與資料來源

| 分頁 | 來源 | 抓取方式 |
|---|---|---|
| 兩位財經人 | 股癌 Telegram 頻道（自動濾掉集數通知與業配） | Telegram 公開網頁預覽 `t.me/s/gooaye` |
| | 股癌 Podcast、游庭皓 Podcast | Podcast RSS |
| | 游庭皓《早晨財經速解讀》 | YouTube 頻道 RSS |
| 外資・研調 | 外資報告、國際投行觀點、TrendForce、法說會 | Google 新聞搜尋 RSS（原始報告付費，改收媒體轉述） |
| 官方・機構 | 證交所公告、上市公司重大訊息 | 證交所開放資料 |
| | Fed 新聞稿、NVIDIA 新聞稿 | 官方 RSS |
| 新聞平台 | 鉅亨網（台股、國際股） | 鉅亨網網站用的公開 JSON（非官方 API） |
| | 經濟日報、自由財經、中央社財經、Yahoo 股市 | RSS |

沒有收錄的：FB 貼文（Meta 沒有免費讀取他人粉專的 API，爬蟲違反條款）、彭博／WSJ／FT 全文（付費牆）、X 官方 API（付費）、美國勞工統計局（擋程式連線）。

## 安裝

需要 Python 3.11 以上。

```powershell
python -m venv .venv
.venv\Scripts\python -m pip install -r requirements.txt
```

## 執行

```powershell
.venv\Scripts\python src\main.py
```

跑完會更新 `data/items.json`（累積的資料），並產生 `site/index.html`，直接用瀏覽器打開即可。

其他用法：

```powershell
.venv\Scripts\python src\main.py --only fed_press cnyes_tw_stock   # 只抓指定來源
.venv\Scripts\python src\main.py --offline                          # 不抓資料，只重新產生網頁
.venv\Scripts\python -m pytest                                      # 跑測試
```

- 單一來源失敗不影響其他來源，網頁底部「資料來源狀態」會列出失敗原因；全部來源都失敗才會以代碼 1 結束。
- 被限流（HTTP 429）或對方暫時故障時會自動等幾秒重試，最多兩次。

## 新增或調整來源

只改 `sources.yaml`，不用動程式。檔案開頭有每個欄位的說明。例如加一個 RSS：

```yaml
  - id: my_feed            # 英數字，不可重複
    name: 某某新聞
    category: media        # people / research / official / media
    type: rss
    url: https://example.com/rss.xml
```

想追蹤某個關鍵字，用 `type: google_news` 加 `query`（支援 `OR`、`when:2d` 限定最近兩天）。

## 資料保留

- 每個來源預設保留 14 天、最多 150 則，可用 `keep_days`、`keep` 調整。
- 股癌 Telegram 保留 90 天，讓引用來源統計涵蓋比較長的期間。
- `data/items.json` 一則消息一行，存進 git 當歷史紀錄。股癌貼文只存標題、一兩句摘要和引用來源，不存全文。

## 注意事項

- 網頁只放標題、連結與簡短摘要，內容著作權屬原作者。
- 鉅亨網 JSON 與 Telegram 網頁預覽不是正式 API，網站改版時可能要調整 `src/fetchers.py`。
- 本工具只做資訊整理，不構成投資建議。
