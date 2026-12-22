"""Package only the build products, never credentials or runtime logs."""
import hashlib
import sys
import zipfile
import shutil
from pathlib import Path

ROOT = Path(__file__).resolve().parents[1]
sys.path.insert(0, str(ROOT))
from gxnu_net import __version__

dist = ROOT / "dist"
portable = dist / "gxnu-net"
for name in ("LICENSE", "THIRD_PARTY_NOTICES.md"):
    shutil.copy2(ROOT / name, portable / name)
shutil.copytree(ROOT / "licenses", portable / "licenses", dirs_exist_ok=True)
for path in portable.rglob("*"):
    if path.name in ("config.ini", "gxnu-net.ini", ".gxnu-net.state") or path.name.endswith(".log"):
        raise RuntimeError(f"Runtime file must not be released: {path.name}")
(portable / "使用说明.txt").write_text(
    f"gxnu-net v{__version__}\n\n"
    "请完整解压这个文件夹，再双击 gxnu-net.exe。请保留 gxnu-net-runtime 目录。\n"
    "便携版每次启动无需解压运行库，推荐日常使用和开机自启。\n"
    "首次运行在账号页填写账号、密码和运营商；配置保存为 EXE 旁的 gxnu-net.ini。\n"
    "重复双击会显示已有窗口。关闭窗口后仍驻留系统托盘；右键托盘可退出。\n"
    "密码错误后暂停自动重试，请修改并保存账号。本地重试限制不等于学校封禁账号。\n"
    "旧版配置可通过复制自己的 config.ini 到本文件夹迁移。请勿分享配置和日志。\n",
    encoding="utf-8-sig",
)
archive = dist / f"gxnu-net-v{__version__}-windows-x64-portable.zip"
with zipfile.ZipFile(archive, "w", zipfile.ZIP_DEFLATED, compresslevel=9) as target:
    for path in sorted(portable.rglob("*")):
        if path.is_file():
            target.write(path, path.relative_to(dist))
assets = [archive]
(dist / "SHA256SUMS.txt").write_text(
    "".join(hashlib.sha256(path.read_bytes()).hexdigest() + "  " + path.name + "\n"
            for path in assets), encoding="ascii")
for path in assets:
    print(f"{path.name}: {path.stat().st_size / 1048576:.2f} MiB")
