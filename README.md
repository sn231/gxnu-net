# gxnu-net

广西师范大学校园网（Dr.COM）自动认证与掉线重连工具。支持 Fluent Design 图形界面、系统托盘、命令行和开机自启。

当前版本 **v1.2.3** 修复隐藏后台启动后托盘“显示主窗口”无反应的问题，并保留单实例、配置保存和认证状态修复。详见 [CHANGELOG.md](CHANGELOG.md)。

Windows 用户请下载 [最新发布](https://github.com/sn231/gxnu-net/releases/latest) 中的 **portable.zip**，完整解压后运行文件夹内的 `gxnu-net.exe`，保留 `gxnu-net-runtime` 目录。便携版无需每次解压运行库，适合日常使用和开机自启。EXE 必须和运行库目录放在一起，不能只复制其中的 EXE。

重复双击会唤起已有窗口，后台只运行一个守护实例。配置保存在 EXE 旁的 `gxnu-net.ini`，不会写进临时解压目录。旧版用户可复制自己的 `config.ini` 到新文件夹迁移；请勿分享配置或日志。

## 使用方法

需要 Python 3.10 或更新版本。在 Windows 下执行：

```powershell
python -m pip install -r requirements.txt
python -m gxnu_net --gui
```

`--tray` 仍可用，是 `--gui` 的兼容别名（启动图形界面并常驻托盘）。也可以双击 `start.bat`。首次运行时主窗口会引导到「账号」页填写校园网账号、密码和运营商，程序会将配置保存到本机 `gxnu-net.ini`（旧版 `config.ini` 仍兼容读取）。配置模板见 `config.ini.example`。

图形界面采用你所选的 [PySide6 Fluent 模板](https://github.com/Cheukfung/pyqt-fluent-widgets-template) 的侧栏和页面布局，使用 `PySide6-Fluent-Widgets`，账号与设置页延迟加载。便携版只包含实际使用的 Qt 模块，不包含 QML、PDF 或数值计算依赖。

### 图形界面

![首页](docs/images/gui-home.png)

更多截图：[账号页](docs/images/gui-account.png) · [设置页](docs/images/gui-settings.png)。

- **首页**：实时连接状态、账号/运营商/网关/TLS 信息、立即检测、重新连接、注销、暂停/恢复守护、最近日志。
- **账号**：学号、密码、运营商、认证网关、HTTPS、证书校验、额外 CA 文件；密码用 Windows DPAPI 加密保存。
- **设置**：检测间隔、请求超时、离线确认次数、快速复查间隔、外网探测地址、日志级别、浅色/深色主题、开机自启。
- **系统托盘**：左键单击/双击恢复主窗口，右键菜单提供检测、重连、暂停/恢复守护和退出；关闭主窗口默认最小化到托盘，守护继续运行。

```powershell
# 查看状态
python -m gxnu_net --status
# 检测并在离线时登录一次
python -m gxnu_net --once
# 手动登录或注销
python -m gxnu_net --login
python -m gxnu_net --logout
# 开启或关闭开机自启
python -m gxnu_net --autostart on
python -m gxnu_net --autostart off
# 把旧配置里的明文密码迁移为 DPAPI 密文
python -m gxnu_net --protect-password
```

命令行模式继续保留：`--status`、`--once`、`--login`、`--logout`、`--daemon` 等不依赖图形界面。开机自启使用当前用户的 Windows 注册表 Run 项；打包成 exe 后也使用 exe 自身路径，不再指向临时解压目录。无参数双击 exe 会打开图形界面，带参数时按命令行解析（例如 `gxnu-net.exe --version`）。

## 校园网认证原理

连接校园 Wi-Fi 或网线，只代表电脑接入了校园网络；能否访问外网还取决于认证会话。认证页面收集账号、密码和运营商选项，向校园网认证服务提交请求。认证系统验证账号，并由网关依据会话及学校策略决定是否允许该终端访问外网。

本项目把网页通常执行的请求写成 Python 客户端：查询认证状态，离线时提交登录，需要下线时提交注销。它不替代学校的认证系统，也不承载上网流量；登录完成后，浏览器等应用仍通过校园网络正常访问外网。

```mermaid
flowchart LR
    PC[电脑：浏览器或 gxnu-net] -->|查询、登录、注销| WEB[Dr.COM 网页认证接口]
    WEB --> AUTH[学校认证系统：验证账号及策略]
    AUTH -->|认证结果与会话状态| GW[校园网网关：决定是否放行]
    PC -->|日常上网流量| GW
    GW --> NET[外网：学校出口或运营商线路]
```

这是按职责划分的逻辑结构。门户、认证后端与网关可能部署在同一设备或不同设备；本项目并未获取学校服务端源码或实际部署拓扑。

## 如何从网页认证实现自动登录

项目技术报告记录的方法是：查看门户首页和前端 `a41.js`、`a40.js`，找到登录函数 `default_login`，提取它调用的接口和表单参数，再结合当时的接口测试确定适用方式。Python 代码直接发送同类 HTTP 请求，不需要自动点击网页，也不需要运行浏览器。

| 环节 | 当前实现 | 作用 |
| --- | --- | --- |
| 查询状态 | `GET /drcom/chkstatus` | 解析 JSONP 响应，`result=1` 代表网关返回在线 |
| 提交认证 | `GET /drcom/login` | 提交 `DDDDD` 账号、`upass` 密码、`R3` 运营商等参数 |
| 主动下线 | `GET /drcom/logout` | 请求结束当前认证会话 |

默认接口域名是 `https://yc.gxnu.edu.cn`，使用默认 HTTPS 端口 443。报告中用于读取配置的 802 端口和 `/eportal/` 接口，不是本程序实际使用的登录路径。

当前默认使用裸学号，不加 `,0,` 前缀或运营商后缀；`en_md5=0` 时密码不做应用层 MD5。`0MKKey=123456` 是协议表单常量，不是个人密码。响应形如 `dr1001({"result":1});`，客户端去掉回调包装后解析 JSON。这些选择来自当时的分析与测试，学校修改协议后需要重新确认。

## 程序的整体结构与执行全过程

```mermaid
flowchart TD
    START[启动程序] --> CONFIG[读取本机配置，首次运行引导填写]
    CONFIG --> CLIENT[创建 DrcomClient 与 Watchdog]
    CLIENT --> CHECK[后台查询认证状态]
    CHECK --> ONLINE{是否在线}
    ONLINE -->|是| RESET[离线计数清零，显示绿色图标]
    ONLINE -->|否| COUNT[增加离线计数，显示红色图标]
    COUNT --> CONFIRM{达到连续离线阈值}
    CONFIRM -->|否| FAST[短暂等待后复查]
    CONFIRM -->|是| LIMIT{限流及冷却是否允许}
    LIMIT -->|是| LOGIN[调用登录接口]
    LIMIT -->|否| WAIT[等待下一轮检测]
    LOGIN --> RESULT{认证是否成功}
    RESULT -->|是| RESET
    RESULT -->|否| ERROR[记录错误，必要时增加冷却]
    ERROR --> WAIT
    RESET --> WAIT
    FAST --> CHECK
    WAIT --> CHECK
```

| 步骤 | 对应源码 | 如何实现 |
| --- | --- | --- |
| 启动与选模式 | `cli.py`、`gxnu_net_app.py` | 选择命令行、守护或托盘模式；打包运行时定位 exe 目录 |
| 获取用户配置 | `config.py`、`setup_gui.py` | 读取 `gxnu-net.ini`（兼容旧 `config.ini`）；首次运行用窗口收集账号、密码和运营商 |
| 构造并发送请求 | `drcom.py` | URL 编码参数，直连认证接口，解析 JSONP，解释网关错误 |
| 判断掉线 | `watchdog.py` | 优先问网关；状态不可判定时才探测备用外网地址；累计离线次数 |
| 自动重连 | `watchdog.py`、`ratelimit.py` | 达到阈值后检查登录频率和冷却，再提交认证；成功后清零计数 |
| 展示及手动操作 | `tray.py` | 后台线程执行检测，通过 Windows 消息通知界面更新图标；提供重连和退出等菜单 |
| 自启与日志 | `autostart.py`、`logging_setup.py` | 写当前用户 Run 项，并保存轮转日志 |

托盘模式默认每 30 秒检测一次，首次离线后 10 秒复查，连续 2 次离线才触发登录。命令行守护模式启动时会先检查并尝试补一次登录，随后进入周期检测；`--once` 只执行单次检查。

本软件限制两次登录至少间隔 30 秒、5 分钟内最多 3 次；界面明确标注这些是本地重试限制。密码错误后暂停自动重试，修改并保存账号后可重新尝试；不再凭密码错误生成 300 秒账号封禁提示。只有服务器明确返回 `user lock` 时才保留其限制提示，并解析响应中的秒数；未提供时长时，本软件自行等待 300 秒，不声称是服务器的精确解封时间。等待期间仍可检测网络，浏览器成功认证后会正常显示在线。无法解析响应或无法连接网关时显示状态待确认，不伪造离线结果。

## 为什么不能保证永不掉线

这是“掉线检测后重新认证”，不是原生协议的持续心跳保活。会话是否被清除、设备是否互踢由网关策略决定，客户端只能发现掉线后重新登录。因此仍存在检测、确认和认证所需的短暂断网窗口。

技术报告还调研过 Dr.COM 原生 UDP 登录与心跳。该协议通常需要原生登录返回的会话材料 `AUTH_INFO`，当前网页登录客户端没有取得这些材料，不能直接把那套心跳附加到网页会话上。当前源码没有实现 UDP 登录或心跳；报告中的挑战包响应也不能证明完整 UDP 登录已经可用。

进一步阅读：[项目逻辑与设计](docs/ARCHITECTURE.md) · [协议分析与方案选择](docs/PROTOCOL.md)。

## 隐私与安全

- 本仓库仅包含源码、虚构测试数据和配置模板。真实账号配置、日志、原始压缩包和打包程序不入库。
- 通过向导、托盘或 `--protect-password` 保存时，密码使用 Windows DPAPI（`CryptProtectData`）加密，`gxnu-net.ini` 只保存 `password_dpapi` 密文；换 Windows 用户或换电脑后无法解密，需要重新填写密码。旧版明文 `config.ini` 仍可直接读取，方便升级。新文件名也避免了与 exe 同目录其他程序的 `config.ini` 冲突（v1.2.1 修复）。
- 默认开启 HTTPS 证书与主机名校验（2026-12 实测 `yc.gxnu.edu.cn` 可通过系统 CA 校验）。如学校使用自签证书，可在 `[network]` 用 `ca_file` 指定学校 CA；只有在确有必要时才设 `tls_verify = false`，此时连接仍加密但不再校验证书，存在中间人风险。
- 认证时账号密码会发送给校园网门户，登录接口使用 GET 参数，异常信息中的密码原文、URL 编码和 `upass=` 查询参数会被脱敏后再显示/记录。
- 门户响应和异常信息可能含账号、IP 或请求信息，分享日志前需要脱敏。
- 发布前的检查范围及处理见 [发布检查](docs/PUBLICATION_REVIEW.md)。

## 测试与打包

```powershell
python -m pip install -r requirements-dev.txt
python tests/test_smoke.py
python -m unittest discover -s tests -p "test_*.py" -v
python -m pytest tests -q
python -m PyInstaller gxnu_net.spec
```

测试使用虚构账号和密码，不进行真实校园网认证。没有 Qt 时 GUI 测试会跳过；CI 可用 `QT_QPA_PLATFORM=offscreen`。打包后执行 `python tools/package_release.py` 生成完整便携 ZIP 与 SHA256SUMS.txt；`python tools/check_windows_release.py dist/gxnu-net/gxnu-net.exe --launches 100` 用本地模拟门户验证打包程序。推送 `v*` 标签后，工作流自动测试和构建，发布须在验证产物后单独完成。不要发布本机账号配置、日志或 `.gxnu-net.state`。

## 目录结构

| 文件 | 用途 |
| --- | --- |
| `gxnu_net/drcom.py` | Dr.COM 请求、JSONP 解析与错误解释 |
| `gxnu_net/watchdog.py` | 掉线确认、自动重连与状态依据 |
| `gxnu_net/ratelimit.py` | 滑动窗口限流与冷却 |
| `gxnu_net/gui.py` | Fluent Design 主窗口、延迟加载页面、Controller 与 Qt 托盘 |
| `gxnu_net/tray.py` | 旧 Win32 托盘实现（兼容/测试保留） |
| `gxnu_net/setup_gui.py` | Qt Widgets 首次配置对话框（源码兼容入口） |
| `gxnu_net/config.py` | 配置加载、模板识别与路径选择 |
| `gxnu_net/secure_store.py` | Windows DPAPI 密码加解密 |
| `gxnu_net/single_instance.py` | Windows 命名互斥量单实例保护 |
| `gxnu_net/autostart.py` | 当前用户开机自启 |
| `gxnu_net/logging_setup.py` | 控制台与轮转日志 |
| `gxnu_net/cli.py` | 命令行入口与各模式调度 |

门户协议或校园网策略变化后，可能需要调整实现。

## 许可证

本项目采用 [MIT License](LICENSE)。（升级版补充的许可证文件；如上游作者有不同安排，以作者决定为准。）
