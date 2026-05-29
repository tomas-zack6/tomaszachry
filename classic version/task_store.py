import threading
import time
from typing import Dict, List, Optional
from task_models import ImageTask, TaskStatus, AttemptRecord, RetryReason


class TaskStore:
    def __init__(self):
        self._tasks: Dict[str, ImageTask] = {}
        self._lock = threading.Lock()
        self._submitted_total: int = 0
        self._execution_total: int = 0
        self._duplicate_skipped_total: int = 0

    def add_task(self, task: ImageTask):
        with self._lock:
            self._tasks[task.task_uid] = task
            self._submitted_total += 1
            self._execution_total += 1

    def update_status(self, task_uid: str, status: TaskStatus):
        with self._lock:
            if task_uid in self._tasks:
                self._tasks[task_uid].status = status
                self._tasks[task_uid].update_timestamp()

    def set_current_task_id(self, task_uid: str, task_id: str):
        with self._lock:
            if task_uid in self._tasks:
                self._tasks[task_uid].current_task_id = task_id
                self._tasks[task_uid].update_timestamp()

    def record_retry(self, task_uid: str, reason: RetryReason, new_task_id: Optional[str] = None):
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                task.attempt_no += 1
                task.status = TaskStatus.RETRYING
                task.current_task_id = new_task_id or task.current_task_id
                self._execution_total += 1
                task.update_timestamp()

    def mark_success(self, task_uid: str, result_url: str = ""):
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                task.status = TaskStatus.SUCCESS
                task.result_url = result_url
                task.final_outcome = "success"
                task.update_timestamp()

    def mark_failed(self, task_uid: str, error_message: str = ""):
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                task.status = TaskStatus.FAILED
                task.error_message = error_message
                task.final_outcome = "failed"
                task.update_timestamp()

    def mark_saved(self, task_uid: str, saved_path: str = ""):
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                if not task.is_result_saved:
                    task.is_result_saved = True
                    task.saved_path = saved_path
                    task.update_timestamp()
                    return True
                return False

    def try_acquire_save_slot(self, task_uid: str) -> bool:
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                if not task.is_result_saved:
                    task.is_result_saved = True
                    task.is_duplicate_resolved = True
                    task.update_timestamp()
                    return True
                else:
                    task.status = TaskStatus.SKIPPED_DUPLICATE
                    task.is_duplicate_resolved = True
                    self._duplicate_skipped_total += 1
                    task.update_timestamp()
                    return False
            return False

    def get_task(self, task_uid: str) -> Optional[ImageTask]:
        with self._lock:
            return self._tasks.get(task_uid)

    def get_task_by_source_path(self, source_path: str) -> Optional[ImageTask]:
        with self._lock:
            for task in self._tasks.values():
                if task.source_path == source_path:
                    return task
            return None

    def get_summary(self) -> Dict:
        with self._lock:
            counts = {
                TaskStatus.SUCCESS: 0,
                TaskStatus.FAILED: 0,
                TaskStatus.SKIPPED_DUPLICATE: 0,
                TaskStatus.CANCELED: 0,
            }
            running_statuses = {
                TaskStatus.CREATED, TaskStatus.PREPARING, TaskStatus.UPLOADING,
                TaskStatus.SUBMITTING, TaskStatus.QUEUED, TaskStatus.POLLING,
                TaskStatus.RETRYING
            }
            running_total = 0

            for task in self._tasks.values():
                if task.status in counts:
                    counts[task.status] += 1
                elif task.status in running_statuses:
                    running_total += 1

            total = self._submitted_total
            success = counts[TaskStatus.SUCCESS]
            failed = counts[TaskStatus.FAILED]
            duplicate_skipped = counts[TaskStatus.SKIPPED_DUPLICATE]
            remaining = total - success - failed - duplicate_skipped

            return {
                "submitted_total": total,
                "execution_total": self._execution_total,
                "success_total": success,
                "failed_total": failed,
                "running_total": running_total,
                "remaining_total": remaining,
                "duplicate_skipped_total": self._duplicate_skipped_total,
                "saved_total": sum(1 for t in self._tasks.values() if t.is_result_saved),
            }

    def get_failed_tasks(self) -> List[ImageTask]:
        with self._lock:
            return [t for t in self._tasks.values() if t.status == TaskStatus.FAILED]

    def get_running_tasks(self) -> List[ImageTask]:
        with self._lock:
            running_statuses = {
                TaskStatus.CREATED, TaskStatus.PREPARING, TaskStatus.UPLOADING,
                TaskStatus.SUBMITTING, TaskStatus.QUEUED, TaskStatus.POLLING,
                TaskStatus.RETRYING
            }
            return [t for t in self._tasks.values() if t.status in running_statuses]

    def get_unfinished_tasks(self) -> List[ImageTask]:
        with self._lock:
            terminal_statuses = {TaskStatus.SUCCESS, TaskStatus.FAILED, TaskStatus.SKIPPED_DUPLICATE, TaskStatus.CANCELED}
            return [t for t in self._tasks.values() if t.status not in terminal_statuses]

    def get_all_tasks(self) -> Dict[str, ImageTask]:
        with self._lock:
            return dict(self._tasks)

    def dump_snapshot(self) -> Dict:
        with self._lock:
            snapshot = {
                "timestamp": time.time(),
                "summary": self.get_summary(),
                "tasks": {}
            }
            for uid, task in self._tasks.items():
                snapshot["tasks"][uid] = {
                    "task_uid": task.task_uid,
                    "source_path": task.source_path,
                    "source_name": task.source_name,
                    "status": task.status.value,
                    "attempt_no": task.attempt_no,
                    "current_task_id": task.current_task_id,
                    "is_result_saved": task.is_result_saved,
                    "saved_path": task.saved_path,
                    "error_message": task.error_message,
                    "result_url": task.result_url,
                    "final_outcome": task.final_outcome,
                }
            return snapshot
