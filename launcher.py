"""Amiya Agent 轻量桌面启动器（Amiya.exe 源码，纯 Win32 分层窗口 + Pillow，零 tkinter 依赖）。

设计目标：
1. 彻底隐藏全部黑框：本身以 --noconsole 打包；GPT-SoVITS 与 Amiya Agent 均以
   CREATE_NO_WINDOW + pythonw.exe 静默拉起，日志自动写入 logs/。
2. 零 tkinter 依赖：直接使用 Windows 原生 UpdateLayeredWindow + Pillow 预乘 Alpha
   渲染真抗锯齿圆角阴影玻璃卡片，兼容任何不含 Tcl/Tk 的精简 Python 环境。
3. 优雅降级与极速启动路径：
   - 秒检 127.0.0.1:9880：已运行则零等待直接复用；
   - GPT-SoVITS 未运行则静默拉起并最多等待 60s（可随时点「跳过语音，立即进入」）；
   - GPT-SoVITS 缺失/报错/超时：不阻塞、不报错退出，直接以纯文字模式启动主程序；
   - 主程序秒退时在启动页展示错误摘要与「查看启动日志」按钮，绝不静默消失。
4. 全程写入诊断日志 logs/launcher.log，杜绝静默黑屏或无声失败。
"""
from __future__ import annotations

import ctypes
import http.client
import math
import os
import subprocess
import sys
import threading
import time
import traceback
from dataclasses import dataclass
from datetime import datetime
from pathlib import Path
from typing import Optional

# Windows 隐藏控制台标志（非 Windows 环境退化为 0）
CREATE_NO_WINDOW = getattr(subprocess, "CREATE_NO_WINDOW", 0)
CREATE_NEW_PROCESS_GROUP = getattr(subprocess, "CREATE_NEW_PROCESS_GROUP", 0)
DETACHED_FLAGS = CREATE_NO_WINDOW | CREATE_NEW_PROCESS_GROUP

_LOG_PATH: Optional[Path] = None
_LOG_LOCK = threading.Lock()


def _init_logger(agent_dir: Path) -> Path:
    global _LOG_PATH
    logs_dir = agent_dir / "logs"
    try:
        logs_dir.mkdir(parents=True, exist_ok=True)
    except OSError:
        pass
    _LOG_PATH = logs_dir / "launcher.log"
    _log("INFO", "=== Amiya Launcher starting ===")
    return _LOG_PATH


def _log(level: str, msg: str) -> None:
    if _LOG_PATH is None:
        return
    ts = datetime.now().strftime("%Y-%m-%d %H:%M:%S")
    line = f"[{ts}] {level:<5} {msg}\n"
    try:
        with _LOG_LOCK:
            with open(_LOG_PATH, "a", encoding="utf-8", errors="ignore") as f:
                f.write(line)
    except OSError:
        pass


@dataclass(frozen=True)
class LauncherConfig:
    agent_dir: Path
    agent_pythonw: Path
    agent_python: Path
    agent_entry: Path
    gpt_dir: Path
    gpt_python: Path
    gpt_entry: Path
    gpt_cfg: str
    tts_host: str
    tts_port: int
    tts_wait_sec: int
    avatar_path: Optional[Path]


def _parse_dotenv(env_path: Path) -> dict[str, str]:
    values: dict[str, str] = {}
    if not env_path.is_file():
        return values
    try:
        for raw in env_path.read_text(encoding="utf-8", errors="ignore").splitlines():
            line = raw.strip()
            if not line or line.startswith("#") or "=" not in line:
                continue
            key, val = line.split("=", 1)
            key = key.strip()
            val = val.strip().strip('"').strip("'")
            if key:
                values[key] = val
    except OSError:
        pass
    return values


def resolve_agent_dir(base_hint: Optional[Path] = None) -> Path:
    """自动定位 C:\\amiya-agent（无论 Amiya.exe 放在项目根目录、dist 还是桌面都能找到）。"""
    candidates: list[Path] = []
    if base_hint is not None:
        candidates.extend([base_hint, base_hint.parent])
    env_dir = os.environ.get("AMIYA_AGENT_DIR", "").strip()
    if env_dir:
        candidates.append(Path(env_dir))
    if getattr(sys, "frozen", False):
        exe_dir = Path(sys.executable).resolve().parent
        candidates.extend([exe_dir, exe_dir.parent])
    else:
        here = Path(__file__).resolve().parent
        candidates.extend([here, here.parent])
    candidates.append(Path(r"C:\amiya-agent"))

    for cand in candidates:
        if (cand / "main.py").is_file() and (cand / "ui" / "app.py").is_file():
            return cand
    return Path(r"C:\amiya-agent")


def resolve_config(base_hint: Optional[Path] = None) -> LauncherConfig:
    agent_dir = resolve_agent_dir(base_hint)
    dotenv = _parse_dotenv(agent_dir / ".env")

    def _get(key: str, default: str) -> str:
        return (os.environ.get(key) or dotenv.get(key) or default).strip()

    gpt_dir = Path(_get("GPT_SOVITS_DIR", str(Path.home() / "GPT-SoVITS-v2pro"))).expanduser()
    tts_host = _get("TTS_HOST", "127.0.0.1")
    try:
        tts_port = int(_get("TTS_PORT", "9880"))
    except ValueError:
        tts_port = 9880
    try:
        tts_wait_sec = max(0, int(_get("AMIYA_TTS_WAIT_SEC", "60")))
    except ValueError:
        tts_wait_sec = 60

    avatar_candidates: list[Path] = []
    meipass = getattr(sys, "_MEIPASS", None)
    if meipass:
        avatar_candidates.append(Path(meipass) / "assets" / "default.png")
    avatar_candidates.extend(
        [
            agent_dir / "resources" / "avatar" / "default.png",
            agent_dir / "resources" / "skins" / "starry" / "avatar.png",
        ]
    )
    avatar_path = next((p for p in avatar_candidates if p.is_file()), None)

    return LauncherConfig(
        agent_dir=agent_dir,
        agent_pythonw=agent_dir / ".venv" / "Scripts" / "pythonw.exe",
        agent_python=agent_dir / ".venv" / "Scripts" / "python.exe",
        agent_entry=agent_dir / "main.py",
        gpt_dir=gpt_dir,
        gpt_python=gpt_dir / "runtime" / "python.exe",
        gpt_entry=gpt_dir / "api_v2.py",
        gpt_cfg=r"GPT_SoVITS\configs\tts_infer.yaml",
        tts_host=tts_host,
        tts_port=tts_port,
        tts_wait_sec=tts_wait_sec,
        avatar_path=avatar_path,
    )


