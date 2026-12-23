# FCU iLearn Automation

逢甲 iLearn 的通用 Codex Skill。自動從登入者的課程清單發現課程，查核新公告、作業、測驗、教材及截止日期，將重複的網頁檢查變成可重用的課務工作流程。

> 非逢甲大學官方產品。適用於 FCU iLearn（Moodle），以實際網站紀錄為準。

## 可以做什麼

- 自動探索個人已選課清單（包含分頁），不必手動輸入整份課表。
- 掃描公告、討論、作業、測驗索引及教材，和前一次確認的快照比較。
- 定位新開放項目、變更的期限或成績、仍需要核實的繳交狀態。
- 各門課獨立記錄教材已閱讀的章節及 PDF 頁數。
- 支援本機定期執行，讓 Codex 根據你的實際課程生成摘要與待辦提醒。

檢查工具只讀取已登入的網站與更新本機資料，不會自動提交考試、作業、討論或問卷。首次執行建立基準，後續只需處理差異；若頁面缺漏，保留原本基準。

## 安裝

需求：Python 3.10+、Git、[agent-browser](https://github.com/vercel-labs/agent-browser)（目前實測版本 0.41.2）。以下是 macOS / Linux 的安裝方式（Windows 請依環境調整 Python 路徑與 Codex Skill 目錄）。

```bash
npm install -g agent-browser
agent-browser install
mkdir -p ~/.codex/skills
git clone https://github.com/SHA0Q1AN047/fcu-ilearn-automation.git ~/.codex/skills/fcu-ilearn-automation
```

如已經有同名 Skill，先檢查既有版本與設定，避免覆蓋個人資料。重新開啟 Codex 對話即可使用 Skill；也可以在沒有 Codex 的情況下直接執行 Python CLI。

## 第一次使用

使用專用瀏覽器工作階段，在瀏覽器中手動登入逢甲 iLearn。每個人使用自己有權存取的帳號。

```bash
agent-browser --session fcu-ilearn --headed open https://ilearn.fcu.edu.tw/my/courses.php
```

登入後在終端機執行：

```bash
cd ~/.codex/skills/fcu-ilearn-automation
python3 scripts/ilearn.py --headed courses
python3 scripts/ilearn.py --headed audit
```

輸出為 JSON，包含目前課程清單、查核頁數、快照路徑、候選變化與錯誤。初次執行以現有資料為初始清單，請核對重要項目的期限及實際紀錄；確認檢查完整後，把輸出的 `snapshot` 路徑傳給：

```bash
python3 scripts/ilearn.py --headed commit-audit "<snapshot 路徑>"
```

之後再次執行 `audit`，即可與上次已確認資料比較。每次流程為 **掃描 → 核對變化 → 回報 → 更新基準**。

### 在 Codex 使用

例如直接輸入：

> 用 $fcu-ilearn-automation 每天晚上8點檢查我 iLearn 上的課程。只回報新公告、作業、期限與實際繳交狀態。若沒有新項目，簡短回報即可。

> 用 $fcu-ilearn-automation 找出我這學期尚未整理的計算機概論教材，實際閱讀下一節，給我重點和兩題附解答的練習題。

> 用 $fcu-ilearn-automation 核對某門課全部作業和測驗的正式提交紀錄，列出截止日、目前狀態，幫我規劃複習。

排程可由 Codex 建立；這個 Skill 本身不包含常駐排程器。

## 指令一覽

從 Skill 目錄執行 `python3 scripts/ilearn.py [全域參數] <指令>`：

| 指令 | 功能 |
| --- | --- |
| `courses` | 掃描個人課程清單與分頁 |
| `audit` | 掃描並比對課程公告、活動、教材與索引 |
| `commit-audit SNAPSHOT` | 完成核對後推進差異比較基準 |
| `course COURSE_ID` | 查詢單一課程的活動與教材 |
| `forum FORUM_ID` | 查詢討論區及可見分頁 |
| `assign-index COURSE_ID` | 查詢正式作業索引 |
| `quiz-index COURSE_ID` | 查詢正式測驗索引 |
| `detail URL` | 讀取 iLearn 活動、討論或測驗回顧頁 |
| `reading COURSE_ID` | 列出教材與該課閱讀紀錄 |
| `record-reading COURSE_ID RESOURCE_ID --section SECTION --pages START END` | 記錄實際已閱讀的教材範圍 |

課程 ID 可從 `courses` 回傳的課程網址取得，其餘活動 ID 可從 `course COURSE_ID` 中取得。

### 工作階段與資料

`--session NAME` 可使用指定的 agent-browser 工作階段；`--headed` 使用可見瀏覽器，`--profile PROFILE` 可選擇已授權的 Chrome profile。登入時與執行指令時使用一致的工作階段和選項。

預設的私人快照與閱讀紀錄位於：

```text
~/.local/state/fcu-ilearn-automation/<session>/
  state.json
  snapshots/
  reading.json
```

可使用 `--state-dir PATH` 另外指定私人資料目錄。不同帳號、不同課程篩選範圍請使用不同資料目錄或工作階段，避免混合紀錄。網站的「我的課程」篩選狀態決定掃描範圍；選擇「進行中」或「全部」後保持一致，搜尋欄請清空。

## 可靠性與隱私

- 活動完成標記不等於正式繳交。請對照實際的作業提交或測驗作答紀錄。
- Google Forms 和其他站外工具可能需要正常登入或本人驗證，不能從連結存在推定提交狀態。
- 工具只使用可見網頁內容，遵守 iLearn 的網站存取限制；不讀取或儲存帳密、Cookie 或登入憑證。
- 本機資料可能包含個人課程、公告、期限、分數。請勿上傳這些快照或分享他人的資料。
- 發現未支援的頁面分頁、登入失效或掃描錯誤時，結果會指出缺漏，避免誤報「沒有新作業」。

已提供離線單元測試，涵蓋分頁、首次建立基準、差異更新、失敗快照及閱讀紀錄。執行：

```bash
python3 -m unittest discover -s tests -v
```

## Contributing

歡迎提交 Issue 或 Pull Request，請使用虛構或去識別化的範例，切勿附上自己的課程紀錄、成績、Cookies、密碼或個人資料。

Released under the [MIT License](LICENSE).
