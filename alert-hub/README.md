# alert-hub：GLPI 告警彙整通知系統

獨立於 GLPI 主系統之外的服務。第一階段功能：偵測 GLPI-Agent 回報造成的
組態異動（硬體/軟體/OS 等欄位變更），依設定的間隔彙整成 digest 信件寄出；
同時預留 Trend EDR（Vision One/Deep Security/Apex One）與目錄監控
（directory monitor）的介面骨架，之後接上即可共用同一套彙整/派送邏輯。

本服務**不會修改 GLPI 核心程式或資料庫結構**，只用唯讀帳號 SELECT
`glpi_logs`/`glpi_computers`，自己的狀態（讀取水位、待寄告警佇列）存在
獨立的 SQLite 檔案中。

> **緊急告警不限於目錄監控**：`severity=urgent` 的判斷只跟告警內容有關，
> 跟它來自哪個 adapter 無關。P0 目錄異動（directory monitor）會標記
> `urgent`；之後接上 Trend EDR/防毒軟體後，其偵測到的事件（尤其 critical
> 等級的威脅）同樣應標記為 `urgent`（見 `adapters/edr_stub.py` 的 TODO 說明），
> 兩者都會走同一條「立即寄送、不受 digest 間隔限制」的路徑。

## 架構一覽

```
GLPI-Agent（Ubuntu/Windows）
    └─ 回報 inventory 給 GLPI server
         └─ GLPI 寫入 glpi_logs（欄位異動歷程，GLPI 內建）
              └─ alert-hub 的 inventory_diff adapter（唯讀 SELECT）
                                                              \
Trend EDR（TODO，見 adapters/edr_stub.py）  ─────────────────── 統一的 Alert 格式
                                                              /      │
目錄監控（TODO，見 adapters/directory_monitor_stub.py）──────      │
                                                                     ▼
                                                        SQLite 告警佇列（store.py）
                                                           ├─ urgent → 立即寄送
                                                           └─ normal → digest 批次寄送
```

為什麼用「直接讀 `glpi_logs`」而不是 GLPI REST API：`glpi_logs` 本身就是
GLPI 處理 inventory 時自動寫入的欄位級異動歷程（old_value/new_value），
直接增量查詢（`WHERE id > 水位`）比用 REST API 重新抓快照、自己寫 diff
邏輯更簡單、更便宜。**這個選擇只影響 `inventory_diff` 這一個 adapter 內部
怎麼拿資料**，EDR/目錄監控是完全獨立的 adapter，各自走自己的資料來源
（webhook/API/檔案系統事件…），彼此透過同一個 `Adapter.collect() -> list[Alert]`
介面接進來，互不影響。

## 安裝

```bash
cd alert-hub
python3 -m venv venv && source venv/bin/activate
pip install -r requirements.txt
cp config.example.yaml config.yaml   # 依下方「設定檔欄位說明」修改
chmod 600 config.yaml
mkdir -p /var/lib/alert-hub
python3 run.py init-db --config config.yaml
```

## 設定 GLPI 資料庫唯讀帳號

請勿沿用 GLPI 應用程式本身的 DB 帳號；建立一個只有 SELECT 權限的專用帳號：

```sql
CREATE USER 'alert_hub_ro'@'localhost' IDENTIFIED BY '請換成高強度密碼';
GRANT SELECT ON glpi.* TO 'alert_hub_ro'@'localhost';
FLUSH PRIVILEGES;
```

若 alert-hub 跑在不同主機，把 `'localhost'` 換成該主機的來源 IP/網段，並
確認 MariaDB 有開放該來源連線（`bind-address`、防火牆）。

## 設定檔欄位說明（`config.yaml`）

