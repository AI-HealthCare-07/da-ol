from datetime import datetime

from pydantic import BaseModel


class ServerLogItem(BaseModel):
    id: int
    level: str
    logger_name: str
    method: str
    path: str
    status_code: int
    latency_ms: int | None
    error_type: str | None
    at: str | None
    app_at: str | None
    user_id: int | None
    created_at: datetime


class ServerLogListResponse(BaseModel):
    items: list[ServerLogItem]
