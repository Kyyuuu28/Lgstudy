"""
防篡改机制 - 日志记录器

记录所有篡改检测事件，支持多种输出目标。
"""
import json
import logging
import uuid
import traceback
from pathlib import Path
from datetime import datetime
from typing import Optional, Callable, List, Dict, Any
from threading import Lock

from .types import TamperEvent


class TamperLogger:
    """篡改事件日志记录器
    
    支持的输出目标：
    1. 文件（JSONL格式）
    2. 标准日志（logging模块）
    3. 自定义回调函数
    
    线程安全：是
    
    Example:
        >>> logger = TamperLogger("logs/tamper.jsonl")
        >>> event = TamperEvent(
        ...     event_id="evt_123",
        ...     timestamp="2026-03-09T12:00:00",
        ...     data_key="messages",
        ...     expected_hash="abc...",
        ...     actual_hash="def..."
        ... )
        >>> logger.log(event)
    """
    
    def __init__(
        self,
        log_path: Optional[str] = None,
        enable_console: bool = True,
        callbacks: Optional[List[Callable[[TamperEvent], None]]] = None,
        max_log_size_mb: int = 100,
        rotate_count: int = 5
    ):
        """
        Args:
            log_path: 日志文件路径（JSONL格式），None表示不写入文件
            enable_console: 是否输出到控制台
            callbacks: 自定义回调函数列表
            max_log_size_mb: 单个日志文件最大大小（MB）
            rotate_count: 日志轮转保留数量
        """
        self.log_path = Path(log_path) if log_path else None
        self.enable_console = enable_console
        self.callbacks = callbacks or []
        self.max_log_size_mb = max_log_size_mb
        self.rotate_count = rotate_count
        
        self._lock = Lock()
        self._event_count = 0
        
        # 初始化日志目录
        if self.log_path:
            self.log_path.parent.mkdir(parents=True, exist_ok=True)
        
        # 配置标准日志
        self._setup_logging()
    
    def _setup_logging(self):
        """配置标准日志模块"""
        self.logger = logging.getLogger("tamper_proof")
        self.logger.setLevel(logging.WARNING)
        
        if not self.logger.handlers and self.enable_console:
            handler = logging.StreamHandler()
            handler.setLevel(logging.WARNING)
            formatter = logging.Formatter(
                '%(asctime)s - %(name)s - %(levelname)s - %(message)s'
            )
            handler.setFormatter(formatter)
            self.logger.addHandler(handler)
    
    def log(self, event: TamperEvent, include_stack: bool = True) -> None:
        """
        记录篡改事件
        
        Args:
            event: 篡改事件对象
            include_stack: 是否包含调用栈
        """
        with self._lock:
            self._event_count += 1
            
            # 构建日志记录
            log_record = self._build_log_record(event, include_stack)
            
            # 输出到文件
            if self.log_path:
                self._write_to_file(log_record)
            
            # 输出到控制台
            if self.enable_console:
                self._write_to_console(event, log_record)
            
            # 执行回调
            for callback in self.callbacks:
                try:
                    callback(event)
                except Exception as e:
                    self.logger.error(f"篡改事件回调执行失败: {e}")
    
    def _build_log_record(
        self,
        event: TamperEvent,
        include_stack: bool
    ) -> Dict[str, Any]:
        """构建完整的日志记录"""
        record = {
            "timestamp": datetime.now().isoformat(),
            "level": "CRITICAL" if event.severity == "critical" else "WARNING",
            "event_type": "TAMPER_DETECTED",
            "event_id": event.event_id,
            "data": {
                "data_key": event.data_key,
                "expected_hash": event.expected_hash,
                "actual_hash": event.actual_hash,
                "hash_algorithm": "SHA-256",
                "context": event.context,
            }
        }
        
        if include_stack:
            record["stack_trace"] = traceback.format_stack()
        
        return record
    
    def _write_to_file(self, log_record: Dict[str, Any]) -> None:
        """写入JSONL文件"""
        # 检查是否需要轮转
        self._check_rotation()
        
        try:
            with open(self.log_path, 'a', encoding='utf-8') as f:
                json_line = json.dumps(log_record, ensure_ascii=False)
                f.write(json_line + '\n')
        except Exception as e:
            self.logger.error(f"写入篡改日志文件失败: {e}")
    
    def _write_to_console(
        self,
        event: TamperEvent,
        log_record: Dict[str, Any]
    ) -> None:
        """输出到控制台"""
        level = logging.CRITICAL if event.severity == "critical" else logging.WARNING
        
        message = (
            f"\n{'='*60}\n"
            f"🚨 篡改检测事件\n"
            f"{'='*60}\n"
            f"  事件ID:     {event.event_id}\n"
            f"  数据键:     {event.data_key}\n"
            f"  预期哈希:   {event.expected_hash[:32]}...\n"
            f"  实际哈希:   {event.actual_hash[:32]}...\n"
            f"  严重程度:   {event.severity.upper()}\n"
            f"  检测时间:   {event.timestamp}\n"
            f"{'='*60}"
        )
        
        self.logger.log(level, message)
    
    def _check_rotation(self) -> None:
        """检查并执行日志轮转"""
        if not self.log_path or not self.log_path.exists():
            return
        
        # 检查文件大小
        size_mb = self.log_path.stat().st_size / (1024 * 1024)
        
        if size_mb >= self.max_log_size_mb:
            self._rotate_logs()
    
    def _rotate_logs(self) -> None:
        """执行日志轮转"""
        # 移动现有轮转日志
        for i in range(self.rotate_count - 1, 0, -1):
            old_path = self.log_path.with_suffix(f'.jsonl.{i}')
            new_path = self.log_path.with_suffix(f'.jsonl.{i + 1}')
            if old_path.exists():
                if i + 1 >= self.rotate_count:
                    old_path.unlink()  # 删除最旧的
                else:
                    old_path.rename(new_path)
        
        # 当前日志变为.1
        if self.log_path.exists():
            self.log_path.rename(self.log_path.with_suffix('.jsonl.1'))
    
    def create_event(
        self,
        data_key: str,
        expected_hash: str,
        actual_hash: str,
        severity: str = "critical",
        context: Optional[Dict[str, Any]] = None
    ) -> TamperEvent:
        """
        便捷方法：创建篡改事件
        
        Args:
            data_key: 数据键
            expected_hash: 预期哈希
            actual_hash: 实际哈希
            severity: 严重程度
            context: 上下文信息
            
        Returns:
            TamperEvent实例
        """
        return TamperEvent(
            event_id=f"evt_{uuid.uuid4().hex[:12]}",
            timestamp=datetime.now().isoformat(),
            data_key=data_key,
            expected_hash=expected_hash,
            actual_hash=actual_hash,
            severity=severity,
            context=context or {}
        )
    
    def log_tampering(
        self,
        data_key: str,
        expected_hash: str,
        actual_hash: str,
        severity: str = "critical",
        context: Optional[Dict[str, Any]] = None
    ) -> TamperEvent:
        """
        便捷方法：创建并记录篡改事件
        
        Returns:
            创建的TamperEvent实例
        """
        event = self.create_event(
            data_key=data_key,
            expected_hash=expected_hash,
            actual_hash=actual_hash,
            severity=severity,
            context=context
        )
        self.log(event)
        return event
    
    def get_event_count(self) -> int:
        """获取已记录的事件数量"""
        return self._event_count
    
    def get_recent_events(self, count: int = 10) -> List[Dict[str, Any]]:
        """
        获取最近的事件记录
        
        Args:
            count: 返回的事件数量
            
        Returns:
            事件列表（从日志文件读取）
        """
        if not self.log_path or not self.log_path.exists():
            return []
        
        events = []
        try:
            with open(self.log_path, 'r', encoding='utf-8') as f:
                lines = f.readlines()
                for line in lines[-count:]:
                    try:
                        events.append(json.loads(line.strip()))
                    except json.JSONDecodeError:
                        continue
        except Exception:
            pass
        
        return events


# 默认日志记录器实例
_default_logger: Optional[TamperLogger] = None


def get_default_logger() -> TamperLogger:
    """获取默认日志记录器"""
    global _default_logger
    if _default_logger is None:
        _default_logger = TamperLogger(
            log_path="logs/tamper_events.jsonl",
            enable_console=True
        )
    return _default_logger


def set_default_logger(logger: TamperLogger) -> None:
    """设置默认日志记录器"""
    global _default_logger
    _default_logger = logger
