import json
import logging
import os
import re
import secrets
from contextlib import asynccontextmanager
from datetime import datetime
from pathlib import Path
from xml.sax.saxutils import escape

from fastapi import BackgroundTasks, Depends, FastAPI, HTTPException, Request
from fastapi.concurrency import run_in_threadpool
from fastapi.exception_handlers import http_exception_handler, request_validation_exception_handler
from fastapi.exceptions import RequestValidationError
from fastapi.responses import FileResponse, JSONResponse, PlainTextResponse, RedirectResponse, Response
from fastapi.staticfiles import StaticFiles
from fastapi.templating import Jinja2Templates
from pydantic import BaseModel, EmailStr, Field
from sqlalchemy import func, or_, select
from starlette.exceptions import HTTPException as StarletteHTTPException

from app import db
from app.content import ARTICLES, CONTENT_PAGES, SOCIAL_LINKS
from app.mailer import MailNotConfigured, send_contact_email
from app.models import ContactMessage, Payment, Review, utcnow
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
from app.security import apply_security_headers, require_admin, verify_signature

try:  # load settings from .env when running locally
    from dotenv import load_dotenv

    load_dotenv(Path(__file__).parent.parent / ".env")
except ImportError:
    pass

logger = logging.getLogger("techyamacraw")

BASE_DIR = Path(__file__).parent
STATIC_DIR = BASE_DIR / "static"
ICONS_DIR = STATIC_DIR / "icons"

SITE_URL = os.getenv("SITE_URL", "https://techyamacraw.co.ke").rstrip("/")
SITE_NAME = "Techyamacraw"
ENABLE_DOCS = os.getenv("ENABLE_DOCS") == "1"


@asynccontextmanager
async def lifespan(_app):
    db.configure()  # creates the database file and tables on first start
    yield


app = FastAPI(
    title=SITE_NAME,
    lifespan=lifespan,
    docs_url="/docs" if ENABLE_DOCS else None,   # API docs are off unless you turn them on
    redoc_url=None,
    openapi_url="/openapi.json" if ENABLE_DOCS else None,
)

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
        "og_image": f"{SITE_URL}/static/images/og-image.png",
        "year": datetime.now().year,
    }


templates = Jinja2Templates(directory=BASE_DIR / "templates", context_processors=[base_context])
templates.env.globals["asset"] = asset
templates.env.globals["WHATSAPP_URL"] = WHATSAPP_URL
templates.env.filters["month_year"] = lambda d: datetime.strptime(d, "%Y-%m-%d").strftime("%b %Y")
templates.env.filters["long_date"] = lambda d: datetime.strptime(d, "%Y-%m-%d").strftime("%d %B %Y").lstrip("0")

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
for _path, _c in CONTENT_PAGES.items():
    PAGES[_path] = {"title": _c["title"], "description": _c["description"], "draft": _c["draft"]}

PROJECTS = [
    {"name": "CrawPay", "tag": "Payment gateway", "status": "Under development",
     "summary": "A multi-tenant M-Pesa gateway: STK Push, callbacks and merchant webhooks.",
     "url": "/crawpay", "icon": "crawpay"},
    {"name": "Multi-tenant Daraja system", "tag": "M-Pesa platform", "status": "In production",
     "summary": "STK Push platform with a client dashboard and transaction records.",
     "url": "/case-studies/daraja-platform", "icon": "daraja"},
]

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


def live_articles():
    return [a for a in ARTICLES if not a["draft"]]


def is_indexable(path: str) -> bool:
    """Pages for the sitemap. Thin or draft pages are left out."""
    if path == "/reviews":
        return bool(approved_reviews())
    if path == "/articles":
        return bool(live_articles())
    return not PAGES[path].get("draft", False)


# ---------- MIDDLEWARE ----------
@app.middleware("http")
async def security_headers(request: Request, call_next):
    request.state.csp_nonce = secrets.token_urlsafe(16)
    response = await call_next(request)
    apply_security_headers(request, response)
    return response


# ---------- PAGES ----------
@app.get("/", include_in_schema=False)
def home(request: Request):
    rows = approved_reviews()
    cards = [r for r in rows if r["text"]]
    return render(
        request, "home.html", "/",
        projects=PROJECTS,
        reviews=cards[:HOME_REVIEW_COUNT],
        review_total=len(cards),
        stats=review_stats(rows),
        pay_min=PAY_MIN, pay_max=PAY_MAX,
        articles=live_articles()[:3],
        ld_blocks=[org_ld()],
    )


