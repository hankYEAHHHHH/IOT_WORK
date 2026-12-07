# radar_server.py — 把 LD2410B 人體存在雷達整合進 IoT socket v6
#
# 做法：不改 runtime/ 內已編譯的 .mpy。main.py 在啟動 app 前呼叫 install()，
#       把 web_server.web_server_task 包一層：v6 網站啟動時，同一個 asyncio
#       事件迴圈裡順便啟動雷達任務和雷達網頁（port 8080）。
#       v6 首頁（port 80）的「人體存在雷達」卡片會讀 8080 的資料並連到設定頁。
#
# 設定：可在 config.py 加以下名稱覆蓋預設值（不加就用預設）：
#   RADAR_ENABLED = True
#   RADAR_PORT = 8080
#   RADAR_UART_ID = 1
#   RADAR_RX_PIN = 35          # 雷達 TX 接這裡
#   RADAR_TX_PIN = 4           # 雷達 RX 接這裡
#   RADAR_BAUD = 256000
#   RADAR_DEFAULT_LINK = "uart"   # 第一次開機的來源："uart" 或 "ble"
#   RADAR_BLE_NAME = "HLK-LD2410"
#   RADAR_BLE_MAC = ""
#   RADAR_BLE_PASSWORD = "HiLink"
# 雷達 OUT 腳不接：GPIO26 已是 PIR。OUT 狀態改由雷達數據提供。
import json
import gc
from ld2410 import LD2410, asyncio, sleep_ms, ticks_ms, ticks_diff


def _cfg(name, default):
    try:
        import config
        return getattr(config, name, default)
    except ImportError:
        return default


ENABLED = _cfg("RADAR_ENABLED", True)
PORT = _cfg("RADAR_PORT", 8080)
UART_ID = _cfg("RADAR_UART_ID", 1)
RADAR_RX = _cfg("RADAR_RX_PIN", 35)
RADAR_TX = _cfg("RADAR_TX_PIN", 4)
RADAR_BAUD = _cfg("RADAR_BAUD", 256000)
DEFAULT_LINK = _cfg("RADAR_DEFAULT_LINK", "uart")
BLE_NAME = _cfg("RADAR_BLE_NAME", "HLK-LD2410")
BLE_MAC = _cfg("RADAR_BLE_MAC", "")
BLE_PASSWORD = _cfg("RADAR_BLE_PASSWORD", "HiLink")
PAGE = "radar.html"
MODE_FILE = "radar_link_mode.txt"

LINK = None        # 目前來源 "uart" / "ble"
link = None        # 目前連線物件
radar = None
authed = False     # 藍牙已通過密碼驗證
want_eng = True
_links = {}
_started = False
_installed = False


def log(*a):
    print("[Radar]", *a)


def mem():
    gc.collect()
    return getattr(gc, "mem_free", lambda: -1)()


# ---------- 來源（UART / 藍牙） ----------
def load_mode():
    try:
        with open(MODE_FILE) as f:
            m = f.read().strip()
        if m in ("ble", "uart"):
            return m
    except OSError:
        pass
    return DEFAULT_LINK if DEFAULT_LINK in ("ble", "uart") else "uart"


def save_mode(m):
    try:
        with open(MODE_FILE, "w") as f:
            f.write(m)
    except OSError as e:
        log("無法儲存來源設定:", e)


def open_link(m):
    if m == "ble":
        if "ble" in _links:
            _links["ble"].enable()
        else:
            from ble_link import BleLink
            _links["ble"] = BleLink(BLE_NAME, BLE_MAC)
        return _links["ble"]
    if "uart" not in _links:
        import machine
        gc.collect()
        # rxbuf 512：雷達每秒約 10 幀 × 45 bytes，夠用且少佔 ESP-IDF 記憶體
        _links["uart"] = machine.UART(UART_ID, baudrate=RADAR_BAUD, rx=RADAR_RX, tx=RADAR_TX, rxbuf=512)
    u = _links["uart"]
    n = u.any()
    if n:
        u.read(n)
    return u


def link_ok():
    return LINK != "ble" or (link is not None and link.ready and authed)


def src_name(m):
    return "藍牙" if m == "ble" else "UART"


async def switch_link(m):
    global LINK, link, authed
    if m == LINK:
        return True
    async with radar.lock:
        old = LINK
        if old == "ble":
            link.disable()
        try:
            new = open_link(m)
        except Exception as e:  # 藍牙常見：記憶體不足無法啟動
            radar.err = "無法開啟%s（%s）。v6 記憶體吃緊時藍牙可能無法和 Wi-Fi、MQTT 同時使用" % (src_name(m), e)
            log(radar.err, "可用記憶體", mem())
            if old == "ble":
                link.enable()
            return False
        LINK = m
        authed = False
        link = new
        radar.uart = new
        radar.reset_state()
        radar.reboot_drops_link = m == "ble"
        save_mode(m)
        log("來源切換為", src_name(m), "，可用記憶體", mem())
    if m == "uart":
        return await radar.read_all(want_eng)
    return True