def probe_tts(host: str, port: int, timeout: float = 0.5) -> bool:
    """零依赖快速探活：GET http://host:port/ 拿到任意 HTTP 响应即视为就绪。"""
    try:
        conn = http.client.HTTPConnection(host, port, timeout=timeout)
        try:
            conn.request("GET", "/")
            resp = conn.getresponse()
            resp.read()
            return True
        finally:
            conn.close()
    except (OSError, http.client.HTTPException):
        return False


def has_gpt_sovits(cfg: LauncherConfig) -> bool:
    ok = (
        cfg.gpt_dir.is_dir()
        and cfg.gpt_python.is_file()
        and cfg.gpt_entry.is_file()
        and (cfg.gpt_dir / cfg.gpt_cfg).is_file()
    )
    if not ok:
        _log(
            "WARN",
            f"GPT-SoVITS check failed: dir={cfg.gpt_dir.is_dir()} "
            f"py={cfg.gpt_python.is_file()} entry={cfg.gpt_entry.is_file()} "
            f"cfg={(cfg.gpt_dir / cfg.gpt_cfg).is_file()} ({cfg.gpt_dir})",
        )
    return ok


def start_tts_silent(cfg: LauncherConfig) -> Optional[subprocess.Popen]:
    """静默拉起 GPT-SoVITS（无黑框，独立进程组，日志写至 logs/tts_api.log）。"""
    logs_dir = cfg.gpt_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "tts_api.log"
    cmd = [
        str(cfg.gpt_python),
        "api_v2.py",
        "-a",
        cfg.tts_host,
        "-p",
        str(cfg.tts_port),
        "-c",
        cfg.gpt_cfg,
    ]
    _log("INFO", f"Starting TTS: {' '.join(cmd)} (cwd={cfg.gpt_dir})")
    log_file = open(log_path, "ab")
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cfg.gpt_dir),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=DETACHED_FLAGS,
        )
        _log("INFO", f"TTS spawned pid={proc.pid}")
        return proc
    except OSError as exc:
        _log("ERROR", f"TTS spawn failed: {exc}")
        return None
    finally:
        log_file.close()


def start_agent_silent(cfg: LauncherConfig) -> tuple[Optional[subprocess.Popen], Path]:
    """静默拉起 Amiya Agent（优先 pythonw.exe，无黑框，日志写至 logs/amiya_gui.log）。"""
    logs_dir = cfg.agent_dir / "logs"
    logs_dir.mkdir(parents=True, exist_ok=True)
    log_path = logs_dir / "amiya_gui.log"
    py_exe = cfg.agent_pythonw if cfg.agent_pythonw.is_file() else cfg.agent_python
    if not py_exe.is_file():
        _log("ERROR", f"Agent python not found: {py_exe}")
        return None, log_path
    cmd = [str(py_exe), str(cfg.agent_entry)]
    _log("INFO", f"Starting Agent: {' '.join(cmd)} (cwd={cfg.agent_dir})")
    log_file = open(log_path, "ab")
    try:
        proc = subprocess.Popen(
            cmd,
            cwd=str(cfg.agent_dir),
            stdin=subprocess.DEVNULL,
            stdout=log_file,
            stderr=subprocess.STDOUT,
            creationflags=DETACHED_FLAGS,
        )
        _log("INFO", f"Agent spawned pid={proc.pid}")
        return proc, log_path
    except OSError as exc:
        _log("ERROR", f"Agent spawn failed: {exc}")
        return None, log_path
    finally:
        log_file.close()


def find_amiya_window() -> bool:
    """在 Windows 上检测助手桌面主窗口是否已经可见，用于无缝衔接淡出启动页。"""
    if sys.platform != "win32":
        return False
    try:
        user32 = ctypes.windll.user32
        found = False

        @ctypes.WINFUNCTYPE(ctypes.c_bool, ctypes.c_void_p, ctypes.c_void_p)
        def _enum_cb(hwnd, _lparam):
            nonlocal found
            if not user32.IsWindowVisible(hwnd):
                return True
            length = user32.GetWindowTextLengthW(hwnd)
            if length <= 0:
                return True
            buf = ctypes.create_unicode_buffer(length + 1)
            user32.GetWindowTextW(hwnd, buf, length + 1)
            title = buf.value
            if "助手" in title and "你的伙伴" in title:
                found = True
                return False
            return True

        user32.EnumWindows(_enum_cb, 0)
        return found
    except Exception:
        return False


def _is_night_now() -> bool:
    hour = datetime.now().hour
    return hour >= 19 or hour < 6


def _hex_to_rgba(color: str, alpha: int = 255) -> tuple[int, int, int, int]:
    c = color.lstrip("#")
    return (int(c[0:2], 16), int(c[2:4], 16), int(c[4:6], 16), alpha)


def _blend_rgba(
    c1: tuple[int, int, int, int],
    c2: tuple[int, int, int, int],
    ratio: float,
) -> tuple[int, int, int, int]:
    r = max(0.0, min(1.0, ratio))
    return (
        int(c1[0] + (c2[0] - c1[0]) * r),
        int(c1[1] + (c2[1] - c1[1]) * r),
        int(c1[2] + (c2[2] - c1[2]) * r),
        int(c1[3] + (c2[3] - c1[3]) * r),
    )


