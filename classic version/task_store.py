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

    def add_task(self, task: ImageTask):
        with self._lock:
            self._tasks[task.task_uid] = task
            self._submitted_total += 1
            self._execution_total += 1

    def restore_task(self, task: ImageTask):
        with self._lock:
            self._tasks[task.task_uid] = task
            if task.attempt_no > 0:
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
                
                # 记录重试attempt，确保AttemptRecord完整反映生命周期
                retry_attempt = AttemptRecord(
                    attempt_no=task.attempt_no,
                    model=task.model,
                    status="retry",
                    error_message=f"自动重试: {reason.value}",
                    retry_reason=reason.value,
                    start_time=time.time(),
                    end_time=time.time()
                )
                task.add_attempt(retry_attempt)
                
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
        """
        抢占保存资格（原子操作，防止并发重复保存）。

        语义规则：
        - save_slot_acquired=True: 该任务已获得保存资格，可以执行保存操作
        - is_result_saved=True: 文件已实际保存到磁盘
        - SKIPPED_DUPLICATE: 该任务被跳过，因为已有其他实例完成保存

        三种路径：
        1. 抢占成功: save_slot_acquired=True, 返回True, 继续保存
        2. 已被自己抢占: save_slot_acquired已为True, 标记SKIPPED_DUPLICATE, 返回False
        3. 已保存过: is_result_saved已为True, 标记SKIPPED_DUPLICATE, 返回False
        4. 保存失败: save_slot_acquired回滚为False, 状态回滚为FAILED, 允许重试后再次抢
        """
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                if task.save_slot_acquired:
                    task.status = TaskStatus.SKIPPED_DUPLICATE
                    task.is_duplicate_resolved = True
                    task.update_timestamp()
                    return False
                if task.is_result_saved:
                    task.status = TaskStatus.SKIPPED_DUPLICATE
                    task.is_duplicate_resolved = True
                    task.update_timestamp()
                    return False
                task.save_slot_acquired = True
                task.update_timestamp()
                return True
            return False

    def release_save_slot(self, task_uid: str):
        """
        释放保存资格（保存失败时调用）。
        回滚 save_slot_acquired=False，状态回滚为 FAILED，允许重试后再次抢占。
        """
        with self._lock:
            if task_uid in self._tasks:
                task = self._tasks[task_uid]
                task.save_slot_acquired = False
                task.status = TaskStatus.FAILED
                task.update_timestamp()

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
        """
        任务统计摘要（状态聚合计算，非减法推导）。

        字段业务定义：
        - submitted_total: 用户提交的任务总数（含恢复任务不重复计数），累计值，只增不减
        - execution_total: 实际执行次数（含重试，>= submitted_total），累计值，每次重试+1
        - success_total: 状态为SUCCESS的任务数，按最终状态计数
        - failed_total: 状态为FAILED的任务数，按最终状态计数
        - running_total: 正在执行中的任务数（CREATED/PREPARING/UPLOADING/SUBMITTING/QUEUED/POLLING/RETRYING），实时值
        - remaining_total: 尚未完成的任务数（running_total + 等待重试的任务），实时值
        - saved_total: 文件已实际保存到磁盘的任务数（is_result_saved=True），累计值
        - duplicate_skipped_total: 因重复而被跳过的任务数（SKIPPED_DUPLICATE），按最终状态计数
        - slot_acquired_total: 当前已抢占保存资格的任务数（save_slot_acquired=True），实时值

        关键关系说明：
        - success_total 和 saved_total 通常相等，但不总是：
          - 正常流程：SUCCESS 状态的任务一定已保存，两者相等
          - 直接返回结果URL的任务：可能跳过保存流程，success_total > saved_total
        - duplicate_skipped_total 按最终状态计数，不是按事件累计
        - slot_acquired_total 是当前实时值，不是累计值：
          - 保存成功后 save_slot_acquired 保持 True，计入 slot_acquired_total
          - 保存失败后 save_slot_acquired 回滚为 False，不计入 slot_acquired_total
          - 快照恢复时 save_slot_acquired 重置为 False

        UI主要显示：submitted_total, success_total, failed_total, running_total, remaining_total
        日志摘要显示：saved_total, duplicate_skipped_total
        """
        with self._lock:
            terminal_statuses = {
                TaskStatus.SUCCESS, TaskStatus.FAILED, 
                TaskStatus.SKIPPED_DUPLICATE, TaskStatus.CANCELED
            }
            running_statuses = {
                TaskStatus.CREATED, TaskStatus.PREPARING, TaskStatus.UPLOADING,
                TaskStatus.SUBMITTING, TaskStatus.QUEUED, TaskStatus.POLLING,
                TaskStatus.RETRYING
            }
            
            success_total = 0
            failed_total = 0
            running_total = 0
            remaining_total = 0
            saved_total = 0
            duplicate_skipped_total = 0
            slot_acquired_total = 0

            for task in self._tasks.values():
                if task.status == TaskStatus.SUCCESS:
                    success_total += 1
                elif task.status == TaskStatus.FAILED:
                    failed_total += 1
                elif task.status == TaskStatus.SKIPPED_DUPLICATE:
                    duplicate_skipped_total += 1
                elif task.status in running_statuses:
                    running_total += 1
                    remaining_total += 1
                elif task.status not in terminal_statuses:
                    remaining_total += 1
                    
                if task.is_result_saved:
                    saved_total += 1
                if task.save_slot_acquired:
                    slot_acquired_total += 1

            return {
                "submitted_total": self._submitted_total,
                "execution_total": self._execution_total,
                "success_total": success_total,
                "failed_total": failed_total,
                "running_total": running_total,
                "remaining_total": remaining_total,
                "duplicate_skipped_total": duplicate_skipped_total,
                "saved_total": saved_total,
                "slot_acquired_total": slot_acquired_total,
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
