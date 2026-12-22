"""掉线检测 + 自动重连守护。"""

from __future__ import annotations

import hashlib
import math
import re
import time
from dataclasses import dataclass
from typing import Optional

from .drcom import DrcomClient, LoginResult
from .ratelimit import RateLimiter


@dataclass
class CheckOutcome:
    """一轮检测/重连的结果，供 CLI 与托盘共享。"""

    online: Optional[bool]
    miss_count: int
    login_attempted: bool = False
    result: Optional[LoginResult] = None
    reason: str = ""


def probe_http(probe_urls, timeout: float = 8.0) -> bool:
    """用外网地址判断是否可达。任一地址成功即返回 True。

    使用系统 CA 校验 HTTPS 证书并显式禁用系统代理，避免代理未启动时误判掉线。
    """
    if not probe_urls:
        return False
    import ssl
    import urllib.request

    ctx = ssl.create_default_context()
    for url in probe_urls:
        try:
            req = urllib.request.Request(url, method="HEAD", headers={"User-Agent": "gxnu-net"})
            opener = urllib.request.build_opener(
                urllib.request.ProxyHandler({}),
                urllib.request.HTTPSHandler(context=ctx),
            )
            with opener.open(req, timeout=timeout) as response:
                from urllib.parse import urlsplit
                # A redirect to the captive portal is not Internet access.
                if 200 <= response.status < 300 and urlsplit(response.geturl()).hostname == urlsplit(url).hostname:
                    return True
        except Exception:
            continue
    return False