def _load_font(size: int, *, bold: bool = False):
    from PIL import ImageFont

    windir = Path(os.environ.get("WINDIR", r"C:\Windows"))
    fonts_dir = windir / "Fonts"
    candidates = (
        [fonts_dir / "msyhbd.ttc", fonts_dir / "msyh.ttc", fonts_dir / "simhei.ttf"]
        if bold
        else [fonts_dir / "msyh.ttc", fonts_dir / "msyhbd.ttc", fonts_dir / "simhei.ttf"]
    )
    for fp in candidates:
        if fp.is_file():
            try:
                return ImageFont.truetype(str(fp), size=size)
            except Exception:
                continue
    return ImageFont.load_default()


def _headless_boot(cfg: LauncherConfig) -> None:
    """极端兜底：若图形界面初始化失败，仍按优雅降级路径静默启动服务与主程序。"""
    _log("WARN", "Falling back to headless boot sequence")
    if not probe_tts(cfg.tts_host, cfg.tts_port, timeout=0.45) and has_gpt_sovits(cfg):
        tts_proc = start_tts_silent(cfg)
        if tts_proc is not None:
            start_ts = time.time()
            while time.time() - start_ts < cfg.tts_wait_sec:
                if tts_proc.poll() is not None:
                    _log("WARN", f"TTS exited early with code {tts_proc.returncode}")
                    break
                if probe_tts(cfg.tts_host, cfg.tts_port, timeout=0.45):
                    _log("INFO", "TTS ready in headless mode")
                    break
                time.sleep(0.6)
    start_agent_silent(cfg)


