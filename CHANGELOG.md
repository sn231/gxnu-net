# 更新记录

## v1.2.3 · 2026-12-22

- 首页添加滚动区域与内容最小尺寸，小窗口和放大字体时卡片与字段不再压缩重叠；登录保护说明单独占一行。
- 首页改为本次运行日志，显示启动时间并只读取本次启动后的新增记录；历史日志保留在原文件中。
- 标题栏、任务栏和托盘图标随同一连接状态更新，在线时统一绿色，不再保留启动时的灰色。

- 修复 Windows 隐藏启动后，托盘“显示主窗口”没有反应的问题：Qt 的可见标志可能与原生 HWND 不一致，现在同时恢复 Windows 窗口，并在托盘菜单关闭后重新激活。
- 托盘入口注册为 Qt Slot，重复启动、托盘点击和右键显示使用同一恢复逻辑。
- 补充首次后台显示、隐藏到托盘后恢复、最小化恢复的回归检查；打包版测试增加 `--background`，直接检查 Windows 可见状态，避免仅验证 Qt 标志。
- 保留 Fluent UI、ZIP 便携目录、加密配置和 v1.2.2 的认证状态修复。

## v1.2.2 · 2026-12-22

- 默认 EXE、GUI 和源码启动入口统一使用命名互斥量，重复启动通过本机事件唤起已有窗口；初始化期间的唤起请求也会保留。
- 首次账号配置保存在持久目录，内置配置模板不会成为写入目标；配置和日志定位到程序目录。密码继续使用 Windows DPAPI 加密并原子保存。
- 密码错误后暂停自动重试，修改并保存账号后清除本地暂停；服务器明确返回的冷却保留。状态检查在冷却期间继续运行，手动重连先检查是否已在线。
- 本地重试限制和服务器响应分开描述；解析服务器限制时长，去除宽泛 `lock` 匹配和固定十分钟断言。无效响应和网关无响应显示状态待确认。外网探测拒绝跳转到认证页面。
- 主界面按用户指定的 PySide6 Fluent 模板保留侧栏、圆角卡片、按钮图标和浅色/深色主题，账号与设置页延迟加载。去除 QML/PDF/Pillow/Tcl 等无用打包依赖。发布完整便携目录 ZIP，EXE 与独立运行库目录一起使用；没有每次启动的运行库解压。
- 开机自启使用 `--gui --background` 常驻托盘，重复双击仍能显示窗口。EXE 属性新增 1.2.2 版本信息。
- 新增故障回归测试和 Windows 打包验证脚本，覆盖配置持久化、错误密码暂停、服务器冷却、在线检测和单实例唤起。全部认证测试使用虚构账号或模拟服务器。

## v1.2.1 · 2026-12-22

### 修复：误读 exe 同目录其他程序的 config.ini
- 用户把 exe 放到含有其他软件 `config.ini` 的目录（例如 `D:\music`）时，旧逻辑会把该文件当成 gxnu-net 配置，读取 `[FirewallTrust]` 等无关段时抛出 `DuplicateOptionError` / `ValueError`，导致启动失败。
- 新版本默认配置文件改为 `gxnu-net.ini`；`config.ini` 仅作为旧版兼容文件读取，且**必须包含 `[account]` 段**才会被采用。不会读取或覆盖同目录其他程序的 `config.ini`。
- 新安装/首次配置保存到 `gxnu-net.ini`，旧用户已有的 `config.ini` 仍可继续使用。
- 新增 4 项回归测试（忽略无关 config.ini、兼容旧配置、新文件名优先、默认保存名）。

### 发布流程修复
- Release 工作流在 Windows runner 上默认使用 cp1252 控制台，打印中文测试输出会 `UnicodeEncodeError`；工作流增加 `PYTHONUTF8=1` 与 `PYTHONIOENCODING=utf-8`，v1.2.1 的 tag 触发流程可正常构建并上传 exe/校验文件。

### 验证
- `python tests/test_smoke.py`：41 项通过
- `unittest`：31 项通过（含新增 4 项配置冲突回归测试）
- 模拟 `D:\music` 场景：同目录放入带重复 `[FirewallTrust]` 选项的 `config.ini` 后，程序跳过该文件并正常进入配置流程。

## v1.2.0 · 2026-12-22

### 图形界面重写（PySide6 + Fluent Widgets）
- 新增 `gxnu_net/gui.py`：基于 `FluentWindow` 的主窗口，包含 **首页 / 账号 / 设置** 三个页面，支持浅色/深色/跟随系统主题。
- 首页显示实时连接状态、账号与运营商、认证网关、TLS 校验、检测间隔、离线确认次数、登录保护策略和最近日志；提供立即检测、重新连接、注销、暂停/恢复守护、打开日志。
- 账号页支持学号、密码（可切换显示）、运营商、网关域名、HTTPS、证书校验和额外 CA 文件；密码继续使用 Windows DPAPI 加密保存。
- 设置页支持检测间隔、超时、离线确认、快速复查、外网探测地址、日志级别、主题和开机自启。
- 使用 Qt `QSystemTrayIcon` 替代旧 Win32 托盘：关闭主窗口默认隐藏到托盘并继续守护；托盘菜单可显示主窗口、检测、重连、暂停/恢复和退出。
- `gxnu_net/setup_gui.py` 从 tkinter 重写为 PySide6 + Fluent Widgets 对话框，保留 `show_config_dialog()` 兼容入口。
- 后台守护改为 `Controller` 线程，通过 Qt 信号回到主线程更新界面；与 CLI 共用 `Watchdog.check_and_recover()` 状态机。

### 入口与打包
- `python -m gxnu_net --gui` 启动图形界面；`--tray` 作为兼容别名指向同一界面。
- `gxnu_net_app.py` 无参数双击打开图形界面，带参数时交给 CLI 解析，修复此前打包 exe 忽略 `--version` / `--protect-password` 等参数的问题。
- `start.bat` / `tray.pyw` 改为启动新图形界面；保留 `gxnu_net/tray.py` 旧实现与测试作为兼容。
- 依赖新增 `PySide6` 与 `PySide6-Fluent-Widgets`（PySide6 对应的 Fluent Widgets 包；`PyQt-Fluent-Widgets` 只支持 PyQt5，不能混用）。
- `gxnu_net.spec` 增加 GUI 与 qfluentwidgets/qframelesswindow 等隐藏导入。

### 验证
- `python tests/test_smoke.py` 41 项通过。
- 使用临时目录安装 PySide6 / PySide6-Fluent-Widgets / pywin32 / Pillow 后，`unittest` 共 27 项全部通过（含 7 项旧托盘测试和 3 项 GUI 测试）。
- 在 Qt offscreen 平台下成功创建主窗口三页并保存加密配置；已在 Windows 平台渲染首页/账号/设置截图做布局检查，并修复设置页在小窗口下的滚动问题。
- 已重新构建 Windows 单文件 `dist/gxnu-net.exe`（约 51.5 MB，含 PySide6 + Fluent Widgets）；验证 `--version`、`--protect-password` 和 `--gui` 启动（offscreen 下保持运行）。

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
- 已用 PyInstaller 成功构建 v1.1.0 Windows 单文件 `dist/gxnu-net.exe`（约 20.2 MB；v1.2.0 含 GUI 后约 51.5 MB）。
- 未使用真实校园网账号进行登录测试；TLS 默认值只验证了 `yc.gxnu.edu.cn` 的证书可被系统 CA 校验，未验证登录接口返回。
