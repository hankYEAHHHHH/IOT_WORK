# PIR 移入／移出更新（socket v4）

網站保留原本卡片樣式，將 PIR 卡片改成「移入／移出」、兩種次數，以及最近五筆事件與時間。音樂仍只在移入時觸發。事件保存在 ESP32 RAM，重新開機即清空。

## 判定方式

| PIR 訊號 | 網站與紀錄 |
|---|---|
| 開機、尚未確認訊號 | 等待穩定訊號；不計次 |
| 開機後持續低電位 | 等待移入；不產生假的移出 |
| 高電位穩定至少 200 ms | 記錄一次「移入」，觸發原提示音 |
| 持續高電位或短暫低電位 | 維持移入，不重複計次 |
| 移入後，低電位穩定至少 1500 ms | 記錄一次「移出」，允許下一次移入 |
| 感測器錯誤或網站連線失敗 | 顯示異常或狀態未知，不當作移出 |

以上為提供的 config.py 設定；每 100 ms 取樣一次，網站約每次請求完成後等 1 秒更新。不是精確時間保證，事件時間以 ESP32 確認穩定訊號時為準。PIR 模組自身的高電位維持時間也會影響何時出現移出。

單一 PIR 的數位輸出反映活動訊號，本功能將其開始／結束命名為「移入／移出」，無法識別真實進出方向、人數，或保證區域內是否仍有人。感測原理可參考 [Panasonic PIR FAQ](https://industry.panasonic.eu/products/components/sensors/passive-infrared-motion-sensors-papirs/passive-infrared-motion-sensors-faq)。

## 已經安裝 socket v3 的板子

使用 `IoT_Course_socket_ESP32_v4_motion_patch.zip`，解壓縮後，在 Thonny 按停止，只將以下三個檔案依原路徑上傳至 ESP32，覆蓋舊版：

```text
/index.html
/runtime/tasks.mpy
/runtime/hardware/motion.mpy
```

完成後重新啟動 ESP32，再重新整理網站；必要時使用 Ctrl+F5 或重新開啟瀏覽器分頁。更新包不含 config.py，因此不會覆蓋已修改的光照條件、腳位或網路。附帶說明與 manifest 留在電腦即可。

本包以 MicroPython v1.29.0 編譯，對應使用者目前的韌體。沿用 v3 的啟動與 HTTP 模組，所以 Boot／Main 日誌仍顯示 socket-v3，這是預期的。

## 首次安裝或尚未完成 v3 更新

使用完整 `IoT_Course_socket_ESP32_v4_mpy129.zip`，參閱同包的 UPLOAD_README.md。完整包包含最初提供的私人 config.py；已有裝置設定時，保留裝置上的 config.py，不要直接覆蓋。完整包同時包含前一輪的 Wi-Fi 優先啟動、HTTP ECONNABORTED 重試與記憶體壓力調整。

## API 與相容性

`GET /api/motion/status` 新增 presence（unknown／inside／outside）、last_event（enter／exit）、last_event_at、entry_count、exit_count、recent_events（最多五筆 kind／at）。開機尚無事件時 last_event 與 last_event_at 為 null。

既有 count、last_detected_at、recent_detections 保留移入紀錄；舊 detected 保留五秒提示語意，網站改用 presence 判定移入／移出，不會因五秒提示延遲顯示移出。一般 `/api/data` 仍提供 motion 快照，但網站僅由獨立 motion 通道更新此卡片，避免舊回應覆蓋新事件。請求逾時三秒會顯示未知並可繼續重試。

## 驗證與回復

70 項 Python 桌面測試與兩組 Node 前端測試通過，涵蓋交替事件、雜訊、開機低電位、時間計數器回繞、感測器錯誤、最近五筆上限、斷線、逾時、慢回應，以及原有功能回歸。另使用 v1.29.0 交叉編譯器檢查；尚未連接 ESP32 進行實機測試。

欲撤回，從保留的 v3 完整 ZIP 取回上述三個舊檔並上傳、重啟；不需要變更 config.py。原始碼修改前公開快照在 mdy_06，不上傳該備份目錄。
