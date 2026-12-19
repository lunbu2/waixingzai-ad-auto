# -*- coding: utf-8 -*-
"""
外星仔加速器（com.etalien.booster）自动看广告领时长脚本

思路与初始框架来自开源项目 cvabm/qishui（汽水音乐自动看广告）：
    https://github.com/cvabm/qishui
本版本针对外星仔加速器改写：ADB 截图 -> OCR 找文字 -> 点坐标

用法：
    python etalien_auto.py                # 自动循环，一直看到你按 Ctrl+C
    python etalien_auto.py loop 20        # 最多看 20 个广告就自动停
    python etalien_auto.py dry 10         # 试运行 10 轮：只打印要做什么，不点击
    python etalien_auto.py probe          # 只看不点（打印屏幕上所有文字+坐标，用来校准）
    python etalien_auto.py probe 8         # 连续观察 8 次
    python etalien_auto.py ocr 图片.png    # 对本地截图做 OCR（离线调试，不连手机）

真机上第一次用，建议先跑 probe 看看关键词对不对，再跑正式模式。
"""

import os
import re
import sys
import time
import difflib
import subprocess
from datetime import datetime

# ============================ 配置区 ============================

# 目标应用包名（外星仔加速器）
PACKAGE = "com.etalien.booster"

# 判定"当前在播广告"的依据：前台 Activity 类名里出现下列任意关键词
# （这款 App 接了多家广告 SDK：倍孜/Sigmob/快手/穿山甲/百度/优量汇/TopOn）
AD_ACTIVITY_KEYWORDS = [
    "beizi", "sigmob", "kwad", "openadsdk", "mobads", "gdt", "qq.e",
    "anythink", "pangolin", "bytedance", "csj", "kuaishou", "mintegral",
    "rewardvideo", "reward_video", "interstitial", "splashad", "adactivity",
    "octopus", "stopover",   # 章鱼广告 SDK 的中途挽留弹窗（StopoverDialogActivity）
]

# 这些是广告里的"下载/详情/落地页"，说明误点进广告创意了，要尽快退出
AD_LANDING_KEYWORDS = ["landing", "bzdp", "downloadinfo", "appdetail", "storeactivity"]

# 各区域 (x0, y0, x1, y1)，取值 0~1，左上角为 0,0
ROIS = {
    "top_banner": (0.22, 0.01, 0.99, 0.17),   # 广告顶部"观看N秒…丨关闭广告"横条
    "top_right":  (0.68, 0.00, 1.00, 0.24),   # 右上角"跳过"
    "center":     (0.08, 0.16, 0.92, 0.90),   # 屏幕中部弹窗按钮
    "bottom":     (0.12, 0.55, 0.88, 0.96),   # 中下部按钮
    "full":       (0.00, 0.00, 1.00, 1.00),
}

# 广告界面要点的东西（按顺序找，命中就点）
# 注意：带"秒"的倒计时文案会被自动排除，所以不会在倒计时没走完时误点"关闭广告"
AD_TARGETS = [
    ("暂不使用",   "full"),        # 小米"频繁推送广告"这类系统弹窗，挡在广告上也点掉
    ("关闭广告",   "center"),       # 结算弹窗下面那个灰色药丸按钮（实测这才是真能点的）
    ("关闭广告",   "top_banner"),   # 顶部横条的"立即领取丨关闭广告"
    ("关闭",       "top_banner"),   # 有些广告收尾显示成"已经获得奖励丨关闭"
    ("跳过广告",   "top_right"),
    ("跳过",       "top_right"),
    ("残忍离开",   "center"),       # 倍孜弹窗里的"残忍离开"
    ("残忍开",     "center"),       # OCR 偶尔把最后一个字漏掉（实测出现过"残忍开"）
    ("坚持退出",   "center"),       # 穿山甲"温馨提示/确定退出吗？"弹窗：选退出（不去点"去领取奖励"）
    ("放弃奖励离开", "center"),
    ("继续观看",   "center"),       # 问"是否要继续观看视频"时选继续，保住奖励
    ("继续播放视频内容", "center"),  # 章鱼 SDK 中途弹窗："立即前往"是拐去下载，点这行才是回到广告
    ("继续播放",   "center"),       # 上一条被 OCR 截断时的兜底
    ("领取奖励",   "center"),
    ("确定",       "center"),
    ("知道了",     "center"),
]

# 加速器自身界面要点的东西（按顺序找，命中就点）
# 关键词都取自这个 App 安装包里真实的中文文案（resources.arsc 里挖出来的）
# 说明：越具体的关键词越靠前，含糊的（"领取"/"确定"）只在中部弹窗区域里点，避免误点
APP_TARGETS = [
    ("暂不使用",       "full"),       # 系统"清理工具/推送广告"提示
    ("取消",           "center"),     # App 自己的"温馨提醒：确定要退出吗？取消/确认"——点取消别真退
    ("跳过",           "top_right"),  # 启动时的开屏广告
    ("跳过广告",       "top_right"),
    ("看广告领时长",   "full"),       # 主页底部那个大按钮（实测就是这个）
    ("广告加载失败，点击重试", "bottom"),   # 阶段一做完后按钮会变成这个状态，点它重新拉广告
    ("点击重试",       "bottom"),
    ("看广告 领时长",  "bottom"),
    ("看广告免费加速",  "full"),       # 免费时长弹窗主按钮
    ("看广告免费领",    "full"),
    ("看视频免费",     "full"),
    ("看视频领",       "full"),
    ("个广告领取时长",  "full"),       # "再看 1 个广告领取时长"
    ("免费领时长",     "full"),
    ("领取免费时长",   "full"),
    ("再看一个",       "center"),      # "再看一个获取更多奖励"
    ("继续看视频",     "center"),      # "恭喜提前获得奖励，继续看视频"
    ("立即领取",       "center"),
    ("点击领取",       "center"),
    ("点此领取",       "center"),
    ("领取时长",       "center"),
    ("继续观看",       "center"),
    ("领取",           "center"),
    ("确定",           "center"),
    ("知道了",         "center"),
]

