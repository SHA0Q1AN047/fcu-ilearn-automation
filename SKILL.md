---
name: fcu-ilearn-automation
description: Check FCU (逢甲大學) iLearn courses, announcements, assignments, quiz status, deadlines, and study materials using the student's own authenticated browser. Use for recurring iLearn summaries, course-specific progress checks, and reading plans with local change tracking.
---

# 逢甲 iLearn 課務助理

使用者自己的課程清單與正式活動紀錄是查核依據。先用本 Skill 的腳本收集頁面及差異，再對有變動或狀態不明的項目閱讀詳細頁。腳本只進行讀取和本機紀錄。

## 快速開始

需要 Python 3.10+ 與已安裝的 `agent-browser`。在該工具的同一工作階段登入 iLearn；腳本預設使用 `fcu-ilearn` 工作階段，不需要在指令、聊天或設定中提供密碼。

從本 Skill 目錄執行：

| 任務 | 指令 |
| --- | --- |
| 取得使用者自己的課程及所有分頁 | `python3 scripts/ilearn.py courses` |
| 全課程公告、作業、教材的差異 | `python3 scripts/ilearn.py audit` |
| 單門課及活動、教材清單 | `python3 scripts/ilearn.py course COURSE_ID` |
| 正式作業／測驗索引 | `python3 scripts/ilearn.py assign-index COURSE_ID` / `quiz-index COURSE_ID` |
| 討論區全部可見分頁 | `python3 scripts/ilearn.py forum FORUM_ID` |
| 詳細公告、活動或回顧頁 | `python3 scripts/ilearn.py detail URL` |
| 單門課的教材與閱讀進度 | `python3 scripts/ilearn.py reading COURSE_ID` |

`COURSE_ID`、`FORUM_ID` 由當前課程清單與頁面實際網址取得。使用既有工作階段時，在子指令之前加 `--session NAME`，可見瀏覽器使用 `--headed`。完整安裝與登入方式見 [README.md](README.md)。

## 每日或定期查核

1. 執行 `audit`，檢查 `counts`、`errors`、`roster_scope`、`changes`。首次掃描的 `initial_baseline: true` 表示目前可見的初始清單，不能把所有歷史公告稱為今天新增。
2. 新公告、作業、教材及期限變化，先打開實際項目確認發布時間、開放時間、截止時間與對本人是否適用。已截止項目與未開放項目應按正式狀態說明。
3. 分數空白可能代表尚未公開或未作答；活動完成標記亦與正式繳交不同。對不明項目核對作業提交紀錄、測驗作答摘要或正式評分；Google Forms 等站外連結只在正常登入後查核，不推定已交或未交。
4. 依使用者要求回報課程、名稱、期限、狀態及直接連結。只有全部候選項目確認並完成回報後，才執行 `python3 scripts/ilearn.py commit-audit SNAPSHOT`（使用相同 `--session` 和 `--state-dir`）。如有漏查或錯誤，保留原基準以便下次補查。

腳本依「我的課程」目前的篩選條件掃描；希望只查本學期時，在 iLearn 選擇對應篩選條件。查閱既有紀錄時使用相同篩選範圍，變更範圍則另指定資料目錄。

## 教材閱讀與課程協助

- 執行 `reading COURSE_ID` 取得真實教材網址與本機閱讀紀錄，選擇尚未整理的章節；實際閱讀教材，包括必要的圖片、表格、公式。以使用者熟悉的語言整理重點與練習題。
- 確認讀取完成後執行 `record-reading COURSE_ID RESOURCE_ID --section SECTION --pages START END`，避免重複閱讀。頁數是 PDF 實際起訖頁數。
- 遇到課程討論、作業或評量時，依教師要求及使用者的授權提供解題教學、草稿、進度提醒、資料整理。涉及個人實驗或經驗使用已核實的事實；尊重考試、獨立作答及學術規範。發布、填答或繳交等變更必須經正常網站流程及對應的使用者授權。

## 登入與失敗處理

如遇登入頁、頁面結構改變或查核錯誤，先利用同一工作階段正常重試，必要時由使用者在瀏覽器登入。如果 agent-browser 無法查核，可改用使用者授權的內建瀏覽器讀取實際頁面。遇到 CAPTCHA、雙重驗證、網站明確限制或需要本人登入的情況，請使用者接手；不要擷取或保存密碼、Cookie 或登入憑證，也不要反覆重整以增加閱讀次數。

本機快照可能包含個人課程與成績資訊。保存在私人資料目錄，提供他人時只分享經使用者同意的必要結果。
