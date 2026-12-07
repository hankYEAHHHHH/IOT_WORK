# ESP32 socket v6：HTTP poll EIO 恢復

本次修正使用者回報的 _ready_to_accept()／poller.poll(0) Errno 5 EIO。已知 HTTP readiness 與監聽錯誤會退避並重建 HTTP listener，保留已受理的 client 與其他應用任務，避免此 EIO 直接退出 HTTP、連帶清理 MQTT。

**已安裝 v5 時，使用 `IoT_Course_socket_ESP32_v6_http_patch.zip`，只覆蓋 /runtime/lib/socket_http.mpy，保留 config.py 並重新啟動。** 詳細原因、限制及診斷請看 [HTTP_EIO_UPDATE.md](HTTP_EIO_UPDATE.md)。完整包則包含全部 v5 功能與本次修正。

此次 gc_free 37536、ESP-IDF free 23912／largest 22528，無法直接判為先前同一種 OOM。MicroPython 的 ESP32 socket poll 會把底層 select() 失敗轉成 EIO，具體觸發原因仍待實機確認。

## 沿用的 v5 綠燈按鈕

網站新增「綠燈閃三次」按鈕：綠燈亮 300 ms、滅 300 ms，重複三次，完成後恢復原本顏色或關燈狀態。沿用原網站樣式與唯一 LED 控制器，閃爍時避免重複操作，紅燈警示不與綠燈同時執行，綠燈不計入閃紅紀錄。

綠燈操作說明保留於 [GREEN_BLINK_UPDATE.md](GREEN_BLINK_UPDATE.md)。本次完整 v6 包含綠燈與 PIR 功能；只需修正 HTTP 的現有 v5 裝置請用上述 v6 局部更新包。

## 沿用的 v4 PIR 功能

本次將原本網站的 PIR 卡片改為「移入／移出」，保留其他版面與功能；新增兩種次數與最近五筆事件，移入時播放原提示音。訊號穩定高電位 200 ms 記為移入，移入後穩定低電位 1500 ms 記為移出，連續相同訊號不重複計次。開機低電位不計為移出。

PIR 原理與前一版的更新說明保留於 [MOTION_UPDATE.md](MOTION_UPDATE.md)；本次 v5 更新請使用上述綠燈更新包。

本功能將 PIR 活動訊號開始／結束命名為移入／移出，無法辨識真正方向、人數或保證是否仍有人。網站約每次請求完成後等一秒更新，時間也受 PIR 模組本身延遲影響。啟動日誌沿用 socket-v3。

## 沿用的 v3 HTTP 修正背景

本版針對使用者回報的 MicroPython v1.29.0 日誌：`listener.accept()` 發出 `[Errno 113] ECONNABORTED`，前版讓例外離開 HTTP 任務，導致整個應用清理並斷開 MQTT。日誌另顯示最後一個 ESP-IDF 資料區只剩 free 796、largest 336 bytes，需同步降低網路與暫時配置壓力。單靠 ECONNABORTED 不能確定是連線取消還是資源壓力造成，原生記憶體改善仍待使用者板子實測。

## 本次修正

- listener 改用 `select.poll()` 確認有事件後才呼叫 `accept()`，減少沒有連線時反覆產生 EAGAIN 例外的配置。
- 以裝置原生 errno 常數分類，處理 ESP32 的 ECONNABORTED／ECONNRESET、暫時網路故障與 ENOMEM／ENOBUFS 等資源不足；已知暫時錯誤使用退避等待，不會直接離開 HTTP 監聽任務。未知錯誤仍保留診斷。
- 資源不足時先 GC，重試等待由 250 ms 增加，上限 2 秒；錯誤與記憶體診斷最多約每 5 秒輸出一次，避免持續錯誤形成忙迴圈或洗版。
- 同時處理上限從四個連線改為兩個，傳送區塊由 1024 改為 512 bytes；建立已接收 socket／任務失敗時，回收該連線。
- Wi-Fi 優先初始化保留，另設 `gc.threshold(8192)`，讓暫時配置累積 8 KiB 時提早回收。這是降低 heap 成長與碎片壓力的啟發式調整，不保證增加 ESP-IDF 已用盡的空間。
- 原有硬體功能、全部 API、字型與私人 `config.py` 保留；v4 變更 PIR 卡片，v5 新增綠燈按鈕與互斥閃燈控制。

## 完整更新步驟