# 出现这些字眼说明今天的额度用完了 -> 自动停车
STOP_KEYWORDS = [
    "今日广告已看完", "今日时长已全部领取", "明日再来继续领", "明天再来",
    "请明天再请求广告", "今日次数已用完", "今日已达上限", "已达今日上限",
    "次数已用完", "请明日再来", "今日领取次数已达上限",
]

# 出现这些字眼说明奖励到账 -> 成功计数 +1
REWARD_KEYWORDS = [
    "领取成功", "领取奖励成功", "福利已领取", "已获得奖励", "奖励已下发",
    "奖励已发放", "恭喜获得", "已领取奖励", "获得奖励", "奖励已领取",
]

# OCR 置信度下限
OCR_SCORE = 0.5
# 模糊匹配阈值（识别有噪声时用）；调太松会误点，比如"看广告免费玩"被当成"看广告免费加速"
FUZZY_RATIO = 0.88
# 截图宽度超过这个值就先缩小再 OCR，速度快很多（坐标会换算回去）
OCR_MAX_WIDTH = 720

# 主循环节奏（秒）
POLL_INTERVAL = 1.5      # 每轮识别间隔
CLICK_COOLDOWN = 1.2     # 点完之后等一会儿再识别
# 广告页硬性停留上限（秒）：从进广告算起，超过这个时间就无条件退回加速器主界面，
# 不管奖励有没有到账。想给 60 秒长广告留空间，把这个数字调大（比如 70）即可。
AD_HARD_LIMIT = 30
# 广告页无任何可点文字时，最多等多久就按返回（识别到倒计时会自动延长）
# 有些激励视频长达 60~90 秒，别设太小，否则会提前退出丢奖励
AD_TIMEOUT = 95
# 右上角那个"关闭 X"的候选坐标（按屏幕宽高的比例）。X 是图标，OCR 认不出来，只能按位置点。
# 第一个是从真机广告截图上量出来的（圆形 X 中心 ≈ 1103,237 / 屏幕 1200x2670）
CLOSE_X_POINTS = [(0.919, 0.073), (0.919, 0.089), (0.965, 0.107), (0.930, 0.055)]
# 广告页待了这么久还没出现倒计时文案，也允许去点右上角 X（有些广告压根不显示倒计时）
X_NO_COUNTDOWN_AFTER = 25
# 加速器界面连续多少轮没找到入口 -> 按一次返回清掉残留弹窗
APP_MISS_BACK = 6
# 主界面按钮显示"广告加载失败，点击重试"时，连续点这么多次还拉不起广告就重启 App
RETRY_GIVEUP = 6
# 连续重启 App 这么多次还是拉不到广告，就停下来（过一阵子再跑）
RETRY_RESTARTS = 3
# 重启 App 后等多久再开始识别（秒）
RESTART_WAIT = 6
# 最多连续按几次返回，还没恢复就重启 App
MAX_BACK_RETRY = 4
# 每次点击保存带标记的截图，方便排查误点
SAVE_CLICK_DEBUG = True
# 试运行：True 时只打印"本来要点哪里"，不真的点（命令行加 dry 也会打开）
DRY_RUN = False

# ========================== 配置区结束 ==========================

SCRIPT_DIR = os.path.dirname(os.path.abspath(__file__))
DEBUG_DIR = os.path.join(SCRIPT_DIR, "debug_clicks")
ADB_PATH = os.path.join(SCRIPT_DIR, "adb.exe")
if not os.path.exists(ADB_PATH):
    ADB_PATH = "adb"

try:  # 避免 Windows 控制台编码导致 emoji 打印崩溃
    sys.stdout.reconfigure(encoding="utf-8", errors="replace")
except Exception:
    pass


class _Tee:
    """把打印出来的东西同时写一份到日志文件，事后可以翻"日志"查"""

    def __init__(self, stream, fh):
        self.stream = stream
        self.fh = fh

    def write(self, s):
        try:
            self.stream.write(s)
        except Exception:
            pass
        try:
            self.fh.write(s)
            self.fh.flush()
        except Exception:
            pass
        return len(s)

    def flush(self):
        try:
            self.stream.flush()
        except Exception:
            pass
        try:
            self.fh.flush()
        except Exception:
            pass

    def isatty(self):
        return False


LOG_DIR = os.path.join(SCRIPT_DIR, "logs")


def setup_log_file():
    """每次运行追加写 logs/run_YYYYMMDD.log，只保留最近 7 天"""
    try:
        os.makedirs(LOG_DIR, exist_ok=True)
        now = time.time()
        for fn in os.listdir(LOG_DIR):
            if fn.endswith(".log"):
                p = os.path.join(LOG_DIR, fn)
                try:
                    if os.path.isfile(p) and now - os.path.getmtime(p) > 7 * 86400:
                        os.remove(p)
                except OSError:
                    pass
        path = os.path.join(LOG_DIR, time.strftime("run_%Y%m%d.log"))
        fh = open(path, "a", encoding="utf-8", errors="replace")
        sys.stdout = _Tee(sys.stdout, fh)
        print("\n" + "=" * 58)
        print(f"[{time.strftime('%Y-%m-%d %H:%M:%S')}] 新一次运行  日志文件: {path}")
        return path
    except Exception as e:  # 写不了日志不能影响主流程
        print(f"⚠️ 日志文件创建失败: {e}")
        return None

import cv2
import numpy as np
from rapidocr_onnxruntime import RapidOCR

OCR_LOCK_HINT = "OCR 库没装好，请先执行：pip install -r requirements.txt"

_ocr = None
_click_seq = 0


def get_ocr():
    global _ocr
    if _ocr is None:
        print("⏳ 加载 OCR 模型...")
        _ocr = RapidOCR()
        print("✅ OCR 就绪")
    return _ocr