@app.get("/crawpay", include_in_schema=False)
def crawpay(request: Request):
    return render(request, "crawpay.html", "/crawpay",
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Projects", "/projects"), ("CrawPay", "/crawpay")])])


@app.get("/projects", include_in_schema=False)
def projects(request: Request):
    return render(request, "projects.html", "/projects", projects=PROJECTS,
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Projects", "/projects")])])


@app.get("/reviews", include_in_schema=False)
def reviews_page(request: Request):
    rows = approved_reviews()
    cards = [r for r in rows if r["text"]]
    return render(request, "reviews.html", "/reviews", reviews=cards, stats=review_stats(rows), noindex=not rows)


@app.get("/privacy", include_in_schema=False)
def privacy(request: Request):
    return render(request, "privacy.html", "/privacy",
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Privacy notice", "/privacy")])])


def _content_handler(path: str):
    def handler(request: Request):
        page = CONTENT_PAGES[path]
        blocks = [] if page["draft"] else [breadcrumb_ld(page["crumbs"])]
        return render(request, "page.html", path, page=page, ld_blocks=blocks)
    return handler


for _path in CONTENT_PAGES:
    app.add_api_route(_path, _content_handler(_path), methods=["GET"], include_in_schema=False)


@app.get("/articles", include_in_schema=False)
def articles_index(request: Request):
    return render(request, "articles.html", "/articles", articles=ARTICLES,
                  noindex=not live_articles(),
                  ld_blocks=[breadcrumb_ld([("Home", "/"), ("Articles", "/articles")])])


@app.get("/articles/{slug}", include_in_schema=False)
def article(slug: str, request: Request):
    item = next((a for a in ARTICLES if a["slug"] == slug), None)
    if item is None:
        raise HTTPException(status_code=404)
    path = f"/articles/{slug}"
    blocks = []
    if not item["draft"]:
        blocks = [
            breadcrumb_ld([("Home", "/"), ("Articles", "/articles"), (item["title"], path)]),
            {"@context": "https://schema.org", "@type": "Article", "headline": item["title"],
             "description": item["description"], "datePublished": item["date"],
             "author": {"@type": "Person", "name": "Emmanuel Juma Odero"}, "mainEntityOfPage": SITE_URL + path},
        ]
    return render(request, "article.html", path, meta={"title": item["title"] + " | Techyamacraw",
                  "description": item["description"], "draft": item["draft"]},
                  article=item, og_type="article", ld_blocks=blocks)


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
    if not request.url.path.startswith(("/api/", "/admin")):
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
    background.add_task(alert, f"New message from {name} <{payload.email}>:\n{snippet}", False)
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
    result, notice = await run_in_threadpool(
        apply_payment_result, reference, str(data.get("status", "")), data.get("amount"), data.get("receipt"))
    if notice:
        background.add_task(alert, notice)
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
                    background.add_task(alert, payment_notice(p))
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
    background.add_task(alert, note)
    return {"ok": True, "message": "Thank you! Your review will appear on the site once I have approved it."}


# ---------- ADMIN (HTTP Basic login; hidden unless ADMIN_PASSWORD is set) ----------
def admin_guard(request: Request) -> None:
    """Runs before anything else on /admin: the login, and for changes the custom header
    that a form on another website cannot send."""
    require_admin(request)
    if request.method == "POST" and request.headers.get("x-admin-action") != "1":
        raise HTTPException(status_code=403)


REAL_PAYMENT = or_(Payment.source.is_(None), Payment.source != "manual")   # not the placeholder rows for hand-added reviews


@app.get("/admin", include_in_schema=False, dependencies=[Depends(admin_guard)])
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


@app.post("/admin/reviews/{review_id}/{action}", include_in_schema=False, dependencies=[Depends(admin_guard)])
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


@app.post("/admin/reviews", include_in_schema=False, dependencies=[Depends(admin_guard)])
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


@app.post("/admin/messages/{message_id}/delete", include_in_schema=False, dependencies=[Depends(admin_guard)])
def admin_delete_message(message_id: int):
    with db.session() as s:
        m = s.get(ContactMessage, message_id)
        if m is None:
            raise HTTPException(status_code=404)
        s.delete(m)
        s.commit()
    return {"ok": True}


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
        f"User-agent: *\nAllow: /\nDisallow: /admin\nDisallow: /api/\n\nSitemap: {SITE_URL}/sitemap.xml\n")


@app.get("/sitemap.xml", include_in_schema=False)
def sitemap():
    paths = [p for p in PAGES if is_indexable(p)] + [f"/articles/{a['slug']}" for a in live_articles()]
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
    return {"status": "ok"}


# ---------- 404 PAGE (with a real 404 status) ----------
@app.exception_handler(StarletteHTTPException)
async def http_error(request: Request, exc: StarletteHTTPException):
    if exc.status_code == 404 and not request.url.path.startswith(("/api", "/admin")):
        return templates.TemplateResponse(
            request, "404.html",
            {"title": "Page not found — Techyamacraw", "description": "This page does not exist.",
             "canonical": None, "noindex": True, "og_type": "website"},
            status_code=404,
        )
    return await http_exception_handler(request, exc)


# ---------- STATIC FILES ----------
app.mount("/static", StaticFiles(directory=STATIC_DIR), name="static")
