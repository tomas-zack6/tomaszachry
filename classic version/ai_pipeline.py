import os
import time
from typing import Optional, Callable, Dict, Any, Tuple

from task_models import ImageTask, TaskStatus, AttemptRecord, RetryReason
from task_store import TaskStore
from download_service import DownloadService
from file_naming import FileNamingService
from nano_client import NanoAPIClient
from oss_client import OSSClient
from pipeline_exceptions import UploadError, SubmitError, PollError, TimeoutError, DownloadError, NetworkError, APIError


class AIPipeline:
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

    def run_task(self, task: ImageTask, configs: Dict[str, Any]) -> Optional[str]:
        try:
            self._task_store.update_status(task.task_uid, TaskStatus.PREPARING)
            self._emit_log(f"[{task.display_index}] 准备任务: {task.source_name}", False)

            self._prepare_prompt(task, configs)
            self._upload_images(task, configs)
            return self._submit_task(task, configs)

        except Exception as e:
            self._task_store.mark_failed(task.task_uid, str(e))
            self._emit_log(f"[{task.display_index}] 任务失败: {task.source_name} - {e}", True)
            self._notify()
            return None

    def _prepare_prompt(self, task: ImageTask, configs: Dict[str, Any]):
        is_llm_mode = configs.get("is_llm_mode", False)
        llm_api_key = configs.get("llm_api_key", "")
        llm_call_fn = configs.get("llm_call_fn", None)

        if is_llm_mode and llm_call_fn:
            self._emit_log(f"[{task.display_index}] LLM 正在分析图片...", False)
            try:
                llm_prompt = llm_call_fn(task.source_path, llm_api_key)
                if llm_prompt:
                    task.prompt = llm_prompt
                    self._emit_log(f"[{task.display_index}] LLM 生成提示词成功", False)
                else:
                    self._emit_log(f"[{task.display_index}] LLM 未返回有效提示词，使用默认提示词", False)
            except Exception as e:
                self._emit_log(f"[{task.display_index}] LLM 调用失败，使用默认提示词: {e}", False)

    def _upload_images(self, task: ImageTask, configs: Dict[str, Any]):
        is_reference_mode = configs.get("is_reference_mode", False)
        reference_image_paths = configs.get("reference_image_paths", [])
        max_upload_retries = 3

        images_list = []

        if is_reference_mode and reference_image_paths:
            self._emit_log(f"[{task.display_index}] 上传 {len(reference_image_paths)} 张参考图到OSS...", False)
            for i, ref_path in enumerate(reference_image_paths, 1):
                ref_oss_url = self._upload_single(ref_path, max_upload_retries, f"参考图 {i}")
                images_list.append(ref_oss_url)

            self._emit_log(f"[{task.display_index}] 上传选中图片到OSS...", False)
            img_oss_url = self._upload_single(task.source_path, max_upload_retries, "选中图片")
            images_list.append(img_oss_url)
        else:
            self._emit_log(f"[{task.display_index}] 上传图片到OSS...", False)
            oss_url = self._upload_single(task.source_path, max_upload_retries, "图片")
            images_list = [oss_url]

        task.images_list = images_list
        self._emit_log(f"[{task.display_index}] 共 {len(images_list)} 张图片上传成功，提交生图任务...", False)

    def _upload_single(self, file_path: str, max_retries: int, label: str) -> str:
        upload_retry = 0
        oss_url = None
        last_error = ""
        while upload_retry < max_retries:
            oss_url, error = self._oss_client.upload_file(file_path)
            if oss_url:
                break
            last_error = error or ""
            upload_retry += 1
            if upload_retry < max_retries:
                time.sleep(2)
        if not oss_url:
            raise UploadError(f"{label} 上传失败: {last_error}")
        return oss_url

    def _submit_task(self, task: ImageTask, configs: Dict[str, Any]) -> Optional[str]:
        nano_client = self._nano_client_factory()
        if not nano_client:
            self._task_store.mark_failed(task.task_uid, "API 客户端初始化失败")
            return None

        max_submit_retries = configs.get("max_retries", 2)
        auto_switch_model = configs.get("auto_switch_model", False)
        fallback_models = configs.get("fallback_models", [])

        models_to_try = [task.model]
        if auto_switch_model and fallback_models:
            models_to_try.extend([m for m in fallback_models if m != task.model])

        submit_retry = 0
        resp_data = None
        model_index = 0
        submit_start_time = time.time()

        while submit_retry < max_submit_retries:
            try:
                model_to_use = models_to_try[model_index % len(models_to_try)]
                if model_to_use != task.model:
                    self._emit_log(f"[{task.display_index}] 切换到备用模型: {model_to_use}", False)

                resp_data = nano_client.generate_media(
                    prompt=task.prompt,
                    images=task.images_list,
                    aspect_ratio=configs.get("aspect_ratio", "1:1"),
                    image_size=configs.get("image_size", "2K"),
                    thinking_level=configs.get("thinking_level"),
                    quality=configs.get("quality", "auto"),
                    count=1,
                    model=model_to_use
                )
                self._emit_log(f"[{task.display_index}] 生图任务提交成功", False)
                break
            except Exception as e:
                submit_retry += 1
                if submit_retry < max_submit_retries:
                    if len(models_to_try) > 1:
                        model_index += 1
                        if model_index < len(models_to_try):
                            self._emit_log(f"[{task.display_index}] 任务提交失败，尝试切换模型... ({submit_retry}/{max_submit_retries})", False)
                        else:
                            self._emit_log(f"[{task.display_index}] 所有备用模型已尝试，继续重试... ({submit_retry}/{max_submit_retries})", False)
                    else:
                        self._emit_log(f"[{task.display_index}] 任务提交失败，重试中... ({submit_retry}/{max_submit_retries})", False)
                    time.sleep(2)
                else:
                    raise SubmitError(f"任务提交失败: {e}")

        result_url, new_task_id = self._parse_submit_response(resp_data)

        if result_url:
            self._emit_log(f"[{task.display_index}] 提交后直接返回结果: {task.source_name}", False)
            self._task_store.mark_success(task.task_uid, result_url)
            self._record_attempt(task, "success", models_to_try[0], start_time=submit_start_time)
            self._notify()
            return result_url

        if new_task_id:
            self._task_store.set_current_task_id(task.task_uid, new_task_id)
            self._emit_log(f"[{task.display_index}] 提交成功，进入轮询: {new_task_id}", False)
            self._task_store.update_status(task.task_uid, TaskStatus.POLLING)
            task._pending_poll_task_id = new_task_id
            task._pending_configs = configs
            return None

        raise SubmitError("提交未返回任务ID或结果")

    def poll_task(self, task: ImageTask, configs: Dict[str, Any]) -> Optional[str]:
        nano_client = self._nano_client_factory()
        if not nano_client:
            self._task_store.mark_failed(task.task_uid, "API 客户端初始化失败")
            self._notify()
            return None

        new_task_id = getattr(task, '_pending_poll_task_id', None)
        if not new_task_id:
            self._task_store.mark_failed(task.task_uid, "轮询缺少任务ID")
            self._notify()
            return None

        max_poll_retries = configs.get("max_poll_retries", 200)
        poll_interval = 3
        poll_start_time = time.time()
        poll_retries = 0

        while poll_retries < max_poll_retries:
            elapsed = time.time() - poll_start_time
            if elapsed > task.timeout_seconds:
                self._record_attempt(task, "failed", task.model, f"任务超时({task.timeout_seconds // 60}分钟)", retry_reason="poll_timeout", start_time=poll_start_time)
                self._task_store.mark_failed(task.task_uid, f"任务超时({task.timeout_seconds // 60}分钟)")
                self._notify()
                return None

            try:
                status_data = nano_client.get_task_status(new_task_id)
                state = status_data.get("state", "")
                is_final = status_data.get("is_final", False)

                if is_final:
                    if state == "success":
                        poll_result_url = status_data.get("result_url", "")
                        if poll_result_url:
                            self._emit_log(f"[{task.display_index}] 生图完成，等待下载: {task.source_name}", False)
                            self._task_store.mark_success(task.task_uid, poll_result_url)
                            self._record_attempt(task, "success", task.model, start_time=poll_start_time)
                            self._notify()
                            return poll_result_url
                        else:
                            raise PollError("任务完成但未返回结果")
                    elif state == "failed":
                        error_msg = status_data.get("error", "未知错误")
                        raise PollError(f"任务失败: {error_msg}")
            except PollError as e:
                self._record_attempt(task, "failed", task.model, str(e), start_time=poll_start_time)
                self._task_store.mark_failed(task.task_uid, str(e))
                self._notify()
                return None
            except (NetworkError, APIError) as e:
                # 标准网络/API异常，直接标记失败
                self._record_attempt(task, "failed", task.model, str(e), start_time=poll_start_time)
                self._task_store.mark_failed(task.task_uid, str(e))
                self._notify()
                return None
            except Exception as e:
                # 兜底：未知异常，记录日志并标记失败
                self._emit_log(f"[{task.display_index}] 轮询未知异常: {e}", True)
                self._record_attempt(task, "failed", task.model, str(e), start_time=poll_start_time)
                self._task_store.mark_failed(task.task_uid, str(e))
                self._notify()
                return None

            time.sleep(poll_interval)
            poll_retries += 1

        self._record_attempt(task, "failed", task.model, "轮询超时", retry_reason="poll_timeout", start_time=poll_start_time)
        self._task_store.mark_failed(task.task_uid, "轮询超时")
        self._notify()
        return None

    def download_task(self, task: ImageTask, result_url: str, configs: Dict[str, Any]):
        try:
            self._task_store.update_status(task.task_uid, TaskStatus.SUCCESS)
            self._download_service.save_if_first_success(
                task=task,
                result_url=result_url,
                save_path_resolver=lambda t: self._file_naming.resolve_save_path(
                    t.source_path,
                    save_suffix=configs.get("save_suffix", "Nano"),
                    save_location_mode=configs.get("save_location_mode", "original"),
                    save_folder_name=configs.get("save_folder_name", "AI优化"),
                ),
                log_callback=self._log_callback,
            )
        except Exception as e:
            raise DownloadError(f"下载保存失败: {e}", task_uid=task.task_uid)

    def _parse_submit_response(self, resp_data: Dict[str, Any]) -> Tuple[Optional[str], Optional[str]]:
        if not resp_data:
            return None, None

        data = resp_data.get("data", {})
        result_url = None
        new_task_id = None

        if isinstance(data, list) and len(data) > 0:
            first_item = data[0]
            if isinstance(first_item, dict):
                result_url = first_item.get("url") or first_item.get("b64_json")

        if not result_url and isinstance(data, dict):
            task_ids = data.get("task_ids") or data.get("任务ids") or data.get("taskIds") or []
            if task_ids:
                new_task_id = task_ids[0] if isinstance(task_ids, list) else task_ids
            else:
                new_task_id = data.get("task_id") or data.get("taskId") or data.get("任务id")

        if not new_task_id and not result_url:
            new_task_id = resp_data.get("task_id") or resp_data.get("taskId") or resp_data.get("任务id")

        return result_url, new_task_id

    def _record_attempt(self, task: ImageTask, status: str, model: str, error_message: str = "", retry_reason: str = "", start_time: float = 0.0):
        attempt = AttemptRecord(
            attempt_no=task.attempt_no + 1,
            model=model,
            status=status,
            error_message=error_message,
            retry_reason=retry_reason or None,
            start_time=start_time or time.time(),
            end_time=time.time()
        )
        task.add_attempt(attempt)

    def _emit_log(self, message: str, is_error: bool):
        if self._log_callback:
            self._log_callback(message, is_error)

    def _notify(self):
        if self._notify_callback:
            self._notify_callback()