| 欄位 | 說明 |
|---|---|
| `glpi_db.*` | GLPI 資料庫連線資訊，`user`/`password` 請用上面建立的唯讀帳號 |
| `glpi_db.watched_itemtypes` | 要偵測哪些 GLPI itemtype 的異動，預設 `[Computer]` |
| `glpi_db.excluded_itemtype_links` | 要排除哪些 `glpi_logs.itemtype_link`，不產生告警，預設 `[Item_Process, Item_Environment, DeviceNetworkCard, DeviceSoundCard]`：分別是 GLPI-Agent 每次 inventory 回報的行程快照、環境變數快照（幾乎每次都變動/整批新增移除），以及網卡、音效卡變更（實測會在短時間內多次新增/移除交替，雜訊過多，選擇靜態排除整個 itemtype_link，連同真正的硬體異動一併濾掉）；若發現其他雜訊來源可自行加入 |
| `glpi_db.exclude_timestamp_only_changes` | 是否排除 old_value/new_value 皆為完整時間戳記格式（`YYYY-MM-DD HH:MM:SS`）的列，預設 `true`。這類通常是「最後連線時間」等每次 inventory 幾乎都必然變動的欄位，對異動通知沒有價值 |
| `glpi_db.excluded_id_search_options` | 要排除哪些 `glpi_logs.id_search_option`，預設 `[]`。適用於 `itemtype_link` 為空（顯示為「欄位」）的直接欄位變更，例如「最後登入使用者」。GLPI 的 `id_search_option` 編號依版本/外掛環境可能不同，無法寫死預設值；可從告警的 `detail.glpi_log_id` 查 `SELECT id_search_option, itemtype_link FROM glpi_logs WHERE id = <id>;`（唯讀帳號即可）找出編號後加入此清單 |
| `state_db_path` | alert-hub 自己的 SQLite 狀態檔路徑 |
| `digest.interval_hours` | 一般告警多久彙整寄一次（小時），例如 `24`=一天一封、`12`=一天兩封，可自行調整 |
| `recipients.default` | 沒有特別規則時的預設收件人 |
| `recipients.by_source_type` | 依告警來源（`inventory_diff`/`edr`/`directory_monitor`）指定收件人，優先於 `default` |
| `recipients.by_severity` | 依嚴重度（`normal`/`urgent`）指定收件人，優先於 `by_source_type`；例如把所有 `urgent` 都另外通知資安信箱 |
| `smtp.*` | SMTP 伺服器設定 |
| `adapters.inventory_diff.enabled` | 是否啟用組態異動偵測（本階段預設 `true`） |
| `adapters.edr.enabled` | 是否啟用 EDR adapter（目前是骨架，啟用也不會產生告警） |
| `adapters.directory_monitor.enabled` | 是否啟用目錄監控 adapter（目前是骨架） |
| `adapters.directory_monitor.p0_paths` | P0（最高優先）目錄清單，命中時告警會是 `urgent` 並立即寄送 |

收件人解析順序：`by_severity` > `by_source_type` > `default`（見
`config.py` 的 `RecipientsConfig.resolve()`）。

> **補充（agent 端的互補做法）**：`glpi_db.excluded_itemtype_links` 是在
> alert-hub 這端過濾，GLPI 資料庫裡仍會保留這些雜訊紀錄。若想從源頭就不
> 要讓 glpi-agent 收集 process 清單，可以在 glpi-agent 設定檔加上
> `no-category = process`（需另外在 agent 端設定，不在本專案範圍內）。
> 同理 `Item_Environment`（環境變數快照）可以用 `no-category = environment`。

> **已知現況（靜態排除）**：`DeviceNetworkCard` 類的欄位變更實測會在同一次
> digest 裡短時間內出現多次新增/移除交替（例如 VPN 虛擬網卡、睡眠喚醒造成
> 網卡短暫消失又出現），雜訊過多，因此預設直接把整個 `DeviceNetworkCard`
> 加進 `excluded_itemtype_links` 靜態排除。這是刻意選擇的取捨：會連同真正
> 的網卡硬體異動（例如實際更換網卡）一併濾掉，而不是只處理短時間內的
> 重複新增/移除；若環境內網卡變更本身就是想收到通知的異動，可自行把
> `DeviceNetworkCard` 從 `excluded_itemtype_links` 移除。

> **已知現況（靜態排除）**：`DeviceSoundCard` 也有類似情況——實測發現同一個
> 實體音效裝置，在不同次 inventory 可能因系統語系（英文/中文）翻譯不同，
> 被記錄成不同的裝置名稱（例如 `High Definition Audio Device (2)` 與
> `High Definition Audio 裝置 (1)`），造成新增/移除交替的雜訊。目前這類
> 語系改名造成的 flapping 先不另外寫去重邏輯處理——目前的觀察資料是短時間
> 內一次檢查了橫跨多天的累積資料，之後若每天固定收集 daily 資料仍持續出現
> 這個問題，再評估是否需要額外的去重機制。現階段比照 `DeviceNetworkCard`
> 的做法，直接把整個 `DeviceSoundCard` 加進 `excluded_itemtype_links` 靜態
> 排除，同樣會連同真正的音效卡硬體異動一併濾掉，是刻意選擇的取捨；若環境
> 內音效卡變更本身就是想收到通知的異動，可自行把 `DeviceSoundCard` 從
> `excluded_itemtype_links` 移除。

## Digest/urgent 寄送前的重複告警去重