1. 使用 **`IoT_Course_socket_ESP32_v6_mpy129.zip`**，解壓縮到電腦上的新資料夾。
2. 在 Thonny 按停止，將內容上傳至 ESP32 根目錄，保留目錄結構。包含 `boot.py`、`main.py`、`startup.py`、整個 `runtime/`、`index.html`、`lib/fonts/` 與 `assets/`。首次安裝才上傳包內原始 `config.py`；已有裝置設定時保留現有 config，避免覆蓋光照條件等自行調整。
3. 確認新的 `runtime/lib/socket_http.mpy`、`runtime/web_server.mpy` 與根目錄 `startup.py` 都已更新；這次是完整更新，不只替換入口。
4. 全部上傳後，拔除 USB 及其他供電，約 5 秒後接回，以全新原生網路狀態測試。
5. 開機仍可看到 `[Boot] socket-v3: reserving WiFi before application imports` 與 `[Main] socket-v3: starting application`，因入口未變更；HTTP 新模組會顯示 `[HTTP] socket-v6 listening on 0.0.0.0:80`。
6. 使用相同區域網路的手機或電腦，開啟序列埠顯示的 `http://ESP32_IP`。

如果只看到 Boot 與 MicroPython 的 `>>>`，該段輸出尚未顯示主應用啟動。可在 REPL 執行以下命令：

```python
import main
main.start()
```

遇到已知的暫時 accept 錯誤，新版會輸出 `[HTTP] accept retry:`，然後繼續監聽；診斷會出現 `[Memory] http-accept-retry ...`。若網站仍無法使用，請保留從 Boot 開始的完整記錄，包含重試訊息、所有 Memory 行，以及 Main 是否啟動。

`gc_free` 與 ESP-IDF 的 `(free, largest)` 是不同觀察值。使用者日誌中的 `gc_free=43424`，不能直接用作原生 socket 配置可用空間的數字。新的策略仍須實測網路穩定性與原生記憶體餘量。

ZIP 內已放入使用者提供的原始 `config.py`，包含 Wi-Fi 設定，請作私人裝置套件保管。說明與 manifest 可一起上傳，程式不依賴它們。

## v6 檔案位置

```text
ESP32 根目錄 /
├─ boot.py
├─ main.py
├─ startup.py
├─ config.py
├─ index.html
├─ runtime/
│  ├─ app.mpy
│  ├─ tasks.mpy
│  ├─ web_server.mpy
│  ├─ communication/    ← __init__、wifi、mqtt_client 的 .mpy
│  ├─ hardware/         ← 全部硬體模組的 .mpy
│  ├─ services/         ← 全部服務模組的 .mpy
│  └─ lib/              ← socket_http、mqtt_as、RFID、OLED 與字型工具的 .mpy
├─ lib/fonts/fusion_bdf.12
└─ assets/uplot/1.6.32/  ← 原 uPlot JS、CSS 與 LICENSE
```

新版沿用 `/runtime/lib`、`/runtime` 的優先搜尋順序，舊根目錄中的程式不需先刪除，也不要複製進 runtime。根目錄 `lib/fonts/` 仍提供 OLED 字型。

`mdy_08/` 保存本回合修改前的公開來源，不含私人 config，也不部署到 ESP32。原 v1 至 v5 ZIP 保留；本次使用名稱有 v6 的套件。

## 已套用的設定

| 硬體 | GPIO |
|---|---|
| RGB LED | R 25、G 14、B 13 |
| 實體按鈕 | 按鈕 1：32；按鈕 2：33；使用內部上拉、按下為低電位 |
| DHT11 | 27 |
| 光感測器 ADC | 34 |
| PIR | 26 |
| 無源喇叭 | 16 |
| OLED I2C | SCL 22、SDA 21；128 × 64 |
| RFID SPI | SCK 18、MOSI 23、MISO 19、RST 17、CS 5 |

- 裝置名稱：Hank 的 IoT 裝置。
- MQTT：`broker.emqx.io:1883`；client ID 使用 `esp32_hank_final`。
- 發布溫濕度：`hank_esp32_2026/dht11`。
- 接收 LED 指令：`hank_esp32_2026/cmd`；例如 `led:4` 或 `led=4` 會選擇紅色。
- LED 色碼：0 關、1 藍、2 綠、3 青、4 紅、5 紫、6 黃、7 白。
- 光照 ADC **嚴格低於 100**，AUTO 模式觸發一組 5 次閃紅警示；每次亮 300 ms、滅 300 ms；回升至 **150 或以上**才允許再次觸發。警示結束後恢復原本 LED 狀態。
- 時區：UTC+8。無法取得有效 NTP 回應時保留 RTC，不會重複加八小時。

## 原有功能與介面

溫濕度、光照及折線圖、LED 色彩切換與自動警示、實體按鈕、OLED 中文顯示、RFID 最近五次紀錄、PIR 移動偵測、喇叭提示旋律及 MQTT 發布／接收指令均保留。

