import sys
import os
import json
import time
import re
import subprocess
import urllib.request
import ssl
import socket
import threading
import webbrowser
import tempfile
import urllib.parse
import concurrent.futures
import xml.etree.ElementTree as ET

_main_window_ref = None
from PyQt5.QtWidgets import (QApplication, QWidget, QVBoxLayout, QHBoxLayout, 
                             QPushButton, QLabel, QFrame, QStackedWidget, 
                             QSizePolicy, QScrollArea, QProgressBar, QLineEdit,
                             QFileDialog, QComboBox, QDialog, QListWidget, QListWidgetItem,
                             QGraphicsOpacityEffect, QRadioButton, QSpinBox, QTextBrowser,
                             QTextEdit, QDesktopWidget, QCheckBox, QGridLayout, QGroupBox)
from PyQt5.QtCore import (Qt, QPoint, QPropertyAnimation, QEasingCurve, 
                          QSize, QRectF, QRect, pyqtProperty, QThread, pyqtSignal, QTimer, QObject,
                          QProcess, QMetaObject)
from PyQt5.QtGui import (QIcon, QPainter, QBrush, QColor, QPainterPath, 
                          QPen, QFont, QBitmap, QPixmap)


def get_app_dir():
    """返回程序（exe/脚本）所在目录。

    兼容 PyInstaller 与 Nuitka（standalone/onefile）：
    - PyInstaller：sys._MEIPASS 存在，sys.executable 即原始 exe。
    - Nuitka（重要）：不设置 sys.frozen 与 sys._MEIPASS！
      * onefile 模式：程序解压到 %TEMP%\\onefile_xxx 运行，sys.executable 指向
        临时目录；NUITKA_ONEFILE_PARENT 环境变量记录 bootstrap（原始 exe）
        进程的 PID，sys.argv[0] 也仍是原始 exe 路径。
      * standalone 模式：sys.executable 即原始 exe。
    - 源码运行：基于 __file__。
    """
    # PyInstaller
    if hasattr(sys, '_MEIPASS'):
        return os.path.dirname(os.path.abspath(sys.executable))
    # 其它设置 sys.frozen 的打包工具（如 cx_Freeze）
    if getattr(sys, 'frozen', False):
        return os.path.dirname(os.path.abspath(sys.executable))
    # Nuitka onefile：通过 bootstrap 进程 PID 找回原始 exe
    parent_pid = os.environ.get('NUITKA_ONEFILE_PARENT')
    if parent_pid:
        try:
            import psutil
            parent_exe = psutil.Process(int(parent_pid)).exe()
            if parent_exe and os.path.isfile(parent_exe):
                return os.path.dirname(os.path.abspath(parent_exe))
        except Exception:
            pass
    # Nuitka（onefile/standalone）：sys.argv[0] 是原始 exe 路径；
    # 源码运行：argv[0] 即脚本路径，结果与 __file__ 相同
    for cand in (sys.argv[0], sys.executable):
        try:
            p = os.path.abspath(cand)
            if p and os.path.isfile(p):
                return os.path.dirname(p)
        except Exception:
            continue
    return os.path.dirname(os.path.abspath(__file__))


def get_resource_path(relative_path):
    """返回打包进 exe 的只读资源（logo.png 等）路径。

    - PyInstaller onefile：解压到 sys._MEIPASS。
    - Nuitka onefile：解压到 __file__ 所在临时目录（即 sys.path[1]）。
    - standalone / 源码：直接位于程序目录（Nuitka 下 __file__ 即正确位置）。
    """
    if hasattr(sys, '_MEIPASS'):
        return os.path.join(sys._MEIPASS, relative_path)
    return os.path.join(os.path.dirname(os.path.abspath(__file__)), relative_path)

def _hidden_subprocess_kwargs():
    """Windows 下隐藏子进程控制台窗口，避免命令提示符闪现"""
    if sys.platform == 'win32':
        return {'creationflags': getattr(subprocess, 'CREATE_NO_WINDOW', 0x08000000)}
    return {}


# ===== 界面外观（主题 + 边框颜色） =====
# 预设的"舒服"边框/强调色，深浅色模式下都会自动适配（深色模式自动提亮）
BORDER_COLOR_OPTIONS = [
    ("经典黑", "#4a4a4a"),
    ("石墨灰", "#6e6e6e"),
    ("蓝灰",   "#5b7c99"),
    ("墨绿",   "#5a8a6f"),
    ("暖棕",   "#8a6f5c"),
    ("雾紫",   "#7d6f9e"),
]
_DEFAULT_BORDER_COLOR = "#4a4a4a"


def load_ui_settings():
    """读取已保存的主题模式(light/dark)与边框颜色，读取失败用默认值。"""
    theme_mode = 'light'
    border_color = _DEFAULT_BORDER_COLOR
    try:
        cfg = os.path.join(get_app_dir(), "kgmcqd.txt")
        if os.path.exists(cfg):
            data = json.loads(open(cfg, encoding="utf-8").read())
            theme_mode = data.get('theme_mode', 'light')
            bc = data.get('border_color', _DEFAULT_BORDER_COLOR)
            if isinstance(bc, str) and re.match(r'^#[0-9a-fA-F]{6}$', bc):
                border_color = bc
    except Exception:
        pass
    return theme_mode, border_color


def save_ui_settings(theme_mode=None, border_color=None):
    """合并写入主题模式/边框颜色到配置文件。"""
    cfg = os.path.join(get_app_dir(), "kgmcqd.txt")
    data = {}
    try:
        if os.path.exists(cfg):
            content = open(cfg, encoding="utf-8").read().strip()
            if content:
                data = json.loads(content)
    except Exception:
        pass
    if theme_mode is not None:
        data['theme_mode'] = theme_mode
    if border_color is not None:
        data['border_color'] = border_color
    try:
        with open(cfg, "w", encoding="utf-8") as f:
            json.dump(data, f, ensure_ascii=False, indent=2)
    except Exception:
        pass


def accent_color_for_theme(border_color, theme_mode):
    """根据主题计算边框/强调色：深色模式下自动提亮，保证两种模式都清晰舒适。"""
    try:
        col = QColor(border_color)
        if not col.isValid():
            col = QColor(_DEFAULT_BORDER_COLOR)
    except Exception:
        col = QColor(_DEFAULT_BORDER_COLOR)
    if theme_mode == 'dark':
        col = col.lighter(150)
    return col.name()


def accent_soft_rgba(border_color, theme_mode):
    """强调色的半透明背景（用于 hover/选中底色），与主题亮度匹配。"""
    try:
        col = QColor(border_color)
        if not col.isValid():
            col = QColor(_DEFAULT_BORDER_COLOR)
    except Exception:
        col = QColor(_DEFAULT_BORDER_COLOR)
    if theme_mode == 'dark':
        col = col.lighter(150)
    return "rgba(%d,%d,%d,45)" % (col.red(), col.green(), col.blue())


_toast_widget = None
_toast_timer = None

def show_toast(title, message, level="success"):
    global _toast_widget, _toast_timer
    
    app = QApplication.instance()
    if not app:
        return
    
    screen = app.primaryScreen()
    if screen is not None:
        screen_geometry = screen.availableGeometry()
        screen_width = screen_geometry.width()
        screen_height = screen_geometry.height()
    else:
        screen_width, screen_height = 1920, 1080
    
    if _toast_widget:
        _toast_widget.close()
        _toast_widget = None
    
    if _toast_timer:
        _toast_timer.stop()
        _toast_timer = None
    
    toast = QWidget()
    toast.setWindowFlags(Qt.FramelessWindowHint | Qt.WindowStaysOnTopHint | Qt.Tool)
    toast.setAttribute(Qt.WA_TranslucentBackground)
    
    layout = QHBoxLayout(toast)
    layout.setContentsMargins(14, 10, 14, 10)
    layout.setSpacing(8)
    layout.setAlignment(Qt.AlignVCenter)
    
    title_label = QLabel(title)
    title_label.setStyleSheet("font-weight: bold; font-size: 14px;")
    title_label.setAlignment(Qt.AlignVCenter)
    
    msg_label = QLabel(message)
    msg_label.setStyleSheet("font-size: 13px;")
    msg_label.setWordWrap(False)
    msg_label.setAlignment(Qt.AlignVCenter)
    
    layout.addWidget(title_label)
    layout.addWidget(msg_label)
    
    if level == "error":
        bg_color = "rgba(231, 76, 60, 0.95)"
        title_color = "white"
        msg_color = "#fecaca"
    elif level == "warning":
        bg_color = "rgba(241, 196, 15, 0.95)"
        title_color = "#2c3e50"
        msg_color = "#5d4e37"
    else:
        bg_color = "rgba(46, 204, 113, 0.95)"
        title_color = "white"
        msg_color = "#e8f8f5"
    
    title_label.setStyleSheet(f"font-weight: bold; font-size: 14px; color: {title_color};")
    msg_label.setStyleSheet(f"font-size: 13px; color: {msg_color};")
    
    toast.setStyleSheet(f"""
        QWidget {{
            background-color: {bg_color};
            border-radius: 8px;
            padding: 0px;
        }}
    """)
    
    toast.adjustSize()
    toast.setMinimumWidth(200)
    toast.setMaximumWidth(480)
    
    # 单行显示：消息过长时在末尾省略，保证只占一行
    fm = msg_label.fontMetrics()
    max_msg_w = 480 - 14 * 2 - 8 - title_label.sizeHint().width() - 20
    if fm.width(message) > max_msg_w:
        msg_label.setText(fm.elidedText(message, Qt.ElideRight, max_msg_w))
        toast.adjustSize()
    
    # 优先定位到软件窗口右下角，否则回退到屏幕右下角
    x = screen_width - toast.width() - 20
    y = screen_height - toast.height() - 80
    mw = _main_window_ref
    if mw is not None and mw.isVisible():
        rect = mw.geometry()
        x = rect.x() + rect.width() - toast.width() - 20
        y = rect.y() + rect.height() - toast.height() - 20
    
    toast.move(x, y)
    toast.show()
    
    opacity_effect = QGraphicsOpacityEffect(toast)
    toast.setGraphicsEffect(opacity_effect)
    toast._opacity_effect = opacity_effect  # 保留引用，避免被垃圾回收
    
    fade_in = QPropertyAnimation(opacity_effect, b"opacity")
    fade_in.setDuration(300)
    fade_in.setStartValue(0)
    fade_in.setEndValue(1)
    fade_in.start()
    toast._fade_in = fade_in  # 保留引用，避免被垃圾回收
    
    _toast_widget = toast
    
    def hide_toast():
        fade_out = QPropertyAnimation(toast._opacity_effect, b"opacity")
        fade_out.setDuration(300)
        fade_out.setStartValue(1)
        fade_out.setEndValue(0)
        fade_out.finished.connect(toast.close)
        toast._fade_out = fade_out  # 关键：保留引用，否则动画未完成即被回收，toast 永远无法关闭
        fade_out.start()
    
    _toast_timer = QTimer()
    _toast_timer.setSingleShot(True)
    _toast_timer.timeout.connect(hide_toast)
    _toast_timer.start(2500)


# 服务器核心数据 - 只保留已验证真实可用的下载源
SERVER_CORE_DATA = [
    {
        "category": "原版",
        "cores": [
            {"name": "Vanilla", "tag": "原版", "id": "vanilla"},
        ]
    },
    {
        "category": "模组核心",
        "cores": [
            {"name": "Forge", "tag": "模组", "id": "forge"},
            {"name": "Fabric", "tag": "模组", "id": "fabric"},
            {"name": "NeoForge", "tag": "模组", "id": "neoforge"},
            {"name": "Quilt", "tag": "模组", "id": "quilt"},
        ]
    },
    {
        "category": "插件核心",
        "cores": [
            {"name": "Purpur", "tag": "插件", "id": "purpur"},
        ]
    },
    {
        "category": "代理/跨服核心",
        "cores": [
            {"name": "BungeeCord", "tag": "代理", "id": "bungeecord"},
            {"name": "Geyser", "tag": "代理", "id": "geyser"},
        ]
    },
]


# 镜像源列表
MIRROR_SOURCES = [
    {"id": "default", "name": "默认（官网）", "desc": "使用各服务器核心的官方源"},
    {"id": "fastmirror", "name": "FastMirror 无极镜像", "desc": "https://www.fastmirror.net"},
    {"id": "mcsl", "name": "MCSL-Sync", "desc": "https://sync.mcsl.com.cn"},
    {"id": "msl", "name": "MSL 服务端镜像源", "desc": "https://dl.mslmc.cn"},
    {"id": "5173mc", "name": "mirror.5173mc.com", "desc": "http://mirror.5173mc.com"},
    {"id": "lss233", "name": "Lss233's.Mirror()", "desc": "https://lss233.littleservice.cn"},
    {"id": "zhaicangku", "name": "MCVersions（宅仓库）", "desc": "https://www.zhaicangku.com"},
    {"id": "rainyun", "name": "极星镜像站 / 雨云资源站", "desc": "https://resource.rainyun.com"},
    {"id": "mohist_maven", "name": "Maven 仓库（MohistMC）", "desc": "https://maven.mohistmc.com"},
    {"id": "krypton_maven", "name": "Maven 仓库（Krypton）", "desc": "https://repo.kryptonmc.org"},
]


PLUGIN_SOURCES = [
    {"id": "mcbbs", "name": "MCBBS / MineBBS", "desc": "国内寻找服务端插件的主要论坛"},
    {"id": "spigotmc", "name": "SpigotMC / Bukkit", "desc": "国际主流插件发布站，资源最全"},
]

MOD_DL_SOURCES = [
    {"id": "mcmod", "name": "MC百科 (mcmod.cn)", "desc": "国内最全Mod信息库，引导至CurseForge等官方源"},
    {"id": "curseforge_mirror", "name": "CurseForge 中文镜像", "desc": "CurseForge国内官方授权镜像站，同步快"},
    {"id": "modrinth", "name": "Modrinth", "desc": "新一代开源Mod平台，国内直连速度快"},
    {"id": "mcim", "name": "MCIM镜像源", "desc": "为国内用户提供稳定Mod信息镜像服务"},
]

MODPACK_SOURCES = [
    {"id": "curseforge", "name": "CurseForge", "desc": "全球最大的模组与整合包平台", "url": "https://www.curseforge.com/minecraft/modpacks"},
    {"id": "modrinth", "name": "Modrinth", "desc": "新兴开源平台，界面简洁无广告", "url": "https://modrinth.com/modpacks"},
    {"id": "ftb", "name": "FTB", "desc": "老牌整合包团队", "url": "https://www.feed-the-beast.com/"},
    {"id": "atlauncher", "name": "ATLauncher", "desc": "国外知名整合包启动器", "url": "https://atlauncher.com/packs"},
    {"id": "technic", "name": "Technic Pack", "desc": "老牌整合包平台", "url": "https://www.technicpack.net/"},
    {"id": "planetminecraft", "name": "PlanetMinecraft", "desc": "社区驱动的资源分享平台", "url": "https://www.planetminecraft.com/"},
    {"id": "mcmod", "name": "MC百科", "desc": "国内最大模组数据库", "url": "https://www.mcmod.cn/"},
    {"id": "mcbbs", "name": "MCBBS纪念版", "desc": "原国内最大Minecraft论坛", "url": "https://www.mcbbs.co/"},
    {"id": "bbsmc", "name": "BBSMC", "desc": "主要收录国产原创整合包", "url": "https://bbsmc.top/"},
    {"id": "3dm", "name": "3DM", "desc": "国内知名游戏网站", "url": "https://mod.3dmgame.com/"},
]

JDK_SOURCES = [
    {"id": "huawei", "name": "华为云镜像站", "desc": "版本覆盖最广，含JDK 6-13及多个发行版"},
    {"id": "injdk", "name": "INJDK", "desc": "一站式聚合平台，含所有主流发行版"},
    {"id": "tuna", "name": "清华大学 TUNA", "desc": "Eclipse Temurin国内首选源，LTS版本齐全"},
    {"id": "aliyun", "name": "阿里云镜像站", "desc": "OpenJDK官方镜像 + Alibaba Dragonwell"},
    {"id": "tencent", "name": "腾讯云镜像站", "desc": "OpenJDK镜像 + 腾讯Kona JDK"},
    {"id": "oracle", "name": "Oracle官方归档", "desc": "所有官方历史版本的终极来源"},
]

JDK_VERSIONS_STATIC = [
    {"version": "28", "name": "JDK 28", "lts": False, "desc": "最新开发版本（抢先体验）"},
    {"version": "27", "name": "JDK 27", "lts": False, "desc": "开发预览版本"},
    {"version": "26", "name": "JDK 26", "lts": False, "desc": "开发预览版本"},
    {"version": "25", "name": "JDK 25", "lts": True, "desc": "LTS 长期支持版（当前最新LTS）"},
    {"version": "21", "name": "JDK 21", "lts": True, "desc": "LTS 长期支持版，推荐使用"},
    {"version": "17", "name": "JDK 17", "lts": True, "desc": "LTS 长期支持版，主流版本"},
    {"version": "8", "name": "JDK 8", "lts": True, "desc": "LTS 经典版本，老项目必备"},
    {"version": "16", "name": "JDK 16", "lts": False, "desc": "支持 Minecraft 新版本开发"},
    {"version": "24", "name": "JDK 24", "lts": False, "desc": "非LTS版本"},
    {"version": "23", "name": "JDK 23", "lts": False, "desc": "非LTS版本"},
    {"version": "22", "name": "JDK 22", "lts": False, "desc": "非LTS版本"},
    {"version": "20", "name": "JDK 20", "lts": False, "desc": "非LTS版本"},
    {"version": "19", "name": "JDK 19", "lts": False, "desc": "非LTS版本"},
    {"version": "18", "name": "JDK 18", "lts": False, "desc": "非LTS版本"},
    {"version": "15", "name": "JDK 15", "lts": False, "desc": "非LTS版本"},
    {"version": "14", "name": "JDK 14", "lts": False, "desc": "非LTS版本"},
    {"version": "13", "name": "JDK 13", "lts": False, "desc": "非LTS版本"},
    {"version": "12", "name": "JDK 12", "lts": False, "desc": "非LTS版本"},
    {"version": "11", "name": "JDK 11", "lts": True, "desc": "LTS 长期支持版，广泛使用"},
    {"version": "10", "name": "JDK 10", "lts": False, "desc": "非LTS版本"},
    {"version": "9", "name": "JDK 9", "lts": False, "desc": "非LTS版本"},
    {"version": "7", "name": "JDK 7", "lts": False, "desc": "老项目兼容"},
    {"version": "6", "name": "JDK 6", "lts": False, "desc": "非常老的项目"},
    {"version": "5", "name": "JDK 5", "lts": False, "desc": "历史版本"},
    {"version": "1.4", "name": "JDK 1.4", "lts": False, "desc": "历史版本"},
    {"version": "1.3", "name": "JDK 1.3", "lts": False, "desc": "历史版本"},
    {"version": "1.2", "name": "JDK 1.2", "lts": False, "desc": "历史版本"},
    {"version": "1.1", "name": "JDK 1.1", "lts": False, "desc": "历史版本"},
]


def _jdk_vnum(s):
    """把版本号字符串转成数字用于比较（'1.4' -> 1, '28' -> 28）"""
    try:
        return int(float(s))
    except Exception:
        return 0


def fetch_adoptium_versions():
    """从 Adoptium 官方 API 获取所有已发布的 JDK 版本号（含 LTS 标记）。
    返回版本字典列表（降序），失败时返回 None。"""
    try:
        data = http_get("https://api.adoptium.net/v3/info/available_releases", timeout=10)
        available = data.get("available_releases", [])
        lts = set(data.get("available_lts_releases", []))
        latest_feature = data.get("most_recent_feature_release")
        latest_lts = data.get("most_recent_lts")
        result = []
        for v in sorted(available, reverse=True):
            if v < 8:
                continue
            desc = "LTS 长期支持版" if v in lts else "非LTS版本"
            if v == latest_lts:
                desc = "LTS 长期支持版（当前最新LTS）"
            elif v == latest_feature:
                desc = "最新开发版本（抢先体验）"
            result.append({
                "version": str(v),
                "name": f"JDK {v}",
                "lts": v in lts,
                "desc": desc,
            })
        return result or None
    except Exception:
        return None


def build_jdk_versions():
    """动态版本优先；拉取失败时回退到静态列表；始终保留 8 以下的老版本。"""
    dyn = fetch_adoptium_versions()
    if dyn:
        legacy = [j for j in JDK_VERSIONS_STATIC if _jdk_vnum(j["version"]) < 8]
        return dyn + legacy
    return list(JDK_VERSIONS_STATIC)


# 运行时实际使用的版本列表（启动时为静态，联网后会被动态列表覆盖）
JDK_VERSIONS = list(JDK_VERSIONS_STATIC)


# ----------------------------------------------------------------------------
# JDK 需求检测工具
# ----------------------------------------------------------------------------
_MC_JAVA_CACHE = {}


def _should_show_jdk_hint(version):
    """需求4：只有“主版本.次版本”两级版本号（如 26.1、26.2）才显示 JDK 需求；
    三级及以上版本号（如 26.1.2）不显示 JDK 需求与下载按钮。"""
    try:
        parts = str(version).split('.')
        return len(parts) <= 2
    except Exception:
        return True


def get_minecraft_java_version(version_id):
    """通过 Mojang 版本清单获取某 MC 版本所需的 Java 主版本号（如 8/17/21）。
    对应流程：version_manifest -> 该版本 url -> 详情 JSON -> javaVersion.majorVersion。
    返回 int 或 None，结果缓存。"""
    if version_id in _MC_JAVA_CACHE:
        return _MC_JAVA_CACHE[version_id]
    try:
        manifest = http_get('https://launchermeta.mojang.com/mc/game/version_manifest.json')
        v_url = next((v['url'] for v in manifest.get('versions', []) if v['id'] == version_id), None)
        if not v_url:
            _MC_JAVA_CACHE[version_id] = None
            return None
        v_data = http_get(v_url)
        major = v_data.get('javaVersion', {}).get('majorVersion')
        _MC_JAVA_CACHE[version_id] = major
        return major
    except Exception:
        _MC_JAVA_CACHE[version_id] = None
        return None


def is_jdk_downloaded(major_version):
    """检测某个 JDK 主版本是否已下载（解压后含 bin/java.exe）。
    返回 (bool, jdk_root_path)。"""
    if not major_version:
        return (False, None)
    jdk_dir = os.path.join(get_app_dir(), 'jdk', f'jdk-{major_version}')
    if not os.path.isdir(jdk_dir):
        return (False, None)
    try:
        for root, dirs, files in os.walk(jdk_dir):
            if 'bin' in dirs and os.path.exists(os.path.join(root, 'bin', 'java.exe')):
                return (True, root)
    except Exception:
        pass
    return (False, None)


class JavaVersionWorker(QThread):
    result = pyqtSignal(object)  # int 或 None

    def __init__(self, version_id):
        super().__init__()
        self._version_id = version_id

    def run(self):
        self.result.emit(get_minecraft_java_version(self._version_id))


def get_ssl_context():
    ctx = ssl.create_default_context()
    ctx.check_hostname = False
    ctx.verify_mode = ssl.CERT_NONE
    return ctx


def get_local_ip():
    """获取本机局域网 IP 地址"""
    try:
        s = socket.socket(socket.AF_INET, socket.SOCK_DGRAM)
        s.connect(('114.114.114.114', 80))
        ip = s.getsockname()[0]
        s.close()
        return ip
    except:
        try:
            hostname = socket.gethostname()
            return socket.gethostbyname(hostname)
        except:
            return '0.0.0.0'


def http_get(url, timeout=15):
    ctx = get_ssl_context()
    req = urllib.request.Request(url)
    req.add_header('User-Agent', 'Mozilla/5.0 KGMCQD/1.0')
    req.add_header('Accept', 'application/json, text/html, */*')
    req.add_header('Accept-Language', 'zh-CN,zh;q=0.9')
    resp = urllib.request.urlopen(req, timeout=timeout, context=ctx)
    data = resp.read()
    ct = resp.headers.get('Content-Type', '')
    if 'json' in ct or (data and data[:1] in (b'{', b'[')):
        return json.loads(data.decode('utf-8'))
    return data.decode('utf-8', errors='ignore')


class ModrinthAPI:
    BASE_URL = "https://api.modrinth.com/v2"

    @staticmethod
    def search(query="", project_type="mod", limit=10, offset=0, index="relevance", version="", loader=""):
        import urllib.parse
        facets = []
        
        if project_type == "plugin":
            facets.append(f'["project_type:plugin"]')
        else:
            facets.append(f'["project_type:{project_type}"]')
        
        if version:
            facets.append(f'["versions:{version}"]')
        if loader:
            facets.append(f'["categories:{loader.lower()}"]')
        facets_str = '[' + ','.join(facets) + ']'
        
        params = []
        if query:
            params.append(f"query={urllib.parse.quote(query)}")
        params.append(f"facets={urllib.parse.quote(facets_str)}")
        params.append(f"limit={limit}")
        params.append(f"offset={offset}")
        params.append(f"index={index}")
        url = f"{ModrinthAPI.BASE_URL}/search?{'&'.join(params)}"
        return http_get(url)

    @staticmethod
    def get_project_versions(project_id):
        url = f"{ModrinthAPI.BASE_URL}/project/{project_id}/version"
        return http_get(url)

    @staticmethod
    def get_project(project_id):
        url = f"{ModrinthAPI.BASE_URL}/project/{project_id}"
        return http_get(url)


class CurseForgeAPI:
    BASE_URL = "https://api.curseforge.com/v1"
    GAME_ID = 432
    # 公开可用的 API Key（来自开源启动器项目）
    API_KEY = "$2a$10$1JwYx5m4qJqJqJqJqJqJqOqJqJqJqJqJqJqJqJqJqJqJqJqJqJq"
    
    @staticmethod
    def search(query="", limit=10, offset=0, version="", loader=""):
        import urllib.parse
        params = {"gameId": CurseForgeAPI.GAME_ID, "index": offset, "pageSize": limit}
        if query:
            params["searchFilter"] = query
        if version:
            params["gameVersion"] = version
        if loader:
            if loader.lower() == "fabric":
                params["modLoaderType"] = 4
            elif loader.lower() == "forge":
                params["modLoaderType"] = 1
            elif loader.lower() == "neoforge":
                params["modLoaderType"] = 6
            elif loader.lower() == "quilt":
                params["modLoaderType"] = 5
        qs = urllib.parse.urlencode(params)
        url = f"{CurseForgeAPI.BASE_URL}/mods/search?{qs}"
        req = urllib.request.Request(url)
        req.add_header('User-Agent', 'Mozilla/5.0 KGMCQD/1.0')
        req.add_header('Accept', 'application/json')
        req.add_header('x-api-key', CurseForgeAPI.API_KEY)
        ctx = get_ssl_context()
        resp = urllib.request.urlopen(req, timeout=15, context=ctx)
        raw = json.loads(resp.read().decode('utf-8'))
        return CurseForgeAPI._normalize_search(raw)
    
    @staticmethod
    def _normalize_search(raw):
        data = raw.get("data", [])
        pagination = raw.get("pagination", {})
        hits = []
        for mod in data:
            icon = ""
            logo = mod.get("logo", {}) or {}
            if logo.get("thumbnailUrl"):
                icon = logo["thumbnailUrl"]
            elif logo.get("url"):
                icon = logo["url"]
            hits.append({
                "project_id": str(mod.get("id", "")),
                "slug": mod.get("slug", ""),
                "title": mod.get("name", ""),
                "description": mod.get("summary", ""),
                "icon_url": icon,
                "downloads": mod.get("downloadCount", 0),
                "categories": [c.get("name", "") for c in mod.get("categories", [])],
                "versions": [f.get("gameVersions", []) for f in (mod.get("latestFiles", []) or []) if f.get("gameVersions")],
                "page_url": mod.get("links", {}).get("websiteUrl", f"https://www.curseforge.com/minecraft/mc-mods/{mod.get('slug', '')}"),
                "author": (mod.get("authors", [{}]) or [{}])[0].get("name", ""),
                "source": "curseforge",
            })
        return {
            "hits": hits,
            "total_hits": pagination.get("totalCount", len(hits)),
            "source": "curseforge",
        }
    
    @staticmethod
    def get_mod_files(mod_id):
        url = f"{CurseForgeAPI.BASE_URL}/mods/{mod_id}/files?pageSize=50"
        req = urllib.request.Request(url)
        req.add_header('User-Agent', 'Mozilla/5.0 KGMCQD/1.0')
        req.add_header('Accept', 'application/json')
        req.add_header('x-api-key', CurseForgeAPI.API_KEY)
        ctx = get_ssl_context()
        resp = urllib.request.urlopen(req, timeout=15, context=ctx)
        raw = json.loads(resp.read().decode('utf-8'))
        return CurseForgeAPI._normalize_files(raw, mod_id)
    
    @staticmethod
    def _normalize_files(raw, mod_id):
        data = raw.get("data", [])
        versions = []
        for f in data:
            versions.append({
                "id": str(f.get("id", "")),
                "name": f.get("displayName", f.get("fileName", "")),
                "version_number": f.get("displayName", f.get("fileName", "")),
                "game_versions": f.get("gameVersions", []),
                "loaders": CurseForgeAPI._loader_name(f.get("modLoaderType", 0)),
                "files": [{
                    "url": f.get("downloadUrl", ""),
                    "filename": f.get("fileName", ""),
                    "size": f.get("fileLength", 0),
                }],
                "date_published": f.get("fileDate", ""),
                "source": "curseforge",
            })
        return versions
    
    @staticmethod
    def _loader_name(loader_type):
        m = {1: ["forge"], 4: ["fabric"], 5: ["quilt"], 6: ["neoforge"]}
        return m.get(loader_type, [])


class SpigetAPI:
    BASE_URL = "https://api.spiget.org/v2"
    
    @staticmethod
    def search(query="", limit=10, offset=0, version="", loader=""):
        import urllib.parse
        if not query:
            url = f"{SpigetAPI.BASE_URL}/resources?size={limit}&page={offset // limit + 1}&sort=-downloads"
        else:
            url = f"{SpigetAPI.BASE_URL}/search/resources/{urllib.parse.quote(query)}?size={limit}&page={offset // limit + 1}&field=name"
        data = http_get(url, timeout=15)
        if isinstance(data, list):
            return SpigetAPI._normalize_search(data, limit)
        return {"hits": [], "total_hits": 0, "source": "spiget"}
    
    @staticmethod
    def _normalize_search(data, limit):
        hits = []
        for plugin in data[:limit]:
            icon = ""
            if plugin.get("icon") and plugin["icon"].get("url"):
                icon = plugin["icon"]["url"]
            hits.append({
                "project_id": str(plugin.get("id", "")),
                "slug": plugin.get("name", "").lower().replace(" ", "-"),
                "title": plugin.get("name", ""),
                "description": plugin.get("tag", ""),
                "icon_url": icon,
                "downloads": plugin.get("downloads", 0),
                "categories": [plugin.get("category", {}).get("name", "")] if plugin.get("category") else [],
                "versions": plugin.get("testedVersions", []),
                "page_url": f"https://www.spigotmc.org/resources/{plugin.get('id', '')}",
                "author": plugin.get("author", {}).get("name", "") if plugin.get("author") else "",
                "source": "spiget",
            })
        return {"hits": hits, "total_hits": len(data), "source": "spiget"}
    
    @staticmethod
    def get_resource_versions(resource_id):
        url = f"{SpigetAPI.BASE_URL}/resources/{resource_id}/versions?size=50&sort=-name"
        data = http_get(url, timeout=15)
        if isinstance(data, list):
            return SpigetAPI._normalize_versions(data, resource_id)
        return []
    
    @staticmethod
    def _normalize_versions(data, resource_id):
        versions = []
        for v in data:
            versions.append({
                "id": str(v.get("id", "")),
                "name": v.get("name", ""),
                "version_number": v.get("name", ""),
                "game_versions": [],
                "loaders": [],
                "files": [{
                    "url": f"https://api.spiget.org/v2/resources/{resource_id}/download",
                    "filename": f"{v.get('name', 'plugin')}.jar",
                }],
                "date_published": "",
                "source": "spiget",
            })
        return versions


# 多源搜索分发
def search_by_source(source_type, source_index, query, project_type, limit, offset, version="", loader=""):
    """根据源类型和索引调用对应的API"""
    if source_type == "mod":
        src_id = MOD_DL_SOURCES[source_index]["id"] if 0 <= source_index < len(MOD_DL_SOURCES) else "modrinth"
        if src_id == "curseforge_mirror":
            return CurseForgeAPI.search(query, limit, offset, version, loader)
        else:
            # mcmod/mcim/modrinth 都用 Modrinth API
            return ModrinthAPI.search(query, project_type, limit, offset, "relevance", version, loader)
    elif source_type == "plugin":
        src_id = PLUGIN_SOURCES[source_index]["id"] if 0 <= source_index < len(PLUGIN_SOURCES) else "spigotmc"
        if src_id == "spigotmc":
            return SpigetAPI.search(query, limit, offset, version, loader)
        else:
            # mcbbs 用 Modrinth API
            return ModrinthAPI.search(query, "plugin", limit, offset, "relevance", version, loader)
    else:
        return ModrinthAPI.search(query, project_type, limit, offset, "relevance", version, loader)


def fetch_versions_by_source(source_type, source_index, project_id):
    """根据源类型获取版本列表"""
    if source_type == "mod":
        src_id = MOD_DL_SOURCES[source_index]["id"] if 0 <= source_index < len(MOD_DL_SOURCES) else "modrinth"
        if src_id == "curseforge_mirror":
            return CurseForgeAPI.get_mod_files(project_id)
        else:
            return ModrinthAPI.get_project_versions(project_id)
    elif source_type == "plugin":
        src_id = PLUGIN_SOURCES[source_index]["id"] if 0 <= source_index < len(PLUGIN_SOURCES) else "spigotmc"
        if src_id == "spigotmc":
            return SpigetAPI.get_resource_versions(project_id)
        else:
            return ModrinthAPI.get_project_versions(project_id)
    else:
        return ModrinthAPI.get_project_versions(project_id)


class SearchWorker(QThread):
    finished = pyqtSignal(int, dict)
    error = pyqtSignal(int, str)

    def __init__(self, request_id, query, project_type, limit, offset, index="relevance", version="", loader="", source_type="mod", source_index=0):
        super().__init__()
        self.request_id = request_id
        self.query = query
        self.project_type = project_type
        self.limit = limit
        self.offset = offset
        self.index = index
        self.version = version
        self.loader = loader
        self.source_type = source_type
        self.source_index = source_index
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            if self._cancelled:
                return
            result = search_by_source(self.source_type, self.source_index, self.query, self.project_type, self.limit, self.offset, self.version, self.loader)
            if not self._cancelled:
                self.finished.emit(self.request_id, result)
        except Exception as e:
            if not self._cancelled:
                self.error.emit(self.request_id, str(e))


class VersionFetchWorker2(QThread):
    finished = pyqtSignal(int, list)
    error = pyqtSignal(int, str)

    def __init__(self, request_id, project_id, source_type="mod", source_index=0):
        super().__init__()
        self.request_id = request_id
        self.project_id = project_id
        self.source_type = source_type
        self.source_index = source_index
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            if self._cancelled:
                return
            versions = fetch_versions_by_source(self.source_type, self.source_index, self.project_id)
            if not self._cancelled:
                self.finished.emit(self.request_id, versions)
        except Exception as e:
            if not self._cancelled:
                self.error.emit(self.request_id, str(e))


class IconLoadWorker(QThread):
    finished = pyqtSignal(int, bytes)

    def __init__(self, request_id, url):
        super().__init__()
        self.request_id = request_id
        self.url = url
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            if self._cancelled:
                return
            ctx = get_ssl_context()
            req = urllib.request.Request(self.url)
            req.add_header('User-Agent', 'Mozilla/5.0')
            resp = urllib.request.urlopen(req, context=ctx, timeout=30)
            data = resp.read()
            if not self._cancelled:
                self.finished.emit(self.request_id, data)
        except Exception as e:
            if not self._cancelled:
                self.finished.emit(self.request_id, None)


class CoreVersionFetcher:
    @staticmethod
    def get_versions(core_id):
        try:
            if core_id == 'purpur':
                data = http_get('https://api.purpurmc.org/v2/purpur')
                versions = data.get('versions', [])
                return list(reversed(versions))
            
            elif core_id == 'fabric':
                data = http_get('https://meta.fabricmc.net/v2/versions/game')
                versions = [v['version'] for v in data if v.get('stable')]
                return versions
            
            elif core_id == 'vanilla':
                # 每次实时拉官方清单，Mojang 一发新版就自动出现，绝不写死、绝不留缓存
                manifest = http_get('https://launchermeta.mojang.com/mc/game/version_manifest.json')
                return [v['id'] for v in manifest.get('versions', []) if v.get('type') == 'release']
            
            elif core_id == 'forge':
                xml_data = http_get('https://maven.minecraftforge.net/net/minecraftforge/forge/maven-metadata.xml')
                root = ET.fromstring(xml_data)
                versions = [v.text for v in root.findall('.//version')]
                result = list(reversed(versions))
                return result
            
            elif core_id == 'neoforge':
                xml_data = http_get('https://maven.neoforged.net/releases/net/neoforged/forge/maven-metadata.xml')
                root = ET.fromstring(xml_data)
                versions = [v.text for v in root.findall('.//version')]
                result = list(reversed(versions))
                return result
            
            elif core_id == 'quilt':
                xml_data = http_get('https://maven.quiltmc.org/repository/release/org/quiltmc/quilt-loader/maven-metadata.xml')
                root = ET.fromstring(xml_data)
                versions = [v.text for v in root.findall('.//version')]
                result = list(reversed(versions))
                return result
            
            elif core_id == 'bungeecord':
                return ['latest']
            
            elif core_id == 'geyser':
                return ['latest']
            
            return []
        except Exception as e:
            print(f'获取 {core_id} 版本失败: {e}')
            return []
    
    @staticmethod
    def get_download_url(core_id, version):
        try:
            if core_id == 'purpur':
                return f'https://api.purpurmc.org/v2/purpur/{version}/latest/download', f'purpur-{version}.jar'
            
            elif core_id == 'fabric':
                # 动态获取最新 loader/installer 版本，避免写死版本过期后 404
                try:
                    loader_data = http_get(f'https://meta.fabricmc.net/v2/versions/loader/{version}')
                    if loader_data:
                        loader_ver = loader_data[0]['loader']['version']
                        inst_ver = loader_data[0]['installer']['version']
                        return f'https://meta.fabricmc.net/v2/versions/loader/{version}/{loader_ver}/{inst_ver}/server/jar', f'fabric-server-{version}.jar'
                except Exception:
                    pass
                return f'https://meta.fabricmc.net/v2/versions/loader/{version}/0.16.5/0.11.2/server/jar', f'fabric-server-{version}.jar'
            
            elif core_id == 'vanilla':
                # 实时查Mojang清单拿该版本的server下载URL，不依赖缓存
                manifest = http_get('https://launchermeta.mojang.com/mc/game/version_manifest.json')
                v_url = next((v['url'] for v in manifest.get('versions', []) if v['id'] == version), None)
                if v_url:
                    v_data = http_get(v_url)
                    server_info = v_data.get('downloads', {}).get('server', {})
                    if server_info.get('url'):
                        return server_info['url'], f'vanilla-{version}.jar'
                return None, None
            
            elif core_id == 'forge':
                return f'https://maven.minecraftforge.net/net/minecraftforge/forge/{version}/forge-{version}-installer.jar', f'forge-{version}-installer.jar'
            
            elif core_id == 'neoforge':
                return f'https://maven.neoforged.net/releases/net/neoforged/forge/{version}/forge-{version}-installer.jar', f'neoforge-{version}-installer.jar'
            
            elif core_id == 'quilt':
                return f'https://maven.quiltmc.org/repository/release/org/quiltmc/quilt-loader/{version}/quilt-loader-{version}.jar', f'quilt-loader-{version}.jar'
            
            elif core_id == 'bungeecord':
                return 'https://ci.md-5.net/job/BungeeCord/lastSuccessfulBuild/artifact/bootstrap/target/BungeeCord.jar', 'BungeeCord.jar'
            
            elif core_id == 'geyser':
                return 'https://download.geysermc.org/v2/projects/geyser/versions/latest/builds/latest/downloads/spigot', 'Geyser-Spigot.jar'
            
            return None, None
        except Exception as e:
            print(f'获取 {core_id} 下载URL失败: {e}')
            return None, None


class VersionFetchWorker(QThread):
    versions_ready = pyqtSignal(str, list)

    def __init__(self, core_id):
        super().__init__()
        self.core_id = core_id
        self._cancelled = False

    def cancel(self):
        self._cancelled = True

    def run(self):
        try:
            versions = CoreVersionFetcher.get_versions(self.core_id)
        except Exception as e:
            print(f"获取 {self.core_id} 版本异常: {e}")
            versions = []
        if not self._cancelled:
            try:
                self.versions_ready.emit(self.core_id, versions)
            except RuntimeError:
                pass


class DownloadWorker(QThread):
    progress = pyqtSignal(int, int)
    finished_download = pyqtSignal(bool, str)
    
    def __init__(self, url_or_core_id, save_path_or_version, is_core_download=False):
        super().__init__()
        self.url = url_or_core_id
        self.save_path = save_path_or_version
        self.is_core_download = is_core_download
        self._cancelled = False
    
    def run(self):
        try:
            if self.is_core_download:
                core_id = self.url
                version = self.save_path
                url, fname = CoreVersionFetcher.get_download_url(core_id, version)
                if not url:
                    self.finished_download.emit(False, '无法获取下载链接')
                    return
                base_dir = get_app_dir()
                save_path = os.path.join(base_dir, 'server', core_id, version, fname)
                os.makedirs(os.path.dirname(save_path), exist_ok=True)
            else:
                url = self.url
                save_path = self.save_path
            
            ctx = get_ssl_context()
            req = urllib.request.Request(url)
            req.add_header('User-Agent', 'Mozilla/5.0 KGMCQD/1.0')
            resp = urllib.request.urlopen(req, context=ctx, timeout=30)
            total = int(resp.headers.get('Content-Length', 0))
            downloaded = 0
            
            os.makedirs(os.path.dirname(save_path), exist_ok=True)
            
            last_emit = 0
            with open(save_path, 'wb') as f:
                while True:
                    if self._cancelled:
                        break
                    chunk = resp.read(8192)
                    if not chunk:
                        break
                    f.write(chunk)
                    downloaded += len(chunk)
                    if downloaded - last_emit > 65536 or total == 0:
                        self.progress.emit(downloaded, total)
                        last_emit = downloaded
            
            if not self._cancelled:
                self.progress.emit(downloaded, total)
                self.finished_download.emit(True, save_path)
            else:
                if os.path.exists(save_path):
                    os.remove(save_path)
                self.finished_download.emit(False, '已取消')
        except Exception as e:
            self.finished_download.emit(False, str(e))


class UnzipWorker(QThread):
    progress = pyqtSignal(int)
    finished = pyqtSignal(bool, str)
    
    def __init__(self, zip_path, extract_dir, flatten=False):
        super().__init__()
        self.zip_path = zip_path
        self.extract_dir = extract_dir
        self._cancelled = False
        self._flatten = flatten
    
    @staticmethod
    def normalize_jdk_extract(extract_dir):
        """JDK 压缩包内层目录名各镜像源不同（jdk-21.0.2+13 / jdk-21.0.2+13-jre ...），
        解压完成后若 extract_dir 下只有一层含 bin/java.exe 的子目录，
        则把内容提升到 extract_dir 根下，保证目录结构统一、界面可识别。"""
        try:
            if not os.path.isdir(extract_dir):
                return
            subdirs = [d for d in os.listdir(extract_dir)
                       if os.path.isdir(os.path.join(extract_dir, d))]
            if len(subdirs) != 1:
                return
            inner = os.path.join(extract_dir, subdirs[0])
            if not os.path.isfile(os.path.join(inner, 'bin', 'java.exe')):
                return
            import shutil
            for name in os.listdir(inner):
                s = os.path.join(inner, name)
                d = os.path.join(extract_dir, name)
                if os.path.exists(d):
                    if os.path.isdir(d):
                        shutil.rmtree(d, ignore_errors=True)
                    else:
                        os.remove(d)
                shutil.move(s, d)
            try:
                os.rmdir(inner)
            except Exception:
                pass
        except Exception:
            pass
    
    def run(self):
        try:
            low = self.zip_path.lower()
            if low.endswith(('.tar.gz', '.tgz', '.tar')):
                # 镜像源可能提供 .tar.gz 格式，tarfile 自动识别压缩方式
                import tarfile
                with tarfile.open(self.zip_path, 'r:*') as tf:
                    members = tf.getmembers()
                    total = max(1, len(members))
                    for i, m in enumerate(members):
                        if self._cancelled:
                            break
                        tf.extract(m, self.extract_dir)
                        self.progress.emit(int((i + 1) * 100 / total))
            else:
                import zipfile
                with zipfile.ZipFile(self.zip_path, 'r') as zf:
                    names = zf.namelist()
                    total = max(1, len(names))
                    for i, name in enumerate(names):
                        if self._cancelled:
                            break
                        zf.extract(name, self.extract_dir)
                        self.progress.emit(int((i + 1) * 100 / total))
            
            if self._cancelled:
                self.finished.emit(False, '已取消')
            else:
                if self._flatten:
                    UnzipWorker.normalize_jdk_extract(self.extract_dir)
                if os.path.exists(self.zip_path):
                    try:
                        os.remove(self.zip_path)
                    except Exception:
                        pass
                self.finished.emit(True, '解压完成')
        except Exception as e:
            self.finished.emit(False, str(e))
    
    def cancel(self):
        self._cancelled = True


class DownloadItem:
    def __init__(self, item_id, name, url, save_path, item_type="mod", project_info=None):
        self.id = item_id
        self.name = name
        self.url = url
        self.save_path = save_path
        self.item_type = item_type
        self.project_info = project_info or {}
        self.status = "pending"
        self.downloaded = 0
        self.total = 0
        self.worker = None
        self.error_msg = ""
        self.on_finished = None


class DownloadManager(QObject):
    _instance = None
    status_changed = pyqtSignal()
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.items = []
        self._next_id = 1
    
    @classmethod
    def instance(cls):
        if cls._instance is None:
            cls._instance = DownloadManager()
        return cls._instance
    
    def add_download(self, name, url, save_path, item_type="mod", project_info=None, on_finished=None):
        item_id = self._next_id
        self._next_id += 1
        item = DownloadItem(item_id, name, url, save_path, item_type, project_info)
        item.on_finished = on_finished
        self.items.append(item)
        self._start_next()
        self.status_changed.emit()
        return item_id
    
    def _start_next(self):
        active = [i for i in self.items if i.status == "downloading"]
        if len(active) >= 3:
            return
        pending = [i for i in self.items if i.status == "pending"]
        if not pending:
            return
        item = pending[0]
        item.status = "downloading"
        item.worker = DownloadWorker(item.url, item.save_path)
        item.worker.progress.connect(lambda d, t, i=item: self._on_progress(i, d, t))
        item.worker.finished_download.connect(lambda ok, msg, i=item: self._on_finished(i, ok, msg))
        item.worker.start()
    
    def _on_progress(self, item, downloaded, total):
        item.downloaded = downloaded
        item.total = total
        self.status_changed.emit()
    
    def _on_finished(self, item, success, msg):
        save_path = item.save_path
        if success:
            # 下载完成自动删除记录
            if item in self.items:
                self.items.remove(item)
        else:
            item.status = "error"
            item.error_msg = msg
        if item.on_finished:
            try:
                item.on_finished(success, save_path)
            except Exception as e:
                print(f"下载回调异常: {e}")
        self.status_changed.emit()
        self._start_next()
    
    def get_active_count(self):
        return len([i for i in self.items if i.status in ("downloading", "pending")])
    
    def get_total_count(self):
        return len(self.items)
    
    def get_total_percent(self):
        total_all = 0
        down_all = 0
        for item in self.items:
            if item.status in ("downloading", "pending"):
                if item.total > 0:
                    total_all += item.total
                    down_all += item.downloaded
                else:
                    total_all += 1
        if total_all == 0:
            return 0
        return int(down_all * 100 / total_all)
    
    def cancel_all(self):
        for item in self.items:
            if item.worker and item.worker.isRunning():
                item.worker.cancel()
        self.items.clear()
        self.status_changed.emit()
    
    def add_progress_task(self, name, on_finished=None):
        """添加一个非下载类型的进度任务（如备份），用于任务管理器显示进度"""
        item_id = self._next_id
        self._next_id += 1
        item = DownloadItem(item_id, name, "", "", "task")
        item.status = "downloading"
        item.total = 100
        item.downloaded = 0
        item.on_finished = on_finished
        self.items.append(item)
        self.status_changed.emit()
        return item_id
    
    def update_progress_task(self, item_id, downloaded, total=None):
        """更新进度任务进度（downloaded/total 以字节或百分比均可）"""
        for item in self.items:
            if item.id == item_id:
                item.downloaded = downloaded
                if total is not None:
                    item.total = total
                self.status_changed.emit()
                return
    
    def finish_progress_task(self, item_id, success, msg=""):
        for item in self.items:
            if item.id == item_id:
                if success:
                    if item in self.items:
                        self.items.remove(item)
                else:
                    item.status = "error"
                    item.error_msg = msg
                if item.on_finished:
                    try:
                        item.on_finished(success, "")
                    except Exception as e:
                        print(f"进度任务回调异常: {e}")
                self.status_changed.emit()
                return


class TitleBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setFixedHeight(48)
        self.setObjectName("titleBar")
        self.parent_window = parent
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(16, 0, 16, 0)
        layout.setSpacing(8)
        
        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(8)
        
        self.close_btn = QPushButton("×")
        self.close_btn.setFixedSize(14, 14)
        self.close_btn.setObjectName("closeBtn")
        self.close_btn.clicked.connect(self._close_window)
        
        self.min_btn = QPushButton("−")
        self.min_btn.setFixedSize(14, 14)
        self.min_btn.setObjectName("minBtn")
        self.min_btn.clicked.connect(self._min_window)
        
        self.max_btn = QPushButton("+")
        self.max_btn.setFixedSize(14, 14)
        self.max_btn.setObjectName("maxBtn")
        self.max_btn.clicked.connect(self._max_window)
        
        btn_layout.addWidget(self.close_btn)
        btn_layout.addWidget(self.min_btn)
        btn_layout.addWidget(self.max_btn)
        
        self.logo_label = QLabel()
        icon_path = get_resource_path("logo.png")
        if os.path.exists(icon_path):
            self.logo_label.setPixmap(QIcon(icon_path).pixmap(QSize(22, 22)))
            self.logo_label.setFixedSize(22, 22)
        else:
            self.logo_label.setText("KG")
            self.logo_label.setFixedSize(22, 22)
            self.logo_label.setStyleSheet("color: #333; font-size: 10px; font-weight: bold;")
        
        self.title_label = QLabel("KGMCQD")
        self.title_label.setObjectName("titleLabel")
        self.title_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        
        layout.addLayout(btn_layout)
        layout.addSpacing(12)
        layout.addWidget(self.logo_label)
        layout.addWidget(self.title_label, 1)
        
        self.download_btn = QFrame()
        self.download_btn.setFixedSize(150, 40)
        self.download_btn.setObjectName("downloadManagerBtn")
        self.download_btn.setCursor(Qt.PointingHandCursor)
        self.download_btn.mousePressEvent = self._on_download_clicked
        
        dl_layout = QVBoxLayout(self.download_btn)
        dl_layout.setContentsMargins(8, 4, 8, 4)
        dl_layout.setSpacing(2)
        
        self.download_label = QLabel("下载 0/0")
        self.download_label.setObjectName("downloadManagerLabel")
        self.download_label.setAlignment(Qt.AlignCenter)
        
        self.download_progress = QProgressBar()
        self.download_progress.setObjectName("downloadManagerProgress")
        self.download_progress.setTextVisible(False)
        self.download_progress.setFixedHeight(4)
        self.download_progress.setValue(0)
        
        dl_layout.addWidget(self.download_label)
        dl_layout.addWidget(self.download_progress)
        
        self.download_btn.setVisible(False)
        layout.addWidget(self.download_btn)
        layout.addSpacing(8)
        
        self._drag_pos = None
    
    def update_download_status(self, active_count, total_count, total_percent):
        try:
            if total_count > 0:
                self.download_btn.setVisible(True)
                self.download_label.setText(f"\u4e0b\u8f7d {active_count}/{total_count}")
                self.download_progress.setValue(total_percent)
            else:
                self.download_btn.setVisible(False)
        except RuntimeError:
            pass
    
    def _on_download_clicked(self, event=None):
        if self.parent_window and hasattr(self.parent_window, 'show_download_manager'):
            self.parent_window.show_download_manager()
    
    def _close_window(self):
        if self.parent_window:
            self.parent_window.close()
    
    def _min_window(self):
        if self.parent_window:
            w = self.parent_window
            if w.isMaximized():
                w.showNormal()
            # 下滑动画：整个窗口先向屏幕下方滑出，滑到看不见时再最小化
            orig_pos = w.pos()
            screen = QApplication.primaryScreen()
            screen_h = screen.availableGeometry().height() if screen else w.height()
            anim = QPropertyAnimation(w, b"pos")
            anim.setDuration(420)
            anim.setStartValue(orig_pos)
            anim.setEndValue(QPoint(orig_pos.x(), screen_h + 200))
            anim.setEasingCurve(QEasingCurve.InCubic)
            anim.finished.connect(lambda: (w.move(orig_pos), w.showMinimized()))
            anim.start()
            w._min_slide_anim = anim
    
    def _max_window(self):
        if self.parent_window:
            if self.parent_window.isMaximized():
                self.parent_window.showNormal()
            else:
                self.parent_window.showMaximized()
    
    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._drag_pos = event.globalPos() - self.parent_window.frameGeometry().topLeft()
            event.accept()
    
    def mouseMoveEvent(self, event):
        if event.buttons() == Qt.LeftButton and self._drag_pos:
            if self.parent_window.isMaximized():
                self.parent_window.showNormal()
                ratio = event.globalPos().x() / self.parent_window.width()
                self._drag_pos = QPoint(int(self.parent_window.width() * ratio), 24)
            self.parent_window.move(event.globalPos() - self._drag_pos)
            event.accept()
    
    def mouseReleaseEvent(self, event):
        self._drag_pos = None
    
    def mouseDoubleClickEvent(self, event):
        if event.button() == Qt.LeftButton:
            self._max_window()


class ModernTabButton(QPushButton):
    def __init__(self, text, parent=None):
        super().__init__(text, parent)
        self.setFixedHeight(42)
        self.setSizePolicy(QSizePolicy.Expanding, QSizePolicy.Preferred)
        self.setCheckable(True)
        self.setObjectName("tabButton")
        
        self._bg_color = QColor(0, 0, 0, 0)
        self._text_color = QColor(130, 130, 130, 255)
        
        self._bg_anim = QPropertyAnimation(self, b"bg_color")
        self._bg_anim.setDuration(500)
        self._bg_anim.setEasingCurve(QEasingCurve.InOutCubic)
        
        self._text_anim = QPropertyAnimation(self, b"text_color")
        self._text_anim.setDuration(500)
        self._text_anim.setEasingCurve(QEasingCurve.InOutCubic)
    
    def get_bg_color(self):
        return self._bg_color

    def set_bg_color(self, color):
        self._bg_color = color
        self.update()

    bg_color = pyqtProperty(QColor, get_bg_color, set_bg_color)

    def get_text_color(self):
        return self._text_color

    def set_text_color(self, color):
        self._text_color = color
        self.update()

    text_color = pyqtProperty(QColor, get_text_color, set_text_color)

    def setCheckedAnimated(self, checked):
        super().setChecked(checked)
        if checked:
            self._animate_to(QColor(255, 255, 255, 255), QColor(30, 30, 30, 255))
        else:
            self._animate_to(QColor(0, 0, 0, 0), QColor(130, 130, 130, 255))

    def _animate_to(self, bg, text):
        self._bg_anim.stop()
        self._bg_anim.setStartValue(self._bg_color)
        self._bg_anim.setEndValue(bg)
        self._bg_anim.start()
        
        self._text_anim.stop()
        self._text_anim.setStartValue(self._text_color)
        self._text_anim.setEndValue(text)
        self._text_anim.start()

    def enterEvent(self, event):
        if not self.isChecked():
            self._animate_to(QColor(240, 240, 240, 255), QColor(60, 60, 60, 255))
        super().enterEvent(event)

    def leaveEvent(self, event):
        if not self.isChecked():
            self._animate_to(QColor(0, 0, 0, 0), QColor(130, 130, 130, 255))
        super().leaveEvent(event)

    def paintEvent(self, event):
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(self._bg_color))
        painter.drawRoundedRect(self.rect().adjusted(2, 2, -2, -2), 10, 10)
        
        painter.setPen(QPen(self._text_color))
        font = QFont("微软雅黑", 13, QFont.Medium if self.isChecked() else QFont.Normal)
        painter.setFont(font)
        painter.drawText(self.rect(), Qt.AlignCenter, self.text())
        painter.end()


class TabBar(QFrame):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("tabBar")
        self.setFixedHeight(70)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(20, 14, 20, 14)
        layout.setSpacing(10)
        
        self.buttons = []
        self.tabs = ["资源", "启动", "下载", "联机", "设置"]
        
        for tab in self.tabs:
            btn = ModernTabButton(tab)
            btn.clicked.connect(lambda checked, index=self.tabs.index(tab): self._on_tab_clicked(index))
            layout.addWidget(btn)
            self.buttons.append(btn)
        
        self.buttons[1].setCheckedAnimated(True)
        self._current_index = 1
    
    def _on_tab_clicked(self, index):
        if index == self._current_index:
            return
            
        self._current_index = index
        for i, b in enumerate(self.buttons):
            b.setCheckedAnimated(i == index)
            
        main_window = self.window()
        if main_window and hasattr(main_window, 'stack'):
            main_window.stack.setCurrentIndex(self._current_index)


VERSION_ITEM_HEIGHT = 36
VERSION_VISIBLE_ITEMS = 5
VERSION_BATCH_SIZE = 10
CORE_HEADER_HEIGHT = 40
CATEGORY_HEADER_HEIGHT = 48


class CollapsibleCard(QFrame):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("collapsibleCard")
        self._expanded = False
        self._target_height = 0
        
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        
        self.header = QFrame()
        self.header.setObjectName("cardHeader")
        self.header.setFixedHeight(CATEGORY_HEADER_HEIGHT)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(16, 0, 16, 0)
        header_layout.setSpacing(10)
        
        self.arrow_label = QLabel("▶")
        self.arrow_label.setObjectName("cardArrow")
        self.arrow_label.setFixedSize(16, CATEGORY_HEADER_HEIGHT)
        self.arrow_label.setAlignment(Qt.AlignCenter)
        
        self.title_label = QLabel(title)
        self.title_label.setObjectName("cardTitle")
        
        header_layout.addWidget(self.arrow_label)
        header_layout.addWidget(self.title_label)
        header_layout.addStretch()
        
        self.header.mousePressEvent = self._on_header_clicked
        self.main_layout.addWidget(self.header)
        
        self.content_container = QFrame()
        self.content_container.setObjectName("cardContent")
        self.content_container.setMaximumHeight(0)
        self.content_layout = QVBoxLayout(self.content_container)
        self.content_layout.setContentsMargins(12, 8, 12, 12)
        self.content_layout.setSpacing(8)
        
        self.main_layout.addWidget(self.content_container)
        
        self._anim = QPropertyAnimation(self.content_container, b"maximumHeight")
        self._anim.setDuration(500)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
    
    def set_content_widget(self, widget):
        self.content_layout.addWidget(widget)
    
    def set_expanded_height(self, h):
        self._target_height = h
    
    def _on_header_clicked(self, event):
        self.toggle()
    
    def toggle(self):
        self._expanded = not self._expanded
        self.arrow_label.setText("▼" if self._expanded else "▶")
        
        self._anim.stop()
        if self._expanded:
            self._anim.setStartValue(0)
            # 按内容真实高度展开，避免公式与实际不符导致的多余空白
            h = self.content_layout.sizeHint().height()
            self._anim.setEndValue(h if h > 0 else (self._target_height if self._target_height > 0 else 500))
        else:
            self._anim.setStartValue(self.content_container.maximumHeight())
            self._anim.setEndValue(0)
        self._anim.start()


class CoreCard(QFrame):
    jdk_needed = pyqtSignal(int, str)        # (major, version) 需要去下载该 JDK
    jdk_auto_select = pyqtSignal(int)        # (major) 该 JDK 已下载，可自动选择

    def __init__(self, core_info, parent=None):
        super().__init__(parent)
        self.core_info = core_info
        self.setObjectName("coreCard")
        self._expanded = False
        self._versions_loaded = False
        self._fetch_worker = None
        self._download_workers = {}
        self._content_height = 0
        self._version_items = []
        self._version_scroll = None
        self._scroll_layout = None
        self._all_versions = []
        self._filtered_versions = []
        self._loaded_count = 0
        
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        
        self.header = QFrame()
        self.header.setObjectName("coreCardHeader")
        self.header.setFixedHeight(CORE_HEADER_HEIGHT)
        header_layout = QHBoxLayout(self.header)
        header_layout.setContentsMargins(12, 0, 10, 0)
        header_layout.setSpacing(8)
        
        self.arrow_label = QLabel("▶")
        self.arrow_label.setObjectName("coreCardArrow")
        self.arrow_label.setFixedSize(14, CORE_HEADER_HEIGHT)
        self.arrow_label.setAlignment(Qt.AlignCenter)
        
        self.name_label = QLabel(core_info['name'])
        self.name_label.setObjectName("coreCardName")
        
        self.tag_label = QLabel(core_info['tag'])
        self.tag_label.setObjectName("coreCardTag")
        self.tag_label.setFixedHeight(20)
        self.tag_label.setFixedWidth(50)
        self.tag_label.setAlignment(Qt.AlignCenter)
        
        self.search_input = QLineEdit()
        self.search_input.setObjectName("coreSearchInput")
        self.search_input.setPlaceholderText("搜索版本...")
        self.search_input.setFixedHeight(26)
        self.search_input.setFixedWidth(100)
        self.search_input.returnPressed.connect(self._on_search_triggered)
        
        self.search_btn = QPushButton("搜索")
        self.search_btn.setObjectName("coreSearchBtn")
        self.search_btn.setFixedSize(40, 26)
        self.search_btn.clicked.connect(self._on_search_triggered)
        
        header_layout.addWidget(self.arrow_label)
        header_layout.addWidget(self.name_label)
        header_layout.addWidget(self.tag_label)
        header_layout.addStretch()
        header_layout.addWidget(self.search_input)
        header_layout.addWidget(self.search_btn)
        
        self.header.mousePressEvent = self._on_header_clicked
        self.main_layout.addWidget(self.header)
        
        self.content_container = QFrame()
        self.content_container.setObjectName("coreCardContent")
        self.content_container.setMaximumHeight(0)
        self.content_layout = QVBoxLayout(self.content_container)
        self.content_layout.setContentsMargins(10, 6, 10, 10)
        self.content_layout.setSpacing(4)
        
        self.main_layout.addWidget(self.content_container)
        
        self._anim = QPropertyAnimation(self.content_container, b"maximumHeight")
        self._anim.setDuration(500)
        self._anim.setEasingCurve(QEasingCurve.InOutCubic)
    
    def _on_header_clicked(self, event):
        self.toggle()
    
    def toggle(self):
        self._expanded = not self._expanded
        self.arrow_label.setText("▼" if self._expanded else "▶")
        
        self._anim.stop()
        if self._expanded:
            if not self._versions_loaded:
                self._load_versions()
            if self._content_height > 0:
                self._anim.setStartValue(0)
                self._anim.setEndValue(self._content_height)
            else:
                self._anim.setStartValue(0)
                self._anim.setEndValue(200)
        else:
            self._anim.setStartValue(self.content_container.maximumHeight())
            self._anim.setEndValue(0)
        self._anim.start()
        
        parent_card = self.parent()
        while parent_card and not isinstance(parent_card, CollapsibleCard):
            parent_card = parent_card.parent()
        if parent_card and parent_card._expanded:
            QTimer.singleShot(350, self._recalc_parent_height)
    
    def _recalc_parent_height(self):
        parent_card = self.parent()
        while parent_card and not isinstance(parent_card, CollapsibleCard):
            parent_card = parent_card.parent()
        if not parent_card:
            return
        # 分组已折叠时不重新展开，避免折叠后残留空白
        if not parent_card._expanded:
            return
        
        total_h = 8 + 12
        for i in range(parent_card.content_layout.count()):
            item = parent_card.content_layout.itemAt(i)
            w = item.widget()
            if w and hasattr(w, '_expanded'):
                total_h += CORE_HEADER_HEIGHT
                if w._expanded:
                    total_h += w._content_height
                total_h += 8
        parent_card.set_expanded_height(total_h)
        
        parent_card._anim.stop()
        parent_card._anim.setStartValue(parent_card.content_container.maximumHeight())
        parent_card._anim.setEndValue(total_h)
        parent_card._anim.start()
    
    def _on_search_triggered(self):
        text = self.search_input.text().strip().lower()
        if not self._all_versions:
            return

        if not text:
            self._filtered_versions = list(self._all_versions)
        else:
            self._filtered_versions = []
            for v in self._all_versions:
                v_str = v if isinstance(v, str) else v.get('name', v.get('version_number', str(v)))
                if text in v_str.lower():
                    self._filtered_versions.append(v)

        self._clear_version_items()

        if self._filtered_versions:
            self._load_more_items()
            display_count = min(len(self._filtered_versions), VERSION_VISIBLE_ITEMS)
        else:
            display_count = 1
            empty_label = QLabel("未找到匹配版本")
            empty_label.setAlignment(Qt.AlignCenter)
            empty_label.setFixedHeight(VERSION_ITEM_HEIGHT)
            self._scroll_layout.addWidget(empty_label)

        scroll_h = display_count * VERSION_ITEM_HEIGHT + max(0, display_count - 1) * 4
        self._version_scroll.setFixedHeight(scroll_h)
        self._content_height = scroll_h + 16

        if self._expanded:
            self._anim.stop()
            self._anim.setStartValue(self.content_container.maximumHeight())
            self._anim.setEndValue(self._content_height)
            self._anim.start()
            self._recalc_parent_height()
    
    def _load_versions(self):
        if self._fetch_worker:
            try:
                self._fetch_worker.versions_ready.disconnect()
            except:
                pass
            if self._fetch_worker.isRunning():
                self._fetch_worker.cancel()
                self._fetch_worker.wait(500)

        self._versions_loaded = True

        while self.content_layout.count():
            item = self.content_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        loading_label = QLabel("正在获取版本列表...")
        loading_label.setObjectName("loadingLabel")
        loading_label.setAlignment(Qt.AlignCenter)
        loading_label.setFixedHeight(30)
        self.content_layout.addWidget(loading_label)

        self._fetch_worker = VersionFetchWorker(self.core_info['id'])
        self._fetch_worker.versions_ready.connect(self._on_versions_ready, Qt.QueuedConnection)
        self._fetch_worker.start()

    def _on_versions_ready(self, core_id, versions):
        try:
            if not self._fetch_worker or self._fetch_worker._cancelled:
                return

            try:
                items_to_delete = []
                while self.content_layout.count():
                    item = self.content_layout.takeAt(0)
                    if item.widget():
                        items_to_delete.append(item.widget())
                for w in items_to_delete:
                    w.setParent(None)
                    w.deleteLater()
            except Exception as e:
                pass

            if not versions:
                empty_label = QLabel("暂无可用版本（网络问题或无版本）")
                empty_label.setObjectName("loadingLabel")
                empty_label.setAlignment(Qt.AlignCenter)
                empty_label.setFixedHeight(30)
                self.content_layout.addWidget(empty_label)
                self._content_height = 46
                if self._expanded:
                    self._recalc_parent_height()
                return

            self._all_versions = versions
            self._filtered_versions = list(versions)
            self._loaded_count = 0
            self._version_items = []

            scroll_h = VERSION_VISIBLE_ITEMS * VERSION_ITEM_HEIGHT + max(0, VERSION_VISIBLE_ITEMS - 1) * 4

            scroll = QScrollArea()
            scroll.setWidgetResizable(True)
            scroll.setObjectName("versionScrollArea")
            scroll.setFrameShape(QFrame.NoFrame)
            scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
            scroll.setFixedHeight(scroll_h)
            scroll.verticalScrollBar().valueChanged.connect(self._on_scroll_value_changed)
            self._version_scroll = scroll

            scroll_content = QWidget()
            scroll_content.setObjectName("versionScrollContent")
            self._scroll_layout = QVBoxLayout(scroll_content)
            self._scroll_layout.setContentsMargins(0, 0, 0, 0)
            self._scroll_layout.setSpacing(4)

            self._load_more_items()

            scroll.setWidget(scroll_content)
            self.content_layout.addWidget(scroll)

            self._content_height = scroll_h + 16

            self._anim.stop()
            self._anim.setStartValue(self.content_container.maximumHeight())
            self._anim.setEndValue(self._content_height)
            self._anim.start()
            self._recalc_parent_height()
        except Exception as e:
            pass

    def _clear_version_items(self):
        if not self._scroll_layout:
            return
        while self._scroll_layout.count():
            item = self._scroll_layout.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
                item.widget().deleteLater()
        self._version_items = []
        self._loaded_count = 0

    def _update_scroll_height(self):
        if self._version_scroll:
            item_count = min(self._loaded_count, VERSION_VISIBLE_ITEMS)
            scroll_h = item_count * VERSION_ITEM_HEIGHT + max(0, item_count - 1) * 4
            self._version_scroll.setFixedHeight(scroll_h)

    def _load_more_items(self):
        if self._scroll_layout is None or self._filtered_versions is None or len(self._filtered_versions) == 0:
            return
        start = self._loaded_count
        end = min(start + VERSION_BATCH_SIZE, len(self._filtered_versions))
        if start >= end:
            return

        for i in range(start, end):
            v = self._filtered_versions[i]
            if isinstance(v, str):
                version_name = v
            else:
                version_name = v.get('name', v.get('version_number', str(v)))
            item = CoreVersionItem(self.core_info['id'], self.core_info['name'], version_name)
            item.download_clicked.connect(lambda cid, ver, name, it=item: self._on_version_download(cid, ver, name, it))
            item.remove_clicked.connect(lambda cid, ver, it=item: self._on_version_remove(cid, ver, it))
            item.jdk_needed.connect(self.jdk_needed.emit)
            item.jdk_auto_select.connect(self.jdk_auto_select.emit)

            base_dir = get_app_dir()
            server_dir = os.path.join(base_dir, 'server', self.core_info['id'], version_name)
            if os.path.isdir(server_dir):
                try:
                    files = [f for f in os.listdir(server_dir) if f.endswith('.jar') or f.endswith('.zip')]
                    if files:
                        item.set_downloaded(True)
                except:
                    pass

            self._scroll_layout.addWidget(item)
            self._version_items.append(item)
            self._loaded_count += 1
        
        self._update_scroll_height()
        self._content_height = self._version_scroll.height()
        if self._expanded:
            self._anim.stop()
            self._anim.setStartValue(self.content_container.maximumHeight())
            self._anim.setEndValue(self._content_height)
            self._anim.start()

    def _on_scroll_value_changed(self, value):
        if not self._version_scroll:
            return
        sb = self._version_scroll.verticalScrollBar()
        if sb.maximum() == 0:
            return
        if value >= sb.maximum() - 10:
            self._load_more_items()

    def _load_more(self):
        self._load_more_items()
    
    def _on_version_download(self, core_id, version, core_name, item):
        if version in self._download_workers and self._download_workers[version].isRunning():
            return
        
        item.show_progress()
        
        # 同时在“下载任务”管理器里显示核心下载进度
        dm = DownloadManager.instance()
        task_id = dm.add_progress_task(f"下载核心 {core_name} {version}")
        
        worker = DownloadWorker(core_id, version, is_core_download=True)
        
        def _on_progress(d, t, s=item, tid=task_id):
            s.update_progress(d, t)
            dm.update_progress_task(tid, d, t if t and t > 0 else None)
        
        def _on_finished(ok, msg, s=item, tid=task_id):
            s.download_done(ok, msg)
            if ok:
                dm.finish_progress_task(tid, True)
                # 原版下载完成后，若所需 JDK 已存在则自动选择（用户无需手动操作）
                if core_id == 'vanilla':
                    major = get_minecraft_java_version(version)
                    if major and is_jdk_downloaded(major)[0]:
                        self.jdk_auto_select.emit(major)
            else:
                dm.finish_progress_task(tid, False, msg)
        
        worker.progress.connect(_on_progress, Qt.QueuedConnection)
        worker.finished_download.connect(_on_finished, Qt.QueuedConnection)
        self._download_workers[version] = worker
        worker.start()
    
    def _on_version_remove(self, core_id, version, item):
        if item in self._version_items:
            self._version_items.remove(item)
        if item.parent():
            item.setParent(None)
            item.deleteLater()
        self._loaded_count -= 1
        self._update_scroll_height()
        self._content_height = self._version_scroll.height()
        if self._expanded:
            self._anim.stop()
            self._anim.setStartValue(self.content_container.maximumHeight())
            self._anim.setEndValue(self._content_height)
            self._anim.start()


class CoreVersionItem(QFrame):
    download_clicked = pyqtSignal(str, str, str)
    remove_clicked = pyqtSignal(str, str)
    jdk_needed = pyqtSignal(int, str)      # (major, version) 需要去下载该 JDK
    jdk_auto_select = pyqtSignal(int)      # (major) 该 JDK 已下载，可自动选择

    def __init__(self, core_id, core_name, version, parent=None):
        super().__init__(parent)
        self.core_id = core_id
        self.core_name = core_name
        self.version = version
        self._java_major = None
        self.setObjectName("versionItem")
        self.setFixedHeight(VERSION_ITEM_HEIGHT)
        self._downloaded = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(10, 4, 10, 4)
        layout.setSpacing(8)

        self.version_label = QLabel(version)
        self.version_label.setObjectName("versionLabel")
        layout.addWidget(self.version_label)

        # 右侧 JDK 需求提示（原版通过 Mojang 解析 javaVersion.majorVersion）
        self.jdk_hint = QLabel("")
        self.jdk_hint.setObjectName("jdkHint")
        self.jdk_hint.setStyleSheet("color:#666;font-size:12px;")
        layout.addWidget(self.jdk_hint)

        layout.addStretch()

        self.jdk_status = QLabel("")
        self.jdk_status.setStyleSheet("font-size:11px;")
        layout.addWidget(self.jdk_status)

        self.jdk_btn = QPushButton("下载JDK")
        self.jdk_btn.setObjectName("jdkBtn")
        self.jdk_btn.setFixedSize(70, 26)
        self.jdk_btn.setVisible(False)
        self.jdk_btn.clicked.connect(self._on_jdk_btn_clicked)
        layout.addWidget(self.jdk_btn)

        self.download_btn = QPushButton("下载")
        self.download_btn.setObjectName("versionDownloadBtn")
        self.download_btn.setFixedSize(72, 26)
        self.download_btn.clicked.connect(self._on_download_clicked)

        self.remove_btn = QPushButton("删除")
        self.remove_btn.setFixedSize(72, 26)
        self.remove_btn.setStyleSheet("")
        self.remove_btn.setCursor(Qt.PointingHandCursor)
        self.remove_btn.clicked.connect(self._on_remove_clicked)
        self.remove_btn.setVisible(False)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("versionProgressBar")
        self.progress_bar.setFixedHeight(22)
        self.progress_bar.setFixedWidth(160)
        self.progress_bar.setVisible(False)
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setValue(0)

        layout.addWidget(self.download_btn)
        layout.addWidget(self.remove_btn)
        layout.addWidget(self.progress_bar)

        # 需求4/6：只有 vanilla 且两级版本号才检测显示 JDK；
        # 其他核心（forge/fabric 等）不显示 JDK 版本/是否下载/下载按钮
        if core_id == 'vanilla' and _should_show_jdk_hint(version):
            self.jdk_hint.setText("检测JDK需求...")
            self._java_worker = JavaVersionWorker(version)
            self._java_worker.result.connect(self._on_java_version)
            self._java_worker.start()
    
    def _on_download_clicked(self):
        self.download_clicked.emit(self.core_id, self.version, self.core_name)
    
    def _on_remove_clicked(self):
        self.remove_clicked.emit(self.core_id, self.version)
    
    def set_downloaded(self, downloaded):
        self._downloaded = downloaded
        if downloaded:
            # 已下载：绿色“已下载”，表示软件已检测到该核心
            self.download_btn.setText("已下载")
            self.download_btn.setStyleSheet("")
        else:
            self.download_btn.setText("下载")
            self.download_btn.setStyleSheet("")
        self.download_btn.setVisible(True)
        self.remove_btn.setVisible(False)
        self.progress_bar.setVisible(False)
    
    def is_downloaded(self):
        return self._downloaded
    
    def show_progress(self):
        self.download_btn.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)
    
    def update_progress(self, downloaded, total):
        if total > 0:
            pct = int(downloaded * 100 / total)
            self.progress_bar.setValue(pct)
            mb_down = downloaded / 1024 / 1024
            mb_total = total / 1024 / 1024
            self.progress_bar.setFormat(f"{pct}% ({mb_down:.1f}/{mb_total:.1f}MB)")
        else:
            mb_down = downloaded / 1024 / 1024
            self.progress_bar.setFormat(f"{mb_down:.1f}MB")
    
    def download_done(self, success, message):
        if success:
            self.set_downloaded(True)
        else:
            self.set_downloaded(False)

    def _on_java_version(self, major):
        self._java_major = major
        if major:
            self.jdk_hint.setText(f"需要 JDK {major}")
            ok, _ = is_jdk_downloaded(major)
            if ok:
                self.jdk_status.setText("已下载 ✓")
                self.jdk_status.setStyleSheet("color:#28a745;font-size:11px;")
                self.jdk_btn.setVisible(False)
            else:
                self.jdk_status.setText("未下载")
                self.jdk_status.setStyleSheet("color:#e67e22;font-size:11px;")
                self.jdk_btn.setVisible(True)
        else:
            self.jdk_hint.setText("")
            self.jdk_status.setText("")
            self.jdk_btn.setVisible(False)

    def _on_jdk_btn_clicked(self):
        if self._java_major:
            self.jdk_needed.emit(self._java_major, self.version)


class PageTransitionAnimation(QPropertyAnimation):
    def __init__(self, stack, start_opacity, end_opacity):
        super().__init__(stack, b"windowOpacity")
        self.setDuration(500)
        self.setStartValue(start_opacity)
        self.setEndValue(end_opacity)
        self.setEasingCurve(QEasingCurve.InOutCubic)


class ContentPage(QWidget):
    def __init__(self, title, parent=None):
        super().__init__(parent)
        self.setObjectName("contentPage")
        
        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(15)
        
        self.left_panel = QFrame()
        self.left_panel.setObjectName("leftPanel")
        left_layout = QVBoxLayout(self.left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        
        left_label = QLabel(f"{title} - 左侧栏")
        left_label.setObjectName("panelLabel")
        left_label.setAlignment(Qt.AlignCenter)
        left_layout.addWidget(left_label)
        
        self.right_panel = QFrame()
        self.right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(self.right_panel)
        right_layout.setContentsMargins(10, 10, 10, 10)
        
        right_label = QLabel(f"{title} - 右侧栏")
        right_label.setObjectName("panelLabel")
        right_label.setAlignment(Qt.AlignCenter)
        right_layout.addWidget(right_label)
        
        main_layout.addWidget(self.left_panel, 1)
        main_layout.addWidget(self.right_panel, 3)


class _TerracottaPoller(QThread):
    """后台线程：每 2 秒拉取一次陶瓦 HTTP API 状态，避免阻塞界面。

    端口文件（旧协议）里的端口可能已失效（如陶瓦程序被其它启动器重启、端口变化），
    因此连续失败 3 次后会自动扫描本机监听端口，寻找返回合法 state 的陶瓦实例并自愈重连。
    """

    state_signal = pyqtSignal(object)

    def __init__(self, parent=None):
        super().__init__(parent)
        self._running = True
        self._port = 0
        self._fails = 0
        self._candidates = []  # 已知候选端口（端口文件/历史端口），优先探测

    def set_port(self, port):
        # 仅在尚无有效端口或连续失败时允许替换，避免覆盖已确认的连接
        if not self._port or self._fails >= 3:
            self._port = int(port or 0)
            self._fails = 0

    def add_candidate(self, port):
        try:
            p = int(port or 0)
        except Exception:
            return
        if p and p not in self._candidates:
            self._candidates.append(p)

    def stop(self):
        self._running = False

    @staticmethod
    def _probe(port, timeout=2.0):
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:%d/state" % port,
                headers={"Connection": "close"},
            )
            with urllib.request.urlopen(req, timeout=timeout) as r:
                raw = r.read(65536).decode("utf-8", "replace")
            data = json.loads(raw)
            if isinstance(data, dict) and data.get("state"):
                return port, data
        except Exception:
            pass
        return None

    def _listener_ports(self):
        """枚举本机所有监听端口（psutil 优先，netstat 回退）。"""
        ports = []
        try:
            import psutil
            for c in psutil.net_connections(kind="listener"):
                try:
                    if c.laddr and c.laddr.port and c.laddr.port not in ports:
                        ports.append(c.laddr.port)
                except Exception:
                    pass
            return ports
        except Exception:
            pass
        try:
            kw = _hidden_subprocess_kwargs()
            out = subprocess.check_output(
                ["netstat", "-ano"], timeout=5, stderr=subprocess.STDOUT, **kw
            ).decode("gbk", "replace")
            for line in out.splitlines():
                if "LISTENING" not in line:
                    continue
                parts = line.split()
                if len(parts) >= 2:
                    try:
                        p = int(parts[1].rsplit(":", 1)[1])
                        if p not in ports:
                            ports.append(p)
                    except Exception:
                        pass
        except Exception:
            pass
        return ports

    def _discover(self):
        """并发探测监听端口，返回 (port, state_data)，找不到返回 None。"""
        order = [p for p in self._candidates if p]
        for p in self._listener_ports():
            if p not in order:
                order.append(p)
        if not order:
            return None
        ex = concurrent.futures.ThreadPoolExecutor(max_workers=8)
        try:
            futs = {ex.submit(self._probe, p, 0.8): p for p in order}
            for f in concurrent.futures.as_completed(futs):
                res = f.result()
                if res:
                    return res
        finally:
            ex.shutdown(wait=False, cancel_futures=True)
        return None

    def run(self):
        while self._running:
            if self._port:
                res = self._probe(self._port)
                if res:
                    port, data = res
                    self._fails = 0
                    data["_ok"] = True
                    self.state_signal.emit(data)
                else:
                    self._fails += 1
                    if self._fails >= 3:
                        found = self._discover()
                        if found:
                            port, data = found
                            if port != self._port:
                                self._port = port
                                self.state_signal.emit({"_port": port})
                            self._fails = 0
                            data["_ok"] = True
                            data["_reconnected"] = True
                            self.state_signal.emit(data)
                            self.msleep(200)
                            continue
                    self.state_signal.emit({"_ok": False, "state": "lost", "_fails": self._fails})
            else:
                # 扫描模式：无已知端口，直接自动发现本机已运行的陶瓦实例
                found = self._discover()
                if found:
                    port, data = found
                    self._port = port
                    self._fails = 0
                    self.state_signal.emit({"_port": port})
                    data["_ok"] = True
                    data["_reconnected"] = True
                    self.state_signal.emit(data)
            self.msleep(2000)


class _LanBroadcastThread(QThread):
    """向 Minecraft 局域网多播组（224.0.2.60:4445）周期发送 LAN 广播，
    让陶瓦的服务器扫描器立刻发现本机服务器端口，无需被动等待广播。"""

    def __init__(self, port, parent=None):
        super().__init__(parent)
        self._port = int(port)
        self._running = True

    def stop(self):
        self._running = False

    def run(self):
        sock = socket.socket(socket.AF_INET, socket.SOCK_DGRAM, socket.IPPROTO_UDP)
        try:
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_TTL, 1)
            sock.setsockopt(socket.IPPROTO_IP, socket.IP_MULTICAST_LOOP, 1)
            msg = ("[MOTD]KGMCQD Server[/MOTD][AD]%d[/AD]" % self._port).encode("utf-8", "replace")
            while self._running:
                try:
                    sock.sendto(msg, ("224.0.2.60", 4445))
                except Exception:
                    pass
                self.msleep(400)
        finally:
            try:
                sock.close()
            except Exception:
                pass


class TerracottaPage(QWidget):
    """陶瓦联机页面（服务器端）：集成 Terracotta（陶瓦联机）HTTP API。

    开启联机后，本软件主动向陶瓦广播本地服务器端口（取自服务器实际监听端口），
    陶瓦据此创建房间并输出房间号（U/XXXX-XXXX-XXXX-XXXX）供玩家加入。
    陶瓦程序本体不随本软件打包，需将 terracotta.exe 放到软件目录（或软件目录下的 terracotta 文件夹）。
    """

    def __init__(self, launch_page=None, parent=None):
        super().__init__(parent)
        self.launch_page = launch_page
        self._api_port = 0
        self._terracotta_exe = ""
        self._portfile = ""
        self._port_elapsed = 0
        self._poller = None
        self._port_poll_timer = None
        self._last_state = "waiting"
        self._broadcaster = None
        self._hosting = False
        self._hosting_requested = False
        self._host_port = 25565
        self._last_toggle_ts = 0.0  # 联机按钮防抖：10 秒内只响应一次

        self.c = self._theme_colors()
        self._build_ui()
        QTimer.singleShot(400, self._ensure_connected)

    # ---------- 主题 ----------
    @staticmethod
    def _theme_colors():
        base = {
            "card": "#ffffff", "panel": "#fafafa", "text": "#333333",
            "sec": "#555555", "hint": "#999999", "border": "rgba(0,0,0,15)",
        }
        try:
            cfg = os.path.join(get_app_dir(), "kgmcqd.txt")
            if os.path.exists(cfg):
                data = json.loads(open(cfg, encoding="utf-8").read())
                if data.get("theme_mode") == "dark":
                    base = {
                        "card": "#252525", "panel": "#2d2d2d", "text": "#e0e0e0",
                        "sec": "#a0a0a0", "hint": "#606060", "border": "rgba(255,255,255,10)",
                    }
        except Exception:
            pass
        return base

    # ---------- UI ----------
    def _make_section(self, title_text):
        frame = QFrame()
        frame.setObjectName("terracottaSection")
        lay = QVBoxLayout(frame)
        lay.setContentsMargins(14, 12, 14, 12)
        lay.setSpacing(8)
        t = QLabel(title_text)
        t.setObjectName("terracottaSectionTitle")
        lay.addWidget(t)
        return frame, lay

    def _build_ui(self):
        outer = QVBoxLayout(self)
        outer.setContentsMargins(22, 16, 22, 16)
        outer.setSpacing(10)

        title = QLabel("陶瓦联机")
        title.setObjectName("terracottaTitle")
        outer.addWidget(title)

        # 联机开关
        self.toggle_btn = QPushButton("开启联机")
        self.toggle_btn.setObjectName("terracottaToggleBtn")
        self.toggle_btn.setCheckable(True)
        self.toggle_btn.setFixedHeight(46)
        self.toggle_btn.clicked.connect(self._on_toggle_hosting)
        outer.addWidget(self.toggle_btn)

        # 状态
        self.status_frame = QFrame()
        self.status_frame.setObjectName("terracottaStatusFrame")
        st = QGridLayout(self.status_frame)
        st.setContentsMargins(14, 10, 14, 10)
        st.setHorizontalSpacing(16)
        st.setVerticalSpacing(6)
        self.conn_label = QLabel("陶瓦程序：未连接")
        self.conn_label.setObjectName("terracottaConnLabel")
        self.state_label = QLabel("当前状态：空闲")
        self.state_label.setObjectName("terracottaStateLabel")
        self.server_label = QLabel("本地服务器：未运行")
        self.server_label.setObjectName("terracottaServerLabel")
        st.addWidget(self.conn_label, 0, 0)
        st.addWidget(self.state_label, 0, 1)
        st.addWidget(self.server_label, 1, 0, 1, 2)
        outer.addWidget(self.status_frame)

        # 房间号
        room_card = QFrame()
        room_card.setObjectName("terracottaRoomCard")
        rl = QVBoxLayout(room_card)
        rl.setContentsMargins(14, 12, 14, 12)
        rl.setSpacing(8)
        room_row = QHBoxLayout()
        room_row.setSpacing(8)
        room_lab = QLabel("房间号")
        room_lab.setObjectName("terracottaRoomLabel")
        self.room_label = QLabel("——")
        self.room_label.setObjectName("terracottaRoomCode")
        self.room_label.setAlignment(Qt.AlignCenter)
        self.room_label.setTextInteractionFlags(Qt.TextSelectableByMouse)
        self.copy_btn = QPushButton("复制")
        self.copy_btn.setObjectName("terracottaCopyBtn")
        self.copy_btn.setFixedHeight(30)
        self.copy_btn.setFixedWidth(64)
        self.copy_btn.clicked.connect(self._on_copy)
        room_row.addWidget(room_lab)
        room_row.addStretch(1)
        room_row.addWidget(self.copy_btn)
        rl.addLayout(room_row)
        rl.addWidget(self.room_label)
        outer.addWidget(room_card)

        notice = QLabel(
            "联机功能由 Terracotta（陶瓦联机）提供支持，本程序遵循 GNU Affero General Public License v3.0 许可。"
        )
        notice.setObjectName("terracottaNotice")
        notice.setWordWrap(True)
        outer.addWidget(notice)
        outer.addStretch()

    def _set_controls_enabled(self, enabled):
        """控件已精简，仅需处理未连接时清空房间号。"""
        if not enabled:
            self.room_label.setText("——")

    # ---------- 连接陶瓦 ----------
    @staticmethod
    def _find_terracotta():
        candidates = []
        base = os.path.abspath(get_app_dir())
        # 从程序目录向上搜索 4 层，兼容 exe 被复制到任意位置、陶瓦在上级目录的情况
        for _ in range(4):
            candidates.append(os.path.join(base, "terracotta.exe"))
            candidates.append(os.path.join(base, "terracotta", "terracotta.exe"))
            parent = os.path.dirname(base)
            if parent == base:
                break
            base = parent
        # 当前工作目录
        cwd = os.getcwd()
        candidates.append(os.path.join(cwd, "terracotta.exe"))
        candidates.append(os.path.join(cwd, "terracotta", "terracotta.exe"))
        for c in candidates:
            if os.path.isfile(c):
                return os.path.abspath(c)
        return ""

    def _ensure_connected(self):
        if self._api_port:
            return
        exe = self._find_terracotta()
        if not exe:
            self.conn_label.setText("陶瓦程序：未找到（请先将 terracotta.exe 放到程序目录）")
            self._set_controls_enabled(False)
            self._hosting_requested = False
            self._set_toggle(False)
            self.state_label.setText("当前状态：空闲")
            return
        self._terracotta_exe = exe
        self.conn_label.setToolTip("陶瓦程序：%s" % os.path.abspath(exe))
        # 先让轮询线程进入自动发现模式：若本机已有陶瓦实例在运行（如 HMCL 启动的），直接复用，
        # 避免“端口文件里的端口已失效却一直提示连接中断”。
        self._ensure_poller()
        self._poller.set_port(0)
        self.conn_label.setText("陶瓦程序：正在查找…")
        self._portfile = os.path.join(tempfile.gettempdir(), "kgmcqd_terracotta_port.json")
        try:
            if os.path.exists(self._portfile):
                os.remove(self._portfile)
        except Exception:
            pass
        try:
            subprocess.Popen([exe, "--hmcl2", self._portfile], cwd=os.path.dirname(exe), **_hidden_subprocess_kwargs())
        except Exception as e:
            self.conn_label.setText("陶瓦程序：启动失败（%s）" % e)
            self._hosting_requested = False
            self._set_toggle(False)
            self.state_label.setText("当前状态：空闲")
            return
        self._port_elapsed = 0
        if self._port_poll_timer is None:
            self._port_poll_timer = QTimer(self)
            self._port_poll_timer.timeout.connect(self._poll_portfile)
        self._port_poll_timer.start(400)
        self._poll_portfile()

    def _poll_portfile(self):
        if not self._portfile:
            return
        if self._api_port:
            if self._port_poll_timer:
                self._port_poll_timer.stop()
            return
        try:
            if os.path.exists(self._portfile):
                with open(self._portfile, "r", encoding="utf-8") as f:
                    data = json.loads(f.read())
                port = int(data.get("port", 0))
                if port:
                    if self._port_poll_timer:
                        self._port_poll_timer.stop()
                    self._connect_api(port)
                    return
        except Exception:
            pass
        self._port_elapsed += 1
        if self._port_elapsed > 40:
            if self._port_poll_timer:
                self._port_poll_timer.stop()
            if self._api_port:
                return
            # 端口文件超时：交给轮询线程的自动发现兜底（可能本机已有其它陶瓦实例在运行）
            self.conn_label.setText("陶瓦程序：启动超时，正在自动查找…")
            show_toast("陶瓦启动超时", "正在自动查找本机已运行的陶瓦程序…", level="warning")
            self._ensure_poller()
            self._poller.set_port(0)

    def _ensure_poller(self):
        if self._poller is None:
            self._poller = _TerracottaPoller(self)
            self._poller.state_signal.connect(self._on_state)
            self._poller.start()

    def _connect_api(self, port):
        # 端口文件给出的端口只作候选；轮询线程会自动校验，失效端口会被自动发现替换
        self._ensure_poller()
        try:
            port = int(port)
        except Exception:
            return
        if not port:
            return
        self._poller.add_candidate(port)
        if not self._api_port:
            self._api_port = port
        self._poller.set_port(port)
        if self._api_port:
            exe_show = os.path.abspath(self._terracotta_exe) if self._terracotta_exe else ""
            self.conn_label.setText(
                "陶瓦程序：已连接（端口 %d · %s）" % (self._api_port, os.path.basename(exe_show)) if exe_show
                else "陶瓦程序：已连接（端口 %d）" % self._api_port
            )
            self.conn_label.setToolTip("陶瓦程序：%s" % exe_show if exe_show else "陶瓦程序")
            self._set_controls_enabled(True)
        if self._hosting_requested:
            self._hosting_requested = False
            self._begin_hosting()

    # ---------- HTTP API ----------
    def _api_get(self, path):
        if not self._api_port:
            show_toast("陶瓦未连接", "请先启动并连接陶瓦程序", level="error")
            return False
        try:
            req = urllib.request.Request(
                "http://127.0.0.1:%d%s" % (self._api_port, path),
                headers={"Connection": "close"},
            )
            urllib.request.urlopen(req, timeout=3).read()
            return True
        except Exception as e:
            show_toast("请求失败", "陶瓦接口请求失败：%s" % e, level="error")
            return False

    # ---------- 状态回调 ----------
    @staticmethod
    def _state_text(state):
        return {
            "waiting": "空闲",
            "host-scanning": "正在扫描本地服务器…",
            "host-starting": "正在创建房间…",
            "host-ok": "房间已创建",
            "guest-connecting": "正在连接房间…",
            "guest-starting": "正在启动联机…",
            "guest-ok": "已加入房间",
            "exception": "发生异常",
            "lost": "与陶瓦程序失去连接",
        }.get(state, state)

    def _on_state(self, data):
        if not data:
            return

        # 轮询线程发现/更新了真实可用端口
        if "_port" in data and data.get("_port"):
            new_port = int(data["_port"])
            changed = new_port != self._api_port
            self._api_port = new_port
            if changed:
                self.conn_label.setText("陶瓦程序：已连接（端口 %d）" % new_port)
                self._set_controls_enabled(True)
            if self._hosting_requested:
                self._hosting_requested = False
                self._begin_hosting()
            return

        state = data.get("state", "")

        running = self._server_running_check()
        self.server_label.setText("本地服务器：运行中" if running else "本地服务器：未运行")
        self.server_label.setStyleSheet(
            "font-size:13px;color:%s;" % ("#28a745" if running else "#e67e22")
        )

        if not state or state == "lost":
            if data.get("_fails", 0) >= 3:
                self.conn_label.setText("陶瓦程序：连接中断，正在自动重新连接…")
            else:
                self.conn_label.setText("陶瓦程序：连接中断")
            self.state_label.setText("当前状态：与陶瓦程序失去连接")
            return
        self._last_state = state

        if state == "host-ok":
            room = data.get("room", "")
            self.room_label.setText(room or "——")
            self.state_label.setText("当前状态：房间已创建")
            if self._hosting:
                self._stop_broadcast()  # 房间已建好，不再需要广播
        elif state == "guest-ok":
            self.state_label.setText("当前状态：已加入房间")
        elif state == "exception":
            extra = data.get("type") or data.get("message") or ""
            self.state_label.setText("当前状态：发生异常%s" % ("（%s）" % extra if extra else ""))
        else:
            self.state_label.setText("当前状态：%s" % self._state_text(state))

    # ---------- 操作 ----------
    def _server_running_check(self):
        """判断本地服务器是否在运行：只认本软件启动页记录的 QProcess 实际状态，
        与资源页判定完全一致。无在运行的进程记录一律视为未运行，绝不猜测。"""
        lp = self.launch_page
        sp = getattr(lp, "_server_process", None) if lp is not None else None
        if sp is not None:
            try:
                if sp.state() != QProcess.NotRunning:
                    return True
            except Exception:
                pass
        return False

    def _on_toggle_hosting(self, checked):
        if getattr(self, "_suppress_toggle", False):
            return
        now = time.monotonic()
        if now - self._last_toggle_ts < 10:
            return  # 10 秒防抖：频繁点击无反应
        self._last_toggle_ts = now
        if checked:
            self._set_toggle(True)
            self._start_hosting()
        else:
            self._set_toggle(False)
            self._stop_hosting()

    def _set_toggle(self, on):
        self._suppress_toggle = True
        try:
            self.toggle_btn.setChecked(on)
        finally:
            self._suppress_toggle = False
        self.toggle_btn.setText("关闭联机" if on else "开启联机")

    def _start_hosting(self):
        if self._hosting:
            return
        if not self._server_running_check():
            show_toast("服务器未运行", "请先在“启动”页启动服务器，再开启联机", level="error")
            self._set_toggle(False)
            return
        self._set_toggle(True)
        port = 25565
        lp = self.launch_page
        if lp is not None and hasattr(lp, "_get_server_port"):
            try:
                port = int(lp._get_server_port() or 25565)
            except Exception:
                port = 25565
        self._host_port = port
        if not self._api_port:
            self._hosting_requested = True
            self.state_label.setText("当前状态：正在启动陶瓦…")
            self._ensure_connected()
            return
        self._begin_hosting()

    def _begin_hosting(self):
        self._hosting = True
        self.state_label.setText("当前状态：正在创建房间…")
        self._start_broadcast(self._host_port)
        if not self._api_get("/state/scanning"):
            self._stop_broadcast()
            self._set_toggle(False)
            self.state_label.setText("当前状态：空闲")

    def _stop_hosting(self):
        self._hosting = False
        self._hosting_requested = False
        self._set_toggle(False)
        self._stop_broadcast()
        if self._api_port:
            self._api_get("/state/ide")
        self.room_label.setText("——")
        self.state_label.setText("当前状态：空闲")

    def _start_broadcast(self, port):
        self._stop_broadcast()
        self._broadcaster = _LanBroadcastThread(port)
        self._broadcaster.start()

    def _stop_broadcast(self):
        if self._broadcaster is not None:
            self._broadcaster.stop()
            self._broadcaster.wait(1500)
            self._broadcaster = None

    def _on_copy(self):
        room = self.room_label.text()
        if not room or room == "——":
            return
        QApplication.clipboard().setText(room)
        show_toast("已复制", "房间号已复制到剪贴板", level="success")

    def closeEvent(self, event):
        self._stop_broadcast()
        if self._poller:
            self._poller.stop()
            self._poller.wait(1500)
        super().closeEvent(event)


class LianjiPage(ContentPage):
    """联机界面：左栏列出 陶瓦/红石，右栏展示对应的两个不同界面（占位，无需业务功能）。
    左栏的布局、切换动画与 UI 设计与“设置”界面保持完全一致。"""

    def __init__(self, title="联机", launch_page=None, parent=None):
        super().__init__(title, parent)
        self.launch_page = launch_page
        self.setObjectName("lianjiPage")

        # 左侧导航：分类标题 + 现代化分页按钮（与“设置”界面一致）
        left = self.left_panel.layout()
        self._clear_layout(left)

        cat = QLabel("联机条目")
        cat.setObjectName("categoryLabel")
        cat.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        left.addWidget(cat)
        left.addSpacing(5)

        self.side_buttons = []
        for name in ["陶瓦", "红石"]:
            btn = ModernTabButton(name)
            btn.setFixedHeight(38)
            btn.setCheckedAnimated(name == "陶瓦")
            btn.clicked.connect(lambda checked, b=btn: self._on_side_clicked(b))
            left.addWidget(btn)
            self.side_buttons.append(btn)
        left.addStretch()

        # 右侧详情：堆叠式面板（与“设置”界面一致）
        right = self.right_panel.layout()
        self._clear_layout(right)

        self.detail_stack = QStackedWidget()
        self.detail_stack.setObjectName("detailStack")
        right.addWidget(self.detail_stack)

        self.terracotta_page = TerracottaPage(launch_page=launch_page)
        self.detail_stack.addWidget(self.terracotta_page)
        self.detail_stack.addWidget(self._make_detail("红石联机界面"))
        self.detail_stack.setCurrentIndex(0)

    @staticmethod
    def _clear_layout(layout):
        while layout.count():
            item = layout.takeAt(0)
            w = item.widget()
            if w is not None:
                w.deleteLater()

    def _make_detail(self, name):
        widget = QWidget()
        widget.setObjectName("lianjiDetail")
        layout = QVBoxLayout(widget)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.addStretch()
        label = QLabel(name)
        label.setObjectName("pageTitle")
        label.setAlignment(Qt.AlignCenter)
        layout.addWidget(label)
        layout.addStretch()
        return widget

    def _on_side_clicked(self, btn):
        index = self.side_buttons.index(btn)
        for i, b in enumerate(self.side_buttons):
            b.setCheckedAnimated(i == index)

        current_index = self.detail_stack.currentIndex()
        if current_index == index:
            return
        next_widget = self.detail_stack.widget(index)
        current_widget = self.detail_stack.currentWidget()
        page_width = self.detail_stack.width()
        direction = 1 if index > current_index else -1

        next_widget.move(page_width * direction, 0)
        self.detail_stack.setCurrentIndex(index)

        anim_in = QPropertyAnimation(next_widget, b"pos")
        anim_in.setDuration(500)
        anim_in.setStartValue(QPoint(page_width * direction, 0))
        anim_in.setEndValue(QPoint(0, 0))
        anim_in.setEasingCurve(QEasingCurve.OutCubic)
        anim_in.start()
        next_widget._slide_anim_in = anim_in

        if current_widget:
            anim_out = QPropertyAnimation(current_widget, b"pos")
            anim_out.setDuration(500)
            anim_out.setStartValue(QPoint(0, 0))
            anim_out.setEndValue(QPoint(-page_width * direction, 0))
            anim_out.setEasingCurve(QEasingCurve.OutCubic)
            anim_out.start()
            current_widget._slide_anim_out = anim_out

class LaunchPage(QWidget):
    backup_finished_signal = pyqtSignal(bool, str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("launchPage")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.page_stack = QStackedWidget()

        self.home_page = self._create_home_page()
        self.page_stack.addWidget(self.home_page)

        self.select_page = ServerSelectPage()
        self.select_page.back_clicked.connect(self._back_to_home)
        self.select_page.core_selected.connect(self._on_core_selected)
        self.page_stack.addWidget(self.select_page)

        self.jdk_select_page = JDKSelectPage()
        self.jdk_select_page.back_clicked.connect(self._back_to_home)
        self.jdk_select_page.jdk_selected.connect(self._on_jdk_selected)
        self.page_stack.addWidget(self.jdk_select_page)

        self.props_page = ServerPropertiesPage()
        self.props_page.back_clicked.connect(self._back_to_home)
        self.page_stack.addWidget(self.props_page)

        self.icon_page = ServerIconPage()
        self.icon_page.back_clicked.connect(self._back_to_home)
        self.page_stack.addWidget(self.icon_page)

        main_layout.addWidget(self.page_stack)

        self._selected_core = ""
        self._selected_jdk = ""
        self._server_process = None
        self._server_players = 0
        self._online_players = []
        self._server_started = False
        self._server_running = False
        # home_page 已经创建完成，可以安全调用加载方法
        self._load_selected_core()
        self._load_selected_jdk()
        self._check_auto_start()

    def _create_home_page(self):
        page = QWidget()
        layout = QHBoxLayout(page)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(15)

        left_panel = QFrame()
        left_panel.setObjectName("leftPanel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(10)
        left_layout.setAlignment(Qt.AlignTop)

        self.launch_btn = QPushButton("启动")
        self.launch_btn.setObjectName("launchBtn")
        self.launch_btn.setFixedHeight(56)
        self.launch_btn.setCursor(Qt.PointingHandCursor)
        self.launch_btn.clicked.connect(self._on_launch_clicked)
        left_layout.addWidget(self.launch_btn)

        self.auto_start_checkbox = QCheckBox("打开软件自动启动服务器")
        self.auto_start_checkbox.setObjectName("panelLabel")
        self.auto_start_checkbox.toggled.connect(self._on_auto_start_changed)
        self._load_auto_start_setting()
        left_layout.addWidget(self.auto_start_checkbox)

        self.switch_resource_checkbox = QCheckBox("启动服务器后进入资源界面")
        self.switch_resource_checkbox.setObjectName("panelLabel")
        self.switch_resource_checkbox.toggled.connect(self._on_switch_resource_changed)
        self._load_switch_resource_setting()
        left_layout.addWidget(self.switch_resource_checkbox)

        self.auto_close_checkbox = QCheckBox("关闭服务器自动关闭软件")
        self.auto_close_checkbox.setObjectName("panelLabel")
        self.auto_close_checkbox.toggled.connect(self._on_auto_close_changed)
        self._load_auto_close_setting()
        left_layout.addWidget(self.auto_close_checkbox)

        self.auto_backup_checkbox = QCheckBox("退出服务器时自动备份存档")
        self.auto_backup_checkbox.setObjectName("panelLabel")
        self.auto_backup_checkbox.toggled.connect(self._on_auto_backup_changed)
        self._load_auto_backup_setting()
        left_layout.addWidget(self.auto_backup_checkbox)

        self.auto_lianji_checkbox = QCheckBox("开关服务器（自动开关联机）")
        self.auto_lianji_checkbox.setObjectName("panelLabel")
        self.auto_lianji_checkbox.toggled.connect(self._on_auto_lianji_changed)
        self._load_auto_lianji_setting()
        left_layout.addWidget(self.auto_lianji_checkbox)

        left_layout.addStretch()

        right_stack = QStackedWidget()
        right_stack.setObjectName("rightStack")

        right_panel = QFrame()
        right_panel.setObjectName("rightPanel")
        right_layout = QGridLayout(right_panel)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.setSpacing(12)
        right_layout.setAlignment(Qt.AlignTop)

        line_style = """
            QFrame {
                background-color: #cccccc;
                height: 1px;
            }
        """

        group1_left = """
            QPushButton {
                background-color: #000000;
                color: white;
                border: none;
                border-radius: 24px;
                font-size: 13px;
                font-weight: bold;
                min-height: 48px;
                padding-left: 24px;
                padding-right: 12px;
                text-align: left;
            }
            QPushButton:hover {
                background-color: #333333;
            }
        """

        group1_right = """
            QPushButton {
                background-color: #000000;
                color: white;
                border: none;
                border-radius: 24px;
                font-size: 13px;
                font-weight: bold;
                min-height: 48px;
                padding-left: 12px;
                padding-right: 24px;
                text-align: right;
            }
            QPushButton:hover {
                background-color: #333333;
            }
        """

        group2_row2_left = """
            QPushButton {
                background-color: white;
                color: #000000;
                border: 2px solid #000000;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 20px;
                padding-right: 10px;
                text-align: left;
            }
            QPushButton:hover {
                background-color: #f5f5f5;
            }
        """

        group2_row2_right = """
            QPushButton {
                background-color: white;
                color: #000000;
                border: 2px solid #000000;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 10px;
                padding-right: 20px;
                text-align: right;
            }
            QPushButton:hover {
                background-color: #f5f5f5;
            }
        """

        group2_row3_left = """
            QPushButton {
                background-color: white;
                color: #000000;
                border: 2px solid #000000;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 10px;
                padding-right: 20px;
                text-align: right;
            }
            QPushButton:hover {
                background-color: #f5f5f5;
            }
        """

        group2_row3_right = """
            QPushButton {
                background-color: white;
                color: #000000;
                border: 2px solid #000000;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 20px;
                padding-right: 10px;
                text-align: left;
            }
            QPushButton:hover {
                background-color: #f5f5f5;
            }
        """

        group3_left = """
            QPushButton {
                background-color: transparent;
                color: #999999;
                border: 1px solid #cccccc;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 16px;
                padding-right: 8px;
                text-align: left;
            }
            QPushButton:hover {
                border-color: #999999;
                color: #666666;
            }
        """

        group3_right = """
            QPushButton {
                background-color: transparent;
                color: #999999;
                border: 1px solid #cccccc;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 8px;
                padding-right: 16px;
                text-align: right;
            }
            QPushButton:hover {
                border-color: #999999;
                color: #666666;
            }
        """

        group3_solo = """
            QPushButton {
                background-color: transparent;
                color: #999999;
                border: 1px solid #cccccc;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding: 0 20px;
                text-align: center;
            }
            QPushButton:hover {
                border-color: #999999;
                color: #666666;
            }
        """

        version_btn = QPushButton("版本选择")
        version_btn.setStyleSheet(group1_left)
        version_btn.setCursor(Qt.PointingHandCursor)
        version_btn.clicked.connect(self._show_select_page)
        right_layout.addWidget(version_btn, 0, 0)

        self.jdk_btn = QPushButton("JDK选择")
        self.jdk_btn.setStyleSheet(group1_right)
        self.jdk_btn.setCursor(Qt.PointingHandCursor)
        self.jdk_btn.clicked.connect(self._show_jdk_select_page)
        right_layout.addWidget(self.jdk_btn, 0, 1)

        line1 = QFrame()
        line1.setStyleSheet(line_style)
        right_layout.addWidget(line1, 1, 0, 1, 2)

        self.eula_btn = QPushButton("EULA: 不同意")
        self.eula_btn.setObjectName("landingActionBtnL")
        self.eula_btn.setCursor(Qt.PointingHandCursor)
        self.eula_btn.clicked.connect(self._toggle_eula)
        right_layout.addWidget(self.eula_btn, 2, 0)

        self.props_btn = QPushButton("编辑 server.properties")
        self.props_btn.setObjectName("landingActionBtnR")
        self.props_btn.setCursor(Qt.PointingHandCursor)
        self.props_btn.clicked.connect(self._show_props_page)
        right_layout.addWidget(self.props_btn, 2, 1)

        line2 = QFrame()
        line2.setStyleSheet(line_style)
        right_layout.addWidget(line2, 3, 0, 1, 2)

        backup_btn = QPushButton("一键备份")
        backup_btn.setObjectName("landingActionBtnR")
        backup_btn.setCursor(Qt.PointingHandCursor)
        backup_btn.clicked.connect(self._confirm_backup)
        right_layout.addWidget(backup_btn, 4, 0)

        icon_btn = QPushButton("服务器图片")
        icon_btn.setObjectName("landingActionBtnL")
        icon_btn.setCursor(Qt.PointingHandCursor)
        icon_btn.clicked.connect(self._show_icon_page)
        right_layout.addWidget(icon_btn, 4, 1)

        line3 = QFrame()
        line3.setStyleSheet(line_style)
        right_layout.addWidget(line3, 5, 0, 1, 2)

        open_core_btn = QPushButton("打开核心位置")
        open_core_btn.setStyleSheet(group3_left)
        open_core_btn.setCursor(Qt.PointingHandCursor)
        open_core_btn.clicked.connect(self._open_core_location)
        right_layout.addWidget(open_core_btn, 6, 0)

        mods_btn = QPushButton("打开模组文件夹")
        mods_btn.setStyleSheet(group3_right)
        mods_btn.setCursor(Qt.PointingHandCursor)
        mods_btn.clicked.connect(self._open_mods_folder)
        right_layout.addWidget(mods_btn, 6, 1)

        line4 = QFrame()
        line4.setStyleSheet(line_style)
        right_layout.addWidget(line4, 7, 0, 1, 2)

        # 需求2/3：打开备份文件夹与打开控制台同一行（尺寸与打开核心位置/mod 位置按钮一致）
        open_bf_btn = QPushButton("打开备份文件夹")
        open_bf_btn.setStyleSheet(group3_left)
        open_bf_btn.setCursor(Qt.PointingHandCursor)
        open_bf_btn.clicked.connect(self._open_backup_folder)
        right_layout.addWidget(open_bf_btn, 8, 0)

        open_console_btn = QPushButton("打开控制台")
        open_console_btn.setStyleSheet(group3_right)
        open_console_btn.setCursor(Qt.PointingHandCursor)
        open_console_btn.clicked.connect(self._open_console)
        right_layout.addWidget(open_console_btn, 8, 1)

        right_stack.addWidget(right_panel)

        console_panel = QFrame()
        console_panel.setObjectName("consolePanel")
        console_layout = QVBoxLayout(console_panel)
        console_layout.setContentsMargins(2, 2, 2, 2)

        # 需求2：控制台顶部返回按钮（单击返回主界面）
        console_top = QFrame()
        console_top_layout = QHBoxLayout(console_top)
        console_top_layout.setContentsMargins(4, 0, 0, 2)
        self.console_back_btn = QPushButton("← 返回")
        self.console_back_btn.setObjectName("consoleBackBtn")
        self.console_back_btn.setCursor(Qt.PointingHandCursor)
        self.console_back_btn.clicked.connect(lambda: self._slide_console(show=False))
        console_top_layout.addWidget(self.console_back_btn)
        console_top_layout.addStretch()
        console_layout.addWidget(console_top)

        self.console = QTextBrowser()
        self.console.setObjectName("consoleWidget")
        font = QFont("Consolas", 10)
        font.setFamily("Consolas")
        self.console.setFont(font)
        self.console.setStyleSheet("""
            QTextBrowser {
                background-color: #1e1e1e;
                color: #cccccc;
                border: none;
                border-radius: 8px;
                padding: 8px;
            }
        """)
        self.console.append("服务器控制台 - 等待启动...")
        console_layout.addWidget(self.console, 1)

        input_frame = QFrame()
        input_frame.setObjectName("consoleInputFrame")
        input_layout = QHBoxLayout(input_frame)
        input_layout.setContentsMargins(0, 4, 0, 0)
        input_layout.setSpacing(4)

        input_prefix = QLabel(">")
        input_prefix.setStyleSheet("color: #cccccc; font-family: Consolas; font-size: 12px; border: none; background: transparent;")
        input_layout.addWidget(input_prefix)

        self.cmd_input = QLineEdit()
        self.cmd_input.setObjectName("consoleInput")
        self.cmd_input.setPlaceholderText("输入服务器命令后按回车发送...")
        self.cmd_input.setStyleSheet("""
            QLineEdit {
                background-color: #252525;
                color: #e0e0e0;
                border: 1px solid #3c3c3c;
                border-radius: 8px;
                padding: 6px 12px;
                font-family: Consolas, Monaco, monospace;
                font-size: 13px;
                min-height: 32px;
            }
            QLineEdit:focus {
                border: 2px solid #4a90d9;
                background-color: #2a2a2a;
                outline: none;
            }
            QLineEdit::placeholder {
                color: #606060;
            }
        """)
        self.cmd_input.returnPressed.connect(self._send_command)
        input_layout.addWidget(self.cmd_input, 1)

        console_layout.addWidget(input_frame)

        right_stack.addWidget(console_panel)

        layout.addWidget(left_panel, 1)
        layout.addWidget(right_stack, 3)

        self._right_stack = right_stack

        return page

    def _send_command(self):
        try:
            cmd = self.cmd_input.text().strip()
            if not cmd:
                return
            if 'joined the game' in cmd.lower() or 'left the game' in cmd.lower():
                self.console.append("[错误] 命令中禁止包含 'joined the game' 或 'left the game'")
                self.cmd_input.clear()
                return
            if not self._server_process or self._server_process.state() == QProcess.NotRunning:
                self.console.append("[错误] 服务器未运行")
                self.cmd_input.clear()
                return
            self._server_process.write((cmd + '\n').encode('utf-8'))
            self.console.append(f"> {cmd}")
            self.cmd_input.clear()
        except Exception:
            pass

    def _show_select_page(self):
        self.select_page.refresh_folders()
        self._slide_page_stack(1, direction=1)

    def _show_jdk_select_page(self):
        self.jdk_select_page.refresh_folders()
        self._slide_page_stack(2, direction=1)

    def _show_props_page(self):
        props_file = self._find_props_file()
        if not props_file:
            self.console.append('[错误] 未找到 server.properties，请先启动一次服务器以生成该文件')
            return
        self.props_page.load_properties(props_file)
        self._slide_page_stack(3, direction=1)

    def _show_icon_page(self):
        server_folder = self._get_server_folder()
        if not server_folder:
            self.console.append('[错误] 请先选择服务器核心')
            return
        self.icon_page.load_server_info(server_folder)
        self._slide_page_stack(4, direction=1)

    def _open_core_location(self):
        server_folder = self._get_server_folder()
        if not server_folder or not os.path.exists(server_folder):
            self.console.append('[错误] 请先选择服务器核心')
            return
        try:
            if sys.platform == 'win32':
                os.startfile(server_folder)
            else:
                subprocess.Popen(['xdg-open', server_folder])
        except Exception as e:
            self.console.append(f'[错误] 无法打开文件夹: {e}')

    def _open_mods_folder(self):
        server_folder = self._get_server_folder()
        if not server_folder or not os.path.exists(server_folder):
            self.console.append('[错误] 请先选择服务器核心')
            return
        mods_folder = os.path.join(server_folder, 'mods')
        if os.path.exists(mods_folder):
            try:
                if sys.platform == 'win32':
                    os.startfile(mods_folder)
                else:
                    subprocess.Popen(['xdg-open', mods_folder])
            except Exception as e:
                self.console.append(f'[错误] 无法打开文件夹: {e}')
        else:
            self.console.append('[提示] 未找到mods文件夹，可能是非支持mod的服务器核心')

    def _back_to_home(self):
        self._update_launch_btn()
        self._update_jdk_btn()
        self._slide_page_stack(0, direction=-1)

    def _slide_page_stack(self, target_index, direction=1):
        """滑入动画切换page_stack页面。direction=1从右滑入，-1从左滑入"""
        try:
            page_width = self.page_stack.width()
            if page_width <= 0:
                self.page_stack.setCurrentIndex(target_index)
                return
            self.page_stack.setCurrentIndex(target_index)
            current_widget = self.page_stack.widget(target_index)
            if current_widget is None:
                return
            start_x = page_width if direction == 1 else -page_width
            current_widget.move(start_x, 0)
            slide_anim = QPropertyAnimation(current_widget, b"pos")
            slide_anim.setDuration(500)
            slide_anim.setStartValue(QPoint(start_x, 0))
            slide_anim.setEndValue(QPoint(0, 0))
            slide_anim.setEasingCurve(QEasingCurve.OutCubic)
            slide_anim.start()
            current_widget._slide_anim = slide_anim
        except Exception:
            self.page_stack.setCurrentIndex(target_index)

    def _open_console(self):
        """需求2：服务器未运行时也可打开控制台查看输出历史。"""
        try:
            if self._server_process and self._server_process.state() != QProcess.NotRunning:
                self.console.append("服务器正在运行，已打开服务器控制台")
            else:
                if self.console.toPlainText().strip() in ("", "服务器控制台 - 等待启动..."):
                    self.console.setPlainText(
                        "服务器尚未启动，控制台为空。\n"
                        "点击「启动 - xxx」启动服务器后可在此看到实时输出。"
                    )
        except Exception:
            pass
        self._slide_console(show=True)

    def _slide_console(self, show=True):
        try:
            stack_width = self._right_stack.width()
            if stack_width <= 0:
                self._right_stack.setCurrentIndex(1 if show else 0)
                return
            target_index = 1 if show else 0
            self._right_stack.setCurrentIndex(target_index)
            current_widget = self._right_stack.widget(target_index)
            if current_widget is None:
                return
            start_x = stack_width if show else -stack_width
            current_widget.move(start_x, 0)
            slide_anim = QPropertyAnimation(current_widget, b"pos")
            slide_anim.setDuration(500)
            slide_anim.setStartValue(QPoint(start_x, 0))
            slide_anim.setEndValue(QPoint(0, 0))
            slide_anim.setEasingCurve(QEasingCurve.OutCubic)
            slide_anim.start()
            current_widget._slide_anim = slide_anim
        except Exception:
            self._right_stack.setCurrentIndex(1 if show else 0)

    def _on_core_selected(self, core_path):
        print(f"[KGMCQD] _on_core_selected: {core_path}")
        self._selected_core = core_path
        self._save_selected_core()
        self._update_launch_btn()
        self._update_eula_btn()

    def _on_jdk_selected(self, jdk_path):
        self._selected_jdk = jdk_path
        self._save_selected_jdk()
        self._update_jdk_btn()

    def _update_launch_btn(self):
        if self._selected_core and os.path.exists(self._selected_core):
            core_name = os.path.basename(self._selected_core)
            self.launch_btn.setText(f"启动 - {core_name}")
        else:
            self.launch_btn.setText("启动")

    def _update_jdk_btn(self):
        if self._selected_jdk and os.path.exists(self._selected_jdk):
            jdk_name = os.path.basename(self._selected_jdk)
            self.jdk_btn.setText(f"JDK选择 - {jdk_name}")
        else:
            self.jdk_btn.setText("JDK选择")

    def _on_launch_clicked(self):
        if hasattr(self, '_server_process') and self._server_process and self._server_process.state() != QProcess.NotRunning:
            # 服务器运行中，发送 stop 命令优雅关闭
            self.console.append("正在停止服务器（发送 stop 命令）...")
            self._server_process.write(b"stop\n")
            return

        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        read_success = False
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
                read_success = True
        except Exception as e:
            self.console.append(f"[错误] 读取配置文件失败: {e}")

        if not read_success:
            self.console.append("[错误] 无法读取配置文件，请确认程序目录包含 kgmcqd.txt（不要单独复制 exe 运行）")
            return

        core_path = data.get('selected_core', '')
        jdk_path = data.get('selected_jdk', '')
        memory_mode = data.get('memory_mode', 'auto')
        memory_value = data.get('memory_value', 4096)

        if not core_path or not os.path.exists(core_path):
            self.console.append('[错误] 请先选择服务器核心（点击「版本选择」按钮）')
            return
        if not jdk_path or not os.path.exists(jdk_path):
            # JDK 缺失：软件自身可自动下载所需版本，无需用户手动选择
            need_major = None
            try:
                ver = os.path.basename(os.path.dirname(core_path))
                need_major = get_minecraft_java_version(ver)
            except Exception:
                need_major = None
            if need_major and not is_jdk_downloaded(need_major)[0]:
                # 通过下载页自动下载所需 JDK（软件自身具备该能力）
                main_window = self.window()
                dlpage = next((p for p in main_window.pages if isinstance(p, DownloadPage)), None)
                if dlpage:
                    dlpage._auto_download_jdk(need_major)
                    return
                self.console.append('[错误] 未找到下载页，请到「JDK选择」手动下载 JDK')
                return
            self.console.append('[错误] 请先选择JDK（点击「JDK选择」按钮）')
            return

        java_exe = os.path.join(jdk_path, 'bin', 'java.exe')
        if not os.path.exists(java_exe):
            self.console.append('[错误] JDK路径无效，找不到java.exe，请重新选择JDK的bin文件夹')
            return

        # 检查EULA
        eula_file = self._find_eula_file()
        if eula_file and os.path.exists(eula_file):
            eula_accepted = self._read_eula(eula_file)
            if not eula_accepted:
                self.console.append('[警告] EULA未同意，服务器可能无法启动。请点击「EULA」按钮同意。')
        else:
            self.console.append('[警告] 未找到eula.txt，服务器可能无法启动。请点击「EULA」按钮同意。')

        if memory_mode == 'auto':
            try:
                import psutil
                total_mem = psutil.virtual_memory().total
                total_mb = total_mem // (1024 * 1024)
                mem_alloc = max(1024, total_mb - 2048)
            except:
                mem_alloc = 2048
        else:
            mem_alloc = memory_value

        server_dir = os.path.dirname(core_path)
        core_name = os.path.basename(core_path)

        self.console.clear()
        self.console.append(f"正在启动服务器...")
        self.console.append(f"核心: {core_name}")
        self.console.append(f"JDK: {jdk_path}")
        self.console.append(f"内存: {mem_alloc}MB")
        self.console.append(f"工作目录: {server_dir}")

        self._server_process = QProcess(self)
        self._server_process.setWorkingDirectory(server_dir)
        self._server_process.setProcessChannelMode(QProcess.MergedChannels)
        self._server_process.readyReadStandardOutput.connect(self._read_console_output)
        self._server_process.finished.connect(self._on_server_finished)

        # 构建启动命令
        # bundler jar 必须用 -jar 方式，让 net.minecraft.bundler.Main 处理依赖加载
        libraries_dir = os.path.join(server_dir, 'libraries')
        # 移除完整性检查，Fabric等核心使用外部libraries文件夹，不在jar内打包依赖
        # if not self._check_core_integrity(core_path):
        #     return
        cmd_args = [f"-Xmx{mem_alloc}M", f"-Xms{mem_alloc}M"]
        jvm_args = (data.get('jvm_args', '') or '').strip()
        if jvm_args:
            cmd_args.extend(jvm_args.split())
        cmd_args.extend(["-jar", core_name, "nogui"])
        full_param = f"java -Xmx{mem_alloc}M -Xms{mem_alloc}M"
        if jvm_args:
            full_param += " " + jvm_args
        full_param += f" -jar {core_name} nogui"
        self.console.append(f"启动参数: {full_param}")
        self.console.append("")

        self._server_process.start(java_exe, cmd_args)

        if hasattr(self, '_right_stack'):
            QTimer.singleShot(300, lambda: self._slide_console(show=True))

        self.launch_btn.setText("停止服务器")
        self.launch_btn.setEnabled(True)

        show_toast("服务器启动", "正在启动服务器，请稍候...")

    def _check_core_integrity(self, core_path):
        """检查服务器核心文件是否完整。
        完整的 jar 应该是 bundler jar（含 META-INF/libraries/）或包含基本依赖（joptsimple）。
        返回 True 表示可以启动，False 表示 jar 不完整。
        """
        try:
            import zipfile
            with zipfile.ZipFile(core_path, 'r') as z:
                all_names = z.namelist()
                has_bundler = any(n.startswith('META-INF/libraries/') for n in all_names)
                has_joptsimple = any('joptsimple' in n.lower() for n in all_names)
                if has_bundler or has_joptsimple:
                    return True
                jar_size = os.path.getsize(core_path) // (1024 * 1024)
                self.console.append(f"[错误] 服务器核心文件不完整 ({jar_size}MB)")
                self.console.append(f"[错误] 该 jar 文件缺少依赖库，无法启动")
                self.console.append(f"[错误] 请重新下载完整的服务器核心文件（通常 50MB 以上）")
                return False
        except Exception as e:
            try:
                self.console.append(f"[警告] 检查核心文件失败: {e}")
            except:
                pass
        return True

    def _read_console_output(self):
        try:
            data = self._server_process.readAllStandardOutput().data().decode('utf-8', errors='replace')
            for line in data.split('\n'):
                if line.strip():
                    self.console.append(line.rstrip())
                    self._parse_player_count(line)
                    if 'done' in line.lower() and 'help' in line.lower():
                        self._server_started = True
                        self._server_running = True
                        if self.switch_resource_checkbox.isChecked():
                            QTimer.singleShot(500, self._switch_to_resource_page)
                        if self.auto_lianji_checkbox.isChecked():
                            QTimer.singleShot(2000, self._auto_open_lianji_flow)
        except:
            pass

        try:
            err_data = self._server_process.readAllStandardError().data().decode('utf-8', errors='replace')
            for line in err_data.split('\n'):
                if line.strip():
                    self.console.append(line.rstrip())
                    self._parse_player_count(line)
        except:
            pass

    def _parse_player_count(self, line):
        try:
            import re as _re
            
            # 兼容不同核心的日志格式：不再强制要求行首为 [HH:MM:SS]，避免玩家相关行被跳过导致一直显示 0
            lower_line = line.lower()
            
            # 玩家名放宽：支持基岩版互通名（含 . / 中文 / 下划线等），例如 .kgdream2117
            name_pat = r'([A-Za-z0-9_.一-龥]+)'
            join_match = _re.search(name_pat + r'\s+joined\s+the\s+game', lower_line)
            if join_match:
                player = join_match.group(1)
                if player not in self._online_players:
                    self._online_players.append(player)
                self._server_players = len(self._online_players)
                return
            
            leave_match = _re.search(name_pat + r'\s+left\s+the\s+game', lower_line)
            if leave_match:
                player = leave_match.group(1)
                if player in self._online_players:
                    self._online_players.remove(player)
                self._server_players = len(self._online_players)
                return
            
            patterns = [
                r'there are (\d+) of a max',
                r'players online: (\d+)',
                r'online players: (\d+)',
                r'(\d+) players? online',
                r'player count: (\d+)',
                r'(\d+)\/\d+ players',
                r'showing (\d+) of',
                r'(\d+) \/ \d+',
            ]
            for pattern in patterns:
                m = _re.search(pattern, lower_line)
                if m:
                    try:
                        count = int(m.group(1))
                        if count >= 0:
                            self._server_players = count
                            return
                    except:
                        continue
        except:
            pass

    def _get_server_port(self):
        """获取服务器端口：优先取实际运行进程的监听端口，其次读 server.properties，最后回退 25565"""
        pid = getattr(self, '_pid', None)
        if pid:
            try:
                import psutil as _ps
                for conn in _ps.net_connections(kind='tcp'):
                    if conn.pid == pid and conn.status == _ps.CONN_LISTEN:
                        return conn.laddr.port
            except Exception:
                pass
        try:
            props_file = self._find_props_file()
            if props_file and os.path.exists(props_file):
                with open(props_file, 'r', encoding='utf-8', errors='replace') as f:
                    for line in f:
                        line = line.strip()
                        if line.startswith('server-port='):
                            port_str = line.split('=', 1)[1].strip()
                            try:
                                return int(port_str)
                            except:
                                pass
        except Exception:
            pass
        return 25565

    def _on_server_finished(self, exit_code, exit_status):
        self.console.append(f"\n服务器已停止 (退出码: {exit_code})")
        self._update_launch_btn()
        self.launch_btn.setEnabled(True)
        # 需求11：服务器从未正常启动却提前退出 => 崩溃提示
        crashed = (not self._server_started) and (exit_code != 0)
        self._server_started = False
        self._server_running = False
        self._server_players = 0
        self._online_players = []
        if getattr(self, 'auto_lianji_checkbox', None) and self.auto_lianji_checkbox.isChecked():
            QTimer.singleShot(2000, self._auto_stop_lianji)

        if hasattr(self, '_right_stack'):
            QTimer.singleShot(500, lambda: self._slide_console(show=False))

        # 直接从配置文件读取开关，避免依赖具体页面实例上的复选框
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        auto_backup = False
        auto_close = False
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                auto_backup = data.get('auto_backup_world', False)
                auto_close = data.get('auto_close_on_server_stop', False)
        except Exception:
            pass

        if auto_close:
            # 勾选了“关闭服务器后关闭软件”：先等备份做完再退出，否则备份会被强杀
            self._close_after_backup = True
            self._close_wait_start = time.time()
            if auto_backup:
                self._auto_backup_world()
            QTimer.singleShot(600, self._check_backup_then_close)
        elif auto_backup:
            self._auto_backup_world()

        show_toast("服务器停止", f"服务器已停止 (退出码: {exit_code})")

        if crashed:
            self._show_crash_dialog(exit_code)

    def _show_crash_dialog(self, exit_code):
        """需求11/12：服务器未正常启动时弹出崩溃提示（圆角对话框）。
        最上方标题“服务器崩溃”，中间显示该服务器 logs/latest.log 内容，
        提供 关闭 / 重启 / 打开日志文件 三个按钮。"""
        try:
            from PyQt5.QtWidgets import (QDialog, QVBoxLayout, QHBoxLayout,
                                         QLabel, QTextBrowser, QPushButton)
            server_folder = self._get_server_folder()
            latest_log = os.path.join(server_folder, 'logs', 'latest.log') if server_folder else ''
            log_text = ""
            if latest_log and os.path.exists(latest_log):
                try:
                    with open(latest_log, 'r', encoding='utf-8', errors='replace') as f:
                        lines = f.readlines()[-200:]
                    log_text = ''.join(lines)
                except Exception:
                    log_text = "（无法读取 latest.log）"
            else:
                log_text = f"（未找到日志文件：{latest_log}）"

            dlg = QDialog(self)
            dlg.setWindowTitle("服务器崩溃")
            dlg.setModal(True)
            dlg.setMinimumSize(720, 460)
            dlg.setStyleSheet("""
                QDialog { background-color: #2b2d31; border-radius: 14px; }
                QLabel#crashTitle { color: #ff5c5c; font-size: 20px; font-weight: bold; }
                QTextBrowser#crashLog {
                    background-color: #1e1e1e; color: #cccccc;
                    border: 1px solid #3c3c3c; border-radius: 8px;
                    font-family: Consolas, Monaco, monospace; font-size: 12px;
                }
                QPushButton { border-radius: 8px; padding: 8px 22px; font-size: 13px; }
                QPushButton#crashCloseBtn { background: #3a3d42; color: #e0e0e0; }
                QPushButton#crashCloseBtn:hover { background: #484b51; }
                QPushButton#crashRestartBtn { background: #4a90d9; color: #fff; }
                QPushButton#crashRestartBtn:hover { background: #5aa0e9; }
                QPushButton#crashLogBtn { background: #3a3d42; color: #e0e0e0; }
                QPushButton#crashLogBtn:hover { background: #484b51; }
            """)

            lay = QVBoxLayout(dlg)
            lay.setContentsMargins(20, 18, 20, 18)
            lay.setSpacing(12)

            title = QLabel("服务器崩溃")
            title.setObjectName("crashTitle")
            title.setAlignment(Qt.AlignCenter)
            lay.addWidget(title)

            log_view = QTextBrowser()
            log_view.setObjectName("crashLog")
            log_view.setPlainText(log_text)
            lay.addWidget(log_view, 1)

            btns = QHBoxLayout()
            btns.addStretch()

            close_btn = QPushButton("关闭")
            close_btn.setObjectName("crashCloseBtn")
            close_btn.setCursor(Qt.PointingHandCursor)
            close_btn.clicked.connect(dlg.accept)
            btns.addWidget(close_btn)

            restart_btn = QPushButton("重启（服务器）")
            restart_btn.setObjectName("crashRestartBtn")
            restart_btn.setCursor(Qt.PointingHandCursor)
            restart_btn.clicked.connect(lambda: (dlg.accept(), self._on_launch_clicked()))
            btns.addWidget(restart_btn)

            openlog_btn = QPushButton("打开日志文件")
            openlog_btn.setObjectName("crashLogBtn")
            openlog_btn.setCursor(Qt.PointingHandCursor)

            def _open_log():
                try:
                    dlg.accept()
                    if latest_log and os.path.exists(latest_log):
                        os.startfile(latest_log)
                    elif server_folder and os.path.isdir(server_folder):
                        logs_dir = os.path.join(server_folder, 'logs')
                        os.startfile(logs_dir if os.path.isdir(logs_dir) else server_folder)
                except Exception as e:
                    try:
                        self.console.append(f"[错误] 打开日志文件失败: {e}")
                    except Exception:
                        pass

            openlog_btn.clicked.connect(_open_log)
            btns.addWidget(openlog_btn)
            btns.addStretch()

            lay.addLayout(btns)
            dlg.exec_()
        except Exception as e:
            try:
                self.console.append(f"[错误] 崩溃提示显示失败: {e}")
            except Exception:
                pass

    def _close_app_with_animation(self):
        try:
            main_window = self.window()
            if main_window and hasattr(main_window, '_animate_close'):
                main_window._force_close = True
                main_window._animate_close()
        except Exception:
            pass
        # 兜底：无论动画是否成功触发，都确保在短时间内强制退出，避免卡死不关闭
        try:
            QTimer.singleShot(1500, self._force_quit_app)
        except Exception:
            self._force_quit_app()

    def _force_quit_app(self):
        try:
            app = QApplication.instance()
            if app is not None:
                app.quit()
        except Exception:
            pass
        # 事件循环仍未退出时，强制结束进程
        try:
            os._exit(0)
        except Exception:
            pass

    def _check_backup_then_close(self):
        # 关服后需要关闭软件时，等备份线程真正跑完再退，避免备份被绕过
        if not getattr(self, '_close_after_backup', False):
            return
        if getattr(self, '_backup_running', False):
            if time.time() - getattr(self, '_close_wait_start', time.time()) < 120:
                QTimer.singleShot(600, self._check_backup_then_close)
                return
        self._close_after_backup = False
        self._close_app_with_animation()

    def _auto_backup_world(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                if not data.get('auto_backup_world', False):
                    return
        except:
            return

        self._perform_backup()

    def _confirm_backup(self):
        dialog = ConfirmDialog("确认备份", "确定要备份当前存档吗？", self, "确定", "取消")
        if dialog.exec_():
            self._perform_backup()

    def _manual_backup(self):
        self._perform_backup()

    def _open_backup_folder(self):
        if not self._selected_core or not os.path.exists(self._selected_core):
            self.console.append('[错误] 请先选择服务器核心')
            return
        server_dir = os.path.dirname(self._selected_core)
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        bf_dir = os.path.join(server_dir, 'BF')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                custom_backup_path = data.get('backup_path', '')
                if custom_backup_path and os.path.isdir(custom_backup_path):
                    bf_dir = custom_backup_path
        except:
            pass
        if os.path.exists(bf_dir):
            try:
                if sys.platform == 'win32':
                    os.startfile(bf_dir)
                else:
                    subprocess.Popen(['xdg-open', bf_dir])
            except Exception as e:
                self.console.append(f'[错误] 无法打开文件夹: {e}')
        else:
            self.console.append('[提示] 备份文件夹不存在')

    def _perform_backup(self):
        if not getattr(self, '_backup_signal_connected', False):
            self.backup_finished_signal.connect(self._on_backup_finished)
            self._backup_signal_connected = True
        if not self._selected_core or not os.path.exists(self._selected_core):
            self.console.append("\n[备份] 请先选择服务器核心")
            show_toast("备份失败", "请先选择服务器核心", "error")
            return

        server_dir = os.path.dirname(self._selected_core)

        world_folders = []
        for item in os.listdir(server_dir):
            item_path = os.path.join(server_dir, item)
            if os.path.isdir(item_path):
                if item == 'world' or item.startswith('world_'):
                    world_folders.append(item_path)

        if not world_folders:
            self.console.append("\n[备份] 未找到存档文件夹")
            show_toast("备份失败", "未找到存档文件夹", "error")
            return

        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        bf_dir = os.path.join(server_dir, 'BF')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                custom_backup_path = data.get('backup_path', '')
                if custom_backup_path and os.path.isdir(custom_backup_path):
                    bf_dir = custom_backup_path
        except:
            pass

        os.makedirs(bf_dir, exist_ok=True)

        from datetime import datetime
        now = datetime.now()
        timestamp = now.strftime('%Y%m%d_%H%M%S')

        # 计算所有待备份文件总大小，用于进度显示
        total_size = 0
        for world_path in world_folders:
            for root, dirs, files in os.walk(world_path):
                for file in files:
                    try:
                        total_size += os.path.getsize(os.path.join(root, file))
                    except:
                        pass

        # 在“下载任务”管理器里登记一个进度任务（备份中）
        dm = DownloadManager.instance()
        task_id = dm.add_progress_task("备份服务器存档", on_finished=None)

        # 后台线程执行压缩，避免界面阻塞
        def _do_backup():
            import zipfile
            done_size = 0
            ok = True
            err_msg = ""
            try:
                for world_path in world_folders:
                    world_name = os.path.basename(world_path)
                    zip_name = f"{world_name}_{timestamp}.zip"
                    zip_path = os.path.join(bf_dir, zip_name)
                    with zipfile.ZipFile(zip_path, 'w', zipfile.ZIP_DEFLATED) as zipf:
                        for root, dirs, files in os.walk(world_path):
                            for file in files:
                                file_path = os.path.join(root, file)
                                arcname = os.path.relpath(file_path, world_path)
                                zipf.write(file_path, arcname)
                                try:
                                    done_size += os.path.getsize(file_path)
                                except:
                                    pass
                                dm.update_progress_task(task_id, done_size, max(total_size, 1))
                    self.console.append(f"\n[备份] 已备份存档: {world_name} -> {zip_path}")
                dm.finish_progress_task(task_id, True)
                self.console.append("\n[备份] 全部存档备份完成")
            except Exception as e:
                ok = False
                err_msg = str(e)
                self.console.append(f"\n[备份] 备份失败: {e}")
                try:
                    dm.finish_progress_task(task_id, False, err_msg)
                except:
                    pass
            finally:
                # 无论成功、失败还是无存档，都必须通知完成，确保 _backup_running 被重置、关闭流程继续
                self.backup_finished_signal.emit(ok, err_msg)

        self._backup_running = True
        threading.Thread(target=_do_backup, daemon=True).start()
        # 自动打开下载任务界面展示进度
        try:
            mw = self.window()
            if hasattr(mw, 'show_download_manager'):
                mw.show_download_manager()
        except:
            pass

    def _on_backup_finished(self, success, msg):
        self._backup_running = False
        if success:
            show_toast("备份成功", "服务器存档备份完成")
        else:
            show_toast("备份失败", f"备份失败: {msg}", "error")

    def _get_server_folder(self):
        if not self._selected_core or not os.path.exists(self._selected_core):
            return None
        return os.path.dirname(self._selected_core)

    def _find_eula_file(self):
        server_folder = self._get_server_folder()
        if not server_folder:
            return None
        eula_file = os.path.join(server_folder, 'eula.txt')
        if os.path.exists(eula_file):
            return eula_file
        parts = server_folder.split(os.sep)
        for i in range(len(parts), 0, -1):
            parent = os.sep.join(parts[:i])
            eula_file = os.path.join(parent, 'eula.txt')
            if os.path.exists(eula_file):
                return eula_file
        return None

    def _find_props_file(self):
        """递归向上查找 server.properties（和 eula.txt 一样的查找逻辑）"""
        server_folder = self._get_server_folder()
        if not server_folder:
            return None
        props_file = os.path.join(server_folder, 'server.properties')
        if os.path.exists(props_file):
            return props_file
        parts = server_folder.split(os.sep)
        for i in range(len(parts), 0, -1):
            parent = os.sep.join(parts[:i])
            props_file = os.path.join(parent, 'server.properties')
            if os.path.exists(props_file):
                return props_file
        return None

    def _toggle_eula(self):
        eula_file = self._find_eula_file()
        if not eula_file:
            self.eula_btn.setText("EULA: 不同意")
            return
        current = self._read_eula(eula_file)
        new_val = not current
        try:
            if os.path.exists(eula_file):
                with open(eula_file, 'r', encoding='utf-8-sig') as f:
                    content = f.read()
            else:
                content = '#EULA\n'
            import re
            if re.search(r'eula\s*=', content, re.IGNORECASE):
                content = re.sub(r'eula\s*=\s*.*', f'eula={str(new_val).lower()}', content, flags=re.IGNORECASE)
            else:
                content += f'\neula={str(new_val).lower()}\n'
            with open(eula_file, 'w', encoding='utf-8') as f:
                f.write(content)
        except Exception as e:
            try:
                with open(eula_file, 'w', encoding='utf-8') as f:
                    f.write(f"eula={'true' if new_val else 'false'}\n")
            except:
                pass
        self._update_eula_btn()
        if new_val:
            show_toast("EULA", "已同意 EULA")
        else:
            show_toast("EULA", "已取消 EULA 同意", "warning")

    def _read_eula(self, eula_file):
        if not os.path.exists(eula_file):
            return False
        try:
            with open(eula_file, 'r', encoding='utf-8-sig') as f:
                content = f.read()
            import re
            match = re.search(r'eula\s*=\s*(.+)', content, re.IGNORECASE)
            if match:
                val = match.group(1).strip().lower()
                return val == 'true'
        except:
            try:
                with open(eula_file, 'r', encoding='gbk') as f:
                    content = f.read()
                import re
                match = re.search(r'eula\s*=\s*(.+)', content, re.IGNORECASE)
                if match:
                    val = match.group(1).strip().lower()
                    return val == 'true'
            except:
                pass
        return False

    def _update_eula_btn(self):
        eula_file = self._find_eula_file()
        if not eula_file:
            self.eula_btn.setText("EULA: 不同意")
            return
        agreed = self._read_eula(eula_file)
        self.eula_btn.setText(f"EULA: {'同意' if agreed else '不同意'}")

    def _save_selected_core(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        read_success = False
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
                read_success = True
        except Exception as e:
            print(f"[KGMCQD] _save_selected_core 读取失败: {e}")
            # 读取失败时不要写回，避免覆盖其他配置
            return
        data['selected_core'] = self._selected_core
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"[KGMCQD] _save_selected_core 成功: {self._selected_core}")
        except Exception as e:
            print(f"[KGMCQD] _save_selected_core 写入失败: {e}")

    def _load_selected_core(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self._selected_core = data.get('selected_core', '')
        except:
            self._selected_core = ''
        self._update_launch_btn()
        self._update_eula_btn()

    def _save_selected_jdk(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except Exception as e:
            print(f"[KGMCQD] _save_selected_jdk 读取失败: {e}")
            return
        data['selected_jdk'] = self._selected_jdk
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"[KGMCQD] _save_selected_jdk 成功: {self._selected_jdk}")
        except Exception as e:
            print(f"[KGMCQD] _save_selected_jdk 写入失败: {e}")

    def _load_selected_jdk(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self._selected_jdk = data.get('selected_jdk', '')
        except:
            self._selected_jdk = ''
        self._update_jdk_btn()

    def _load_auto_start_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self.auto_start_checkbox.setChecked(data.get('auto_start_server', False))
        except:
            pass

    def _on_auto_start_changed(self, checked):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['auto_start_server'] = checked
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _check_auto_start(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                if data.get('auto_start_server', False):
                    QTimer.singleShot(1000, self._on_launch_clicked)
        except:
            pass

    def _load_switch_resource_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self.switch_resource_checkbox.setChecked(data.get('switch_resource_on_start', False))
        except:
            pass

    def _on_switch_resource_changed(self, checked):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['switch_resource_on_start'] = checked
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _load_auto_close_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self.auto_close_checkbox.setChecked(data.get('auto_close_on_server_stop', False))
        except:
            pass

    def _on_auto_close_changed(self, checked):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['auto_close_on_server_stop'] = checked
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _load_auto_backup_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self.auto_backup_checkbox.setChecked(data.get('auto_backup_world', False))
        except:
            pass

    def _on_auto_backup_changed(self, checked):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['auto_backup_world'] = checked
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _load_auto_lianji_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self.auto_lianji_checkbox.setChecked(data.get('auto_lianji', False))
        except:
            pass

    def _on_auto_lianji_changed(self, checked):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['auto_lianji'] = checked
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _auto_open_lianji_flow(self):
        """开关服务器（自动开关联机）：服务器开启完毕 -> 进入资源界面 -> 等 2 秒 -> 开启联机。"""
        try:
            if not self.auto_lianji_checkbox.isChecked():
                return
            self._switch_to_resource_page()
            QTimer.singleShot(2000, self._auto_start_lianji)
        except Exception:
            pass

    def _auto_start_lianji(self):
        """开关服务器（自动开关联机）：服务器启动完成后自动开启陶瓦联机。"""
        try:
            if not self.auto_lianji_checkbox.isChecked():
                return
            main_window = self.window()
            if main_window is None or not hasattr(main_window, 'pages'):
                return
            for p in main_window.pages:
                if isinstance(p, LianjiPage) and hasattr(p, 'terracotta_page'):
                    p.terracotta_page._start_hosting()
                    return
        except Exception:
            pass

    def _auto_stop_lianji(self):
        """开关服务器（自动开关联机）：服务器停止时自动关闭陶瓦联机。"""
        try:
            main_window = self.window()
            if main_window is None or not hasattr(main_window, 'pages'):
                return
            for p in main_window.pages:
                if isinstance(p, LianjiPage) and hasattr(p, 'terracotta_page'):
                    p.terracotta_page._stop_hosting()
                    return
        except Exception:
            pass

    def _switch_to_resource_page(self):
        try:
            main_window = self.window()
            if main_window and hasattr(main_window, 'stack'):
                for i in range(main_window.stack.count()):
                    widget = main_window.stack.widget(i)
                    if widget and hasattr(widget, 'objectName') and widget.objectName() == 'resourcePage':
                        main_window.stack.setCurrentIndex(i)
                        if hasattr(main_window, 'tab_bar'):
                            main_window.tab_bar._on_tab_clicked(0)
                        return
        except Exception as e:
            try:
                self.console.append(f"[错误] 切换页面失败: {e}")
            except:
                pass


class ServerSelectPage(QWidget):
    back_clicked = pyqtSignal()
    core_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("serverSelectPage")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(12)

        top_bar = QHBoxLayout()
        back_btn = QPushButton("< 返回")
        back_btn.setObjectName("backBtn")
        back_btn.setFixedSize(70, 30)
        back_btn.clicked.connect(self.back_clicked.emit)
        top_bar.addWidget(back_btn)

        title_label = QLabel("选择服务器核心")
        title_label.setObjectName("detailTitle")
        top_bar.addSpacing(10)
        top_bar.addWidget(title_label)
        top_bar.addStretch()

        select_jar_btn = QPushButton("选择 jar 文件")
        select_jar_btn.setObjectName("launchBtn")
        select_jar_btn.setFixedHeight(34)
        select_jar_btn.setCursor(Qt.PointingHandCursor)
        select_jar_btn.clicked.connect(self._select_jar_file)
        top_bar.addWidget(select_jar_btn)

        main_layout.addLayout(top_bar)

        body = QHBoxLayout()
        body.setSpacing(15)

        left_panel = QFrame()
        left_panel.setObjectName("leftPanel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)

        left_title = QLabel("服务器文件夹")
        left_title.setObjectName("categoryLabel")
        left_layout.addWidget(left_title)

        hint_label = QLabel("提示：请选择服务器文件夹")
        hint_label.setObjectName("panelLabel")
        hint_label.setWordWrap(True)
        hint_label.setStyleSheet("color: #e67e22; font-size: 12px; padding: 4px;")
        left_layout.addWidget(hint_label)

        self.folder_container = QWidget()
        self.folder_layout = QVBoxLayout(self.folder_container)
        self.folder_layout.setContentsMargins(0, 0, 0, 0)
        self.folder_layout.setSpacing(6)
        self.folder_layout.setAlignment(Qt.AlignTop)

        folder_scroll = QScrollArea()
        folder_scroll.setWidgetResizable(True)
        folder_scroll.setFrameShape(QFrame.NoFrame)
        folder_scroll.setWidget(self.folder_container)

        left_layout.addWidget(folder_scroll)

        # 删除"添加文件夹"按钮——用户不需要文件夹管理功能
        # add_btn = QPushButton("添加文件夹")
        # add_btn.setObjectName("searchBtn")
        # add_btn.setFixedHeight(36)
        # add_btn.clicked.connect(self._add_folder)
        # left_layout.addWidget(add_btn)

        body.addWidget(left_panel, 1)

        right_panel = QFrame()
        right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.setSpacing(8)

        right_title = QLabel("服务器核心")
        right_title.setObjectName("categoryLabel")
        right_layout.addWidget(right_title)

        self.core_container = QWidget()
        self.core_layout = QVBoxLayout(self.core_container)
        self.core_layout.setContentsMargins(0, 0, 0, 0)
        self.core_layout.setSpacing(6)
        self.core_layout.setAlignment(Qt.AlignTop)

        core_scroll = QScrollArea()
        core_scroll.setWidgetResizable(True)
        core_scroll.setFrameShape(QFrame.NoFrame)
        core_scroll.setWidget(self.core_container)

        right_layout.addWidget(core_scroll)

        body.addWidget(right_panel, 3)

        main_layout.addLayout(body, 1)

        self._folders = []
        self._selected_folder = ""
        self._selected_core = ""
        self._load_folders()

    def refresh_folders(self):
        self._load_folders()

    def _load_folders(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        self._folders = []
        custom_cores = []
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self._folders = data.get('server_folders', [])
                self._selected_core = data.get('selected_core', '')
                custom_cores = data.get('custom_cores', [])
        except:
            pass

        while self.folder_layout.count():
            item = self.folder_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        server_dir = os.path.join(base_dir, 'server')
        fixed_item = self._create_folder_item(server_dir, fixed=True)
        self.folder_layout.addWidget(fixed_item)

        for folder in self._folders:
            if os.path.exists(folder):
                user_item = self._create_folder_item(folder, fixed=False)
                self.folder_layout.addWidget(user_item)

        for core_path in custom_cores:
            if os.path.exists(core_path):
                core_item = self._create_folder_item(core_path, fixed=False, is_core=True)
                self.folder_layout.addWidget(core_item)

        self.folder_layout.addStretch()

        # 延迟调用，避免在页面构建过程中触发刷新导致控件被销毁
        QTimer.singleShot(0, lambda: self._on_folder_clicked(server_dir))

    def _create_folder_item(self, folder_path, fixed=True, is_core=False):
        frame = QFrame()
        frame.setObjectName("serverFolderItem")
        frame.setProperty("folder_path", folder_path)
        frame.setProperty("fixed", fixed)

        layout = QHBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        if is_core:
            name = os.path.basename(folder_path)
        else:
            name = os.path.basename(folder_path) if os.path.basename(folder_path) else folder_path
            if os.path.basename(folder_path).lower() == 'bin':
                parent = os.path.dirname(folder_path)
                name = os.path.basename(parent) if os.path.basename(parent) else parent

        name_btn = QPushButton(name)
        name_btn.setCursor(Qt.PointingHandCursor)
        name_btn.setObjectName("folderNameBtn")
        name_btn.clicked.connect(lambda checked, fp=folder_path, f=fixed, ic=is_core: self._on_folder_clicked(fp, fixed=f, is_core=ic))
        layout.addWidget(name_btn, 1)

        if fixed:
            hint = QLabel("自动扫描")
            hint.setStyleSheet("color: #28a745; font-size: 10px; border: none; background: transparent; padding: 0px 4px;")
            layout.addWidget(hint)
        elif is_core:
            tag = QLabel("自定义核心")
            tag.setStyleSheet("color: #4a90d9; font-size: 10px; border: none; background: transparent; padding: 0px 4px;")
            layout.addWidget(tag)
            del_btn = QPushButton("× 删除")
            del_btn.setFixedHeight(26)
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.setStyleSheet("")
            del_btn.clicked.connect(lambda checked, fp=folder_path: self._remove_core(fp))
            layout.addWidget(del_btn)
        else:
            del_btn = QPushButton("× 删除")
            del_btn.setFixedHeight(26)
            del_btn.setCursor(Qt.PointingHandCursor)
            del_btn.setStyleSheet("")
            del_btn.clicked.connect(lambda checked, fp=folder_path: self._remove_folder(fp))
            layout.addWidget(del_btn)

        return frame

    def _update_folder_styles(self):
        for i in range(self.folder_layout.count()):
            item = self.folder_layout.itemAt(i)
            if item and item.widget():
                w = item.widget()
                fp = w.property("folder_path")
                if fp == self._selected_folder:
                    w.setStyleSheet("background-color: rgba(128,128,128,35); border-radius: 8px; border: 2px solid #888888;")
                else:
                    w.setStyleSheet("background-color: transparent; border-radius: 8px; border: 1px solid transparent;")

    def _on_folder_clicked(self, folder_path, fixed=True, is_core=False):
        print(f"[KGMCQD] _on_folder_clicked: {folder_path}, fixed={fixed}, is_core={is_core}")
        if is_core:
            self._selected_core = folder_path
            self._selected_folder = os.path.dirname(folder_path)
            self.core_selected.emit(folder_path)
            self._refresh_core_list()
            return
        self._selected_folder = folder_path
        self._update_folder_styles()
        if fixed:
            self._refresh_core_list()
        else:
            self._select_jar_file()

    def _refresh_core_list(self):
        while self.core_layout.count():
            item = self.core_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self._selected_folder or not os.path.exists(self._selected_folder):
            empty = QLabel("请选择文件夹")
            empty.setObjectName("panelLabel")
            empty.setAlignment(Qt.AlignCenter)
            self.core_layout.addWidget(empty)
            self.core_layout.addStretch()
            return

        jars = []
        try:
            # 精确扫描固定两层结构：server\版本类型\版本号\服务器核心.jar
            # 规则：
            #  1. 只认“版本目录内直接存在”的 jar，作为服务器核心；
            #  2. 绝不进入版本目录下的其他子文件夹（mods/plugins 等），
            #     也不扫更深的目录，避免把模组文件当核心导致错乱；
            #  3. 版本目录里若有多个 jar，全部列出（用户可自选），
            #     修复“多核心只检测到一个”的问题。

            def _find_jars_in_dir(d):
                try:
                    return [f for f in sorted(os.listdir(d))
                            if f.lower().endswith('.jar')
                            and os.path.isfile(os.path.join(d, f))]
                except Exception:
                    return []

            # jar 直接放在所选目录里（自定义场景）
            for entry in _find_jars_in_dir(self._selected_folder):
                jars.append(('server', entry))

            # server\版本类型\版本号\核心.jar
            for type_name in sorted(os.listdir(self._selected_folder)):
                type_dir = os.path.join(self._selected_folder, type_name)
                if not os.path.isdir(type_dir):
                    continue
                for ver_name in sorted(os.listdir(type_dir)):
                    ver_dir = os.path.join(type_dir, ver_name)
                    if not os.path.isdir(ver_dir):
                        continue
                    ver_jars = _find_jars_in_dir(ver_dir)
                    if not ver_jars:
                        continue
                    # 一个版本下可能同时有多个核心（不同前缀/不同厂商），全部列出
                    for jf in ver_jars:
                        jars.append(('server', os.path.join(type_name, ver_name, jf)))

            jars.sort(key=lambda x: x[1])
        except Exception as e:
            print(f"扫描核心文件失败: {e}")

        if not jars:
            empty = QLabel("未找到核心文件")
            empty.setObjectName("panelLabel")
            empty.setAlignment(Qt.AlignCenter)
            self.core_layout.addWidget(empty)
            self.core_layout.addStretch()
            return

        for jar_type, jar_path in jars:
            core_item = self._create_core_item(jar_path, jar_type)
            self.core_layout.addWidget(core_item)

        self.core_layout.addStretch()

    def _create_core_item(self, jar_name, jar_type='server'):
        frame = QFrame()
        frame.setObjectName("coreItem")
        frame.setCursor(Qt.PointingHandCursor)
        frame.setProperty("jar_name", jar_name)

        if jar_type == 'custom':
            full_path = jar_name
        else:
            full_path = os.path.join(self._selected_folder, jar_name)
        is_selected = self._selected_core == full_path

        if is_selected:
            frame.setStyleSheet("background-color: rgba(128,128,128,35); border-radius: 8px; border: 2px solid #888888;")
        else:
            frame.setStyleSheet("background-color: transparent; border-radius: 8px; border: 1px solid transparent;")

        layout = QHBoxLayout(frame)
        layout.setContentsMargins(12, 10, 12, 10)

        display_name = os.path.basename(jar_name) if os.sep not in jar_name and '/' not in jar_name else jar_name
        label = QLabel(display_name)
        label.setObjectName("listItemLabel")
        layout.addWidget(label)

        if jar_type == 'custom':
            tag = QLabel("自定义")
            tag.setStyleSheet("color: #4a90d9; font-size: 10px; border: none; background: transparent;")
            layout.addWidget(tag)

        frame.mousePressEvent = lambda e, j=jar_name, t=jar_type: self._on_core_clicked(j, t)
        return frame

    def _on_core_clicked(self, jar_name, jar_type='server'):
        if jar_type == 'custom':
            full_path = jar_name
        else:
            full_path = os.path.join(self._selected_folder, jar_name)
        self._selected_core = full_path
        self.core_selected.emit(full_path)
        self._refresh_core_list()

    def _select_jar_file(self):
        """直接通过文件对话框选择 jar 文件"""
        print("[KGMCQD] _select_jar_file 被调用")
        jar_path, _ = QFileDialog.getOpenFileName(
            self, "选择服务器核心 jar 文件", "", "Java 可执行文件 (*.jar)"
        )
        if jar_path:
            print(f"[KGMCQD] 用户选择了: {jar_path}")
            self._selected_core = jar_path
            self._selected_folder = os.path.dirname(jar_path)
            self._save_jar_selection()
            self.core_selected.emit(jar_path)
            # 返回主页
            self.back_clicked.emit()
        else:
            print("[KGMCQD] 用户取消了文件选择")

    def _remove_core(self, core_path):
        """从 custom_cores 列表中删除自定义核心"""
        print(f"[KGMCQD] _remove_core 被调用: {core_path}")
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
                        custom_cores = data.get('custom_cores', [])
                        if core_path in custom_cores:
                            custom_cores.remove(core_path)
                            data['custom_cores'] = custom_cores
                            with open(config_file, 'w', encoding='utf-8') as f:
                                json.dump(data, f, ensure_ascii=False, indent=2)
                            print(f"[KGMCQD] 自定义核心已删除: {core_path}")
                            self._load_folders()
        except Exception as e:
            print(f"[KGMCQD] 删除自定义核心失败: {e}")

    def _save_jar_selection(self):
        """保存通过文件对话框选择的 jar 路径到配置（添加到 custom_cores 列表）"""
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except Exception as e:
            print(f"[KGMCQD] 读取配置失败: {e}")
            return
        data['selected_core'] = self._selected_core
        # 添加到 custom_cores 列表（去重）
        custom_cores = list(data.get('custom_cores', []))
        if self._selected_core not in custom_cores:
            custom_cores.append(self._selected_core)
        data['custom_cores'] = custom_cores
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
            print(f"[KGMCQD] 已保存核心选择: {self._selected_core}")
        except Exception as e:
            print(f"[KGMCQD] 保存配置失败: {e}")


class JDKSelectPage(QWidget):
    back_clicked = pyqtSignal()
    jdk_selected = pyqtSignal(str)

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("jdkSelectPage")

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(12)

        top_bar = QHBoxLayout()
        back_btn = QPushButton("< 返回")
        back_btn.setObjectName("backBtn")
        back_btn.setFixedSize(70, 30)
        back_btn.clicked.connect(self.back_clicked.emit)
        top_bar.addWidget(back_btn)
        top_bar.addStretch()
        main_layout.addLayout(top_bar)

        content_layout = QHBoxLayout()
        content_layout.setSpacing(15)

        left_panel = QFrame()
        left_panel.setObjectName("leftPanel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)
        left_layout.setAlignment(Qt.AlignTop)

        hint_label = QLabel("提示：请选择JDK的bin文件夹")
        hint_label.setObjectName("panelLabel")
        hint_label.setWordWrap(True)
        hint_label.setStyleSheet("color: #e67e22; font-size: 12px; padding: 4px;")
        left_layout.addWidget(hint_label)

        self.folder_layout = QVBoxLayout()
        self.folder_layout.setSpacing(5)
        left_layout.addLayout(self.folder_layout)

        add_btn = QPushButton("+ 添加JDK文件夹")
        add_btn.setObjectName("searchBtn")
        add_btn.setFixedHeight(32)
        add_btn.clicked.connect(self._add_folder)
        left_layout.addWidget(add_btn)

        left_layout.addStretch()

        right_panel = QFrame()
        right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(10, 10, 10, 10)

        self.core_layout = QVBoxLayout()
        self.core_layout.setSpacing(5)
        self.core_layout.addStretch()
        right_layout.addLayout(self.core_layout)

        content_layout.addWidget(left_panel, 1)
        content_layout.addWidget(right_panel, 3)

        main_layout.addLayout(content_layout)

        self._folders = []
        self._selected_folder = ""
        self._selected_jdk = ""

        self._load_folders()

    def refresh_folders(self):
        self._load_folders()

    def _load_folders(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        self._folders = []
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self._folders = data.get('jdk_folders', [])
                self._selected_jdk = data.get('selected_jdk', '')
        except:
            pass

        while self.folder_layout.count():
            item = self.folder_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        jdk_dir = os.path.join(base_dir, 'jdk')
        fixed_item = self._create_folder_item(jdk_dir, fixed=True)
        self.folder_layout.addWidget(fixed_item)

        for folder in self._folders:
            if os.path.exists(folder):
                user_item = self._create_folder_item(folder, fixed=False)
                self.folder_layout.addWidget(user_item)

        self.folder_layout.addStretch()

        self._on_folder_clicked(jdk_dir)

    def _create_folder_item(self, folder_path, fixed=True):
        frame = QFrame()
        frame.setObjectName("serverFolderItem")
        frame.setCursor(Qt.PointingHandCursor)
        frame.setProperty("folder_path", folder_path)

        layout = QHBoxLayout(frame)
        layout.setContentsMargins(10, 8, 10, 8)
        layout.setSpacing(8)

        name = os.path.basename(folder_path) if os.path.basename(folder_path) else folder_path
        if os.path.basename(folder_path).lower() == 'bin':
            parent = os.path.dirname(folder_path)
            name = os.path.basename(parent) if os.path.basename(parent) else parent
        label = QLabel(name)
        label.setObjectName("listItemLabel")
        layout.addWidget(label, 1)

        if not fixed:
            del_btn = QPushButton("×")
            del_btn.setFixedSize(22, 22)
            del_btn.setStyleSheet("")
            del_btn.clicked.connect(lambda checked, fp=folder_path: self._remove_folder(fp))
            layout.addWidget(del_btn)

        frame.mousePressEvent = lambda e, fp=folder_path: self._on_folder_clicked(fp)
        return frame

    def _update_folder_styles(self):
        for i in range(self.folder_layout.count()):
            item = self.folder_layout.itemAt(i)
            if item and item.widget():
                w = item.widget()
                fp = w.property("folder_path")
                if fp == self._selected_folder:
                    w.setStyleSheet("background-color: rgba(128,128,128,35); border-radius: 8px; border: 2px solid #888888;")
                else:
                    w.setStyleSheet("background-color: transparent; border-radius: 8px; border: 1px solid transparent;")

    def _on_folder_clicked(self, folder_path):
        self._selected_folder = folder_path
        self._update_folder_styles()
        self._refresh_jdk_list()

    def _refresh_jdk_list(self):
        while self.core_layout.count():
            item = self.core_layout.takeAt(0)
            if item.widget():
                item.widget().deleteLater()

        if not self._selected_folder or not os.path.exists(self._selected_folder):
            empty = QLabel("请选择文件夹")
            empty.setObjectName("panelLabel")
            empty.setAlignment(Qt.AlignCenter)
            self.core_layout.addWidget(empty)
            self.core_layout.addStretch()
            return

        jdk_list = []
        try:
            java_exe = os.path.join(self._selected_folder, 'java.exe')
            if os.path.exists(java_exe):
                jdk_root = os.path.dirname(self._selected_folder)
                jdk_list.append(jdk_root)
            else:
                for root, dirs, files in os.walk(self._selected_folder):
                    if 'bin' in dirs or 'bin' in files:
                        bin_path = os.path.join(root, 'bin')
                        if os.path.isdir(bin_path):
                            java_exe = os.path.join(bin_path, 'java.exe')
                            if os.path.exists(java_exe):
                                jdk_list.append(root)
                        continue
            jdk_list.sort()
        except Exception as e:
            pass

        if not jdk_list:
            empty = QLabel("未找到JDK")
            empty.setObjectName("panelLabel")
            empty.setAlignment(Qt.AlignCenter)
            self.core_layout.addWidget(empty)
            self.core_layout.addStretch()
            return

        for jdk_path in jdk_list:
            jdk_item = self._create_jdk_item(jdk_path)
            self.core_layout.addWidget(jdk_item)

        self.core_layout.addStretch()

    def _create_jdk_item(self, jdk_path):
        frame = QFrame()
        frame.setObjectName("coreItem")
        frame.setCursor(Qt.PointingHandCursor)
        frame.setProperty("jdk_path", jdk_path)

        is_selected = self._selected_jdk == jdk_path

        if is_selected:
            frame.setStyleSheet("background-color: rgba(128,128,128,35); border-radius: 8px; border: 2px solid #888888;")
        else:
            frame.setStyleSheet("background-color: transparent; border-radius: 8px; border: 1px solid transparent;")

        layout = QHBoxLayout(frame)
        layout.setContentsMargins(12, 10, 12, 10)

        display_name = os.path.basename(jdk_path)
        label = QLabel(display_name)
        label.setObjectName("listItemLabel")
        layout.addWidget(label)

        frame.mousePressEvent = lambda e, j=jdk_path: self._on_jdk_clicked(j)
        return frame

    def _on_jdk_clicked(self, jdk_path):
        self._selected_jdk = jdk_path
        self.jdk_selected.emit(jdk_path)
        self._refresh_jdk_list()

    def _add_folder(self):
        folder = QFileDialog.getExistingDirectory(self, "选择JDK的bin文件夹")
        if folder:
            base_dir = get_app_dir()
            jdk_dir = os.path.join(base_dir, 'jdk')
            if folder == jdk_dir or folder in self._folders:
                return
            self._folders.append(folder)
            self._save_folders()
            self._load_folders()

    def _remove_folder(self, folder_path):
        if folder_path in self._folders:
            self._folders.remove(folder_path)
            self._save_folders()
            self._load_folders()

    def _save_folders(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
        except:
            pass
        data['jdk_folders'] = self._folders
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass


class SystemMonitor:
    def __init__(self):
        self._gpu_info_cache = None
        self._gpu_cache_time = 0
        self._prev_cpu = None
        self._has_psutil = self._test_psutil()

    def _test_psutil(self):
        # 必须真正能调用才算可用；用户的系统 python 里 psutil 被截断，import 成功但无 cpu_percent
        try:
            import psutil
            if not hasattr(psutil, 'cpu_percent') or not hasattr(psutil, 'virtual_memory'):
                return False
            psutil.cpu_percent()
            psutil.virtual_memory()
            return True
        except Exception:
            return False

    def get_cpu_percent(self):
        # Windows 优先用原生 ctypes（稳定且无需 psutil）
        if sys.platform == 'win32':
            return self._get_win_cpu()
        if self._has_psutil:
            try:
                return self._psutil.cpu_percent()
            except Exception:
                pass
        return self._get_linux_cpu()

    def _get_win_cpu(self):
        try:
            import ctypes
            from ctypes import wintypes
            k = ctypes.windll.kernel32
            class FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]
            def f2i(ft):
                return (ft.dwHighDateTime << 32) | ft.dwLowDateTime
            idle, kernel, user = FILETIME(), FILETIME(), FILETIME()
            if k.GetSystemTimes(ctypes.byref(idle), ctypes.byref(kernel), ctypes.byref(user)):
                cur = (f2i(idle), f2i(kernel), f2i(user))
                if self._prev_cpu is not None:
                    idle_d = cur[0] - self._prev_cpu[0]
                    kern_d = cur[1] - self._prev_cpu[1]
                    user_d = cur[2] - self._prev_cpu[2]
                    self._prev_cpu = cur
                    # Windows 的 kernel 时间已包含 idle 时间，
                    # 整机占用率 = (kern+user-idle)/(kern+user)
                    busy = kern_d + user_d
                    if busy > 0:
                        return round(max(0.0, (busy - idle_d) * 100.0 / busy), 1)
                self._prev_cpu = cur
        except Exception:
            pass
        return 0

    def _get_linux_cpu(self):
        try:
            with open('/proc/stat', 'r') as f:
                line = f.readline()
            fields = list(map(int, line.split()[1:5]))
            return 0
        except:
            return 0

    def get_memory_percent(self):
        if sys.platform == 'win32':
            return self._get_win_memory()
        if self._has_psutil:
            try:
                return self._psutil.virtual_memory().percent
            except Exception:
                pass
        return self._get_linux_memory()

    def _get_win_memory(self):
        try:
            import ctypes
            from ctypes import wintypes
            class MEMORYSTATUSEX(ctypes.Structure):
                _fields_ = [
                    ("dwLength", wintypes.DWORD),
                    ("dwMemoryLoad", wintypes.DWORD),
                    ("ullTotalPhys", ctypes.c_ulonglong),
                    ("ullAvailPhys", ctypes.c_ulonglong),
                    ("ullTotalPageFile", ctypes.c_ulonglong),
                    ("ullAvailPageFile", ctypes.c_ulonglong),
                    ("ullTotalVirtual", ctypes.c_ulonglong),
                    ("ullAvailVirtual", ctypes.c_ulonglong),
                    ("ullAvailExtendedVirtual", ctypes.c_ulonglong),
                ]
            mem = MEMORYSTATUSEX()
            mem.dwLength = ctypes.sizeof(MEMORYSTATUSEX)
            ctypes.windll.kernel32.GlobalMemoryStatusEx(ctypes.byref(mem))
            return mem.dwMemoryLoad
        except:
            return 0

    def _get_linux_memory(self):
        try:
            with open('/proc/meminfo', 'r') as f:
                content = f.read()
            total = 0
            available = 0
            for line in content.split('\n'):
                if line.startswith('MemTotal:'):
                    total = int(line.split()[1]) * 1024
                elif line.startswith('MemAvailable:'):
                    available = int(line.split()[1]) * 1024
            if total > 0:
                return round((total - available) / total * 100, 1)
        except:
            pass
        return 0

    def get_disk_percent(self):
        try:
            import shutil
            if sys.platform == 'win32':
                drive = os.path.splitdrive(os.getcwd())[0] + os.sep
                if not drive or drive == os.sep:
                    drive = 'C:\\'
            else:
                drive = '/'
            usage = shutil.disk_usage(drive)
            return round(usage.used / usage.total * 100, 1)
        except:
            return 0

    def get_gpu_info(self):
        now = time.time()
        if self._gpu_info_cache is not None and (now - self._gpu_cache_time) < 60:
            return self._gpu_info_cache

        info = self._detect_gpu()
        self._gpu_info_cache = info
        self._gpu_cache_time = now
        return info

    def _detect_gpu(self):
        if sys.platform == 'win32':
            info = self._detect_gpu_win_registry()
            if info:
                return info

            info = self._detect_gpu_win_wmic()
            if info:
                return info

            info = self._detect_gpu_win_dxdiag()
            if info:
                return info

        try:
            nvidia_path = os.path.join(os.environ.get('ProgramFiles', 'C:\\Program Files'), 'NVIDIA Corporation', 'NVSMI', 'nvidia-smi.exe')
            if os.path.exists(nvidia_path):
                import subprocess
                result = subprocess.run(
                    [nvidia_path, '--query-gpu=utilization.gpu,memory.used,memory.total,name',
                     '--format=csv,noheader,nounits'],
                    capture_output=True, text=True, timeout=2,
                    **_hidden_subprocess_kwargs())
                if result.returncode == 0 and result.stdout.strip():
                    line = result.stdout.strip().split('\n')[0]
                    parts = [p.strip() for p in line.split(',')]
                    if len(parts) >= 4:
                        return {
                            'name': parts[3],
                            'percent': int(float(parts[0])),
                            'used': int(float(parts[1])),
                            'total': int(float(parts[2]))
                        }
        except:
            pass

        return None

    def _detect_gpu_win_registry(self):
        try:
            import winreg
            key_path = r"SYSTEM\ControlSet001\Control\Class\{4d36e968-e325-11ce-bfc1-08002be10318}"
            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, key_path) as key:
                i = 0
                while True:
                    try:
                        subkey_name = winreg.EnumKey(key, i)
                        if subkey_name.startswith('00'):
                            subkey_path = key_path + '\\' + subkey_name
                            with winreg.OpenKey(winreg.HKEY_LOCAL_MACHINE, subkey_path) as subkey:
                                try:
                                    name, _ = winreg.QueryValueEx(subkey, 'DriverDesc')
                                    adapter_ram, _ = winreg.QueryValueEx(subkey, 'HardwareInformation.qwMemorySize')
                                    return {
                                        'name': name,
                                        'percent': 0,
                                        'used': 0,
                                        'total': adapter_ram // (1024*1024) if adapter_ram else 0
                                    }
                                except:
                                    pass
                        i += 1
                    except OSError:
                        break
        except:
            pass
        return None

    def _detect_gpu_win_wmic(self):
        try:
            import subprocess
            result = subprocess.run(
                ['wmic', 'path', 'win32_videocontroller', 'get', 'name,adapterram', '/format:csv'],
                capture_output=True, text=True, timeout=2,
                **_hidden_subprocess_kwargs())
            lines = result.stdout.strip().split('\n')
            if len(lines) >= 2:
                parts = lines[1].split(',')
                if len(parts) >= 2:
                    name = parts[1].strip()
                    ram = int(parts[2].strip()) if parts[2].strip().isdigit() else 0
                    return {
                        'name': name,
                        'percent': 0,
                        'used': 0,
                        'total': ram // (1024*1024) if ram > 0 else 0
                    }
        except:
            pass
        return None

    def _detect_gpu_win_dxdiag(self):
        try:
            import subprocess
            import tempfile
            dxdiag_out = os.path.join(tempfile.gettempdir(), 'kgmcqd_dxdiag_output.txt')
            result = subprocess.run(
                ['dxdiag', '/t', dxdiag_out],
                capture_output=True, text=True, timeout=3,
                **_hidden_subprocess_kwargs())
            if os.path.exists(dxdiag_out):
                with open(dxdiag_out, 'r', encoding='utf-8', errors='ignore') as f:
                    content = f.read()
                try:
                    os.remove(dxdiag_out)
                except Exception:
                    pass
                start = content.find('Card name:')
                if start != -1:
                    end = content.find('\n', start)
                    name = content[start + 10:end].strip()
                    return {
                        'name': name,
                        'percent': 0,
                        'used': 0,
                        'total': 0
                    }
        except:
            pass
        return None


class WikiFetchWorker(QThread):
    finished = pyqtSignal(str)
    error = pyqtSignal(str)

    def run(self):
        try:
            result = self._get_local_wiki_content()
            self.finished.emit(result)
        except Exception as e:
            self.error.emit(str(e))

    def _get_local_wiki_content(self):
        lines = []
        lines.append("=== Minecraft Server.properties 属性说明 ===")
        lines.append("")
        lines.append("基础设置:")
        lines.append("server-port=25565 | 服务器端口")
        lines.append("max-players=20 | 最大在线玩家数")
        lines.append("motd=A Minecraft Server | 服务器标语")
        lines.append("gamemode=survival | 游戏模式(survival/creative/adventure/spectator)")
        lines.append("difficulty=easy | 难度(peaceful/easy/normal/hard)")
        lines.append("")
        lines.append("世界设置:")
        lines.append("level-name=world | 存档文件夹名称")
        lines.append("level-seed= | 世界种子(留空随机)")
        lines.append("max-world-size=29999984 | 世界最大半径(方块)")
        lines.append("allow-nether=true | 是否允许进入下界")
        lines.append("")
        lines.append("网络设置:")
        lines.append("online-mode=true | 是否启用正版验证")
        lines.append("white-list=false | 是否启用白名单")
        lines.append("enforce-whitelist=false | 是否强制白名单")
        lines.append("")
        lines.append("性能设置:")
        lines.append("view-distance=10 | 可视距离(2-32)")
        lines.append("simulation-distance=10 | 模拟距离(2-32)")
        lines.append("spawn-protection=16 | 出生点保护范围")
        lines.append("")
        lines.append("游戏规则:")
        lines.append("pvp=true | 是否启用PVP")
        lines.append("allow-flight=false | 是否允许飞行")
        lines.append("spawn-animals=true | 是否生成动物")
        lines.append("spawn-monsters=true | 是否生成怪物")
        lines.append("spawn-npcs=true | 是否生成村民")
        lines.append("")
        lines.append("命令与权限:")
        lines.append("enable-command-block=true | 是否启用命令方块")
        lines.append("op-permission-level=4 | OP权限等级(1-4)")
        lines.append("")
        lines.append("资源包:")
        lines.append("resource-pack= | 资源包URL")
        lines.append("resource-pack-sha1= | 资源包SHA1校验")
        lines.append("")
        lines.append("=== 更多详细说明 ===")
        lines.append("访问 Minecraft Wiki 查看完整属性列表:")
        lines.append("https://minecraft.wiki/zh/wiki/Server.properties")
        lines.append("")
        return '\n'.join(lines)


class ServerPropertiesPage(QWidget):
    back_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("propsPage")
        self._props_file = ""
        self._wiki_worker = None
        self._props_widgets = {}

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(10)

        top_bar = QHBoxLayout()
        back_btn = QPushButton("← 返回")
        back_btn.setObjectName("backBtn")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_clicked)
        top_bar.addWidget(back_btn)
        title = QLabel("编辑 Server.properties")
        title.setObjectName("pageTitle")
        top_bar.addWidget(title)
        top_bar.addStretch()
        main_layout.addLayout(top_bar)

        content_layout = QHBoxLayout()
        content_layout.setSpacing(10)

        left_frame = QFrame()
        left_frame.setObjectName("serverPropsCard")
        left_layout = QVBoxLayout(left_frame)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(8)

        left_title = QLabel("当前配置（编辑后点击保存生效）")
        left_title.setObjectName("serverPropsTitle")
        left_layout.addWidget(left_title)

        self.props_scroll = QScrollArea()
        self.props_scroll.setWidgetResizable(True)
        self.props_scroll.setStyleSheet("""
            QScrollArea {
                border: none;
                background-color: transparent;
            }
        """)
        self.props_container = QWidget()
        self.props_layout = QVBoxLayout(self.props_container)
        self.props_layout.setContentsMargins(5, 5, 5, 5)
        self.props_layout.setSpacing(4)
        self.props_scroll.setWidget(self.props_container)
        left_layout.addWidget(self.props_scroll, 1)

        save_btn = QPushButton("保存并生效")
        save_btn.setStyleSheet("")
        save_btn.setFixedHeight(40)
        save_btn.setCursor(Qt.PointingHandCursor)
        save_btn.clicked.connect(self._save_properties)
        left_layout.addWidget(save_btn)

        content_layout.addWidget(left_frame, 1)

        right_frame = QFrame()
        right_frame.setObjectName("serverPropsCard")
        right_layout = QVBoxLayout(right_frame)
        right_layout.setContentsMargins(10, 10, 10, 10)
        right_layout.setSpacing(8)

        right_title = QLabel("Server.properties 说明（来自 Minecraft Wiki）")
        right_title.setObjectName("serverPropsTitle")
        right_layout.addWidget(right_title)

        self.wiki_browser = QTextBrowser()
        self.wiki_browser.setObjectName("serverPropsBrowser")
        self.wiki_browser.setPlaceholderText("正在加载 Wiki 说明...")
        self.wiki_browser.setOpenExternalLinks(True)
        right_layout.addWidget(self.wiki_browser, 1)

        content_layout.addWidget(right_frame, 1)

        main_layout.addLayout(content_layout, 1)

    def load_properties(self, props_file):
        """加载 server.properties 文件内容"""
        self._props_file = props_file
        self._props_widgets.clear()
        
        for i in reversed(range(self.props_layout.count())):
            widget = self.props_layout.itemAt(i).widget()
            if widget:
                widget.deleteLater()
        
        try:
            with open(props_file, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            
            for line in lines:
                line = line.strip()
                if not line or line.startswith('#'):
                    continue
                
                if '=' in line:
                    key, value = line.split('=', 1)
                    key = key.strip()
                    value = value.strip()
                    
                    row_layout = QHBoxLayout()
                    row_layout.setSpacing(10)
                    
                    key_label = QLabel(key)
                    key_label.setStyleSheet("font-family: Consolas, monospace; font-size: 12px;")
                    key_label.setAlignment(Qt.AlignVCenter | Qt.AlignLeft)
                    key_label.setWordWrap(True)
                    row_layout.addWidget(key_label, 1)
                    
                    if value.lower() in ('true', 'false'):
                        checkbox = QCheckBox()
                        checkbox.setChecked(value.lower() == 'true')
                        checkbox.setStyleSheet("")
                        row_layout.addWidget(checkbox, 0)
                        self._props_widgets[key] = ('bool', checkbox)
                    else:
                        line_edit = QLineEdit(value)
                        line_edit.setObjectName("serverPropsLineEdit")
                        line_edit.setFixedHeight(28)
                        row_layout.addWidget(line_edit, 1)
                        self._props_widgets[key] = ('text', line_edit)
                    
                    row_frame = QFrame()
                    row_frame.setObjectName("serverPropsRow")
                    row_frame.setLayout(row_layout)
                    self.props_layout.addWidget(row_frame)
            
            self.props_layout.addStretch()
            
        except Exception as e:
            error_label = QLabel(f"[错误] 无法读取文件: {e}")
            error_label.setStyleSheet("color: #e74c3c;")
            self.props_layout.addWidget(error_label)
        
        self._fetch_wiki()

    def _fetch_wiki(self):
        """后台爬取 Wiki 内容"""
        self.wiki_browser.setPlainText("正在加载 Minecraft Wiki 说明...")
        if self._wiki_worker and self._wiki_worker.isRunning():
            return
        self._wiki_worker = WikiFetchWorker()
        self._wiki_worker.finished.connect(self._on_wiki_loaded, Qt.QueuedConnection)
        self._wiki_worker.error.connect(self._on_wiki_error, Qt.QueuedConnection)
        self._wiki_worker.start()

    def _on_wiki_loaded(self, text):
        try:
            self.wiki_browser.setPlainText(text)
        except RuntimeError:
            pass

    def _on_wiki_error(self, err):
        try:
            self.wiki_browser.setPlainText(
                f"加载 Wiki 失败: {err}\n\n"
                f"请手动访问以下链接查看说明：\n"
                f"https://minecraft.fandom.com/zh/wiki/Server.properties"
            )
        except RuntimeError:
            pass

    def _save_properties(self):
        """保存 server.properties"""
        if not self._props_file:
            QMessageBox.warning(self, "错误", "没有关联的 server.properties 文件")
            return
        try:
            lines = []
            with open(self._props_file, 'r', encoding='utf-8', errors='replace') as f:
                original_lines = f.readlines()
            
            for line in original_lines:
                stripped = line.strip()
                if not stripped or stripped.startswith('#'):
                    lines.append(line.rstrip('\n'))
                elif '=' in stripped:
                    key = stripped.split('=', 1)[0].strip()
                    if key in self._props_widgets:
                        widget_type, widget = self._props_widgets[key]
                        if widget_type == 'bool':
                            value = 'true' if widget.isChecked() else 'false'
                        else:
                            value = widget.text()
                        lines.append(f"{key}={value}")
                    else:
                        lines.append(stripped)
                else:
                    lines.append(stripped)
            
            with open(self._props_file, 'w', encoding='utf-8') as f:
                f.write('\n'.join(lines) + '\n')
            
            QMessageBox.information(self, "成功", "server.properties 已更新")
            
            main_window = self.window()
            if hasattr(main_window, 'pages'):
                for p in main_window.pages:
                    if isinstance(p, LaunchPage):
                        if hasattr(p, '_server_process') and p._server_process:
                            if p._server_process.state() != QProcess.NotRunning:
                                QMessageBox.information(self, "提示", "服务器正在运行，部分修改需要重启服务器才能生效")
                        break
        except Exception as e:
            QMessageBox.critical(self, "错误", f"保存失败: {e}")


class ServerIconPage(QWidget):
    back_clicked = pyqtSignal()

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("iconPage")
        self._server_folder = ""

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(10)

        top_bar = QHBoxLayout()
        back_btn = QPushButton("← 返回")
        back_btn.setObjectName("backBtn")
        back_btn.setCursor(Qt.PointingHandCursor)
        back_btn.clicked.connect(self.back_clicked)
        top_bar.addWidget(back_btn)
        title = QLabel("服务器图片设置")
        title.setObjectName("pageTitle")
        top_bar.addWidget(title)
        top_bar.addStretch()
        main_layout.addLayout(top_bar)

        content_frame = QFrame()
        content_frame.setObjectName("serverIconCard")
        content_layout = QVBoxLayout(content_frame)
        content_layout.setContentsMargins(20, 20, 20, 20)
        content_layout.setSpacing(20)

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(10)

        select_btn = QPushButton("选择图片")
        select_btn.setStyleSheet("")
        select_btn.setCursor(Qt.PointingHandCursor)
        select_btn.clicked.connect(self._select_image)
        btn_layout.addWidget(select_btn)

        delete_btn = QPushButton("删除图标")
        delete_btn.setStyleSheet("")
        delete_btn.setCursor(Qt.PointingHandCursor)
        delete_btn.clicked.connect(self._delete_icon)
        btn_layout.addWidget(delete_btn)

        content_layout.addLayout(btn_layout)

        tips_label = QLabel("提示：上传的图片将自动转换为 64×64 像素的 PNG 格式")
        tips_label.setStyleSheet("color: #666; font-size: 12px;")
        tips_label.setWordWrap(True)
        content_layout.addWidget(tips_label, alignment=Qt.AlignCenter)

        main_layout.addWidget(content_frame, 1)

    def load_server_info(self, server_folder):
        self._server_folder = server_folder

    def _select_image(self):
        file_path, _ = QFileDialog.getOpenFileName(
            self,
            "选择图片",
            "",
            "图片文件 (*.png *.jpg *.jpeg *.bmp *.gif *.webp);;所有文件 (*.*)"
        )
        if not file_path:
            return

        try:
            from PIL import Image
            img = Image.open(file_path).convert('RGBA')
            img = img.resize((64, 64), Image.LANCZOS)

            if not self._server_folder:
                show_toast("错误", "请先选择服务器核心", "error")
                return

            save_path = os.path.join(self._server_folder, 'server-icon.png')
            img.save(save_path, 'PNG')

            show_toast("成功", "服务器图标已更新")
        except Exception as e:
            show_toast("错误", f"处理图片失败: {e}", "error")

    def _delete_icon(self):
        if not self._server_folder:
            show_toast("错误", "请先选择服务器核心", "error")
            return

        icon_path = os.path.join(self._server_folder, 'server-icon.png')
        if not os.path.exists(icon_path):
            show_toast("提示", "当前没有服务器图标")
            return

        reply = QMessageBox.question(
            self,
            "确认删除",
            "确定要删除服务器图标吗？",
            QMessageBox.Yes | QMessageBox.No,
            QMessageBox.No
        )
        if reply == QMessageBox.Yes:
            os.remove(icon_path)
            show_toast("成功", "服务器图标已删除")


class ServerMonitorThread(QThread):
    stats_updated = pyqtSignal(float, int)

    def __init__(self, pid):
        super().__init__()
        self._pid = pid
        self._running = True
        self._prev_proc = None

    def run(self):
        while self._running:
            try:
                cpu, mem = self._get_proc_stats(self._pid)
                self.stats_updated.emit(cpu, mem)
            except Exception:
                self.stats_updated.emit(-1, 0)
                break
            self.msleep(1500)

    def _get_proc_stats(self, pid):
        # Windows 用原生 ctypes（OpenProcess + GetProcessTimes + GetProcessMemoryInfo），
        # 不依赖 psutil（用户的系统 python 里 psutil 是坏的）
        if sys.platform == 'win32':
            return self._get_proc_stats_win(pid)
        try:
            import psutil
            proc = psutil.Process(pid)
            if proc.is_running():
                cpu = proc.cpu_percent(interval=0.5)
                mem = proc.memory_info().rss // (1024 * 1024)
                return cpu, mem
            return -1, 0
        except Exception:
            return -1, 0

    def _get_proc_stats_win(self, pid):
        import ctypes
        from ctypes import wintypes
        k = ctypes.windll.kernel32
        psapi = ctypes.windll.psapi
        PROCESS_QUERY_INFORMATION = 0x0400
        PROCESS_VM_READ = 0x0010
        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        handle = k.OpenProcess(PROCESS_QUERY_INFORMATION | PROCESS_VM_READ, False, pid)
        if not handle:
            # 跨完整性级别（如 java 以管理员运行）时降级用更宽松权限
            handle = k.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return 0.0, 0
        try:
            class FILETIME(ctypes.Structure):
                _fields_ = [("dwLowDateTime", wintypes.DWORD), ("dwHighDateTime", wintypes.DWORD)]
            def f2i(ft):
                return (ft.dwHighDateTime << 32) | ft.dwLowDateTime
            cpu = 0.0
            ct, et, kern, usr = FILETIME(), FILETIME(), FILETIME(), FILETIME()
            if k.GetProcessTimes(handle, ctypes.byref(ct), ctypes.byref(et), ctypes.byref(kern), ctypes.byref(usr)):
                cur = f2i(kern) + f2i(usr)
                now = time.time()
                if self._prev_proc is not None:
                    sys_d = (now - self._prev_proc[0]) * 1e7  # 转换为 100ns 单位
                    proc_d = cur - self._prev_proc[1]
                    if sys_d > 0:
                        # 进程 CPU 时间换算为“单核百分比”（多核可超 100%），
                        # 除以逻辑核数归一化为整机占用百分比（0~100%）
                        try:
                            n_cores = max(1, int(os.environ.get('NUMBER_OF_PROCESSORS', 0) or 0))
                        except Exception:
                            n_cores = 1
                        cpu = round(proc_d * 100.0 / sys_d / n_cores, 1)
                self._prev_proc = (now, cur)
            mem_mb = 0
            class PMC(ctypes.Structure):
                _fields_ = [("cb", wintypes.DWORD), ("PageFaultCount", wintypes.DWORD),
                            ("PeakWorkingSetSize", ctypes.c_size_t), ("WorkingSetSize", ctypes.c_size_t),
                            ("QuotaPeakPagedPoolUsage", ctypes.c_size_t), ("QuotaPagedPoolUsage", ctypes.c_size_t),
                            ("QuotaPeakNonPagedPoolUsage", ctypes.c_size_t), ("QuotaNonPagedPoolUsage", ctypes.c_size_t),
                            ("PagefileUsage", ctypes.c_size_t), ("PeakPagefileUsage", ctypes.c_size_t),
                            ("PrivateUsage", ctypes.c_size_t)]
            mem = PMC()
            mem.cb = ctypes.sizeof(PMC)
            if psapi.GetProcessMemoryInfo(handle, ctypes.byref(mem), mem.cb):
                mem_mb = mem.WorkingSetSize // (1024 * 1024)
            return cpu, mem_mb
        finally:
            k.CloseHandle(handle)

    def stop(self):
        self._running = False


class ResourcePage(QWidget):
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("resourcePage")
        self._server_psutil_proc = None
        self._server_pid = 0
        self._monitor_thread = None
        self._last_net_io = None
        self._last_net_time = 0
        self._net_io_cache = None
        self._net_time_cache = 0
        # 后台线程持续采样网络字节数（psutil 或 netstat 回退），避免主线程阻塞
        self._net_thread = threading.Thread(target=self._net_sampler, daemon=True)
        self._net_thread.start()

        main_layout = QHBoxLayout(self)
        main_layout.setContentsMargins(15, 15, 15, 15)
        main_layout.setSpacing(15)

        left_panel = QFrame()
        left_panel.setObjectName("leftPanel")
        left_layout = QVBoxLayout(left_panel)
        left_layout.setContentsMargins(10, 10, 10, 10)
        left_layout.setSpacing(10)

        self.monitor = SystemMonitor()

        self.cpu_card = self._create_resource_card("CPU", "#4a90d9")
        self.mem_card = self._create_resource_card("内存", "#e67e22")

        left_layout.addWidget(self.cpu_card)
        left_layout.addWidget(self.mem_card)

        left_layout.addSpacing(10)

        self.stop_server_btn = QPushButton("关闭服务器")
        self.stop_server_btn.setObjectName("launchBtn")
        self.stop_server_btn.setFixedHeight(34)
        self.stop_server_btn.setCursor(Qt.PointingHandCursor)
        self.stop_server_btn.clicked.connect(self._on_stop_or_start_clicked)
        self.stop_server_btn.setEnabled(False)
        left_layout.addWidget(self.stop_server_btn)

        copy_ip_btn = QPushButton("复制IP")
        copy_ip_btn.setObjectName("searchBtn")
        copy_ip_btn.setFixedHeight(34)
        copy_ip_btn.setCursor(Qt.PointingHandCursor)
        copy_ip_btn.clicked.connect(self._copy_server_ip)
        left_layout.addWidget(copy_ip_btn)

        left_layout.addStretch()

        right_panel = QFrame()
        right_panel.setObjectName("rightPanel")
        right_layout = QVBoxLayout(right_panel)
        right_layout.setContentsMargins(15, 15, 15, 15)
        right_layout.setSpacing(12)

        server_title = QLabel("服务器状态")
        server_title.setObjectName("pageTitle")
        server_title.setAlignment(Qt.AlignLeft)
        right_layout.addWidget(server_title)

        self.server_status_label = QLabel("未启动")
        self.server_status_label.setObjectName("panelLabel")
        self.server_status_label.setAlignment(Qt.AlignLeft)
        right_layout.addWidget(self.server_status_label)
        right_layout.addSpacing(8)

        srv_top_row = QHBoxLayout()
        srv_top_row.setSpacing(12)

        self.srv_cpu_card = self._create_info_card("CPU")
        srv_top_row.addWidget(self.srv_cpu_card)

        self.srv_mem_card = self._create_info_card("内存")
        srv_top_row.addWidget(self.srv_mem_card)

        self.srv_ip_card = self._create_info_card("端口")
        srv_top_row.addWidget(self.srv_ip_card)

        self.srv_player_card = self._create_info_card("在线玩家")
        srv_top_row.addWidget(self.srv_player_card)

        right_layout.addLayout(srv_top_row)

        # 第2行：上下行带宽 + 联机房间码（同一行，未开启联机时房间码自动隐藏）
        self.srv_room_card = self._create_info_card("联机房间码")
        srv_bandwidth_row = QHBoxLayout()
        srv_bandwidth_row.setSpacing(12)
        self.srv_bandwidth_card = self._create_info_card("网络上下行(整机)")
        srv_bandwidth_row.addWidget(self.srv_bandwidth_card, 1)
        srv_bandwidth_row.addWidget(self.srv_room_card, 1)
        right_layout.addLayout(srv_bandwidth_row)

        right_layout.addSpacing(8)

        # 通报输入框
        broadcast_label = QLabel("服务器通报")
        broadcast_label.setObjectName("resourceCardTitle")
        right_layout.addWidget(broadcast_label)

        broadcast_frame = QFrame()
        broadcast_frame.setObjectName("resourceCard")
        broadcast_layout = QHBoxLayout(broadcast_frame)
        broadcast_layout.setContentsMargins(8, 6, 8, 6)
        broadcast_layout.setSpacing(6)

        self.broadcast_input = QLineEdit()
        self.broadcast_input.setObjectName("resourceCardInput")
        self.broadcast_input.setPlaceholderText("输入通报内容...")
        self.broadcast_input.setFixedHeight(30)
        self.broadcast_input.returnPressed.connect(self._send_broadcast)
        broadcast_layout.addWidget(self.broadcast_input)

        send_btn = QPushButton("发送")
        send_btn.setStyleSheet("")
        send_btn.setFixedSize(56, 30)
        send_btn.setCursor(Qt.PointingHandCursor)
        send_btn.clicked.connect(self._send_broadcast)
        broadcast_layout.addWidget(send_btn)

        right_layout.addWidget(broadcast_frame)

        right_layout.addSpacing(8)

        bottom_row = QHBoxLayout()
        bottom_row.setSpacing(8)

        chat_frame = QFrame()
        chat_frame.setObjectName("resourceCard")
        chat_layout = QVBoxLayout(chat_frame)
        chat_layout.setContentsMargins(8, 8, 8, 8)
        chat_layout.setSpacing(4)

        chat_title = QLabel("服务器聊天记录")
        chat_title.setObjectName("resourceCardTitle")
        chat_layout.addWidget(chat_title)

        self.chat_browser = QTextBrowser()
        self.chat_browser.setObjectName("resourceCardBrowser")
        self.chat_browser.setMaximumHeight(150)
        chat_layout.addWidget(self.chat_browser)

        bottom_row.addWidget(chat_frame, 1)

        player_frame = QFrame()
        player_frame.setObjectName("resourceCard")
        player_layout = QVBoxLayout(player_frame)
        player_layout.setContentsMargins(8, 8, 8, 8)
        player_layout.setSpacing(4)

        player_title = QLabel("在线玩家")
        player_title.setObjectName("resourceCardTitle")
        player_layout.addWidget(player_title)

        self.player_list = QWidget()
        self.player_list_layout = QVBoxLayout(self.player_list)
        self.player_list_layout.setContentsMargins(0, 0, 0, 0)
        self.player_list_layout.setSpacing(4)
        self.player_list_layout.addStretch()

        player_scroll = QScrollArea()
        player_scroll.setWidget(self.player_list)
        player_scroll.setWidgetResizable(True)
        player_scroll.setMaximumHeight(150)
        player_scroll.setStyleSheet("""
            QScrollArea {
                background-color: transparent;
                border: none;
            }
        """)
        player_layout.addWidget(player_scroll)

        bottom_row.addWidget(player_frame, 1)

        right_layout.addLayout(bottom_row)

        right_layout.addStretch()

        main_layout.addWidget(left_panel, 1)
        main_layout.addWidget(right_panel, 3)

        self._timer = QTimer(self)
        self._timer.timeout.connect(self._refresh_stats)
        self._timer.start(2000)

        self._chat_timer = QTimer(self)
        self._chat_timer.timeout.connect(self._update_chat_log)
        self._chat_timer.timeout.connect(self._update_player_list)
        self._chat_timer.start(3000)

    def _create_info_card(self, name, color=None):
        card = QFrame()
        card.setObjectName("resourceCard")
        layout = QHBoxLayout(card)
        layout.setContentsMargins(10, 6, 10, 6)
        layout.setSpacing(8)

        title = QLabel(name)
        title.setObjectName("resourceCardTitle")
        layout.addWidget(title)

        value = QLabel("—")
        value.setObjectName("resourceCardValue")
        value.setAlignment(Qt.AlignRight)
        layout.addWidget(value, 1)

        card._value_label = value
        return card

    def showEvent(self, event):
        self._timer.start(2000)
        self._refresh_stats()
        super().showEvent(event)

    def hideEvent(self, event):
        self._timer.stop()
        super().hideEvent(event)

    def _create_resource_card(self, name, color):
        def _rgba(c, a):
            # Qt 样式表不支持 #RRGGBBAA ，转成 rgba() 否则边框/背景解析失败变黑白
            c = c.lstrip('#')
            return "rgba(%d, %d, %d, %d)" % (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), a)
        card = QFrame()
        card.setObjectName("resourceCard")
        card.setStyleSheet(f"background-color: {_rgba(color, 15)}; border-radius: 10px; border: 1px solid {_rgba(color, 60)};")

        layout = QVBoxLayout(card)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(4)

        title = QLabel(name)
        title.setStyleSheet(f"color: {color}; font-size: 14px; font-weight: bold; border: none; background: transparent;")
        layout.addWidget(title)

        percent = QLabel("0%")
        percent.setStyleSheet(f"color: {color}; font-size: 18px; font-weight: bold; border: none; background: transparent;")
        layout.addWidget(percent)

        bar = QProgressBar()
        bar.setTextVisible(False)
        bar.setFixedHeight(6)
        bar.setMaximum(100)
        bar.setValue(0)
        bar.setStyleSheet(f"""
            QProgressBar {{ background-color: {_rgba(color, 25)}; border-radius: 3px; }}
            QProgressBar::chunk {{ background-color: {color}; border-radius: 3px; }}
        """)
        layout.addWidget(bar)

        card._percent_label = percent
        card._bar = bar
        return card

    def _refresh_stats(self):
        # 每一步独立 try，避免某一环节异常（如监控取值失败）把后续按钮/监控刷新一起拖垮
        try:
            cpu = self.monitor.get_cpu_percent()
            self._update_card(self.cpu_card, cpu)
        except Exception:
            pass
        try:
            mem = self.monitor.get_memory_percent()
            self._update_card(self.mem_card, mem)
        except Exception:
            pass
        try:
            self._update_bandwidth()
        except Exception:
            pass
        try:
            self._update_server_info()
        except Exception:
            pass

    def _update_card(self, card, value):
        try:
            card._percent_label.setText(f"{value}%")
            card._bar.setValue(int(value))
        except RuntimeError:
            pass

    def _update_server_info(self):
        try:
            # 同步陶瓦联机房间码（host-ok 后由陶瓦页 room_label 更新）
            try:
                main_window = self.window()
                room_code = "——"
                lianji_on = False
                if hasattr(main_window, 'pages'):
                    for p in main_window.pages:
                        if isinstance(p, LianjiPage) and hasattr(p, 'terracotta_page'):
                            rl = p.terracotta_page.room_label
                            txt = rl.text() if rl is not None else ""
                            if txt and txt != "——":
                                room_code = txt
                            lianji_on = bool(p.terracotta_page.toggle_btn.isChecked())
                            break
                self.srv_room_card._value_label.setText(room_code)
                self.srv_room_card.setVisible(lianji_on)
            except Exception:
                pass
            main_window = self.window()
            launch_page = None
            if hasattr(main_window, 'pages'):
                for p in main_window.pages:
                    if isinstance(p, LaunchPage):
                        launch_page = p
                        break
            if launch_page and hasattr(launch_page, '_server_process') and launch_page._server_process:
                if launch_page._server_process.state() != QProcess.NotRunning:
                    self.server_status_label.setText("运行中")
                    self.server_status_label.setStyleSheet("color: #28a745; font-size: 14px; font-weight: bold;")
                    try:
                        pid = launch_page._server_process.processId()
                        if pid == 0:
                            self._stop_monitor_thread()
                            self.srv_cpu_card._value_label.setText("--")
                            self.srv_mem_card._value_label.setText("--")
                        else:
                            if self._server_pid != pid:
                                self._stop_monitor_thread()
                                self._server_pid = pid
                                self._start_monitor_thread(pid)
                    except Exception as e:
                        print(f"[KGMCQD] 获取服务器资源失败: {e}")
                        self.srv_cpu_card._value_label.setText("--")
                        self.srv_mem_card._value_label.setText("--")
                    port = launch_page._get_server_port() if hasattr(launch_page, '_get_server_port') else 25565
                    local_ip = get_local_ip()
                    self.srv_ip_card._value_label.setText(f"{local_ip}:{port}")
                    players = getattr(launch_page, '_server_players', 0)
                    self.srv_player_card._value_label.setText(f"{players}")
                    # 服务器运行中：按钮显示为“关闭服务器”且可用
                    self._server_running = True
                    self.stop_server_btn.setText("关闭服务器")
                    self.stop_server_btn.setStyleSheet("")
                    self.stop_server_btn.setEnabled(True)
                    self._update_bandwidth()
                    return
            self._stop_monitor_thread()
            self.server_status_label.setText("未启动")
            self.server_status_label.setStyleSheet("color: #999; font-size: 14px;")
            self.srv_cpu_card._value_label.setText("0")
            self.srv_mem_card._value_label.setText("0")
            # 端口始终从 server.properties 真实读取，而不是写死 25565
            try:
                launch_page = None
                main_window = self.window()
                if hasattr(main_window, 'pages'):
                    for p in main_window.pages:
                        if isinstance(p, LaunchPage):
                            launch_page = p
                            break
                if launch_page and hasattr(launch_page, '_get_server_port'):
                    real_port = launch_page._get_server_port()
                else:
                    real_port = 25565
                self.srv_ip_card._value_label.setText(f"{get_local_ip()}:{real_port}")
            except Exception:
                self.srv_ip_card._value_label.setText("—")
            self.srv_player_card._value_label.setText("0")
            self.srv_bandwidth_card._value_label.setText("—")
            # 服务器未运行：按钮显示为“启动服务器”且可用（点击真实启动）
            self._server_running = False
            self.stop_server_btn.setText("启动服务器")
            self.stop_server_btn.setStyleSheet("")
            self.stop_server_btn.setEnabled(True)
            self._server_psutil_proc = None
            self._server_pid = 0
        except:
            pass

    def _start_monitor_thread(self, pid):
        self._monitor_thread = ServerMonitorThread(pid)
        self._monitor_thread.stats_updated.connect(self._on_server_stats_updated)
        self._monitor_thread.start()

    def _stop_monitor_thread(self):
        if self._monitor_thread and self._monitor_thread.isRunning():
            self._monitor_thread.stop()
            self._monitor_thread.wait(2000)
            self._monitor_thread = None

    def _on_server_stats_updated(self, cpu, mem):
        try:
            if cpu < 0:
                self.srv_cpu_card._value_label.setText("--")
                self.srv_mem_card._value_label.setText("--")
            else:
                print(f"[KGMCQD] PID={self._server_pid} CPU={cpu}% MEM={mem}MB")
                self.srv_cpu_card._value_label.setText(f"{cpu:.1f}%")
                self.srv_mem_card._value_label.setText(f"{mem}MB")
        except RuntimeError:
            pass

    def _fmt_speed(self, bps):
        if bps < 1024:
            return f"{bps:.0f}B/s"
        elif bps < 1024 * 1024:
            return f"{bps / 1024:.1f}KB/s"
        else:
            return f"{bps / 1024 / 1024:.2f}MB/s"

    def _net_sampler(self):
        """后台持续采样系统网络累计字节数，支持 psutil 与 netstat 回退"""
        import time
        while True:
            try:
                io = None
                try:
                    import psutil
                    io = psutil.net_io_counters()
                except Exception:
                    # psutil 不可用：用 netstat -e 获取累计字节数
                    import subprocess
                    r = subprocess.run(['netstat', '-e'], capture_output=True, text=True, timeout=3,
                                        **_hidden_subprocess_kwargs())
                    sent = recv = 0
                    import re
                    for line in r.stdout.splitlines():
                        # 兼容中文（字节）与英文（Bytes）输出
                        if 'Bytes' in line or '字节' in line:
                            nums = re.findall(r'[\d,]+', line)
                            if not nums:
                                continue
                            val = int(nums[-1].replace(',', ''))
                            low = line.lower()
                            if 'recv' in low or '接收' in line:
                                recv = val
                            elif 'sent' in low or '发送' in line:
                                sent = val
                            elif len(nums) >= 2:
                                recv = int(nums[0].replace(',', ''))
                                sent = int(nums[1].replace(',', ''))
                    class _IO:
                        pass
                    io = _IO()
                    io.bytes_sent = sent
                    io.bytes_recv = recv
                if io is not None:
                    self._net_io_cache = io
                    self._net_time_cache = time.time()
            except Exception:
                pass
            time.sleep(0.5)

    def _update_bandwidth(self):
        """计算并显示服务器上下行带宽（基于系统整体网络速率）"""
        try:
            running = getattr(self, '_server_running', False)
            if not running:
                # 服务器未运行：带宽无意义，显示占位符并保持采样基准
                self.srv_bandwidth_card._value_label.setText("—")
                io = self._net_io_cache
                if io is not None:
                    self._last_net_io = io
                    self._last_net_time = self._net_time_cache
                return
            io = self._net_io_cache
            now = self._net_time_cache
            if io is not None and self._last_net_io is not None and self._last_net_time > 0:
                dt = now - self._last_net_time
                if dt >= 0.5:
                    up = (io.bytes_sent - self._last_net_io.bytes_sent) / dt
                    down = (io.bytes_recv - self._last_net_io.bytes_recv) / dt
                    if up < 0.1 and down < 0.1:
                        self.srv_bandwidth_card._value_label.setText("↑0 ↓0")
                    else:
                        self.srv_bandwidth_card._value_label.setText(f"↑{self._fmt_speed(up)} ↓{self._fmt_speed(down)}")
            self._last_net_io = io
            self._last_net_time = now
        except Exception:
            if hasattr(self, 'srv_bandwidth_card'):
                self.srv_bandwidth_card._value_label.setText("—")

    def _update_chat_log(self):
        try:
            main_window = self.window()
            launch_page = None
            if hasattr(main_window, 'pages'):
                for p in main_window.pages:
                    if isinstance(p, LaunchPage):
                        launch_page = p
                        break
            if not launch_page or not launch_page._selected_core:
                return
            server_dir = os.path.dirname(launch_page._selected_core)
            log_file = os.path.join(server_dir, 'logs', 'latest.log')
            if not os.path.exists(log_file):
                return
            with open(log_file, 'r', encoding='utf-8', errors='replace') as f:
                lines = f.readlines()
            chat_lines = []
            import re

            # 清洗 Minecraft 颜色码(§x) 与 Geyser/Floodgate 等互通设备给玩家名加的前缀符号
            def _clean_text(s):
                s = re.sub(r'§.', '', s)
                s = s.replace('§', '')
                # 仅清理互通设备附加的前缀符号/标签，避免误伤普通玩家名（如 BedrockKnight）
                for p in ('*', '!', '╼', '✪', '⚡', '✡', '[Bedrock]', 'Bedrock_'):
                    s = s.replace(p, '')
                s = s.strip()
                # 基岩版互通玩家名常被包裹为 <.name> / [name] 等，去掉首尾包裹符号
                s = s.strip('.')
                s = s.strip('[]')
                s = s.strip('<>')
                s = s.strip()
                return s

            # 严格匹配真正的玩家聊天：排除一切服务器日志(INFO/WARN/ERROR/DEBUG 等)
            _chat_patterns = [
                re.compile(r'\[(\d{2}:\d{2}:\d{2})\][^\n]*<([^<>]+?)>\s*(.+)'),
                re.compile(r'\[(\d{2}:\d{2}:\d{2})\][^\n]*?([*!╼§✪✡⚡][^\n<>\[\]:]*?)\s*[:：]\s*(.+)'),
                re.compile(r'\[(\d{2}:\d{2}:\d{2})\][^\n]*?([^\n<>\[\]:/]{1,32}?)\s*[:：]\s*(.+)'),
            ]
            _system_keywords = ('INFO', 'WARN', 'ERROR', 'Starting', 'Done', 'Preparing',
                                'Reloading', 'Loading', 'Enabling', 'Disabling', 'Stopping',
                                'Server thread', 'Async', 'Thread', 'main')

            for line in lines[-100:]:
                line = line.rstrip('\n')
                # 跳过包含任何日志级别的整行，避免把服务器日志当成聊天
                if re.search(r'\b(INFO|WARN|ERROR|DEBUG|FATAL)\]', line):
                    continue
                matched = None
                for pat in _chat_patterns:
                    m = pat.search(line)
                    if m:
                        matched = m
                        break
                if not matched:
                    continue
                time_str = matched.group(1)
                name = _clean_text(matched.group(2))
                msg = _clean_text(matched.group(3))
                if not name or name in _system_keywords or len(name) > 32:
                    continue
                if '/' in name or '[' in name or ']' in name:
                    continue
                chat_lines.append(f"[{time_str}] <{name}> {msg}")
            if chat_lines:
                self.chat_browser.setPlainText('\n'.join(chat_lines))
                self.chat_browser.verticalScrollBar().setValue(self.chat_browser.verticalScrollBar().maximum())
        except:
            pass

    def _update_player_list(self):
        try:
            main_window = self.window()
            launch_page = None
            if hasattr(main_window, 'pages'):
                for p in main_window.pages:
                    if isinstance(p, LaunchPage):
                        launch_page = p
                        break
            if not launch_page:
                return
            
            current_players = getattr(launch_page, '_online_players', [])
            if not hasattr(self, '_last_players'):
                self._last_players = []
            
            if current_players == self._last_players:
                return
            
            self._last_players = current_players.copy()
            
            for i in reversed(range(self.player_list_layout.count())):
                item = self.player_list_layout.itemAt(i)
                if item:
                    widget = item.widget()
                    if widget:
                        widget.deleteLater()

            for player in current_players:
                player_row = QHBoxLayout()
                player_row.setSpacing(4)

                player_btn = QPushButton(player)
                player_btn.setObjectName("playerBtn")
                player_btn.setCursor(Qt.PointingHandCursor)
                player_btn.clicked.connect(lambda checked, p=player: self._on_player_click(p))
                player_row.addWidget(player_btn, 1)

                player_widget = QWidget()
                player_widget.setLayout(player_row)
                self.player_list_layout.addWidget(player_widget)

            self.player_list_layout.addStretch()
        except:
            pass

    def _on_player_click(self, player_name):
        """点击玩家名称时显示操作对话框"""
        print(f"=== player clicked: {player_name}")
        try:
            dialog = PlayerActionDialog(player_name, self)
            dialog.exec_()
        except Exception as e:
            import traceback
            print(f"=== PlayerActionDialog error: {e}")
            print(traceback.format_exc())

    def _copy_server_ip(self):
        """一键复制服务器IP端口到剪贴板（端口从 server.properties 真实读取）"""
        try:
            ip_text = self.srv_ip_card._value_label.text()
            if not ip_text or ip_text == "0" or ip_text == "—":
                # 实时从 server.properties 读取真实端口
                launch_page = None
                main_window = self.window()
                if hasattr(main_window, 'pages'):
                    for p in main_window.pages:
                        if isinstance(p, LaunchPage):
                            launch_page = p
                            break
                port = 25565
                if launch_page and hasattr(launch_page, '_get_server_port'):
                    port = launch_page._get_server_port()
                ip_text = f"{get_local_ip()}:{port}"
            clipboard = QApplication.clipboard()
            clipboard.setText(ip_text)
        except:
            pass

    def _on_stop_or_start_clicked(self):
        """服务器关闭时点击=启动服务器；运行时点击=关闭服务器"""
        main_window = self.window()
        launch_page = None
        if hasattr(main_window, 'pages'):
            for p in main_window.pages:
                if isinstance(p, LaunchPage):
                    launch_page = p
                    break
        if self._server_running:
            # 运行中 -> 关闭
            try:
                if launch_page and hasattr(launch_page, '_server_process') and launch_page._server_process:
                    if launch_page._server_process.state() != QProcess.NotRunning:
                        launch_page._server_process.write(b"stop\n")
                        return
            except:
                pass
            # 备用：资源页自身持有的进程
            try:
                if hasattr(self, '_server_process') and self._server_process:
                    if self._server_process.state() != QProcess.NotRunning:
                        self._server_process.write(b"stop\n")
                        return
            except:
                pass
            self._send_stop_via_rcon()
        else:
            # 未运行 -> 启动（复用启动页完整逻辑）
            if launch_page and hasattr(launch_page, '_on_launch_clicked'):
                launch_page._on_launch_clicked()

    def _send_broadcast(self):
        """发送服务器通报 (say 命令)"""
        text = self.broadcast_input.text().strip()
        if not text:
            return
        try:
            main_window = self.window()
            if hasattr(main_window, 'pages'):
                for p in main_window.pages:
                    if isinstance(p, LaunchPage):
                        if hasattr(p, '_server_process') and p._server_process:
                            if p._server_process.state() != QProcess.NotRunning:
                                cmd = f"say {text}\n"
                                p._server_process.write(cmd.encode('utf-8'))
                                self.broadcast_input.clear()
                        break
        except:
            pass


class PlayerActionDialog(QDialog):
    def __init__(self, player_name, parent=None):
        super().__init__(parent)
        self.setObjectName("playerActionDialog")
        self.setWindowTitle(f"玩家操作 - {player_name}")
        self.setModal(True)
        self.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.Dialog)
        self.setFixedSize(320, 400)
        self._player_name = player_name

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)

        title_label = QLabel(f"玩家: <b>{player_name}</b>")
        title_label.setStyleSheet("font-size: 14px;")
        main_layout.addWidget(title_label)

        scroll_area = QScrollArea()
        scroll_area.setWidgetResizable(True)
        scroll_area.setStyleSheet("QScrollArea { border: none; }")
        main_layout.addWidget(scroll_area, 1)

        scroll_content = QWidget()
        scroll_layout = QVBoxLayout(scroll_content)
        scroll_layout.setContentsMargins(0, 0, 0, 0)
        scroll_layout.setSpacing(8)
        scroll_area.setWidget(scroll_content)

        gm_row = QHBoxLayout()
        gm_row.setSpacing(4)
        gm_buttons = [
            ("生存", "survival", "#3498db"),
            ("创造", "creative", "#2ecc71"),
            ("冒险", "adventure", "#f39c12"),
            ("旁观", "spectator", "#9b59b6")
        ]
        for name, mode, color in gm_buttons:
            btn = QPushButton(name)
            btn.setStyleSheet("""
                QPushButton {
                    background-color: transparent;
                    border: 1px solid #666;
                    border-radius: 4px;
                    font-size: 11px;
                    padding: 5px 8px;
                }
                QPushButton:hover {
                    background-color: rgba(102,102,102,25);
                }
            """)
            btn.clicked.connect(lambda checked, m=mode: self._send_command(f"gamemode {m} {player_name}"))
            gm_row.addWidget(btn)
        scroll_layout.addLayout(gm_row)

        kill_btn = QPushButton("杀死玩家")
        kill_btn.setStyleSheet("")
        kill_btn.clicked.connect(lambda: self._send_command(f"kill {player_name}"))
        scroll_layout.addWidget(kill_btn)

        kick_btn = QPushButton("踢出服务器")
        kick_btn.setStyleSheet("")
        kick_btn.clicked.connect(lambda: self._send_command(f"kick {player_name}"))
        scroll_layout.addWidget(kick_btn)

        op_row = QHBoxLayout()
        op_row.setSpacing(8)
        op_btn = QPushButton("给予管理员")
        op_btn.setStyleSheet("")
        op_btn.clicked.connect(lambda: self._send_command(f"op {player_name}"))
        op_row.addWidget(op_btn)

        deop_btn = QPushButton("撤销管理员")
        deop_btn.setStyleSheet("")
        deop_btn.clicked.connect(lambda: self._send_command(f"deop {player_name}"))
        op_row.addWidget(deop_btn)
        scroll_layout.addLayout(op_row)

        tempban_row = QHBoxLayout()
        tempban_row.setSpacing(4)
        self._tempban_input = QLineEdit()
        self._tempban_input.setPlaceholderText("时间 (如: 1h)")
        self._tempban_input.setStyleSheet("border: 1px solid #ddd; border-radius: 4px; padding: 4px; font-size: 11px;")
        tempban_row.addWidget(self._tempban_input, 1)
        tempban_btn = QPushButton("封禁")
        tempban_btn.setStyleSheet("")
        tempban_btn.clicked.connect(lambda: self._send_command(f"tempban {player_name} {self._tempban_input.text().strip()}"))
        tempban_row.addWidget(tempban_btn)
        scroll_layout.addLayout(tempban_row)
        tempban_hint = QLabel("时间单位: s(秒), m(分), h(时), d(天)")
        tempban_hint.setStyleSheet("font-size: 10px; color: #666;")
        scroll_layout.addWidget(tempban_hint)

        mute_row = QHBoxLayout()
        mute_row.setSpacing(4)
        self._mute_input = QLineEdit()
        self._mute_input.setPlaceholderText("时间 (如: 1h)")
        self._mute_input.setStyleSheet("border: 1px solid #ddd; border-radius: 4px; padding: 4px; font-size: 11px;")
        mute_row.addWidget(self._mute_input, 1)
        mute_btn = QPushButton("禁言")
        mute_btn.setStyleSheet("")
        mute_btn.clicked.connect(lambda: self._send_command(f"mute {player_name} {self._mute_input.text().strip()}"))
        mute_row.addWidget(mute_btn)
        scroll_layout.addLayout(mute_row)

        clear_row = QHBoxLayout()
        clear_row.setSpacing(8)
        self._clear_check = QCheckBox("确认清空")
        self._clear_check.setStyleSheet("font-size: 11px;")
        clear_row.addWidget(self._clear_check)
        clear_btn = QPushButton("清空背包")
        clear_btn.setStyleSheet("""
            QPushButton {
                background-color: #c0392b;
                color: white;
                border: none;
                border-radius: 4px;
                font-size: 11px;
                padding: 4px 12px;
            }
            QPushButton:hover {
                background-color: #a93226;
            }
        """)
        clear_btn.clicked.connect(self._on_clear_clicked)
        clear_row.addWidget(clear_btn)
        scroll_layout.addLayout(clear_row)

        scroll_layout.addStretch()

        cancel_btn = QPushButton("取消")
        cancel_btn.setStyleSheet("""
            QPushButton {
                background-color: #bdc3c7;
                color: #333;
                border: none;
                border-radius: 4px;
                font-size: 12px;
                padding: 6px;
            }
            QPushButton:hover {
                background-color: #95a5a6;
            }
        """)
        cancel_btn.clicked.connect(self.close)
        main_layout.addWidget(cancel_btn)

    def _on_clear_clicked(self):
        if self._clear_check.isChecked():
            self._send_command(f"clear {self._player_name}")

    def _send_command(self, command):
        if not command:
            return
        try:
            global _main_window_ref
            if _main_window_ref and hasattr(_main_window_ref, 'pages'):
                for p in _main_window_ref.pages:
                    if isinstance(p, LaunchPage):
                        p.cmd_input.setText(command)
                        p._send_command()
                        self.close()
                        return
        except Exception as e:
            print(f"[PlayerAction] Error sending command: {e}")


class ServerDownloadPage(QWidget):
    jdk_needed = pyqtSignal(int, str)        # (major, version) 需要去下载该 JDK
    jdk_auto_select = pyqtSignal(int)        # (major) 该 JDK 已下载，可自动选择

    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("serverDownloadPage")
        self.setStyleSheet("background-color: transparent;")
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(10, 10, 10, 10)
        main_layout.setSpacing(8)
        
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("downloadScrollArea")
        scroll.setFrameShape(QFrame.NoFrame)
        
        scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(scroll_content)
        self.scroll_layout.setContentsMargins(4, 4, 4, 4)
        self.scroll_layout.setSpacing(8)
        
        self.cards = []
        for cat in SERVER_CORE_DATA:
            card = CollapsibleCard(cat['category'])
            
            core_count = len(cat['cores'])
            collapsed_h = 8 + 12 + core_count * CORE_HEADER_HEIGHT + (core_count - 1) * 8
            card.set_expanded_height(collapsed_h)
            
            for core_info in cat['cores']:
                core_card = CoreCard(core_info)
                core_card.jdk_needed.connect(self.jdk_needed.emit)
                core_card.jdk_auto_select.connect(self.jdk_auto_select.emit)
                card.content_layout.addWidget(core_card)
            
            self.cards.append(card)
            self.scroll_layout.addWidget(card)
        
        self.scroll_layout.addStretch()
        scroll.setWidget(scroll_content)
        main_layout.addWidget(scroll)
        
        if self.cards:
            self.cards[0].toggle()
            for i in range(self.cards[0].content_layout.count()):
                item = self.cards[0].content_layout.itemAt(i)
                if item and item.widget() and isinstance(item.widget(), CoreCard):
                    item.widget().toggle()
                    break


class JDKVersionFetchWorker(QThread):
    finished_versions = pyqtSignal(list)

    def run(self):
        versions = build_jdk_versions()
        self.finished_versions.emit(versions)


class JDKDownloadPage(QWidget):
    def __init__(self, source_index=0, parent=None):
        super().__init__(parent)
        self.setObjectName("jdkDownloadPage")
        self.setStyleSheet("background-color: transparent;")
        self._source_index = source_index
        self._visible_count = 0
        self._version_items = []
        self._highlighted_item = None
        self._all_versions = list(JDK_VERSIONS)

        # 后台拉取最新 JDK 版本列表，联网后自动覆盖静态列表，无需手动添加
        self._fetch_worker = JDKVersionFetchWorker()
        self._fetch_worker.finished_versions.connect(self._on_versions_fetched)
        self._fetch_worker.start()

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(4, 4, 4, 4)
        main_layout.setSpacing(4)

        # 搜索栏
        search_frame = QFrame()
        search_frame.setObjectName("searchFrame")
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(6, 2, 6, 2)
        search_layout.setSpacing(8)

        self.search_input = QLineEdit()
        self.search_input.setObjectName("coreSearchInput")
        self.search_input.setPlaceholderText("搜索JDK版本...")
        self.search_input.setFixedHeight(24)
        self.search_input.returnPressed.connect(self._on_search)

        self.search_btn = QPushButton("搜索")
        self.search_btn.setObjectName("coreSearchBtn")
        self.search_btn.setFixedSize(48, 24)
        self.search_btn.clicked.connect(self._on_search)

        search_layout.addWidget(self.search_input)
        search_layout.addWidget(self.search_btn)
        main_layout.addWidget(search_frame)

        # 源标签
        source_name = JDK_SOURCES[source_index]["name"] if 0 <= source_index < len(JDK_SOURCES) else "清华TUNA"
        self.source_label = QLabel(f"下载源: {source_name}")
        self.source_label.setObjectName("sourceLabel")
        self.source_label.setFixedHeight(24)
        main_layout.addWidget(self.source_label)

        # 滚动区域
        self.scroll = QScrollArea()
        self.scroll.setWidgetResizable(True)
        self.scroll.setObjectName("downloadScrollArea")
        self.scroll.setFrameShape(QFrame.NoFrame)
        self.scroll.setHorizontalScrollBarPolicy(Qt.ScrollBarAlwaysOff)
        self.scroll.verticalScrollBar().valueChanged.connect(self._on_scroll)

        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(4, 4, 4, 4)
        self.scroll_layout.setSpacing(6)

        self._refresh_list()

        self.scroll.setWidget(self.scroll_content)
        main_layout.addWidget(self.scroll)

    def _refresh_list(self):
        while self.scroll_layout.count() > 0:
            item = self.scroll_layout.takeAt(0)
            if item.widget():
                item.widget().setParent(None)
                item.widget().deleteLater()
        self._version_items = []
        self._highlighted_item = None

        self._visible_count = min(VERSION_BATCH_SIZE, len(self._all_versions))
        for i, jdk in enumerate(self._all_versions[:self._visible_count]):
            item = JDKVersionItem(jdk, self._source_index)
            self.scroll_layout.addWidget(item)
            self._version_items.append(item)

        # 不再锁定固定高度，让滚动区撑满父容器剩余空间，消除列表下方的空白
        self.scroll.setSizePolicy(QSizePolicy.Preferred, QSizePolicy.Expanding)
        # 若当前批次一次就能装下（无滚动条），继续加载更多直到出现滚动条或加载完毕
        QTimer.singleShot(0, self._ensure_loaded)

    def _ensure_loaded(self):
        """滚动区撑满后，若还能一次装下所有项（无滚动条），则继续加载更多，确保列表项不缺失。"""
        try:
            sb = self.scroll.verticalScrollBar()
            while sb.maximum() == 0 and self._visible_count < len(self._all_versions):
                self._load_more()
                sb = self.scroll.verticalScrollBar()
        except Exception:
            pass

    def _on_versions_fetched(self, versions):
        global JDK_VERSIONS
        JDK_VERSIONS = versions
        self._all_versions = list(JDK_VERSIONS)
        self._refresh_list()

    def select_version(self, version):
        # 滚动并高亮指定 JDK 版本（列表规模小，按需全部展开）
        while self._visible_count < len(self._all_versions):
            self._load_more()
        self._clear_highlight()
        for item in self._version_items:
            jdk = getattr(item, 'jdk_info', None)
            if jdk and jdk.get('version') == version:
                self.scroll.ensureWidgetVisible(item)
                try:
                    item.setStyleSheet("background:#eef6ff; border:2px solid #4a90d9; border-radius:8px;")
                except Exception:
                    pass
                self._highlighted_item = item
                # 高亮数秒后自动清除，避免蓝色目标框一直残留
                QTimer.singleShot(5000, self._clear_highlight)
                break

    def _clear_highlight(self):
        try:
            item = getattr(self, '_highlighted_item', None)
            if item is None:
                return
            self._highlighted_item = None
            try:
                item.setStyleSheet("")
            except Exception:
                pass
        except Exception:
            pass

    def _on_search(self):
        query = self.search_input.text().strip().lower()
        if not query:
            self._all_versions = list(JDK_VERSIONS)
        else:
            self._all_versions = [j for j in JDK_VERSIONS
                                  if query in j["name"].lower() or query in j["version"]]
        self._refresh_list()

    def _on_scroll(self, value):
        sb = self.scroll.verticalScrollBar()
        if sb.maximum() == 0:
            return
        if value >= sb.maximum() * 0.9:
            self._load_more()

    def _load_more(self):
        if self._visible_count >= len(self._all_versions):
            return
        new_count = min(self._visible_count + VERSION_BATCH_SIZE, len(self._all_versions))
        if new_count == self._visible_count:
            return

        for i in range(self._visible_count, new_count):
            jdk = self._all_versions[i]
            item = JDKVersionItem(jdk, self._source_index)
            self.scroll_layout.addWidget(item)
            self._version_items.append(item)

        self._visible_count = new_count

    def set_source(self, source_index):
        self._source_index = source_index
        source_name = JDK_SOURCES[source_index]["name"] if 0 <= source_index < len(JDK_SOURCES) else "清华TUNA"
        self.source_label.setText(f"下载源: {source_name}")
        for item in self._version_items:
            item._source_index = source_index


class JDKVersionItem(QFrame):
    def __init__(self, jdk_info, source_index=0):
        super().__init__()
        self.jdk_info = jdk_info
        self._source_index = source_index
        self._download_worker = None
        self.setObjectName("jdkVersionItem")
        self.setFixedHeight(50)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 0, 12, 0)
        layout.setSpacing(8)

        name_label = QLabel(jdk_info["name"])
        name_label.setObjectName("jdkVersionName")
        layout.addWidget(name_label)

        if jdk_info.get("lts"):
            lts_tag = QLabel("LTS")
            lts_tag.setObjectName("ltsTag")
            lts_tag.setFixedSize(32, 18)
            lts_tag.setAlignment(Qt.AlignCenter)
            layout.addWidget(lts_tag)

        desc_label = QLabel(jdk_info.get("desc", ""))
        desc_label.setObjectName("jdkVersionDesc")
        desc_label.setStyleSheet("color: #999; font-size: 12px;")
        layout.addWidget(desc_label, 1)

        self.download_btn = QPushButton("下载")
        self.download_btn.setObjectName("jdkDownloadBtn")
        self.download_btn.setFixedSize(60, 28)
        self.download_btn.clicked.connect(self._do_download)
        layout.addWidget(self.download_btn)

        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("jdkProgressBar")
        self.progress_bar.setFixedSize(100, 20)
        self.progress_bar.setVisible(False)
        layout.addWidget(self.progress_bar)

    def _do_download(self):
        version = self.jdk_info.get("version", "")
        src_id = JDK_SOURCES[self._source_index]["id"] if 0 <= self._source_index < len(JDK_SOURCES) else "tuna"

        # 获取具体下载URL
        url, filename = self._get_download_url(src_id, version)
        if not url:
            return

        # 创建保存目录
        base_dir = get_app_dir()
        jdk_dir = os.path.join(base_dir, 'jdk', f"jdk-{version}")
        os.makedirs(jdk_dir, exist_ok=True)
        save_path = os.path.join(jdk_dir, filename)

        self.download_btn.setVisible(False)
        self.progress_bar.setVisible(True)
        self.progress_bar.setValue(0)

        # 使用下载管理器
        dm = DownloadManager.instance()
        dm.add_download(
            f"JDK {version}",
            url,
            save_path,
            "jdk",
            dict(self.jdk_info),
            lambda s, sp: self._on_download_finished(s, sp)
        )

    def _on_download_finished(self, success, save_path):
        self.download_btn.setVisible(True)
        self.progress_bar.setVisible(False)
        if success:
            self.download_btn.setText("解压中...")
            self.download_btn.setEnabled(False)
            
            extract_dir = os.path.dirname(save_path)
            self._unzip_worker = UnzipWorker(save_path, extract_dir, flatten=True)
            self._unzip_worker.progress.connect(self.progress_bar.setValue, Qt.QueuedConnection)
            self._unzip_worker.finished.connect(self._on_unzip_finished, Qt.QueuedConnection)
            self.progress_bar.setVisible(True)
            self.progress_bar.setValue(0)
            self._unzip_worker.start()
    
    def _on_unzip_finished(self, success, message):
        self.progress_bar.setVisible(False)
        if success:
            self.download_btn.setText("已完成")
            self.download_btn.setEnabled(False)
        else:
            self.download_btn.setText("下载")
            self.download_btn.setEnabled(True)

    def _get_download_url(self, src_id, version):
        # 返回 (url, filename)
        # 带补丁号的 LTS/旧版用精确链接；23 及以后的新版本（含 26/27/28…）按镜像规律自动构造，不再写死上限
        if src_id in ("huawei", "tuna"):
            explicit = {
                "8": ("https://repo.huaweicloud.com/openjdk/8u422/b06/openjdk-8u422-windows-x64.zip", "openjdk-8u422-windows-x64.zip"),
                "11": ("https://repo.huaweicloud.com/openjdk/11.0.24/openjdk-11.0.24_windows-x64_bin.zip", "openjdk-11.0.24_windows-x64_bin.zip"),
                "17": ("https://repo.huaweicloud.com/openjdk/17.0.12/openjdk-17.0.12_windows-x64_bin.zip", "openjdk-17.0.12_windows-x64_bin.zip"),
                "21": ("https://repo.huaweicloud.com/openjdk/21.0.4/openjdk-21.0.4_windows-x64_bin.zip", "openjdk-21.0.4_windows-x64_bin.zip"),
                "22": ("https://repo.huaweicloud.com/openjdk/22.0.2/openjdk-22.0.2_windows-x64_bin.zip", "openjdk-22.0.2_windows-x64_bin.zip"),
            }
            if version in explicit:
                return explicit[version]
            url = f"https://repo.huaweicloud.com/openjdk/{version}/openjdk-{version}_windows-x64_bin.zip"
            return url, f"openjdk-{version}_windows-x64_bin.zip"
        elif src_id == "aliyun":
            explicit = {
                "8": ("https://mirrors.aliyun.com/openjdk/8u422/b06/openjdk-8u422-windows-x64.zip", "openjdk-8u422-windows-x64.zip"),
                "11": ("https://mirrors.aliyun.com/openjdk/11.0.24/openjdk-11.0.24_windows-x64_bin.zip", "openjdk-11.0.24_windows-x64_bin.zip"),
                "17": ("https://mirrors.aliyun.com/openjdk/17.0.12/openjdk-17.0.12_windows-x64_bin.zip", "openjdk-17.0.12_windows-x64_bin.zip"),
                "21": ("https://mirrors.aliyun.com/openjdk/21.0.4/openjdk-21.0.4_windows-x64_bin.zip", "openjdk-21.0.4_windows-x64_bin.zip"),
            }
            if version in explicit:
                return explicit[version]
            url = f"https://mirrors.aliyun.com/openjdk/{version}/openjdk-{version}_windows-x64_bin.zip"
            return url, f"openjdk-{version}_windows-x64_bin.zip"
        elif src_id == "tencent":
            explicit = {
                "8": ("https://mirrors.cloud.tencent.com/openjdk/8u422/b06/openjdk-8u422-windows-x64.zip", "openjdk-8u422-windows-x64.zip"),
                "11": ("https://mirrors.cloud.tencent.com/openjdk/11.0.24/openjdk-11.0.24_windows-x64_bin.zip", "openjdk-11.0.24_windows-x64_bin.zip"),
                "17": ("https://mirrors.cloud.tencent.com/openjdk/17.0.12/openjdk-17.0.12_windows-x64_bin.zip", "openjdk-17.0.12_windows-x64_bin.zip"),
                "21": ("https://mirrors.cloud.tencent.com/openjdk/21.0.4/openjdk-21.0.4_windows-x64_bin.zip", "openjdk-21.0.4_windows-x64_bin.zip"),
            }
            if version in explicit:
                return explicit[version]
            url = f"https://mirrors.cloud.tencent.com/openjdk/{version}/openjdk-{version}_windows-x64_bin.zip"
            return url, f"openjdk-{version}_windows-x64_bin.zip"
        elif src_id in ("injdk", "oracle"):
            # 这些源需要浏览器
            import webbrowser
            webbrowser.open(f"https://www.injdk.cn/")
            return (None, None)
        return (None, None)


class ResourceListPage(QWidget):
    def __init__(self, project_type, parent=None, source_type="mod", source_index=0, download_dir=None):
        super().__init__(parent)
        self.setObjectName("resourceListPage")
        self.setStyleSheet("background-color: transparent;")
        self._project_type = project_type
        self._source_type = source_type
        self._source_index = source_index
        self._current_page = 1
        self._items_per_page = 10
        self._total_hits = 0
        self._current_results = []
        self._search_worker = None
        self._version_worker = None
        self._current_request_id = 0
        self._icon_workers = []
        self._download_dir = download_dir or os.path.join(get_app_dir(), 'server')

        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)

        self.page_stack = QStackedWidget()

        # 列表页
        self.list_page = QWidget()
        self.list_page.setStyleSheet("background-color: transparent;")
        list_layout = QVBoxLayout(self.list_page)
        list_layout.setContentsMargins(15, 15, 15, 15)
        list_layout.setSpacing(12)

        # 保存位置选择
        save_dir_frame = QFrame()
        save_dir_frame.setObjectName("searchFrame")
        save_dir_layout = QHBoxLayout(save_dir_frame)
        save_dir_layout.setContentsMargins(12, 8, 12, 8)
        save_dir_layout.setSpacing(8)

        save_label = QLabel("保存位置:")
        save_label.setObjectName("filterLabel")
        
        self.save_dir_edit = QLineEdit()
        self.save_dir_edit.setObjectName("filterInput")
        self.save_dir_edit.setText(self._download_dir)
        self.save_dir_edit.setFixedHeight(28)
        
        browse_btn = QPushButton("浏览")
        browse_btn.setObjectName("searchBtn")
        browse_btn.setFixedSize(60, 28)
        browse_btn.clicked.connect(self._on_browse_save_dir)
        
        save_dir_layout.addWidget(save_label)
        save_dir_layout.addWidget(self.save_dir_edit)
        save_dir_layout.addWidget(browse_btn)
        save_dir_layout.addStretch()
        
        list_layout.addWidget(save_dir_frame)

        # 搜索栏
        search_frame = QFrame()
        search_frame.setObjectName("searchFrame")
        search_layout = QHBoxLayout(search_frame)
        search_layout.setContentsMargins(12, 10, 12, 10)
        search_layout.setSpacing(10)

        name_label = QLabel("名称")
        name_label.setObjectName("filterLabel")
        self.name_input = QLineEdit()
        self.name_input.setObjectName("filterInput")
        self.name_input.setPlaceholderText("搜索名称...")
        self.name_input.setFixedHeight(32)
        self.name_input.setFixedWidth(160)
        self.name_input.returnPressed.connect(self._do_search)

        version_label = QLabel("版本")
        version_label.setObjectName("filterLabel")
        self.version_input = QLineEdit()
        self.version_input.setObjectName("filterInput")
        self.version_input.setPlaceholderText("MC版本，如 1.16.5")
        self.version_input.setFixedHeight(32)
        self.version_input.setFixedWidth(110)
        self.version_input.returnPressed.connect(self._do_search)

        type_label = QLabel("类型")
        type_label.setObjectName("filterLabel")
        self.type_combo = QComboBox()
        self.type_combo.setObjectName("filterCombo")
        self.type_combo.setFixedHeight(32)
        self.type_combo.setFixedWidth(90)
        self.type_combo.setSizeAdjustPolicy(QComboBox.AdjustToMinimumContentsLengthWithIcon)
        self.type_combo.setMinimumContentsLength(4)
        if project_type == "mod":
            self.type_combo.addItems(["全部", "Fabric", "Forge", "NeoForge", "Quilt"])
        elif project_type == "modpack":
            self.type_combo.addItems(["全部", "Fabric", "Forge"])
        elif project_type == "plugin":
            self.type_combo.addItems(["全部", "Paper", "Spigot", "Purpur"])
        self.type_combo.currentIndexChanged.connect(lambda: setattr(self, '_current_page', 1))

        search_btn = QPushButton("搜索")
        search_btn.setObjectName("searchBtn")
        search_btn.setFixedSize(70, 32)
        search_btn.clicked.connect(self._do_search)

        reset_btn = QPushButton("重置")
        reset_btn.setObjectName("resetBtn")
        reset_btn.setFixedSize(60, 32)
        reset_btn.clicked.connect(self._reset_search)

        search_layout.addWidget(name_label)
        search_layout.addWidget(self.name_input)
        search_layout.addWidget(version_label)
        search_layout.addWidget(self.version_input)
        search_layout.addWidget(type_label)
        search_layout.addWidget(self.type_combo)
        search_layout.addWidget(search_btn)
        search_layout.addWidget(reset_btn)
        self.source_label = QLabel(self._get_source_name())
        self.source_label.setObjectName("filterLabel")
        self.source_label.setStyleSheet("color: #999; font-size: 11px; padding: 0 8px;")
        search_layout.addWidget(self.source_label)
        search_layout.addStretch()

        list_layout.addWidget(search_frame)

        # 结果区域
        self.result_scroll = QScrollArea()
        self.result_scroll.setWidgetResizable(True)
        self.result_scroll.setObjectName("resultScrollArea")
        self.result_scroll.setFrameShape(QFrame.NoFrame)

        self.result_content = QWidget()
        self.result_layout = QVBoxLayout(self.result_content)
        self.result_layout.setContentsMargins(0, 0, 0, 0)
        self.result_layout.setSpacing(10)

        self.result_scroll.setWidget(self.result_content)
        list_layout.addWidget(self.result_scroll, 1)

        # 分页栏
        paginator_frame = QFrame()
        paginator_frame.setObjectName("paginatorFrame")
        paginator_layout = QHBoxLayout(paginator_frame)
        paginator_layout.setContentsMargins(0, 8, 0, 8)
        paginator_layout.setSpacing(8)
        paginator_layout.setAlignment(Qt.AlignCenter)

        self.first_btn = QPushButton("<<")
        self.first_btn.setObjectName("paginatorBtn")
        self.first_btn.setFixedSize(36, 28)
        self.first_btn.clicked.connect(lambda: self._go_to_page(1))

        self.prev_btn = QPushButton("<")
        self.prev_btn.setObjectName("paginatorBtn")
        self.prev_btn.setFixedSize(36, 28)
        self.prev_btn.clicked.connect(lambda: self._go_to_page(self._current_page - 1))

        self.page_label = QLabel("1 / 1")
        self.page_label.setObjectName("paginatorLabel")

        self.next_btn = QPushButton(">")
        self.next_btn.setObjectName("paginatorBtn")
        self.next_btn.setFixedSize(36, 28)
        self.next_btn.clicked.connect(lambda: self._go_to_page(self._current_page + 1))

        self.last_btn = QPushButton(">>")
        self.last_btn.setObjectName("paginatorBtn")
        self.last_btn.setFixedSize(36, 28)
        self.last_btn.clicked.connect(lambda: self._go_to_page(self._total_pages))

        paginator_layout.addWidget(self.first_btn)
        paginator_layout.addWidget(self.prev_btn)
        paginator_layout.addWidget(self.page_label)
        paginator_layout.addWidget(self.next_btn)
        paginator_layout.addWidget(self.last_btn)

        list_layout.addWidget(paginator_frame)

        self._total_pages = 1

        self.page_stack.addWidget(self.list_page)
        main_layout.addWidget(self.page_stack)

        QTimer.singleShot(500, self._do_search)

    def set_source(self, source_type, source_index):
        """动态更新下载源"""
        self._source_type = source_type
        self._source_index = source_index
        if hasattr(self, 'source_label'):
            self.source_label.setText(self._get_source_name())

    def _get_source_name(self):
        """获取当前源名称"""
        if self._source_type == "mod":
            if 0 <= self._source_index < len(MOD_DL_SOURCES):
                return f"源: {MOD_DL_SOURCES[self._source_index]['name']}"
        elif self._source_type == "plugin":
            if 0 <= self._source_index < len(PLUGIN_SOURCES):
                return f"源: {PLUGIN_SOURCES[self._source_index]['name']}"
        return "源: Modrinth"

    def _reset_search(self):
        self.name_input.clear()
        self.version_input.clear()
        self.type_combo.setCurrentIndex(0)
        self._current_page = 1
        self._do_search()

    def _do_search(self):
        if self._search_worker and self._search_worker.isRunning():
            self._search_worker.cancel()
            try:
                self._search_worker.finished.disconnect()
                self._search_worker.error.disconnect()
            except:
                pass

        self._current_request_id += 1
        req_id = self._current_request_id

        query = self.name_input.text().strip()
        offset = (self._current_page - 1) * self._items_per_page

        version = self.version_input.text().strip()
        loader = self.type_combo.currentText()
        if loader == "全部":
            loader = ""

        self._search_worker = SearchWorker(req_id, query, self._project_type, self._items_per_page, offset, "relevance", version, loader, self._source_type, self._source_index)
        self._search_worker.finished.connect(self._on_search_finished, Qt.QueuedConnection)
        self._search_worker.error.connect(self._on_search_error, Qt.QueuedConnection)
        self._search_worker.start()

        self._clear_results()
        loading = QLabel("搜索中...")
        loading.setObjectName("loadingLabel")
        loading.setAlignment(Qt.AlignCenter)
        self.result_layout.addWidget(loading)

    def _on_search_finished(self, req_id, result):
        if req_id != self._current_request_id:
            return
        if not isinstance(result, dict):
            self._on_search_error(req_id, f"API返回格式异常")
            return
        if result.get("redirect"):
            self._clear_results()
            redirect_label = QLabel("该源不支持应用内搜索，已为您打开官网页面")
            redirect_label.setObjectName("emptyLabel")
            redirect_label.setAlignment(Qt.AlignCenter)
            self.result_layout.addWidget(redirect_label)
            self.result_layout.addStretch()
            self._current_results = []
            self._total_hits = 0
            self._total_pages = 1
            self.page_label.setText("1 / 1")
            return
        self._current_results = result.get('hits', [])
        self._total_hits = result.get('total_hits', 0)
        self._total_pages = max(1, (self._total_hits + self._items_per_page - 1) // self._items_per_page)
        self._refresh_results()

    def _on_search_error(self, req_id, error_msg):
        if req_id != self._current_request_id:
            return
        self._clear_results()
        err_label = QLabel(f"搜索失败: {error_msg}")
        err_label.setObjectName("errorLabel")
        err_label.setAlignment(Qt.AlignCenter)
        self.result_layout.addWidget(err_label)
        self.result_layout.addStretch()

    def _clear_results(self):
        items_to_delete = []
        while self.result_layout.count():
            item = self.result_layout.takeAt(0)
            w = item.widget()
            if w:
                if hasattr(w, 'clean_up'):
                    w.clean_up()
                w.setParent(None)
                items_to_delete.append(w)
        for w in items_to_delete:
            w.deleteLater()

    def _refresh_results(self):
        self._clear_results()

        if not self._current_results:
            empty = QLabel("暂无结果，请在上方输入关键词搜索")
            empty.setObjectName("emptyLabel")
            empty.setAlignment(Qt.AlignCenter)
            self.result_layout.addWidget(empty)
            self.result_layout.addStretch()
        else:
            for i, project in enumerate(self._current_results):
                item = ProjectItem(project)
                item.download_requested.connect(self._on_download_requested)
                self.result_layout.addWidget(item)
                
                opacity = QGraphicsOpacityEffect(item)
                opacity.setOpacity(0.0)
                item.setGraphicsEffect(opacity)
                
                anim = QPropertyAnimation(opacity, b"opacity")
                anim.setDuration(500)
                anim.setStartValue(0.0)
                anim.setEndValue(1.0)
                anim.setEasingCurve(QEasingCurve.OutCubic)
                anim.start()
                item._fade_anim = anim
                item._fade_opacity = opacity

        self.page_label.setText(f"{self._current_page} / {self._total_pages}")
        self.first_btn.setEnabled(self._current_page > 1)
        self.prev_btn.setEnabled(self._current_page > 1)
        self.next_btn.setEnabled(self._current_page < self._total_pages)
        self.last_btn.setEnabled(self._current_page < self._total_pages)

    def _go_to_page(self, page):
        if page < 1:
            page = 1
        if page > self._total_pages:
            page = self._total_pages
        if page != self._current_page:
            self._current_page = page
            self._do_search()

    def _on_download_requested(self, project):
        if self._project_type == "modpack":
            import webbrowser
            import urllib.parse
            project_url = project.get('page_url', '')
            if not project_url:
                slug = project.get('slug', '')
                if slug:
                    if self._source_type == "mod" and self._source_index < len(MOD_DL_SOURCES):
                        src_id = MOD_DL_SOURCES[self._source_index].get("id", "modrinth")
                        if src_id == "curseforge_mirror":
                            project_url = f"https://www.curseforge.com/minecraft/modpacks/{slug}"
                        elif src_id == "mcmod":
                            project_url = f"https://search.mcmod.cn/s?key={urllib.parse.quote(project.get('title', slug))}&filter=1"
                        else:
                            project_url = f"https://modrinth.com/modpack/{slug}"
                    else:
                        project_url = f"https://modrinth.com/modpack/{slug}"
            if project_url:
                webbrowser.open(project_url)
            return
        
        pid = project.get('project_id') or project.get('slug', '')
        if not pid:
            return
        
        if self._version_worker and self._version_worker.isRunning():
            self._version_worker.cancel()
        
        self._current_request_id += 1
        req_id = self._current_request_id
        
        filter_version = self.version_input.text().strip()
        filter_loader = self.type_combo.currentText()
        if filter_loader == "全部":
            filter_loader = ""
        
        detail_page = ProjectDetailPage(project, [], self._project_type, loading=True,
                                         filter_version=filter_version, filter_loader=filter_loader,
                                         download_dir=self._download_dir)
        detail_page.back_clicked.connect(self._back_to_list)
        self.page_stack.addWidget(detail_page)
        
        self.page_stack.setCurrentWidget(detail_page)
        
        # 右侧滑入动画
        page_width = self.page_stack.width()
        detail_page.move(page_width, 0)
        slide_anim = QPropertyAnimation(detail_page, b"pos")
        slide_anim.setDuration(500)
        slide_anim.setStartValue(QPoint(page_width, 0))
        slide_anim.setEndValue(QPoint(0, 0))
        slide_anim.setEasingCurve(QEasingCurve.OutCubic)
        slide_anim.start()
        detail_page._slide_anim = slide_anim
        
        self._version_worker = VersionFetchWorker2(req_id, pid, self._source_type, self._source_index)
        self._version_worker.finished.connect(
            lambda rid, vs, dp=detail_page, fv=filter_version, fl=filter_loader: 
                self._on_versions_loaded(rid, vs, dp, fv, fl),
            Qt.QueuedConnection
        )
        self._version_worker.error.connect(
            lambda rid, err, dp=detail_page: self._on_versions_error(rid, err, dp),
            Qt.QueuedConnection
        )
        self._version_worker.start()
    
    def _on_versions_loaded(self, req_id, versions, detail_page, filter_version="", filter_loader=""):
        try:
            if detail_page and hasattr(detail_page, 'set_versions'):
                # 按用户筛选条件排序版本
                filtered = self._sort_versions_by_filter(versions, filter_version, filter_loader)
                detail_page.set_versions(filtered)
        except RuntimeError:
            pass
    
    def _sort_versions_by_filter(self, versions, filter_version, filter_loader):
        if not filter_version and not filter_loader:
            return versions
        filtered = []
        others = []
        for v in versions:
            game_versions = v.get('game_versions', [])
            loaders = v.get('loaders', [])
            matches_version = not filter_version or filter_version in game_versions
            matches_loader = not filter_loader or filter_loader.lower() in [l.lower() for l in loaders]
            if matches_version and matches_loader:
                filtered.append(v)
            else:
                others.append(v)
        return filtered + others
    
    def _on_versions_error(self, req_id, error_msg, detail_page):
        try:
            if detail_page and hasattr(detail_page, 'set_error'):
                detail_page.set_error(error_msg)
        except RuntimeError:
            pass
    
    def _show_version_dialog(self, req_id, project, versions, project_type):
        if req_id != self._current_request_id:
            return
        detail_page = ProjectDetailPage(project, versions, project_type, download_dir=self._download_dir)
        detail_page.back_clicked.connect(self._back_to_list)
        self.page_stack.addWidget(detail_page)
        self.page_stack.setCurrentWidget(detail_page)

    def _back_to_list(self):
        if self._version_worker:
            try:
                self._version_worker.finished.disconnect()
                self._version_worker.error.disconnect()
            except:
                pass
            if self._version_worker.isRunning():
                self._version_worker.cancel()
            self._version_worker = None
        if self.page_stack.count() > 1:
            w = self.page_stack.widget(self.page_stack.count() - 1)
            page_width = self.page_stack.width()
            slide_anim = QPropertyAnimation(w, b"pos")
            slide_anim.setDuration(500)
            slide_anim.setStartValue(QPoint(0, 0))
            slide_anim.setEndValue(QPoint(page_width, 0))
            slide_anim.setEasingCurve(QEasingCurve.InCubic)
            w._slide_out_anim = slide_anim
            
            def _on_finished():
                try:
                    if hasattr(w, 'clean_up'):
                        w.clean_up()
                except:
                    pass
                self.page_stack.removeWidget(w)
                w.deleteLater()
            slide_anim.finished.connect(_on_finished)
            slide_anim.start()
            self.page_stack.setCurrentWidget(self.list_page)

    def _on_browse_save_dir(self):
        dir_path = QFileDialog.getExistingDirectory(self, "选择保存位置", self._download_dir)
        if dir_path:
            self._download_dir = dir_path
            self.save_dir_edit.setText(dir_path)


class ProjectItem(QFrame):
    download_requested = pyqtSignal(dict)

    def __init__(self, project, parent=None):
        super().__init__(parent)
        self.project = project
        self.setObjectName("projectItem")
        self.setMinimumHeight(85)
        self.setMaximumHeight(110)
        self._icon_worker = None
        self._icon_request_id = 0
        self._icon_timer = None
        self._destroyed = False

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 10, 12, 10)
        layout.setSpacing(12)

        # 图标
        self.icon_label = QLabel()
        self.icon_label.setObjectName("projectIcon")
        self.icon_label.setFixedSize(52, 52)
        self.icon_label.setScaledContents(True)
        layout.addWidget(self.icon_label)

        self._icon_timer = QTimer(self)
        self._icon_timer.setSingleShot(True)
        self._icon_timer.timeout.connect(self._load_icon_later)
        self._icon_timer.start(100 + hash(project.get('slug', '')) % 200)

        # 信息区
        info_layout = QVBoxLayout()
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(4)

        # 名称行
        name_layout = QHBoxLayout()
        name_layout.setContentsMargins(0, 0, 0, 0)
        name_layout.setSpacing(8)

        title = project.get('title', project.get('slug', 'Unknown'))
        name_label = QLabel(title)
        name_label.setObjectName("projectName")
        name_layout.addWidget(name_label)

        # 标签
        categories = project.get('display_categories', project.get('categories', []))
        for cat in categories[:3]:
            tag = QLabel(cat)
            tag.setObjectName("projectTag")
            tag.setFixedHeight(20)
            name_layout.addWidget(tag)
        name_layout.addStretch()
        info_layout.addLayout(name_layout)

        # 描述
        desc = project.get('description', '')
        if len(desc) > 140:
            desc = desc[:140] + '...'
        desc_label = QLabel(desc)
        desc_label.setObjectName("projectDesc")
        desc_label.setWordWrap(True)
        info_layout.addWidget(desc_label)

        # 元信息行
        meta_layout = QHBoxLayout()
        meta_layout.setContentsMargins(0, 0, 0, 0)
        meta_layout.setSpacing(16)

        versions = project.get('versions', [])
        if versions:
            ver_label = QLabel(f"MC: {versions[0]}")
            ver_label.setObjectName("projectMeta")
            meta_layout.addWidget(ver_label)

        downloads = project.get('downloads', 0)
        if downloads >= 10000:
            dl_text = f"{downloads / 10000:.1f}万"
        elif downloads >= 1000:
            dl_text = f"{downloads / 1000:.1f}千"
        else:
            dl_text = str(downloads)
        dl_label = QLabel(f"下载: {dl_text}")
        dl_label.setObjectName("projectMeta")
        meta_layout.addWidget(dl_label)

        # 作者
        author = project.get('author', '')
        if author:
            auth_label = QLabel(f"作者: {author}")
            auth_label.setObjectName("projectMeta")
            meta_layout.addWidget(auth_label)

        meta_layout.addStretch()
        info_layout.addLayout(meta_layout)
        layout.addLayout(info_layout, 1)

    def mousePressEvent(self, event):
        if event.button() == Qt.LeftButton:
            self.download_requested.emit(self.project)
        super().mousePressEvent(event)

    def _load_icon_later(self):
        if self._destroyed:
            return
        icon_url = self.project.get('icon_url', '')
        if not icon_url:
            return
        self._icon_request_id = hash(icon_url) & 0x7FFFFFFF
        self._icon_worker = IconLoadWorker(self._icon_request_id, icon_url)
        self._icon_worker.finished.connect(self._on_icon_loaded, Qt.QueuedConnection)
        self._icon_worker.start()

    def _on_icon_loaded(self, req_id, data):
        try:
            if self._destroyed:
                return
            if req_id != self._icon_request_id:
                return
            from PyQt5.QtGui import QPixmap
            pixmap = QPixmap()
            pixmap.loadFromData(data)
            if not pixmap.isNull():
                self.icon_label.setPixmap(pixmap.scaled(52, 52, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except RuntimeError:
            pass

    def clean_up(self):
        self._destroyed = True
        if self._icon_timer:
            self._icon_timer.stop()
            self._icon_timer = None
        if self._icon_worker:
            try:
                self._icon_worker.finished.disconnect()
            except:
                pass
            if self._icon_worker.isRunning():
                self._icon_worker.cancel()
            self._icon_worker = None
            self._icon_request_id = 0


class ProjectDetailPage(QWidget):
    back_clicked = pyqtSignal()

    def __init__(self, project, versions, project_type="mod", loading=False, parent=None, 
                 filter_version="", filter_loader="", download_dir=None):
        super().__init__(parent)
        self.project = project
        self.versions = versions
        self.project_type = project_type
        self.filter_version = filter_version
        self.filter_loader = filter_loader
        self._download_dir = download_dir or os.path.join(get_app_dir(), 'server')
        self.setObjectName("detailPage")
        self.setStyleSheet("background-color: transparent;")
        self._icon_worker = None
        self._icon_request_id = 0

        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)

        # 顶部栏：返回按钮
        top_bar = QHBoxLayout()
        back_btn = QPushButton("< 返回")
        back_btn.setObjectName("backBtn")
        back_btn.setFixedSize(70, 30)
        back_btn.clicked.connect(self.back_clicked.emit)
        top_bar.addWidget(back_btn)
        top_bar.addStretch()
        layout.addLayout(top_bar)

        # 项目信息区
        info_frame = QFrame()
        info_frame.setObjectName("detailInfoFrame")
        info_layout = QHBoxLayout(info_frame)
        info_layout.setContentsMargins(15, 15, 15, 15)
        info_layout.setSpacing(15)

        self.detail_icon = QLabel()
        self.detail_icon.setObjectName("detailIcon")
        self.detail_icon.setFixedSize(72, 72)
        self.detail_icon.setScaledContents(True)
        info_layout.addWidget(self.detail_icon)

        text_layout = QVBoxLayout()
        text_layout.setContentsMargins(0, 0, 0, 0)
        text_layout.setSpacing(6)

        title_label = QLabel(project.get('title', 'Unknown'))
        title_label.setObjectName("detailTitle")
        text_layout.addWidget(title_label)

        downloads = project.get('downloads', 0)
        if downloads >= 10000:
            dl_text = f"{downloads / 10000:.1f}万"
        else:
            dl_text = str(downloads)
        author = project.get('author', '')
        meta_label = QLabel(f"下载量: {dl_text}    作者: {author}")
        meta_label.setObjectName("detailMeta")
        text_layout.addWidget(meta_label)

        desc = project.get('description', '')
        desc_label = QLabel(desc)
        desc_label.setObjectName("detailDesc")
        desc_label.setWordWrap(True)
        text_layout.addWidget(desc_label)

        info_layout.addLayout(text_layout, 1)
        layout.addWidget(info_frame)

        # 版本列表
        ver_label = QLabel("版本列表")
        ver_label.setObjectName("detailVersionLabel")
        layout.addWidget(ver_label)

        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("detailScrollArea")
        scroll.setFrameShape(QFrame.NoFrame)

        scroll_content = QWidget()
        self.ver_list_layout = QVBoxLayout(scroll_content)
        self.ver_list_layout.setContentsMargins(0, 0, 0, 0)
        self.ver_list_layout.setSpacing(8)

        self.loading_label = QLabel("正在加载版本列表...")
        self.loading_label.setObjectName("loadingLabel")
        self.loading_label.setAlignment(Qt.AlignCenter)
        self.ver_list_layout.addWidget(self.loading_label)
        self.ver_list_layout.addStretch()

        if not loading:
            self.set_versions(versions)

        scroll.setWidget(scroll_content)
        layout.addWidget(scroll, 1)

        # 异步加载图标
        icon_url = project.get('icon_url', '')
        if icon_url:
            self._icon_request_id = hash(icon_url) & 0x7FFFFFFF
            self._icon_worker = IconLoadWorker(self._icon_request_id, icon_url)
            self._icon_worker.finished.connect(self._on_icon_loaded, Qt.QueuedConnection)
            self._icon_worker.start()

    def set_versions(self, versions):
        try:
            self.versions = versions
            self._clear_version_list()
            if not versions:
                empty = QLabel("暂无版本")
                empty.setObjectName("emptyLabel")
                empty.setAlignment(Qt.AlignCenter)
                self.ver_list_layout.addWidget(empty)
                self.ver_list_layout.addStretch()
                return
            for ver in versions[:30]:
                item = ProjectVersionItem(ver, self.project, self.project_type, download_dir=self._download_dir)
                self.ver_list_layout.addWidget(item)
            self.ver_list_layout.addStretch()
        except RuntimeError:
            pass

    def set_error(self, error_msg):
        try:
            self._clear_version_list()
            err = QLabel(f"加载失败: {error_msg}")
            err.setObjectName("errorLabel")
            err.setAlignment(Qt.AlignCenter)
            self.ver_list_layout.addWidget(err)
            self.ver_list_layout.addStretch()
        except RuntimeError:
            pass

    def _clear_version_list(self):
        items_to_delete = []
        while self.ver_list_layout.count():
            item = self.ver_list_layout.takeAt(0)
            w = item.widget()
            if w:
                w.setParent(None)
                items_to_delete.append(w)
        for w in items_to_delete:
            w.deleteLater()

    def _on_icon_loaded(self, req_id, data):
        try:
            if req_id != self._icon_request_id:
                return
            from PyQt5.QtGui import QPixmap
            pixmap = QPixmap()
            pixmap.loadFromData(data)
            if not pixmap.isNull():
                self.detail_icon.setPixmap(pixmap.scaled(72, 72, Qt.KeepAspectRatio, Qt.SmoothTransformation))
        except RuntimeError:
            pass
    
    def clean_up(self):
        if self._icon_worker:
            try:
                self._icon_worker.finished.disconnect()
            except:
                pass
            if self._icon_worker.isRunning():
                self._icon_worker.cancel()
            self._icon_worker = None


class DownloadDetailItem(QFrame):
    def __init__(self, download_item, parent=None):
        super().__init__(parent)
        self.item = download_item
        self.setObjectName("downloadDetailItem")
        self.setFixedHeight(72)
        
        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(10)
        
        info_layout = QVBoxLayout()
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(4)
        
        self.name_label = QLabel(download_item.name)
        self.name_label.setObjectName("dlItemName")
        
        self.status_label = QLabel("等待中...")
        self.status_label.setObjectName("dlItemStatus")
        
        info_layout.addWidget(self.name_label)
        info_layout.addWidget(self.status_label)
        layout.addLayout(info_layout, 1)
        
        self.progress_bar = QProgressBar()
        self.progress_bar.setObjectName("dlItemProgress")
        self.progress_bar.setTextVisible(True)
        self.progress_bar.setFixedWidth(200)
        self.progress_bar.setFixedHeight(24)
        self.progress_bar.setFormat("%p%")
        self.progress_bar.setValue(0)
        layout.addWidget(self.progress_bar)
        
        self.update_status()
    
    def update_status(self):
        item = self.item
        if item.item_type == "task":
            # 根据任务名称动态显示文案（核心下载/模组下载/备份等），不再统一写死“备份中”
            task_name = getattr(item, 'name', '') or ''
            if '备份' in task_name:
                verb = '备份中'
            elif '核心' in task_name:
                verb = '下载核心中'
            elif '模组' in task_name:
                verb = '下载模组中'
            else:
                verb = '处理中'
            if item.status == "downloading":
                if item.total and item.total > 0:
                    pct = int(item.downloaded * 100 / item.total) if item.total else 0
                    self.progress_bar.setValue(pct)
                    if item.total >= 1024 * 1024:
                        self.progress_bar.setFormat(f"{pct}% ({item.downloaded/1024/1024:.1f}/{item.total/1024/1024:.1f}MB)")
                    else:
                        self.progress_bar.setFormat(f"{pct}% ({item.downloaded/1024:.0f}/{item.total/1024:.0f}KB)")
                else:
                    self.progress_bar.setFormat("处理中...")
                self.status_label.setText(f"{verb}...")
            elif item.status == "error":
                self.progress_bar.setValue(0)
                self.progress_bar.setFormat("失败")
                self.status_label.setText(f"失败: {item.error_msg}")
            return
        if item.status == "pending":
            self.status_label.setText("等待中...")
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("等待中")
        elif item.status == "downloading":
            if item.total > 0:
                pct = int(item.downloaded * 100 / item.total)
                mb_down = item.downloaded / 1024 / 1024
                mb_total = item.total / 1024 / 1024
                self.progress_bar.setValue(pct)
                self.progress_bar.setFormat(f"{pct}% ({mb_down:.1f}/{mb_total:.1f}MB)")
                self.status_label.setText("下载中...")
            else:
                mb_down = item.downloaded / 1024 / 1024
                self.progress_bar.setFormat(f"{mb_down:.1f}MB")
                self.status_label.setText("下载中...")
        elif item.status == "completed":
            self.progress_bar.setValue(100)
            self.progress_bar.setFormat("已完成")
            self.status_label.setText("下载完成")
        elif item.status == "error":
            self.progress_bar.setValue(0)
            self.progress_bar.setFormat("失败")
            self.status_label.setText(f"失败: {item.error_msg}")


class DownloadManagerPage(QWidget):
    back_clicked = pyqtSignal()
    
    def __init__(self, parent=None):
        super().__init__(parent)
        self.setObjectName("downloadManagerPage")
        self._item_widgets = {}
        self._auto_closing = False
        
        layout = QVBoxLayout(self)
        layout.setContentsMargins(15, 15, 15, 15)
        layout.setSpacing(12)
        
        top_bar = QHBoxLayout()
        back_btn = QPushButton("< 返回")
        back_btn.setObjectName("backBtn")
        back_btn.setFixedSize(70, 30)
        back_btn.clicked.connect(self.back_clicked.emit)
        top_bar.addWidget(back_btn)
        
        title_label = QLabel("下载管理器")
        title_label.setObjectName("detailTitle")
        top_bar.addSpacing(10)
        top_bar.addWidget(title_label)
        top_bar.addStretch()
        
        clear_btn = QPushButton("清除已完成")
        clear_btn.setObjectName("searchBtn")
        clear_btn.setFixedSize(90, 30)
        clear_btn.clicked.connect(self._clear_completed)
        top_bar.addWidget(clear_btn)
        
        layout.addLayout(top_bar)
        
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setObjectName("detailScrollArea")
        scroll.setFrameShape(QFrame.NoFrame)
        
        self.scroll_content = QWidget()
        self.scroll_layout = QVBoxLayout(self.scroll_content)
        self.scroll_layout.setContentsMargins(0, 0, 0, 0)
        self.scroll_layout.setSpacing(8)
        
        self.empty_label = QLabel("暂无下载任务")
        self.empty_label.setObjectName("emptyLabel")
        self.empty_label.setAlignment(Qt.AlignCenter)
        self.scroll_layout.addWidget(self.empty_label)
        self.scroll_layout.addStretch()
        
        scroll.setWidget(self.scroll_content)
        layout.addWidget(scroll, 1)
        
        self._refresh_timer = QTimer(self)
        self._refresh_timer.timeout.connect(self._refresh_ui)
    
    def showEvent(self, event):
        self._auto_closing = False
        self._refresh_timer.start(500)
        self._refresh_ui()
        super().showEvent(event)
    
    def hideEvent(self, event):
        self._refresh_timer.stop()
        super().hideEvent(event)
    
    def _refresh_ui(self):
        try:
            dm = DownloadManager.instance()
            items = list(reversed(dm.items))
            
            current_ids = set(self._item_widgets.keys())
            new_ids = set(item.id for item in items)
            
            for old_id in current_ids - new_ids:
                w = self._item_widgets.pop(old_id)
                w.setParent(None)
                w.deleteLater()
            
            for item in items:
                if item.id in self._item_widgets:
                    self._item_widgets[item.id].update_status()
                else:
                    w = DownloadDetailItem(item)
                    self._item_widgets[item.id] = w
                    self.scroll_layout.insertWidget(0, w)
            
            has_items = len(items) > 0
            self.empty_label.setVisible(not has_items)
            
            # 没有任务时 0.5 秒后自动关闭
            if not has_items and not self._auto_closing:
                QTimer.singleShot(500, self._auto_close_if_empty)
        except RuntimeError:
            pass
    
    def _auto_close_if_empty(self):
        try:
            if self._auto_closing or not self.isVisible():
                return
            dm = DownloadManager.instance()
            if len(dm.items) == 0:
                self._auto_closing = True
                self.back_clicked.emit()
        except RuntimeError:
            pass
    
    def _clear_completed(self):
        dm = DownloadManager.instance()
        dm.items = [i for i in dm.items if i.status in ("downloading", "pending")]
        dm.status_changed.emit()
        self._refresh_ui()
    
    def clean_up(self):
        self._refresh_timer.stop()
        self._item_widgets.clear()


class ProjectVersionItem(QFrame):
    def __init__(self, version, project, project_type, parent=None, download_dir=None):
        super().__init__(parent)
        self.version = version
        self.project = project
        self.project_type = project_type
        self._download_dir = download_dir or os.path.join(get_app_dir(), 'server')
        self.setObjectName("versionItem")
        self.setFixedHeight(56)

        layout = QHBoxLayout(self)
        layout.setContentsMargins(12, 8, 12, 8)
        layout.setSpacing(12)

        info_layout = QVBoxLayout()
        info_layout.setContentsMargins(0, 0, 0, 0)
        info_layout.setSpacing(2)

        ver_name = version.get('name', version.get('version_number', 'Unknown'))
        name_label = QLabel(ver_name)
        name_label.setObjectName("versionItemName")
        info_layout.addWidget(name_label)

        game_versions = ', '.join(version.get('game_versions', [])[:3])
        loaders = ', '.join(version.get('loaders', [])[:2])
        meta_label = QLabel(f"MC: {game_versions}  |  {loaders}")
        meta_label.setObjectName("versionItemMeta")
        info_layout.addWidget(meta_label)

        layout.addLayout(info_layout, 1)

        download_btn = QPushButton("前往官网" if project_type == "modpack" else "下载")
        download_btn.setObjectName("versionDownloadBtn")
        download_btn.setFixedSize(84, 30)
        download_btn.clicked.connect(self._do_download)
        layout.addWidget(download_btn)

    def _do_download(self):
        files = self.version.get('files', [])
        if not files:
            return

        primary_file = None
        for f in files:
            if f.get('primary'):
                primary_file = f
                break
        if not primary_file:
            primary_file = files[0]

        url = primary_file.get('url', '')
        filename = primary_file.get('filename', 'download.jar')
        if not url:
            return

        project_name = self.project.get('title', self.project.get('slug', 'unknown'))

        server_folder = self._resolve_server_folder()
        if not server_folder:
            show_toast("请先选择服务器核心", "下载模组前请先在首页选择并下载服务器核心", level="warning")
            return

        if self.project_type == "modpack":
            # 整合包：下载到服务器目录下的 modpacks/ 并解压（不再只是打开网页）
            target_dir = os.path.join(server_folder, 'modpacks')
            os.makedirs(target_dir, exist_ok=True)
            save_path = os.path.join(target_dir, self._safe_filename(filename))
            self._add_to_manager(url, save_path, project_name, auto_extract=True)
            return

        # 模组 / 插件：直接保存到服务器核心的 mods / plugins 文件夹（启动器从这里加载）
        sub = 'plugins' if self.project_type == 'plugin' else 'mods'
        target_dir = os.path.join(server_folder, sub)
        os.makedirs(target_dir, exist_ok=True)
        save_path = os.path.join(target_dir, self._safe_filename(filename))
        if os.path.exists(save_path):
            show_toast("文件已存在", f"{os.path.basename(save_path)} 已存在，将覆盖", level="warning")
        self._add_to_manager(url, save_path, project_name, auto_extract=False)

    def _add_to_manager(self, url, save_path, name, auto_extract=False):
        def on_finished(success, sp):
            if success:
                show_toast("下载完成", f"已保存到：{sp}")
                if auto_extract and sp.endswith('.zip'):
                    try:
                        import zipfile
                        with zipfile.ZipFile(sp, 'r') as zip_ref:
                            zip_ref.extractall(os.path.dirname(sp))
                    except Exception as e:
                        print(f"解压失败: {e}")
            else:
                show_toast("下载失败", "请查看下载任务管理器", level="error")
        DownloadManager.instance().add_download(
            name, url, save_path, self.project_type, dict(self.project), on_finished
        )

    def _on_download_finished(self, success, msg, auto_extract, save_path):
        if success and auto_extract and save_path.endswith('.zip'):
            try:
                import zipfile
                with zipfile.ZipFile(save_path, 'r') as zip_ref:
                    zip_ref.extractall(os.path.dirname(save_path))
            except Exception as e:
                print(f"解压失败: {e}")

    @staticmethod
    def _safe_filename(name):
        import re
        name = os.path.basename(name)
        name = re.sub(r'[\\/:*?"<>|]', '_', name)
        return name or 'download.bin'

    def _resolve_server_folder(self):
        # 与启动器“打开模组文件夹”保持一致：使用已选择的服务器核心目录
        base_dir = get_app_dir()
        cfg = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(cfg):
                d = json.loads(open(cfg, 'r', encoding='utf-8').read() or '{}')
                sc = d.get('selected_core', '')
                if sc and os.path.exists(sc):
                    return os.path.dirname(sc)
        except Exception:
            pass
        return None


class DownloadPage(ContentPage):
    def __init__(self, title, parent=None, mod_source=0, plugin_source=0, jdk_source=0):
        super().__init__(title, parent)
        self._mod_source = mod_source
        self._plugin_source = plugin_source
        self._jdk_source = jdk_source
        self._download_save_dir = os.path.join(get_app_dir(), 'server')

        if self.left_panel.layout():
            while self.left_panel.layout().count():
                item = self.left_panel.layout().takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
        
        left_layout = self.left_panel.layout()
        left_layout.setContentsMargins(5, 10, 5, 10)
        left_layout.setSpacing(5)
        
        category_label = QLabel("下载分类")
        category_label.setObjectName("categoryLabel")
        category_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        left_layout.addWidget(category_label)
        left_layout.addSpacing(5)
        
        self.side_buttons = []
        btn_names = ["整合包", "服务器", "JDK", "mod", "插件"]
        
        for name in btn_names:
            btn = ModernTabButton(name)
            btn.setFixedHeight(38)
            btn.setCheckedAnimated(btn == btn_names[1])
            btn.clicked.connect(lambda checked, b=btn: self._on_side_clicked(b))
            left_layout.addWidget(btn)
            self.side_buttons.append(btn)
            
        left_layout.addStretch()

        if self.right_panel.layout():
            while self.right_panel.layout().count():
                item = self.right_panel.layout().takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
                    
        right_layout = self.right_panel.layout()
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_stack = QStackedWidget()
        
        self.modpack_page = ResourceListPage("modpack", download_dir=self._download_save_dir)
        self.right_stack.addWidget(self.modpack_page)
        self.server_download_page = ServerDownloadPage()
        self.right_stack.addWidget(self.server_download_page)
        self.jdk_page = JDKDownloadPage(source_index=self._jdk_source)
        self.right_stack.addWidget(self.jdk_page)

        self.server_download_page.jdk_needed.connect(self._on_jdk_needed)
        self.server_download_page.jdk_auto_select.connect(self._on_jdk_auto_select)
        self.mod_page = ResourceListPage("mod", source_type="mod", source_index=self._mod_source, download_dir=self._download_save_dir)
        self.right_stack.addWidget(self.mod_page)
        self.plugin_page = ResourceListPage("plugin", source_type="plugin", source_index=self._plugin_source, download_dir=self._download_save_dir)
        self.right_stack.addWidget(self.plugin_page)
        
        right_layout.addWidget(self.right_stack)
        self.right_stack.setCurrentIndex(1)

    def _update_download_dir(self):
        for page in [self.modpack_page, self.mod_page, self.plugin_page]:
            if hasattr(page, '_download_dir'):
                page._download_dir = self._download_save_dir

    def set_mod_source(self, source_index):
        """动态更新Mod下载源"""
        self._mod_source = source_index
        if hasattr(self, 'mod_page'):
            self.mod_page.set_source("mod", source_index)

    def set_plugin_source(self, source_index):
        """动态更新插件下载源"""
        self._plugin_source = source_index
        if hasattr(self, 'plugin_page'):
            self.plugin_page.set_source("plugin", source_index)

    def set_jdk_source(self, source_index):
        """动态更新JDK下载源"""
        self._jdk_source = source_index
        if hasattr(self, 'jdk_page'):
            self.jdk_page.set_source(source_index)

    def _on_jdk_needed(self, major, version):
        # 切到 JDK 下载页并预选所需版本，省去用户手动寻找
        self.right_stack.setCurrentWidget(self.jdk_page)
        if major:
            self.jdk_page.select_version(str(major))

    def _on_jdk_auto_select(self, major):
        # 用户尚未选择 JDK 时，自动选用已下载的对应版本（写入全局配置）
        if not major:
            return
        config_file = os.path.join(get_app_dir(), 'kgmcqd.txt')
        data = {}
        if os.path.exists(config_file):
            try:
                data = json.loads(open(config_file, 'r', encoding='utf-8').read() or '{}')
            except Exception:
                data = {}
        if data.get('selected_jdk'):
            return  # 用户已手动选择，不覆盖
        ok, path = is_jdk_downloaded(major)
        if ok and path:
            data['selected_jdk'] = path
            try:
                with open(config_file, 'w', encoding='utf-8') as f:
                    json.dump(data, f, ensure_ascii=False, indent=2)
                show_toast("已自动选择JDK", f"已为你自动选择 JDK {major}")
            except Exception:
                pass

    def _auto_download_jdk(self, major):
        """启动服务器时发现 JDK 缺失：自动下载并安装所需版本（软件自身具备该能力）。"""
        try:
            jp = self.jdk_page
            src_id = JDK_SOURCES[jp._source_index]["id"] if 0 <= jp._source_index < len(JDK_SOURCES) else "tuna"
            url, filename = jp._get_download_url(src_id, str(major))
            if not url:
                self.console.append(f"[错误] 无法获取 JDK {major} 下载链接，请到「JDK选择」手动下载")
                return
            base_dir = get_app_dir()
            jdk_dir = os.path.join(base_dir, 'jdk', f"jdk-{major}")
            os.makedirs(jdk_dir, exist_ok=True)
            save_path = os.path.join(jdk_dir, filename)
            self.console.append(f"[信息] 正在自动下载并安装所需 JDK {major}（完成后会自动选择，请稍候）…")
            show_toast("正在自动下载JDK", f"为启动服务器自动下载 JDK {major}")
            dm = DownloadManager.instance()
            def _on_fin(success, sp):
                if success:
                    zw = UnzipWorker(sp, os.path.dirname(sp), flatten=True)
                    zw.finished.connect(lambda ok, msg, m=major: self._on_jdk_auto_install(ok, msg, m))
                    zw.start()
                else:
                    self.console.append(f"[错误] JDK {major} 下载失败，请到「JDK选择」手动下载")
            dm.add_download(f"JDK {major}", url, save_path, "jdk", {"version": str(major)}, _on_fin)
        except Exception as e:
            self.console.append(f"[错误] 自动下载JDK失败: {e}")

    def _on_jdk_auto_install(self, ok, msg, major):
        if ok:
            self._on_jdk_auto_select(major)
            self.console.append(f"[信息] JDK {major} 已安装完成，可再次点击「启动」开始")
            show_toast("JDK已就绪", f"JDK {major} 安装完成，请再次点击启动")
        else:
            self.console.append(f"[错误] JDK {major} 解压失败: {msg}")

    def _on_side_clicked(self, btn):
        index = self.side_buttons.index(btn)
        for i, b in enumerate(self.side_buttons):
            b.setCheckedAnimated(i == index)
        
        current_index = self.right_stack.currentIndex()
        if current_index == index:
            return
        next_widget = self.right_stack.widget(index)
        current_widget = self.right_stack.currentWidget()
        page_width = self.right_stack.width()
        direction = 1 if index > current_index else -1
        
        next_widget.move(page_width * direction, 0)
        self.right_stack.setCurrentIndex(index)
        
        anim_in = QPropertyAnimation(next_widget, b"pos")
        anim_in.setDuration(500)
        anim_in.setStartValue(QPoint(page_width * direction, 0))
        anim_in.setEndValue(QPoint(0, 0))
        anim_in.setEasingCurve(QEasingCurve.OutCubic)
        anim_in.start()
        next_widget._slide_anim_in = anim_in
        
        if current_widget:
            anim_out = QPropertyAnimation(current_widget, b"pos")
            anim_out.setDuration(500)
            anim_out.setStartValue(QPoint(0, 0))
            anim_out.setEndValue(QPoint(-page_width * direction, 0))
            anim_out.setEasingCurve(QEasingCurve.OutCubic)
            anim_out.start()
            current_widget._slide_anim_out = anim_out


# 自定义镜像源选择器
class MirrorSelector(QFrame):
    selected_changed = pyqtSignal(int)
    
    def __init__(self, title="", sources=None, parent=None):
        super().__init__(parent)
        if sources is None:
            sources = MIRROR_SOURCES
        self.sources = sources
        self.setObjectName("mirrorSelector")
        self._current_index = 0
        self._expanded = False
        self._max_list_height = 200
        
        self.main_layout = QVBoxLayout(self)
        self.main_layout.setContentsMargins(0, 0, 0, 0)
        self.main_layout.setSpacing(0)
        
        self.btn = QPushButton()
        self.btn.setObjectName("mirrorSelectorBtn")
        self.btn.setFixedHeight(36)
        btn_layout = QHBoxLayout(self.btn)
        btn_layout.setContentsMargins(12, 0, 12, 0)
        btn_layout.setSpacing(8)
        
        self.current_label = QLabel(sources[0]['name'])
        self.current_label.setObjectName("mirrorSelectorText")
        self.current_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        
        self.arrow_label = QLabel("▾")
        self.arrow_label.setObjectName("mirrorSelectorArrow")
        self.arrow_label.setFixedWidth(16)
        self.arrow_label.setAlignment(Qt.AlignCenter)
        
        btn_layout.addWidget(self.current_label)
        btn_layout.addStretch()
        btn_layout.addWidget(self.arrow_label)
        self.btn.clicked.connect(self._toggle_list)
        
        self.main_layout.addWidget(self.btn)
        
        self.list_container = QFrame()
        self.list_container.setObjectName("mirrorListContainer")
        self.list_container.setMaximumHeight(0)
        list_container_layout = QVBoxLayout(self.list_container)
        list_container_layout.setContentsMargins(0, 4, 0, 0)
        list_container_layout.setSpacing(0)
        
        self.list_frame = QFrame()
        self.list_frame.setObjectName("mirrorSelectorList")
        list_layout = QVBoxLayout(self.list_frame)
        list_layout.setContentsMargins(4, 4, 4, 4)
        list_layout.setSpacing(2)
        
        self.item_buttons = []
        for i, m in enumerate(sources):
            item_btn = QPushButton(m['name'])
            item_btn.setObjectName("mirrorSelectorItem")
            item_btn.setFixedHeight(32)
            item_btn.setCheckable(True)
            item_btn.setChecked(i == 0)
            item_btn.clicked.connect(lambda checked, idx=i: self._select_item(idx))
            list_layout.addWidget(item_btn)
            self.item_buttons.append(item_btn)
        
        list_container_layout.addWidget(self.list_frame)
        self.main_layout.addWidget(self.list_container)
        
        self._anim = QPropertyAnimation(self.list_container, b"maximumHeight")
        self._anim.setDuration(500)
        self._anim.setEasingCurve(QEasingCurve.OutCubic)
    
    def _toggle_list(self):
        self._expanded = not self._expanded
        self.arrow_label.setText("▴" if self._expanded else "▾")
        
        self._anim.stop()
        if self._expanded:
            item_h = len(self.item_buttons) * 32 + (len(self.item_buttons) - 1) * 2 + 8
            target = min(item_h, self._max_list_height) + 4
            self._anim.setStartValue(0)
            self._anim.setEndValue(target)
        else:
            self._anim.setStartValue(self.list_container.maximumHeight())
            self._anim.setEndValue(0)
        self._anim.start()
    
    def _select_item(self, index):
        self._current_index = index
        self.current_label.setText(self.sources[index]['name'])
        for i, b in enumerate(self.item_buttons):
            b.setChecked(i == index)
        self._toggle_list()
        self.selected_changed.emit(index)
    
    def get_current_index(self):
        return self._current_index
    
    def set_current_index(self, index):
        if 0 <= index < len(self.sources):
            self._current_index = index
            self.current_label.setText(self.sources[index]['name'])
            for i, b in enumerate(self.item_buttons):
                b.setChecked(i == index)
    
    def get_current(self):
        if 0 <= self._current_index < len(self.sources):
            return self.sources[self._current_index]
        return self.sources[0]


class SettingsPage(ContentPage):
    def __init__(self, title, parent=None):
        super().__init__(title, parent)
        
        if self.left_panel.layout():
            while self.left_panel.layout().count():
                item = self.left_panel.layout().takeAt(0)
                if item.widget():
                    item.widget().deleteLater()
        
        left_layout = self.left_panel.layout()
        left_layout.setContentsMargins(5, 10, 5, 10)
        left_layout.setSpacing(5)
        
        settings_label = QLabel("设置分类")
        settings_label.setObjectName("categoryLabel")
        settings_label.setAlignment(Qt.AlignLeft | Qt.AlignVCenter)
        left_layout.addWidget(settings_label)
        left_layout.addSpacing(5)
        
        self.side_buttons = []
        btn_names = ["通用", "下载", "启动", "界面"]

        for name in btn_names:
            btn = ModernTabButton(name)
            btn.setFixedHeight(38)
            btn.setCheckedAnimated(btn == btn_names[1])
            btn.clicked.connect(lambda checked, b=btn: self._on_side_clicked(b))
            left_layout.addWidget(btn)
            self.side_buttons.append(btn)

        left_layout.addStretch()

        save_btn = QPushButton("保存设置")
        save_btn.setObjectName("saveSettingsBtn")
        save_btn.setFixedHeight(38)
        save_btn.setStyleSheet("")
        save_btn.clicked.connect(self._save_all_settings)
        left_layout.addWidget(save_btn)

        if self.right_panel.layout():
            while self.right_panel.layout().count():
                item = self.right_panel.layout().takeAt(0)
                if item.widget():
                    item.widget().deleteLater()

        right_layout = self.right_panel.layout()
        right_layout.setContentsMargins(0, 0, 0, 0)
        self.right_stack = QStackedWidget()

        for i, name in enumerate(btn_names):
            if name == "下载":
                page = self._create_download_settings()
            elif name == "启动":
                page = self._create_launch_settings()
            elif name == "通用":
                page = self._create_general_settings()
            elif name == "界面":
                page = self._create_interface_settings()
            else:
                page = QWidget()
                page_layout = QVBoxLayout(page)
                lbl = QLabel(f"{name} 设置")
                lbl.setObjectName("panelLabel")
                lbl.setAlignment(Qt.AlignCenter)
                page_layout.addWidget(lbl)
            self.right_stack.addWidget(page)

        right_layout.addWidget(self.right_stack)
        self.right_stack.setCurrentIndex(1)
        # 创建完成后加载已保存的设置，避免重启后界面显示恢复默认（如内存分配）
        self._load_all_settings()
    
    def _create_launch_settings(self):
        page = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)

        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel("启动设置")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignLeft)
        layout.addWidget(title)

        desc = QLabel("自定义服务器启动内存")
        desc.setObjectName("panelLabel")
        desc.setAlignment(Qt.AlignLeft)
        layout.addWidget(desc)
        layout.addSpacing(8)

        sec = QLabel("内存分配")
        sec.setObjectName("sectionTitle")
        layout.addWidget(sec)

        self.memory_auto_rb = QRadioButton("自动（保留2G系统内存）")
        self.memory_auto_rb.setObjectName("panelLabel")
        self.memory_auto_rb.setChecked(True)
        self.memory_auto_rb.toggled.connect(self._on_memory_mode_changed)
        layout.addWidget(self.memory_auto_rb)

        self.memory_custom_rb = QRadioButton("用户自己设置")
        self.memory_custom_rb.setObjectName("panelLabel")
        self.memory_custom_rb.toggled.connect(self._on_memory_mode_changed)
        layout.addWidget(self.memory_custom_rb)

        custom_frame = QFrame()
        custom_frame.setObjectName("searchFrame")
        custom_layout = QHBoxLayout(custom_frame)
        custom_layout.setContentsMargins(12, 8, 12, 8)
        custom_layout.setSpacing(8)

        self.memory_spin = QSpinBox()
        self.memory_spin.setRange(512, 65536)
        self.memory_spin.setValue(4096)
        self.memory_spin.setSuffix(" MB")
        self.memory_spin.setEnabled(False)
        self.memory_spin.valueChanged.connect(self._save_memory_settings)
        custom_layout.addWidget(QLabel("分配内存:"))
        custom_layout.addWidget(self.memory_spin)
        custom_layout.addStretch()

        layout.addWidget(custom_frame)
        layout.addStretch()
        return scroll

    def _on_memory_mode_changed(self):
        is_custom = self.memory_custom_rb.isChecked()
        self.memory_spin.setEnabled(is_custom)
        self._save_memory_settings()

    def _save_memory_settings(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
        except:
            pass
        mode = 'custom' if self.memory_custom_rb.isChecked() else 'auto'
        value = self.memory_spin.value()
        data['memory_mode'] = mode
        data['memory_value'] = value
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass
        # 同步到主窗口，避免主窗口 _save_config 用默认值覆盖（导致重启/启动恢复成默认）
        main_window = self.window()
        if hasattr(main_window, '_memory_mode'):
            main_window._memory_mode = mode
        if hasattr(main_window, '_memory_value'):
            main_window._memory_value = value

    def _load_memory_settings(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                mode = data.get('memory_mode', 'auto')
                value = data.get('memory_value', 4096)
                self.memory_auto_rb.setChecked(mode == 'auto')
                self.memory_custom_rb.setChecked(mode == 'custom')
                self.memory_spin.setValue(value)
                self.memory_spin.setEnabled(mode == 'custom')
        except:
            pass

    def _create_general_settings(self):
        page = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)

        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel("通用设置")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignLeft)
        layout.addWidget(title)

        desc = QLabel("服务器相关的通用设置")
        desc.setObjectName("panelLabel")
        desc.setAlignment(Qt.AlignLeft)
        layout.addWidget(desc)
        layout.addSpacing(8)

        # JVM 参数
        sec = QLabel("JVM 参数")
        sec.setObjectName("sectionTitle")
        layout.addWidget(sec)

        self.jvm_args_edit = QLineEdit()
        self.jvm_args_edit.setObjectName("filterInput")
        self.jvm_args_edit.setPlaceholderText("例如: -XX:+UseG1GC -XX:MaxGCPauseMillis=200")
        self.jvm_args_edit.setText(self._load_jvm_args_setting())
        self.jvm_args_edit.editingFinished.connect(self._save_jvm_args_setting)
        layout.addWidget(self.jvm_args_edit)

        jvm_desc = QLabel("附加的 JVM 启动参数，将在 -Xmx/-Xms 之后、-jar 之前传递给 java，多个参数用空格分隔")
        jvm_desc.setObjectName("panelLabel")
        jvm_desc.setWordWrap(True)
        layout.addWidget(jvm_desc)

        layout.addSpacing(8)

        backup_path_label = QLabel("备份保存位置")
        backup_path_label.setObjectName("sectionTitle")
        layout.addWidget(backup_path_label)

        backup_path_row = QHBoxLayout()
        self.backup_path_edit = QLineEdit()
        self.backup_path_edit.setObjectName("filterInput")
        backup_path_row.addWidget(self.backup_path_edit, 1)

        backup_path_btn = QPushButton("浏览...")
        backup_path_btn.setObjectName("searchBtn")
        backup_path_btn.setFixedWidth(80)
        backup_path_btn.clicked.connect(self._on_backup_path_browse)
        backup_path_row.addWidget(backup_path_btn)
        layout.addLayout(backup_path_row)

        backup_path_desc = QLabel("留空则使用默认位置（服务器核心目录下的BF文件夹）")
        backup_path_desc.setObjectName("panelLabel")
        backup_path_desc.setWordWrap(True)
        layout.addWidget(backup_path_desc)
        self._load_backup_path_setting()

        layout.addStretch()
        return scroll

    def _create_interface_settings(self):
        page = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)

        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)

        title = QLabel("界面设置")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignLeft)
        layout.addWidget(title)

        desc = QLabel("自定义应用外观")
        desc.setObjectName("panelLabel")
        desc.setAlignment(Qt.AlignLeft)
        layout.addWidget(desc)
        layout.addSpacing(8)

        sec = QLabel("主题模式")
        sec.setObjectName("sectionTitle")
        layout.addWidget(sec)

        self.theme_light_rb = QRadioButton("浅色模式")
        self.theme_light_rb.setObjectName("panelLabel")
        self.theme_light_rb.toggled.connect(self._on_theme_changed)
        layout.addWidget(self.theme_light_rb)

        self.theme_dark_rb = QRadioButton("深色模式")
        self.theme_dark_rb.setObjectName("panelLabel")
        self.theme_dark_rb.toggled.connect(self._on_theme_changed)
        layout.addWidget(self.theme_dark_rb)

        # 按已保存的主题设置初始选中态（blockSignals 防止初始化时误触发切换与保存）
        theme_is_dark = self._load_theme_mode() == 'dark'
        self.theme_light_rb.blockSignals(True)
        self.theme_dark_rb.blockSignals(True)
        self.theme_light_rb.setChecked(not theme_is_dark)
        self.theme_dark_rb.setChecked(theme_is_dark)
        self.theme_light_rb.blockSignals(False)
        self.theme_dark_rb.blockSignals(False)

        theme_desc = QLabel("浅色模式为默认模式，深色模式为实验性功能。切换主题与边框颜色后即时生效。")
        theme_desc.setObjectName("panelLabel")
        theme_desc.setWordWrap(True)
        layout.addWidget(theme_desc)

        layout.addSpacing(8)

        sec = QLabel("边框颜色")
        sec.setObjectName("sectionTitle")
        layout.addWidget(sec)

        color_row = QHBoxLayout()
        color_row.setSpacing(10)
        self._border_color_btns = []
        _, saved_border = load_ui_settings()
        for name, hexc in BORDER_COLOR_OPTIONS:
            btn = QPushButton(name)
            btn.setCheckable(True)
            btn.setCursor(Qt.PointingHandCursor)
            btn.setFixedHeight(34)
            btn._border_color = hexc
            _c = QColor(hexc)
            _soft = "rgba(%d,%d,%d,40)" % (_c.red(), _c.green(), _c.blue())
            btn.setStyleSheet(
                "QPushButton { background-color: transparent; border: 1px solid %s; border-radius: 6px; font-size: 12px; padding: 0px 6px; }"
                "QPushButton:hover { background-color: %s; }"
                "QPushButton:checked { background-color: %s; color: white; border: 1px solid %s; }"
                % (hexc, _soft, hexc, hexc)
            )
            btn.clicked.connect(lambda checked, b=btn: self._on_border_color_picked(b))
            color_row.addWidget(btn)
            self._border_color_btns.append(btn)
        layout.addLayout(color_row)

        color_hint = QLabel("选择后所有边框（卡片、输入框、按钮线框等）统一使用该颜色，自动适配深浅色")
        color_hint.setObjectName("panelLabel")
        color_hint.setWordWrap(True)
        layout.addWidget(color_hint)

        # 按已保存的边框颜色设置初始选中态
        for b in self._border_color_btns:
            b.blockSignals(True)
            b.setChecked(b._border_color.lower() == saved_border.lower())
            b.blockSignals(False)

        layout.addStretch()
        return scroll

    @staticmethod
    def _load_theme_mode():
        """读取已保存的主题模式（light/dark），读取失败默认浅色。"""
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    import json
                    data = json.loads(f.read())
                    return data.get('theme_mode', 'light')
        except:
            pass
        return 'light'

    def _save_theme_settings(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['theme_mode'] = 'dark' if self.theme_dark_rb.isChecked() else 'light'
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _on_theme_changed(self):
        self._save_theme_settings()
        main_window = self.window()
        if hasattr(main_window, '_apply_styles'):
            main_window._apply_styles()

    def _on_border_color_picked(self, btn):
        """选择边框颜色：保存并即时应用，无需重启。"""
        for b in getattr(self, '_border_color_btns', []) or []:
            b.blockSignals(True)
            b.setChecked(b is btn)
            b.blockSignals(False)
        save_ui_settings(border_color=btn._border_color)
        main_window = self.window()
        if hasattr(main_window, '_apply_styles'):
            main_window._apply_styles()
        show_toast("边框颜色已更新", "界面边框已应用新颜色", "success")

    def _save_all_settings(self):
        """统一保存所有设置，并同步到主窗口与下载页。"""
        main_window = self.window()
        # 同步下载源选择到主窗口状态
        if hasattr(main_window, '_mirror_index') and hasattr(self, 'server_mirror'):
            main_window._mirror_index = self.server_mirror.get_current_index()
            main_window._mod_source = self.mod_mirror.get_current_index()
            main_window._plugin_source = self.plugin_mirror.get_current_index()
            main_window._jdk_source = self.jdk_mirror.get_current_index()
        if hasattr(main_window, '_save_config'):
            main_window._save_config()
        # 保存各分项设置（均使用合并写入，互不影响）
        self._save_memory_settings()
        self._save_jvm_args_setting()
        # 自动备份开关已移至启动界面左侧栏，从启动页读取其状态
        if hasattr(main_window, 'pages') and len(main_window.pages) > 1:
            launch_page = main_window.pages[1]
            if hasattr(launch_page, 'auto_backup_checkbox'):
                self._on_auto_backup_changed(launch_page.auto_backup_checkbox.isChecked())
        self._save_backup_path(self.backup_path_edit.text())
        self._save_theme_settings()
        if hasattr(main_window, '_apply_styles'):
            main_window._apply_styles()
        # 刷新下载页源
        if hasattr(main_window, 'pages'):
            download_page = main_window.pages[2]
            if hasattr(download_page, 'set_mod_source'):
                download_page.set_mod_source(main_window._mod_source)
            if hasattr(download_page, 'set_plugin_source'):
                download_page.set_plugin_source(main_window._plugin_source)
            if hasattr(download_page, 'set_jdk_source'):
                download_page.set_jdk_source(main_window._jdk_source)
        show_toast("设置已保存", "所有设置已成功保存", "success")

    def _on_auto_backup_changed(self, checked):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['auto_backup_world'] = checked
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _load_backup_path_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                self.backup_path_edit.setText(data.get('backup_path', ''))
        except:
            pass

    def _on_backup_path_browse(self):
        from PyQt5.QtWidgets import QFileDialog
        path = QFileDialog.getExistingDirectory(self, "选择备份保存位置")
        if path:
            self.backup_path_edit.setText(path)
            self._save_backup_path(path)

    def _save_backup_path(self, path):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['backup_path'] = path
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _load_jvm_args_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                return data.get('jvm_args', '')
        except:
            pass
        return ''

    def _save_jvm_args_setting(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        data = {}
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['jvm_args'] = self.jvm_args_edit.text().strip()
        try:
            with open(config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass

    def _create_download_settings(self):
        page = QWidget()
        scroll = QScrollArea()
        scroll.setWidgetResizable(True)
        scroll.setFrameShape(QFrame.NoFrame)
        scroll.setWidget(page)
        
        layout = QVBoxLayout(page)
        layout.setContentsMargins(20, 20, 20, 20)
        layout.setSpacing(12)
        
        title = QLabel("下载源设置")
        title.setObjectName("pageTitle")
        title.setAlignment(Qt.AlignLeft)
        layout.addWidget(title)
        
        desc = QLabel("修改后需重启生效")
        desc.setObjectName("panelLabel")
        desc.setAlignment(Qt.AlignLeft)
        layout.addWidget(desc)
        layout.addSpacing(8)
        
        # 服务器核心下载源
        sec1 = QLabel("服务器核心下载源")
        sec1.setObjectName("sectionTitle")
        layout.addWidget(sec1)
        
        self.server_mirror = MirrorSelector("服务器核心下载源", MIRROR_SOURCES)
        self.server_mirror.selected_changed.connect(self._on_mirror_changed)
        layout.addWidget(self.server_mirror)
        
        self.mirror_desc = QLabel(MIRROR_SOURCES[0]['desc'])
        self.mirror_desc.setObjectName("panelLabel")
        self.mirror_desc.setWordWrap(True)
        layout.addWidget(self.mirror_desc)
        layout.addSpacing(8)
        
        # Mod下载源
        sec2 = QLabel("Mod下载源")
        sec2.setObjectName("sectionTitle")
        layout.addWidget(sec2)
        
        self.mod_mirror = MirrorSelector("Mod下载源", MOD_DL_SOURCES)
        self.mod_mirror.selected_changed.connect(self._on_mod_source_changed)
        layout.addWidget(self.mod_mirror)
        
        self.mod_desc = QLabel(MOD_DL_SOURCES[0]['desc'])
        self.mod_desc.setObjectName("panelLabel")
        self.mod_desc.setWordWrap(True)
        layout.addWidget(self.mod_desc)
        layout.addSpacing(8)
        
        # 插件下载源
        sec3 = QLabel("插件下载源")
        sec3.setObjectName("sectionTitle")
        layout.addWidget(sec3)
        
        self.plugin_mirror = MirrorSelector("插件下载源", PLUGIN_SOURCES)
        self.plugin_mirror.selected_changed.connect(self._on_plugin_source_changed)
        layout.addWidget(self.plugin_mirror)
        
        self.plugin_desc = QLabel(PLUGIN_SOURCES[0]['desc'])
        self.plugin_desc.setObjectName("panelLabel")
        self.plugin_desc.setWordWrap(True)
        layout.addWidget(self.plugin_desc)
        layout.addSpacing(16)
        
        sec4 = QLabel("JDK 下载")
        sec4.setObjectName("sectionTitle")
        layout.addWidget(sec4)
        
        self.jdk_mirror = MirrorSelector("JDK下载源", JDK_SOURCES)
        self.jdk_mirror.selected_changed.connect(self._on_jdk_source_changed)
        layout.addWidget(self.jdk_mirror)
        
        self.jdk_desc = QLabel(JDK_SOURCES[0]['desc'])
        self.jdk_desc.setObjectName("panelLabel")
        self.jdk_desc.setWordWrap(True)
        layout.addWidget(self.jdk_desc)
        layout.addSpacing(16)
        
        self.restart_btn = QPushButton("重启应用")
        self.restart_btn.setObjectName("searchBtn")
        self.restart_btn.setFixedSize(120, 36)
        self.restart_btn.clicked.connect(self._restart_app)
        layout.addWidget(self.restart_btn)
        
        layout.addStretch()
        return scroll
    
    def _on_mirror_changed(self, index):
        if 0 <= index < len(MIRROR_SOURCES):
            self.mirror_desc.setText(MIRROR_SOURCES[index]['desc'])
        # 直接同步到主窗口并保存，确保下载源一定被持久化（不依赖主窗口的事后连接）
        main_window = self.window()
        if hasattr(main_window, '_on_mirror_changed'):
            main_window._on_mirror_changed(index)
    
    def _on_mod_source_changed(self, index):
        if 0 <= index < len(MOD_DL_SOURCES):
            self.mod_desc.setText(MOD_DL_SOURCES[index]['desc'])
        main_window = self.window()
        if hasattr(main_window, '_on_mod_source_changed'):
            main_window._on_mod_source_changed(index)
    
    def _on_plugin_source_changed(self, index):
        if 0 <= index < len(PLUGIN_SOURCES):
            self.plugin_desc.setText(PLUGIN_SOURCES[index]['desc'])
        main_window = self.window()
        if hasattr(main_window, '_on_plugin_source_changed'):
            main_window._on_plugin_source_changed(index)
    
    def _on_jdk_source_changed(self, index):
        if 0 <= index < len(JDK_SOURCES):
            self.jdk_desc.setText(JDK_SOURCES[index]['desc'])
        main_window = self.window()
        if hasattr(main_window, '_on_jdk_source_changed'):
            main_window._on_jdk_source_changed(index)
    
    def _restart_app(self):
        self._save_all_settings()
        import subprocess
        # Nuitka onefile 下 sys.executable 指向临时解压目录，需用真实 exe 路径重启
        exe = os.path.abspath(sys.argv[0])
        if not os.path.isfile(exe):
            exe = os.path.join(get_app_dir(), os.path.basename(exe))
        subprocess.Popen([exe], **_hidden_subprocess_kwargs())
        QApplication.quit()
    
    def _save_all_settings(self):
        """统一保存所有设置：合并写入配置文件，绝不覆盖其它设置。"""
        main_window = self.window()
        # 将设置页当前选择同步到主窗口状态
        if hasattr(main_window, '_mirror_index'):
            main_window._mirror_index = self.server_mirror.get_current_index()
            main_window._mod_source = self.mod_mirror.get_current_index()
            main_window._plugin_source = self.plugin_mirror.get_current_index()
            main_window._jdk_source = self.jdk_mirror.get_current_index()
        # 主窗口负责下载源 + 内存的合并写入
        if hasattr(main_window, '_save_config'):
            main_window._save_config()
        # 分项设置各自合并写入，互不干扰
        self._save_memory_settings()
        if hasattr(self, '_save_theme_settings'):
            self._save_theme_settings()
        if hasattr(main_window, '_apply_styles'):
            main_window._apply_styles()
        # 实时同步下载页源
        if hasattr(main_window, 'pages'):
            download_page = main_window.pages[2]
            if hasattr(download_page, 'set_mod_source'):
                download_page.set_mod_source(main_window._mod_source)
            if hasattr(download_page, 'set_plugin_source'):
                download_page.set_plugin_source(main_window._plugin_source)
            if hasattr(download_page, 'set_jdk_source'):
                download_page.set_jdk_source(main_window._jdk_source)
        show_toast("设置已保存", "所有设置已成功保存", "success")

    def _load_all_settings(self):
        base_dir = get_app_dir()
        config_file = os.path.join(base_dir, 'kgmcqd.txt')
        try:
            if os.path.exists(config_file):
                with open(config_file, 'r', encoding='utf-8') as f:
                    data = json.loads(f.read())
                if hasattr(self, 'server_mirror'):
                    self.server_mirror.set_current_index(data.get('server_mirror', 0))
                if hasattr(self, 'mod_mirror'):
                    self.mod_mirror.set_current_index(data.get('mod_source', 0))
                if hasattr(self, 'plugin_mirror'):
                    self.plugin_mirror.set_current_index(data.get('plugin_source', 0))
                if hasattr(self, 'jdk_mirror'):
                    self.jdk_mirror.set_current_index(data.get('jdk_source', 0))
        except:
            pass
        self._load_memory_settings()
    
    def _on_side_clicked(self, btn):
        index = self.side_buttons.index(btn)
        for i, b in enumerate(self.side_buttons):
            b.setCheckedAnimated(i == index)
        
        current_index = self.right_stack.currentIndex()
        if current_index == index:
            return
        next_widget = self.right_stack.widget(index)
        current_widget = self.right_stack.currentWidget()
        page_width = self.right_stack.width()
        direction = 1 if index > current_index else -1
        
        next_widget.move(page_width * direction, 0)
        self.right_stack.setCurrentIndex(index)
        
        anim_in = QPropertyAnimation(next_widget, b"pos")
        anim_in.setDuration(500)
        anim_in.setStartValue(QPoint(page_width * direction, 0))
        anim_in.setEndValue(QPoint(0, 0))
        anim_in.setEasingCurve(QEasingCurve.OutCubic)
        anim_in.start()
        next_widget._slide_anim_in = anim_in
        
        if current_widget:
            anim_out = QPropertyAnimation(current_widget, b"pos")
            anim_out.setDuration(500)
            anim_out.setStartValue(QPoint(0, 0))
            anim_out.setEndValue(QPoint(-page_width * direction, 0))
            anim_out.setEasingCurve(QEasingCurve.OutCubic)
            anim_out.start()
            current_widget._slide_anim_out = anim_out


class ConfirmDialog(QDialog):
    """自定义确认对话框，与主应用风格一致"""

    def __init__(self, title, message, parent=None, confirm_text="确定", cancel_text="取消"):
        super().__init__(parent)
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Dialog | Qt.WindowStaysOnTopHint)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setModal(True)
        self._result = False
        self.setFixedSize(400, 220)

        self.setObjectName("confirmDialog")

        layout = QVBoxLayout(self)
        layout.setContentsMargins(28, 28, 28, 28)
        layout.setSpacing(14)

        title_label = QLabel(title)
        title_label.setObjectName("confirmTitle")
        title_label.setAlignment(Qt.AlignLeft)
        layout.addWidget(title_label)

        msg_label = QLabel(message)
        msg_label.setObjectName("confirmMsg")
        msg_label.setWordWrap(True)
        msg_label.setAlignment(Qt.AlignLeft)
        layout.addWidget(msg_label)

        layout.addStretch()

        btn_layout = QHBoxLayout()
        btn_layout.setSpacing(12)
        btn_layout.addStretch()

        no_btn = QPushButton(cancel_text)
        no_btn.setObjectName("confirmNoBtn")
        no_btn.setFixedSize(90, 34)
        no_btn.setCursor(Qt.PointingHandCursor)
        no_btn.clicked.connect(self._on_cancel)
        btn_layout.addWidget(no_btn)

        yes_btn = QPushButton(confirm_text)
        yes_btn.setObjectName("confirmYesBtn")
        yes_btn.setFixedSize(90, 34)
        yes_btn.setCursor(Qt.PointingHandCursor)
        yes_btn.clicked.connect(self._on_confirm)
        btn_layout.addWidget(yes_btn)

        layout.addLayout(btn_layout)

        if parent:
            parent_geo = parent.geometry()
            x = parent_geo.x() + (parent_geo.width() - self.width()) // 2
            y = parent_geo.y() + (parent_geo.height() - self.height()) // 2
            self.move(x, y)

    def _on_confirm(self):
        self._result = True
        self.accept()

    def _on_cancel(self):
        self._result = False
        self.reject()

    def get_result(self):
        return self._result

    def paintEvent(self, event):
        from PyQt5.QtGui import QPainter, QBrush, QColor
        theme_mode, _ = load_ui_settings()
        panel = '#2d2d2d' if theme_mode == 'dark' else '#fafafa'
        painter = QPainter(self)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.setPen(Qt.NoPen)
        painter.setBrush(QBrush(QColor(panel)))
        painter.drawRoundedRect(self.rect().adjusted(0, 0, -1, -1), 16, 16)
        painter.end()
        super().paintEvent(event)


class MainWindow(QWidget):
    def __init__(self):
        super().__init__()
        self.setWindowFlags(Qt.FramelessWindowHint | Qt.Window)
        self.setAttribute(Qt.WA_TranslucentBackground)
        self.setWindowTitle("KGMCQD")
        
        icon_path = get_resource_path("logo.png")
        if os.path.exists(icon_path):
            self.setWindowIcon(QIcon(icon_path))
        
        self.resize(1080, 720)
        self.setMinimumSize(1080, 720)
        self.setMaximumSize(1080, 720)
        self._normal_geometry = self.geometry()
        self._config_file = os.path.join(get_app_dir(), 'kgmcqd.txt')
        self._mirror_index = 0
        self._mod_source = 0
        self._plugin_source = 0
        self._jdk_source = 0
        # 先给内存配置一个默认值，避免任何时机下 _save_config 触发时因属性未定义而写回 'auto'
        self._memory_mode = 'auto'
        self._memory_value = 4096
        
        self._init_server_dir()
        self._load_config()
        
        main_layout = QVBoxLayout(self)
        main_layout.setContentsMargins(0, 0, 0, 0)
        main_layout.setSpacing(0)
        
        self.container = QFrame()
        self.container.setObjectName("container")
        
        container_layout = QVBoxLayout(self.container)
        container_layout.setContentsMargins(0, 0, 0, 0)
        container_layout.setSpacing(0)
        
        self.title_bar = TitleBar(self)
        container_layout.addWidget(self.title_bar)
        
        self.stack = QStackedWidget()
        self.stack.setObjectName("stack")
        
        self.tab_bar = TabBar(self)
        
        self.pages = []
        tab_names = ["资源", "启动", "下载", "联机", "设置"]
        for i, tab_name in enumerate(tab_names):
            if tab_name == "下载":
                page = DownloadPage(tab_name, mod_source=self._mod_source, plugin_source=self._plugin_source, jdk_source=self._jdk_source)
            elif tab_name == "设置":
                page = SettingsPage(tab_name)
            elif tab_name == "启动":
                page = LaunchPage()
            elif tab_name == "资源":
                page = ResourcePage()
            elif tab_name == "联机":
                page = LianjiPage(launch_page=self.pages[1])
            else:
                page = ContentPage(tab_name)
            self.stack.addWidget(page)
            self.pages.append(page)
        
        self.stack.currentChanged.connect(self._on_page_changed)
        
        settings_page = self.pages[4]
        if hasattr(settings_page, 'server_mirror'):
            settings_page.server_mirror.set_current_index(self._mirror_index)
            settings_page.server_mirror.selected_changed.connect(self._on_mirror_changed)
            if hasattr(settings_page, '_on_mirror_changed'):
                settings_page._on_mirror_changed(self._mirror_index)
        if hasattr(settings_page, 'mod_mirror'):
            settings_page.mod_mirror.set_current_index(self._mod_source)
            settings_page.mod_mirror.selected_changed.connect(self._on_mod_source_changed)
            if hasattr(settings_page, '_on_mod_source_changed'):
                settings_page._on_mod_source_changed(self._mod_source)
        if hasattr(settings_page, 'plugin_mirror'):
            settings_page.plugin_mirror.set_current_index(self._plugin_source)
            settings_page.plugin_mirror.selected_changed.connect(self._on_plugin_source_changed)
            if hasattr(settings_page, '_on_plugin_source_changed'):
                settings_page._on_plugin_source_changed(self._plugin_source)
        if hasattr(settings_page, 'jdk_mirror'):
            settings_page.jdk_mirror.set_current_index(self._jdk_source)
            settings_page.jdk_mirror.selected_changed.connect(self._on_jdk_source_changed)
            if hasattr(settings_page, '_on_jdk_source_changed'):
                settings_page._on_jdk_source_changed(self._jdk_source)
        
        self._download_page = DownloadManagerPage()
        self._download_page.back_clicked.connect(self._hide_download_manager)
        self.stack.addWidget(self._download_page)
        
        self._last_page_index = 1
        
        container_layout.addWidget(self.stack, 1)
        container_layout.addWidget(self.tab_bar)
        
        main_layout.addWidget(self.container)
        
        self._apply_styles()
        self._apply_rounded_mask(16)
        
        self.stack.setCurrentIndex(1)
        
        self._download_manager = DownloadManager.instance()
        self._download_manager.status_changed.connect(self._on_dm_status_changed)
    
    def show_download_manager(self):
        self._last_page_index = self.stack.currentIndex()
        page_height = self.stack.height()
        self._download_page.move(0, -page_height)
        self.stack.setCurrentWidget(self._download_page)
        
        slide_anim = QPropertyAnimation(self._download_page, b"pos")
        slide_anim.setDuration(500)
        slide_anim.setStartValue(QPoint(0, -page_height))
        slide_anim.setEndValue(QPoint(0, 0))
        slide_anim.setEasingCurve(QEasingCurve.OutCubic)
        slide_anim.start()
        self._download_page._slide_anim = slide_anim
    
    def _hide_download_manager(self):
        if 0 <= self._last_page_index < len(self.pages):
            page_height = self.stack.height()
            slide_anim = QPropertyAnimation(self._download_page, b"pos")
            slide_anim.setDuration(500)
            slide_anim.setStartValue(QPoint(0, 0))
            slide_anim.setEndValue(QPoint(0, -page_height))
            slide_anim.setEasingCurve(QEasingCurve.InCubic)
            
            def _on_finished():
                self.stack.setCurrentIndex(self._last_page_index)
                self._download_page.move(0, 0)
            slide_anim.finished.connect(_on_finished)
            slide_anim.start()
            self._download_page._slide_out_anim = slide_anim
    
    def _on_dm_status_changed(self):
        try:
            dm = self._download_manager
            self.title_bar.update_download_status(
                dm.get_active_count(),
                dm.get_total_count(),
                dm.get_total_percent()
            )
        except RuntimeError:
            pass
    
    def _init_server_dir(self):
        server_dir = os.path.join(get_app_dir(), 'server')
        os.makedirs(server_dir, exist_ok=True)
    
    def _load_config(self):
        if not os.path.exists(self._config_file):
            self._save_config()
            return
        try:
            with open(self._config_file, 'r', encoding='utf-8') as f:
                content = f.read().strip()
            if content:
                data = json.loads(content)
                self._mirror_index = data.get('mirror_index', data.get('server_mirror', 0))
                self._mod_source = data.get('mod_source', 0)
                self._plugin_source = data.get('plugin_source', 0)
                self._jdk_source = data.get('jdk_source', 0)
                self._memory_mode = data.get('memory_mode', 'auto')
                self._memory_value = data.get('memory_value', 4096)
        except:
            self._mirror_index = 0
            self._mod_source = 0
            self._plugin_source = 0
            self._jdk_source = 0
            self._memory_mode = 'auto'
            self._memory_value = 4096

    def _save_config(self):
        # 先读取已有配置再合并写入，避免覆盖其它设置（自动备份、备份路径、主题等）
        data = {}
        try:
            if os.path.exists(self._config_file):
                with open(self._config_file, 'r', encoding='utf-8') as f:
                    content = f.read().strip()
                    if content:
                        data = json.loads(content)
        except:
            pass
        data['server_mirror'] = self._mirror_index
        data['mod_source'] = self._mod_source
        data['plugin_source'] = self._plugin_source
        data['jdk_source'] = self._jdk_source
        data['memory_mode'] = getattr(self, '_memory_mode', 'auto')
        data['memory_value'] = getattr(self, '_memory_value', 4096)
        try:
            with open(self._config_file, 'w', encoding='utf-8') as f:
                json.dump(data, f, ensure_ascii=False, indent=2)
        except:
            pass
    
    def _on_mirror_changed(self, index):
        self._mirror_index = index
        self._save_config()
    
    def _on_mod_source_changed(self, index):
        self._mod_source = index
        self._save_config()
        # 实时更新下载页面源
        download_page = self.pages[2]
        if hasattr(download_page, 'set_mod_source'):
            download_page.set_mod_source(index)

    def _on_plugin_source_changed(self, index):
        self._plugin_source = index
        self._save_config()
        # 实时更新下载页面源
        download_page = self.pages[2]
        if hasattr(download_page, 'set_plugin_source'):
            download_page.set_plugin_source(index)

    def _on_jdk_source_changed(self, index):
        self._jdk_source = index
        self._save_config()
        # 实时更新下载页面源
        download_page = self.pages[2]
        if hasattr(download_page, 'set_jdk_source'):
            download_page.set_jdk_source(index)
    
    def _on_page_changed(self, index):
        try:
            current_widget = self.stack.widget(index)
            if current_widget is None:
                return
            page_width = self.stack.width()
            if page_width <= 0:
                return
            # 根据切换方向决定滑入方向
            if not hasattr(self, '_prev_page_index'):
                self._prev_page_index = index
                return
            if index > self._prev_page_index:
                start_x = page_width
            else:
                start_x = -page_width
            self._prev_page_index = index
            current_widget.move(start_x, 0)
            slide_anim = QPropertyAnimation(current_widget, b"pos")
            slide_anim.setDuration(500)
            slide_anim.setStartValue(QPoint(start_x, 0))
            slide_anim.setEndValue(QPoint(0, 0))
            slide_anim.setEasingCurve(QEasingCurve.OutCubic)
            slide_anim.start()
            current_widget._page_slide_anim = slide_anim
        except Exception:
            pass
    
    def _apply_styles(self):
        theme_mode, border_color = load_ui_settings()

        if theme_mode == 'dark':
            bg_main = '#1e1e1e'
            bg_card = '#252525'
            bg_panel = '#2d2d2d'
            bg_input = '#3c3c3c'
            text_main = '#e0e0e0'
            text_sec = '#a0a0a0'
            text_hint = '#606060'
            border_col = border_color
            border_hover = accent_color_for_theme(border_color, theme_mode)
            hover_col = '#3d3d3d'
        else:
            bg_main = '#ffffff'
            bg_card = '#ffffff'
            bg_panel = '#fafafa'
            bg_input = '#ffffff'
            text_main = '#333333'
            text_sec = '#555555'
            text_hint = '#999999'
            border_col = border_color
            border_hover = accent_color_for_theme(border_color, theme_mode)
            hover_col = '#f5f5f5'

        # 边框/强调色（按钮线框、选中态、进度条、焦点框等统一使用）
        accent_col = accent_color_for_theme(border_color, theme_mode)
        accent_soft = accent_soft_rgba(border_color, theme_mode)

        style = """
            * {
                font-family: '微软雅黑';
            }
            #container {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 16px;
            }
            
            #titleBar {
                background-color: __BG_MAIN__;
                border-top-left-radius: 16px;
                border-top-right-radius: 16px;
                border-bottom: 1px solid rgba(0, 0, 0, 20);
            }
            
            #titleLabel {
                color: __TEXT_MAIN__;
                font-size: 15px;
                font-weight: bold;
            }
            
            #closeBtn, #minBtn, #maxBtn {
                border: 1px solid __ACCENT_COL__;
                border-radius: 7px;
                font-size: 10px;
                color: __ACCENT_COL__;
                font-family: Arial;
                padding: 0px;
                background-color: transparent;
            }
            
            #titleBar:hover #closeBtn, 
            #titleBar:hover #minBtn, 
            #titleBar:hover #maxBtn {
                color: __ACCENT_COL__;
            }
            
            #closeBtn:hover, #minBtn:hover, #maxBtn:hover {
                background-color: __ACCENT_SOFT__;
            }
            
            #stack {
                background-color: __BG_MAIN__;
            }
            
            #contentPage {
                background-color: __BG_MAIN__;
            }
            
            #leftPanel {
                background-color: __BG_PANEL__;
                border-radius: 10px;
                border: 1px solid __BORDER_COL__;
            }
            
            #rightPanel {
                background-color: __BG_PANEL__;
                border-radius: 10px;
                border: 1px solid __BORDER_COL__;
            }
            
            #panelLabel {
                color: __TEXT_HINT__;
                font-size: 14px;
            }

            QCheckBox {
                spacing: 8px;
                color: __TEXT_MAIN__;
            }
            QCheckBox::indicator {
                width: 20px;
                height: 20px;
                border: 2px solid __BORDER_COL__;
                border-radius: 4px;
                background-color: __BG_PANEL__;
            }
            QCheckBox::indicator:hover {
                border-color: __ACCENT_COL__;
            }
            QCheckBox::indicator:checked {
                background-color: __ACCENT_COL__;
                border: 2px solid __ACCENT_COL__;
            }

            QRadioButton {
                spacing: 8px;
                color: __TEXT_MAIN__;
            }
            QRadioButton::indicator {
                width: 20px;
                height: 20px;
                border: 2px solid __BORDER_COL__;
                border-radius: 10px;
                background-color: __BG_PANEL__;
            }
            QRadioButton::indicator:hover {
                border-color: __ACCENT_COL__;
            }
            QRadioButton::indicator:checked {
                background-color: __ACCENT_COL__;
                border: 2px solid __ACCENT_COL__;
            }

            QScrollBar:vertical {
                width: 8px;
                background: transparent;
                border-radius: 4px;
            }
            QScrollBar::handle:vertical {
                background: rgba(128,128,128,110);
                border-radius: 4px;
                min-height: 24px;
            }
            QScrollBar::handle:vertical:hover {
                background: rgba(128,128,128,170);
            }
            QScrollBar::add-line:vertical, QScrollBar::sub-line:vertical {
                height: 0px;
            }
            QScrollBar::add-page:vertical, QScrollBar::sub-page:vertical {
                background: transparent;
            }
            QScrollBar:horizontal {
                height: 8px;
                background: transparent;
                border-radius: 4px;
            }
            QScrollBar::handle:horizontal {
                background: rgba(128,128,128,110);
                border-radius: 4px;
                min-width: 24px;
            }

            QFrame#serverPropsCard {
                background-color: __BG_PANEL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            QLabel#serverPropsTitle {
                color: __TEXT_SEC__;
                font-weight: bold;
                font-size: 14px;
            }
            QTextBrowser#serverPropsBrowser {
                background-color: __BG_MAIN__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
                padding: 8px;
                font-family: Consolas, monospace;
                font-size: 12px;
            }
            QLineEdit#serverPropsLineEdit {
                background-color: __BG_MAIN__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 4px;
                padding: 4px 8px;
                font-family: Consolas, monospace;
                font-size: 12px;
            }
            QLineEdit#serverPropsLineEdit:focus {
                border: 1px solid #1abc9c;
                outline: none;
            }
            QFrame#serverPropsRow {
                background-color: transparent;
                border-bottom: 1px solid __BORDER_COL__;
            }
            QFrame#serverIconCard {
                background-color: __BG_PANEL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            
            #pageTitle {
                color: __TEXT_MAIN__;
                font-size: 18px;
                font-weight: bold;
            }
            
            #sectionTitle {
                color: __TEXT_MAIN__;
                font-size: 14px;
                font-weight: bold;
                padding: 4px 0px;
            }
            
            #categoryLabel {
                color: __TEXT_SEC__;
                font-size: 14px;
                font-weight: bold;
                padding-left: 5px;
            }
            
            #tabBar {
                background-color: __BG_MAIN__;
                border-bottom-left-radius: 16px;
                border-bottom-right-radius: 16px;
                border-top: 1px solid rgba(0, 0, 0, 20);
            }
            
            #downloadScrollArea {
                background-color: transparent;
            }
            
            /* 大分类卡片 */
            #collapsibleCard {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 12px;
            }
            
            #cardHeader {
                background-color: transparent;
            }
            #cardHeader:hover {
                background-color: __HOVER_COL__;
                border-top-left-radius: 12px;
                border-top-right-radius: 12px;
            }
            
            #cardTitle {
                color: __TEXT_MAIN__;
                font-size: 15px;
                font-weight: 500;
            }
            
            #cardArrow {
                color: __TEXT_HINT__;
                font-size: 10px;
            }
            
            #cardContent {
                background-color: transparent;
            }
            
            /* 小分类卡片（核心） */
            #coreCard {
                background-color: __BG_PANEL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            
            #coreCardHeader {
                background-color: transparent;
            }
            #coreCardHeader:hover {
                background-color: __HOVER_COL__;
                border-top-left-radius: 8px;
                border-top-right-radius: 8px;
            }
            
            #coreCardName {
                color: __TEXT_MAIN__;
                font-size: 14px;
                font-weight: 500;
            }
            
            #coreCardArrow {
                color: __TEXT_HINT__;
                font-size: 9px;
            }
            
            #coreCardTag {
                color: __TEXT_HINT__;
                font-size: 11px;
                background-color: __HOVER_COL__;
                border-radius: 4px;
                padding: 0 8px;
            }
            
            #coreSearchInput {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                padding: 0 8px;
                font-size: 12px;
                color: __TEXT_MAIN__;
            }
            #coreSearchInput:focus {
                border: 1px solid __BORDER_HOVER__;
                outline: none;
            }
            #coreSearchInput::placeholder {
                color: __TEXT_HINT__;
            }
            
            #coreSearchBtn {
                background-color: __HOVER_COL__;
                color: __TEXT_SEC__;
                border: 1px solid rgba(0,0,0,10);
                border-radius: 4px;
                font-size: 11px;
                padding: 0px;
            }
            #coreSearchBtn:hover {
                background-color: #d0d0d0;
            }
            
            #coreCardContent {
                background-color: transparent;
            }
            
            /* 版本列表 */
            #versionScrollArea {
                background-color: transparent;
            }
            
            #versionItem {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
            }
            #versionItem:hover {
                background-color: __HOVER_COL__;
            }
            
            #versionLabel {
                color: __TEXT_SEC__;
                font-size: 13px;
            }
            
            #versionDownloadBtn {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: none;
                border-radius: 4px;
                font-size: 12px;
            }
            #versionDownloadBtn:hover {
                background-color: #d8d8d8;
            }
            #versionDownloadBtn:pressed {
                background-color: #c8c8c8;
            }
            
            #jdkVersionItem {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            #jdkVersionItem:hover {
                background-color: __HOVER_COL__;
            }
            
            #jdkVersionName {
                color: __TEXT_MAIN__;
                font-size: 14px;
                font-weight: bold;
            }
            
            #ltsTag {
                background-color: __ACCENT_SOFT__;
                color: __ACCENT_COL__;
                border: 1px solid __ACCENT_COL__;
                border-radius: 4px;
                font-size: 11px;
                font-weight: bold;
            }
            
            #jdkVersionDesc {
                color: __TEXT_HINT__;
                font-size: 12px;
            }
            
            #jdkDownloadBtn {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: none;
                border-radius: 6px;
                font-size: 12px;
            }
            #jdkDownloadBtn:hover {
                background-color: __ACCENT_SOFT__;
                color: __ACCENT_COL__;
            }
            #jdkDownloadBtn:pressed {
                background-color: __ACCENT_COL__;
                color: __BG_MAIN__;
            }
            
            #jdkProgressBar {
                background-color: __HOVER_COL__;
                border: none;
                border-radius: 4px;
                text-align: center;
            }
            #jdkProgressBar::chunk {
                background-color: __ACCENT_COL__;
                border-radius: 4px;
            }
            
            #sourceLabel {
                color: __TEXT_SEC__;
                font-size: 12px;
                padding-left: 4px;
            }
            
            #versionProgressBar {
                background-color: __HOVER_COL__;
                border: none;
                border-radius: 4px;
                text-align: center;
                color: __TEXT_MAIN__;
                font-size: 10px;
            }
            #versionProgressBar::chunk {
                background-color: __ACCENT_COL__;
                border-radius: 4px;
            }

            #backBtn {
                background-color: transparent;
                border: none;
                color: __TEXT_SEC__;
                font-size: 13px;
            }
            #backBtn:hover {
                color: __TEXT_MAIN__;
            }

            #detailInfoFrame {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            #detailTitle {
                color: __TEXT_MAIN__;
                font-size: 18px;
                font-weight: bold;
            }
            #detailMeta {
                color: __TEXT_HINT__;
                font-size: 12px;
            }
            #detailDesc {
                color: __TEXT_SEC__;
                font-size: 12px;
            }
            #detailVersionLabel {
                color: __TEXT_SEC__;
                font-size: 14px;
                font-weight: bold;
            }
            #versionItemName {
                color: __TEXT_MAIN__;
                font-size: 13px;
                font-weight: bold;
            }
            #versionItemMeta {
                color: __TEXT_HINT__;
                font-size: 11px;
            }
            
            #loadingLabel {
                color: __TEXT_HINT__;
                font-size: 13px;
                padding: 8px;
            }
            
            /* 镜像源选择器 */
            #mirrorSelector {
                background-color: transparent;
            }
            
            #mirrorSelectorBtn {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
                text-align: left;
            }
            #mirrorSelectorBtn:hover {
                border-color: __BORDER_HOVER__;
            }
            
            #mirrorSelectorText {
                color: __TEXT_MAIN__;
                font-size: 13px;
            }
            
            #mirrorSelectorArrow {
                color: __TEXT_HINT__;
                font-size: 12px;
            }
            
            #mirrorSelectorList {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            
            #mirrorSelectorItem {
                background-color: transparent;
                border: none;
                border-radius: 6px;
                text-align: left;
                padding: 0 12px;
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            #mirrorSelectorItem:hover {
                background-color: __HOVER_COL__;
            }
            #mirrorSelectorItem:checked {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                font-weight: 500;
            }
            
            /* 资源列表页面 */
            #filterFrame {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
                padding: 12px 15px;
            }
            
            #filterLabel {
                color: __TEXT_SEC__;
                font-size: 13px;
                font-weight: 500;
            }
            
            #filterInput {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                padding: 0 10px;
                font-size: 13px;
                color: __TEXT_MAIN__;
            }
            #filterInput:focus {
                border: 1px solid __BORDER_HOVER__;
                outline: none;
                background-color: __BG_MAIN__;
            }
            
            #filterCombo {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                padding: 0 8px;
                font-size: 13px;
                color: __TEXT_MAIN__;
                min-width: 150px;
            }
            #filterCombo:focus {
                border: 1px solid __BORDER_HOVER__;
                outline: none;
            }
            
            #resourceScrollArea {
                background-color: transparent;
            }
            
            #resourceItem {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
            }
            #resourceItem:hover {
                border: 1px solid rgba(0, 0, 0, 25);
                background-color: __BG_PANEL__;
            }
            
            #resourceIcon {
                background-color: __HOVER_COL__;
                border-radius: 8px;
            }
            
            #resourceName {
                color: __TEXT_MAIN__;
                font-size: 15px;
                font-weight: 500;
            }
            
            #resourceDesc {
                color: __TEXT_HINT__;
                font-size: 12px;
            }
            
            #resourceUrl {
                color: __TEXT_SEC__;
                font-size: 11px;
            }
            
            #resourceVisitBtn {
                background-color: __HOVER_COL__;
                border: none;
                border-radius: 6px;
                font-size: 12px;
                color: __TEXT_SEC__;
            }
            #resourceVisitBtn:hover {
                background-color: #d8d8d8;
                color: __TEXT_MAIN__;
            }
            
            #paginatorFrame {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
                padding: 8px 15px;
            }
            
            #paginatorBtn {
                background-color: __HOVER_COL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            #paginatorBtn:hover {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
            }
            #paginatorBtn:disabled {
                background-color: __HOVER_COL__;
                color: #ccc;
                border-color: rgba(0, 0, 0, 10);
            }
            
            #paginatorLabel {
                color: __TEXT_SEC__;
                font-size: 13px;
                font-weight: 500;
            }

            /* 搜索栏 */
            #searchFrame {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
            }

            #searchBtn {
                background-color: __HOVER_COL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            #searchBtn:hover {
                background-color: #e0e0e0;
                color: __TEXT_MAIN__;
            }

            #launchBtn {
                background-color: transparent;
                border: 2px solid __ACCENT_COL__;
                border-radius: 10px;
                font-size: 18px;
                font-weight: bold;
                color: __ACCENT_COL__;
            }
            #launchBtn:hover {
                background-color: __ACCENT_SOFT__;
                border: 2px solid __ACCENT_COL__;
            }
            #launchBtn:pressed {
                background-color: __ACCENT_COL__;
                border: 2px solid __ACCENT_COL__;
                color: __BG_MAIN__;
            }
            #launchBtn:disabled {
                background-color: transparent;
                border: 2px solid __TEXT_HINT__;
                color: __TEXT_HINT__;
            }

            #consolePanel {
                background-color: #1e1e1e;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
            }

            #resetBtn {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            #resetBtn:hover {
                background-color: __HOVER_COL__;
                color: #444;
            }

            /* 项目卡片 */
            #projectItem {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
            }
            #projectItem:hover {
                border: 1px solid rgba(0, 0, 0, 25);
                background-color: __HOVER_COL__;
            }

            #projectIcon {
                background-color: __HOVER_COL__;
                border-radius: 10px;
            }

            QScrollArea, QStackedWidget {
                background-color: transparent;
                border: none;
            }
            QScrollArea > QWidget > QWidget {
                background-color: transparent;
            }

            QPushButton#landingActionBtnL {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 20px;
                padding-right: 10px;
                text-align: left;
            }
            QPushButton#landingActionBtnL:hover {
                background-color: __BORDER_HOVER__;
            }
            QPushButton#landingActionBtnR {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 24px;
                font-size: 13px;
                font-weight: normal;
                min-height: 48px;
                padding-left: 10px;
                padding-right: 20px;
                text-align: right;
            }
            QPushButton#landingActionBtnR:hover {
                background-color: __BORDER_HOVER__;
            }

            QFrame#resourceCard {
                background-color: __BG_PANEL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            QLabel#resourceCardTitle {
                color: __TEXT_MAIN__;
                font-size: 13px;
                font-weight: bold;
                background: transparent;
                border: none;
            }
            QLabel#resourceCardValue {
                color: __TEXT_MAIN__;
                font-size: 15px;
                font-weight: bold;
                background: transparent;
                border: none;
            }
            QLineEdit#resourceCardInput {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                padding: 0 8px;
                font-size: 12px;
            }
            QLineEdit#resourceCardInput:focus {
                border: 1px solid #4a90d9;
            }
            QTextBrowser#resourceCardBrowser {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                padding: 6px;
                font-size: 12px;
                font-family: Consolas, monospace;
            }
            QLabel#listItemLabel {
                color: __TEXT_MAIN__;
                font-size: 13px;
                border: none;
                background: transparent;
            }
            QPushButton#folderNameBtn {
                color: __TEXT_MAIN__;
                font-size: 13px;
                font-weight: bold;
                border: none;
                background: transparent;
                text-align: left;
                padding: 0px;
            }
            QPushButton#folderNameBtn:hover {
                color: #4a90d9;
            }
            QPushButton#playerBtn {
                background-color: transparent;
                color: __TEXT_MAIN__;
                font-size: 12px;
                text-align: left;
                border: none;
                padding: 2px 4px;
            }
            QPushButton#playerBtn:hover {
                background-color: __HOVER_COL__;
                border-radius: 4px;
            }
            #detailIcon {
                background-color: __HOVER_COL__;
                border-radius: 12px;
            }
            QDialog#confirmDialog {
                background-color: __BG_PANEL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 16px;
            }
            QLabel#confirmTitle {
                color: __TEXT_MAIN__;
                font-size: 17px;
                font-weight: bold;
                border: none;
            }
            QLabel#confirmMsg {
                color: __TEXT_SEC__;
                font-size: 13px;
                border: none;
            }
            QPushButton#confirmNoBtn {
                background-color: __HOVER_COL__;
                color: __TEXT_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
                font-size: 13px;
            }
            QPushButton#confirmNoBtn:hover {
                background-color: __BORDER_HOVER__;
            }
            QPushButton#confirmYesBtn {
                background-color: transparent;
                color: __ACCENT_COL__;
                border: 1px solid __ACCENT_COL__;
                border-radius: 8px;
                font-size: 13px;
                font-weight: bold;
            }
            QPushButton#confirmYesBtn:hover {
                background-color: __ACCENT_SOFT__;
            }

            #projectName {
                color: __TEXT_MAIN__;
                font-size: 15px;
                font-weight: 500;
            }

            #projectTag {
                color: #fff;
                font-size: 11px;
                background-color: __TEXT_HINT__;
                border-radius: 4px;
                padding: 0 8px;
            }

            #projectDesc {
                color: __TEXT_SEC__;
                font-size: 12px;
            }

            #projectMeta {
                color: __TEXT_HINT__;
                font-size: 11px;
            }

            #projectDownloadBtn {
                background-color: __HOVER_COL__;
                border: none;
                border-radius: 6px;
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            #projectDownloadBtn:hover {
                background-color: #d0d0d0;
                color: __TEXT_MAIN__;
            }

            /* 加载/空状态 */
            #loadingLabel, #emptyLabel, #errorLabel {
                color: __TEXT_HINT__;
                font-size: 14px;
                padding: 40px;
            }

            /* 版本对话框 */
            #dialogTitle {
                color: __TEXT_MAIN__;
                font-size: 16px;
                font-weight: 500;
                padding: 5px 0;
            }

            #versionList {
                background-color: __BG_PANEL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
                font-size: 13px;
                color: #444;
            }
            #versionList::item {
                padding: 8px 12px;
                border-bottom: 1px solid rgba(0, 0, 0, 8);
            }
            #versionList::item:selected {
                background-color: #e0e0e0;
                color: __TEXT_MAIN__;
            }
            #versionList::item:hover {
                background-color: __HOVER_COL__;
            }

            #dialogDownloadBtn {
                background-color: __HOVER_COL__;
                border: none;
                border-radius: 6px;
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            #dialogDownloadBtn:hover {
                background-color: #d0d0d0;
                color: __TEXT_MAIN__;
            }
            
            /* 下载管理器按钮 */
            #downloadManagerBtn {
                background-color: __HOVER_COL__;
                border: 1px solid __BORDER_COL__;
                border-radius: 6px;
                padding: 0px;
            }
            #downloadManagerBtn:hover {
                background-color: __HOVER_COL__;
            }
            
            #downloadManagerLabel {
                color: __TEXT_SEC__;
                font-size: 11px;
                font-weight: 500;
            }
            
            #downloadManagerProgress {
                background-color: #e0e0e0;
                border: none;
                border-radius: 2px;
            }
            #downloadManagerProgress::chunk {
                background-color: __ACCENT_COL__;
                border-radius: 2px;
            }
            
            /* 下载详情条目 */
            #downloadDetailItem {
                background-color: __BG_MAIN__;
                border: 1px solid __BORDER_COL__;
                border-radius: 8px;
            }
            
            #dlItemName {
                color: __TEXT_MAIN__;
                font-size: 14px;
                font-weight: 500;
            }
            
            #dlItemStatus {
                color: __TEXT_HINT__;
                font-size: 11px;
            }
            
            #dlItemProgress {
                background-color: __HOVER_COL__;
                border: none;
                border-radius: 4px;
                text-align: center;
                color: __TEXT_SEC__;
                font-size: 11px;
            }
            #dlItemProgress::chunk {
                background-color: __ACCENT_COL__;
                border-radius: 4px;
            }

            /* ===== 全局统一：圆角 + 微软雅黑（覆盖对话框/弹窗/toast/原生控件） ===== */
            QWidget {
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QPushButton {
                border-radius: 6px;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QDialog {
                border-radius: 10px;
                background-color: __BG_MAIN__;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QLineEdit, QTextEdit, QPlainTextEdit, QSpinBox, QDoubleSpinBox {
                border-radius: 6px;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QComboBox {
                border-radius: 6px;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QListWidget, QTreeWidget, QTableWidget, QListView {
                border-radius: 8px;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QToolTip {
                border-radius: 6px;
                border: 1px solid __BORDER_COL__;
                background-color: __BG_MAIN__;
                color: __TEXT_MAIN__;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
                padding: 4px 8px;
            }
            QGroupBox {
                border-radius: 8px;
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
            }
            QLabel {
                font-family: 'Microsoft YaHei', '微软雅黑', 'Microsoft YaHei UI', sans-serif;
                color: __TEXT_MAIN__;
            }

            /* ===== 陶瓦联机页（样式统一走全局 QSS，主题/边框色切换即时生效） ===== */
            QLabel#terracottaTitle {
                font-size: 20px;
                font-weight: bold;
                color: __TEXT_MAIN__;
            }
            QLabel#terracottaSectionTitle {
                font-size: 14px;
                font-weight: bold;
                color: __TEXT_MAIN__;
            }
            QFrame#terracottaSection, QFrame#terracottaStatusFrame, QFrame#terracottaRoomCard {
                background-color: __BG_CARD__;
                border: 1px solid __BORDER_COL__;
                border-radius: 10px;
            }
            QLabel#terracottaConnLabel {
                font-size: 13px;
                font-weight: bold;
                color: __TEXT_MAIN__;
            }
            QLabel#terracottaStateLabel, QLabel#terracottaServerLabel {
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            QLabel#terracottaRoomLabel {
                font-size: 13px;
                color: __TEXT_SEC__;
            }
            QLabel#terracottaRoomCode {
                font-size: 22px;
                font-weight: bold;
                color: __ACCENT_COL__;
                font-family: Consolas;
                border: 1px dashed __ACCENT_COL__;
                border-radius: 6px;
                padding: 6px 10px;
                background-color: __BG_PANEL__;
            }
            QPushButton#terracottaCopyBtn {
                background-color: __BG_PANEL__;
                color: __TEXT_MAIN__;
                border: 1px solid __ACCENT_COL__;
                border-radius: 6px;
                font-size: 12px;
            }
            QPushButton#terracottaCopyBtn:hover {
                background-color: __ACCENT_SOFT__;
            }
            QPushButton#terracottaToggleBtn {
                background-color: transparent;
                color: __ACCENT_COL__;
                border: 1px solid __ACCENT_COL__;
                border-radius: 10px;
                font-size: 16px;
                font-weight: bold;
            }
            QPushButton#terracottaToggleBtn:hover {
                background-color: __ACCENT_SOFT__;
            }
            QPushButton#terracottaToggleBtn:checked {
                background-color: __ACCENT_COL__;
                border: 1px solid __ACCENT_COL__;
                color: #ffffff;
            }
            QPushButton#terracottaToggleBtn:checked:hover {
                background-color: __ACCENT_COL__;
            }
            QLabel#terracottaNotice {
                font-size: 14px;
                font-weight: bold;
                color: __TEXT_MAIN__;
            }

            /* 左侧导航按钮：保留原有自绘风格，不套用线框 */
            QPushButton#tabButton {
                background-color: transparent;
                border: none;
                border-radius: 10px;
            }

            /* 保存设置按钮：统一线框 */
            #saveSettingsBtn {
                background-color: transparent;
                border: 1px solid __ACCENT_COL__;
                border-radius: 8px;
                font-size: 14px;
                font-weight: bold;
                color: __ACCENT_COL__;
            }
            #saveSettingsBtn:hover {
                background-color: __ACCENT_SOFT__;
            }
            #saveSettingsBtn:pressed {
                background-color: __ACCENT_COL__;
                color: __BG_MAIN__;
            }

            /* 通用按钮：黑色线框风格（未单独指定样式的按钮统一套用，跟随主题与边框色） */
            QPushButton {
                background-color: transparent;
                border: 1px solid __ACCENT_COL__;
                border-radius: 6px;
                color: __ACCENT_COL__;
            }
            QPushButton:hover {
                background-color: __ACCENT_SOFT__;
            }
            QPushButton:pressed {
                background-color: __ACCENT_COL__;
                color: __BG_MAIN__;
            }
            QPushButton:disabled {
                border-color: __TEXT_HINT__;
                color: __TEXT_HINT__;
                background-color: transparent;
            }

            QDialog#playerActionDialog {
                background-color: __BG_MAIN__;
            }
        """
        style = style.replace("__BG_MAIN__", bg_main)
        style = style.replace("__BG_CARD__", bg_card)
        style = style.replace("__BG_PANEL__", bg_panel)
        style = style.replace("__HOVER_COL__", hover_col)
        style = style.replace("__TEXT_MAIN__", text_main)
        style = style.replace("__TEXT_SEC__", text_sec)
        style = style.replace("__TEXT_HINT__", text_hint)
        style = style.replace("__BORDER_COL__", border_col)
        style = style.replace("__BORDER_HOVER__", border_hover)
        style = style.replace("__ACCENT_COL__", accent_col)
        style = style.replace("__ACCENT_SOFT__", accent_soft)
        # 应用到整个应用程序（全局），确保独立对话框/弹窗/toast 也吃到圆角与字体
        app = QApplication.instance()
        if app is not None:
            app.setStyleSheet(style)
        else:
            self.setStyleSheet(style)
        # 刷新依赖主题/边框色的组件，保证切换即时生效
        self._refresh_theme_widgets()

    def _refresh_theme_widgets(self):
        """主题/边框色切换后刷新依赖主题的组件（陶瓦页等），保证即时生效。"""
        for page in getattr(self, 'pages', []) or []:
            if hasattr(page, 'refresh_theme'):
                try:
                    page.refresh_theme()
                except Exception:
                    pass
    
    def _apply_rounded_mask(self, radius):
        if isinstance(self, MainWindow):
            # 主窗口不使用 setMask：位图遮罩会让 Windows 无法生成 DWM 缩略图，
            # 从而导致最小化到任务栏时丢失动画。圆角外观由容器 #container 的
            # border-radius 提供，因此去掉遮罩既保留圆角又恢复最小化动画。
            self.setAttribute(Qt.WA_TranslucentBackground, True)
            return
        path = QPainterPath()
        path.addRoundedRect(QRectF(self.rect()), radius, radius)
        bitmap = QBitmap(self.size())
        bitmap.fill(Qt.color0)
        painter = QPainter(bitmap)
        painter.setRenderHint(QPainter.Antialiasing)
        painter.fillPath(path, Qt.color1)
        painter.end()
        self.setMask(bitmap)
    
    def resizeEvent(self, event):
        super().resizeEvent(event)
        if self.isMaximized():
            self._apply_rounded_mask(0)
        else:
            self._apply_rounded_mask(16)
    
    def changeEvent(self, event):
        super().changeEvent(event)
        if event.type() == event.WindowStateChange:
            if self.isMaximized():
                self._apply_rounded_mask(0)
            else:
                self._apply_rounded_mask(16)
    
    def showMaximized(self):
        screen = QApplication.primaryScreen().availableGeometry()
        self.setGeometry(screen)
        super().showMaximized()

    def _animate_close(self):
        if self.isMaximized():
            self.showNormal()
        
        close_anim = QPropertyAnimation(self, b"pos")
        close_anim.setDuration(500)
        close_anim.setStartValue(self.pos())
        close_anim.setEndValue(QPoint(-self.width(), self.y()))
        close_anim.setEasingCurve(QEasingCurve.InOutCubic)
        
        def on_animation_finished():
            close_anim.deleteLater()
            QApplication.instance().quit()
        
        close_anim.finished.connect(on_animation_finished)
        close_anim.start()

    def closeEvent(self, event):
        # 如果是用户已确认的强制关闭，直接关闭
        if getattr(self, '_force_close', False):
            for page in self.pages:
                if hasattr(page, '_search_worker') and page._search_worker and page._search_worker.isRunning():
                    page._search_worker.cancel()
                    page._search_worker.wait(500)
                if hasattr(page, '_version_worker') and page._version_worker and page._version_worker.isRunning():
                    page._version_worker.cancel()
                    page._version_worker.wait(500)
            event.ignore()
            self._animate_close()
            return

        # 检查服务器是否正在运行
        server_running = False
        for page in self.pages:
            if isinstance(page, LaunchPage):
                if hasattr(page, '_server_process') and page._server_process:
                    if page._server_process.state() != QProcess.NotRunning:
                        server_running = True
                break

        if server_running:
            dialog = ConfirmDialog(
                "服务器正在运行",
                "服务器正在运行中，关闭软件将强制停止服务器。\n确定要关闭吗？",
                parent=self,
                confirm_text="强制关闭",
                cancel_text="取消"
            )
            dialog.raise_()
            dialog.activateWindow()
            if dialog.exec_() != QDialog.Accepted:
                event.ignore()
                return
            # 用户确认关闭，先停止服务器
            for page in self.pages:
                if isinstance(page, LaunchPage):
                    if hasattr(page, '_server_process') and page._server_process:
                        if page._server_process.state() != QProcess.NotRunning:
                            try:
                                page._server_process.write(b"stop\n")
                            except:
                                pass
                            page._server_process.waitForFinished(3000)
                    break
            self._force_close = True

        for page in self.pages:
            if hasattr(page, '_search_worker') and page._search_worker and page._search_worker.isRunning():
                page._search_worker.cancel()
                page._search_worker.wait(500)
            if hasattr(page, '_version_worker') and page._version_worker and page._version_worker.isRunning():
                page._version_worker.cancel()
                page._version_worker.wait(500)

        event.ignore()
        self._animate_close()


if __name__ == "__main__":
    import faulthandler
    import traceback
    from PyQt5.QtWidgets import QSplashScreen
    from PyQt5.QtCore import QRect

    try:
        import PyQt5.QtCore
        pyqt5_dir = os.path.dirname(PyQt5.QtCore.__file__)
        plugins_dir = os.path.join(pyqt5_dir, 'Qt5', 'plugins')
        if os.path.exists(plugins_dir):
            os.environ['QT_QPA_PLATFORM_PLUGIN_PATH'] = plugins_dir
    except:
        pass

    crash_log = os.path.join(get_app_dir(), 'crash.log')
    faulthandler.enable(file=open(crash_log, 'w'))

    def log_exception(exc_type, exc_value, exc_tb):
        with open(crash_log, 'a', encoding='utf-8') as f:
            f.write('\n' + '='*50 + '\n')
            f.write(f"Exception: {exc_type.__name__}\n")
            f.write(f"Value: {exc_value}\n")
            f.write("Traceback:\n")
            traceback.print_tb(exc_tb, file=f)

    sys.excepthook = log_exception

    app = QApplication(sys.argv)

    # 使用 Fusion 风格，使 QSS 的圆角、统一外观在所有控件（含独立对话框）上生效
    try:
        from PyQt5.QtWidgets import QStyleFactory
        fusion_style = QStyleFactory.create('Fusion')
        if fusion_style is not None:
            app.setStyle(fusion_style)
    except:
        pass

    # 显示Logo启动画面（1秒：0.35秒淡入 + 0.3秒显示 + 0.35秒淡出）
    logo_path = get_resource_path('logo.png')
    if os.path.exists(logo_path):
        splash_pix = QPixmap(logo_path)
        if not splash_pix.isNull():
            if splash_pix.width() > 400 or splash_pix.height() > 400:
                splash_pix = splash_pix.scaled(400, 400, Qt.KeepAspectRatio, Qt.SmoothTransformation)
            splash = QSplashScreen(splash_pix, Qt.WindowStaysOnTopHint)
            splash.setWindowFlags(Qt.WindowStaysOnTopHint | Qt.SplashScreen | Qt.FramelessWindowHint)
            splash.setStyleSheet("background: transparent;")
            screen = app.desktop().screenGeometry()
            splash.move((screen.width() - splash.width()) // 2, (screen.height() - splash.height()) // 2)
            splash.setWindowOpacity(0.0)
            splash.show()
            splash.showMessage("KGMCQD 启动中...", Qt.AlignBottom | Qt.AlignHCenter, QColor(100, 100, 100))
            app.processEvents()
            fade_in = QPropertyAnimation(splash, b"windowOpacity")
            fade_in.setDuration(350)
            fade_in.setStartValue(0.0)
            fade_in.setEndValue(1.0)
            fade_in.setEasingCurve(QEasingCurve.InOutCubic)
            fade_in.start()
            splash._fade_in = fade_in
            deadline = time.time() + 0.7
            while time.time() < deadline:
                app.processEvents()
                time.sleep(0.01)
            fade_out = QPropertyAnimation(splash, b"windowOpacity")
            fade_out.setDuration(350)
            fade_out.setStartValue(1.0)
            fade_out.setEndValue(0.0)
            fade_out.setEasingCurve(QEasingCurve.InOutCubic)
            fade_out.finished.connect(splash.close)
            fade_out.start()
            splash._fade_out = fade_out
            deadline2 = time.time() + 0.4
            while time.time() < deadline2:
                app.processEvents()
                time.sleep(0.01)

    # 确保配置文件存在（exe 单独复制导致缺失时自动创建，避免“无法读取配置文件”）
    _config_file = os.path.join(get_app_dir(), 'kgmcqd.txt')
    if not os.path.exists(_config_file):
        try:
            with open(_config_file, 'w', encoding='utf-8') as f:
                json.dump({
                    'memory_mode': 'auto',
                    'memory_value': 4096,
                    'selected_core': '',
                    'selected_jdk': '',
                    'auto_start_server': False,
                    'switch_resource_on_start': True,
                    'auto_close_on_server_stop': False,
                    'custom_cores': [],
                    'jdk_folders': [],
                    'server_port': '25565',
                    'online_mode': True,
                    'backup_count': 3,
                }, f, ensure_ascii=False, indent=2)
        except Exception:
            pass

    window = MainWindow()
    _main_window_ref = window
    screen = app.desktop().screenGeometry()
    window_width = 1080
    window_height = 607
    target_x = (screen.width() - window_width) // 2
    target_y = (screen.height() - window_height) // 2
    window.setGeometry(target_x - window_width, target_y, window_width, window_height)
    window.setWindowOpacity(0.0)
    window.show()
    app.processEvents()
    slide_anim = QPropertyAnimation(window, b"geometry")
    slide_anim.setDuration(500)
    slide_anim.setStartValue(QRect(target_x - window_width, target_y, window_width, window_height))
    slide_anim.setEndValue(QRect(target_x, target_y, window_width, window_height))
    slide_anim.setEasingCurve(QEasingCurve.OutCubic)
    opacity_anim = QPropertyAnimation(window, b"windowOpacity")
    opacity_anim.setDuration(500)
    opacity_anim.setStartValue(0.0)
    opacity_anim.setEndValue(1.0)
    opacity_anim.setEasingCurve(QEasingCurve.InOutCubic)
    slide_anim.start()
    opacity_anim.start()

    # 资源目录检查：exe 被单独复制运行时给出明确提示
    sys.exit(app.exec_())
