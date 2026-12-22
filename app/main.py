import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from functools import wraps
from inspect import iscoroutinefunction
from pathlib import Path
from typing import Literal
from xml.sax.saxutils import escape

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from jinja2 import DictLoader
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select, text
from sqlalchemy.exc import SQLAlchemyError
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import cms, db, markup
from app.content import CONTENT_PAGES, SOCIAL_LINKS
from app.mailer import MailNotConfigured, send_contact_email
from app.models import Article, ContactMessage, Faq, Payment, Project, Review, SitePage, utcnow
from app.payments_client import (
    STATUS_MAP,
    PaymentsError,
    PaymentsNotConfigured,
    normalize_phone,
    query_payment_status,
    request_stk_push,
)
from app.notify import alert
from app.ratelimit import limiter
from app.security import ADMIN_PATH, apply_security_headers, is_admin_path, require_admin, verify_signature

try:  # load settings from .env when running locally
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass

logger = logging.getLogger("techyamacraw")
ADMIN = ADMIN_PATH   # the private admin address (default /MOM, change with ADMIN_PATH in .env)

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
ICONS_DIR = STATIC_DIR / "icons"

SITE_URL = os.getenv("SITE_URL", "https://techyamacraw.co.ke").rstrip("/")
SITE_NAME = "Techyamacraw"
ENABLE_DOCS = os.getenv("ENABLE_DOCS") == "1"


@asynccontextmanager
async def lifespan(_app):
    if os.getenv("CLOUDFLARE_WORKERS") == "1":
        yield
        return
    db.configure()
    cms.seed_defaults()  # starter FAQs and draft articles, once
    yield


app = FastAPI(
    title=SITE_NAME,
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,   # API docs are off unless you turn them on
    redoc_url=None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)


def _worker_endpoint(endpoint):
    if os.getenv("CLOUDFLARE_WORKERS") != "1" or iscoroutinefunction(endpoint):
        return endpoint

    @wraps(endpoint)
    async def call_directly(*args, **kwargs):
        return endpoint(*args, **kwargs)

    return call_directly


def _wrap_route_decorator(method):
    register_route = getattr(app, method)

    def route(*args, **kwargs):
        register_endpoint = register_route(*args, **kwargs)

        def register(endpoint):
            return register_endpoint(_worker_endpoint(endpoint))

        return register

    return route


app.get = _wrap_route_decorator("get")
app.post = _wrap_route_decorator("post")
_add_api_route = app.add_api_route


def _add_worker_api_route(path, endpoint, *args, **kwargs):
    return _add_api_route(path, _worker_endpoint(endpoint), *args, **kwargs)


app.add_api_route = _add_worker_api_route

# ---------- SETTINGS ----------
WHATSAPP_URL = "https://wa.me/254725951925?text=Hi%20Emmanuel%2C%20I%27d%20like%20to%20discuss%20a%20project"
CV_FILE = STATIC_DIR / "files" / "Emmanuel-Juma-Odero-CV.pdf"
PAY_MIN = 1
PAY_MAX = 150_000
HOME_REVIEW_COUNT = 5
PUBLIC_ID = re.compile(r"[0-9a-f]{32}")

ACTIVE_SOCIAL = []
for _s in SOCIAL_LINKS:
    _url = _s["url"].replace("{whatsapp}", WHATSAPP_URL)
    if _url:
        ACTIVE_SOCIAL.append({**_s, "url": _url})


def asset(path: str) -> str:
    """URL for a static file with a version that changes whenever the file changes."""
    if os.getenv("CLOUDFLARE_WORKERS") == "1":
        return f"/static/{path}?v=1"
    file = STATIC_DIR / path
    version = int(file.stat().st_mtime) if file.exists() else 0
    return f"/static/{path}?v={version}"


def base_context(request: Request) -> dict:
    """Values every template can use."""
    return {
        "csp_nonce": getattr(request.state, "csp_nonce", ""),
        "site_url": SITE_URL,
        "site_name": SITE_NAME,
        "social_links": ACTIVE_SOCIAL,
        "admin_url": ADMIN,
        "og_image": f"{SITE_URL}/static/images/og-image.png",
        "year": datetime.now().year,
    }


templates = Jinja2Templates(directory=BASE_DIR / "templates", context_processors=[base_context])
if os.getenv("CLOUDFLARE_WORKERS") == "1":
    from app.cloudflare_templates import TEMPLATE_SOURCES

    templates.env.loader = DictLoader(TEMPLATE_SOURCES)
templates.env.globals["asset"] = asset
templates.env.globals["WHATSAPP_URL"] = WHATSAPP_URL
templates.env.filters["month_year"] = lambda d: datetime.strptime(d, "%Y-%m-%d").strftime("%b %Y")
templates.env.filters["long_date"] = lambda d: datetime.strptime(d, "%Y-%m-%d").strftime("%d %B %Y").lstrip("0")


async def _alert_task(*args, **kwargs):
    if os.getenv("CLOUDFLARE_WORKERS") == "1":
        alert(*args, **kwargs)
    else:
        await run_in_threadpool(alert, *args, **kwargs)


