class PipelineError(Exception):
    """Base exception for all pipeline errors"""
    def __init__(self, message: str, stage: str = "", task_uid: str = ""):
        super().__init__(message)
        self.message = message
        self.stage = stage
        self.task_uid = task_uid


class UploadError(PipelineError):
    """Raised when OSS upload fails"""
    def __init__(self, message: str, task_uid: str = ""):
        super().__init__(message, stage="upload", task_uid=task_uid)


class SubmitError(PipelineError):
    """Raised when API submit fails"""
    def __init__(self, message: str, task_uid: str = ""):
        super().__init__(message, stage="submit", task_uid=task_uid)


class PollError(PipelineError):
    """Raised when polling task status fails"""
    def __init__(self, message: str, task_uid: str = ""):
        super().__init__(message, stage="poll", task_uid=task_uid)


class TimeoutError(PipelineError):
    """Raised when task times out"""
    def __init__(self, message: str, task_uid: str = ""):
        super().__init__(message, stage="poll", task_uid=task_uid)


class DownloadError(PipelineError):
    """Raised when download/save fails"""
    def __init__(self, message: str, task_uid: str = ""):
        super().__init__(message, stage="download", task_uid=task_uid)


class ConfigError(PipelineError):
    """Raised when configuration is invalid"""
    def __init__(self, message: str):
        super().__init__(message, stage="config")


class NetworkError(PipelineError):
    """Raised when network connection fails"""
    def __init__(self, message: str, task_uid: str = ""):
        super().__init__(message, stage="network", task_uid=task_uid)


class APIError(PipelineError):
    """Raised when API returns error response"""
    def __init__(self, message: str, status_code: int = 0, task_uid: str = ""):
        super().__init__(message, stage="api", task_uid=task_uid)
        self.status_code = status_code
