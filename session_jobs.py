"""后台多会话任务管理器：支持多会话并发运行、按会话隔离状态与精确取消。"""

from __future__ import annotations

from dataclasses import dataclass, field
import threading
import time
import traceback
from typing import Any, Callable


@dataclass
class SessionJob:
    """单个会话的后台生成状态快照与取消控制句柄。"""

    session_id: str
    messages: list[dict[str, Any]] = field(default_factory=list)
    running: bool = False
    version: int = 0
    updated_at: float = field(default_factory=time.time)
    cancel_event: threading.Event = field(default_factory=threading.Event)
    active_stream: Any = None


class SessionJobManager:
    """管理所有会话的后台运行线程，确保切会话、新开会话与并发回复互不串台。"""

    def __init__(self) -> None:
        self._lock = threading.Lock()
        self._jobs: dict[str, SessionJob] = {}
        self._global_version: int = 0

    def start_job(
        self,
        session_id: str,
        initial_messages: list[dict[str, Any]],
        worker_fn: Callable[[SessionJob], None],
    ) -> SessionJob:
        """为指定会话启动后台执行线程；若同会话已有运行中任务则先取消。"""
        self.cancel_job(session_id)
        job = SessionJob(
            session_id=session_id,
            messages=list(initial_messages),
            running=True,
            version=1,
            updated_at=time.time(),
        )
        with self._lock:
            self._jobs[session_id] = job
            self._global_version += 1

        def _runner() -> None:
            try:
                worker_fn(job)
            except Exception as error:
                print(
                    f"[SessionJob {session_id}] 后台任务异常: {type(error).__name__}: {error}",
                    flush=True,
                )
                traceback.print_exc()
                self.append_error_message(
                    job, f"后台处理异常（{type(error).__name__}），请重试。"
                )
            finally:
                self.finish_job(job)

        thread = threading.Thread(
            target=_runner,
            name=f"cd-session-{session_id[:8]}",
            daemon=True,
        )
        thread.start()
        return job

    def register_stream(self, job: SessionJob, stream: Any) -> None:
        """登记当前会话正在消费的模型流，以便取消时立即关闭上游连接。"""
        with self._lock:
            job.active_stream = stream
        if job.cancel_event.is_set() and stream is not None and hasattr(stream, "close"):
            try:
                stream.close()
            except Exception:
                pass

    def clear_stream(self, job: SessionJob, stream: Any) -> None:
        """流结束时清理流引用。"""
        with self._lock:
            if job.active_stream is stream:
                job.active_stream = None

    def update_messages(self, job: SessionJob, messages: list[dict[str, Any]]) -> bool:
        """更新后台任务的最新消息列表；若任务已取消或被新任务取代则返回 False。"""
        with self._lock:
            if self._jobs.get(job.session_id) is not job or job.cancel_event.is_set():
                return False
            job.messages = list(messages)
            job.version += 1
            job.updated_at = time.time()
            self._global_version += 1
            return True

    def append_error_message(self, job: SessionJob, error_text: str) -> None:
        """在未捕获异常时将错误文案写入当前会话末尾，避免页面停留在处理中。"""
        with self._lock:
            if self._jobs.get(job.session_id) is not job:
                return
            updated = list(job.messages)
            if updated and updated[-1].get("role") == "assistant" and not (
                (updated[-1].get("metadata") or {}).get("title")
            ):
                updated[-1] = {"role": "assistant", "content": error_text}
            else:
                updated.append({"role": "assistant", "content": error_text})
            job.messages = updated
            job.version += 1
            job.updated_at = time.time()
            self._global_version += 1

    def finish_job(self, job: SessionJob) -> None:
        """标记会话后台任务结束并收敛未完成的思考气泡状态。"""
        with self._lock:
            if self._jobs.get(job.session_id) is not job:
                return
            job.messages = _finalize_pending_thinking(job.messages)
            job.running = False
            job.active_stream = None
            job.version += 1
            job.updated_at = time.time()
            self._global_version += 1

    def cancel_job(self, session_id: str) -> SessionJob | None:
        """精确取消指定会话的后台任务并立即关闭其活跃流，不影响其他会话。"""
        stream_to_close = None
        with self._lock:
            job = self._jobs.get(session_id)
            if job is None:
                return None
            job.cancel_event.set()
            stream_to_close = job.active_stream
            job.active_stream = None
            job.messages = _finalize_pending_thinking(job.messages)
            if job.running:
                job.running = False
                job.version += 1
                job.updated_at = time.time()
                self._global_version += 1
        if stream_to_close is not None and hasattr(stream_to_close, "close"):
            try:
                stream_to_close.close()
            except Exception:
                pass
        return job

    def remove_job(self, session_id: str) -> None:
        """取消并移除指定会话的内存状态（用于清除当前会话记录）。"""
        self.cancel_job(session_id)
        with self._lock:
            if session_id in self._jobs:
                del self._jobs[session_id]
                self._global_version += 1

    def get_snapshot(self, session_id: str) -> tuple[list[dict[str, Any]], bool, int] | None:
        """获取指定会话的 (messages, running, version) 快照。"""
        with self._lock:
            job = self._jobs.get(session_id)
            if job is None:
                return None
            return list(job.messages), job.running, job.version

    def get_global_sync(self, last_global_version: int) -> tuple[int, dict[str, Any]] | None:
        """当任一后台会话有新进展时，返回最新全局版本号与所有会话同步载荷。"""
        with self._lock:
            if self._global_version == last_global_version:
                return None
            running_ids = [sid for sid, job in self._jobs.items() if job.running]
            snapshots = [
                {
                    "id": sid,
                    "running": job.running,
                    "updatedAt": int(job.updated_at * 1000),
                    "messages": list(job.messages),
                }
                for sid, job in self._jobs.items()
                if job.messages
            ]
            return self._global_version, {
                "runningIds": running_ids,
                "snapshots": snapshots,
            }


def _finalize_pending_thinking(messages: list[dict[str, Any]]) -> list[dict[str, Any]]:
    """将思考中状态和标题统一收敛为已完成（done / 思考过程）。"""
    updated = []
    for message in messages:
        item = dict(message)
        metadata = dict(item.get("metadata") or {})
        changed = False
        if metadata.get("status") == "pending":
            metadata["status"] = "done"
            changed = True
        if metadata.get("title") == "思考中…":
            metadata["title"] = "思考过程"
            changed = True
        if changed:
            item["metadata"] = metadata
        updated.append(item)
    return updated