# ---------- HTTP（port 8080） ----------
def parse_qs(s, out):
    for kv in s.split("&"):
        if "=" in kv:
            k, v = kv.split("=", 1)
            out[k] = v.replace("+", " ")
    return out


def arg_int(args, name, default, lo, hi):
    try:
        v = int(args[name])
    except (KeyError, ValueError):
        return default
    return lo if v < lo else (hi if v > hi else v)


def config_json(ok):
    o = dict(radar.cfg)
    o["ok"] = bool(ok)
    o["eng"] = 1 if want_eng else 0
    o["src"] = LINK
    if not ok:
        o["err"] = radar.err
    return json.dumps(o)


def after_reboot(ok):
    if ok and LINK == "ble":
        link.disconnect()
        link.state = "雷達重啟中，稍後自動重連…"
    o = json.loads(config_json(ok))
    if LINK == "ble":
        o["reboot"] = 1
    return json.dumps(o)


def live_json():
    d = dict(radar.d)
    now = ticks_ms()
    d["age"] = ticks_diff(now, radar.frame_ms) if radar.frame_ms is not None else -1
    if not (d["eng"] and radar.eng_ms is not None and ticks_diff(now, radar.eng_ms) < 1500):
        d["eng"] = 0
    if LINK == "ble":
        d["link"] = link.state
    d["src"] = LINK
    d["ready"] = 1 if link_ok() else 0
    return json.dumps(d)


async def send(w, body, ctype="application/json", code="200 OK"):
    if isinstance(body, str):
        body = body.encode()
    # Access-Control-Allow-Origin：讓 port 80 的 v6 首頁可以讀雷達資料
    w.write(("HTTP/1.1 %s\r\nContent-Type: %s\r\nContent-Length: %d\r\n"
             "Cache-Control: no-store\r\nAccess-Control-Allow-Origin: *\r\n"
             "Connection: close\r\n\r\n" % (code, ctype, len(body))).encode())
    w.write(body)
    await w.drain()


async def send_file(w, path):
    import os
    size = os.stat(path)[6]
    w.write(("HTTP/1.1 200 OK\r\nContent-Type: text/html; charset=utf-8\r\n"
             "Content-Length: %d\r\nCache-Control: no-cache\r\nConnection: close\r\n\r\n" % size).encode())
    with open(path, "rb") as f:
        while True:
            chunk = f.read(512)   # 跟 v6 一樣用 512 bytes 區塊，降低記憶體壓力
            if not chunk:
                break
            w.write(chunk)
            await w.drain()


async def route(method, path, args, w):
    global want_eng
    eng = want_eng
    if path == "/" or path == "/index.html" or path == "/" + PAGE:
        await send_file(w, PAGE)
    elif path == "/api/data":
        await send(w, live_json())
    elif path == "/api/source":
        m = args.get("v", "")
        if m not in ("ble", "uart"):
            radar.err = "來源只能是 ble 或 uart"
            await send(w, config_json(False))
            return
        ok = await switch_link(m)
        o = json.loads(config_json(ok))
        if m == "ble" and ok:
            o["reboot"] = 1
        await send(w, json.dumps(o))
    elif path.startswith("/api/") and not link_ok():
        radar.err = "藍牙尚未連上雷達：" + link.state
        await send(w, config_json(False))
    elif path == "/api/config" and method == "GET":
        await send(w, config_json(await radar.read_all(eng)))
    elif path == "/api/config":
        c = radar.cfg
        if not c:
            await radar.read_all(eng)
            c = radar.cfg
        if not c:
            await send(w, config_json(False))
            return
        m = [arg_int(args, "m%d" % g, c["m"][g], 0, 100) for g in range(9)]
        s = [arg_int(args, "s%d" % g, c["s"][g], 0, 100) for g in range(9)]
        ok = await radar.write_params(arg_int(args, "maxM", c["maxM"], 2, 8),
                                      arg_int(args, "maxS", c["maxS"], 2, 8),
                                      arg_int(args, "noOne", c["noOne"], 0, 65535), m, s, eng)
        await send(w, config_json(ok))
    elif path == "/api/reset":
        await send(w, after_reboot(await radar.factory_reset(eng)))
    elif path == "/api/restart":
        await send(w, after_reboot(await radar.restart(eng)))
    elif path == "/api/resolution":
        await send(w, after_reboot(await radar.set_resolution(arg_int(args, "v", 0, 0, 1), eng)))
    elif path == "/api/eng":
        want_eng = arg_int(args, "on", 1, 0, 1) == 1
        await send(w, config_json(await radar.set_eng(want_eng)))
    elif path == "/api/autonoise":
        await send(w, config_json(await radar.auto_noise(arg_int(args, "sec", 60, 1, 600), eng)))
    else:
        await send(w, "not found", "text/plain", "404 Not Found")


