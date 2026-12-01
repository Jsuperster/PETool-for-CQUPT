"""生成体育强鲸的 Windows 安装包和单文件便携版。"""

import argparse
import os
import shutil
import subprocess
import sys
from pathlib import Path

from playwright.sync_api import sync_playwright

from build_assets import ROOT, build_assets


def find_iscc():
    candidates = (
        shutil.which("ISCC"),
        Path(os.environ["LOCALAPPDATA"]) / "Programs" / "Inno Setup 6" / "ISCC.exe",
        Path(os.environ["ProgramFiles(x86)"]) / "Inno Setup 6" / "ISCC.exe",
    )
    for candidate in candidates:
        if candidate and Path(candidate).is_file():
            return candidate
    raise SystemExit("找不到 Inno Setup 6。请通过 --iscc 指定 ISCC.exe。")


def build_app(chromium, name, kind, dist_dir):
    build_dir = ROOT / "build"
    output = (dist_dir / name).resolve()
    if not output.is_relative_to(build_dir) and dist_dir != ROOT / "release" / "portable":
        raise RuntimeError(f"构建目标不在预期目录内：{output}")
    if kind == "onefile" and output.parent != dist_dir:
        raise RuntimeError(f"便携版构建目标不在预期目录内：{output}")

    command = [
        sys.executable, "-m", "PyInstaller", "--noconfirm", "--windowed", "--noupx",
        "--name", name, f"--{kind}", "--icon", str(ROOT / "app_icon.ico"),
        "--distpath", str(dist_dir),
        "--workpath", str(build_dir / "work-release" / kind),
        "--specpath", str(build_dir / "spec-release" / kind),
        "--exclude-module", "numpy", "--exclude-module", "lxml",
        "--add-data", f"{ROOT / '封面.jpg'}:.",
        "--add-data", f"{ROOT / 'app_icon.ico'}:.",
        "--add-data", f"{ROOT / 'package_data' / '体育题库.xlsx'}:data",
        "--add-data", f"{chromium}:ms-playwright/{chromium.name}",
    ]
    if kind == "onefile":
        command.extend(("--splash", str(ROOT / "splash.png")))
    command.append(str(ROOT / "app_gui.py"))
    subprocess.run(command, cwd=ROOT, check=True)


def main():
    parser = argparse.ArgumentParser(description=__doc__)
    parser.add_argument("--iscc", type=Path, help="Inno Setup 的 ISCC.exe 路径")
    args = parser.parse_args()
    iscc = args.iscc.resolve() if args.iscc else find_iscc()

    with sync_playwright() as playwright:
        executable = Path(playwright.chromium.executable_path)
    if not executable.is_file():
        raise SystemExit("找不到 Chromium。请执行 python -m playwright install chromium。")

    build_assets()
    chromium = executable.parents[1]
    build_app(chromium, "SportsExamAssistant", "onedir", ROOT / "build" / "distribution")
    subprocess.run([str(iscc), "/Qp", str(ROOT / "installer.iss")], cwd=ROOT, check=True)
    version_line = next(
        line for line in (ROOT / "installer.iss").read_text(encoding="utf-8-sig").splitlines()
        if line.startswith("#define MyAppVersion ")
    )
    version = version_line.split('"')[1]
    build_app(chromium, f"体育强鲸_v{version}", "onefile", ROOT / "release" / "portable")


if __name__ == "__main__":
    main()
