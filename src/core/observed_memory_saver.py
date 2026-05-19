from __future__ import annotations

from collections.abc import Iterator
from typing import Any

from langchain_core.runnables import RunnableConfig
from langgraph.checkpoint.base import ChannelVersions, Checkpoint, CheckpointMetadata, CheckpointTuple
from langgraph.checkpoint.memory import InMemorySaver

from src.monitoring import observe_checkpoint_operation


class ObservedInMemorySaver(InMemorySaver):
    """带监控埋点的原始 InMemorySaver。"""

    def put(
        self,
        config: RunnableConfig,
        checkpoint: Checkpoint,
        metadata: CheckpointMetadata,
        new_versions: ChannelVersions,
    ) -> RunnableConfig:
        with observe_checkpoint_operation("write", False, backend="langgraph"):
            return super().put(config, checkpoint, metadata, new_versions)

    def get_tuple(self, config: RunnableConfig) -> CheckpointTuple | None:
        with observe_checkpoint_operation("read", False, backend="langgraph"):
            return super().get_tuple(config)

    def list(
        self,
        config: RunnableConfig | None,
        *,
        filter: dict[str, Any] | None = None,
        before: RunnableConfig | None = None,
        limit: int | None = None,
    ) -> Iterator[CheckpointTuple]:
        with observe_checkpoint_operation("list", False, backend="langgraph"):
            items = list(super().list(config, filter=filter, before=before, limit=limit))
        for item in items:
            yield item