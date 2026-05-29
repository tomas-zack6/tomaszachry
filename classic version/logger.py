import os
import logging
import threading
from datetime import datetime
from typing import Optional, Callable


class AppLogger:
    LOG_DIR = "logs"
    LOG_FILE = "runtime.log"
    MAX_FILE_BYTES = 10 * 1024 * 1024  # 10MB

    def __init__(self, log_dir: Optional[str] = None, enable_file: bool = True):
        self._log_dir = log_dir or self.LOG_DIR
        self._enable_file = enable_file
        self._file_logger: Optional[logging.Logger] = None
        self._ui_callback: Optional[Callable[[str, bool], None]] = None
        self._lock = threading.Lock()

        if self._enable_file:
            self._setup_file_logger()

    def _setup_file_logger(self):
        try:
            os.makedirs(self._log_dir, exist_ok=True)
            log_path = os.path.join(self._log_dir, self.LOG_FILE)

            self._file_logger = logging.getLogger("yum_app")
            self._file_logger.setLevel(logging.DEBUG)

            if not self._file_logger.handlers:
                handler = logging.FileHandler(log_path, encoding="utf-8")
                handler.setLevel(logging.DEBUG)
                formatter = logging.Formatter(
                    "%(asctime)s | %(levelname)-5s | %(message)s",
                    datefmt="%Y-%m-%d %H:%M:%S"
                )
                handler.setFormatter(formatter)
                self._file_logger.addHandler(handler)

                if os.path.exists(log_path) and os.path.getsize(log_path) > self.MAX_FILE_BYTES:
                    backup_path = log_path + ".bak"
                    if os.path.exists(backup_path):
                        os.remove(backup_path)
                    os.rename(log_path, backup_path)

        except Exception as e:
            print(f"[Logger] 文件日志初始化失败: {e}")
            self._enable_file = False

    def set_ui_callback(self, callback: Callable[[str, bool], None]):
        self._ui_callback = callback

    def log(self, message: str, is_error: bool = False):
        level = "ERROR" if is_error else "INFO"
        self._log(level, message, "", "", "")

    def info(self, message: str, task_uid: str = "", source_name: str = "", stage: str = ""):
        self._log("INFO", message, task_uid, source_name, stage)

    def warn(self, message: str, task_uid: str = "", source_name: str = "", stage: str = ""):
        self._log("WARN", message, task_uid, source_name, stage)

    def error(self, message: str, task_uid: str = "", source_name: str = "", stage: str = ""):
        self._log("ERROR", message, task_uid, source_name, stage)

    def debug(self, message: str, task_uid: str = "", source_name: str = "", stage: str = ""):
        self._log("DEBUG", message, task_uid, source_name, stage)

    def _log(self, level: str, message: str, task_uid: str, source_name: str, stage: str):
        context_parts = []
        if task_uid:
            context_parts.append(f"[uid:{task_uid}]")
        if source_name:
            context_parts.append(f"[{source_name}]")
        if stage:
            context_parts.append(f"[{stage}]")

        context = " ".join(context_parts)
        full_message = f"{context} {message}" if context else message

        with self._lock:
            if self._enable_file and self._file_logger:
                log_method = getattr(self._file_logger, level.lower(), self._file_logger.info)
                log_method(full_message)

            if self._ui_callback:
                is_error = level in ("ERROR", "WARN")
                self._ui_callback(full_message, is_error)

    def log_ui_only(self, message: str, is_error: bool = False):
        if self._ui_callback:
            self._ui_callback(message, is_error)
