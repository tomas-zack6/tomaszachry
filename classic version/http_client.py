import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry
from typing import Optional, Dict, Any


class HttpClient:
    _instance: Optional['HttpClient'] = None

    def __new__(cls):
        if cls._instance is None:
            cls._instance = super().__new__(cls)
            cls._instance._initialized = False
        return cls._instance

    def __init__(self):
        if self._initialized:
            return
        self._initialized = True
        self._session = requests.Session()
        adapter = HTTPAdapter(
            pool_connections=50,
            pool_maxsize=100,
            max_retries=Retry(
                total=2,
                backoff_factor=0.5,
                status_forcelist=[429, 500, 502, 503, 504]
            ),
            pool_block=False
        )
        self._session.mount('http://', adapter)
        self._session.mount('https://', adapter)
        self._session.headers.update({
            'User-Agent': 'YumAI/3.0',
            'Accept': 'application/json',
        })

    def get_session(self) -> requests.Session:
        return self._session

    def request(self, method: str, url: str, **kwargs) -> requests.Response:
        timeout = kwargs.pop('timeout', (10, 120))
        headers = kwargs.pop('headers', {})
        kwargs['timeout'] = timeout
        if headers:
            kwargs['headers'] = headers
        response = self._session.request(method, url, **kwargs)
        response.raise_for_status()
        return response

    def get(self, url: str, **kwargs) -> requests.Response:
        return self.request('GET', url, **kwargs)

    def post(self, url: str, **kwargs) -> requests.Response:
        return self.request('POST', url, **kwargs)

    def close(self):
        if self._session:
            self._session.close()