async def handle(r, w):
    try:
        line = await r.readline()
        if not line:
            return
        method, path, _ = line.decode().split(" ", 2)
        clen = 0
        while True:
            h = await r.readline()
            if not h or h == b"\r\n":
                break
            k, _, v = h.decode().partition(":")
            if k.strip().lower() == "content-length":
                clen = int(v.strip())
        if clen > 2048:
            await send(w, "too large", "text/plain", "413 Content Too Large")
            return
        body = await r.readexactly(clen) if clen else b""
        path, _, qs = path.partition("?")
        if path != "/api/data":
            log(method, path)
        args = parse_qs(qs, {})
        parse_qs(body.decode(), args)
        await route(method, path, args, w)
    except Exception as e:
        log("HTTP 錯誤:", repr(e))
    finally:
        try:
            w.close()
            await w.wait_closed()
        except Exception:
            pass


# ---------- 背景任務 ----------
async def eng_watchdog():
    last_try = ticks_ms()
    while True:
        await sleep_ms(1000)
        now = ticks_ms()
        stale = radar.eng_ms is None or ticks_diff(now, radar.eng_ms) > 3000
        if want_eng and stale and link_ok() and ticks_diff(now, last_try) > 5000 and not radar.lock.locked():
            last_try = now
            try:
                await radar.set_eng(True)
            except Exception as e:
                log("工程模式重開失敗:", repr(e))


async def ble_manager():
    global authed
    while True:
        try:
            if LINK == "ble" and not link.ready:
                authed = False
                if await link.connect():
                    if LINK != "ble":
                        link.disable()
                        continue
                    link.state = "驗證藍牙密碼中…"
                    if await radar.ble_auth(BLE_PASSWORD):
                        authed = True
                        link.state = "藍牙已連線 " + link.name
                        ok = await radar.read_all(want_eng)
                        log("讀取雷達參數：", radar.cfg.get("fw", "") if ok else "失敗 " + radar.err,
                            "，可用記憶體", mem())
                    else:
                        link.state = "藍牙密碼驗證失敗（密碼是否改過？）"
                        log(link.state)
                        link.disconnect()
                        await sleep_ms(5000)
                else:
                    await sleep_ms(3000)
        except Exception as e:
            log("藍牙錯誤：", repr(e))
            if LINK == "ble":
                link.state = "藍牙連線錯誤，重試中（%s）" % e
                link.disconnect()
            await sleep_ms(3000)
        await sleep_ms(500)


def _idf_free():
    try:
        import esp32
        return max(r[1] for r in esp32.idf_heap_info(esp32.HEAP_DATA))
    except Exception:
        return -1


async def _open_first_link():
    m = load_mode()
    if m == "ble":
        try:
            return m, open_link(m)
        except Exception as e:
            log("無法開啟藍牙（%s），改試 UART" % e)
            m = "uart"
    wait = 5
    while True:
        try:
            return m, open_link(m)
        except Exception as e:
            # ESP_FAIL 多半是 ESP-IDF 記憶體不足；等一下再試，不影響 v6
            log("無法開啟 UART（%s），%d 秒後重試；ESP-IDF 最大可用 %d bytes" % (e, wait, _idf_free()))
            await sleep_ms(wait * 1000)
            wait = min(wait * 2, 60)


async def _boot():
    global LINK, link, radar
    await sleep_ms(3000)          # 等 v6 的網站和其他任務先啟動穩定
    m, link = await _open_first_link()
    LINK = m
    radar = LD2410(link)
    radar.reboot_drops_link = m == "ble"
    asyncio.create_task(radar.run())
    await asyncio.start_server(handle, "0.0.0.0", PORT)
    log("雷達網頁已啟動 port", PORT, "，來源", src_name(LINK), "，可用記憶體", mem())
    asyncio.create_task(ble_manager())
    asyncio.create_task(eng_watchdog())
    if LINK == "uart":
        await sleep_ms(300)
        ok = await radar.read_all(want_eng)
        log("讀取雷達參數：", radar.cfg.get("fw", "") if ok else "失敗 " + radar.err)


async def _safe_boot():
    try:
        await _boot()
    except Exception as e:   # 雷達出錯不影響 v6 其他功能
        log("啟動失敗，v6 其他功能照常:", repr(e))


def start():
    """在 v6 的事件迴圈中呼叫：建立雷達任務"""
    global _started
    if _started or not ENABLED:
        return
    _started = True
    asyncio.create_task(_safe_boot())


def install(uart=None):
    """main.py 在 import app 之前呼叫：v6 網站啟動時一併啟動雷達
    uart：main.py 開機時預先建立好的 UART（避免之後記憶體不足開不起來）"""
    global _installed
    if uart is not None:
        _links["uart"] = uart
    if not ENABLED:
        log("RADAR_ENABLED = False，略過")
        return
    if _installed:
        return
    try:
        import web_server
    except Exception as e:
        log("找不到 web_server 模組，雷達未啟動:", repr(e))
        return
    orig = getattr(web_server, "web_server_task", None)
    if orig is None:
        log("web_server 沒有 web_server_task，雷達未啟動")
        return

    async def web_server_task(*args, **kwargs):
        start()
        res = orig(*args, **kwargs)
        if hasattr(res, "send"):      # coroutine：照原樣等它執行
            return await res
        return res

    web_server.web_server_task = web_server_task
    _installed = True
    log("已掛入 v6 網站啟動流程")