# ---------- PAGE DATA ----------
PAGES = {
    "/": {
        "title": "Techyamacraw — Emmanuel Juma Odero",
        "description": "Emmanuel Juma Odero builds M-Pesa and Daraja API integrations and backend systems for Kenyan businesses. Nairobi-based.",
    },
    "/crawpay": {
        "title": "CrawPay — M-Pesa payment gateway in development | Techyamacraw",
        "description": "CrawPay is a multi-tenant M-Pesa payment gateway being built by Techyamacraw: STK Push, callbacks and merchant webhooks in one backend.",
    },
    "/projects": {
        "title": "Projects — Techyamacraw",
        "description": "Selected work by Techyamacraw: an M-Pesa payments platform and the CrawPay gateway.",
    },
    "/reviews": {
        "title": "Client reviews — Techyamacraw",
        "description": "Reviews from clients who paid through Techyamacraw, left after a completed M-Pesa payment.",
    },
    "/articles": {
        "title": "Articles on M-Pesa, Daraja and payment systems | Techyamacraw",
        "description": "Practical articles on M-Pesa integration, Daraja callbacks and building reliable payment systems.",
    },
    "/privacy": {
        "title": "Privacy notice — Techyamacraw",
        "description": "What personal information Techyamacraw collects through its forms, why, how long it is kept, and your rights.",
    },
}
BUILTIN_PROJECTS = [
    {"name": "CrawPay", "tag": "Payment gateway", "status": "Under development",
     "summary": "A multi-tenant M-Pesa gateway: STK Push, callbacks and merchant webhooks.",
     "url": "/crawpay", "icon": "crawpay"},
    {"name": "Multi-tenant Daraja system", "tag": "M-Pesa platform", "status": "In production",
     "summary": "STK Push platform with a client dashboard and transaction records.",
     "url": "/case-studies/daraja-platform", "icon": "daraja"},
]

def all_projects() -> list[dict]:
    """The hand-built projects first, then projects published in the admin."""
    return BUILTIN_PROJECTS + cms.published_projects()


LEGACY_PHP = {"index": "/", "paynexa": "/crawpay", "crawpay": "/crawpay", "projects": "/projects"}

ROOT_FILES = [
    "favicon.svg", "favicon.ico", "favicon-96x96.png", "apple-touch-icon.png",
    "site.webmanifest", "web-app-manifest-192x192.png", "web-app-manifest-512x512.png",
]


# ---------- HELPERS ----------
def render(request: Request, template: str, path: str, *, meta: dict | None = None, **extra):
    """Render a page with its own title, description and canonical URL."""
    page = meta or PAGES[path]
    noindex = bool(extra.pop("noindex", False) or page.get("draft", False))
    context = {
        "title": page["title"],
        "description": page["description"],
        "canonical": SITE_URL + path,
        "noindex": noindex,
        "og_type": extra.pop("og_type", "website"),
        **extra,
    }
    return templates.TemplateResponse(request, template, context)


def breadcrumb_ld(crumbs):
    return {
        "@context": "https://schema.org",
        "@type": "BreadcrumbList",
        "itemListElement": [
            {"@type": "ListItem", "position": i, "name": name, "item": SITE_URL + url}
            for i, (name, url) in enumerate(crumbs, start=1)
        ],
    }


def org_ld():
    return {
        "@context": "https://schema.org",
        "@type": "Organization",
        "name": SITE_NAME,
        "url": f"{SITE_URL}/",
        "email": "hello@techyamacraw.co.ke",
        "areaServed": "KE",
    }


def client_ip(request: Request) -> str:
    return request.headers.get("cf-connecting-ip") or (request.client.host if request.client else "unknown")


def fail(status: int, message: str, errors: dict | None = None) -> JSONResponse:
    return JSONResponse({"ok": False, "message": message, "errors": errors or {}}, status_code=status)


def clean_text(value: str) -> str:
    return re.sub(r"[\x00-\x08\x0b-\x1f\x7f]", "", value or "").strip()


def mask_phone(phone: str) -> str:
    return phone[:4] + "****" + phone[-3:]


# ---------- REVIEW DATA (from the database) ----------
def approved_reviews() -> list[dict]:
    with db.session() as s:
        rows = s.execute(
            select(Review, Payment.source).join(Payment, Review.payment_id == Payment.id)
            .where(Review.status == "approved").order_by(Review.created_at.desc())).all()
        return [
            {"name": r.name or "Client", "rating": r.rating, "text": r.text or "",
             "date": r.created_at.strftime("%Y-%m-%d"), "verified": source != "manual"}
            for r, source in rows
        ]


def review_stats(rows: list[dict]):
    """Average rating and a 5-to-1 star breakdown, or None when there are no ratings."""
    count = len(rows)
    if not count:
        return None
    average = round(sum(r["rating"] for r in rows) / count, 1)
    distribution = []
    for stars in (5, 4, 3, 2, 1):
        n = sum(1 for r in rows if r["rating"] == stars)
        distribution.append({"stars": stars, "count": n, "pct": round(n * 100 / count)})
    return {"count": count, "average": average, "rounded": round(average), "distribution": distribution}


def is_indexable(path: str) -> bool:
    """Pages for the sitemap. Thin or draft pages are left out."""
    if path == "/reviews":
        return bool(approved_reviews())
    if path == "/articles":
        return bool(cms.published_articles(1))
    return not PAGES[path].get("draft", False)


# ---------- MIDDLEWARE ----------
@app.middleware("http")
async def security_headers(request: Request, call_next):
    request.state.csp_nonce = secrets.token_urlsafe(16)
    response = await call_next(request)
    apply_security_headers(request, response)
    if os.getenv("SITE_NOINDEX") == "1":
        response.headers["X-Robots-Tag"] = "noindex, nofollow"
    return response


# ---------- PAGES ----------
@app.get("/", include_in_schema=False)
def home(request: Request):
    rows = approved_reviews()
    cards = [r for r in rows if r["text"]]
    return render(
        request, "home.html", "/",
        projects=all_projects()[:4],
        reviews=cards[:HOME_REVIEW_COUNT],
        review_total=len(cards),
        stats=review_stats(rows),
        pay_min=PAY_MIN, pay_max=PAY_MAX,
        articles=cms.published_articles(3),
        faqs=cms.faq_list(),
        ld_blocks=[org_ld()],
    )