class AmiyaSplashApp:
    """纯 Win32 分层窗口 + Pillow 渲染的无边框圆角启动界面（零 tkinter 依赖）。"""

    CARD_W = 440
    CARD_H = 278
    PAD = 20  # 四周柔和阴影留白
    WIN_W = CARD_W + PAD * 2
    WIN_H = CARD_H + PAD * 2
    RADIUS = 24

    def __init__(
        self,
        cfg: LauncherConfig,
        *,
        preview: bool = False,
        force_night: Optional[bool] = None,
    ) -> None:
        self.cfg = cfg
        self._preview = preview
        self.night = _is_night_now() if force_night is None else bool(force_night)

        # 日/夜自动对齐 v3 色板
        if self.night:
            self.bg_rgba = _hex_to_rgba("#1A1920", 246)
            self.border_rgba = _hex_to_rgba("#353240", 255)
            self.accent_rgba = _hex_to_rgba("#E6AE74", 255)
            self.accent_soft_rgba = _hex_to_rgba("#3A312A", 255)
            self.track_rgba = _hex_to_rgba("#2B2934", 255)
            self.text_primary_rgba = _hex_to_rgba("#F5F2EE", 255)
            self.text_muted_rgba = _hex_to_rgba("#9B9590", 255)
            self.btn_bg_rgba = _hex_to_rgba("#3A312A", 255)
            self.btn_hover_rgba = _hex_to_rgba("#4B3F35", 255)
            self.shadow_rgba = (0, 0, 0, 128)
        else:
            self.bg_rgba = _hex_to_rgba("#FAF9F6", 248)
            self.border_rgba = _hex_to_rgba("#E6E3DC", 255)
            self.accent_rgba = _hex_to_rgba("#7C6BC4", 255)
            self.accent_soft_rgba = _hex_to_rgba("#EAE6F7", 255)
            self.track_rgba = _hex_to_rgba("#ECE9E2", 255)
            self.text_primary_rgba = _hex_to_rgba("#1E1E24", 255)
            self.text_muted_rgba = _hex_to_rgba("#7C7E8A", 255)
            self.btn_bg_rgba = _hex_to_rgba("#EAE6F7", 255)
            self.btn_hover_rgba = _hex_to_rgba("#DDD6F3", 255)
            self.shadow_rgba = (24, 22, 34, 68)

        self.err_rgba = _hex_to_rgba("#D65757", 255)
        self.ok_rgba = _hex_to_rgba("#3B9B6D", 255)

        # 字体
        self._font_title = _load_font(17, bold=True)
        self._font_status = _load_font(13, bold=False)
        self._font_detail = _load_font(11, bold=False)
        self._font_btn = _load_font(12, bold=True)
        self._font_close = _load_font(17, bold=False)
        self._font_fallback_avatar = _load_font(28, bold=True)

        # 线程安全共享状态
        self._lock = threading.Lock()
        self._phase: float = 0.0
        self._progress: float = 0.02
        self._target_progress: float = 0.08
        self._status_text: str = "正在检查运行环境…"
        self._detail_text: str = "助手桌面伙伴 · 静默启动中"
        self._show_skip: bool = False
        self._error_log_path: Optional[Path] = None
        self._ready_state: bool = False
        self._skip_tts = threading.Event()
        self._closing: bool = False
        self._alpha: float = 0.08
        self._hover_close: bool = False
        self._hover_action: bool = False

        # 交互热区（窗口坐标）
        self._close_rect = (
            self.PAD + self.CARD_W - 38,
            self.PAD + 10,
            self.PAD + self.CARD_W - 10,
            self.PAD + 38,
        )
        self._action_rect = (
            self.PAD + (self.CARD_W - 156) // 2,
            self.PAD + 232,
            self.PAD + (self.CARD_W + 156) // 2,
            self.PAD + 262,
        )

        # 预渲染静态底图
        self._base_img = self._build_base_surface()

        # Win32 句柄占位
        self._hwnd = 0
        self._hdc_mem = 0
        self._hbitmap = 0
        self._old_bitmap = 0
        self._dib_bits = ctypes.c_void_p()
        self._wndproc_ref = None

    def _build_base_surface(self):
        from PIL import Image, ImageDraw, ImageFilter

        shadow = Image.new("RGBA", (self.WIN_W, self.WIN_H), (0, 0, 0, 0))
        sdraw = ImageDraw.Draw(shadow)
        sdraw.rounded_rectangle(
            (self.PAD, self.PAD + 4, self.PAD + self.CARD_W, self.PAD + self.CARD_H + 4),
            radius=self.RADIUS,
            fill=self.shadow_rgba,
        )
        shadow = shadow.filter(ImageFilter.GaussianBlur(radius=11))

        scale = 2
        card_hi = Image.new("RGBA", (self.WIN_W * scale, self.WIN_H * scale), (0, 0, 0, 0))
        cdraw = ImageDraw.Draw(card_hi)
        cdraw.rounded_rectangle(
            (
                self.PAD * scale,
                self.PAD * scale,
                (self.PAD + self.CARD_W) * scale,
                (self.PAD + self.CARD_H) * scale,
            ),
            radius=self.RADIUS * scale,
            fill=self.bg_rgba,
            outline=self.border_rgba,
            width=3,
        )
        card = card_hi.resize((self.WIN_W, self.WIN_H), Image.LANCZOS)
        base = Image.alpha_composite(shadow, card)

        cx = self.PAD + self.CARD_W // 2
        cy = self.PAD + 76
        avatar_size = 70
        avatar_img = self._load_round_avatar(avatar_size)
        if avatar_img is not None:
            base.alpha_composite(avatar_img, (cx - avatar_size // 2, cy - avatar_size // 2))
        else:
            d = ImageDraw.Draw(base)
            r = avatar_size // 2
            d.ellipse((cx - r, cy - r, cx + r, cy + r), fill=self.accent_rgba)
            d.text((cx, cy), "阿", fill=(255, 255, 255, 255), font=self._font_fallback_avatar, anchor="mm")

        draw = ImageDraw.Draw(base)
        draw.text(
            (cx, self.PAD + 142),
            "助手 · Amiya Agent",
            fill=self.text_primary_rgba,
            font=self._font_title,
            anchor="mm",
        )

        bar_x1 = self.PAD + 48
        bar_x2 = self.PAD + self.CARD_W - 48
        bar_y1 = self.PAD + 194
        bar_y2 = self.PAD + 201
        draw.rounded_rectangle((bar_x1, bar_y1, bar_x2, bar_y2), radius=4, fill=self.track_rgba)
        return base

    def _load_round_avatar(self, size: int):
        if self.cfg.avatar_path is None:
            return None
        try:
            from PIL import Image, ImageDraw

            hi = size * 2
            img = Image.open(self.cfg.avatar_path).convert("RGBA")
            w, h = img.size
            side = min(w, h)
            left = (w - side) // 2
            top = (h - side) // 2
            img = img.crop((left, top, left + side, top + side)).resize((hi, hi), Image.LANCZOS)
            mask = Image.new("L", (hi, hi), 0)
            ImageDraw.Draw(mask).ellipse((2, 2, hi - 3, hi - 3), fill=255)
            out = Image.new("RGBA", (hi, hi), (0, 0, 0, 0))
            out.paste(img, (0, 0), mask)
            return out.resize((size, size), Image.LANCZOS)
        except Exception as exc:
            _log("WARN", f"Load avatar failed: {exc}")
            return None

    def _render_frame(self):
        from PIL import ImageDraw

        with self._lock:
            phase = self._phase
            progress = self._progress
            status = self._status_text
            detail = self._detail_text
            show_skip = self._show_skip
            err_path = self._error_log_path
            ready_state = self._ready_state
            hover_close = self._hover_close
            hover_action = self._hover_action

        frame = self._base_img.copy()
        draw = ImageDraw.Draw(frame, "RGBA")

        cx = self.PAD + self.CARD_W // 2
        cy = self.PAD + 76

        # 1. 关闭按钮
        x1, y1, x2, y2 = self._close_rect
        if hover_close:
            draw.ellipse((x1, y1, x2, y2), fill=self.track_rgba)
        draw.text(
            ((x1 + x2) // 2, (y1 + y2) // 2 - 1),
            "×",
            fill=self.text_primary_rgba if hover_close else self.text_muted_rgba,
            font=self._font_close,
            anchor="mm",
        )

        # 2. 双层呼吸光环 + 轨道旋转弧
        ring_color = self.err_rgba if err_path else (self.ok_rgba if ready_state else self.accent_rgba)
        pulse = 44.0 + math.sin(phase) * 3.8
        ring_alpha = int(75 + 65 * (0.5 + 0.5 * math.sin(phase)))
        outer_col = (ring_color[0], ring_color[1], ring_color[2], ring_alpha)
        draw.ellipse((cx - pulse, cy - pulse, cx + pulse, cy + pulse), outline=outer_col, width=2)

        inner_r = 40.0
        angle = (phase * 72.0) % 360.0
        extent = 360.0 if ready_state else 112.0
        draw.arc((cx - inner_r, cy - inner_r, cx + inner_r, cy + inner_r), start=angle, end=angle + extent, fill=ring_color, width=3)

        dot_x, dot_y = cx + 25, cy + 25
        draw.ellipse((dot_x - 7, dot_y - 7, dot_x + 7, dot_y + 7), fill=self.bg_rgba)
        draw.ellipse((dot_x - 5, dot_y - 5, dot_x + 5, dot_y + 5), fill=ring_color)

        # 3. 状态副标题
        draw.text(
            (cx, self.PAD + 170),
            status,
            fill=self.err_rgba if err_path else self.text_muted_rgba,
            font=self._font_status,
            anchor="mm",
        )

        # 4. 圆角进度条填充 + 流光高光
        bar_x1 = self.PAD + 48
        bar_x2 = self.PAD + self.CARD_W - 48
        bar_y1 = self.PAD + 194
        bar_y2 = self.PAD + 201
        total_w = bar_x2 - bar_x1
        fill_w = max(10, int(total_w * min(1.0, max(0.0, progress))))
        draw.rounded_rectangle((bar_x1, bar_y1, bar_x1 + fill_w, bar_y2), radius=4, fill=ring_color)
        if not err_path and not ready_state and fill_w > 36:
            shimmer_pos = (phase * 34.0) % (fill_w + 48) - 24
            sx1 = max(bar_x1 + 2, int(bar_x1 + shimmer_pos))
            sx2 = min(bar_x1 + fill_w - 2, sx1 + 28)
            if sx2 > sx1 + 4:
                shimmer_col = _blend_rgba(ring_color, (255, 255, 255, 230), 0.55)
                draw.rounded_rectangle((sx1, bar_y1 + 1, sx2, bar_y2 - 1), radius=3, fill=shimmer_col)

        # 5. 底部细节提示或交互胶囊按钮
        if err_path is not None or show_skip:
            bx1, by1, bx2, by2 = self._action_rect
            if err_path is not None:
                bg = (214, 87, 87, 56 if hover_action else 34)
                fg = self.err_rgba
                label = "查看启动日志"
            else:
                bg = self.btn_hover_rgba if hover_action else self.btn_bg_rgba
                fg = self.accent_rgba
                label = "跳过语音，立即进入"
            draw.rounded_rectangle((bx1, by1, bx2, by2), radius=15, fill=bg)
            draw.text(((bx1 + bx2) // 2, (by1 + by2) // 2), label, fill=fg, font=self._font_btn, anchor="mm")
            draw.text((cx, self.PAD + 217), detail, fill=self.text_muted_rgba, font=self._font_detail, anchor="mm")
        else:
            draw.text((cx, self.PAD + 226), detail, fill=self.text_muted_rgba, font=self._font_detail, anchor="mm")

        return frame

    def _set_ui(
        self,
        *,
        progress: Optional[float] = None,
        status: Optional[str] = None,
        detail: Optional[str] = None,
        show_skip: Optional[bool] = None,
        error_log: Optional[Path] = None,
        ready_state: Optional[bool] = None,
    ) -> None:
        with self._lock:
            if self._closing:
                return
            if progress is not None:
                self._target_progress = max(self._target_progress, progress)
            if status is not None:
                self._status_text = status
            if detail is not None:
                self._detail_text = detail
            if error_log is not None:
                self._error_log_path = error_log
                self._show_skip = False
            elif show_skip is not None:
                self._show_skip = show_skip
            if ready_state is not None:
                self._ready_state = ready_state

    def _request_close(self) -> None:
        with self._lock:
            self._closing = True

    def _on_action_click(self) -> None:
        with self._lock:
            err_path = self._error_log_path
            show_skip = self._show_skip
        if err_path is not None:
            try:
                os.startfile(str(err_path))  # type: ignore[attr-defined]
            except Exception:
                pass
            return
        if show_skip:
            _log("INFO", "User clicked skip TTS button")
            self._skip_tts.set()
            self._set_ui(
                status="已跳过等待，正在直接进入…",
                detail="语音引擎将在后台静默继续预热",
                show_skip=False,
            )

    def _boot_sequence(self) -> None:
        cfg = self.cfg

        self._set_ui(progress=0.18, status="检查运行环境…", detail=str(cfg.agent_dir))
        if not cfg.agent_entry.is_file() or (not cfg.agent_pythonw.is_file() and not cfg.agent_python.is_file()):
            _log("ERROR", f"Missing agent entry or python in {cfg.agent_dir}")
            self._set_ui(
                progress=1.0,
                status="未找到助手运行环境",
                detail=f"请确认 {cfg.agent_dir} 与 .venv 完整",
                error_log=cfg.agent_dir,
            )
            return

        # 2. 语音引擎快速复用 / 静默拉起 + 优雅降级
        self._set_ui(progress=0.30, status="检测语音引擎 (GPT-SoVITS)…", detail=f"127.0.0.1:{cfg.tts_port}")
        if probe_tts(cfg.tts_host, cfg.tts_port, timeout=0.45):
            _log("INFO", f"TTS already alive on :{cfg.tts_port}, reusing")
            self._set_ui(progress=0.68, status="语音引擎已在线，秒速复用", detail="跳过重复加载")
        elif not has_gpt_sovits(cfg):
            self._set_ui(
                progress=0.68,
                status="未检测到本地语音引擎，已降级为文字模式",
                detail="不影响助手主界面正常使用",
            )
            time.sleep(0.35)
        else:
            self._set_ui(
                progress=0.40,
                status="正在静默唤醒语音引擎…",
                detail="首次加载模型约需 15~45s，可随时跳过",
                show_skip=True,
            )
            tts_proc = start_tts_silent(cfg)
            if tts_proc is None:
                self._set_ui(
                    progress=0.68,
                    status="语音引擎启动异常，已降级为文字模式",
                    detail="将继续打开助手主界面",
                    show_skip=False,
                )
            else:
                start_ts = time.time()
                ready = False
                while time.time() - start_ts < cfg.tts_wait_sec:
                    if self._skip_tts.is_set() or self._closing:
                        break
                    if tts_proc.poll() is not None:
                        _log("WARN", f"TTS exited early with code {tts_proc.returncode}")
                        self._set_ui(
                            progress=0.68,
                            status="语音引擎未就绪，已降级为文字模式",
                            detail="日志见 GPT-SoVITS/logs/tts_api.log",
                            show_skip=False,
                        )
                        break
                    if probe_tts(cfg.tts_host, cfg.tts_port, timeout=0.45):
                        ready = True
                        break
                    elapsed = int(time.time() - start_ts)
                    frac = 0.40 + 0.30 * min(1.0, elapsed / max(1, cfg.tts_wait_sec))
                    self._set_ui(
                        progress=frac,
                        status=f"正在唤醒语音引擎… ({elapsed}s)",
                        detail="完成后自动进入，或点下方跳过等待",
                    )
                    time.sleep(0.5)

                self._set_ui(show_skip=False)
                if ready:
                    _log("INFO", f"TTS ready on :{cfg.tts_port}")
                    self._set_ui(progress=0.74, status="语音引擎已就绪", detail=f"端口 :{cfg.tts_port} 已连接")
                elif not self._skip_tts.is_set() and tts_proc.poll() is None:
                    _log("WARN", "TTS wait timed out, continuing while TTS warms up")
                    self._set_ui(
                        progress=0.74,
                        status="语音引擎后台预热中，先进入主界面…",
                        detail="就绪后将自动恢复语音",
                    )

        if self._closing:
            return

        # 3. 静默启动 Amiya Agent 桌面端
        self._set_ui(progress=0.84, status="正在启动助手桌面端…", detail="加载 v3 磨砂玻璃界面")
        agent_proc, log_path = start_agent_silent(cfg)
        if agent_proc is None:
            self._set_ui(
                progress=1.0,
                status="启动助手失败",
                detail="未找到可用 Python 解释器",
                error_log=log_path,
            )
            return

        wait_start = time.time()
        while time.time() - wait_start < 6.0:
            if self._closing:
                return
            if agent_proc.poll() is not None and agent_proc.returncode != 0:
                _log("ERROR", f"Agent exited early with code {agent_proc.returncode}")
                self._set_ui(
                    progress=1.0,
                    status="助手启动时遇到异常",
                    detail=f"退出码 {agent_proc.returncode}，点击下方查看日志",
                    error_log=log_path,
                )
                return
            if find_amiya_window():
                _log("INFO", "Amiya main window detected")
                break
            time.sleep(0.2)

        self._set_ui(progress=1.0, status="助手已就绪", detail="欢迎回来，用户", ready_state=True)
        time.sleep(0.45)
        self._request_close()

    def _preview_sequence(self) -> None:
        steps = [
            (0.18, "检查运行环境…", "预览模式 · 不会启动真实进程", False, 0.9),
            (0.45, "正在静默唤醒语音引擎… (1s)", "完成后自动进入，或点下方跳过等待", True, 1.3),
            (0.66, "正在静默唤醒语音引擎… (2s)", "完成后自动进入，或点下方跳过等待", True, 1.3),
            (0.84, "正在启动助手桌面端…", "加载 v3 磨砂玻璃界面", False, 1.2),
            (1.00, "助手已就绪", "欢迎回来，用户", False, 0.9),
        ]
        for idx, (prog, status, detail, show_skip, dur) in enumerate(steps):
            if self._closing:
                return
            if self._skip_tts.is_set() and show_skip:
                continue
            self._set_ui(
                progress=prog,
                status=status,
                detail=detail,
                show_skip=show_skip,
                ready_state=(idx == len(steps) - 1),
            )
            time.sleep(dur)
        self._request_close()

    def run(self) -> None:
        if sys.platform != "win32":
            _headless_boot(self.cfg)
            return
        try:
            self._run_win32()
        except Exception:
            _log("ERROR", "Win32 splash crashed:\n" + traceback.format_exc())
            if not self._preview:
                _headless_boot(self.cfg)

    def _run_win32(self) -> None:
        from ctypes import wintypes

        try:
            ctypes.windll.user32.SetProcessDPIAware()
        except Exception:
            pass

        user32 = ctypes.windll.user32
        gdi32 = ctypes.windll.gdi32
        kernel32 = ctypes.windll.kernel32

        LRESULT = ctypes.c_ssize_t
        WNDPROC = ctypes.WINFUNCTYPE(LRESULT, wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM)

        class WNDCLASSEXW(ctypes.Structure):
            _fields_ = [
                ("cbSize", wintypes.UINT),
                ("style", wintypes.UINT),
                ("lpfnWndProc", WNDPROC),
                ("cbClsExtra", ctypes.c_int),
                ("cbWndExtra", ctypes.c_int),
                ("hInstance", wintypes.HINSTANCE),
                ("hIcon", wintypes.HICON),
                ("hCursor", wintypes.HANDLE),
                ("hbrBackground", wintypes.HBRUSH),
                ("lpszMenuName", wintypes.LPCWSTR),
                ("lpszClassName", wintypes.LPCWSTR),
                ("hIconSm", wintypes.HICON),
            ]

        class BITMAPINFOHEADER(ctypes.Structure):
            _fields_ = [
                ("biSize", wintypes.DWORD),
                ("biWidth", wintypes.LONG),
                ("biHeight", wintypes.LONG),
                ("biPlanes", wintypes.WORD),
                ("biBitCount", wintypes.WORD),
                ("biCompression", wintypes.DWORD),
                ("biSizeImage", wintypes.DWORD),
                ("biXPelsPerMeter", wintypes.LONG),
                ("biYPelsPerMeter", wintypes.LONG),
                ("biClrUsed", wintypes.DWORD),
                ("biClrImportant", wintypes.DWORD),
            ]

        class BITMAPINFO(ctypes.Structure):
            _fields_ = [
                ("bmiHeader", BITMAPINFOHEADER),
                ("bmiColors", wintypes.DWORD * 3),
            ]

        class BLENDFUNCTION(ctypes.Structure):
            _fields_ = [
                ("BlendOp", ctypes.c_ubyte),
                ("BlendFlags", ctypes.c_ubyte),
                ("SourceConstantAlpha", ctypes.c_ubyte),
                ("AlphaFormat", ctypes.c_ubyte),
            ]

        # 完整声明 64 位安全签名
        user32.DefWindowProcW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.DefWindowProcW.restype = LRESULT
        user32.RegisterClassExW.argtypes = [ctypes.POINTER(WNDCLASSEXW)]
        user32.RegisterClassExW.restype = wintypes.ATOM
        user32.CreateWindowExW.argtypes = [
            wintypes.DWORD, wintypes.LPCWSTR, wintypes.LPCWSTR, wintypes.DWORD,
            ctypes.c_int, ctypes.c_int, ctypes.c_int, ctypes.c_int,
            wintypes.HWND, wintypes.HMENU, wintypes.HINSTANCE, wintypes.LPVOID,
        ]
        user32.CreateWindowExW.restype = wintypes.HWND
        user32.ShowWindow.argtypes = [wintypes.HWND, ctypes.c_int]
        user32.ShowWindow.restype = wintypes.BOOL
        user32.UpdateLayeredWindow.argtypes = [
            wintypes.HWND, wintypes.HDC, ctypes.POINTER(wintypes.POINT),
            ctypes.POINTER(wintypes.SIZE), wintypes.HDC, ctypes.POINTER(wintypes.POINT),
            wintypes.COLORREF, ctypes.POINTER(BLENDFUNCTION), wintypes.DWORD,
        ]
        user32.UpdateLayeredWindow.restype = wintypes.BOOL
        user32.SetTimer.argtypes = [wintypes.HWND, ctypes.c_size_t, wintypes.UINT, ctypes.c_void_p]
        user32.SetTimer.restype = ctypes.c_size_t
        user32.KillTimer.argtypes = [wintypes.HWND, ctypes.c_size_t]
        user32.KillTimer.restype = wintypes.BOOL
        user32.GetMessageW.argtypes = [ctypes.POINTER(wintypes.MSG), wintypes.HWND, wintypes.UINT, wintypes.UINT]
        user32.GetMessageW.restype = wintypes.BOOL
        user32.TranslateMessage.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DispatchMessageW.argtypes = [ctypes.POINTER(wintypes.MSG)]
        user32.DestroyWindow.argtypes = [wintypes.HWND]
        user32.PostQuitMessage.argtypes = [ctypes.c_int]
        user32.ReleaseCapture.argtypes = []
        user32.ReleaseCapture.restype = wintypes.BOOL
        user32.SendMessageW.argtypes = [wintypes.HWND, wintypes.UINT, wintypes.WPARAM, wintypes.LPARAM]
        user32.SendMessageW.restype = LRESULT
        user32.LoadCursorW.argtypes = [wintypes.HINSTANCE, ctypes.c_void_p]
        user32.LoadCursorW.restype = wintypes.HANDLE
        user32.SetCursor.argtypes = [wintypes.HANDLE]
        user32.SetCursor.restype = wintypes.HANDLE
        user32.GetDC.argtypes = [wintypes.HWND]
        user32.GetDC.restype = wintypes.HDC
        user32.ReleaseDC.argtypes = [wintypes.HWND, wintypes.HDC]
        user32.GetSystemMetrics.argtypes = [ctypes.c_int]
        user32.GetSystemMetrics.restype = ctypes.c_int
        gdi32.CreateCompatibleDC.argtypes = [wintypes.HDC]
        gdi32.CreateCompatibleDC.restype = wintypes.HDC
        gdi32.DeleteDC.argtypes = [wintypes.HDC]
        gdi32.CreateDIBSection.argtypes = [
            wintypes.HDC, ctypes.POINTER(BITMAPINFO), wintypes.UINT,
            ctypes.POINTER(ctypes.c_void_p), wintypes.HANDLE, wintypes.DWORD,
        ]
        gdi32.CreateDIBSection.restype = wintypes.HBITMAP
        gdi32.SelectObject.argtypes = [wintypes.HDC, wintypes.HGDIOBJ]
        gdi32.SelectObject.restype = wintypes.HGDIOBJ
        gdi32.DeleteObject.argtypes = [wintypes.HGDIOBJ]
        kernel32.GetModuleHandleW.argtypes = [wintypes.LPCWSTR]
        kernel32.GetModuleHandleW.restype = wintypes.HMODULE
        kernel32.GetLastError.argtypes = []
        kernel32.GetLastError.restype = wintypes.DWORD

        WS_POPUP = 0x80000000
        WS_EX_LAYERED = 0x00080000
        WS_EX_TOPMOST = 0x00000008
        WS_EX_TOOLWINDOW = 0x00000080
        SW_SHOW = 5
        WM_DESTROY = 0x0002
        WM_TIMER = 0x0113
        WM_MOUSEMOVE = 0x0200
        WM_LBUTTONDOWN = 0x0201
        WM_NCLBUTTONDOWN = 0x00A1
        HTCAPTION = 2
        ULW_ALPHA = 0x00000002
        AC_SRC_OVER = 0x00
        AC_SRC_ALPHA = 0x01
        IDC_ARROW = ctypes.c_void_p(32512)
        IDC_HAND = ctypes.c_void_p(32649)

        hcursor_arrow = user32.LoadCursorW(None, IDC_ARROW)
        hcursor_hand = user32.LoadCursorW(None, IDC_HAND)
        present_err_logged = False

        def _hit(rect: tuple[int, int, int, int], x: int, y: int) -> bool:
            return rect[0] <= x <= rect[2] and rect[1] <= y <= rect[3]

        def _present() -> None:
            nonlocal present_err_logged
            try:
                frame = self._render_frame()
                raw = frame.convert("RGBa").tobytes("raw", "BGRa")
                expected = self.WIN_W * self.WIN_H * 4
                if not self._dib_bits.value or len(raw) != expected:
                    raise RuntimeError(f"DIB buffer mismatch: ptr={self._dib_bits.value} len={len(raw)} expected={expected}")
                ctypes.memmove(self._dib_bits, raw, expected)
                pt_src = wintypes.POINT(0, 0)
                size = wintypes.SIZE(self.WIN_W, self.WIN_H)
                alpha_byte = max(0, min(255, int(self._alpha * 255)))
                blend = BLENDFUNCTION(AC_SRC_OVER, 0, alpha_byte, AC_SRC_ALPHA)
                ok = user32.UpdateLayeredWindow(
                    self._hwnd,
                    0,
                    None,
                    ctypes.byref(size),
                    self._hdc_mem,
                    ctypes.byref(pt_src),
                    0,
                    ctypes.byref(blend),
                    ULW_ALPHA,
                )
                if not ok and not present_err_logged:
                    present_err_logged = True
                    _log("ERROR", f"UpdateLayeredWindow returned 0, lastError={kernel32.GetLastError()}")
            except Exception:
                if not present_err_logged:
                    present_err_logged = True
                    _log("ERROR", "_present failed:\n" + traceback.format_exc())

        def _wndproc(hwnd, msg, wparam, lparam):
            try:
                if msg == WM_TIMER:
                    with self._lock:
                        closing = self._closing
                        self._phase += 0.09
                        self._progress += (self._target_progress - self._progress) * 0.14
                        if closing:
                            self._alpha = max(0.0, self._alpha - 0.14)
                        else:
                            self._alpha = min(1.0, self._alpha + 0.12)
                        alpha_now = self._alpha

                    _present()
                    if closing and alpha_now <= 0.0:
                        user32.KillTimer(hwnd, 1)
                        user32.DestroyWindow(hwnd)
                    return 0

                if msg == WM_MOUSEMOVE:
                    mx = ctypes.c_short(lparam & 0xFFFF).value
                    my = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                    with self._lock:
                        has_btn = self._show_skip or (self._error_log_path is not None)
                        self._hover_close = _hit(self._close_rect, mx, my)
                        self._hover_action = has_btn and _hit(self._action_rect, mx, my)
                        is_hand = self._hover_close or self._hover_action
                    user32.SetCursor(hcursor_hand if is_hand else hcursor_arrow)
                    return 0

                if msg == WM_LBUTTONDOWN:
                    mx = ctypes.c_short(lparam & 0xFFFF).value
                    my = ctypes.c_short((lparam >> 16) & 0xFFFF).value
                    if _hit(self._close_rect, mx, my):
                        self._request_close()
                        return 0
                    with self._lock:
                        has_btn = self._show_skip or (self._error_log_path is not None)
                    if has_btn and _hit(self._action_rect, mx, my):
                        self._on_action_click()
                        return 0
                    user32.ReleaseCapture()
                    user32.SendMessageW(hwnd, WM_NCLBUTTONDOWN, HTCAPTION, 0)
                    return 0

                if msg == WM_DESTROY:
                    user32.PostQuitMessage(0)
                    return 0
            except Exception:
                _log("ERROR", "_wndproc exception:\n" + traceback.format_exc())
            return user32.DefWindowProcW(hwnd, msg, wparam, lparam)

        self._wndproc_ref = WNDPROC(_wndproc)
        hinst = kernel32.GetModuleHandleW(None)
        cls_name = f"AmiyaSplashWnd_{os.getpid()}"

        wc = WNDCLASSEXW()
        wc.cbSize = ctypes.sizeof(WNDCLASSEXW)
        wc.lpfnWndProc = self._wndproc_ref
        wc.hInstance = hinst
        wc.hCursor = hcursor_arrow
        wc.lpszClassName = cls_name
        atom = user32.RegisterClassExW(ctypes.byref(wc))
        if not atom:
            _log("ERROR", f"RegisterClassExW failed, lastError={kernel32.GetLastError()}")

        sw = user32.GetSystemMetrics(0)
        sh = user32.GetSystemMetrics(1)
        wx = max(0, (sw - self.WIN_W) // 2)
        wy = max(0, (sh - self.WIN_H) // 2 - 20)

        # 先创建隐藏窗口，首帧渲染完成再 ShowWindow，杜绝任何黑框闪烁
        self._hwnd = user32.CreateWindowExW(
            WS_EX_LAYERED | WS_EX_TOPMOST | WS_EX_TOOLWINDOW,
            cls_name,
            "Amiya Launcher",
            WS_POPUP,
            wx,
            wy,
            self.WIN_W,
            self.WIN_H,
            None,
            None,
            hinst,
            None,
        )
        if not self._hwnd:
            raise RuntimeError(f"CreateWindowExW failed, lastError={kernel32.GetLastError()}")

        hdc_screen = user32.GetDC(0)
        self._hdc_mem = gdi32.CreateCompatibleDC(hdc_screen)
        bmi = BITMAPINFO()
        bmi.bmiHeader.biSize = ctypes.sizeof(BITMAPINFOHEADER)
        bmi.bmiHeader.biWidth = self.WIN_W
        bmi.bmiHeader.biHeight = -self.WIN_H  # top-down
        bmi.bmiHeader.biPlanes = 1
        bmi.bmiHeader.biBitCount = 32
        bmi.bmiHeader.biCompression = 0  # BI_RGB
        self._hbitmap = gdi32.CreateDIBSection(
            self._hdc_mem,
            ctypes.byref(bmi),
            0,
            ctypes.byref(self._dib_bits),
            None,
            0,
        )
        if not self._hbitmap or not self._dib_bits.value:
            user32.ReleaseDC(0, hdc_screen)
            raise RuntimeError(f"CreateDIBSection failed, lastError={kernel32.GetLastError()}")
        self._old_bitmap = gdi32.SelectObject(self._hdc_mem, self._hbitmap)
        user32.ReleaseDC(0, hdc_screen)

        # 首帧渲染后再显示窗口
        _present()
        user32.ShowWindow(self._hwnd, SW_SHOW)
        user32.SetTimer(self._hwnd, 1, 16, None)
        _log("INFO", f"Splash window shown at ({wx}, {wy}) size=({self.WIN_W}x{self.WIN_H})")

        worker = self._preview_sequence if self._preview else self._boot_sequence
        threading.Thread(target=worker, daemon=True).start()

        msg = wintypes.MSG()
        try:
            while user32.GetMessageW(ctypes.byref(msg), None, 0, 0) > 0:
                user32.TranslateMessage(ctypes.byref(msg))
                user32.DispatchMessageW(ctypes.byref(msg))
        finally:
            if self._hdc_mem:
                if self._old_bitmap:
                    gdi32.SelectObject(self._hdc_mem, self._old_bitmap)
                if self._hbitmap:
                    gdi32.DeleteObject(self._hbitmap)
                gdi32.DeleteDC(self._hdc_mem)


def main(argv: Optional[list[str]] = None) -> int:
    args = set(sys.argv[1:] if argv is None else argv)
    preview = "--preview" in args
    force_night: Optional[bool] = True if "--night" in args else (False if "--day" in args else None)
    cfg = resolve_config()
    _init_logger(cfg.agent_dir)
    _log("INFO", f"Config: agent_dir={cfg.agent_dir} gpt_dir={cfg.gpt_dir} tts={cfg.tts_host}:{cfg.tts_port} wait={cfg.tts_wait_sec}s")
    app = AmiyaSplashApp(cfg, preview=preview, force_night=force_night)
    app.run()
    return 0


if __name__ == "__main__":
    sys.exit(main())
