import os
import json
import time
import threading
from typing import Optional, Dict, Any, List, Callable
from task_models import ImageTask, TaskStatus, AttemptRecord, RetryReason


class RuntimeState:
    SNAPSHOT_FILE = "runtime_state.json"
    SNAPSHOT_VERSION = 1

    def __init__(self, snapshot_file: Optional[str] = None, log_callback: Optional[Callable] = None):
        self._snapshot_file = snapshot_file or self.SNAPSHOT_FILE
        self._lock = threading.Lock()
        self._running = False
        self._snapshot_thread: Optional[threading.Thread] = None
        self._get_tasks_fn: Optional[Callable[[], Dict[str, ImageTask]]] = None
        self._get_configs_fn: Optional[Callable[[], Dict[str, Any]]] = None
        self._log_callback = log_callback

    def _log(self, message: str, is_error: bool = False):
        if self._log_callback:
            self._log_callback(message, is_error)
        else:
            print(f"[RuntimeState] {message}")

    def set_task_getter(self, fn: Callable[[], Dict[str, ImageTask]]):
        self._get_tasks_fn = fn

    def set_config_getter(self, fn: Callable[[], Dict[str, Any]]):
        self._get_configs_fn = fn

    def start(self, interval_sec: int = 10):
        self._running = True
        self._snapshot_thread = threading.Thread(
            target=self._snapshot_loop,
            args=(interval_sec,),
            daemon=True,
            name="runtime_snapshot"
        )
        self._snapshot_thread.start()

    def stop(self):
        self._running = False
        if self._snapshot_thread:
            self._snapshot_thread.join(timeout=5)

    def save_snapshot_now(self):
        self._save_snapshot()

    def _snapshot_loop(self, interval_sec: int):
        while self._running:
            time.sleep(interval_sec)
            if self._running:
                self._save_snapshot()

    def _save_snapshot(self):
        try:
            tasks_dict = self._get_tasks_fn() if self._get_tasks_fn else {}
            configs = self._get_configs_fn() if self._get_configs_fn else {}

            snapshot = {
                "version": self.SNAPSHOT_VERSION,
                "timestamp": time.time(),
                "config_summary": {
                    "model": configs.get("model", ""),
                    "prompt": configs.get("prompt", "")[:100],
                    "save_suffix": configs.get("save_suffix", ""),
                    "save_location_mode": configs.get("save_location_mode", ""),
                },
                "tasks": []
            }

            for task in tasks_dict.values():
                task_data = {
                    "task_uid": task.task_uid,
                    "source_path": task.source_path,
                    "source_name": task.source_name,
                    "display_index": task.display_index,
                    "status": task.status.value if hasattr(task.status, 'value') else str(task.status),
                    "attempt_no": task.attempt_no,
                    "current_task_id": task.current_task_id,
                    "result_url": task.result_url or "",
                    "saved_path": task.saved_path or "",
                    "is_result_saved": task.is_result_saved,
                    "save_slot_acquired": getattr(task, 'save_slot_acquired', False),
                    "error_message": task.error_message or "",
                    "prompt": task.prompt or "",
                    "model": task.model or "",
                    "timeout_seconds": task.timeout_seconds,
                    "save_suffix": task.save_suffix or "",
                    "save_location_mode": getattr(task, 'save_location_mode', 'original'),
                    "save_folder_name": getattr(task, 'save_folder_name', 'AI优化'),
                    "attempts": [
                        {
                            "attempt_no": a.attempt_no,
                            "model": a.model,
                            "status": a.status,
                            "error_message": a.error_message or "",
                            "start_time": a.start_time,
                            "end_time": a.end_time,
                        }
                        for a in task.attempts
                    ]
                }
                snapshot["tasks"].append(task_data)

            with self._lock:
                temp_file = self._snapshot_file + ".tmp"
                with open(temp_file, "w", encoding="utf-8") as f:
                    json.dump(snapshot, f, ensure_ascii=False, indent=2)
                os.replace(temp_file, self._snapshot_file)

        except Exception as e:
            self._log(f"保存快照失败: {e}", is_error=True)

    def load_snapshot(self) -> Optional[Dict[str, Any]]:
        if not os.path.exists(self._snapshot_file):
            return None
        try:
            with open(self._snapshot_file, "r", encoding="utf-8") as f:
                snapshot = json.load(f)
            
            version = snapshot.get("version", 0)
            if version != self.SNAPSHOT_VERSION:
                self._log(f"快照版本不匹配: 文件版本={version}, 当前版本={self.SNAPSHOT_VERSION}，尝试兼容加载", is_error=True)
                if version > self.SNAPSHOT_VERSION:
                    self._log(f"快照版本高于当前程序版本，可能存在不兼容字段，建议升级程序", is_error=True)
                    # 高版本快照：尝试加载但可能丢失新字段
                elif version == 0:
                    self._log(f"旧版本快照（无version字段），尝试加载")
                    # 旧版本快照（version=0）：兼容加载，缺失字段使用默认值
            
            return snapshot
        except Exception as e:
            self._log(f"加载快照失败: {e}", is_error=True)
            return None

    def get_unfinished_tasks_from_snapshot(self) -> List[Dict[str, Any]]:
        snapshot = self.load_snapshot()
        if not snapshot:
            return []

        unfinished = []
        terminal_statuses = {
            TaskStatus.SUCCESS.value,
            TaskStatus.FAILED.value,
            TaskStatus.SKIPPED_DUPLICATE.value,
            "SUCCESS", "FAILED", "SKIPPED_DUPLICATE",
        }

        for task_data in snapshot.get("tasks", []):
            status = task_data.get("status", "")
            is_saved = task_data.get("is_result_saved", False)

            if status not in terminal_statuses and not is_saved:
                unfinished.append(task_data)

        return unfinished

    def restore_task_from_snapshot(self, task_data: Dict[str, Any]) -> Optional[ImageTask]:
        try:
            status_str = task_data.get("status", "")
            try:
                status = TaskStatus(status_str)
            except ValueError:
                status = TaskStatus.CREATED

            task = ImageTask(
                task_uid=task_data["task_uid"],
                source_path=task_data.get("source_path", ""),
                source_name=task_data.get("source_name", ""),
                display_index=task_data.get("display_index", 0),
                status=status,
                attempt_no=task_data.get("attempt_no", 0),
                current_task_id=task_data.get("current_task_id", ""),
                prompt=task_data.get("prompt", ""),
                model=task_data.get("model", ""),
                timeout_seconds=task_data.get("timeout_seconds", 600),
                save_suffix=task_data.get("save_suffix", "Nano"),
                save_location_mode=task_data.get("save_location_mode", "original"),
                save_folder_name=task_data.get("save_folder_name", "AI优化"),
            )
            task.result_url = task_data.get("result_url", "")
            task.saved_path = task_data.get("saved_path", "")
            task.is_result_saved = task_data.get("is_result_saved", False)
            # save_slot_acquired 是短期过程状态，不从快照恢复，避免卡死在"既没保存又不能再抢"的状态
            task.save_slot_acquired = False
            task.error_message = task_data.get("error_message", "")

            for attempt_data in task_data.get("attempts", []):
                attempt = AttemptRecord(
                    attempt_no=attempt_data.get("attempt_no", 0),
                    model=attempt_data.get("model", ""),
                    status=attempt_data.get("status", ""),
                    error_message=attempt_data.get("error_message", ""),
                    start_time=attempt_data.get("start_time", 0),
                    end_time=attempt_data.get("end_time", 0),
                )
                task.attempts.append(attempt)

            return task
        except Exception as e:
            self._log(f"恢复任务失败: {e}", is_error=True)
            return None

    def clear_snapshot(self):
        if os.path.exists(self._snapshot_file):
            try:
                os.remove(self._snapshot_file)
            except Exception:
                pass
        tmp_file = self._snapshot_file + ".tmp"
        if os.path.exists(tmp_file):
            try:
                os.remove(tmp_file)
            except Exception:
                pass
