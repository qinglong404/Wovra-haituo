"""会话管线：锁文件、任务解析（编号/id）、模式解析、残留维护用量记账。

锁语义：O_EXCL 创建 + 陈旧锁恢复（pid 不存活即接管），防同一会话双开。
"""
import json
import os

from .. import task as task_module
from .. import ui
from ..agent import MODE_MANAGED
from ..task import Task

def _session_lock_path(task: Task):
    return task_module.TASKS_ROOT / task.id / ".lock"

def _process_alive(pid: int) -> bool:
    """跨平台探测进程是否存活（无法确认时保守视为存活）。

    Windows 不支持 os.kill(pid, 0)——直接报 WinError 87，只能走
    OpenProcess：打不开句柄且错误码为 ERROR_ACCESS_DENIED 说明
    进程存在但无权查询，同样算存活。
    """
    if pid <= 0:
        return False
    if os.name == "nt":
        import ctypes
        from ctypes import wintypes

        PROCESS_QUERY_LIMITED_INFORMATION = 0x1000
        STILL_ACTIVE = 259
        ERROR_ACCESS_DENIED = 5

        kernel32 = ctypes.WinDLL("kernel32", use_last_error=True)
        kernel32.OpenProcess.argtypes = [wintypes.DWORD, wintypes.BOOL, wintypes.DWORD]
        kernel32.OpenProcess.restype = wintypes.HANDLE
        kernel32.GetExitCodeProcess.argtypes = [wintypes.HANDLE, ctypes.POINTER(wintypes.DWORD)]
        kernel32.GetExitCodeProcess.restype = wintypes.BOOL
        kernel32.CloseHandle.argtypes = [wintypes.HANDLE]
        kernel32.CloseHandle.restype = wintypes.BOOL

        handle = kernel32.OpenProcess(PROCESS_QUERY_LIMITED_INFORMATION, False, pid)
        if not handle:
            return ctypes.get_last_error() == ERROR_ACCESS_DENIED
        try:
            exit_code = wintypes.DWORD()
            if kernel32.GetExitCodeProcess(handle, ctypes.byref(exit_code)):
                return exit_code.value == STILL_ACTIVE
            return True
        finally:
            kernel32.CloseHandle(handle)
    try:
        os.kill(pid, 0)
    except ProcessLookupError:
        return False
    except OSError:
        pass  # 进程存在但非本人所有（PermissionError）等，保守视为存活
    return True

def _acquire_session_lock(task: Task) -> None:
    """会话锁：同一会话同一时刻只允许一个进程操作（V2 单写者假设的显式防护）。

    用 O_CREAT|O_EXCL 原子创建锁文件（写内容不能用覆盖写——那永远
    不会报"已存在"，锁就形同虚设）；锁文件记录持有者 PID，
    持锁进程已死亡时视为陈旧锁并清除。
    """
    lock = _session_lock_path(task)
    for _ in range(2):
        try:
            fd = os.open(str(lock), os.O_CREAT | os.O_EXCL | os.O_WRONLY)
            os.write(fd, str(os.getpid()).encode())
            os.close(fd)
            return
        except FileExistsError:
            pass
        except OSError as error:
            # 降级为无锁**但仍要继续干活**（不能因为锁建不出来就罢工），
            # 关键是要**说出来**：这是唯一的跨进程写保护，静默消失意味着
            # "两个会话同时在写同一份 task.json"可能发生而无人察觉
            # （2026-09-24 外部评审查出——OneDrive/网络盘同步目录会命中这条）。
            task.record(
                "session",
                f"会话锁不可用，已降级为无锁：{type(error).__name__}: {error}"
                "（同一会话若被另一个进程同时打开，task.json 可能被互相覆盖）",
            )
            return
        pid = 0
        try:
            pid = int(lock.read_text(encoding="utf-8").strip() or 0)
        except Exception:  # noqa: BLE001
            pass
        # 探测持锁进程是否存活：已退出 = 陈旧锁，清除后重试；
        # 存活（含无权查询、无法排除存活的情形）= 拒绝
        if not _process_alive(pid):
            try:
                lock.unlink()  # 陈旧锁（持锁进程已退出）
                continue
            except OSError:
                pass
        else:
            raise SystemExit(
                ui.error(f"会话 {task.id} 正在另一个进程中使用（pid {pid}），请先关闭该会话。")
            )
    raise SystemExit(ui.error(f"会话 {task.id} 的锁无法获取。"))

