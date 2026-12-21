"""Logs the backend's memory, so what pushed it towards an out-of-memory kill is in the logs.

Every 30 s the process RSS is read from /proc. A jump is logged with the
scheduled tasks and requests running at that moment; every 10 min a status
line is logged. Near the container's memory limit the largest data layers and
an object census by type are logged too, at most every 30 min, because the
census walks every live object.
"""

from __future__ import annotations

import collections
import contextlib
import functools
import gc
import itertools
import logging
import sys
import traceback
import threading
import time

logger = logging.getLogger(__name__)

_INTERVAL_S = 30
_STATUS_EVERY_S = 300
_CENSUS_EVERY_S = 1800
_JUMP_MB = 80  # a rise within one interval worth naming the running work for
_TASK_JUMP_MB = 150  # a rise across one task worth logging on its own
_NEAR_LIMIT = 0.8

_active: dict[int, tuple[str, float]] = {}
_active_lock = threading.Lock()
_keys = itertools.count()
# CPU seconds each named task used since the last status line (its own thread only).
_cpu: collections.Counter = collections.Counter()
_runs: collections.Counter = collections.Counter()
_started = False


def rss_mb() -> float:
    try:
        with open("/proc/self/status") as fh:
            for line in fh:
                if line.startswith("VmRSS:"):
                    return int(line.split()[1]) / 1024
    except OSError:
        pass
    return 0.0


_proc_cpu_last = 0.0


def _proc_cpu_delta() -> float:
    """CPU seconds the whole process used since the previous call."""
    global _proc_cpu_last
    now = time.process_time()
    delta, _proc_cpu_last = now - _proc_cpu_last, now
    return delta


def _limit_mb() -> float | None:
    for path in ("/sys/fs/cgroup/memory.max", "/sys/fs/cgroup/memory/memory.limit_in_bytes"):
        try:
            raw = open(path).read().strip()
        except OSError:
            continue
        if raw.isdigit() and int(raw) < 1 << 60:
            return int(raw) / 1024 / 1024
    return None


@contextlib.contextmanager
def track(name: str):
    """Mark work as running, so a memory jump names it; log a large rise across it."""
    key = next(_keys)
    before = rss_mb()
    cpu_before = time.thread_time()
    with _active_lock:
        _active[key] = (name, time.monotonic())
    try:
        yield
    finally:
        cpu = time.thread_time() - cpu_before
        with _active_lock:
            _active.pop(key, None)
            _cpu[name] += cpu
            _runs[name] += 1
        rise = rss_mb() - before
        if rise >= _TASK_JUMP_MB:
            logger.warning("memory: rss rose %.0f MB while %s ran (other work may share it)", rise, name)


def tracked(name: str, func):
    """`func` wrapped in track(name), for executor.submit()."""

    @functools.wraps(func)
    def run(*args, **kwargs):
        with track(name):
            return func(*args, **kwargs)

    return run


def _running() -> str:
    now = time.monotonic()
    with _active_lock:
        items = sorted(_active.values(), key=lambda item: item[1])
    return ", ".join(f"{name} ({now - start:.0f}s)" for name, start in items) or "nothing tracked"


def _take_cpu(top: int = 10) -> str:
    with _active_lock:
        items = _cpu.most_common(top)
        runs = dict(_runs)
        total = sum(_cpu.values())
        _cpu.clear()
        _runs.clear()
    listed = ", ".join(f"{name}={sec:.0f}s/{runs.get(name, 0)}x" for name, sec in items)
    return f"tasks used {total:.0f} CPU s: {listed}"


def _layer_sizes(top: int = 12) -> str:
    try:
        from services.fetchers._store import _data_lock, latest_data

        with _data_lock:
            sizes = [(len(v), k) for k, v in latest_data.items() if isinstance(v, (list, dict))]
    except Exception as exc:  # diagnostics must never break the backend
        return f"unavailable ({exc})"
    sizes.sort(reverse=True)
    return ", ".join(f"{k}={n}" for n, k in sizes[:top])


def _extra_counts() -> str:
    parts = []
    try:
        from routers import ai_intel

        parts.append(f"timemachine_snapshots={len(ai_intel._snapshots)}")
    except Exception:
        pass
    parts.append(f"threads={threading.active_count()}")
    return ", ".join(parts)


def _census(top: int = 15) -> str:
    counts = collections.Counter(type(o).__name__ for o in gc.get_objects())
    return ", ".join(f"{name}={n}" for name, n in counts.most_common(top))


def _loop() -> None:
    limit = _limit_mb()
    last = rss_mb()
    last_status = 0.0
    last_census = 0.0
    while True:
        time.sleep(_INTERVAL_S)
        try:
            now = time.monotonic()
            rss = rss_mb()
            rise = rss - last
            last = rss
            share = f" of {limit:.0f} MB" if limit else ""
            if rise >= _JUMP_MB:
                logger.warning("memory: rss %.0f MB%s, +%.0f MB in %ds; running: %s",
                               rss, share, rise, _INTERVAL_S, _running())
            elif now - last_status >= _STATUS_EVERY_S:
                logger.info("memory: rss %.0f MB%s; %s; running: %s", rss, share, _extra_counts(), _running())
                logger.info("cpu: process %.0f s in %.0f s; %s", _proc_cpu_delta(), now - last_status if last_status else 0, _take_cpu())
            else:
                continue
            last_status = now
            if limit and rss >= _NEAR_LIMIT * limit and now - last_census >= _CENSUS_EVERY_S:
                last_census = now
                logger.warning("memory near limit: layers %s; %s", _layer_sizes(), _extra_counts())
                logger.warning("memory near limit: objects %s", _census())
        except Exception:
            logger.exception("memory watch failed")


def start() -> None:
    global _started
    if _started:
        return
    _started = True
    threading.Thread(target=_loop, name="mem-watch", daemon=True).start()


# --- event-loop stall watch -------------------------------------------------

_LOOP_STALL_S = 3.0
_STACK_EVERY_S = 60.0
_loop_beat = 0.0
_loop_thread_id: int | None = None


async def _beat() -> None:
    import asyncio

    global _loop_beat, _loop_thread_id
    _loop_thread_id = threading.get_ident()
    while True:
        _loop_beat = time.monotonic()
        await asyncio.sleep(0.5)


def _stall_loop() -> None:
    last_dump = 0.0
    while True:
        time.sleep(1.0)
        try:
            if not _loop_beat or _loop_thread_id is None:
                continue
            stalled = time.monotonic() - _loop_beat
            if stalled < _LOOP_STALL_S or time.monotonic() - last_dump < _STACK_EVERY_S:
                continue
            frame = sys._current_frames().get(_loop_thread_id)
            if frame is None:
                continue
            last_dump = time.monotonic()
            stack = "".join(traceback.format_stack(frame)[-25:])
            logger.warning("event loop stalled %.1fs; running: %s; loop stack:\n%s", stalled, _running(), stack)
        except Exception:
            logger.exception("event loop watch failed")


def start_loop_watch() -> None:
    """Call from inside the running event loop: logs the loop's stack when it stalls."""
    import asyncio

    asyncio.get_running_loop().create_task(_beat())
    threading.Thread(target=_stall_loop, name="loop-watch", daemon=True).start()
