"""原子落盘与按路径串行——**同一个坑踩过三次，收拢到一处**。

背景（2026-09-24，外部评审查出）：`providers.save` 与 `envfile.set_values` 都用
**固定临时名**（`path.name + ".tmp"`）写盘。两个写者同时进来时：A 开 tmp 写、B 又开
同一个 tmp 写（`O_TRUNC` 把 A 的内容截掉）、两边先后 `os.replace` ——轻则一方报
`PermissionError`（Windows 上 src 被另一句柄持有），重则**一方的内容整个丢掉**。
实测 4 线程各 30 次 `upsert`：54 次报"成功"，**只有 22 条落盘、丢 32 条**，另 66 次
PermissionError。

`task.py` 早就解决了这件事（唯一 tmp 名 + 按 id 串行 + 退避重试），但那套没被搬到
另外两处——**同一个坑的第三次出现**。这里收成一份共用实现，三处都走它。

两个 API：
* `write_atomic(path, data, mode=None)` —— 唯一 tmp → 写 → fsync → `os.replace`
  （失败退避重试，半截文件清理掉）；
* `path_lock(path)` —— 按路径串行（"读-改-写"那种更新必须持它，否则并发下会
  **静默丢更新**：两边各读到旧值、各写回自己那份，后写的盖掉先写的）。
"""

from __future__ import annotations

import itertools
import os
import threading
import time
from pathlib import Path

# 唯一 tmp 名用的序号（同进程内并发也不撞）+ 按路径的锁表
_TMP_SEQ = itertools.count(1)
_LOCKS: dict[str, threading.RLock] = {}
_LOCKS_GUARD = threading.Lock()


def path_lock(path) -> threading.RLock:
    """按路径复用的可重入锁（`with path_lock(p):` 包住读-改-写）。"""
    key = str(path)
    with _LOCKS_GUARD:
        lock = _LOCKS.get(key)
        if lock is None:
            lock = threading.RLock()
            _LOCKS[key] = lock
        return lock


def _attempts() -> int:
    try:
        return max(1, int(float(os.environ.get("WOVRA_SAVE_ATTEMPTS") or 6)))
    except ValueError:
        return 6


def _backoff() -> float:
    try:
        return max(0.001, float(os.environ.get("WOVRA_SAVE_BACKOFF") or 0.05))
    except ValueError:
        return 0.05


def write_atomic(path, data, mode: int | None = None) -> None:
    """把 `data`（bytes 或 str）原子写到 `path`。

    * **唯一 tmp 名**（pid + 线程 id + 序号）：两个写者不会互相截断；
    * `os.replace` 失败**只重试 `PermissionError`**（Windows 上杀软/索引器持有句柄是
      短暂的）；其它 OSError 直接上抛——那是真问题，重试只是拖时间；
    * 任何失败都把半截 tmp 清掉，不留垃圾。
    """
    target = Path(path)
    target.parent.mkdir(parents=True, exist_ok=True)
    blob = data.encode("utf-8") if isinstance(data, str) else bytes(data)
    if mode is None:
        try:
            mode = target.stat().st_mode & 0o777
        except OSError:
            mode = 0o600
    tmp = target.with_name(
        f"{target.name}.{os.getpid()}.{threading.get_ident()}.{next(_TMP_SEQ)}.tmp"
    )
    try:
        fd = os.open(str(tmp), os.O_WRONLY | os.O_CREAT | os.O_EXCL, mode)
        try:
            os.write(fd, blob)
            os.fsync(fd)
        finally:
            os.close(fd)
        delay = _backoff()
        for attempt in range(1, _attempts() + 1):
            try:
                os.replace(str(tmp), str(target))
                break
            except PermissionError:
                if attempt >= _attempts():
                    raise
                time.sleep(delay)
                delay *= 2
    except BaseException:
        try:
            tmp.unlink()
        except OSError:
            pass
        raise
    # 权限（POSIX 上生效；Windows 上近乎 no-op，但调用方期望 600 的文件别更宽）
    try:
        os.chmod(target, mode)
    except OSError:
        pass
