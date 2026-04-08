"""
适配层 - 并发控制模块

提供按 thread_id 粒度的读写锁，保障多 Agent 并发访问时的一致性。

设计原则：
  - 读操作可并发，写操作独占
  - 按 thread_id 分桶加锁，减少全局竞争
  - 支持 context manager 用法
"""
from __future__ import annotations

import threading
from contextlib import contextmanager
from typing import Dict, Iterator


class _RWLock:
    """单个读写锁实现

    - 多读者可同时持有读锁
    - 写锁独占，阻塞所有读者和其他写者
    """

    def __init__(self) -> None:
        self._read_ready = threading.Condition(threading.Lock())
        self._readers: int = 0
        self._writers_waiting: int = 0
        self._writing: bool = False

    @contextmanager
    def read_lock(self) -> Iterator[None]:
        """获取读锁（共享）"""
        with self._read_ready:
            # 如果有写者在等，让写者优先（防止写者饥饿）
            while self._writing or self._writers_waiting > 0:
                self._read_ready.wait()
            self._readers += 1
        try:
            yield
        finally:
            with self._read_ready:
                self._readers -= 1
                if self._readers == 0:
                    self._read_ready.notify_all()

    @contextmanager
    def write_lock(self) -> Iterator[None]:
        """获取写锁（独占）"""
        with self._read_ready:
            self._writers_waiting += 1
            while self._writing or self._readers > 0:
                self._read_ready.wait()
            self._writers_waiting -= 1
            self._writing = True
        try:
            yield
        finally:
            with self._read_ready:
                self._writing = False
                self._read_ready.notify_all()


class ThreadSafeLockManager:
    """按 thread_id 分桶的读写锁管理器

    为每个 thread_id 维护一个独立的读写锁实例，
    不同 thread_id 之间完全无竞争。

    Example:
        >>> manager = ThreadSafeLockManager()
        >>> with manager.read("session-abc"):
        ...     data = load_checkpoint("session-abc")
        >>> with manager.write("session-abc"):
        ...     save_checkpoint("session-abc", data)
    """

    def __init__(self) -> None:
        self._global_lock = threading.Lock()
        self._locks: Dict[str, _RWLock] = {}

    def _get_lock(self, thread_id: str) -> _RWLock:
        """获取或创建 thread_id 对应的读写锁"""
        if thread_id not in self._locks:
            with self._global_lock:
                if thread_id not in self._locks:
                    self._locks[thread_id] = _RWLock()
        return self._locks[thread_id]

    @contextmanager
    def read(self, thread_id: str) -> Iterator[None]:
        """获取指定 thread_id 的读锁"""
        rw_lock = self._get_lock(thread_id)
        with rw_lock.read_lock():
            yield

    @contextmanager
    def write(self, thread_id: str) -> Iterator[None]:
        """获取指定 thread_id 的写锁"""
        rw_lock = self._get_lock(thread_id)
        with rw_lock.write_lock():
            yield

    def cleanup(self, thread_id: str) -> None:
        """清理不再使用的 thread_id 锁"""
        with self._global_lock:
            self._locks.pop(thread_id, None)