def _release_session_lock(task: Task) -> None:
    try:
        _session_lock_path(task).unlink()
    except OSError:
        pass

def _all_tasks() -> list[dict]:
    """按更新时间倒序读出所有任务（与 list 的展示顺序一致）。

    编号就是这份倒序列表的下标——因此"最近更新的任务永远是 1"，
    编号会随任务活跃程度变化，完整 id 才是稳定标识。
    """
    root = task_module.TASKS_ROOT
    if not root.exists():
        return []
    tasks = []
    for directory in sorted(root.iterdir()):
        state_file = directory / "task.json"
        if not state_file.is_file():
            continue  # 跳过非任务目录
        tasks.append(json.loads(state_file.read_text(encoding="utf-8")))
    tasks.sort(key=lambda t: t["updated_at"], reverse=True)
    return tasks

def _resolve_task_id(ref: str) -> str:
    """把用户输入的编号（如 "1"）或完整任务 id 解析成任务 id。

    纯数字 → 按当前 list 顺序取第 N 个；其余按完整 id 处理。
    """
    if ref.isdigit():
        tasks = _all_tasks()
        index = int(ref)
        if not 1 <= index <= len(tasks):
            raise SystemExit(
                ui.error(f"编号 {index} 不存在，有效范围是 1~{len(tasks)}。用 `wovra list` 查看。")
            )
        return tasks[index - 1]["id"]
    return ref

def _load_task(ref: str) -> Task:
    """加载任务；不存在时给出友好报错而不是堆栈。"""
    task_id = _resolve_task_id(ref)
    if not (task_module.TASKS_ROOT / task_id / "task.json").exists():
        raise SystemExit(ui.error(f"任务不存在: {ref}（用 `wovra list` 查看现有任务）"))
    return Task.load(task_id)

def _resolve_mode(args_mode: str | None, task: Task) -> str:
    """模式解析：显式 --mode > 会话记录的 > 默认 managed。

    结果写回会话——baseline 会话恢复时自动沿用 baseline，实验数据
    不会因忘记带 --mode 而串味。"""
    mode = args_mode or task.mode or MODE_MANAGED
    if task.mode != mode:
        task.mode = mode
        task.save()
    return mode

def _resume_command(task: Task) -> str:
    """续用命令：baseline 会话带上 --mode，避免恢复时静默切回 managed。"""
    command = f"wovra chat {task.id}"
    if task.mode and task.mode != MODE_MANAGED:
        command += f" --mode {task.mode}"
    return command

def maintenance_usage_detail(leftover: dict) -> str:
    """维护账本 → 落账行的数字段（两个前端共用一份口径）。

    **行的形态是给消费者的**（2026-09-24，外部评审查出）：`serve.parse_usage_row`
    在缺 `prompt=` 时**直接返回 None**（把行当成不可解析的垃圾丢掉），`_USAGE_KEYS`
    又只累加 prompt/cached/miss/completion。CLI 原先只写
    `organization=1200 compaction=340`——`/stats` 一条都读不到，**维护成本在网页上
    永远是死账**。这里统一按 token 类别摊开，并保留各用途明细供人看。
    """
    used = {
        purpose: {k: int(v or 0) for k, v in (bucket or {}).items()
                  if k in ("prompt", "cached", "miss", "completion")}
        for purpose, bucket in (leftover or {}).items()
        if isinstance(bucket, dict)
    }
    if not any(any(b.values()) for b in used.values()):
        return ""
    total = {k: sum(b.get(k, 0) for b in used.values())
             for k in ("prompt", "cached", "miss", "completion")}
    # **命中要写出来**（2026-09-24，外部评审查出）：原先只写 prompt/completion，
    # 于是 `serve.parse_usage_row` 算出的 `cached=0` → 等效输入 = 全额 prompt。
    # 而维护是缓存命中最多的那一路（骑在工作对话的前缀上），实测 split 一次
    # 5000 prompt / 4500 命中会被算成 5000 而真实是 590——**夸大 8.5 倍**。
    # 命中数由账本给（`_maint_usage` 现在带 `cached`）；未命中 = prompt − cached。
    miss = max(0, total["prompt"] - total["cached"])
    detail = " ".join(
        f"{name}={b.get('prompt', 0):,}+{b.get('completion', 0):,}"
        for name, b in used.items() if any(b.values())
    )
    # 命中段按 `serve._USAGE_HIT`/`_USAGE_MISS` 认的**中文格式**写，否则解析不出来
    cache_txt = (
        f" 缓存命中 {total['cached']:,} tok 未命中 {miss:,} tok"
        if total["prompt"] else ""
    )
    return (f"prompt={total['prompt']:,} cached={total['cached']:,} "
            f"miss={miss:,} completion={total['completion']:,} "
            f"total={total['prompt'] + total['completion']:,}"
            f"{cache_txt}（维护明细 {detail}）")


