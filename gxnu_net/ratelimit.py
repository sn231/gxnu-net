"""登录频率限制，避免连续失败触发网关的暴力破解锁定。

GXNU 网关实测：短时间内多次登录失败会返回 ``user lock ... 600 s``，
直接锁定账号 10 分钟。因此这里做两层保护：

* ``min_interval`` —— 两次登录之间的最小间隔，防止循环里疯狂重试。
* ``max_attempts`` —— 一个时间窗口内最多允许的登录次数，超了就暂停。

可选 ``state_path`` 会把时间戳持久化到本机 JSON 文件（不含任何账号密码），
这样 CLI 单次调用或程序重启后也不会绕过已有冷却。
"""

from __future__ import annotations

import json
import os
import tempfile
import time
from typing import Optional


class RateLimiter:
    """简单的滑动窗口限流器 + 显式冷却期。"""

    def __init__(
        self,
        min_interval: float = 30.0,
        max_attempts: int = 3,
        window: float = 300.0,
        state_path: Optional[str] = None,
    ) -> None:
        self.min_interval = min_interval
        self.max_attempts = max_attempts
        self.window = window
        self.state_path = state_path or ""
        self._last: float = 0.0
        self._history: list[float] = []
        self._cooldown_until: float = 0.0
        self._load()

    # ------------------------------------------------------------------ #
    def _prune(self, now: float) -> None:
        cutoff = now - self.window
        self._history = [t for t in self._history if t > cutoff]

    def wait_time(self, now: Optional[float] = None) -> float:
        """距离「允许下一次登录」还需要等待的秒数，0 表示可以立即登录。"""
        now = time.time() if now is None else now
        self._prune(now)

        if self._cooldown_until > now:
            return self._cooldown_until - now
        if len(self._history) >= self.max_attempts:
            # 窗口内次数用尽，等到最老的一次滑出窗口
            return max(0.0, self._history[0] + self.window - now)
        return max(0.0, self._last + self.min_interval - now)

    def acquire(self, wait: bool = False) -> bool:
        """尝试获取一次登录许可。

        :param wait: 为 True 时阻塞等待到可登录为止。
        :return: 是否获得许可；``wait=False`` 且需要等待时返回 False。
        """
        delay = self.wait_time()
        if delay <= 0:
            now = time.time()
            self._last = now
            self._history.append(now)
            self._save()
            return True
        if wait:
            time.sleep(delay)
            return self.acquire(wait=False)
        return False

    def penalize(self, seconds: float) -> None:
        """登录失败后额外冷却（例如密码错误时加大间隔）。

        冷却期是精确的 ``seconds`` 秒，不会与最小间隔叠加。
        """
        if seconds <= 0:
            return
        self._cooldown_until = max(self._cooldown_until, time.time() + seconds)
        self._save()

    def cooldown_remaining(self, now: Optional[float] = None) -> float:
        now = time.time() if now is None else now
        return max(0.0, self._cooldown_until - now)

    # ------------------------------------------------------------------ #
    def _load(self) -> None:
        if not self.state_path:
            return
        try:
            with open(self.state_path, "r", encoding="utf-8") as fh:
                data = json.load(fh)
            if not isinstance(data, dict):
                return
            last = float(data.get("last", 0.0))
            history = [float(t) for t in data.get("history", []) if isinstance(t, (int, float))]
            cooldown = float(data.get("cooldown_until", 0.0))
        except (OSError, ValueError, TypeError):
            return
        now = time.time()
        self._last = last
        self._history = [t for t in history if t > now - self.window]
        self._cooldown_until = cooldown if cooldown > now else 0.0

    def _save(self) -> None:
        if not self.state_path:
            return
        directory = os.path.dirname(os.path.abspath(self.state_path))
        try:
            os.makedirs(directory, exist_ok=True)
            payload = {
                "version": 1,
                "last": self._last,
                "history": self._history[-max(self.max_attempts, 1):],
                "cooldown_until": self._cooldown_until,
            }
            fd, tmp = tempfile.mkstemp(prefix=".gxnu-state-", suffix=".tmp", dir=directory, text=True)
            try:
                with os.fdopen(fd, "w", encoding="utf-8") as fh:
                    json.dump(payload, fh)
                os.replace(tmp, self.state_path)
            except Exception:
                try:
                    os.unlink(tmp)
                except OSError:
                    pass
        except OSError:
            # 状态文件写不进去不应该阻止登录，最多失去跨进程保护。
            pass