# ---------------------------- ADB ----------------------------

def adb_raw(args, timeout=25):
    try:
        r = subprocess.run([ADB_PATH] + args, capture_output=True, timeout=timeout)
        return r.returncode, r.stdout
    except FileNotFoundError:
        print(f"❌ 找不到 adb：{ADB_PATH}")
        return -1, b""
    except subprocess.TimeoutExpired:
        return -2, b""


def adb_text(args, timeout=25):
    code, out = adb_raw(args, timeout)
    return out.decode("utf-8", "ignore") if code == 0 else ""


def adb_ok(args, timeout=25):
    code, _ = adb_raw(args, timeout)
    return code == 0


def tap(x, y):
    if DRY_RUN:
        print(f"   [dry-run] 本应点击 ({int(x)}, {int(y)})，未实际执行")
        return
    adb_ok(["shell", "input", "tap", str(int(x)), str(int(y))])


def key_back():
    if DRY_RUN:
        print("   [dry-run] 本应按返回键，未实际执行")
        return
    adb_ok(["shell", "input", "keyevent", "4"])


def screenshot():
    code, out = adb_raw(["exec-out", "screencap", "-p"], timeout=20)
    if code != 0 or not out:
        return None
    img = cv2.imdecode(np.frombuffer(out, np.uint8), cv2.IMREAD_COLOR)
    return img


def imwrite_u(path, img):
    """cv2.imwrite 不支持中文路径，会静默失败，这里绕一下"""
    try:
        ext = os.path.splitext(path)[1] or ".png"
        ok, buf = cv2.imencode(ext, img)
        if not ok:
            return False
        with open(path, "wb") as f:
            f.write(buf.tobytes())
        return True
    except Exception as e:
        print(f"⚠️ 存图失败: {e}")
        return False


def imread_u(path):
    """同样绕开中文路径"""
    try:
        with open(path, "rb") as f:
            data = f.read()
        return cv2.imdecode(np.frombuffer(data, np.uint8), cv2.IMREAD_COLOR)
    except Exception:
        return None


def ensure_awake():
    """息屏就唤醒一下；返回 False 表示刚才屏是黑的"""
    out = adb_text(["exec-out", "dumpsys", "power"])
    m = re.search(r"mWakefulness=(\w+)", out or "")
    state = m.group(1) if m else ""
    if state in ("Asleep", "Dozing"):
        if DRY_RUN:
            print("💡 手机息屏了（试运行不唤醒）")
            return False
        print("💡 手机息屏了，正在唤醒（如果还是黑的，请手动点亮并解锁）")
        adb_ok(["shell", "input", "keyevent", "224"])  # KEYCODE_WAKEUP
        time.sleep(1.2)
        adb_ok(["shell", "input", "keyevent", "82"])   # KEYCODE_MENU，尝试去锁屏
        time.sleep(1.0)
        return False
    return True


def launch_app():
    if DRY_RUN:
        print("   [dry-run] 本应启动外星仔加速器，未实际执行")
        return
    print("🚀 启动外星仔加速器")
    adb_ok(["shell", "monkey", "-p", PACKAGE, "-c", "android.intent.category.LAUNCHER", "1"])


def restart_app():
    """强杀外星仔再重新打开。
    主界面按钮变成"广告加载失败，点击重试"、怎么点都拉不到广告时，重启 App 能把状态清掉
    （实测重启后按钮恢复成"看广告 领时长"）。"""
    if DRY_RUN:
        print("   [dry-run] 本应重启外星仔加速器")
        return
    print("🔄 重启外星仔加速器（先强杀再打开）")
    adb_ok(["shell", "am", "force-stop", PACKAGE])
    time.sleep(1.0)
    launch_app()
    time.sleep(RESTART_WAIT)


def return_home():
    """把外星仔主界面拉到最前面。比 monkey 重开更准：直接点名 MainActivity，
    不会又走一遍开屏广告，广告页留在栈里也不影响。"""
    if DRY_RUN:
        print("   [dry-run] 本应回到外星仔主界面")
        return
    pkg, cls = top_activity(retry=1)
    if pkg == PACKAGE and not is_ad_activity(cls):
        return
    print("🏠 拉回外星仔主界面")
    adb_ok(["shell", "am", "start", "-n", f"{PACKAGE}/.ui.MainActivity"])
    time.sleep(1.3)
    pkg2, cls2 = top_activity(retry=1)
    if pkg2 != PACKAGE or is_ad_activity(cls2):
        launch_app()
        time.sleep(3)


def back_to_ad(max_backs=8):
    """从别的 App / 浏览器 / 应用商店里退回来，目标是回到还开着的广告页。
    一路按返回，一旦看到外星仔的界面就立刻停手（再按就把广告关掉了）。
    退不回来返回 False，由调用方兜底。"""
    for i in range(max_backs):
        pkg, cls = top_activity(retry=1)
        if pkg == PACKAGE:
            print(f"· 已退回外星仔（{(cls or '').split('.')[-1]}），广告还在，接着看")
            return True
        if i == 0:
            print(f"· 当前在 {pkg}，开始按返回退广告页（最多 {max_backs} 次）")
        key_back()
        time.sleep(1.1)
    pkg, cls = top_activity(retry=2)
    if pkg == PACKAGE:
        print(f"· 已退回外星仔（{(cls or '').split('.')[-1]}）")
        return True
    print("⚠️ 按返回退不回来")
    return False


# ------------------------ 前台界面判断 ------------------------

_FOCUS_RE = re.compile(r"mCurrentFocus=Window\{[^}]*\}")