def revive_failed_round(agent) -> bool:
    """把末轮的 `failed` 转回 `open`，好让续跑能用；返回是否转过。

    **为什么要抽出来**（2026-09-24，外部评审查出两个前端分叉）：轮因异常
    （ReadTimeout/断网等）收成 `failed` 时，**事件与花费都在、只缺一个最终回答**
    ——用户点「继续」就是要接着干。serve 侧 2026-09-21 就修了这条，CLI 的 `\\c`
    一直只认 `""`/`open`：**同一份磁盘状态，网页给"▶ 续跑"、CLI 说"没有可继续的
    开放轮"**，用户只能另起一轮、丢掉原轮上下文。

    现在两侧共用这一份实现（原先各写一段，正是它们漂移的原因）。
    转法是：`end_state` 改回 `open`，`fail_reason` **留着当痕迹**，轮内事件一字
    不动——`resume()` 只认 open 轮，故必须先转。落盘失败不上抛（不该挡住续跑）。
    """
    rounds = getattr(agent, "rounds", None) or []
    last_round = rounds[-1] if rounds else None
    if not isinstance(last_round, dict):
        return False
    if str(last_round.get("end_state") or "") != "failed":
        return False
    last_round["end_state"] = "open"
    task = getattr(agent, "task", None)
    if task is not None:
        try:
            task.record(
                "resume",
                f"R{last_round.get('seq')} 由失败态转为可续跑"
                f"（原失败原因：{str(last_round.get('fail_reason') or '')[:120]}）",
            )
        except Exception:  # noqa: BLE001——留痕失败不该挡住续跑
            pass
    try:
        agent._persist_rounds()
    except Exception:  # noqa: BLE001——落盘失败不该挡住续跑
        pass
    return True


def has_open_round(agent) -> bool:
    """末轮是否可续跑（`""` 或 `open`）。两个前端的续跑前置条件共用这一条。"""
    rounds = getattr(agent, "rounds", None) or []
    if not rounds:
        return False
    return str(rounds[-1].get("end_state") or "") in ("", "open")


def _record_leftover_maintenance(agent, task, note: str) -> None:
    """收尾期完成的整理/压缩成本补记。

    最后一次 usage 记账发生在最终回答时刻，之后的维护调用（异步整理、
    收尾补整理）不补记就会漏掉——管理机制自身也要被完整审计。
    """
    leftover = agent.drain_maintenance_usage()
    # 遍历全部维护用途（2026-09-24 修，外部评审查出）：原先只判 organization /
    # compaction，**split 与 note 的收尾残留会被直接丢弃**——而 split 是全量材料
    # 重发、维护里最贵的一笔。
    detail = maintenance_usage_detail(leftover)
    if detail:
        # **轮号写进行里**（与 serve 同口径）：`round_usage_map` 的口径①认 `round=n`，
        # 没轮号的只能靠开轮时刻分桶——补记发生在轮收尾之后，分桶容易并进下一轮。
        seq = int(getattr(agent, "turn_count", 0) or 0)
        task.record("usage", f"[{agent.context_mode}] round={seq} {detail}（{note}）")
        task.save()

def _child_summaries(parent_id: str) -> list[dict]:
    """子任务摘要（委托给 task.find_children，供 report/\\sub 共用）。"""
    return task_module.find_children(parent_id)