@app.get("/crawpay", include_in_schema=False)
def crawpay(request: Request):
    return render(request, "crawpay.html", "/crawpay",
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Projects", "/projects"), ("CrawPay", "/crawpay")])])


@app.get("/projects", include_in_schema=False)
def projects(request: Request):
    return render(request, "projects.html", "/projects", projects=all_projects(),
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Projects", "/projects")])])


def render_project(request: Request, project: dict, preview: bool = False):
    path = f"/projects/{project['slug']}"
    meta = {"title": f"{project['name']} | Techyamacraw", "description": project["summary"] or f"{project['name']}, a project by Techyamacraw."}
    blocks = [] if preview else [breadcrumb_ld([("Home", "/"), ("Projects", "/projects"), (project["name"], path)])]
    return render(request, "project.html", path, meta=meta, project=project, preview=preview, noindex=preview, ld_blocks=blocks)


@app.get("/projects/{slug}", include_in_schema=False)
def project_page(slug: str, request: Request):
    with db.session() as s:
        p = s.scalar(select(Project).where(Project.slug == slug, Project.status == "published"))
        if p is None:
            raise HTTPException(status_code=404)
        return render_project(request, cms.project_dict(p, with_body=True))


@app.get("/reviews", include_in_schema=False)
def reviews_page(request: Request):
    rows = approved_reviews()
    cards = [r for r in rows if r["text"]]
    return render(request, "reviews.html", "/reviews", reviews=cards, stats=review_stats(rows), noindex=not rows)


@app.get("/privacy", include_in_schema=False)
def privacy(request: Request):
    return render(request, "privacy.html", "/privacy",
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Privacy notice", "/privacy")])])


def render_content_page(request: Request, path: str, preview: bool = False):
    page = cms.get_page(path)
    blocks = [] if (page["draft"] or preview) else [breadcrumb_ld(page["crumbs"])]
    meta = {"title": page["title"], "description": page["description"], "draft": page["draft"]}
    return render(request, "page.html", path, meta=meta, page=page, preview=preview, noindex=preview, ld_blocks=blocks)


def _content_handler(path: str):
    def handler(request: Request):
        return render_content_page(request, path)
    return handler


for _path in CONTENT_PAGES:
    app.add_api_route(_path, _content_handler(_path), methods=["GET"], include_in_schema=False)


@app.get("/articles", include_in_schema=False)
def articles_index(request: Request):
    items = cms.published_articles()
    return render(request, "articles.html", "/articles", articles=items, noindex=not items,
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Articles", "/articles")])])


def render_article(request: Request, item: dict, preview: bool = False):
    path = f"/articles/{item['slug']}"
    blocks = []
    if not preview:
        blocks = [
            breadcrumb_ld([("Home", "/"), ("Articles", "/articles"), (item["title"], path)]),
            {"@context": "https://schema.org", "@type": "Article", "headline": item["title"],
             "description": item["description"], "datePublished": item["date"], "dateModified": item["modified"],
             "author": {"@type": "Person", "name": "Emmanuel Juma Odero"}, "mainEntityOfPage": SITE_URL + path},
        ]
    related = [a for a in cms.published_articles(4) if a["slug"] != item["slug"]][:3]
    return render(request, "article.html", path,
                  meta={"title": item["title"] + " | Techyamacraw", "description": item["description"]},
                  article=item, related=related, preview=preview, noindex=preview, og_type="article", ld_blocks=blocks)


@app.get("/articles/{slug}", include_in_schema=False)
def article(slug: str, request: Request):
    with db.session() as s:
        a = s.scalar(select(Article).where(Article.slug == slug, Article.status == "published"))
        if a is None:
            raise HTTPException(status_code=404)
        return render_article(request, cms.article_dict(a, with_body=True))


@app.get("/cv", include_in_schema=False)
def download_cv():
    if not CV_FILE.is_file():
        raise HTTPException(status_code=404)
    return FileResponse(CV_FILE, media_type="application/pdf", filename=CV_FILE.name)


# ---------- API: forms ----------
FRIENDLY = {
    "name": "Please enter your name (2 to 80 characters).",
    "email": "Please enter a valid email address.",
    "message": "Please write at least 10 characters (2000 at most).",
    "phone": "Enter a valid Kenyan number, like 0712345678.",
    "amount": f"Enter an amount between KES {PAY_MIN:,} and KES {PAY_MAX:,}.",
    "consent": "Please confirm this is your own number.",
    "rating": "Please choose a rating from 1 to 5 stars.",
    "text": "Your comment can be up to 1000 characters.",
    "payment_id": "This review link is not valid.",
    "reason": "Please keep this under 80 characters.",
}


class ContactIn(BaseModel):
    name: str = Field(min_length=2, max_length=80)
    email: EmailStr
    message: str = Field(min_length=10, max_length=2000)
    website: str = ""  # honeypot: real visitors never fill this in


class PayIn(BaseModel):
    reason: str = Field(default="", max_length=80)  # invoice number or what the payment is for (optional)
    phone: str = Field(max_length=20)
    amount: int  # the allowed range is checked in the route, so every error shows at once
    consent: bool = False


class AdminReviewIn(BaseModel):
    name: str = Field(default="", max_length=60)
    rating: int = Field(ge=1, le=5)
    text: str = Field(min_length=3, max_length=1000)


class ReviewIn(BaseModel):
    payment_id: str = Field(min_length=32, max_length=32)
    rating: int = Field(ge=1, le=5)
    name: str = Field(default="", max_length=60)
    text: str = Field(default="", max_length=1000)


@app.exception_handler(RequestValidationError)
async def validation_error(request: Request, exc: RequestValidationError):
    if not (request.url.path.startswith("/api/") or is_admin_path(request.url.path)):
        return await request_validation_exception_handler(request, exc)
    errors = {}
    for e in exc.errors():
        field = str(e["loc"][-1]) if e["loc"] else "form"
        errors.setdefault(field, FRIENDLY.get(field, "Please check this field."))
    return fail(422, "Please check the highlighted fields.", errors)


@app.post("/api/contact", include_in_schema=False)
def contact(payload: ContactIn, request: Request, background: BackgroundTasks):
    if payload.website:  # a bot filled the hidden field: pretend it worked
        return {"ok": True, "message": "Thanks! Your message has been received."}
    if not limiter.allow(f"contact:{client_ip(request)}", 5, 3600):
        return fail(429, "Too many messages from this connection. Please try again later.")

    name = " ".join(payload.name.split())
    try:  # save first, so a failed email never loses a message
        with db.session() as s:
            msg = ContactMessage(name=name, email=str(payload.email), message=clean_text(payload.message))
            s.add(msg)
            s.commit()
            message_id = msg.id
    except Exception:
        logger.exception("Could not save contact message")
        return fail(502, "Your message could not be saved. Please try WhatsApp or email me directly.")

    try:
        send_contact_email(name, str(payload.email), clean_text(payload.message))
        with db.session() as s:
            row = s.get(ContactMessage, message_id)
            row.emailed = True
            s.commit()
    except MailNotConfigured:
        pass  # saved in the database; read it on the admin page
    except Exception:
        logger.exception("Contact email failed")
    snippet = clean_text(payload.message)[:300]
    background.add_task(_alert_task, f"New message from {name} <{payload.email}>:\n{snippet}", False)
    return {"ok": True, "message": "Thanks! Your message has been received. I will reply within a day."}


def _set_payment(public_id: str, **fields) -> None:
    with db.session() as s:
        p = s.scalar(select(Payment).where(Payment.public_id == public_id))
        if p is not None:
            for key, value in fields.items():
                setattr(p, key, value)
            s.commit()


@app.post("/api/pay", include_in_schema=False)
def pay(payload: PayIn, request: Request):
    if os.getenv("PAYMENTS_ENABLED") != "1":
        return fail(503, "Payments are temporarily unavailable.")

    phone = normalize_phone(payload.phone)
    errors = {}
    if phone is None:
        errors["phone"] = FRIENDLY["phone"]
    if not (PAY_MIN <= payload.amount <= PAY_MAX):
        errors["amount"] = FRIENDLY["amount"]
    if not payload.consent:
        errors["consent"] = FRIENDLY["consent"]
    if errors:
        return fail(422, "Please check the highlighted fields.", errors)

    ip_ok = limiter.allow(f"pay-ip:{client_ip(request)}", 5, 900)
    phone_ok = limiter.allow(f"pay-phone:{phone}", 3, 3600)
    if not (ip_ok and phone_ok):
        return fail(429, "Too many attempts. Please wait a while and try again.")

    public_id = secrets.token_hex(16)
    reason = " ".join(clean_text(payload.reason).split())[:80] or None
    with db.session() as s:  # record the attempt first, so a webhook can always find it
        s.add(Payment(public_id=public_id, phone_masked=mask_phone(phone), amount=payload.amount, reason=reason))
        s.commit()

    try:
        result = request_stk_push(phone, payload.amount, reference=public_id)
    except PaymentsNotConfigured:
        _set_payment(public_id, status="failed")
        return fail(503, "Payments are not connected yet. Please contact me on WhatsApp.")
    except PaymentsError:
        logger.exception("STK push failed")
        _set_payment(public_id, status="failed")
        return fail(502, "The payment request could not be sent. Please try again or contact me.")

    gateway_ref = None
    if isinstance(result, dict):
        gateway_ref = result.get("checkout_request_id") or result.get("CheckoutRequestID")
    if gateway_ref:
        _set_payment(public_id, gateway_ref=str(gateway_ref)[:100])
    return {"ok": True, "payment_id": public_id,
            "message": "Check your phone and enter your M-Pesa PIN to complete the payment."}


def payment_notice(p: Payment) -> str:
    text = f"Payment received: KES {p.amount:,} from {p.phone_masked}"
    if p.reason:
        text += f' for "{p.reason}"'
    if p.receipt:
        text += f" (receipt {p.receipt})"
    return text


def apply_payment_result(reference: str, status: str, amount=None, receipt=None):
    """Apply a result from the M-Pesa app. Safe to repeat; never moves a completed payment back.

    Returns (result, notice). The notice is set only at the moment a payment completes.
    """
    new = STATUS_MAP.get((status or "").lower())
    if new is None:
        return "ignored", None
    with db.session() as s:
        p = s.scalar(select(Payment).where((Payment.public_id == reference) | (Payment.gateway_ref == reference)))
        if p is None:
            return "unknown", None
        if p.status == "completed":
            return "ok", None
        if new == "completed" and amount is not None:
            try:
                if int(amount) != p.amount:
                    return "amount_mismatch", None
            except (TypeError, ValueError):
                return "amount_mismatch", None
        p.status = new
        notice = None
        if new == "completed":
            p.completed_at = utcnow()
            p.receipt = (str(receipt)[:40] if receipt else None)
            notice = payment_notice(p)
        s.commit()
        return "ok", notice


@app.post("/api/webhooks/mpesa", include_in_schema=False)
async def mpesa_webhook(request: Request, background: BackgroundTasks):
    """The M-Pesa app calls this when a payment finishes. The body must be signed (HMAC-SHA256)."""
    secret = os.getenv("WEBHOOK_SECRET")
    if not secret:
        return fail(503, "Webhook is not configured.")
    body = await request.body()
    if len(body) > 10_000:
        return fail(413, "Request too large.")
    if not verify_signature(secret, body, request.headers.get("x-signature", "")):
        return fail(401, "Invalid signature.")
    try:
        data = json.loads(body)
        reference = str(data["reference"])
    except (ValueError, KeyError, TypeError):
        return fail(400, "Invalid payload.")
    args = (reference, str(data.get("status", "")), data.get("amount"), data.get("receipt"))
    if os.getenv("CLOUDFLARE_WORKERS") == "1":
        result, notice = apply_payment_result(*args)
    else:
        result, notice = await run_in_threadpool(apply_payment_result, *args)
    if notice:
        background.add_task(_alert_task, notice)
    if result == "unknown":
        return fail(404, "Unknown reference.")
    if result == "amount_mismatch":
        return fail(409, "Amount does not match.")
    return {"ok": True, "result": result}


@app.get("/api/pay/{public_id}/status", include_in_schema=False)
def pay_status(public_id: str, request: Request, background: BackgroundTasks):
    """The payer's browser asks this. If the webhook has not arrived yet, ask the M-Pesa app directly."""
    if not PUBLIC_ID.fullmatch(public_id):
        raise HTTPException(status_code=404)
    if not limiter.allow(f"status:{client_ip(request)}", 200, 600):
        return fail(429, "Too many requests.")
    with db.session() as s:
        p = s.scalar(select(Payment).where(Payment.public_id == public_id))
        if p is None:
            raise HTTPException(status_code=404)
        if p.status == "pending" and (utcnow() - p.created_at).total_seconds() >= 6 \
                and limiter.allow(f"gateway-check:{public_id}", 1, 5):
            found = query_payment_status(p.gateway_ref or p.public_id)
            if found in ("completed", "failed"):
                p.status = found
                if found == "completed":
                    p.completed_at = utcnow()
                    background.add_task(_alert_task, payment_notice(p))
                s.commit()
        has_review = s.scalar(select(Review.id).where(Review.payment_id == p.id)) is not None
        return {"ok": True, "status": p.status, "can_review": p.status == "completed" and not has_review}


@app.post("/api/reviews", include_in_schema=False)
def create_review(payload: ReviewIn, request: Request, background: BackgroundTasks):
    """A review is only accepted for a completed payment, once per payment."""
    if not PUBLIC_ID.fullmatch(payload.payment_id):
        return fail(422, "This review link is not valid.", {"payment_id": FRIENDLY["payment_id"]})
    if not limiter.allow(f"review:{client_ip(request)}", 10, 3600):
        return fail(429, "Too many attempts. Please try again later.")
    with db.session() as s:
        p = s.scalar(select(Payment).where(Payment.public_id == payload.payment_id))
        if p is None or p.status != "completed":
            return fail(403, "Reviews can only be left after a completed payment.")
        if s.scalar(select(Review.id).where(Review.payment_id == p.id)) is not None:
            return fail(409, "You have already left a review for this payment. Thank you!")
        name = " ".join(clean_text(payload.name).split())[:60] or None
        text = clean_text(payload.text)[:1000] or None
        s.add(Review(payment_id=p.id, name=name, rating=payload.rating, text=text, status="pending"))
        s.commit()
        note = f"New review waiting for approval: {payload.rating}/5 from {name or 'anonymous'}"
        if text:
            note += f': "{text[:300]}"'
        note += f" (KES {p.amount:,}" + (f", {p.reason}" if p.reason else "") + ")"
    background.add_task(_alert_task, note)
    return {"ok": True, "message": "Thank you! Your review will appear on the site once I have approved it."}


# ---------- ADMIN (HTTP Basic login; hidden unless ADMIN_PASSWORD is set) ----------
async def admin_guard(request: Request) -> None:
    """Runs before anything else on /admin: the login, and for changes the custom header
    that a form on another website cannot send."""
    require_admin(request)
    if request.method == "POST" and request.headers.get("x-admin-action") != "1":
        raise HTTPException(status_code=403)


REAL_PAYMENT = or_(Payment.source.is_(None), Payment.source != "manual")   # not the placeholder rows for hand-added reviews


@app.get(ADMIN + "", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_home(request: Request):
    with db.session() as s:
        pending = s.execute(
            select(Review, Payment).join(Payment, Review.payment_id == Payment.id)
            .where(Review.status == "pending").order_by(Review.created_at.desc())).all()
        published = s.execute(
            select(Review, Payment).join(Payment, Review.payment_id == Payment.id)
            .where(Review.status == "approved").order_by(Review.created_at.desc()).limit(50)).all()
        payments = s.scalars(select(Payment).where(REAL_PAYMENT).order_by(Payment.created_at.desc()).limit(100)).all()
        messages = s.scalars(select(ContactMessage).order_by(ContactMessage.created_at.desc()).limit(50)).all()
        counts = {
            "payments": s.scalar(select(func.count(Payment.id)).where(REAL_PAYMENT)) or 0,
            "completed": s.scalar(select(func.count(Payment.id)).where(REAL_PAYMENT, Payment.status == "completed")) or 0,
            "approved": s.scalar(select(func.count(Review.id)).where(Review.status == "approved")) or 0,
            "messages": s.scalar(select(func.count(ContactMessage.id))) or 0,
        }
        return templates.TemplateResponse(request, "admin.html", {
            "title": "Admin", "description": "", "canonical": None, "noindex": True, "og_type": "website", "no_review_popup": True,
            "pending": [(r, p) for r, p in pending], "published": [(r, p) for r, p in published],
            "payments": payments, "messages": messages, "counts": counts,
        })


@app.post(ADMIN + "/reviews/{review_id}/{action}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_review_action(review_id: int, action: str):
    if action not in ("approve", "reject"):
        raise HTTPException(status_code=404)
    with db.session() as s:
        r = s.get(Review, review_id)
        if r is None:
            raise HTTPException(status_code=404)
        r.status = "approved" if action == "approve" else "rejected"
        r.approved_at = utcnow() if action == "approve" else None
        s.commit()
    return {"ok": True, "status": r.status}


@app.post(ADMIN + "/reviews", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_add_review(payload: AdminReviewIn):
    """A review from a client who did not pay through the site. Published at once, and not marked as a verified payment."""
    with db.session() as s:
        placeholder = Payment(public_id=secrets.token_hex(16), phone_masked="manual", amount=0, status="completed",
                              source="manual", reason="Added by hand", completed_at=utcnow())
        s.add(placeholder)
        s.flush()
        s.add(Review(payment_id=placeholder.id, name=" ".join(clean_text(payload.name).split())[:60] or None,
                     rating=payload.rating, text=clean_text(payload.text), status="approved", approved_at=utcnow()))
        s.commit()
    return {"ok": True}


@app.post(ADMIN + "/messages/{message_id}/delete", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_delete_message(message_id: int):
    with db.session() as s:
        m = s.get(ContactMessage, message_id)
        if m is None:
            raise HTTPException(status_code=404)
        s.delete(m)
        s.commit()
    return {"ok": True}


# ---------- ADMIN: write articles, projects and FAQs ----------
class ArticleIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    slug: str = Field(default="", max_length=80)
    description: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=50000)
    status: Literal["draft", "published"] = "draft"


class ProjectIn(BaseModel):
    name: str = Field(min_length=2, max_length=120)
    slug: str = Field(default="", max_length=80)
    tag: str = Field(default="", max_length=80)
    status_label: str = Field(default="", max_length=60)
    summary: str = Field(default="", max_length=300)
    icon: Literal["generic", "payments", "code", "globe", "phone", "chart"] = "generic"
    link_url: str = Field(default="", max_length=300)
    body: str = Field(default="", max_length=50000)
    status: Literal["draft", "published"] = "draft"


class FaqIn(BaseModel):
    question: str = Field(min_length=5, max_length=300)
    answer: str = Field(min_length=5, max_length=3000)
    published: bool = True


PLACEHOLDER_MSG = 'Replace every "[Placeholder: ...]" note with your own text before publishing.'

FRIENDLY.update({
    "h1": "Please write the main heading (3 to 200 characters).", "lead": "Keep the intro under 400 characters.",
    "faq": "Write each question as a line starting Q: and its answer as a line starting A:",
    "title": "Please give it a title (3 to 200 characters).", "slug": "Use lowercase letters, numbers and hyphens only.",
    "body": "That is too long (50,000 characters at most).", "question": "Please write the question (5 to 300 characters).",
    "answer": "Please write the answer (5 to 3000 characters).", "link_url": "Start the link with https://",
})


def _admin_page(request: Request, template: str, **context):
    base = {"title": "Admin", "description": "", "canonical": None, "noindex": True, "og_type": "website", "no_review_popup": True}
    return templates.TemplateResponse(request, template, {**base, **context})


def _slug_errors(slug: str) -> dict:
    return {"slug": FRIENDLY["slug"]} if slug and not cms.SLUG_RE.fullmatch(slug) else {}


def _chosen_slug(s, model, item, requested: str, fallback_text: str) -> str:
    if item is not None and item.status == "published":
        return item.slug                       # a live address never changes, so links and Google keep working
    return cms.unique_slug(s, model, requested or cms.slugify(fallback_text), item.id if item else None)


def _saved(item_id, created: bool, base_url: str, slug: str):
    out = {"ok": True, "message": "Saved.", "slug": slug}
    if created:
        out["redirect"] = f"{base_url}/{item_id}/edit"
    return out


@app.get(ADMIN + "/articles", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_articles(request: Request):
    with db.session() as s:
        items = [cms.article_dict(a) for a in s.scalars(select(Article).order_by(Article.updated_at.desc()))]
    return _admin_page(request, "admin_articles.html", items=items)


@app.get(ADMIN + "/articles/new", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_article_new(request: Request):
    return _admin_page(request, "admin_article_form.html", item=None)


@app.get(ADMIN + "/articles/{article_id}/edit", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_article_edit(article_id: int, request: Request):
    with db.session() as s:
        a = s.get(Article, article_id)
        if a is None:
            raise HTTPException(status_code=404)
        return _admin_page(request, "admin_article_form.html", item=cms.article_dict(a, with_body=True))


@app.get(ADMIN + "/preview/articles/{article_id}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_article_preview(article_id: int, request: Request):
    with db.session() as s:
        a = s.get(Article, article_id)
        if a is None:
            raise HTTPException(status_code=404)
        return render_article(request, cms.article_dict(a, with_body=True), preview=True)


def _save_article(payload: ArticleIn, article_id: int | None):
    errors = _slug_errors(payload.slug)
    if payload.status == "published":
        if len(payload.description.strip()) < 30:
            errors["description"] = "Write a description of at least 30 characters before publishing. It is what Google and link previews show."
        if len(payload.body.strip()) < 100:
            errors["body"] = "Write at least 100 characters of content before publishing."
        if cms.has_placeholder(payload.description):
            errors["description"] = PLACEHOLDER_MSG
        if cms.has_placeholder(payload.body):
            errors["body"] = PLACEHOLDER_MSG
    if errors:
        return fail(422, "Please fix the highlighted fields.", errors)
    with db.session() as s:
        a = s.get(Article, article_id) if article_id else None
        if article_id and a is None:
            raise HTTPException(status_code=404)
        created = a is None
        slug = _chosen_slug(s, Article, a, payload.slug, payload.title)   # before the new row exists, so nothing half-built is saved
        if created:
            a = Article()
            s.add(a)
        a.slug = slug
        a.title = " ".join(payload.title.split())
        a.description = " ".join(payload.description.split())
        a.body = clean_text(payload.body)
        a.status = payload.status
        a.updated_at = utcnow()
        if payload.status == "published" and a.published_at is None:
            a.published_at = utcnow()
        s.commit()
        return _saved(a.id, created, ADMIN + "/articles", a.slug)


@app.post(ADMIN + "/articles", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_article_create(payload: ArticleIn):
    return _save_article(payload, None)


@app.post(ADMIN + "/articles/{article_id}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_article_update(article_id: int, payload: ArticleIn):
    return _save_article(payload, article_id)


@app.post(ADMIN + "/articles/{article_id}/delete", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_article_delete(article_id: int):
    with db.session() as s:
        a = s.get(Article, article_id)
        if a is None:
            raise HTTPException(status_code=404)
        s.delete(a)
        s.commit()
    return {"ok": True}


@app.get(ADMIN + "/projects", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_projects(request: Request):
    with db.session() as s:
        items = [cms.project_dict(p) for p in s.scalars(select(Project).order_by(Project.updated_at.desc()))]
    return _admin_page(request, "admin_projects.html", items=items)


@app.get(ADMIN + "/projects/new", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_project_new(request: Request):
    return _admin_page(request, "admin_project_form.html", item=None, icons=cms.ICONS)


@app.get(ADMIN + "/projects/{project_id}/edit", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_project_edit(project_id: int, request: Request):
    with db.session() as s:
        p = s.get(Project, project_id)
        if p is None:
            raise HTTPException(status_code=404)
        return _admin_page(request, "admin_project_form.html", item=cms.project_dict(p, with_body=True), icons=cms.ICONS)


@app.get(ADMIN + "/preview/projects/{project_id}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_project_preview(project_id: int, request: Request):
    with db.session() as s:
        p = s.get(Project, project_id)
        if p is None:
            raise HTTPException(status_code=404)
        return render_project(request, cms.project_dict(p, with_body=True), preview=True)


def _save_project(payload: ProjectIn, project_id: int | None):
    errors = _slug_errors(payload.slug)
    if payload.link_url and not payload.link_url.startswith(("http://", "https://")):
        errors["link_url"] = FRIENDLY["link_url"]
    if payload.status == "published":
        if len(payload.summary.strip()) < 20:
            errors["summary"] = "Write a short summary (at least 20 characters) before publishing."
        if len(payload.body.strip()) < 50:
            errors["body"] = "Write at least 50 characters about the project before publishing."
        if cms.has_placeholder(payload.summary):
            errors["summary"] = PLACEHOLDER_MSG
        if cms.has_placeholder(payload.body):
            errors["body"] = PLACEHOLDER_MSG
    if errors:
        return fail(422, "Please fix the highlighted fields.", errors)
    with db.session() as s:
        p = s.get(Project, project_id) if project_id else None
        if project_id and p is None:
            raise HTTPException(status_code=404)
        created = p is None
        slug = _chosen_slug(s, Project, p, payload.slug, payload.name)
        if created:
            p = Project()
            s.add(p)
        p.slug = slug
        p.name = " ".join(payload.name.split())
        p.tag = " ".join(payload.tag.split())
        p.status_label = " ".join(payload.status_label.split())
        p.summary = " ".join(payload.summary.split())
        p.icon = payload.icon
        p.link_url = payload.link_url or None
        p.body = clean_text(payload.body)
        p.status = payload.status
        p.updated_at = utcnow()
        if payload.status == "published" and p.published_at is None:
            p.published_at = utcnow()
        s.commit()
        return _saved(p.id, created, ADMIN + "/projects", p.slug)


@app.post(ADMIN + "/projects", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_project_create(payload: ProjectIn):
    return _save_project(payload, None)


@app.post(ADMIN + "/projects/{project_id}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_project_update(project_id: int, payload: ProjectIn):
    return _save_project(payload, project_id)


@app.post(ADMIN + "/projects/{project_id}/delete", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_project_delete(project_id: int):
    with db.session() as s:
        p = s.get(Project, project_id)
        if p is None:
            raise HTTPException(status_code=404)
        s.delete(p)
        s.commit()
    return {"ok": True}


@app.get(ADMIN + "/faqs", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_faqs(request: Request):
    return _admin_page(request, "admin_faqs.html", items=cms.faq_list(published_only=False))


@app.post(ADMIN + "/faqs", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_faq_create(payload: FaqIn):
    with db.session() as s:
        last = s.scalar(select(func.max(Faq.position))) or 0
        s.add(Faq(question=" ".join(payload.question.split()), answer=clean_text(payload.answer),
                  position=last + 1, published=payload.published))
        s.commit()
    return {"ok": True, "message": "Added."}


@app.post(ADMIN + "/faqs/{faq_id}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_faq_update(faq_id: int, payload: FaqIn):
    with db.session() as s:
        f = s.get(Faq, faq_id)
        if f is None:
            raise HTTPException(status_code=404)
        f.question = " ".join(payload.question.split())
        f.answer = clean_text(payload.answer)
        f.published = payload.published
        s.commit()
    return {"ok": True, "message": "Saved."}


@app.post(ADMIN + "/faqs/{faq_id}/delete", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_faq_delete(faq_id: int):
    with db.session() as s:
        f = s.get(Faq, faq_id)
        if f is None:
            raise HTTPException(status_code=404)
        s.delete(f)
        s.commit()
    return {"ok": True}


@app.post(ADMIN + "/faqs/{faq_id}/move/{direction}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_faq_move(faq_id: int, direction: str):
    if direction not in ("up", "down"):
        raise HTTPException(status_code=404)
    with db.session() as s:
        rows = list(s.scalars(select(Faq).order_by(Faq.position, Faq.id)))
        index = next((i for i, f in enumerate(rows) if f.id == faq_id), None)
        if index is None:
            raise HTTPException(status_code=404)
        swap = index - 1 if direction == "up" else index + 1
        if 0 <= swap < len(rows):
            rows[index], rows[swap] = rows[swap], rows[index]
        for position, f in enumerate(rows, start=1):    # renumber, so the order is always clean
            f.position = position
        s.commit()
    return {"ok": True}


# ---------- ADMIN: edit the text of the content pages (services, case study, About) ----------
class PageIn(BaseModel):
    title: str = Field(min_length=3, max_length=200)
    description: str = Field(default="", max_length=300)
    h1: str = Field(min_length=3, max_length=200)
    lead: str = Field(default="", max_length=400)
    body: str = Field(default="", max_length=50000)
    faq: str = Field(default="", max_length=20000)
    status: Literal["draft", "published"] = "draft"


def _page_path(key: str) -> str:
    path = cms.PAGE_KEYS.get(key)
    if path is None:
        raise HTTPException(status_code=404)
    return path


@app.get(ADMIN + "/pages", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_pages(request: Request):
    items = []
    for key, path in cms.PAGE_KEYS.items():
        page = cms.get_page(path)
        items.append({"key": key, "path": path, "h1": page["h1"], "status": page["status"]})
    return _admin_page(request, "admin_pages.html", items=items)


@app.get(ADMIN + "/pages/{key}/edit", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_page_edit(key: str, request: Request):
    path = _page_path(key)
    return _admin_page(request, "admin_page_form.html", key=key, path=path, fields=cms.page_fields(path))


@app.get(ADMIN + "/preview/pages/{key}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_page_preview(key: str, request: Request):
    return render_content_page(request, _page_path(key), preview=True)


@app.post(ADMIN + "/pages/{key}", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_page_save(key: str, payload: PageIn):
    path = _page_path(key)
    errors = {}
    pairs, faq_error = cms.parse_faq(payload.faq)
    if faq_error:
        errors["faq"] = faq_error
    if payload.status == "published":
        if len(payload.description.strip()) < 30:
            errors["description"] = "Write a description of at least 30 characters before publishing. It is what Google shows."
        if path != "/services" and len(payload.body.strip()) < 100:
            errors["body"] = "Write at least 100 characters of content before publishing."
        for name in ("title", "description", "h1", "lead", "body", "faq"):
            if cms.has_placeholder(getattr(payload, name)):
                errors[name] = PLACEHOLDER_MSG
    if errors:
        return fail(422, "Please fix the highlighted fields.", errors)
    with db.session() as s:
        row = s.get(SitePage, path)
        if row is None:
            row = SitePage(path=path)
            s.add(row)
        row.title = " ".join(payload.title.split())
        row.description = " ".join(payload.description.split())
        row.h1 = " ".join(payload.h1.split())
        row.lead = " ".join(payload.lead.split())
        row.body = clean_text(payload.body)
        row.faq = clean_text(payload.faq)
        row.status = payload.status
        row.updated_at = utcnow()
        s.commit()
    return {"ok": True, "message": "Saved."}


# ---------- OLD .php ADDRESSES ----------
@app.get("/{name}.php", include_in_schema=False)
def old_php_address(name: str):
    if name not in LEGACY_PHP:
        raise HTTPException(status_code=404)
    return RedirectResponse(LEGACY_PHP[name], status_code=301)


# ---------- SEO + SECURITY FILES ----------
@app.get("/robots.txt", include_in_schema=False)
def robots():
    return PlainTextResponse(
        f"User-agent: *\nAllow: /\nDisallow: /api/\n\nSitemap: {SITE_URL}/sitemap.xml\n")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap():
    paths = ([p for p in PAGES if is_indexable(p)]
             + [p for p in CONTENT_PAGES if not cms.get_page(p)["draft"]]
             + [f"/articles/{a['slug']}" for a in cms.published_articles()]
             + [f"/projects/{p['slug']}" for p in cms.published_projects()])
    urls = "".join(f"  <url><loc>{escape(SITE_URL + p)}</loc></url>\n" for p in paths)
    xml = ('<?xml version="1.0" encoding="UTF-8"?>\n'
           '<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">\n' + urls + "</urlset>\n")
    return Response(xml, media_type="application/xml")


@app.get("/.well-known/security.txt", include_in_schema=False)
def security_txt():
    return PlainTextResponse(
        "Contact: mailto:hello@techyamacraw.co.ke\n"
        "Expires: 2027-11-21T00:00:00.000Z\n"
        "Preferred-Languages: en\n"
        f"Canonical: {SITE_URL}/.well-known/security.txt\n"
        f"Policy: {SITE_URL}/privacy#security\n")


def _root_file(filename: str):
    def handler():
        path = ICONS_DIR / filename
        if not path.is_file():
            raise HTTPException(status_code=404)
        return FileResponse(path, headers={"Cache-Control": "public, max-age=86400"})
    return handler


for _name in ROOT_FILES:
    app.add_api_route(f"/{_name}", _root_file(_name), methods=["GET"], include_in_schema=False)


@app.get("/api/health")
def health():
    try:
        with db.session() as session:
            session.execute(text("SELECT 1"))
    except SQLAlchemyError:
        logger.exception("Database health check failed")
        return JSONResponse({"status": "unavailable"}, status_code=503)
    return {"status": "ok"}


# ---------- 404 PAGE (with a real 404 status) ----------
@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and not (request.url.path.startswith("/api") or is_admin_path(request.url.path)):
        return templates.TemplateResponse(
            request, "404.html",
            {"title": "Page not found — Techyamacraw", "description": "This page does not exist.",
             "canonical": None, "noindex": True, "og_type": "website"},
            status_code=404,
        )
    return await http_exception_handler(request, exc)


# ---------- STATIC FILES ----------
if os.getenv("CLOUDFLARE_WORKERS") != "1":
    app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