def top_activity(retry=3):
    """返回 (包名, Activity类名)。
    包名为空字符串表示停在系统界面（通知栏/锁屏等），两者都 None 表示没读到。
    读不到时会多试几次：广告页切换的瞬间 dumpsys 偶尔返回空。"""
    for i in range(max(1, retry)):
        text = adb_text(["exec-out", "dumpsys", "window"], timeout=20)
        m = _FOCUS_RE.search(text or "")
        if m:
            body = m.group(0)
            body = body[body.index("{") + 1:body.rindex("}")]
            parts = body.split()
            if len(parts) >= 3:
                token = " ".join(parts[2:]).strip()
                if "/" in token:
                    pkg, cls = token.split("/", 1)
                    if cls.startswith("."):
                        cls = pkg + cls
                    return pkg, cls
                return "", token   # 例如 NotificationShade / StatusBar / Keyguard
        if i < retry - 1:
            time.sleep(0.35)
    return None, None


def is_ad_activity(cls):
    if not cls:
        return False
    low = cls.lower()
    return any(k in low for k in AD_ACTIVITY_KEYWORDS)


def is_landing_activity(cls):
    """广告的下载页/详情页：误点创意打开的，赶紧退"""
    if not cls:
        return False
    low = cls.lower()
    return any(k in low for k in AD_LANDING_KEYWORDS)


# ---------------------------- OCR ----------------------------

def normalize(s):
    if not s:
        return ""
    s = s.strip().replace(" ", "").replace("\u3000", "")
    s = re.sub(r"[×xX✕✖·•\|丨\[\]【】()（）<>《》!！:：,，.。]+", "", s)
    s = s.replace("领収", "领取").replace("领职", "领取").replace("领敢", "领取")
    s = s.replace("奨", "奖").replace("奬", "奖").replace("勵", "励")
    s = s.replace("広告", "广告").replace("廣告", "广告")
    return s


def run_ocr(img):
    """返回 [(text, score, cx, cy, box)]，坐标是原图像素"""
    h, w = img.shape[:2]
    scale = 1.0
    small = img
    if w > OCR_MAX_WIDTH:
        scale = OCR_MAX_WIDTH / float(w)
        small = cv2.resize(img, (int(w * scale), int(h * scale)), interpolation=cv2.INTER_AREA)
    try:
        result, _ = get_ocr()(small)
    except Exception as e:
        print(f"⚠️ OCR 出错: {e}")
        return []
    items = []
    for row in (result or []):
        if not row or len(row) < 3:
            continue
        box, text, score = row[0], str(row[1]), float(row[2])
        if score < OCR_SCORE:
            continue
        inv = 1.0 / scale
        pts = [(float(p[0]) * inv, float(p[1]) * inv) for p in box]
        cx = sum(p[0] for p in pts) / len(pts)
        cy = sum(p[1] for p in pts) / len(pts)
        items.append((text, score, cx, cy, pts))
    return items


# --------------------------- 文字匹配 ---------------------------

# 倒计时/提示类文案，一律不当作按钮
_BAD_WORDS = ["秒", "倒计时", "第", "解锁", "后可", "还剩", "剩余", "提示", "展示", "开关"]


def match_score(text, target, state):
    a = normalize(text)
    b = normalize(target)
    if not a or not b:
        return 0.0
    bad = list(_BAD_WORDS)
    if state == "app":
        # App 界面里允许出现"秒"（比如"再看1个30秒视频领时长"），其余屏蔽词照旧
        bad = [k for k in bad if k != "秒"] + ["秒后"]
    if any(k in a for k in bad):
        return 0.0
    # "跳过 3s"这种倒计时没走完的跳过按钮不点
    if b in ("跳过", "跳过广告") and (re.search(r"\d", a) or "秒" in a):
        return 0.0
    # 单独的"关闭"只用于"已经获得奖励丨关闭"这种收尾，别去截胡"关闭广告"（有关闭广告那条目标管）
    if b == "关闭" and "广告" in a:
        return 0.0
    # "确定""领取"这类通用词必须整条一模一样才认，避免把"确定要退出吗？""要放弃领取奖励吗"
    # 这种问句标题当成按钮点（点"确定"可能真把 App 退掉）
    if b in ("确定", "领取") and a != b:
        return 0.0
    # 穿山甲退出确认弹窗里的"去领取奖励"＝跳去广告主 App，不能点（实测点了直接拉京东）
    if b == "领取奖励" and "去" in a:
        return 0.0
    # "关闭广告" 不能去匹配"关闭看广告免费加速提示"这类设置项，反之亦然
    if ("关闭" in a) != ("关闭" in b):
        return 0.0
    if a == b:
        return 1.0
    if b in a:
        return 0.95
    if len(b) >= 3:
        r = difflib.SequenceMatcher(None, a, b).ratio()
        if r >= FUZZY_RATIO:
            return r * 0.9
    return 0.0


def in_roi(cx, cy, w, h, roi_name):
    x0, y0, x1, y1 = ROIS.get(roi_name, ROIS["full"])
    return x0 * w <= cx <= x1 * w and y0 * h <= cy <= y1 * h


def click_point(text, target, box):
    """按钮文字可能和倒计时连在一行，按字符比例取目标词自己的中心点"""
    a = normalize(text)
    b = normalize(target)
    xs = [p[0] for p in box]
    x_lo, x_hi = min(xs), max(xs)
    cx = (x_lo + x_hi) / 2
    if a and b and b in a and a != b:
        i = a.find(b)
        f0 = i / len(a)
        f1 = (i + len(b)) / len(a)
        cx = x_lo + (x_hi - x_lo) * (f0 + f1) / 2
    # 只调整 x，y 用整行中心（按钮通常就是这一行）
    return cx


