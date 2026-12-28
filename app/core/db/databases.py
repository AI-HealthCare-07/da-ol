from fastapi import FastAPI
from tortoise import Tortoise
from tortoise.contrib.fastapi import register_tortoise

from app.core import config

TORTOISE_APP_MODELS = [
    "aerich.models",
    "app.models.users",
    "app.models.documents",
    "app.models.drugs",
    "app.models.prescriptions",
    "app.models.intake",
    "app.models.garden",
    "app.models.rag",
    "app.models.guides",
    "app.models.chats",
    "app.models.feedbacks",
    "app.models.llm_logs",
    "app.models.visit_questions",
    "app.models.notifications",
    "app.models.server_logs",
]

TORTOISE_ORM = {
    "connections": {
        "default": {
            "engine": "tortoise.backends.asyncpg",
            "credentials": {
                "host": config.DB_HOST,
                "port": config.DB_PORT,
                "user": config.DB_USER,
                "password": config.DB_PASSWORD,
                "database": config.DB_NAME,
                "timeout": config.DB_CONNECT_TIMEOUT,  # asyncpg 접속 타임아웃(초)
                "maxsize": config.DB_CONNECTION_POOL_MAXSIZE,
            },
        },
    },
    "apps": {
        "models": {
            "models": TORTOISE_APP_MODELS,
        },
    },
    "timezone": "Asia/Seoul",
}


def initialize_tortoise(app: FastAPI) -> None:
    Tortoise.init_models(TORTOISE_APP_MODELS, "models")
    register_tortoise(app, config=TORTOISE_ORM)
