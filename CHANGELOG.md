# 更新记录

## v1.1.0 · 2026-12-22

本版本是针对安全、可靠性和工程化不足的本地升级，协议与命令行用法保持向后兼容。

### 安全
- **密码加密保存**：新增 `gxnu_net/secure_store.py`，使用 Windows DPAPI（`CryptProtectData`）加密校园网密码；向导、托盘配置窗口和保存逻辑只写入 `password_dpapi`，配置文件中不再保留明文密码。旧版明文 `config.ini` 仍可直接读取。
- **迁移命令**：新增 `python -m gxnu_net --protect-password`，把已有明文密码迁移为 DPAPI 密文；重复执行会提示已加密。
- **HTTPS 证书校验默认开启**：`DrcomClient` 默认使用系统 CA 校验证书和主机名（2026-12 实测 `yc.gxnu.edu.cn` 可通过校验），并新增 `tls_verify`、`ca_file` 配置项；仅在显式关闭时降级。
- **错误信息脱敏**：登录/注销错误中的密码原文、URL 编码形式及 `upass=` 查询串在返回前替换为 `***`。

### 可靠性
- **限流冷却跨进程持久化**：`RateLimiter` 将时间戳（不含账号密码）写入 `.gxnu-net.state`，程序重启或 `--once` 单次调用不会绕过已有冷却；`penalize()` 改为精确冷却时长，不再叠加最小间隔。
- **统一重连状态机**：`Watchdog.check_and_recover()` 返回结构化结果，CLI 守护与托盘共用同一套“检测 → 连续离线确认 → 限流 → 登录”逻辑，托盘不再直接读写 `_miss` 等私有字段。
- **单实例保护重写**：用 Windows 命名互斥量（`single_instance.py`）替换原有的进程枚举 + 启动时间猜测，去掉 `psutil` 依赖，进程崩溃后锁自动释放。
- **修复打包版开机自启路径**：PyInstaller frozen 模式下使用 `sys.executable` 自身路径，不再错误指向临时解压目录 `_MEIPASS`；并修正命令行引号拼接。
- **`--tray` 尊重 `-c/--config`**：自定义配置路径会传给托盘入口。

### 配置与工程化
- 合并两套重复的配置写入代码为 `config.save_config()`，原子写入并保留所有字段（修复配置窗口漏写 `recheck_delay` 的问题）。
- 配置模板新增 `tls_verify`、`ca_file` 说明；README、架构文档和协议文档同步更新。
- 新增 17 项离线单元测试（`tests/test_upgrade.py`），覆盖 DPAPI 往返/篡改、配置加密读写与旧配置兼容（含 UTF-8 BOM）、限流持久化、Watchdog 状态机、TLS 默认值、脱敏、单实例互斥量和自启路径。
- 新增 MIT `LICENSE`、`CHANGELOG.md` 和 `.github/workflows/release.yml`（推送 `v*` 标签自动测试、构建 Windows exe、生成 SHA256 并发布 Release）。

### 验证说明
- 本机实际运行：`python tests/test_smoke.py` 41 项通过；把 `pywin32`、`Pillow` 装到临时目录后，`python -m unittest discover -s tests -p "test_*.py" -v` 共 24 项全部通过（含 7 项真实托盘消息循环测试）。
- 已用 PyInstaller 成功构建 Windows 单文件 `dist/gxnu-net.exe`（约 20.2 MB）。
- 未使用真实校园网账号进行登录测试；TLS 默认值只验证了 `yc.gxnu.edu.cn` 的证书可被系统 CA 校验，未验证登录接口返回。
