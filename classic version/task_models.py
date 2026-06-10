from dataclasses import dataclass, field
from enum import Enum
from typing import Optional, List
import time


class TaskStatus(Enum):
    CREATED = "created"
    PREPARING = "preparing"
    UPLOADING = "uploading"
    SUBMITTING = "submitting"
    QUEUED = "queued"
    POLLING = "polling"
    RETRYING = "retrying"
    SUCCESS = "success"
    FAILED = "failed"
    SKIPPED_DUPLICATE = "skipped_duplicate"
    CANCELED = "canceled"


class RetryReason(Enum):
    SUBMIT_FAILED = "submit_failed"
    POLL_TIMEOUT = "poll_timeout"
    POLL_FAILED = "poll_failed"
    DOWNLOAD_FAILED = "download_failed"
    MANUAL_RESUBMIT = "manual_resubmit"


@dataclass
class AttemptRecord:
    attempt_no: int
    task_id: Optional[str] = None
    model: str = ""
    start_time: float = 0.0
    end_time: float = 0.0
    status: str = ""
    retry_reason: Optional[str] = None
    error_message: str = ""
    result_url: str = ""


@dataclass
class ImageTask:
    task_uid: str
    source_path: str
    source_name: str
    display_index: int
    status: TaskStatus = TaskStatus.CREATED
    original_task_id: Optional[str] = None
    current_task_id: Optional[str] = None
    attempt_no: int = 0
    submit_count: int = 0
    poll_count: int = 0
    error_message: str = ""
    result_url: str = ""
    saved_path: str = ""
    created_at: float = field(default_factory=time.time)
    updated_at: float = field(default_factory=time.time)
    prompt: str = ""
    model: str = ""
    images_list: List[str] = field(default_factory=list)
    timeout_seconds: int = 600
    save_dir: str = ""
    save_suffix: str = "Nano"
    is_result_saved: bool = False
    save_slot_acquired: bool = False
    is_duplicate_resolved: bool = False
    final_outcome: str = ""
    attempts: List[AttemptRecord] = field(default_factory=list)
    max_auto_retries: int = 1

    def update_timestamp(self):
        self.updated_at = time.time()

    def add_attempt(self, attempt: AttemptRecord):
        self.attempts.append(attempt)
        self.attempt_no = attempt.attempt_no
        self.update_timestamp()

    def reset_for_retry(self):
        self.status = TaskStatus.CREATED
        self.current_task_id = None
        self.error_message = ""
        self.result_url = ""
        self.save_slot_acquired = False
        self.is_duplicate_resolved = False
        self.final_outcome = ""
        self.update_timestamp()

    def can_auto_retry(self) -> bool:
        timeout_retries = sum(
            1 for a in self.attempts
            if a.retry_reason == RetryReason.POLL_TIMEOUT.value
        )
        return timeout_retries < self.max_auto_retries
