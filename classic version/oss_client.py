import os
import time
from typing import Optional, Tuple, Dict, Any


class OSSClient:
    def __init__(self, config: Optional[Dict[str, str]] = None):
        self._config = config or {}
        self._auth = None
        self._bucket = None
        self._initialized = False

    def initialize(self, config: Dict[str, str]) -> bool:
        self._config = config
        try:
            import oss2
            access_key_id = config.get("access_key_id", "")
            access_key_secret = config.get("access_key_secret", "")
            bucket_name = config.get("bucket_name", "")
            endpoint = config.get("endpoint", "")

            if not all([access_key_id, access_key_secret, bucket_name, endpoint]):
                return False

            self._auth = oss2.Auth(access_key_id, access_key_secret)
            self._bucket = oss2.Bucket(self._auth, endpoint, bucket_name)
            self._initialized = True
            return True
        except Exception as e:
            print(f"[OSS] 初始化失败：{e}")
            self._initialized = False
            return False

    def is_initialized(self) -> bool:
        return self._initialized and self._bucket is not None

    def upload_file(self, file_path: str) -> Tuple[Optional[str], Optional[str]]:
        if not self._initialized or not self._bucket:
            return None, "OSS 未初始化"

        if not os.path.exists(file_path):
            return None, f"文件不存在: {file_path}"

        try:
            ext = os.path.splitext(file_path)[1]
            timestamp = int(time.time() * 1000)
            object_name = f"{timestamp}{ext}"
            object_key = f"AIphotos/{object_name}"

            with open(file_path, 'rb') as f:
                file_content = f.read()

            content_types = {
                '.jpg': 'image/jpeg',
                '.jpeg': 'image/jpeg',
                '.png': 'image/png',
                '.gif': 'image/gif',
                '.webp': 'image/webp',
                '.bmp': 'image/bmp'
            }
            content_type = content_types.get(ext.lower(), 'application/octet-stream')

            self._bucket.put_object(object_key, file_content, headers={'Content-Type': content_type})

            import oss2
            self._bucket.put_object_acl(object_key, oss2.OBJECT_ACL_PUBLIC_READ)

            endpoint = self._config.get("endpoint", "")
            bucket_name = self._config.get("bucket_name", "")
            oss_domain = endpoint.replace("https://", "").replace("http://", "")
            oss_url = f"https://{bucket_name}.{oss_domain}/{object_key}"

            return oss_url, None

        except Exception as e:
            return None, f"上传失败: {e}"

    def upload_image(self, image_path: str) -> Tuple[Optional[str], Optional[str]]:
        return self.upload_file(image_path)
