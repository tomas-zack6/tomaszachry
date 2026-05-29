import os
import json
import time
import threading
from typing import Optional, Dict, Any, List, Callable
from task_models import ImageTask, TaskStatus


class RuntimeState:
    SNAPSHOT_FILE = "runtime_state.json"

    def __init__(self, snapshot_file: Optional[str] = None):
        self._snapshot_file = snapshot_file or self.SNAPSHOT_FILE
        self._lock = threading.Lock()
        self._running = False
        self._snapshot_thread: Optional[threading.Thread] = None
        self._get_tasks_fn: Optional[Callable[[], List[ImageTask]]] = None
        self._get_configs_fn: Optional[Callable[[], Dict[str, Any]]] = None

    def set_task_getter(self, fn: Callable[[], List[ImageTask]]):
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
            tasks = self._get_tasks_fn() if self._get_tasks_fn else []
            configs = self._get_configs_fn() if self._get_configs_fn else {}

            snapshot = {
                "timestamp": time.time(),
                "config_summary": {
                    "model": configs.get("model", ""),
                    "prompt": configs.get("prompt", "")[:100],
                    "save_suffix": configs.get("save_suffix", ""),
                    "save_location_mode": configs.get("save_location_mode", ""),
                },
                "tasks": []
            }

            for task in tasks:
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
                if os.path.exists(self._snapshot_file):
                    os.remove(self._snapshot_file)
                os.rename(temp_file, self._snapshot_file)

        except Exception as e:
            print(f"[RuntimeState] 保存快照失败: {e}")

    def load_snapshot(self) -> Optional[Dict[str, Any]]:
        if not os.path.exists(self._snapshot_file):
            return None
        try:
            with open(self._snapshot_file, "r", encoding="utf-8") as f:
                return json.load(f)
        except Exception as e:
            print(f"[RuntimeState] 加载快照失败: {e}")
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
