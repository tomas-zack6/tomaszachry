import json
import time
import requests
from typing import Optional, Dict, Any, List
from http_client import HttpClient


class NanoAPIClient:
    def __init__(self, api_key: Optional[str] = None):
        self.api_key = api_key
        self.base_url = "https://api.lk888.ai"
        self._client = HttpClient()

    def _build_headers(self) -> Dict[str, str]:
        return {
            "Authorization": f"Bearer {self.api_key}",
            "Content-Type": "application/json",
        }

    def _request(self, method: str, endpoint: str, **kwargs) -> Dict[str, Any]:
        url = f"{self.base_url}{endpoint}"
        max_retries = 2
        retry_delay = 1

        timeout_config = {
            '/v1/media/generate': (10, 90),
            '/v1/media/status': (5, 30),
        }

        timeout = (10, 60)
        for path_prefix, t in timeout_config.items():
            if endpoint.startswith(path_prefix):
                timeout = t
                break

        for attempt in range(max_retries):
            try:
                kwargs['headers'] = self._build_headers()
                kwargs['timeout'] = timeout

                response = self._client.request(method, url, **kwargs)

                if response.status_code >= 400:
                    error_msg = f"HTTP {response.status_code}: {response.text[:500]}"
                    if response.status_code == 429 and attempt < max_retries - 1:
                        wait_time = retry_delay * (attempt + 1)
                        time.sleep(wait_time)
                        continue
                    raise Exception(error_msg)

                json_data = response.json()

                if isinstance(json_data, dict):
                    code = json_data.get("code")
                    if code and code != 200:
                        error_msg = json_data.get("msg") or json_data.get("message") or "未知错误"
                        error_data = json_data.get("data", {})
                        if isinstance(error_data, dict):
                            detail = error_data.get("详情") or error_data.get("detail") or error_data.get("error")
                            if detail:
                                error_msg = f"{error_msg}: {detail}"
                        raise Exception(f"API 错误 (code={code}): {error_msg}")

                return json_data

            except requests.exceptions.ConnectionError as e:
                error_detail = str(e)
                if "10054" in error_detail or "ConnectionResetError" in error_detail:
                    if attempt < max_retries - 1:
                        wait_time = retry_delay * (attempt + 1)
                        time.sleep(wait_time)
                        continue
                    else:
                        raise Exception(f"网络连接失败：服务器强制断开连接。请检查网络连接或稍后重试。(已重试{max_retries}次)")
                else:
                    raise Exception(f"网络连接错误：{error_detail}")

            except requests.exceptions.Timeout as e:
                if attempt < max_retries - 1:
                    wait_time = retry_delay * (attempt + 1)
                    time.sleep(wait_time)
                    continue
                else:
                    raise Exception(f"请求超时：服务器响应超时。(已重试{max_retries}次)")

            except requests.exceptions.RequestException as e:
                raise Exception(f"网络请求失败：{e}")
            except json.JSONDecodeError as e:
                raise Exception(f"响应数据格式错误：无法解析服务器返回的数据")
            except Exception as e:
                raise

    def generate_media(
        self,
        prompt: str,
        images: Optional[List[str]] = None,
        aspect_ratio: str = "1:1",
        image_size: str = "2K",
        thinking_level: Optional[str] = None,
        quality: str = "auto",
        count: int = 1,
        model: Optional[str] = None,
    ) -> Dict[str, Any]:
        model_name = model or "gemini-3.1-flash-image-preview"

        if model_name in ["gpt-image-1.5-all", "gpt-image-2-all", "gpt-image-2"]:
            data = {
                "background": "opaque",
                "model": model_name,
                "n": count,
                "prompt": prompt,
                "quality": quality,
                "size": aspect_ratio,
            }
            if images and len(images) > 0:
                data["images"] = images
        else:
            data = {
                "model": model_name,
                "prompt": prompt,
                "count": count,
                "params": {
                    "aspectRatio": aspect_ratio,
                    "imageSize": image_size,
                },
            }

            if thinking_level and model_name != "gemini-3-pro-image-preview":
                data["params"]["thinkingLevel"] = thinking_level

            if images and len(images) > 0:
                data["params"]["images"] = images

        return self._request("POST", "/v1/media/generate", json=data)

    def get_task_status(self, task_id: str) -> Dict[str, Any]:
        return self._request("GET", "/v1/media/status", params={"task_id": task_id})

    def get_balance(self) -> Dict[str, Any]:
        return self._request("GET", "/v1/user/balance")