def save_click_debug(img, x, y, target, text, score, seq, roi_name, ts, tag):
    if not SAVE_CLICK_DEBUG:
        return None
    os.makedirs(DEBUG_DIR, exist_ok=True)
    vis = img.copy()
    h, w = img.shape[:2]
    cv2.drawMarker(vis, (int(x), int(y)), (0, 0, 255), markerType=cv2.MARKER_CROSS,
                   markerSize=60, thickness=3)
    cv2.circle(vis, (int(x), int(y)), 26, (0, 0, 255), 3)
    r = ROIS.get(roi_name, ROIS["full"])
    cv2.rectangle(vis, (int(r[0] * w), int(r[1] * h)), (int(r[2] * w), int(r[3] * h)), (0, 255, 0), 2)
    label = f"#{seq} [{tag}] {target} <- {text} ({score:.2f})"
    cv2.rectangle(vis, (0, 0), (min(w, 22 + 15 * len(label)), 52), (0, 0, 0), -1)
    cv2.putText(vis, label, (10, 34), cv2.FONT_HERSHEY_SIMPLEX, 0.7, (0, 255, 255), 2)
    safe = re.sub(r"[^\w\u4e00-\u9fff]+", "_", target)
    path = os.path.join(DEBUG_DIR, f"{ts}_{seq:04d}_{tag}_{safe}.png")
    return path if imwrite_u(path, vis) else None


def log_click(img, target, text, score, x, y, roi_name):
    global _click_seq
    _click_seq += 1
    h, w = img.shape[:2]
    ts = datetime.now().strftime("%Y%m%d_%H%M%S")
    r = ROIS.get(roi_name, ROIS["full"])
    print()
    print("=" * 58)
    print(f"  >>> 点击 #{_click_seq}  [{datetime.now():%H:%M:%S}]  <<<")
    print("=" * 58)
    print(f"  目标关键字 : 「{target}」")
    print(f"  OCR 原文   : 「{text}」")
    print(f"  匹配得分   : {score:.2f}  (OCR置信度已过 {OCR_SCORE})")
    print(f"  点击坐标   : ({int(x)}, {int(y)})   屏幕={w}x{h}")
    print(f"  相对位置   : 水平 {x / w * 100:.1f}%  垂直 {y / h * 100:.1f}%")
    print(f"  允许区域   : {roi_name} = {r}")
    path = save_click_debug(img, x, y, target, text, score, _click_seq, roi_name, ts, "click")
    if path:
        print(f"  调试截图   : {path}")
    print("=" * 58)
    print()


# --------------------------- 核心点击 ---------------------------

def try_click(img, targets, state, tag, items=None, expected_act=None):
    """按 targets 顺序找文字并点击。命中返回目标词，否则 None。
    expected_act=(包名,类名)：点之前复核前台有没有变，变了就不点，避免误点广告创意"""
    global _last_click
    if items is None:
        items = run_ocr(img)
    if not items:
        print("· OCR 无结果")
        return None
    _check_last_click(items)
    h, w = img.shape[:2]

    preview = [f"{t}({s:.2f})" for t, s, cx, cy, box in items
               if re.search(r"[\u4e00-\u9fff]", t) and in_roi(cx, cy, w, h, "full")]
    if preview:
        print("· 识别:", " | ".join(preview[:10]))

    for target, roi_name in targets:
        if target in _dead_targets:      # 之前点过没反应，直接跳过
            continue
        best = None
        for text, score, cx, cy, box in items:
            if not in_roi(cx, cy, w, h, roi_name):
                continue
            ms = match_score(text, target, state)
            if ms <= 0:
                continue
            x = click_point(text, target, box)
            if _pos_blocked(target, x, cy):   # 这个位置点过没反应，换下一个候选
                continue
            if best is None or (ms, score) > (best[0], best[1]):
                best = (ms, score, text, x, cy, roi_name)
        if best is None:
            continue
        ms, score, text, x, y, rn = best
        if expected_act is not None:
            now_pkg, now_cls = top_activity(retry=1)
            if (now_pkg, now_cls) != tuple(expected_act):
                print(f"   ⏸ 界面已变成 {now_pkg}/{now_cls}，这次点击作废（防止误点广告）")
                return None
        log_click(img, target, text, ms, x, y, rn)
        tap(x, y)
        _last_click = (target, _sig(items), x, y)
        return target
    return None


def screen_has(items, keywords):
    for text, score, cx, cy, box in items:
        a = normalize(text)
        for k in keywords:
            if k in a:
                return k
    return None


# 反卡死：同一个位置点了几次界面纹丝不动，就换个位置；换遍了还没用，才彻底跳过这个目标
_ineff = {}
_bad_pos = {}          # 目标 -> [(x, y), ...] 点了没反应的位置
_dead_targets = set()
_last_click = None      # (目标, 点击瞬间的界面指纹, x, y)


def _sig(items):
    """界面指纹（去掉数字，避免倒计时/时钟导致每帧都不同）"""
    return tuple(sorted(re.sub(r"\d", "", normalize(t)) for t, *_ in items))


def _pos_blocked(target, x, y):
    return any(abs(x - bx) < 60 and abs(y - by) < 60 for bx, by in _bad_pos.get(target, []))


def _check_last_click(items):
    global _last_click
    if _last_click is None:
        return
    tgt, sig_before, x, y = _last_click
    _last_click = None
    if _sig(items) == sig_before:
        _bad_pos.setdefault(tgt, []).append((x, y))
        _ineff[tgt] = _ineff.get(tgt, 0) + 1
        print(f"⚠️ 「{tgt}」在 ({int(x)},{int(y)}) 点了界面没反应，下次换个位置试")
        if _ineff[tgt] >= 4:
            _dead_targets.add(tgt)
            print(f"⚠️ 「{tgt}」换了 {_ineff[tgt]} 个位置都点不动，整个跳过它")
    else:
        _ineff[tgt] = 0        # 界面变了，说明点对了
        _bad_pos.pop(tgt, None)


# --------------------------- 状态处理 ---------------------------

class Stats:
    def __init__(self):
        self.ads_started = 0
        self.rewards = 0
        self.retry = 0          # 连续点"加载失败，点击重试"的次数
        self.restarts = 0       # 因为拉不到广告而重启 App 的次数
        self.started = time.time()

    def summary(self):
        mins = (time.time() - self.started) / 60
        return (f"本次共触发广告 {self.ads_started} 个，识别到奖励到账 {self.rewards} 次，"
                f"运行 {mins:.1f} 分钟")


