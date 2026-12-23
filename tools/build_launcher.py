"""一键打包 Amiya.exe 启动器（自动从助手头像生成圆形 .ico 图标 + PyInstaller 轻量静默打包）。"""
from __future__ import annotations

import shutil
import subprocess
import sys
from pathlib import Path

ROOT = Path(__file__).resolve().parent.parent
AVATAR_PNG = ROOT / "resources" / "avatar" / "default.png"
ICON_PATH = ROOT / "tools" / "amiya.ico"
LAUNCHER_PY = ROOT / "launcher.py"

# 排除 .venv 中主程序用得到但启动器完全不需要的重型库，确保 Amiya.exe 轻巧且秒级打包
EXCLUDES = [
    "tkinter",
    "torch",
    "torchaudio",
    "torchvision",
    "numpy",
    "scipy",
    "matplotlib",
    "pandas",
    "cv2",
    "flet",
    "pytest",
    "IPython",
    "unittest",
]


def build_round_ico(src: Path, dst: Path) -> Path | None:
    if not src.is_file():
        print(f"[WARN] 未找到头像文件 {src}，将使用默认 exe 图标。")
        return None
    try:
        from PIL import Image, ImageDraw

        size = 256
        img = Image.open(src).convert("RGBA").resize((size, size), Image.LANCZOS)
        mask = Image.new("L", (size, size), 0)
        ImageDraw.Draw(mask).ellipse((4, 4, size - 5, size - 5), fill=255)
        out = Image.new("RGBA", (size, size), (0, 0, 0, 0))
        out.paste(img, (0, 0), mask)
        dst.parent.mkdir(parents=True, exist_ok=True)
        out.save(
            dst,
            format="ICO",
            sizes=[(256, 256), (128, 128), (64, 64), (48, 48), (32, 32), (16, 16)],
        )
        print(f"[OK] 已生成圆形桌面图标：{dst}")
        return dst
    except Exception as exc:
        print(f"[WARN] 生成图标失败（忽略）：{exc}")
        return None


def main() -> int:
    try:
        import PyInstaller  # noqa: F401
    except ImportError:
        print("[ERROR] 当前 .venv 尚未安装 PyInstaller，请先运行：")
        print(r"        C:\amiya-agent\.venv\Scripts\pip.exe install pyinstaller")
        return 1

    ico = build_round_ico(AVATAR_PNG, ICON_PATH)

    cmd = [
        sys.executable,
        "-m",
        "PyInstaller",
        "--noconfirm",
        "--clean",
        "--onefile",
        "--noconsole",
        "--name",
        "Amiya",
    ]
    for mod in EXCLUDES:
        cmd.extend(["--exclude-module", mod])
    if ico is not None:
        cmd.extend(["--icon", str(ico)])
    if AVATAR_PNG.is_file():
        cmd.extend(["--add-data", f"{AVATAR_PNG};assets"])
    cmd.append(str(LAUNCHER_PY))

    print("[*] 正在打包轻量 Amiya.exe …")
    res = subprocess.run(cmd, cwd=str(ROOT))
    if res.returncode != 0:
        print("[ERROR] PyInstaller 打包失败。")
        return res.returncode

    dist_exe = ROOT / "dist" / "Amiya.exe"
    target_exe = ROOT / "Amiya.exe"
    if dist_exe.is_file():
        shutil.copy2(dist_exe, target_exe)
        print(f"\n[OK] 打包成功！已输出到：{target_exe}")
        print("     你可以直接双击 Amiya.exe，或右键「发送到 -> 桌面快捷方式」。")
    return 0


if __name__ == "__main__":
    sys.exit(main())
