import os
import json
import logging
from typing import Dict, Any, Optional


class ConfigService:
    CONFIG_FILE = "config.json"
    OSS_CONFIG_FILE = "oss_config.json"

    DEFAULT_CONFIG = {
        "yumai_api_key": "",
        "ai_prompt": "",
        "ai_role": "",
        "ai_model": "gemini-3.1-flash-image-preview",
        "ai_role_type": "通用图片",
        "role_prompts": {},
        "nano_aspect_ratio": "1:1",
        "nano_image_size": "2K",
        "nano_thinking_level": "off",
        "retry_count": 3,
        "ai_retry_count": 2,
        "auto_switch_model": False,
        "fallback_models": [],
        "llm_model": "",
        "pinned_models": [],
        "save_location_mode": "original",
        "save_folder_name": "AI优化",
        "ai_timeout_minutes": 10,
        "file_name_suffix": "Nano",
        "gpt_quality": "auto",
    }

    DEFAULT_OSS_CONFIG = {
        "access_key_id": "",
        "access_key_secret": "",
        "bucket_name": "",
        "endpoint": "",
    }

    VALID_MODELS = {
        "gemini-3.1-flash-image-preview",
        "gpt-image-1.5-all",
        "gemini-3-pro-image-preview",
        "gpt-image-2-all",
        "gpt-image-2",
    }

    VALID_ASPECT_RATIOS = {"1:1", "4:3", "3:4", "16:9", "9:16"}
    VALID_IMAGE_SIZES = {"1K", "2K", "4K"}
    VALID_THINKING_LEVELS = {"off", "low", "medium", "high"}
    VALID_QUALITIES = {"auto", "low", "medium", "high"}
    VALID_SAVE_LOCATIONS = {"original", "custom"}

    def __init__(self, log_callback=None):
        self._config: Dict[str, Any] = dict(self.DEFAULT_CONFIG)
        self._oss_config: Dict[str, Any] = dict(self.DEFAULT_OSS_CONFIG)
        self._config_file = self.CONFIG_FILE
        self._oss_config_file = self.OSS_CONFIG_FILE
        self._log_callback = log_callback

    def _log(self, message: str, is_error: bool = False):
        if self._log_callback:
            self._log_callback(message, is_error)
        else:
            logger = logging.getLogger("ConfigService")
            if is_error:
                logger.error(message)
            else:
                logger.info(message)

    def set_config_file(self, path: str):
        self._config_file = path

    def set_oss_config_file(self, path: str):
        self._oss_config_file = path

    def _sanitize_config(self, config: Dict[str, Any]) -> Dict[str, Any]:
        """
        校验并纠偏配置值，确保非法值回退到默认值。
        """
        sanitized = dict(self.DEFAULT_CONFIG)
        sanitized.update(config)

        model = sanitized.get("ai_model", "")
        if model not in self.VALID_MODELS:
            sanitized["ai_model"] = self.DEFAULT_CONFIG["ai_model"]

        aspect_ratio = sanitized.get("nano_aspect_ratio", "")
        if aspect_ratio not in self.VALID_ASPECT_RATIOS:
            sanitized["nano_aspect_ratio"] = self.DEFAULT_CONFIG["nano_aspect_ratio"]

        image_size = sanitized.get("nano_image_size", "")
        if image_size not in self.VALID_IMAGE_SIZES:
            sanitized["nano_image_size"] = self.DEFAULT_CONFIG["nano_image_size"]

        thinking_level = sanitized.get("nano_thinking_level", "")
        if thinking_level not in self.VALID_THINKING_LEVELS:
            sanitized["nano_thinking_level"] = self.DEFAULT_CONFIG["nano_thinking_level"]

        quality = sanitized.get("gpt_quality", "")
        if quality not in self.VALID_QUALITIES:
            sanitized["gpt_quality"] = self.DEFAULT_CONFIG["gpt_quality"]

        save_location = sanitized.get("save_location_mode", "")
        if save_location not in self.VALID_SAVE_LOCATIONS:
            sanitized["save_location_mode"] = self.DEFAULT_CONFIG["save_location_mode"]

        timeout = sanitized.get("ai_timeout_minutes", 0)
        if not isinstance(timeout, (int, float)) or timeout < 1 or timeout > 120:
            sanitized["ai_timeout_minutes"] = self.DEFAULT_CONFIG["ai_timeout_minutes"]

        retry_count = sanitized.get("retry_count", 0)
        if not isinstance(retry_count, int) or retry_count < 1 or retry_count > 10:
            sanitized["retry_count"] = self.DEFAULT_CONFIG["retry_count"]

        ai_retry_count = sanitized.get("ai_retry_count", 0)
        if not isinstance(ai_retry_count, int) or ai_retry_count < 1 or ai_retry_count > 10:
            sanitized["ai_retry_count"] = self.DEFAULT_CONFIG["ai_retry_count"]

        return sanitized

    def _atomic_write(self, file_path: str, data: Dict[str, Any]) -> bool:
        """
        原子写入：先写临时文件，再用 os.replace 替换，避免程序中断时写坏配置。
        """
        try:
            temp_file = file_path + ".tmp"
            with open(temp_file, "w", encoding="utf-8") as f:
                json.dump(data, f, indent=4, ensure_ascii=False)
            os.replace(temp_file, file_path)
            return True
        except Exception:
            temp_file = file_path + ".tmp"
            if os.path.exists(temp_file):
                try:
                    os.remove(temp_file)
                except Exception:
                    pass
            return False

    def load_config(self) -> bool:
        if os.path.exists(self._config_file):
            try:
                with open(self._config_file, "r", encoding="utf-8") as f:
                    user_config = json.load(f)
                sanitized = self._sanitize_config(user_config)
                self._config.update(sanitized)
                return True
            except Exception as e:
                self._log(f"加载配置失败: {e}", is_error=True)
                return False
        return False

    def save_config(self) -> bool:
        return self._atomic_write(self._config_file, self._config)

    def load_oss_config(self) -> bool:
        if os.path.exists(self._oss_config_file):
            try:
                with open(self._oss_config_file, "r", encoding="utf-8") as f:
                    user_config = json.load(f)
                self._oss_config.update(user_config)
                return True
            except Exception:
                return False
        return False

    def save_oss_config(self, access_key_id: str = "", access_key_secret: str = "", bucket_name: str = "", endpoint: str = "") -> bool:
        if access_key_id:
            self._oss_config["access_key_id"] = access_key_id
        if access_key_secret:
            self._oss_config["access_key_secret"] = access_key_secret
        if bucket_name:
            self._oss_config["bucket_name"] = bucket_name
        if endpoint:
            self._oss_config["endpoint"] = endpoint
        return self._atomic_write(self._oss_config_file, self._oss_config)

    def get_oss_config(self) -> Dict[str, Any]:
        return dict(self._oss_config)

    def get(self, key: str, default: Any = None) -> Any:
        return self._config.get(key, default)

    def set(self, key: str, value: Any):
        self._config[key] = value

    def get_all(self) -> Dict[str, Any]:
        return dict(self._config)

    def update(self, data: Dict[str, Any]):
        self._config.update(data)

    def get_oss(self, key: str, default: Any = None) -> Any:
        return self._oss_config.get(key, default)

    def set_oss(self, key: str, value: Any):
        self._oss_config[key] = value

    def get_oss_all(self) -> Dict[str, Any]:
        return dict(self._oss_config)

    def update_oss(self, data: Dict[str, Any]):
        self._oss_config.update(data)

    def get_oss_config_for_init(self) -> Dict[str, str]:
        return {
            "access_key_id": self.get_oss("access_key_id", ""),
            "access_key_secret": self.get_oss("access_key_secret", ""),
            "bucket_name": self.get_oss("bucket_name", ""),
            "endpoint": self.get_oss("endpoint", ""),
        }
