"""ASGI entrypoint for Uvicorn and production-style local containers."""

from trademind.main import create_app

app = create_app()
