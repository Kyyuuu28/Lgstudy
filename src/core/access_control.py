"""
适配层 - 权限控制模块

基于角色的访问控制 (RBAC)，限制 Agent 对 LangGraph Memory 的读写权限。

设计原则：
  - 每个 Agent 拥有角色 (role)，角色决定可访问的 thread_id 模式
  - 支持通配符匹配和精确匹配
  - 权限判定结果通过 SecurityLogger 记录审计日志
"""
from __future__ import annotations

import fnmatch
import threading
from dataclasses import dataclass, field
from enum import Enum
from typing import Any, Dict, List, Optional, Set


class Permission(Enum):
    """权限类型"""
    READ = "read"
    WRITE = "write"
    DELETE = "delete"


@dataclass
class RolePolicy:
    """角色权限策略

    Attributes:
        role: 角色名称
        allowed_thread_patterns: 允许访问的 thread_id 模式列表 (支持 fnmatch 通配符)
        permissions: 该角色拥有的权限集合
        description: 角色描述
    """
    role: str
    allowed_thread_patterns: List[str] = field(default_factory=lambda: ["*"])
    permissions: Set[Permission] = field(
        default_factory=lambda: {Permission.READ, Permission.WRITE}
    )
    description: str = ""


@dataclass
class AccessDecision:
    """访问判定结果"""
    allowed: bool
    actor_id: str
    role: str
    thread_id: str
    permission: Permission
    reason: str


class AccessController:
    """基于角色的访问控制器

    负责管理 Agent 角色分配和权限判定。

    Example:
        >>> controller = AccessController()
        >>> controller.register_role(RolePolicy(
        ...     role="log_collector",
        ...     allowed_thread_patterns=["session-*"],
        ...     permissions={Permission.READ, Permission.WRITE},
        ... ))
        >>> controller.assign_role("agent-lc-001", "log_collector")
        >>> decision = controller.check_access("agent-lc-001", "session-abc", Permission.WRITE)
        >>> assert decision.allowed
    """

    # 内置超级管理员角色
    ADMIN_ROLE = "admin"
    # 默认角色（未注册的 actor 使用）
    DEFAULT_ROLE = "default"

    def __init__(self, *, enable: bool = True) -> None:
        self._enabled = enable
        self._lock = threading.Lock()
        # role_name -> RolePolicy
        self._roles: Dict[str, RolePolicy] = {}
        # actor_id -> role_name
        self._actor_roles: Dict[str, str] = {}

        # 注册内置角色
        self._roles[self.ADMIN_ROLE] = RolePolicy(
            role=self.ADMIN_ROLE,
            allowed_thread_patterns=["*"],
            permissions={Permission.READ, Permission.WRITE, Permission.DELETE},
            description="超级管理员，拥有所有权限",
        )
        self._roles[self.DEFAULT_ROLE] = RolePolicy(
            role=self.DEFAULT_ROLE,
            allowed_thread_patterns=["*"],
            permissions={Permission.READ},
            description="默认只读角色",
        )

    @property
    def enabled(self) -> bool:
        return self._enabled

    def register_role(self, policy: RolePolicy) -> None:
        """注册角色策略"""
        with self._lock:
            self._roles[policy.role] = policy

    def assign_role(self, actor_id: str, role: str) -> None:
        """为 actor 分配角色"""
        with self._lock:
            if role not in self._roles:
                raise ValueError(f"角色 '{role}' 未注册")
            self._actor_roles[actor_id] = role

    def get_role(self, actor_id: str) -> str:
        """获取 actor 的角色名"""
        with self._lock:
            return self._actor_roles.get(actor_id, self.DEFAULT_ROLE)

    def check_access(
        self,
        actor_id: str,
        thread_id: str,
        permission: Permission,
    ) -> AccessDecision:
        """检查访问权限

        Args:
            actor_id: 操作者 ID（如 agent_id）
            thread_id: 目标 thread_id
            permission: 请求的权限类型

        Returns:
            AccessDecision 判定结果
        """
        if not self._enabled:
            return AccessDecision(
                allowed=True,
                actor_id=actor_id,
                role="[disabled]",
                thread_id=thread_id,
                permission=permission,
                reason="权限控制已禁用",
            )

        with self._lock:
            role_name = self._actor_roles.get(actor_id, self.DEFAULT_ROLE)
            policy = self._roles.get(role_name)

        if policy is None:
            return AccessDecision(
                allowed=False,
                actor_id=actor_id,
                role=role_name,
                thread_id=thread_id,
                permission=permission,
                reason=f"角色 '{role_name}' 策略不存在",
            )

        # 检查权限类型
        if permission not in policy.permissions:
            return AccessDecision(
                allowed=False,
                actor_id=actor_id,
                role=role_name,
                thread_id=thread_id,
                permission=permission,
                reason=f"角色 '{role_name}' 不具备 {permission.value} 权限",
            )

        # 检查 thread_id 模式
        thread_allowed = any(
            fnmatch.fnmatch(thread_id, pattern)
            for pattern in policy.allowed_thread_patterns
        )
        if not thread_allowed:
            return AccessDecision(
                allowed=False,
                actor_id=actor_id,
                role=role_name,
                thread_id=thread_id,
                permission=permission,
                reason=f"thread '{thread_id}' 不在角色 '{role_name}' 允许模式内",
            )

        return AccessDecision(
            allowed=True,
            actor_id=actor_id,
            role=role_name,
            thread_id=thread_id,
            permission=permission,
            reason="允许",
        )

    def list_roles(self) -> Dict[str, RolePolicy]:
        """列出所有已注册角色"""
        with self._lock:
            return dict(self._roles)

    def list_actor_roles(self) -> Dict[str, str]:
        """列出所有 actor 角色分配"""
        with self._lock:
            return dict(self._actor_roles)