沿用原網站的 CSS 與其他功能介面，頁尾顯示「由 socket 提供支持」。v5 新增第三個操作按鈕與綠燈忙碌／完成狀態；命令 POST 與結果查詢逾時三秒，不因失去回應自動重送。v4 的 PIR 卡片與獨立狀態更新保留；PIR 通道每次完成後等一秒，逾時三秒，未知狀態不計為移出。隨附的 uPlot JavaScript/CSS 與原始 ZIP 位元組相同。一般感測約一秒、LED 通道完成後等 200 ms 輪詢；不是 WebSocket。

感測資料由背景任務讀取，API 回傳 RAM 快照；LED 命令仍統一經由 CommandService 和唯一 LedController 執行。202 表示已受理，不代表硬體已執行。低光警示期間，LED 控制會回覆 busy，原網頁會顯示警示並暫停相關按鈕。

RFID、移動及閃紅紀錄保存在 RAM，重啟即清空。光照圖保留瀏覽器本次開啟期間最近 80 筆讀值，重新載入頁面會重建。

## HTTP API

| 方法 | 路徑 | 用途 |
|---|---|---|
| GET | `/`、`/index.html` | 原網站 |
| GET | `/assets/uplot/1.6.32/uPlot.iife.min.js`、`/assets/uplot/1.6.32/uPlot.min.css` | 本機圖表資源 |
| GET | `/api/data` | 感測、RFID、移動與 LED 快照 |
| GET | `/api/motion/status` | 移動與喇叭快速狀態 |
| GET | `/api/led/status` | LED 快速狀態 |
| POST | `/api/led/toggle` | 循環切換 LED |
| POST | `/api/led/commands` | JSON，例如 `{"kind":"set_color","value":4}`，或 `{"kind":"blink_green"}` 閃綠燈三次 |
| POST | `/api/led/mode` | JSON，例如 `{"mode":"MANUAL"}` 或 `{"mode":"AUTO"}` |
| GET | `/api/led/commands/123` | 查詢指定命令受理／執行結果 |
| POST | `/api/publish` | 請求發布溫濕度至 MQTT |
| GET | `/api/publish/status` | 最近一次 MQTT 發布狀態 |
| GET | `/api/status` | HTTP 健康狀態 |

socket 服務一次最多處理兩個連線；網頁和資源以 512-byte 區塊傳送。它會處理 TCP 分段、部分寫入、中文的位元組長度、逾時與瀏覽器斷線。每個連線處理一個請求後關閉，API 回應使用 `no-store`，只有明確註冊的靜態資源可以被下載。

## 驗證與實機檢查

**v6 已通過 90 項 Python 桌面測試及兩組前端測試。23 個應用模組由 MicroPython v1.29.0 編譯器產生可攜式 bytecode，4 個根目錄 Python 檔另做同版語法檢查。** 詳細結果見原始碼資料夾的 `VERIFICATION_REPORT.json`。v6 新增 poll EIO、listener 重建、既有 client 保留、重綁失敗與清理、有界退避、停止及 event mask 等驗證，全部 v5／PIR／LED／網站回歸保留。網站、設定與其他 runtime 模組與 v5 相同。

桌面檢查涵蓋：原有硬體控制模擬、實際本機 TCP HTTP 請求、全部 API、網頁與圖表檔案完整性、並行瀏覽器請求、部分封包、部分傳送、逾時、斷線，以及原網站前端互動。MicroPython 交叉編譯僅驗證語法；建議使用配合使用者 MicroPython v1.29.0 的 `.mpy` 上傳包；bytecode 格式為 v6.3，未使用機器碼或特定 CPU 原生指令。

尚未連接使用者的 ESP32，故 Wi-Fi 實際登入、外部 MQTT Broker、OLED 畫面、RFID 卡片、PIR、實際聲音及長時間記憶體使用量仍需實機確認。開機後可依序檢查網頁、兩個實體按鈕、光感警示、刷卡、移動與提示音。

來源資料夾可執行：

```text
python -B -m unittest discover -s tests -v
node tests/test_led_polling.cjs
node tests/test_rfid_ui.cjs
python -B package_socket.py
# 產生 v1.29.0 預編譯套件時另傳入 --compiler mpy-cross.exe的完整路徑
```

Windows 桌面 `asyncio` 與 HTTP 測試需要允許本機 loopback socket。

實作參考：[MicroPython socket](https://docs.micropython.org/en/v1.29.0/library/socket.html)、[MicroPython asyncio](https://docs.micropython.org/en/v1.29.0/library/asyncio.html)。

記憶體與預編譯參考：[ESP32 原生記憶體診斷](https://docs.micropython.org/en/v1.29.0/library/esp32.html#esp32.idf_heap_info)、[MicroPython .mpy 格式與相容性](https://docs.micropython.org/en/v1.29.0/reference/mpyfiles.html)。
