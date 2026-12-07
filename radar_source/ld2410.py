# ld2410.py — HLK-LD2410B 串口協議驅動（MicroPython，依 V1.08 協議文件）
# 上報幀：F4 F3 F2 F1 | len(2) | data | F8 F7 F6 F5
# 命令/ACK：FD FC FB FA | len(2) | cmd(2)+value | 04 03 02 01
try:
    import asyncio
except ImportError:
    import uasyncio as asyncio
import time
import struct

try:
    ticks_ms = time.ticks_ms
    ticks_diff = time.ticks_diff
except AttributeError:  # 電腦上測試用
    ticks_ms = lambda: int(time.monotonic() * 1000)
    ticks_diff = lambda a, b: a - b


async def sleep_ms(ms):
    if hasattr(asyncio, "sleep_ms"):
        await asyncio.sleep_ms(ms)
    else:
        await asyncio.sleep(ms / 1000)


HA = b"\xfd\xfc\xfb\xfa"
TA = b"\x04\x03\x02\x01"
HD = b"\xf4\xf3\xf2\xf1"
TD = b"\xf8\xf7\xf6\xf5"
G = 9  # 距離門 0~8


class LD2410:
    def __init__(self, uart):
        self.uart = uart
        self.buf = b""
        self.ack = None
        self.err = ""
        self.lock = asyncio.Lock()
        self.d = {"st": 0, "md": 0, "me": 0, "sd": 0, "se": 0, "dd": 0, "eng": 0,
                  "mg": [0] * G, "sg": [0] * G, "lt": -1, "out": -1}
        self.frame_ms = None   # 最後一次收到數據幀
        self.eng_ms = None     # 最後一次收到工程模式幀
        self.cfg = {}
        self.reboot_drops_link = False  # 藍牙：雷達重啟會斷線，交給重連流程讀參數

    def reset_state(self):
        """切換資料來源時清掉舊資料"""
        self.buf = b""
        self.ack = None
        self.d = {"st": 0, "md": 0, "me": 0, "sd": 0, "se": 0, "dd": 0, "eng": 0,
                  "mg": [0] * G, "sg": [0] * G, "lt": -1, "out": -1}
        self.frame_ms = None
        self.eng_ms = None
        self.cfg = {}

    # ---------- 接收 ----------
    def poll(self):
        n = self.uart.any()
        if n:
            data = self.uart.read(n)
            if data:
                self._feed(data)

    async def run(self):
        while True:
            self.poll()
            await sleep_ms(5)

    def _feed(self, chunk):
        b = self.buf + chunk
        while True:
            i = b.find(HD)
            j = b.find(HA)
            if i < 0 or (0 <= j < i):
                i = j
            if i < 0:
                b = b[-3:]
                break
            b = b[i:]
            if len(b) < 6:
                break
            L = b[4] | (b[5] << 8)
            if L > 100:
                b = b[4:]
                continue
            if len(b) < 10 + L:
                break
            p = b[6:6 + L]
            t = b[6 + L:10 + L]
            if b[0] == 0xFD and t == TA:
                self._on_ack(p)
                b = b[10 + L:]
            elif b[0] == 0xF4 and t == TD:
                self._on_data(p)
                b = b[10 + L:]
            else:
                b = b[4:]
        self.buf = b

    def _on_ack(self, p):
        if len(p) >= 4:
            self.ack = (p[0] | (p[1] << 8), p)

    def _on_data(self, p):
        # type | AA | 狀態 | 運動距離(2) | 運動能量 | 靜止距離(2) | 靜止能量 | 探測距離(2) | [工程數據] | 55 00
        L = len(p)
        if L < 13 or p[1] != 0xAA:
            return
        d = self.d
        d["st"] = p[2]
        d["md"] = p[3] | (p[4] << 8)
        d["me"] = p[5]
        d["sd"] = p[6] | (p[7] << 8)
        d["se"] = p[8]
        d["dd"] = p[9] | (p[10] << 8)
        now = ticks_ms()
        self.frame_ms = now
        if p[0] == 0x01 and L >= 15:
            nm, ns = p[11], p[12]
            if nm > 8 or ns > 8 or 13 + nm + 1 + ns + 1 > L - 2:
                return
            i = 13
            mg = [0] * G
            sg = [0] * G
            for g in range(nm + 1):
                mg[g] = p[i]; i += 1
            for g in range(ns + 1):
                sg[g] = p[i]; i += 1
            d["mg"] = mg
            d["sg"] = sg
            if i + 2 <= L - 2:
                d["lt"] = p[i]; d["out"] = p[i + 1]
            else:
                d["lt"] = -1; d["out"] = -1
            d["eng"] = 1
            self.eng_ms = now
        else:
            d["eng"] = 0

    # ---------- 命令 ----------
    async def command(self, cmd, val=b"", timeout=600):
        """送命令並等 ACK；成功回傳 ACK 內容，失敗回傳 None"""
        L = 2 + len(val)
        frame = HA + bytes((L & 0xFF, L >> 8, cmd & 0xFF, cmd >> 8)) + val + TA
        self.ack = None
        if hasattr(self.uart, "awrite"):   # 藍牙：非同步寫入
            await self.uart.awrite(frame)
        else:                              # UART
            self.uart.write(frame)
        t0 = ticks_ms()
        while ticks_diff(ticks_ms(), t0) < timeout:
            self.poll()
            a = self.ack
            if a and a[0] == (cmd | 0x0100):
                p = a[1]
                if p[2] | (p[3] << 8):
                    self.err = "雷達回覆失敗"
                    return None
                return p
            await sleep_ms(2)
        self.err = "等不到雷達回覆（ACK 逾時）"
        return None

    async def _enter(self):
        for _ in range(4):
            if await self.command(0x00FF, b"\x01\x00", 400) is not None:
                return True
            await sleep_ms(50)
        self.err = "無法進入配置模式（檢查 RX/TX 接線、波特率）"
        return False

    async def _finish(self, eng, ok):
        if eng:
            await self.command(0x0062)
        e = await self.command(0x00FE)
        return ok and e is not None

    async def _wait_reboot(self):
        t0 = ticks_ms()
        while ticks_diff(ticks_ms(), t0) < 2500:
            self.poll()
            await sleep_ms(10)

    @staticmethod
    def _pw(word, val):
        return struct.pack("<HI", word, val)

    async def _read_all(self, eng):
        if not await self._enter():
            return False
        p = await self.command(0x0061)
        ok = False
        if p is not None and len(p) >= 8 and p[4] == 0xAA:
            N = p[5]
            if N <= 8 and len(p) >= 8 + 2 * (N + 1) + 2:
                m = [0] * G
                s = [0] * G
                for g in range(N + 1):
                    m[g] = p[8 + g]
                    s[g] = p[8 + N + 1 + g]
                o = 8 + 2 * (N + 1)
                self.cfg = {"maxGate": N, "maxM": p[6], "maxS": p[7], "m": m, "s": s,
                            "noOne": p[o] | (p[o + 1] << 8), "res": -1, "fw": ""}
                ok = True
        if not ok and p is not None:
            self.err = "參數回覆格式錯誤"
        if ok:
            r = await self.command(0x00AB)
            if r is not None and len(r) >= 6:
                self.cfg["res"] = r[4] | (r[5] << 8)
            r = await self.command(0x00A0)
            if r is not None and len(r) >= 12:
                major = r[6] | (r[7] << 8)
                minor = struct.unpack("<I", r[8:12])[0]
                self.cfg["fw"] = "V%d.%02X.%08X" % (major >> 8, major & 0xFF, minor)
        return await self._finish(eng, ok)

    # ---------- 對外操作（同一時間只做一件） ----------
    async def ble_auth(self, password="HiLink"):
        """藍牙連上後要先送密碼（0x00A8）取得權限，不需進入配置模式"""
        async with self.lock:
            pw = password.encode() if isinstance(password, str) else password
            return await self.command(0x00A8, pw, 1500) is not None

    async def read_all(self, eng):
        async with self.lock:
            return await self._read_all(eng)

    async def write_params(self, maxM, maxS, noOne, m, s, eng):
        async with self.lock:
            if not await self._enter():
                return False
            v = self._pw(0, maxM) + self._pw(1, maxS) + self._pw(2, noOne)
            ok = await self.command(0x0060, v) is not None
            g = 0
            while ok and g < G:
                v = self._pw(0, g) + self._pw(1, m[g]) + self._pw(2, s[g])
                ok = await self.command(0x0064, v) is not None
                g += 1
            ok = await self._finish(eng, ok)
            rd = await self._read_all(eng)  # 讀回確認
            return ok and rd

    async def set_eng(self, on):
        async with self.lock:
            if not await self._enter():
                return False
            ok = await self.command(0x0062 if on else 0x0063) is not None
            return await self._finish(False, ok)

    async def _reboot_then_read(self, eng):
        await self.command(0x00A3)  # 重啟：送完 ACK 自己重啟
        if self.reboot_drops_link:
            return True
        await self._wait_reboot()
        return await self._read_all(eng)

    async def factory_reset(self, eng):
        async with self.lock:
            if not await self._enter():
                return False
            if await self.command(0x00A2) is None:
                await self.command(0x00FE)
                return False
            return await self._reboot_then_read(eng)

    async def set_resolution(self, idx, eng):
        async with self.lock:
            if not await self._enter():
                return False
            if await self.command(0x00AA, bytes((idx, 0))) is None:
                await self.command(0x00FE)
                return False
            return await self._reboot_then_read(eng)

    async def restart(self, eng):
        async with self.lock:
            if not await self._enter():
                return False
            return await self._reboot_then_read(eng)

    async def auto_noise(self, sec, eng):
        async with self.lock:
            if not await self._enter():
                return False
            ok = await self.command(0x000B, struct.pack("<H", sec)) is not None
            return await self._finish(eng, ok)