class Watchdog:
    """周期检测网络连通性，掉线时自动重新登录。

    判定策略（按顺序）：
    1. 先问网关 ``chkstatus``：``result=1`` 直接认为在线，最省事也最准。
    2. 网关不可达时，退回 HTTP 探测 ``probe_urls``。
    3. 连续 ``fail_threshold`` 次判定离线才触发登录，避免偶发抖动导致频繁重登。
    4. 第一次判定离线后不干等一个完整周期，而是 ``recheck_delay`` 秒后复查，
       把“断网到重连”的延迟从最长两个周期压到约一个复查间隔。
    """

    def __init__(
        self,
        client: DrcomClient,
        username: str,
        password: str,
        isp: str = "0",
        interval: int = 30,
        fail_threshold: int = 2,
        recheck_delay: int = 10,
        probe_urls: Optional[list] = None,
        logger=None,
        state_path: str = "",
    ) -> None:
        self.client = client
        self.username = username
        self.password = password
        self.isp = isp
        self.interval = interval
        self.fail_threshold = max(1, fail_threshold)
        self.recheck_delay = recheck_delay
        self.probe_urls = list(probe_urls or [])
        self.log = logger
        self.last_reason = ""

        # 防暴力破解：默认两次登录至少间隔 30 秒，5 分钟内最多 3 次。
        # state_path 存在时，冷却时间会跨进程/重启保留。
        self.limiter = RateLimiter(
            min_interval=30.0,
            max_attempts=3,
            window=300.0,
            state_path=state_path,
            scope=hashlib.sha256(f"{getattr(client, 'host', '')}|{username}|{isp}".encode()).hexdigest(),
        )

        self._miss = 0
        self._stop = False
        self._was_offline = False

    # ------------------------------------------------------------------ #
    def _probe_http(self) -> bool:
        """用外网地址探测。任一可达即认为在线。"""
        return probe_http(self.probe_urls, self.client.timeout)

    def is_online(self) -> Optional[bool]:
        """综合判断是否在线；``last_reason`` 记录本次判定依据。"""
        state = self.client.is_online(self.username)
        if state is not None:
            self.last_reason = "网关判定在线" if state else "网关返回离线"
            return state
        # 网关没回应 -> 用外网探测兜底
        if self._probe_http():
            self.last_reason = "网关无响应，外网探测可达"
            return True
        self.last_reason = "无法确认连接状态：认证网关无有效响应"
        return None

    def next_delay(self) -> float:
        """本轮检测后的等待时间：离线待确认时快速复查，其余按正常间隔。"""
        if 0 < self._miss < self.fail_threshold:
            return min(self.recheck_delay, self.interval)
        return self.interval

    # ------------------------------------------------------------------ #
    def try_login(self, manual: bool = False) -> LoginResult:
        """执行一次登录并重置计数。带频率保护与失败冷却。"""
        if self.limiter.credential_error and not manual:
            return LoginResult(False, "credentials_required", "账号或密码错误，自动重试已暂停；请修改并保存账号")
        delay = self.limiter.wait_time()
        if delay > 0:
            if self.limiter.cooldown_kind == "server" and self.limiter.cooldown_remaining() > 0:
                msg = f"服务器曾返回登录限制，本软件还将等待 {math.ceil(delay)} 秒再试；可立即检测当前连接"
            else:
                msg = f"本软件限制登录重试，{math.ceil(delay)} 秒后可再试（不代表账号被服务器封禁）"
            if self.log:
                self.log.warning(msg)
            return LoginResult(False, "rate_limited", msg)

        if not self.limiter.acquire():
            return LoginResult(False, "rate_limited", "本软件正在限制重试，请稍后再试")
        res = self.client.login(self.username, self.password, self.isp)

        if res.ok:
            self._miss = 0
            self.limiter.clear_credential_error()
            return res

        # 账号被锁定 / 密码错误：加长冷却，避免继续撞网关风控
        raw = str(res.raw.get("msga") or res.raw.get("msg") or "").lower()
        if re.search(r"\buser[ _]+lock(?:ed)?\b", raw):
            duration = re.search(r"(\d+)\s*(?:s(?:ec(?:onds?)?)?\b|秒)", raw)
            seconds = min(86400, max(1, int(duration.group(1)))) if duration else 300
            if self.log:
                self.log.warning("服务器返回登录限制；本软件等待 %d 秒再试：%s", seconds, res.msg)
            self.limiter.penalize(seconds, kind="server", reason=res.msg)
            return LoginResult(False, "server_limited", res.msg, res.raw)
        elif any(code in raw for code in ("userid error2", "passwd_error", "password error")):
            if self.log:
                self.log.error("账号或密码错误；暂停自动重试，请修改并保存账号：%s", res.msg)
            self.limiter.suspend_credentials()
            return LoginResult(False, "credentials_required", "账号或密码错误，自动重试已暂停；请修改并保存账号", res.raw)
        return res

    def check_and_recover(self) -> CheckOutcome:
        """执行一轮“检测 -> 确认 -> 重连”，并返回结构化结果。

        CLI 守护循环与托盘监控都调用这个方法，不再各自维护一份阈值/计数逻辑。
        """
        online = self.is_online()
        if online is None:
            self._miss = 0
            return CheckOutcome(None, 0, reason=self.last_reason)
        if online:
            self._miss = 0
            return CheckOutcome(True, 0, reason=self.last_reason)

        self._miss += 1
        if self._miss < self.fail_threshold:
            return CheckOutcome(False, self._miss, reason=self.last_reason)

        res = self.try_login()
        if res.ok:
            self._miss = 0
        return CheckOutcome(
            online=res.ok,
            miss_count=self._miss,
            login_attempted=True,
            result=res,
            reason=self.last_reason,
        )

    def run_forever(self) -> None:
        """阻塞式守护循环，直到 :meth:`stop` 被调用或收到 KeyboardInterrupt。"""
        if self.log:
            self.log.info(
                "守护已启动：每 %d 秒检测一次，离线后 %d 秒复查，连续 %d 次离线则重新登录",
                self.interval,
                min(self.recheck_delay, self.interval),
                self.fail_threshold,
            )

        while not self._stop:
            try:
                outcome = self.check_and_recover()
            except Exception as exc:
                outcome = None
                if self.log:
                    self.log.exception("检测异常：%s", exc)

            if outcome is not None:
                if outcome.online is None:
                    if self.log:
                        self.log.warning("连接状态待确认：%s", outcome.reason)
                    self._sleep(self.next_delay())
                    continue
                if outcome.online:
                    if self._was_offline and self.log:
                        self.log.info("网络已恢复在线")
                else:
                    if self.log:
                        self.log.warning(
                            "检测到离线（%d/%d）：%s",
                            outcome.miss_count,
                            self.fail_threshold,
                            outcome.reason,
                        )
                    if outcome.login_attempted and outcome.result is not None:
                        res = outcome.result
                        if self.log:
                            if res.ok:
                                self.log.info("已重新登录：%s", res.msg)
                            elif res.status == "rate_limited":
                                self.log.warning("跳过本次登录：%s", res.msg)
                            else:
                                self.log.error("重新登录失败：%s", res.msg)
                self._was_offline = not outcome.online

            self._sleep(self.next_delay())

    def stop(self) -> None:
        self._stop = True

    def _sleep(self, seconds: int) -> None:
        """可中断的 sleep，保证 Ctrl+C 能及时退出。"""
        end = time.time() + seconds
        while not self._stop and time.time() < end:
            time.sleep(min(0.5, max(0.0, end - time.time())))