def handle_ad(stats, ad_ctx, act=None):
    """广告界面：等倒计时走完，然后尽量点掉/退出"""
    img = screenshot()
    if img is None:
        print("⚠️ 截图失败，检查 adb 连接")
        time.sleep(3)
        return
    items = run_ocr(img)
    h, w = img.shape[:2]

    # 落到广告的下载/详情页了：停 3 秒就按返回，别在这儿干等
    if act is not None and is_landing_activity(act[1]):
        since = ad_ctx.get("landing_since") or time.time()
        ad_ctx["landing_since"] = since
        if time.time() - since > 3:
            print("⚠️ 进了广告的下载/详情页，按返回退出")
            key_back()
            ad_ctx["landing_since"] = None
            time.sleep(1.5)
            return
        print("· 在广告下载页，准备退回")
        time.sleep(1.0)
        return

    ad_ctx["landing_since"] = None

    # 硬规矩：进广告超过 AD_HARD_LIMIT 秒还没走掉，无条件退回主界面，不看奖励有没有到
    # （被广告拉去别的 App 的时间不算，只算真正待在广告页的时间）
    away = ad_ctx.get("away", 0.0)
    stay = max(0.0, time.time() - ad_ctx.get("start", time.time()) - away)
    if stay > AD_HARD_LIMIT:
        ad_ctx["force_backs"] = ad_ctx.get("force_backs", 0) + 1
        print(f"⏱ 广告页已停留 {stay:.0f} 秒（上限 {AD_HARD_LIMIT} 秒）→ 强制返回主界面"
              f"（第 {ad_ctx['force_backs']} 次）")
        key_back()
        time.sleep(1.5)
        pkg2, cls2 = top_activity(retry=2)
        if pkg2 != PACKAGE or is_ad_activity(cls2):
            print("⚠️ 按返回没退出来，直接把主界面拉到最前面")
            return_home()
        ad_ctx["force_backs"] = 0
        ad_ctx["deadline"] = time.time() + AD_TIMEOUT
        return

    clicked = try_click(img, AD_TARGETS, "ad", "ad", items, expected_act=act)

    # 奖励已经到手、只是页面关不掉：不用再磨，直接按返回
    reward_done = any(k in normalize(t) for t, *_ in items
                      for k in ("提前获得奖励", "可以提前关闭广告", "已经获得奖励"))
    if reward_done and not clicked:
        ad_ctx["rw_stuck"] = ad_ctx.get("rw_stuck", 0) + 1
        if ad_ctx["rw_stuck"] >= 2 or _ineff.get("关闭广告", 0) >= 2:
            print("· 奖励已到账、页面没可点的按钮了，直接按返回")
            key_back()
            ad_ctx["rw_stuck"] = 0
            time.sleep(1.5)
            ad_ctx["deadline"] = time.time() + AD_TIMEOUT
            return
    else:
        ad_ctx["rw_stuck"] = 0
    if clicked:
        ad_ctx["last_action"] = time.time()
        time.sleep(CLICK_COOLDOWN)
        return

    # 没得点：看顶部还剩几秒，用来动态放宽超时
    # 各家 SDK 写法不一样：倍孜写"观看24秒"，Sigmob 写"53s后获取奖励"，
    # 穿山甲写"跳过 8"（倒计时完了才变成能点的"跳过"），都要能认
    remain = None
    for text, score, cx, cy, box in items:
        a_txt = normalize(text)
        m = re.search(r"(\d{1,3})\s*(?:秒|[sS])", a_txt)
        sk = re.match(r"^跳过(\d{1,2})$", a_txt)
        if cy >= h * 0.25 or not (m or sk):
            continue
        remain = int(m.group(1)) if m else int(sk.group(1))
        ad_ctx["cd_seen"] = True
        # 按"最后一次看到倒计时的时间 + 剩余秒数"算结束时刻。
        # 中间被广告拉去别的页面/App 时看不到倒计时，不能就当成"倒计时结束了"
        ad_ctx["cd_end_at"] = time.time() + remain
        ad_ctx["deadline"] = max(ad_ctx["deadline"], time.time() + remain + 12)
        print(f"· 广告倒计时还剩 {remain} 秒，继续等")
        break
    if remain is None:
        print("· 广告页暂无可点文字")
        cd_end = ad_ctx.get("cd_end_at")
        cd_over = bool(cd_end) and time.time() >= cd_end - 2
        no_cd = not ad_ctx.get("cd_seen")

        # 倒计时走完 / 这广告压根不显示倒计时 -> 点右上角的 X 把广告关掉
        if cd_over or (no_cd and stay >= X_NO_COUNTDOWN_AFTER):
            i = ad_ctx.get("x_i", 0)
            if i < len(CLOSE_X_POINTS):
                rx, ry = CLOSE_X_POINTS[i]
                x, y = int(w * rx), int(h * ry)
                ad_ctx["x_i"] = i + 1
                why = "倒计时已结束" if cd_over else "广告不显示倒计时"
                print(f"· {why}，点右上角 X 关闭广告 ({x},{y})，第 {i + 1}/{len(CLOSE_X_POINTS)} 个位置")
                tap(x, y)
                time.sleep(CLICK_COOLDOWN)
                return
            print("· 右上角 X 几个位置都点过了，交给按返回")
        # 倒计时已经走过（说明视频播完），这时一般只剩结算页，不用死等
        if ad_ctx.get("cd_seen"):
            ad_ctx["deadline"] = min(ad_ctx["deadline"], time.time() + 6)

    if time.time() > ad_ctx["deadline"]:
        ad_ctx["backs"] += 1
        print(f"⚠️ 广告页停留过久，按返回第 {ad_ctx['backs']} 次")
        key_back()
        time.sleep(1.5)
        if ad_ctx["backs"] >= MAX_BACK_RETRY:
            print("⚠️ 返回无效，把主界面拉到最前面")
            return_home()
            ad_ctx["backs"] = 0
            time.sleep(4)
        ad_ctx["deadline"] = time.time() + AD_TIMEOUT
        return

    time.sleep(POLL_INTERVAL)


