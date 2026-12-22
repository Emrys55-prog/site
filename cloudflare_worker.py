import asyncio
import os
from urllib.parse import urlsplit

from sqlalchemy.engine import URL
from workers import WorkerEntrypoint

_initialized = False
_app = None
_database_lock = asyncio.Lock()

_APP_SETTINGS = (
    "ADMIN_PATH",
    "ADMIN_USER",
    "ADMIN_PASSWORD",
    "ALERT_EMAIL",
    "CONTACT_TO",
    "ENABLE_DOCS",
    "PAYMENTS_API_KEY",
    "PAYMENTS_API_URL",
    "PAYMENTS_ENABLED",
    "PAYMENTS_FAKE",
    "PAYMENTS_STATUS_URL",
    "SITE_NOINDEX",
    "SMTP_HOST",
    "SMTP_PASSWORD",
    "SMTP_PORT",
    "SMTP_USER",
    "TELEGRAM_BOT_TOKEN",
    "TELEGRAM_CHAT_ID",
    "WEBHOOK_SECRET",
)


def _initialize(env, request):
    global _initialized, _app
    if _initialized:
        return _app

    hyperdrive = env.HYPERDRIVE
    database_url = URL.create(
        "postgresql+psycopg",
        username=str(hyperdrive.user),
        password=str(hyperdrive.password),
        host=str(hyperdrive.host),
        port=int(hyperdrive.port),
        database=str(hyperdrive.database),
        query={"sslmode": "disable"},
    )
    os.environ["CLOUDFLARE_WORKERS"] = "1"
    os.environ["DATABASE_URL"] = database_url.render_as_string(hide_password=False)
    for key in _APP_SETTINGS:
        value = getattr(env, key, None)
        if value is not None:
            os.environ[key] = str(value)
    site_url = getattr(env, "SITE_URL", None)
    os.environ["SITE_URL"] = str(site_url) if site_url else urlsplit(str(request.url))._replace(path="", query="", fragment="").geturl().rstrip("/")

    from app import cms, db

    db.configure(os.environ["DATABASE_URL"])
    cms.seed_defaults()

    from app.main import app

    _app = app
    _initialized = True
    return _app


class Default(WorkerEntrypoint):
    async def fetch(self, request):
        import asgi

        app = _initialize(self.env, request)

        async def serialized_app(scope, receive, send):
            if scope["type"] == "http":
                async with _database_lock:
                    await app(scope, receive, send)
            else:
                await app(scope, receive, send)

        return await asgi.fetch(serialized_app, request.js_object, self.env)
