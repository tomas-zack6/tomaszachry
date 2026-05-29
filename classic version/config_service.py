import os
import json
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

    def __init__(self):
        self._config: Dict[str, Any] = dict(self.DEFAULT_CONFIG)
        self._oss_config: Dict[str, Any] = dict(self.DEFAULT_OSS_CONFIG)
        self._config_file = self.CONFIG_FILE
        self._oss_config_file = self.OSS_CONFIG_FILE

    def set_config_file(self, path: str):
        self._config_file = path

    def set_oss_config_file(self, path: str):
        self._oss_config_file = path

    def load_config(self) -> bool:
        if os.path.exists(self._config_file):
            try:
                with open(self._config_file, "r", encoding="utf-8") as f:
                    user_config = json.load(f)
                self._config.update(user_config)
                return True
            except Exception as e:
                print(f"加载配置失败: {e}")
                return False
        return False

    def save_config(self) -> bool:
        try:
            with open(self._config_file, "w", encoding="utf-8") as f:
                json.dump(self._config, f, indent=4, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"保存配置失败: {e}")
            return False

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
        try:
            with open(self._oss_config_file, "w", encoding="utf-8") as f:
                json.dump(self._oss_config, f, indent=4, ensure_ascii=False)
            return True
        except Exception as e:
            print(f"保存 OSS 配置失败: {e}")
            return False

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