def handle_app(stats, app_ctx, act=None):
    """加速器自身界面：找"看广告免费加速"之类的入口点进去"""
    img = screenshot()
    if img is None:
        print("⚠️ 截图失败，检查 adb 连接")
        time.sleep(3)
        return
    items = run_ocr(img)

    stop = screen_has(items, STOP_KEYWORDS)
    if stop:
        print(f"🛑 检测到「{stop}」，今天的广告额度应该到顶了，脚本自动停止。")
        print("   " + stats.summary())
        sys.exit(0)

    reward = screen_has(items, REWARD_KEYWORDS)
    if reward:
        now = time.time()
        if now - app_ctx.get("reward_ts", 0) > 8:  # 同一个弹窗只计一次
            app_ctx["reward_ts"] = now
            stats.rewards += 1
            print(f"🎉 第 {stats.rewards} 次奖励到账：「{reward}」")

    clicked = try_click(img, APP_TARGETS, "app", "app", items, expected_act=act)
    if clicked:
        if "重试" in clicked or "加载失败" in clicked:
            stats.retry += 1
            print(f"· 广告加载失败，第 {stats.retry} 次点重试")
            if stats.retry > RETRY_GIVEUP:
                if stats.restarts < RETRY_RESTARTS:
                    stats.restarts += 1
                    stats.retry = 0
                    print(f"⚠️ 连续 {RETRY_GIVEUP} 次拉不到广告 → 重启 App 再试"
                          f"（第 {stats.restarts}/{RETRY_RESTARTS} 次）")
                    restart_app()
                    app_ctx["miss"] = 0
                    app_ctx["backs"] = 0
                    return
                print(f"🛑 重启了 {RETRY_RESTARTS} 次还是拉不到广告，先停下来。")
                print("   多半是广告库存暂时空了，过一阵子再跑。")
                print("   " + stats.summary())
                sys.exit(0)
        app_ctx["miss"] = 0
        app_ctx["backs"] = 0
        time.sleep(CLICK_COOLDOWN)
        return

    app_ctx["miss"] += 1
    print(f"· 没找到广告入口（连续 {app_ctx['miss']} 轮）")
    if app_ctx["miss"] >= APP_MISS_BACK and app_ctx["backs"] < MAX_BACK_RETRY:
        app_ctx["backs"] += 1
        app_ctx["miss"] = 0
        print(f"⚠️ 按一次返回，清理可能的残留弹窗（第 {app_ctx['backs']} 次）")
        key_back()
        time.sleep(1.5)
        return
    if app_ctx["backs"] >= MAX_BACK_RETRY:
        print("⚠️ 连续找不到入口，把主界面拉到最前面")
        return_home()
        app_ctx["backs"] = 0
        app_ctx["miss"] = 0
        time.sleep(5)
        return
    time.sleep(POLL_INTERVAL)


def handle_other(stats, ctx, pkg=None, cls=None, ad_ctx=None):
    """跑到别的 App / 浏览器 / 应用商店里了 → 退回到还开着的广告页继续看。
    不再直接切回主界面：那等于把这条广告扔掉，白丢奖励。"""
    ctx["other"] += 1
    t0 = time.time()
    print(f"⚠️ 当前在 {pkg}/{cls}，不在外星仔里 → 退回广告页（第 {ctx['other']} 次）")
    ok = back_to_ad()
    if ad_ctx is not None:
        # 在别人 App 里耽误的时间不算"停留在广告页"，从 30 秒里扣掉
        away = time.time() - t0
        ad_ctx["away"] = ad_ctx.get("away", 0.0) + away
    if ok:
        ctx["other"] = 0
        if ad_ctx is not None and ad_ctx.get("in_ad"):
            ad_ctx["deadline"] = max(ad_ctx.get("deadline", 0), time.time() + 3)
        return
    ctx["other"] = 0
    if ad_ctx is not None and ad_ctx.get("in_ad"):
        print("⚠️ 广告被顶掉了、退不回去，先回主界面重新拉一个")
        ad_ctx["in_ad"] = False
    return_home()
    time.sleep(2)


# ----------------------------- 模式 -----------------------------

def mode_probe(times=1):
    print("🔍 probe 模式：只识别，不点击")
    ensure_awake()
    for i in range(times):
        if i:
            time.sleep(2)
        pkg, cls = top_activity()
        print(f"\n--- 第 {i + 1}/{times} 次 ---  前台: {pkg}/{cls}  "
              f"{'(广告页)' if is_ad_activity(cls) else ''}")
        img = screenshot()
        if img is None:
            print("⚠️ 截图失败")
            continue
        h, w = img.shape[:2]
        items = run_ocr(img)
        if not items:
            print("⚠️ 一条文字都没识别到：多半是手机息屏/还在锁屏，点亮解锁后再跑")
        print(f"屏幕 {w}x{h}，识别到 {len(items)} 条：")
        for text, score, cx, cy, box in items:
            print(f"   {score:.3f}  ({int(cx)},{int(cy)})  "
                  f"{cx / w * 100:5.1f}% {cy / h * 100:5.1f}%   {text}")
        os.makedirs(DEBUG_DIR, exist_ok=True)
        p = os.path.join(DEBUG_DIR, f"probe_{datetime.now():%Y%m%d_%H%M%S}.png")
        if imwrite_u(p, img):
            print(f"   截图已存: {p}")


def mode_ocr(path):
    if not os.path.exists(path):
        print(f"❌ 文件不存在: {path}")
        return
    img = imread_u(path)
    if img is None:
        print("❌ 图片读不出来")
        return
    h, w = img.shape[:2]
    print(f"图片 {w}x{h}")
    for text, score, cx, cy, box in run_ocr(img):
        print(f"   {score:.3f}  ({int(cx)},{int(cy)})  {cx / w * 100:5.1f}% {cy / h * 100:5.1f}%   {text}")