同一次軟體版本升級（例如瀏覽器、系統套件更新）有時會在 `glpi_logs` 產生
2~3 筆內容完全相同的紀錄，進而讓 `alerts` 表累積出重複告警。alert-hub 在
`dispatch_digest()`/`dispatch_urgent()` 實際寄送前，會對該次要寄出的完整
待寄清單，依 `(host, summary)` 去重（同一 host、完全相同的 summary 文字只
保留一筆），讓信件內容不會出現一模一樣的重複列。

這個去重：

- 發生在「準備寄送的完整清單」上，不是在單次 `collect()` 的範圍內，所以
  即使重複的兩筆來自不同次 `collect()` 呼叫（跨批次）也抓得到。
- 沒有對應的設定開關，是通用邏輯，一律套用。
- 只影響信件內容與顯示筆數；被判定為重複、沒有出現在信件裡的告警，仍然
  會跟著同一批次一起標記為已寄送，不會留在待處理清單裡、也不會在下一輪
  又重新出現。
- `dispatch_digest()`/`dispatch_urgent()` 回傳（以及 CLI 日誌記錄）的寄出
  筆數，會對應去重後、實際出現在信件內容裡的筆數，而不是去重前的原始筆數，
  避免日誌數字跟信件內容筆數對不上。

## Software 版本異動分類（`change_type`）

GLPI 對「軟體版本升級」的紀錄方式，是把新舊版本字串塞進同一個
`new_value` 欄位（`old_value` 是空字串），格式類似
`libc6 - 2.39-0ubuntu8.9 -> 2.39-0ubuntu8.12`，若不處理，照原本「全新
安裝」的邏輯顯示，會讓單純的版本升級看起來像是全新安裝軟體。

`itemtype_link == 'Software'` 的列現在會被解析、分類到 `detail.change_type`：

| `change_type` | 說明 |
|---|---|
| `install` | `old_value` 為空、`new_value` 不是版本升級格式，視為全新安裝 |
| `uninstall` | `new_value` 為空，視為移除 |
| `upgrade` | `old_value` 為空、`new_value` 符合 `<套件名稱> - <舊版> -> <新版>` 格式，`summary` 會改用解析出來的套件名稱與新舊版本（例如「CMDB-106 的 rsyslog 由 '8.2312.0-3ubuntu9.4' 變更為 '8.2312.0-3ubuntu9.5'」），而不是原本整串塞進 summary |
| `other`/`null` | 非 Software 的列，或不符合上述任何格式，行為維持原狀 |

`detail` 另外新增 `raw_old_value`/`raw_new_value`，保留 GLPI 原始未解析
的字串，供之後正規化邏輯誤判時回頭查原始資料除錯；既有的 `old_value`/
`new_value` 欄位在 `upgrade` 情況下會是解析後的值（維持欄位名稱不變，
向下相容既有的 `detail` 結構）。這只是解析既有欄位、新增分類，不是新的
過濾條件，不會增減告警筆數。

## 如何查詢要排除的 `id_search_option`

當收到的告警裡出現 `itemtype_link` 為空（顯示為「欄位」）的雜訊時，可以
依下面步驟查出對應的 `id_search_option`，再加進 `glpi_db.excluded_id_search_options`。

1. 用唯讀帳號連進 MariaDB（連線方式比照上面「設定 GLPI 資料庫唯讀帳號」
   一節建立的帳號）：

   ```bash
   mysql -h 127.0.0.1 -u alert_hub_ro -p glpi
   ```

2. 先瀏覽最近的 `Computer` 異動紀錄，找出哪些列是雜訊：

   ```sql
   SELECT id, itemtype, items_id, itemtype_link, id_search_option, old_value, new_value, date_mod
   FROM glpi_logs
   WHERE itemtype = 'Computer'
   ORDER BY id DESC
   LIMIT 100;
   ```

   從結果裡找出 `itemtype_link` 為空（顯示為「欄位」）、但 old_value/new_value
   內容明顯是雜訊（例如使用者名稱、其他不想要的欄位）的那幾列，記下該列的
   `id_search_option` 數字。

3. 若已經知道某筆告警對應的 `glpi_log_id`（alert-hub 告警的
   `detail.glpi_log_id`），也可以用單筆查詢直接確認（`12345` 只是範例，
   請換成實際查到的數字，不要照抄執行）：

   ```sql
   SELECT id_search_option, itemtype_link FROM glpi_logs WHERE id = 12345;
   ```

4. **先確認不是時間戳記類欄位**：若該欄位的 old_value/new_value 都是完整
   時間戳記格式（`YYYY-MM-DD HH:MM:SS`，例如最後連線時間），這類已經會被
   `exclude_timestamp_only_changes: true` 自動排除，**不需要**另外把它的
   `id_search_option` 加進 `excluded_id_search_options`。只有「非時間戳記
   格式」但仍視為雜訊的欄位，才需要手動加入。

