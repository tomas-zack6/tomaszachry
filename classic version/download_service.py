import os
import requests
import time
from typing import Optional, Tuple, Callable
from task_models import ImageTask, TaskStatus
from file_naming import FileNamingService
from pipeline_exceptions import DownloadError


class DownloadService:
    def __init__(self, task_store, file_naming: FileNamingService):
        self._task_store = task_store
        self._file_naming = file_naming
        self._session = requests.Session()
        adapter = requests.adapters.HTTPAdapter(
            pool_connections=10,
            pool_maxsize=20,
            max_retries=2,
            pool_block=False
        )
        self._session.mount('http://', adapter)
        self._session.mount('https://', adapter)

    def download_bytes(self, url: str, max_retries: int = 3) -> bytes:
        for attempt in range(max_retries):
            try:
                response = self._session.get(url, timeout=(10, 120))
                response.raise_for_status()
                return response.content
            except Exception as e:
                if attempt < max_retries - 1:
                    time.sleep(2 * (attempt + 1))
                    continue
                raise DownloadError(f"下载失败: {e}")

    def save_if_first_success(
        self,
        task: ImageTask,
        result_url: str,
        save_path_resolver: Callable[[ImageTask], str],
        log_callback: Optional[Callable[[str, bool], None]] = None,
    ) -> Tuple[bool, str]:
        acquired = self._task_store.try_acquire_save_slot(task.task_uid)

        if not acquired:
            if log_callback:
                log_callback(f"[{task.display_index}] 跳过重复保存: {task.source_name}", False)
            return False, "跳过重复保存"

        try:
            content = self.download_bytes(result_url)
            save_path = save_path_resolver(task)

            with open(save_path, 'wb') as f:
                f.write(content)

            self._task_store.mark_saved(task.task_uid, save_path)
            task.saved_path = save_path

            if log_callback:
                log_callback(f"[{task.display_index}] 保存成功: {task.source_name} -> {save_path}", False)

            return True, save_path

        except DownloadError:
            raise
        except Exception as e:
            self._task_store.release_save_slot(task.task_uid)
            task.error_message = str(e)
            if log_callback:
                log_callback(f"[{task.display_index}] 保存失败: {task.source_name} - {e}", True)
            return False, str(e)