def mode_loop(max_ads=0, max_rounds=0):
    print("🚀 外星仔加速器 自动看广告 启动")
    print(f"   包名: {PACKAGE}")
    print(f"   广告界面判定关键词: {len(AD_ACTIVITY_KEYWORDS)} 个")
    print(f"   调试图目录: {DEBUG_DIR}")
    print(f"   上限: {'不限' if max_ads <= 0 else str(max_ads) + ' 个广告'}")
    if DRY_RUN:
        print("   ⚠️ 试运行模式：只打印、不点击")
    if max_rounds:
        print(f"   试运行轮数: {max_rounds}")
    print("   按 Ctrl+C 停止\n")

    stats = Stats()
    ad_ctx = {"deadline": 0.0, "backs": 0, "in_ad": False, "cd_seen": False, "x_i": 0}
    app_ctx = {"miss": 0, "backs": 0, "reward_ts": 0.0}
    other_ctx = {"other": 0}
    round_i = 0

    if not adb_ok(["get-state"]):
        print("❌ adb 连不上手机，请确认：①数据线插好 ②手机已开 USB 调试 ③已点允许")
        return
    ensure_awake()
    launch_app()
    time.sleep(4)

    while True:
        try:
            round_i += 1
            if max_rounds and round_i > max_rounds:
                print(f"\n✅ 试运行 {max_rounds} 轮结束。")
                print("   " + stats.summary())
                return
            if round_i % 5 == 0:      # 每隔几轮检查一下有没有息屏
                ensure_awake()

            pkg, cls = top_activity(retry=3)

            if pkg is None:
                print("· 读不到前台界面（多半是页面切换的瞬间），稍等")
                time.sleep(1.5)
                continue

            # 已经看够设定数量了：确认广告结束、回到加速器界面之后才收工，
            # 不然会多点一次"看广告领时长"，把手机晾在广告页上
            if (max_ads > 0 and stats.ads_started >= max_ads and pkg == PACKAGE
                    and not is_ad_activity(cls)):
                print(f"\n✅ 已达到设定上限 {max_ads} 个广告，正常结束。")
                print("   " + stats.summary())
                return

            # 系统界面：通知栏、锁屏
            if pkg == "":
                if "NotificationShade" in (cls or "") or "StatusBar" in (cls or ""):
                    print("· 通知栏被下拉了，收起")
                    if not DRY_RUN:
                        adb_ok(["shell", "cmd", "statusbar", "collapse"])
                    time.sleep(1)
                elif "Keyguard" in (cls or ""):
                    print("🔒 手机在锁屏，请在手机上解锁（脚本会一直等）")
                    adb_ok(["shell", "input", "keyevent", "82"])
                    time.sleep(3)
                else:
                    print(f"· 当前是系统界面({cls})，按返回")
                    key_back()
                    time.sleep(1.5)
                continue

            if is_ad_activity(cls):
                if not ad_ctx["in_ad"]:
                    ad_ctx["in_ad"] = True
                    ad_ctx["start"] = time.time()      # 硬性 30 秒退出的计时起点
                    ad_ctx["force_backs"] = 0
                    ad_ctx["deadline"] = time.time() + AD_TIMEOUT
                    ad_ctx["backs"] = 0
                    ad_ctx["cd_seen"] = False
                    ad_ctx["cd_end_at"] = None              # 倒计时预计结束的时刻
                    ad_ctx["x_i"] = 0                       # 右上角 X 的尝试进度
                    ad_ctx["away"] = 0.0                    # 被拉去别的 App 的时间
                    stats.ads_started += 1
                    stats.retry = 0                 # 广告能拉起来，说明重试次数清零
                    stats.restarts = 0              # 重启确实有效，重启计数也清零
                    print(f"\n▶ 第 {stats.ads_started} 个广告开始: {cls.split('.')[-1]}")
                handle_ad(stats, ad_ctx, act=(pkg, cls))
                continue

            if pkg == PACKAGE:
                # 只有真的回到加速器界面，才算这个广告结束了
                ad_ctx["in_ad"] = False
                other_ctx["other"] = 0
                app_ctx["cls"] = cls
                handle_app(stats, app_ctx, act=(pkg, cls))
                continue

            # 跑到别的地方（应用商店/浏览器/支付宝）：不算广告结束，退回广告页接着看
            handle_other(stats, other_ctx, pkg, cls, ad_ctx=ad_ctx)

        except KeyboardInterrupt:
            print("\n\n⏹ 已手动停止")
            print("   " + stats.summary())
            return
        except Exception as e:
            print(f"⚠️ 出错: {e}")
            time.sleep(3)


def main():
    global DRY_RUN
    args = sys.argv[1:]
    mode = (args[0].lower() if args else "loop")

    if mode != "ocr":
        setup_log_file()

    if mode == "probe":
        n = int(args[1]) if len(args) > 1 and args[1].isdigit() else 1
        mode_probe(n)
    elif mode == "ocr":
        if len(args) < 2:
            print("用法: python etalien_auto.py ocr 图片路径.png")
            return
        mode_ocr(args[1])
    elif mode == "dry":
        # 试运行：只打印本来要点哪里，不真的点
        DRY_RUN = True
        n = int(args[1]) if len(args) > 1 and args[1].isdigit() else 10
        mode_loop(0, n)
    elif mode == "loop":
        n = int(args[1]) if len(args) > 1 and args[1].isdigit() else 0
        mode_loop(n)
    elif mode in ("-h", "--help", "help"):
        print(__doc__)
    else:
        print(f"未知参数: {mode}\n")
        print(__doc__)


if __name__ == "__main__":
    try:
        main()
    except ModuleNotFoundError:
        print(OCR_LOCK_HINT)