5. **完整範例**：假設查到 `id_search_option = 7` 對應的是「最後登入使用者」
   欄位（`old_value='march'` 變更為 `new_value='march/admin'`），確認這不是
   時間戳記格式、且判斷對組態異動通知沒有價值後，在 `config.yaml` 加入：

   ```yaml
   glpi_db:
     exclude_timestamp_only_changes: true
     excluded_id_search_options: [7]
   ```

## 部署排程（cron 或 systemd timer）

本程式刻意不做成常駐 daemon：每次被觸發只做「收集 → 判斷要不要寄 →
寄」就結束，所有狀態都在 SQLite 裡，交給系統層的排程器（cron/systemd）
定期觸發即可，不用自己維護排程迴圈與程序存活問題。

沿用本 repo 其他安裝腳本的慣例，提供 `/etc/cron.d` 範例（`deploy/alert-hub.cron`）；
若你偏好 systemd timer，`deploy/alert-hub.service` + `deploy/alert-hub.timer`
是等效的替代方案，README 內有取捨說明。建議排程頻率 10~15 分鐘一次——
這個頻率只影響「多快發現新的 urgent 告警 / 多快去檢查 digest 時間到了沒」，
不等於 digest 的實際寄送頻率（那由 `digest.interval_hours` 決定）。

## 手動測試

```bash
# 1. 測試 SMTP 設定是否正確
python3 run.py test-mail --config config.yaml --to you@example.com

# 2. 跑一次完整流程（收集 inventory_diff -> urgent 立即寄 -> digest 視間隔寄）
python3 run.py run --config config.yaml -v

# 3. 查看目前還有多少告警等待寄出
python3 run.py show-pending --config config.yaml
```

**測試 digest 批次**：第一次執行 `run` 後，若同一個收件群組在
`digest.interval_hours` 內又執行一次 `run`，不會重複寄信（可用
`show-pending` 確認待寄數量沒有被清空）；把 `digest.interval_hours`
臨時改小（例如 `0.01` 等於 36 秒）可以快速驗證到期後確實會寄出。

**測試 urgent 即時寄送**：目前只有 `directory_monitor`/`edr` 會產生
urgent 告警，但兩者都是骨架、不會自動觸發。要驗證即時寄送邏輯，可以
用 Python 直接塞一筆 urgent 測試告警再跑 `run`：

```bash
python3 - <<'PY'
from alert_hub.config import load_config
from alert_hub.models import Alert, SOURCE_DIRECTORY_MONITOR, SEVERITY_URGENT
from alert_hub.store import AlertStore

config = load_config("config.yaml")
with AlertStore(config.state_db_path) as store:
    store.add_alert(Alert(
        source_type=SOURCE_DIRECTORY_MONITOR,
        host="test-host",
        severity=SEVERITY_URGENT,
        summary="手動測試：P0 目錄異動",
        detail={"path": "/etc/passwd"},
    ))
PY
python3 run.py run --config config.yaml -v   # 應該立即寄出一封「緊急」信
```

## 未來如何接入 Trend EDR / 目錄監控

兩者都已有介面骨架，只要新增一個實作 `Adapter.collect()` 的類別即可，
完全不需要更動 `store.py`/`dispatcher.py`/其他 adapter：

1. **EDR**：編輯 `alert_hub/adapters/edr_stub.py` 內的 `EdrAdapter.collect()`，
   依選用的 Trend 產品串接其 API/webhook/Syslog，把每筆告警轉成 `Alert`
   （通常 `severity` 應為 `urgent`），並用
   `store.get_source_watermark()`/`set_source_watermark()` 記錄處理進度。
   檔案開頭已有詳細 TODO 清單與範例程式碼片段。
2. **目錄監控**：編輯 `alert_hub/adapters/directory_monitor_stub.py` 內的
   `DirectoryMonitorAdapter.collect()`，接上實際的檔案系統監控機制
   （inotify/Windows API/既有 FIM 工具），對每筆事件呼叫已實作好、已有
   單元測試覆蓋的 `is_p0_path()` 判斷是否命中 `p0_paths` 清單來決定
   `severity`。
3. 在 `config.yaml` 把對應 adapter 的 `enabled` 改成 `true`、依需要調整
   `recipients.by_source_type`，即可與既有的 digest/urgent 邏輯共用。

## 執行測試

```bash
cd alert-hub
pip install -r requirements.txt
python3 -m unittest discover -s tests -v
```
