import os
import threading
from typing import Dict, Optional


class FileNamingService:
    def __init__(self):
        self._counters: Dict[str, int] = {}
        self._lock = threading.Lock()

    def get_next_counter(self, key: str) -> int:
        with self._lock:
            counter = self._counters.get(key, 0) + 1
            self._counters[key] = counter
            return counter

    def resolve_save_path(
        self,
        source_path: str,
        save_suffix: str = "Nano",
        save_location_mode: str = "original",
        save_folder_name: str = "AI优化",
    ) -> str:
        source_dir = os.path.dirname(source_path)
        source_name = os.path.splitext(os.path.basename(source_path))[0]
        source_ext = os.path.splitext(source_path)[1]

        if save_location_mode == "new_folder":
            target_dir = os.path.join(source_dir, save_folder_name)
        else:
            target_dir = source_dir

        os.makedirs(target_dir, exist_ok=True)

        base_name = f"{source_name}_{save_suffix}"
        save_path = os.path.join(target_dir, f"{base_name}{source_ext}")

        counter_key = f"{target_dir}_{base_name}"
        counter = self.get_next_counter(counter_key)

        if counter > 1:
            save_path = os.path.join(target_dir, f"{base_name}_{counter}{source_ext}")

        while os.path.exists(save_path):
            counter += 1
            self._counters[counter_key] = counter
            save_path = os.path.join(target_dir, f"{base_name}_{counter}{source_ext}")

        return save_path

    def check_duplicate_in_directory(
        self,
        source_path: str,
        save_suffix: str = "Nano",
        save_location_mode: str = "original",
        save_folder_name: str = "AI优化",
    ) -> Optional[str]:
        source_dir = os.path.dirname(source_path)
        source_name = os.path.splitext(os.path.basename(source_path))[0]
        source_ext = os.path.splitext(source_path)[1]

        if save_location_mode == "new_folder":
            target_dir = os.path.join(source_dir, save_folder_name)
        else:
            target_dir = source_dir

        if not os.path.exists(target_dir):
            return None

        pattern_prefix = f"{source_name}_{save_suffix}"

        for filename in os.listdir(target_dir):
            if filename.startswith(pattern_prefix) and filename.endswith(source_ext):
                return os.path.join(target_dir, filename)

        return None
