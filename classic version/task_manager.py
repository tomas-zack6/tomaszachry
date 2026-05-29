import os
import time
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import List, Callable, Optional, Dict, Any
from task_models import ImageTask, TaskStatus
from task_store import TaskStore
from download_service import DownloadService
from file_naming import FileNamingService
from nano_client import NanoAPIClient
from oss_client import OSSClient
from ai_pipeline import AIPipeline
from runtime_state import RuntimeState


class TaskManager:
    def __init__(
        self,
        task_store: TaskStore,
        download_service: DownloadService,
        file_naming_service: FileNamingService,
        nano_client_factory: Callable[[], NanoAPIClient],
        oss_client: OSSClient,
        log_callback: Optional[Callable[[str, bool], None]] = None,
        notify_callback: Optional[Callable[[], None]] = None,
    ):
        self._task_store = task_store
        self._download_service = download_service
        self._file_naming = file_naming_service
        self._nano_client_factory = nano_client_factory
        self._oss_client = oss_client
        self._log_callback = log_callback
        self._notify_callback = notify_callback

        self._submit_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="submit")
        self._poll_executor = ThreadPoolExecutor(max_workers=30, thread_name_prefix="poll")
        self._download_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="download")

        self._config_getter: Optional[Callable[[], Dict[str, Any]]] = None
        self._llm_fn: Optional[Callable[[str, str], str]] = None

        self._runtime_state = RuntimeState()
        self._runtime_state.set_task_getter(self._task_store.get_all_tasks)
        self._runtime_state.set_config_getter(self._config_getter)

        self._running = False
        self._lock = threading.Lock()
        self._newly_added_paths = set()
        self._tree_refresh_pending = False

    def set_config_getter(self, getter: Callable[[], Dict[str, Any]]):
        self._config_getter = getter
        self._runtime_state.set_config_getter(getter)

    def set_llm_fn(self, fn: Callable[[str, str], str]):
        self._llm_fn = fn

    def start_runtime_snapshot(self, interval_sec: int = 10):
        self._runtime_state.start(interval_sec)

    def stop_runtime_snapshot(self):
        self._runtime_state.stop()

    def submit_tasks(self, image_paths: List[str]):
        self._running = True
        self._log("🚀 任务管理器已启动", False)

        configs = self._config_getter() if self._config_getter else {}

        for idx, img_path in enumerate(image_paths):
            task_uid = str(uuid.uuid4())[:12]
            task = ImageTask(
                task_uid=task_uid,
                source_path=img_path,
                source_name=os.path.basename(img_path),
                display_index=idx,
                prompt=configs.get("prompt", ""),
                model=configs.get("model", "gemini-3.1-flash-image-preview"),
                images_list=configs.get("images_list", []),
                timeout_seconds=configs.get("timeout_seconds", 600),
                save_suffix=configs.get("save_suffix", "Nano"),
            )
            task.save_location_mode = configs.get("save_location_mode", "original")
            task.save_folder_name = configs.get("save_folder_name", "AI优化")

            self._task_store.add_task(task)
            self._submit_executor.submit(self._run_single_task, task)

    def restore_unfinished_tasks(self, snapshot_data: Dict[str, Any]) -> int:
        tasks_data = snapshot_data.get("tasks", [])
        if not tasks_data:
            return 0

        restored_count = 0
        configs = self._config_getter() if self._config_getter else {}

        for task_data in tasks_data:
            task_uid = task_data.get("task_uid")
            source_path = task_data.get("source_path")

            if not task_uid or not source_path:
                continue

            if not os.path.exists(source_path):
                self._log(f"⚠️ 恢复跳过: 源文件不存在 {os.path.basename(source_path)}", False)
                continue

            task = ImageTask(
                task_uid=task_uid,
                source_path=source_path,
                source_name=task_data.get("source_name", os.path.basename(source_path)),
                display_index=task_data.get("display_index", 0),
                prompt=task_data.get("prompt", configs.get("prompt", "")),
                model=task_data.get("model", configs.get("model", "gemini-3.1-flash-image-preview")),
                images_list=[],
                timeout_seconds=task_data.get("timeout_seconds", configs.get("timeout_seconds", 600)),
                save_suffix=task_data.get("save_suffix", configs.get("save_suffix", "Nano")),
            )
            task.save_location_mode = task_data.get("save_location_mode", configs.get("save_location_mode", "original"))
            task.save_folder_name = task_data.get("save_folder_name", configs.get("save_folder_name", "AI优化"))
            task.attempt_no = task_data.get("attempt_no", 0)
            task.current_task_id = task_data.get("current_task_id", "")
            task.result_url = task_data.get("result_url", "")
            task.saved_path = task_data.get("saved_path", "")
            task.is_result_saved = task_data.get("is_result_saved", False)
            task.error_message = task_data.get("error_message", "")

            for attempt_data in task_data.get("attempts", []):
                attempt = type('AttemptRecord', (), {
                    'attempt_no': attempt_data.get('attempt_no', 0),
                    'model': attempt_data.get('model', ''),
                    'status': attempt_data.get('status', ''),
                    'error_message': attempt_data.get('error_message', ''),
                    'start_time': attempt_data.get('start_time', 0),
                    'end_time': attempt_data.get('end_time', 0),
                })()
                task.attempts.append(attempt)

            self._task_store.add_task(task)
            self._submit_executor.submit(self._run_single_task, task)
            restored_count += 1

        if restored_count > 0:
            self._log(f"🔄 恢复 {restored_count} 个未完成任务", False)

        return restored_count

    def _run_single_task(self, task: ImageTask):
        configs = self._config_getter() if self._config_getter else {}
        if self._llm_fn:
            configs["llm_call_fn"] = self._llm_fn

        pipeline = AIPipeline(
            task_store=self._task_store,
            download_service=self._download_service,
            file_naming_service=self._file_naming,
            nano_client_factory=self._nano_client_factory,
            oss_client=self._oss_client,
            log_callback=self._log_callback,
            notify_callback=self._notify_callback,
        )

        pipeline.run_task(task, configs)

    def resubmit_failed_tasks(self):
        failed_tasks = self._task_store.get_failed_tasks()
        unfinished = self._task_store.get_unfinished_tasks()

        tasks_to_resubmit = failed_tasks + unfinished
        if not tasks_to_resubmit:
            self._log("⚠️ 没有需要重新提交的任务", False)
            return

        self._log(f" 重新提交 {len(tasks_to_resubmit)} 个任务...", False)

        for task in tasks_to_resubmit:
            task.reset_for_retry()
            self._submit_executor.submit(self._run_single_task, task)

    def stop(self):
        self._running = False
        self._runtime_state.save_snapshot_now()
        self._log("🛑 任务管理器已停止", False)

    def _log(self, message: str, is_error: bool):
        if self._log_callback:
            self._log_callback(message, is_error)
