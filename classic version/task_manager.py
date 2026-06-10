import os
import time
import uuid
import threading
from concurrent.futures import ThreadPoolExecutor
from typing import List, Callable, Optional, Dict, Any, TYPE_CHECKING
from task_models import ImageTask, TaskStatus, RetryReason
from task_store import TaskStore
from download_service import DownloadService
from file_naming import FileNamingService
from nano_client import NanoAPIClient
from oss_client import OSSClient
from ai_pipeline import AIPipeline
from runtime_state import RuntimeState

if TYPE_CHECKING:
    from logger import AppLogger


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
        app_logger: Optional['AppLogger'] = None,
    ):
        self._task_store = task_store
        self._download_service = download_service
        self._file_naming = file_naming_service
        self._nano_client_factory = nano_client_factory
        self._oss_client = oss_client
        self._log_callback = log_callback
        self._notify_callback = notify_callback
        self._app_logger = app_logger

        self._submit_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="submit")
        self._poll_executor = ThreadPoolExecutor(max_workers=30, thread_name_prefix="poll")
        self._download_executor = ThreadPoolExecutor(max_workers=6, thread_name_prefix="download")

        self._config_getter: Optional[Callable[[], Dict[str, Any]]] = None
        self._llm_fn: Optional[Callable[[str, str], str]] = None

        self._runtime_state = RuntimeState(log_callback=self._log_callback)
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
        self._log("任务管理器已启动", False, stage="manager")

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
            self._log("任务已提交到submit_executor", False, task_uid=task_uid, source_name=task.source_name, stage="submit")
            self._submit_executor.submit(self._run_submit_phase, task)

    def restore_unfinished_tasks(self, snapshot_data: Dict[str, Any]) -> int:
        tasks_data = snapshot_data.get("tasks", [])
        if not tasks_data:
            return 0

        restored_count = 0
        configs = self._config_getter() if self._config_getter else {}

        for task_data in tasks_data:
            task = self._runtime_state.restore_task_from_snapshot(task_data)
            if not task:
                continue

            if not os.path.exists(task.source_path):
                self._log("恢复跳过: 源文件不存在", False, source_name=task.source_name, stage="restore")
                continue

            if task.is_result_saved:
                self._log("恢复跳过: 已保存", False, source_name=task.source_name, stage="restore")
                continue

            task.prompt = task.prompt or configs.get("prompt", "")
            task.model = task.model or configs.get("model", "gemini-3.1-flash-image-preview")
            task.timeout_seconds = task.timeout_seconds or configs.get("timeout_seconds", 600)
            task.save_suffix = task.save_suffix or configs.get("save_suffix", "Nano")
            task.save_location_mode = task.save_location_mode or configs.get("save_location_mode", "original")
            task.save_folder_name = task.save_folder_name or configs.get("save_folder_name", "AI优化")

            self._task_store.restore_task(task)
            self._submit_executor.submit(self._run_submit_phase, task)
            restored_count += 1

        if restored_count > 0:
            self._log(f"恢复 {restored_count} 个未完成任务", False, stage="restore")

        return restored_count

    def _run_submit_phase(self, task: ImageTask):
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

        result_url = pipeline.run_task(task, configs)
        if result_url:
            task._pending_result_url = result_url
            task._pending_configs = configs
            self._log("提交成功，等待下载", False, task_uid=task.task_uid, source_name=task.source_name, stage="submit")
            self._download_executor.submit(self._run_download_phase, task)
            return

        if hasattr(task, '_pending_poll_task_id') and task._pending_poll_task_id:
            self._log("提交成功，进入轮询阶段", False, task_uid=task.task_uid, source_name=task.source_name, stage="submit")
            self._poll_executor.submit(self._run_poll_phase, task)

    def _run_poll_phase(self, task: ImageTask):
        configs = getattr(task, '_pending_configs', self._config_getter() if self._config_getter else {})

        pipeline = AIPipeline(
            task_store=self._task_store,
            download_service=self._download_service,
            file_naming_service=self._file_naming,
            nano_client_factory=self._nano_client_factory,
            oss_client=self._oss_client,
            log_callback=self._log_callback,
            notify_callback=self._notify_callback,
        )

        result_url = pipeline.poll_task(task, configs)
        if result_url:
            task._pending_result_url = result_url
            task._pending_configs = configs
            self._log("轮询成功，等待下载", False, task_uid=task.task_uid, source_name=task.source_name, stage="poll")
            self._download_executor.submit(self._run_download_phase, task)
            return

        if task.status == TaskStatus.FAILED and task.can_auto_retry():
            self._task_store.record_retry(task.task_uid, RetryReason.POLL_TIMEOUT)
            self._log("轮询超时，自动重新提交", False, task_uid=task.task_uid, source_name=task.source_name, stage="retry")
            task.reset_for_retry()
            self._submit_executor.submit(self._run_submit_phase, task)

    def _run_download_phase(self, task: ImageTask):
        configs = getattr(task, '_pending_configs', self._config_getter() if self._config_getter else {})
        result_url = getattr(task, '_pending_result_url', None)
        if not result_url:
            self._task_store.mark_failed(task.task_uid, "下载缺少结果URL")
            self._notify_callback() if self._notify_callback else None
            return

        pipeline = AIPipeline(
            task_store=self._task_store,
            download_service=self._download_service,
            file_naming_service=self._file_naming,
            nano_client_factory=self._nano_client_factory,
            oss_client=self._oss_client,
            log_callback=self._log_callback,
            notify_callback=self._notify_callback,
        )

        try:
            pipeline.download_task(task, result_url, configs)
            self._log("下载完成", False, task_uid=task.task_uid, source_name=task.source_name, stage="download")
        except Exception as e:
            self._task_store.mark_failed(task.task_uid, str(e))
            self._log("下载阶段失败", True, task_uid=task.task_uid, source_name=task.source_name, stage="download")
        finally:
            self._notify_callback() if self._notify_callback else None

    def resubmit_failed_tasks(self):
        failed_tasks = self._task_store.get_failed_tasks()
        unfinished = self._task_store.get_unfinished_tasks()

        tasks_to_resubmit = failed_tasks + unfinished
        if not tasks_to_resubmit:
            self._log("没有需要重新提交的任务", False, stage="retry")
            return

        self._log(f"重新提交 {len(tasks_to_resubmit)} 个任务", False, stage="retry")

        for task in tasks_to_resubmit:
            task.reset_for_retry()
            self._log("手动重新提交", False, task_uid=task.task_uid, source_name=task.source_name, stage="retry")
            self._submit_executor.submit(self._run_submit_phase, task)

    def stop(self):
        self._running = False
        self._runtime_state.save_snapshot_now()
        self._log("任务管理器已停止", False, stage="manager")

    def shutdown(self):
        """
        关闭策略说明：
        - 先停止接收新任务（_running=False）
        - 保存最后一次快照（save_snapshot_now）
        - 停止快照线程（runtime_state.stop）
        - 关闭executors时使用wait=False，原因：
          1. 用户主动关闭时，不应阻塞等待长时间运行的任务
          2. 快照已保存，任务状态已持久化，可安全中断
          3. 正在执行的任务会被Python线程机制自然终止（daemon线程）
          4. 避免UI卡死在关闭流程中
        - 最后关闭共享HttpClient（在yum 1.0.py中调用）
        """
        self._running = False
        self._runtime_state.save_snapshot_now()
        self._runtime_state.stop()
        self._log("任务管理器正在关闭...", False, stage="manager")
        self._submit_executor.shutdown(wait=False)
        self._poll_executor.shutdown(wait=False)
        self._download_executor.shutdown(wait=False)
        
        self._log("资源已释放", False)

    def _log(self, message: str, is_error: bool, task_uid: str = "", source_name: str = "", stage: str = ""):
        if self._app_logger:
            if is_error:
                self._app_logger.error(message, task_uid=task_uid, source_name=source_name, stage=stage)
            else:
                self._app_logger.info(message, task_uid=task_uid, source_name=source_name, stage=stage)
        elif self._log_callback:
            self._log_callback(message, is_error)
