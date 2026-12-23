import hashlib
import hmac
import json
import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select
from sqlalchemy.exc import SQLAlchemyError

from app import db
from app.main import app
from app.models import Base, ContactMessage, Payment, Review, utcnow
from app.payments_client import normalize_phone
from app.ratelimit import limiter

client = TestClient(app)
SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    """Every test: fresh in-memory database, empty rate limiter, no real email/payment/admin settings."""
    limiter.clear()
    Base.metadata.create_all(db.configure("sqlite://"))
    for var in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "CONTACT_TO", "ALERT_EMAIL",
                "TELEGRAM_BOT_TOKEN", "TELEGRAM_CHAT_ID", "PAYMENTS_API_URL", "PAYMENTS_STATUS_URL",
                "PAYMENTS_API_KEY", "PAYMENTS_FAKE", "WEBHOOK_SECRET", "ADMIN_PASSWORD", "ADMIN_USER",
                "SITE_NOINDEX", "PAYMENTS_ENABLED"):
        monkeypatch.delenv(var, raising=False)
    monkeypatch.setenv("PAYMENTS_ENABLED", "1")


# ---------- helpers ----------
def make_payment(status="completed", amount=1500, public_id="a" * 32, gateway_ref=None, age_seconds=0):
    with db.session() as s:
        p = Payment(public_id=public_id, phone_masked="2547****678", amount=amount, status=status,
                    gateway_ref=gateway_ref, created_at=utcnow() - timedelta(seconds=age_seconds))
        s.add(p)
        s.commit()
        return p.id


def make_review(payment_id, rating=5, text="Great work", name="Amina", status="approved"):
    with db.session() as s:
        s.add(Review(payment_id=payment_id, rating=rating, text=text, name=name, status=status))
        s.commit()


def seed_approved_reviews(n, text=True):
    for i in range(n):
        pid = make_payment(public_id=f"{i:032x}")
        make_review(pid, rating=5, text=f"Review text {i}" if text else None, name=f"Client {i}")


def make_article(slug="my-post", status="published", title="How callbacks work", description="A practical guide to M-Pesa callbacks for developers.", body=None):
    from app.models import Article
    with db.session() as s:
        a = Article(slug=slug, title=title, description=description, status=status,
                    body=body or "## Why it matters\n\nA callback tells your server the result of a payment. " * 3,
                    published_at=utcnow() if status == "published" else None)
        s.add(a)
        s.commit()
        return a.id


def make_project(slug="shop-checkout", status="published", name="Shop checkout", **kw):
    from app.models import Project
    with db.session() as s:
        p = Project(slug=slug, name=name, tag=kw.get("tag", "E-commerce"), status_label=kw.get("status_label", "Completed"),
                    summary=kw.get("summary", "An M-Pesa checkout for an online shop."),
                    body=kw.get("body", "## What it does\n\nTakes payments at checkout and records each one once."),
                    icon=kw.get("icon", "globe"), link_url=kw.get("link_url"), status=status,
                    published_at=utcnow() if status == "published" else None)
        s.add(p)
        s.commit()
        return p.id


def make_faq(question="Do you work remotely?", answer="Yes, from Nairobi.", position=1, published=True):
    from app.models import Faq
    with db.session() as s:
        f = Faq(question=question, answer=answer, position=position, published=published)
        s.add(f)
        s.commit()
        return f.id


def sign(body: bytes, secret=SECRET):
    return "sha256=" + hmac.new(secret.encode(), body, hashlib.sha256).hexdigest()


def post_webhook(payload: dict, secret=SECRET):
    body = json.dumps(payload).encode()
    return client.post("/api/webhooks/mpesa", content=body,
                       headers={"x-signature": sign(body, secret), "content-type": "application/json"})


def basic(user="admin", password="pw"):
    import base64
    return {"authorization": "Basic " + base64.b64encode(f"{user}:{password}".encode()).decode()}


ALL_PAGES = ["/", "/crawpay", "/projects", "/reviews", "/privacy", "/services", "/services/mpesa-integration",
             "/services/backend-development", "/services/hosting", "/case-studies/daraja-platform", "/about",
             "/articles"]


# ---------- pages ----------
def test_health():
    assert client.get("/api/health").json() == {"status": "ok"}


def test_health_reports_database_failure(monkeypatch):
    class BrokenSession:
        def __enter__(self):
            return self

        def __exit__(self, *_args):
            return False

        def execute(self, _statement):
            raise SQLAlchemyError("database unavailable")

    monkeypatch.setattr(db, "session", lambda: BrokenSession())
    response = client.get("/api/health")
    assert response.status_code == 503
    assert response.json() == {"status": "unavailable"}


def test_staging_can_disable_search_indexing(monkeypatch):
    monkeypatch.setenv("SITE_NOINDEX", "1")
    response = client.get("/")
    assert response.headers["x-robots-tag"] == "noindex, nofollow"


@pytest.mark.parametrize("path", ALL_PAGES)
def test_every_page_renders_with_title_and_canonical(path):
    r = client.get(path)
    assert r.status_code == 200
    assert "<title>" in r.text and 'rel="canonical"' in r.text


def test_each_page_has_its_own_title():
    titles = {client.get(p).text.split("<title>")[1].split("</title>")[0] for p in ALL_PAGES}
    assert len(titles) == len(ALL_PAGES)


def test_old_php_addresses_redirect_with_301():
    for old, new in {"/index.php": "/", "/paynexa.php": "/crawpay", "/crawpay.php": "/crawpay", "/projects.php": "/projects"}.items():
        r = client.get(old, follow_redirects=False)
        assert r.status_code == 301 and r.headers["location"] == new


def test_unknown_php_is_404_and_unknown_page_is_html_404():
    assert client.get("/config.php").status_code == 404
    r = client.get("/does-not-exist")
    assert r.status_code == 404 and "Page not found" in r.text
    assert 'name="robots" content="noindex"' in r.text
    assert client.get("/api/nope").json() == {"detail": "Not Found"}


def test_docs_are_off_by_default():
    assert client.get("/docs").status_code == 404
    assert client.get("/openapi.json").status_code == 404


# ---------- drafts, sitemap, robots ----------
DRAFT_PAGES = ["/services", "/services/mpesa-integration", "/services/backend-development", "/services/hosting",
               "/case-studies/daraja-platform", "/about"]


@pytest.mark.parametrize("path", DRAFT_PAGES)
def test_draft_pages_are_noindex_with_a_banner(path):
    text = client.get(path).text
    assert 'name="robots" content="noindex"' in text and "draft-banner" in text


def test_sitemap_has_real_pages_only():
    xml = client.get("/sitemap.xml").text
    for path in ["/", "/crawpay", "/projects", "/privacy"]:
        assert f"<loc>https://techyamacraw.co.ke{path}</loc>" in xml if path != "/" else "<loc>https://techyamacraw.co.ke/</loc>" in xml
    for hidden in ["/services", "/about", "/articles", "/reviews", "/MOM"]:
        assert f"techyamacraw.co.ke{hidden}<" not in xml


def test_robots_hides_api_lists_sitemap_and_never_names_the_admin():
    text = client.get("/robots.txt").text
    assert "Disallow: /api/" in text and "Sitemap:" in text
    assert "MOM" not in text and "admin" not in text.lower()      # robots.txt must not advertise the private address


def test_security_txt():
    text = client.get("/.well-known/security.txt").text
    assert "Contact: mailto:hello@techyamacraw.co.ke" in text and "Expires:" in text


# ---------- open graph, social, translate, privacy ----------
def test_open_graph_and_twitter_tags_with_absolute_image():
    text = client.get("/").text
    assert 'property="og:image" content="https://techyamacraw.co.ke/static/images/og-image.png"' in text
    assert 'name="twitter:card" content="summary_large_image"' in text
    assert 'property="og:site_name"' in text and 'property="og:image:width" content="1200"' in text
    make_article("og-post")
    assert 'property="og:type" content="article"' in client.get("/articles/og-post").text
    assert client.get("/static/images/og-image.png").status_code == 200


def test_social_links_show_only_the_ones_with_urls():
    text = client.get("/").text
    assert 'class="social-rail"' in text
    assert "github.com/Emrys55-prog" in text and "wa.me/254725951925" in text and "mailto:hello@techyamacraw.co.ke" in text
    assert 'href="https://www.linkedin.com/in/yamacraw-ardent-a966b6414"' in text
    assert 'aria-label="LinkedIn"' in text


def test_home_shows_payment_form_only_when_payments_are_enabled(monkeypatch):
    monkeypatch.setenv("PAYMENTS_ENABLED", "0")
    text = client.get("/").text
    assert 'id="pay-form"' not in text
    assert "Online payments are temporarily unavailable" in text
    assert 'href="https://wa.me/254725951925' in text
    assert "Arrange a payment" in text
    assert "The amount you enter is a real payment" not in text


def test_translate_menu_and_background_emblem_present():
    text = client.get("/").text
    assert 'id="lang-menu"' in text and 'data-lang="sw"' in text
    assert 'class="bg-emblem"' in text
    assert client.get("/static/images/emblem-mono.svg").status_code == 200


def test_privacy_notice_covers_the_forms_and_footer_links_to_it():
    text = client.get("/privacy").text
    for phrase in ["Contact form", "Payment form", "Reviews", "Your rights", 'id="security"', "Data Protection Act"]:
        assert phrase in text
    assert 'href="/privacy"' in client.get("/").text


# ---------- security headers ----------
def test_security_headers_and_csp_nonce_matches_inline_script():
    r = client.get("/")
    csp = r.headers["content-security-policy"]
    nonce = re.search(r"'nonce-([^']+)'", csp).group(1)
    assert f'nonce="{nonce}"' in r.text
    assert "default-src 'self'" in csp and "frame-ancestors 'none'" in csp and "object-src 'none'" in csp
    assert "unsafe-inline'" not in csp.split("style-src-attr")[0]   # scripts and styles stay strict
    assert r.headers["x-content-type-options"] == "nosniff" and r.headers["x-frame-options"] == "DENY"
    assert "referrer-policy" in r.headers and "permissions-policy" in r.headers
    assert "upgrade-insecure-requests" not in csp and "strict-transport-security" not in r.headers   # plain http (localhost)


def test_https_adds_hsts_and_upgrade_requests():
    r = client.get("/", headers={"x-forwarded-proto": "https"})
    assert "max-age=31536000" in r.headers["strict-transport-security"]
    assert "upgrade-insecure-requests" in r.headers["content-security-policy"]


def test_nonce_changes_on_every_request():
    a = client.get("/").headers["content-security-policy"]
    b = client.get("/").headers["content-security-policy"]
    assert a != b


def test_api_responses_are_not_cached():
    assert client.get("/api/health").headers["cache-control"] == "no-store"


def test_versioned_static_assets_are_cached_immutably():
    response = client.get("/static/css/style.css?v=123")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=31536000, immutable"


def test_unversioned_static_assets_get_a_short_cache():
    response = client.get("/static/images/me.webp")
    assert response.status_code == 200
    assert response.headers["cache-control"] == "public, max-age=3600"


@pytest.mark.parametrize("path", ALL_PAGES)
def test_html_pages_are_not_cached_with_reusable_csp_nonces(path):
    response = client.get(path)
    assert response.headers["cache-control"] == "no-store"


@pytest.mark.parametrize("path", ALL_PAGES)
def test_no_inline_event_handlers_that_the_csp_would_block(path):
    assert not re.search(r"\son(error|click|load|submit|change)=", client.get(path).text)


# ---------- hero, cv, assets, workflow, forms ----------
def test_hero_has_download_cv_and_no_stk_demo_wording():
    text = client.get("/").text
    assert "Download CV" in text and 'id="cv-picker-toggle"' in text
    for variant in ["general", "technical", "minimal"]:
        assert f'href="/cv/{variant}/view"' in text
        assert f'href="/cv/{variant}"' in text
    for gone in ["Try the payment demo", "Try an M-Pesa prompt", "Try M-Pesa Express"]:
        assert gone not in text


def test_cv_404_when_missing_and_download_when_present(monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.CV_FILE", tmp_path / "missing.pdf")
    assert client.get("/cv").status_code == 404
    cv = tmp_path / "emmanuel-cv.pdf"
    cv.write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr("app.main.CV_FILE", cv)
    r = client.get("/cv")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf"
    assert 'filename="emmanuel-cv.pdf"' in r.headers["content-disposition"]


def test_cv_variants_support_inline_view_and_download():
    for variant in ["general", "technical", "minimal"]:
        viewed = client.get(f"/cv/{variant}/view")
        downloaded = client.get(f"/cv/{variant}")
        assert viewed.status_code == downloaded.status_code == 200
        assert viewed.headers["content-type"] == downloaded.headers["content-type"] == "application/pdf"
        assert viewed.headers["content-disposition"].startswith("inline;")
        assert downloaded.headers["content-disposition"].startswith("attachment;")
    assert client.get("/cv/unknown").status_code == 404


def test_static_urls_are_versioned_and_theme_toggle_present():
    text = client.get("/").text
    assert "/static/css/style.css?v=" in text and "/static/js/site.js?v=" in text
    assert 'id="theme-toggle"' in text and 'localStorage.getItem("theme")' in text


def test_home_sections_forms_workflow_and_review_dialog():
    text = client.get("/").text
    for marker in ['id="services"', 'id="work"', 'id="process"', 'id="contact"', 'id="pay-form"',
                   'id="contact-form"', 'class="hero-visual"', 'name="website"', 'class="flow"', 'id="review-dialog"']:
        assert marker in text
    assert text.count('class="num-circle"') == 4 and "From first conversation" in text
    assert "M-Pesa payments that" in text and "work in production." in text


def test_home_services_link_to_their_pages():
    text = client.get("/").text
    for url in ["/services/mpesa-integration", "/services/backend-development", "/services/hosting", "/case-studies/daraja-platform"]:
        assert f'href="{url}"' in text


# ---------- phone numbers ----------
def test_normalize_phone():
    assert normalize_phone("0712345678") == "254712345678"
    assert normalize_phone("+254 712-345-678") == "254712345678"
    assert normalize_phone("254112345678") == "254112345678"
    assert normalize_phone("712345678") == "254712345678"
    assert normalize_phone("0912345678") is None and normalize_phone("abc") is None and normalize_phone("") is None


# ---------- contact form (saved in the database) ----------
GOOD_CONTACT = {"name": "Jane Wanjiru", "email": "jane@example.com", "message": "I need STK Push added to my shop.", "website": ""}


def test_contact_validation_errors():
    r = client.post("/api/contact", json={"name": "J", "email": "nope", "message": "short"})
    assert r.status_code == 422 and r.json()["ok"] is False
    assert set(r.json()["errors"]) == {"name", "email", "message"}


def test_contact_is_saved_even_when_email_is_not_configured():
    r = client.post("/api/contact", json=GOOD_CONTACT)
    assert r.status_code == 200 and r.json()["ok"] is True
    with db.session() as s:
        row = s.scalar(select(ContactMessage))
        assert row.email == "jane@example.com" and row.name == "Jane Wanjiru" and row.emailed is False


def test_contact_marks_emailed_when_the_email_goes_out(monkeypatch):
    sent = []
    monkeypatch.setattr("app.main.send_contact_email", lambda *a: sent.append(a))
    assert client.post("/api/contact", json=GOOD_CONTACT).status_code == 200
    assert sent == [("Jane Wanjiru", "jane@example.com", "I need STK Push added to my shop.")]
    with db.session() as s:
        assert s.scalar(select(ContactMessage)).emailed is True


def test_contact_still_succeeds_if_sending_fails(monkeypatch):
    def boom(*a):
        raise RuntimeError("smtp down")
    monkeypatch.setattr("app.main.send_contact_email", boom)
    assert client.post("/api/contact", json=GOOD_CONTACT).status_code == 200
    with db.session() as s:
        assert s.scalar(select(ContactMessage)).emailed is False


def test_contact_honeypot_is_ignored_and_not_saved():
    r = client.post("/api/contact", json={**GOOD_CONTACT, "website": "http://spam.example"})
    assert r.status_code == 200
    with db.session() as s:
        assert s.scalar(select(ContactMessage)) is None


def test_contact_rate_limit():
    codes = [
        client.post("/api/contact", json=GOOD_CONTACT, headers={"cf-connecting-ip": f"198.51.100.{i}"}).status_code
        for i in range(6)
    ]
    assert codes == [200, 200, 200, 200, 200, 429]


# ---------- payment form ----------
GOOD_PAY = {"phone": "0712 345 678", "amount": 1500, "consent": True}


def test_pay_validation_errors():
    r = client.post("/api/pay", json={"phone": "123", "amount": 0, "consent": False})
    assert r.status_code == 422 and set(r.json()["errors"]) == {"phone", "amount", "consent"}


def test_pay_not_configured_returns_503_and_records_a_failed_attempt():
    r = client.post("/api/pay", json=GOOD_PAY)
    assert r.status_code == 503 and r.json()["ok"] is False
    with db.session() as s:
        assert s.scalar(select(Payment)).status == "failed"


def test_payments_are_disabled_by_default(monkeypatch):
    monkeypatch.delenv("PAYMENTS_ENABLED")
    response = client.post("/api/pay", json=GOOD_PAY)
    assert response.status_code == 503
    with db.session() as s:
        assert s.scalar(select(Payment)) is None


def test_payments_can_be_disabled_without_creating_an_attempt(monkeypatch):
    monkeypatch.setenv("PAYMENTS_ENABLED", "0")
    response = client.post("/api/pay", json=GOOD_PAY)
    assert response.status_code == 503
    with db.session() as s:
        assert s.scalar(select(Payment)) is None


def test_pay_success_records_a_pending_payment_with_a_masked_phone(monkeypatch):
    calls = []
    monkeypatch.setattr("app.main.request_stk_push",
                        lambda phone, amount, reference: calls.append((phone, amount, reference)) or {"checkout_request_id": "ws_CO_123"})
    r = client.post("/api/pay", json=GOOD_PAY)
    body = r.json()
    assert r.status_code == 200 and body["ok"] is True and re.fullmatch(r"[0-9a-f]{32}", body["payment_id"])
    assert calls[0][:2] == ("254712345678", 1500) and calls[0][2] == body["payment_id"]
    with db.session() as s:
        p = s.scalar(select(Payment))
        assert p.status == "pending" and p.amount == 1500 and p.gateway_ref == "ws_CO_123"
        assert p.phone_masked == "2547****678" and "712345" not in p.phone_masked


def test_pay_does_not_report_success_without_a_checkout_id(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {})
    response = client.post("/api/pay", json=GOOD_PAY)
    assert response.status_code == 502 and response.json()["ok"] is False
    with db.session() as s:
        assert s.scalar(select(Payment)).status == "failed"


def test_pay_same_phone_is_limited(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {"checkout_request_id": "ws_CO_test"})
    assert [client.post("/api/pay", json=GOOD_PAY).status_code for _ in range(4)] == [200, 200, 200, 429]


# ---------- webhook from the M-Pesa app ----------
def test_webhook_needs_a_secret_and_a_valid_signature(monkeypatch):
    assert post_webhook({"reference": "x", "status": "completed"}).status_code == 503
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    make_payment(status="pending")
    assert post_webhook({"reference": "a" * 32, "status": "completed"}, secret="wrong").status_code == 401
    assert client.post("/api/webhooks/mpesa", json={"reference": "a" * 32, "status": "completed"}).status_code == 401


def test_webhook_completes_a_payment_and_is_safe_to_repeat(monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    make_payment(status="pending")
    payload = {"reference": "a" * 32, "status": "completed", "amount": 1500, "receipt": "SGL1ABC23"}
    assert post_webhook(payload).status_code == 200
    assert post_webhook(payload).status_code == 200
    assert post_webhook({"reference": "a" * 32, "status": "failed"}).status_code == 200   # never downgrades
    with db.session() as s:
        p = s.scalar(select(Payment))
        assert p.status == "completed" and p.receipt == "SGL1ABC23" and p.completed_at is not None


def test_webhook_finds_payments_by_gateway_reference_and_rejects_bad_input(monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    make_payment(status="pending", gateway_ref="ws_CO_777")
    assert post_webhook({"reference": "ws_CO_777", "status": "success"}).status_code == 200
    assert post_webhook({"reference": "nobody", "status": "completed"}).status_code == 404
    make_payment(status="pending", public_id="b" * 32, amount=200)
    assert post_webhook({"reference": "b" * 32, "status": "completed", "amount": 999}).status_code == 409
    assert post_webhook({"reference": "b" * 32, "status": "weird"}).json()["result"] == "ignored"
    body = b"not json"
    assert client.post("/api/webhooks/mpesa", content=body, headers={"x-signature": sign(body)}).status_code == 400


def test_failed_webhook_marks_the_payment_failed(monkeypatch):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    make_payment(status="pending")
    assert post_webhook({"reference": "a" * 32, "status": "cancelled"}).status_code == 200
    assert client.get(f"/api/pay/{'a' * 32}/status").json()["status"] == "failed"


# ---------- payment status (what the payer's browser asks) ----------
def test_status_endpoint_validation():
    assert client.get("/api/pay/not-an-id/status").status_code == 404
    assert client.get(f"/api/pay/{'c' * 32}/status").status_code == 404


def test_status_pending_then_completed_and_can_review():
    make_payment(status="pending")
    assert client.get(f"/api/pay/{'a' * 32}/status").json() == {"ok": True, "status": "pending", "can_review": False}
    with db.session() as s:
        s.scalar(select(Payment)).status = "completed"
        s.commit()
    assert client.get(f"/api/pay/{'a' * 32}/status").json()["can_review"] is True


def test_status_asks_the_mpesa_app_when_the_webhook_has_not_arrived(monkeypatch):
    make_payment(status="pending", gateway_ref="ws_CO_9", age_seconds=30)
    asked = []
    monkeypatch.setattr("app.main.query_payment_status", lambda ref: asked.append(ref) or "completed")
    body = client.get(f"/api/pay/{'a' * 32}/status").json()
    assert asked == ["ws_CO_9"] and body["status"] == "completed" and body["can_review"] is True


def test_status_does_not_ask_the_mpesa_app_for_brand_new_payments(monkeypatch):
    make_payment(status="pending", age_seconds=1)
    monkeypatch.setattr("app.main.query_payment_status", lambda ref: pytest.fail("should not be called yet"))
    assert client.get(f"/api/pay/{'a' * 32}/status").json()["status"] == "pending"


# ---------- reviews (only after a completed payment) ----------
def post_review(**over):
    data = {"payment_id": "a" * 32, "rating": 5, "name": "Amina", "text": "Quick and clear."}
    data.update(over)
    return client.post("/api/reviews", json=data)


def test_review_needs_a_completed_payment():
    assert post_review().status_code == 403                    # no such payment
    make_payment(status="pending")
    assert post_review().status_code == 403                    # not completed yet


def test_review_is_saved_as_pending_once_per_payment():
    make_payment()
    r = post_review()
    assert r.status_code == 200 and r.json()["ok"] is True
    assert post_review().status_code == 409
    with db.session() as s:
        review = s.scalar(select(Review))
        assert review.status == "pending" and review.rating == 5 and review.name == "Amina"
    assert client.get(f"/api/pay/{'a' * 32}/status").json()["can_review"] is False


def test_review_is_optional_text_and_validated():
    make_payment()
    assert post_review(rating=0).status_code == 422 and post_review(rating=6).status_code == 422
    assert post_review(payment_id="short").status_code == 422
    assert post_review(text="x" * 1001).status_code == 422
    assert post_review(name="", text="").status_code == 200       # a rating alone is fine


def test_review_text_is_cleaned():
    make_payment()
    post_review(name="  Amina \n\t Wanjiru  ", text="Nice\x00 work\x07")
    with db.session() as s:
        review = s.scalar(select(Review))
        assert review.name == "Amina Wanjiru" and review.text == "Nice work"


def test_pending_reviews_are_hidden_and_approved_ones_appear_everywhere():
    pid = make_payment()
    make_review(pid, status="pending", text="Hidden for now")
    assert "Hidden for now" not in client.get("/").text and "Hidden for now" not in client.get("/reviews").text
    with db.session() as s:
        s.scalar(select(Review)).status = "approved"
        s.commit()
    for path in ["/", "/reviews"]:
        text = client.get(path).text
        assert "Hidden for now" in text and "Verified payment" in text
    assert "<loc>https://techyamacraw.co.ke/reviews</loc>" in client.get("/sitemap.xml").text


def test_reviews_page_is_noindex_until_there_are_reviews():
    text = client.get("/reviews").text
    assert 'name="robots" content="noindex"' in text and "No reviews yet" in text
    assert "Leave a review" not in text                       # reviews only come after a payment


def test_home_shows_five_reviews_and_links_to_all():
    seed_approved_reviews(7)
    home = client.get("/").text
    assert home.count('class="panel review"') == 5 and 'href="/reviews"' in home and "See all reviews (7)" in home
    page = client.get("/reviews").text
    assert page.count('class="panel review"') == 7 and "rating-summary" in page and 'name="robots"' not in page


def test_rating_only_reviews_count_in_the_average_but_have_no_card():
    seed_approved_reviews(1, text=True)
    pid = make_payment(public_id="f" * 32)
    make_review(pid, rating=3, text=None, name=None)
    page = client.get("/reviews").text
    assert page.count('class="panel review"') == 1 and "4.0" in page and "2 reviews" in page


# ---------- admin ----------
def test_admin_does_not_exist_without_a_password():
    assert client.get("/MOM", headers=basic()).status_code == 404


def test_admin_requires_login(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.get("/MOM").status_code == 401
    assert client.get("/MOM", headers=basic(password="wrong")).status_code == 401
    r = client.get("/MOM", headers=basic())
    assert r.status_code == 200 and 'name="robots" content="noindex"' in r.text
    assert r.headers["cache-control"] == "no-store"


def test_admin_shows_pending_reviews_and_messages(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), status="pending", text="Please approve me")
    client.post("/api/contact", json=GOOD_CONTACT)
    text = client.get("/MOM", headers=basic()).text
    assert "Please approve me" in text and "jane@example.com" in text and "I need STK Push" in text


def test_admin_approve_and_reject_need_login_and_the_custom_header(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), status="pending")
    assert client.post("/MOM/reviews/1/approve").status_code == 401
    assert client.post("/MOM/reviews/1/approve", headers=basic()).status_code == 403          # no X-Admin-Action
    ok = {**basic(), "x-admin-action": "1"}
    assert client.post("/MOM/reviews/1/bogus", headers=ok).status_code == 404
    assert client.post("/MOM/reviews/99/approve", headers=ok).status_code == 404
    assert client.post("/MOM/reviews/1/approve", headers=ok).json()["status"] == "approved"
    assert client.post("/MOM/reviews/1/reject", headers=ok).json()["status"] == "rejected"


def test_admin_locks_out_after_repeated_wrong_passwords(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    codes = [client.get("/MOM", headers=basic(password="nope")).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    assert client.get("/MOM", headers=basic()).status_code == 429       # even the right password waits


# ---------- payment reason ----------
def test_pay_form_has_a_reason_field_and_the_notice_mentions_it():
    assert 'name="reason"' in client.get("/").text
    assert "reason or invoice number" in client.get("/privacy").text


def test_pay_reason_is_saved_cleaned_and_limited(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {"checkout_request_id": "ws_CO_test"})
    r = client.post("/api/pay", json={**GOOD_PAY, "reason": "  INV-1042 \n deposit\x00 "})
    assert r.status_code == 200
    with db.session() as s:
        assert s.scalar(select(Payment)).reason == "INV-1042 deposit"
    assert client.post("/api/pay", json={**GOOD_PAY, "phone": "0722000111", "reason": "x" * 81}).status_code == 422


def test_pay_reason_is_optional(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {"checkout_request_id": "ws_CO_test"})
    assert client.post("/api/pay", json=GOOD_PAY).status_code == 200
    with db.session() as s:
        assert s.scalar(select(Payment)).reason is None


# ---------- alerts ----------
@pytest.fixture
def alerts(monkeypatch):
    seen = []
    monkeypatch.setattr("app.main.alert", lambda text, email=True: seen.append((text, email)))
    return seen


def test_new_contact_message_sends_an_alert(alerts):
    client.post("/api/contact", json=GOOD_CONTACT)
    assert len(alerts) == 1 and "Jane Wanjiru" in alerts[0][0] and "jane@example.com" in alerts[0][0]
    assert alerts[0][1] is False        # the contact email already reaches your inbox


def test_honeypot_messages_send_no_alert(alerts):
    client.post("/api/contact", json={**GOOD_CONTACT, "website": "spam"})
    assert alerts == []


def test_new_review_sends_an_alert_with_the_payment_details(alerts):
    with db.session() as s:
        s.add(Payment(public_id="a" * 32, phone_masked="2547****678", amount=2500, status="completed", reason="INV-7"))
        s.commit()
    post_review()
    assert len(alerts) == 1 and "5/5" in alerts[0][0] and "Amina" in alerts[0][0] and "INV-7" in alerts[0][0]


def test_payment_completion_alerts_once(monkeypatch, alerts):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    with db.session() as s:
        s.add(Payment(public_id="a" * 32, phone_masked="2547****678", amount=1500, status="pending", reason="Website deposit"))
        s.commit()
    payload = {"reference": "a" * 32, "status": "completed", "amount": 1500, "receipt": "SGL1ABC23"}
    post_webhook(payload)
    post_webhook(payload)                                                   # repeated delivery
    assert len(alerts) == 1
    assert "KES 1,500" in alerts[0][0] and "Website deposit" in alerts[0][0] and "SGL1ABC23" in alerts[0][0]


def test_failed_payments_do_not_alert(monkeypatch, alerts):
    monkeypatch.setenv("WEBHOOK_SECRET", SECRET)
    make_payment(status="pending")
    post_webhook({"reference": "a" * 32, "status": "failed"})
    assert alerts == []


def test_gateway_status_check_alerts_once(monkeypatch, alerts):
    make_payment(status="pending", age_seconds=30)
    monkeypatch.setattr("app.main.query_payment_status", lambda ref: "completed")
    client.get(f"/api/pay/{'a' * 32}/status")
    client.get(f"/api/pay/{'a' * 32}/status")
    assert len(alerts) == 1


def test_notify_sends_telegram_when_configured(monkeypatch):
    from app import notify
    sent = []

    class Ok:
        def raise_for_status(self): pass
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "123:ABC")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(notify.httpx, "post", lambda url, json, timeout: sent.append((url, json)) or Ok())
    notify.alert("hello", email=False)
    assert sent[0][0] == "https://api.telegram.org/bot123:ABC/sendMessage" and sent[0][1] == {"chat_id": "42", "text": "hello"}


def test_notify_never_raises_and_never_logs_the_bot_token(monkeypatch, caplog):
    from app import notify

    def boom(url, json, timeout):
        raise RuntimeError(f"failed: {url}")
    monkeypatch.setenv("TELEGRAM_BOT_TOKEN", "SECRETTOKEN")
    monkeypatch.setenv("TELEGRAM_CHAT_ID", "42")
    monkeypatch.setattr(notify.httpx, "post", boom)
    notify.alert("hello", email=False)
    assert "SECRETTOKEN" not in caplog.text and "Telegram alert failed" in caplog.text


def test_notify_does_nothing_when_nothing_is_configured():
    from app import notify
    notify.alert("hello")          # no SMTP, no Telegram: silently fine


# ---------- admin upgrades ----------
ADMIN_OK = lambda: {**basic(), "x-admin-action": "1"}


def test_admin_login_is_checked_before_the_request_body(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.post("/MOM/reviews", json={"bad": "body"}).status_code == 401
    assert client.post("/MOM/reviews", json={"bad": "body"}, headers=basic()).status_code == 403


def test_admin_can_delete_a_message(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    client.post("/api/contact", json=GOOD_CONTACT)
    assert client.post("/MOM/messages/1/delete").status_code == 401
    assert client.post("/MOM/messages/1/delete", headers=basic()).status_code == 403
    assert client.post("/MOM/messages/99/delete", headers=ADMIN_OK()).status_code == 404
    assert client.post("/MOM/messages/1/delete", headers=ADMIN_OK()).json() == {"ok": True}
    with db.session() as s:
        assert s.scalar(select(ContactMessage)) is None
    assert "jane@example.com" not in client.get("/MOM", headers=basic()).text


def test_admin_can_add_a_review_by_hand_and_it_is_not_marked_verified(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    r = client.post("/MOM/reviews", json={"name": "Jane W.", "rating": 5, "text": "Built my shop payments."}, headers=ADMIN_OK())
    assert r.status_code == 200
    home = client.get("/").text
    assert "Built my shop payments." in home and "Jane W." in home
    assert "Verified payment" not in home
    assert "<loc>https://techyamacraw.co.ke/reviews</loc>" in client.get("/sitemap.xml").text


def test_manual_reviews_are_validated_and_do_not_count_as_payments(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.post("/MOM/reviews", json={"rating": 9, "text": "ok fine"}, headers=ADMIN_OK()).status_code == 422
    assert client.post("/MOM/reviews", json={"rating": 5, "text": ""}, headers=ADMIN_OK()).status_code == 422
    client.post("/MOM/reviews", json={"rating": 5, "text": "Great work"}, headers=ADMIN_OK())
    page = client.get("/MOM", headers=basic()).text
    assert "0 payments (0 completed)" in page and "1 published reviews" in page and "added by hand" in page


def test_admin_lists_payments_with_reason_and_status(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    with db.session() as s:
        s.add(Payment(public_id="a" * 32, phone_masked="2547****678", amount=12500, status="completed", reason="INV-1042", receipt="SGL9"))
        s.add(Payment(public_id="b" * 32, phone_masked="2547****111", amount=300, status="failed"))
        s.commit()
    page = client.get("/MOM", headers=basic()).text
    for text in ["INV-1042", "KES 12,500", "SGL9", "2547****678", "status-chip completed", "status-chip failed"]:
        assert text in page


def test_admin_can_unpublish_a_review(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), text="Visible now")
    assert "Visible now" in client.get("/").text
    assert client.post("/MOM/reviews/1/reject", headers=ADMIN_OK()).json()["status"] == "rejected"
    assert "Visible now" not in client.get("/").text


def test_review_popup_is_switched_off_on_the_admin_page(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert "data-no-review" in client.get("/MOM", headers=basic()).text
    assert "data-no-review" not in client.get("/").text



# ============================================================
# Content management: articles, projects, FAQs
# ============================================================
from app import cms, markup


# ---------- the safe text format ----------
def test_markup_basics():
    html = markup.render("## Title\n\nSome **bold** and *italic* and `code`.\n\n- one\n- two\n\n1. first\n2. second")
    assert "<h2>Title</h2>" in html and "<strong>bold</strong>" in html and "<em>italic</em>" in html
    assert "<code>code</code>" in html and "<ul><li>one</li><li>two</li></ul>" in html and "<ol><li>first</li><li>second</li></ol>" in html


def test_markup_single_hash_becomes_h2_so_there_is_one_h1():
    assert "<h1>" not in markup.render("# Big") and "<h2>Big</h2>" in markup.render("# Big")


def test_markup_escapes_html_and_scripts():
    html = markup.render("<script>alert(1)</script> and <img src=x onerror=alert(1)>")
    assert "<script>" not in html and "&lt;script&gt;" in html and "<img" not in html


def test_markup_only_allows_safe_links():
    assert 'href="https://example.com"' in markup.render("[ok](https://example.com)")
    assert 'rel="noopener noreferrer"' in markup.render("[ok](https://example.com)")
    assert 'href="/about"' in markup.render("[me](/about)") and 'href="mailto:a@b.co"' in markup.render("[mail](mailto:a@b.co)")
    for bad in ["javascript:alert(1)", "data:text/html,hi", "//evil.example", "vbscript:x"]:
        out = markup.render(f"[click]({bad})")
        assert "href=" not in out and "click" in out


def test_markup_code_blocks_are_escaped_and_closed():
    html = markup.render("```\n<b>raw</b> & more\n```\n\nafter")
    assert "<pre><code>&lt;b&gt;raw&lt;/b&gt; &amp; more</code></pre>" in html and "<p>after</p>" in html
    assert "<pre><code>x</code></pre>" in markup.render("```\nx")      # an unfinished block still closes


# ---------- starter content ----------
def test_starter_content_is_added_once_and_stays_deleted():
    from app.models import Article, Faq
    cms.seed_defaults()
    with db.session() as s:
        assert len(s.scalars(select(Faq)).all()) == 4
        arts = s.scalars(select(Article)).all()
        assert len(arts) == 3 and all(a.status == "draft" for a in arts)
    cms.seed_defaults()                                            # a second start adds nothing
    with db.session() as s:
        assert len(s.scalars(select(Faq)).all()) == 4
        for f in s.scalars(select(Faq)).all():
            s.delete(f)
        s.commit()
    cms.seed_defaults()                                            # deleted FAQs do not come back
    with db.session() as s:
        assert s.scalars(select(Faq)).all() == []
    assert client.get("/articles/stk-push-callback-not-arriving").status_code == 404   # starter articles are drafts


# ---------- public articles ----------
def test_published_article_gets_a_page_and_is_linked_everywhere():
    make_article("callbacks-guide", title="How callbacks work")
    page = client.get("/articles/callbacks-guide")
    assert page.status_code == 200 and "How callbacks work" in page.text and "<h2>Why it matters</h2>" in page.text
    assert 'rel="canonical" href="https://techyamacraw.co.ke/articles/callbacks-guide"' in page.text
    assert '"@type":"Article"' in page.text.replace(" ", "") and '"@type":"BreadcrumbList"' in page.text.replace(" ", "")
    assert 'name="robots"' not in page.text
    assert "How callbacks work" in client.get("/articles").text and 'href="/articles/callbacks-guide"' in client.get("/").text
    xml = client.get("/sitemap.xml").text
    assert "/articles/callbacks-guide" in xml and "<loc>https://techyamacraw.co.ke/articles</loc>" in xml


def test_draft_articles_are_hidden_from_everyone_public():
    make_article("secret-draft", status="draft", title="Not ready")
    assert client.get("/articles/secret-draft").status_code == 404
    for path in ["/articles", "/", "/sitemap.xml"]:
        assert "secret-draft" not in client.get(path).text and "Not ready" not in client.get(path).text


def test_articles_page_is_noindex_until_something_is_published():
    page = client.get("/articles").text
    assert 'name="robots" content="noindex"' in page and "No articles yet" in page
    assert "<loc>https://techyamacraw.co.ke/articles</loc>" not in client.get("/sitemap.xml").text


def test_article_page_links_to_other_articles():
    make_article("one", title="First one")
    make_article("two", title="Second two")
    page = client.get("/articles/one").text
    assert "More articles" in page and "Second two" in page and page.count("First one") >= 1


# ---------- public projects ----------
def test_published_project_gets_a_page_and_a_tile():
    make_project(link_url="https://github.com/Emrys55-prog/shop")
    page = client.get("/projects/shop-checkout")
    assert page.status_code == 200 and "Shop checkout" in page.text and "What it does" in page.text
    assert 'href="https://github.com/Emrys55-prog/shop"' in page.text and 'rel="noopener noreferrer"' in page.text
    assert 'href="/projects/shop-checkout"' in client.get("/projects").text
    assert 'href="/projects/shop-checkout"' in client.get("/").text
    assert "/projects/shop-checkout" in client.get("/sitemap.xml").text


def test_draft_projects_are_hidden_and_built_in_projects_stay_first():
    make_project("hidden", status="draft", name="Hidden one")
    make_project("live-one", name="Live one")
    assert client.get("/projects/hidden").status_code == 404 and "Hidden one" not in client.get("/projects").text
    page = client.get("/projects").text
    assert page.index("CrawPay") < page.index("Live one")


def test_home_shows_at_most_four_project_tiles():
    for i in range(5):
        make_project(f"p{i}", name=f"Extra {i}")
    home = client.get("/").text
    assert home.count('class="tile"') == 4
    assert client.get("/projects").text.count('class="tile"') == 7      # 2 built in + 5 new


# ---------- public FAQs ----------
def test_faqs_show_in_order_and_unpublished_ones_stay_hidden():
    make_faq("Second question?", "Second answer", position=2)
    make_faq("First question?", "First answer with **bold**", position=1)
    make_faq("Hidden question?", "Hidden", position=3, published=False)
    home = client.get("/").text
    assert home.index("First question?") < home.index("Second question?")
    assert "Hidden question?" not in home and "<strong>bold</strong>" in home and 'id="faq"' in home


def test_faq_section_disappears_when_there_are_no_questions():
    assert 'id="faq"' not in client.get("/").text


def test_faq_answers_cannot_inject_html():
    make_faq("Safe?", "<script>alert(1)</script>")
    assert "<script>alert(1)</script>" not in client.get("/").text


# ---------- admin: protection ----------
CMS_POSTS = ["/MOM/articles", "/MOM/articles/1", "/MOM/articles/1/delete", "/MOM/projects", "/MOM/projects/1",
             "/MOM/projects/1/delete", "/MOM/faqs", "/MOM/faqs/1", "/MOM/faqs/1/delete", "/MOM/faqs/1/move/up"]
CMS_GETS = ["/MOM/articles", "/MOM/articles/new", "/MOM/articles/1/edit", "/MOM/projects", "/MOM/projects/new",
            "/MOM/projects/1/edit", "/MOM/faqs", "/MOM/preview/articles/1", "/MOM/preview/projects/1"]


@pytest.mark.parametrize("path", CMS_GETS)
def test_content_admin_pages_need_a_login(path, monkeypatch):
    assert client.get(path).status_code == 404                        # no password set: the admin does not exist
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.get(path).status_code == 401


@pytest.mark.parametrize("path", CMS_POSTS)
def test_content_changes_need_login_and_the_custom_header(path, monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    body = {"title": "x" * 5, "name": "xx", "question": "Question?", "answer": "Answer."}
    assert client.post(path, json=body).status_code == 401
    assert client.post(path, json=body, headers=basic()).status_code == 403


# ---------- admin: articles ----------
@pytest.fixture
def admin(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    return {**basic(), "x-admin-action": "1"}


GOOD_ARTICLE = {"title": "Why Callbacks Fail", "description": "A short guide to why M-Pesa callbacks fail and how to fix them.",
                "body": "## The problem\n\n" + "Callbacks can fail for many reasons. " * 6, "status": "draft"}


def test_create_article_makes_a_draft_and_sends_you_to_the_editor(admin):
    r = client.post("/MOM/articles", json=GOOD_ARTICLE, headers=admin)
    assert r.status_code == 200 and r.json()["slug"] == "why-callbacks-fail" and r.json()["redirect"] == "/MOM/articles/1/edit"
    assert client.get("/articles/why-callbacks-fail").status_code == 404      # still a draft
    page = client.get("/MOM/articles/1/edit", headers=basic()).text
    assert "Why Callbacks Fail" in page and "The problem" in page


def test_slugs_are_made_from_the_title_and_kept_unique(admin):
    for _ in range(2):
        client.post("/MOM/articles", json=GOOD_ARTICLE, headers=admin)
    client.post("/MOM/articles", json={**GOOD_ARTICLE, "title": "Ünïcode & Symbols!!"}, headers=admin)
    with db.session() as s:
        from app.models import Article
        assert [a.slug for a in s.scalars(select(Article).order_by(Article.id))] == ["why-callbacks-fail", "why-callbacks-fail-2", "unicode-symbols"]


def test_article_validation(admin):
    assert client.post("/MOM/articles", json={**GOOD_ARTICLE, "title": "Hi"}, headers=admin).status_code == 422
    r = client.post("/MOM/articles", json={**GOOD_ARTICLE, "slug": "Bad Slug!"}, headers=admin)
    assert r.status_code == 422 and "slug" in r.json()["errors"]


def test_publishing_needs_a_real_description_and_content(admin):
    r = client.post("/MOM/articles", json={**GOOD_ARTICLE, "status": "published", "description": "short", "body": "tiny"}, headers=admin)
    assert r.status_code == 422 and set(r.json()["errors"]) == {"description", "body"}
    assert client.post("/MOM/articles", json={**GOOD_ARTICLE, "description": "short", "body": "tiny"}, headers=admin).status_code == 200   # a draft may be rough


def test_publishing_makes_it_appear_automatically_and_unpublishing_removes_it(admin):
    client.post("/MOM/articles", json=GOOD_ARTICLE, headers=admin)
    assert client.post("/MOM/articles/1", json={**GOOD_ARTICLE, "status": "published"}, headers=admin).status_code == 200
    page = client.get("/articles/why-callbacks-fail")
    assert page.status_code == 200 and "The problem" in page.text
    assert "Why Callbacks Fail" in client.get("/").text and "/articles/why-callbacks-fail" in client.get("/sitemap.xml").text
    client.post("/MOM/articles/1", json={**GOOD_ARTICLE, "status": "draft"}, headers=admin)
    assert client.get("/articles/why-callbacks-fail").status_code == 404
    assert "why-callbacks-fail" not in client.get("/sitemap.xml").text


def test_a_published_address_never_changes(admin):
    client.post("/MOM/articles", json={**GOOD_ARTICLE, "status": "published"}, headers=admin)
    r = client.post("/MOM/articles/1", json={**GOOD_ARTICLE, "status": "published", "title": "A New Title", "slug": "something-else"}, headers=admin)
    assert r.json()["slug"] == "why-callbacks-fail"
    page = client.get("/articles/why-callbacks-fail").text
    assert "A New Title" in page
    assert client.get("/articles/something-else").status_code == 404


def test_edit_changes_the_content_and_the_page_follows(admin):
    client.post("/MOM/articles", json={**GOOD_ARTICLE, "status": "published"}, headers=admin)
    client.post("/MOM/articles/1", json={**GOOD_ARTICLE, "status": "published", "body": "## Brand new section\n\n" + "Fresh words here. " * 10}, headers=admin)
    assert "Brand new section" in client.get("/articles/why-callbacks-fail").text


def test_preview_shows_a_draft_only_to_the_admin(admin):
    client.post("/MOM/articles", json=GOOD_ARTICLE, headers=admin)
    page = client.get("/MOM/preview/articles/1", headers=basic())
    assert page.status_code == 200 and "Preview" in page.text and 'name="robots" content="noindex"' in page.text and "The problem" in page.text
    assert client.get("/MOM/preview/articles/1").status_code == 401
    assert client.get("/MOM/preview/articles/99", headers=basic()).status_code == 404


def test_delete_article(admin):
    client.post("/MOM/articles", json={**GOOD_ARTICLE, "status": "published"}, headers=admin)
    assert client.post("/MOM/articles/1/delete", headers=admin).json() == {"ok": True}
    assert client.get("/articles/why-callbacks-fail").status_code == 404
    assert client.post("/MOM/articles/1/delete", headers=admin).status_code == 404
    assert client.post("/MOM/articles/99", json=GOOD_ARTICLE, headers=admin).status_code == 404


def test_article_list_page_shows_status_and_links(admin):
    client.post("/MOM/articles", json={**GOOD_ARTICLE, "status": "published"}, headers=admin)
    client.post("/MOM/articles", json={**GOOD_ARTICLE, "title": "Second draft"}, headers=admin)
    page = client.get("/MOM/articles", headers=basic()).text
    for text in ["Why Callbacks Fail", "Second draft", "View live", "/MOM/preview/articles/2", "New article"]:
        assert text in page


# ---------- admin: projects ----------
GOOD_PROJECT = {"name": "Shop Checkout", "tag": "E-commerce", "status_label": "Completed",
                "summary": "An M-Pesa checkout for an online shop.", "icon": "globe", "link_url": "",
                "body": "## What it does\n\nTakes payments at checkout and records each one once.", "status": "draft"}


def test_create_and_publish_a_project_makes_a_tile_and_a_page(admin):
    r = client.post("/MOM/projects", json=GOOD_PROJECT, headers=admin)
    assert r.json()["slug"] == "shop-checkout" and r.json()["redirect"] == "/MOM/projects/1/edit"
    assert client.get("/projects/shop-checkout").status_code == 404
    client.post("/MOM/projects/1", json={**GOOD_PROJECT, "status": "published"}, headers=admin)
    assert client.get("/projects/shop-checkout").status_code == 200
    assert "Shop Checkout" in client.get("/projects").text and "Shop Checkout" in client.get("/").text
    assert "/projects/shop-checkout" in client.get("/sitemap.xml").text


def test_project_validation(admin):
    assert client.post("/MOM/projects", json={**GOOD_PROJECT, "icon": "rocket"}, headers=admin).status_code == 422
    r = client.post("/MOM/projects", json={**GOOD_PROJECT, "link_url": "javascript:alert(1)"}, headers=admin)
    assert r.status_code == 422 and "link_url" in r.json()["errors"]
    r = client.post("/MOM/projects", json={**GOOD_PROJECT, "status": "published", "summary": "short", "body": "tiny"}, headers=admin)
    assert r.status_code == 422 and set(r.json()["errors"]) == {"summary", "body"}


def test_project_slug_is_locked_once_published_and_preview_works(admin):
    client.post("/MOM/projects", json={**GOOD_PROJECT, "status": "published"}, headers=admin)
    r = client.post("/MOM/projects/1", json={**GOOD_PROJECT, "status": "published", "name": "Renamed", "slug": "other"}, headers=admin)
    assert r.json()["slug"] == "shop-checkout"
    client.post("/MOM/projects", json={**GOOD_PROJECT, "name": "Draft Project"}, headers=admin)
    assert "Preview" in client.get("/MOM/preview/projects/2", headers=basic()).text


def test_delete_project_and_list_page(admin):
    client.post("/MOM/projects", json={**GOOD_PROJECT, "status": "published"}, headers=admin)
    page = client.get("/MOM/projects", headers=basic()).text
    assert "Shop Checkout" in page and "/MOM/projects/1/edit" in page
    assert client.post("/MOM/projects/1/delete", headers=admin).json() == {"ok": True}
    assert client.get("/projects/shop-checkout").status_code == 404
    assert client.get("/MOM/projects/1/edit", headers=basic()).status_code == 404


# ---------- admin: FAQs ----------
def test_add_edit_and_delete_a_faq(admin):
    assert client.post("/MOM/faqs", json={"question": "Do you work remotely?", "answer": "Yes, from Nairobi."}, headers=admin).json()["ok"]
    assert "Do you work remotely?" in client.get("/").text
    assert client.post("/MOM/faqs/1", json={"question": "Changed question?", "answer": "Changed answer.", "published": True}, headers=admin).json()["ok"]
    assert "Changed question?" in client.get("/").text
    client.post("/MOM/faqs/1", json={"question": "Changed question?", "answer": "Changed answer.", "published": False}, headers=admin)
    assert "Changed question?" not in client.get("/").text                      # hidden, but still in the admin
    assert "Changed question?" in client.get("/MOM/faqs", headers=basic()).text
    assert client.post("/MOM/faqs/1/delete", headers=admin).json() == {"ok": True}
    assert client.post("/MOM/faqs/1/delete", headers=admin).status_code == 404


def test_faq_validation(admin):
    r = client.post("/MOM/faqs", json={"question": "Hi", "answer": "x"}, headers=admin)
    assert r.status_code == 422 and set(r.json()["errors"]) == {"question", "answer"}


def test_faq_order_can_be_changed(admin):
    for q in ["Alpha question?", "Bravo question?", "Charlie question?"]:
        client.post("/MOM/faqs", json={"question": q, "answer": "An answer."}, headers=admin)
    client.post("/MOM/faqs/3/move/up", headers=admin)          # Charlie above Bravo
    home = client.get("/").text
    assert home.index("Alpha question?") < home.index("Charlie question?") < home.index("Bravo question?")
    client.post("/MOM/faqs/1/move/down", headers=admin)        # Alpha below Charlie
    home = client.get("/").text
    assert home.index("Charlie question?") < home.index("Alpha question?")
    assert client.post("/MOM/faqs/1/move/sideways", headers=admin).status_code == 404
    assert client.post("/MOM/faqs/99/move/up", headers=admin).status_code == 404
    client.post("/MOM/faqs/2/move/up", headers=admin)          # already near the top: nothing breaks
    from app.models import Faq
    with db.session() as s:
        assert sorted(f.position for f in s.scalars(select(Faq))) == [1, 2, 3]


# ---------- local testing switch ----------
def test_fake_gateway_switch_lets_a_payment_start_without_a_real_gateway(monkeypatch):
    assert client.post("/api/pay", json=GOOD_PAY).status_code == 503          # off by default
    limiter.clear()
    monkeypatch.setenv("PAYMENTS_FAKE", "1")
    r = client.post("/api/pay", json=GOOD_PAY)
    assert r.status_code == 200 and r.json()["payment_id"]
    with db.session() as s:
        assert s.scalars(select(Payment).where(Payment.status == "pending")).first().gateway_ref.startswith("FAKE-")



# ============================================================
# Private admin address, editable content pages, placeholder guard
# ============================================================
def test_admin_lives_at_mom_and_the_old_address_is_gone(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.get("/MOM", headers=basic()).status_code == 200
    for old in ["/admin", "/admin/articles", "/mom", "/Mom", "/MOM-x"]:
        assert client.get(old, headers=basic()).status_code == 404       # case matters; nothing else answers


def test_a_path_that_only_starts_with_the_admin_name_is_an_ordinary_404(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    r = client.get("/MOMENT")
    assert r.status_code == 404 and "Page not found" in r.text and "WWW-Authenticate" not in r.headers


def test_admin_pages_tell_search_engines_to_stay_away_and_are_never_cached(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    r = client.get("/MOM", headers=basic())
    assert r.headers["x-robots-tag"] == "noindex, nofollow" and r.headers["cache-control"] == "no-store"
    assert "x-robots-tag" not in client.get("/").headers


def test_every_admin_link_and_button_uses_the_new_address(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), status="pending")
    client.post("/api/contact", json=GOOD_CONTACT)
    make_article("a-post")
    for path in ["/MOM", "/MOM/articles", "/MOM/projects", "/MOM/pages", "/MOM/faqs", "/MOM/articles/new", "/MOM/pages/about/edit"]:
        text = client.get(path, headers=basic()).text
        assert '"/admin' not in text and "'/admin" not in text, path
        assert 'href="/MOM/articles"' in text, path


def test_public_pages_never_mention_the_admin_address():
    for path in ["/", "/about", "/articles", "/projects", "/privacy", "/robots.txt", "/sitemap.xml"]:
        assert "/MOM" not in client.get(path).text and "/admin" not in client.get(path).text


# ---------- FAQ text format ----------
def test_faq_text_round_trips_and_reports_mistakes():
    items, error = cms.parse_faq("Q: How long?\nA: A week.\nStill the answer.\n\nQ: Cost?\nA: From KES 500.")
    assert error is None and items == [("How long?", "A week.\nStill the answer."), ("Cost?", "From KES 500.")]
    assert cms.parse_faq(cms.faq_to_text(items))[0] == items
    assert cms.parse_faq("")[0] == [] and cms.parse_faq("")[1] is None
    assert cms.parse_faq("A: no question")[1] and cms.parse_faq("Q: only a question")[1]
    assert cms.parse_faq("just text")[1]


# ---------- content pages: starter text, editing, publishing ----------
ALL_CONTENT = ["/services", "/services/mpesa-integration", "/services/backend-development", "/services/hosting",
               "/case-studies/daraja-platform", "/about"]
GOOD_PAGE = {"title": "About Emmanuel Juma Odero | Techyamacraw", "description": "Emmanuel Juma Odero builds M-Pesa integrations and backend systems in Nairobi.",
             "h1": "About Emmanuel", "lead": "A software engineer in Nairobi.", "status": "draft",
             "body": "## Who I am\n\nI build M-Pesa integrations and the backend systems behind them for businesses in Kenya. " * 2,
             "faq": "Q: Do you work remotely?\nA: Yes, from Nairobi."}


@pytest.mark.parametrize("path", ALL_CONTENT)
def test_content_pages_still_show_their_starter_text_as_drafts(path):
    text = client.get(path).text
    assert "draft-banner" in text and 'name="robots" content="noindex"' in text


def test_pages_list_and_edit_screens(admin):
    page = client.get("/MOM/pages", headers=basic()).text
    for h in ["About Emmanuel Juma Odero", "Services", "/services/hosting", "/case-studies/daraja-platform"]:
        assert h in page
    edit = client.get("/MOM/pages/services--mpesa-integration/edit", headers=basic()).text
    assert "[Placeholder" in edit and "Page address (fixed): /services/mpesa-integration" in edit
    assert client.get("/MOM/pages/nope/edit", headers=basic()).status_code == 404
    assert client.get("/MOM/preview/pages/nope", headers=basic()).status_code == 404


def test_saving_a_draft_page_changes_the_text_but_keeps_it_hidden(admin):
    assert client.post("/MOM/pages/about", json=GOOD_PAGE, headers=admin).json()["ok"] is True
    page = client.get("/about").text
    assert "About Emmanuel" in page and "Do you work remotely?" in page and "draft-banner" in page
    assert 'name="robots" content="noindex"' in page
    assert "/about" not in client.get("/sitemap.xml").text.replace("/about-", "")


def test_publishing_a_page_makes_it_indexable_and_adds_it_to_the_sitemap(admin):
    r = client.post("/MOM/pages/about", json={**GOOD_PAGE, "status": "published"}, headers=admin)
    assert r.status_code == 200
    page = client.get("/about").text
    assert "draft-banner" not in page and 'name="robots"' not in page and '"@type":"BreadcrumbList"' in page.replace(" ", "")
    assert "<h2>Who I am</h2>" in page and "<summary>Do you work remotely?</summary>" in page
    assert "<loc>https://techyamacraw.co.ke/about</loc>" in client.get("/sitemap.xml").text
    client.post("/MOM/pages/about", json={**GOOD_PAGE, "status": "draft"}, headers=admin)         # unpublish
    assert "<loc>https://techyamacraw.co.ke/about</loc>" not in client.get("/sitemap.xml").text


def test_page_titles_and_descriptions_come_from_the_editor(admin):
    client.post("/MOM/pages/about", json={**GOOD_PAGE, "title": "My Own Title Here"}, headers=admin)
    text = client.get("/about").text
    assert "<title>My Own Title Here</title>" in text and 'content="My Own Title Here"' in text


def test_services_overview_can_go_live_without_body_text_but_other_pages_cannot(admin):
    base = {**GOOD_PAGE, "body": "", "faq": "", "status": "published"}
    assert client.post("/MOM/pages/services", json=base, headers=admin).status_code == 200      # its cards carry the content
    assert 'href="/services/hosting"' in client.get("/services").text
    r = client.post("/MOM/pages/about", json=base, headers=admin)
    assert r.status_code == 422 and "body" in r.json()["errors"]


def test_pages_cannot_be_published_with_placeholder_notes(admin):
    for field in ["title", "description", "h1", "lead", "body", "faq"]:
        bad = {**GOOD_PAGE, "status": "published", field: GOOD_PAGE[field] + " [Placeholder: write this later]"}
        if field == "faq":
            bad["faq"] = "Q: Why?\nA: [Placeholder: answer]"
        r = client.post("/MOM/pages/about", json=bad, headers=admin)
        assert r.status_code == 422 and field in r.json()["errors"], field
    assert client.post("/MOM/pages/about", json={**GOOD_PAGE, "body": GOOD_PAGE["body"] + "[Placeholder: x]"}, headers=admin).status_code == 200  # a draft may keep notes


def test_the_starter_pages_cannot_go_live_until_their_placeholders_are_replaced(admin):
    starter = cms.page_fields("/services/mpesa-integration")
    r = client.post("/MOM/pages/services--mpesa-integration", json={**starter, "status": "published"}, headers=admin)
    assert r.status_code == 422 and "[Placeholder" in str(r.json()["errors"])


def test_page_validation_and_faq_mistakes(admin):
    r = client.post("/MOM/pages/about", json={**GOOD_PAGE, "title": "Hi", "h1": "x"}, headers=admin)
    assert r.status_code == 422 and {"title", "h1"} <= set(r.json()["errors"])
    r = client.post("/MOM/pages/about", json={**GOOD_PAGE, "faq": "Q: A question with no answer"}, headers=admin)
    assert r.status_code == 422 and "faq" in r.json()["errors"]
    short = {**GOOD_PAGE, "status": "published", "description": "too short"}
    assert "description" in client.post("/MOM/pages/about", json=short, headers=admin).json()["errors"]


def test_page_changes_need_login_and_the_custom_header(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.post("/MOM/pages/about", json=GOOD_PAGE).status_code == 401
    assert client.post("/MOM/pages/about", json=GOOD_PAGE, headers=basic()).status_code == 403
    assert client.get("/MOM/preview/pages/about").status_code == 401


def test_page_preview_shows_a_draft_to_the_admin_only(admin):
    client.post("/MOM/pages/about", json=GOOD_PAGE, headers=admin)
    page = client.get("/MOM/preview/pages/about", headers=basic()).text
    assert "Preview" in page and 'name="robots" content="noindex"' in page and "Who I am" in page


def test_page_text_cannot_inject_html(admin):
    client.post("/MOM/pages/about", json={**GOOD_PAGE, "body": "<script>alert(1)</script> [x](javascript:alert(1))"}, headers=admin)
    page = client.get("/about").text
    assert "<script>alert(1)</script>" not in page and "javascript:" not in page


# ---------- placeholder guard for articles and projects ----------
def test_articles_and_projects_with_placeholder_notes_cannot_go_live(admin):
    r = client.post("/MOM/articles", json={**GOOD_ARTICLE, "status": "published", "body": GOOD_ARTICLE["body"] + "\n\n[Placeholder: finish me]"}, headers=admin)
    assert r.status_code == 422 and "Placeholder" in r.json()["errors"]["body"]
    r = client.post("/MOM/projects", json={**GOOD_PROJECT, "status": "published", "summary": "[Placeholder: summary goes here]"}, headers=admin)
    assert r.status_code == 422 and "summary" in r.json()["errors"]
    assert client.post("/MOM/articles", json={**GOOD_ARTICLE, "body": "[Placeholder: later]"}, headers=admin).status_code == 200   # drafts may


def test_the_starter_articles_stay_drafts_until_their_placeholders_are_gone(admin):
    cms.seed_defaults()
    from app.models import Article
    with db.session() as s:
        starter = s.scalars(select(Article)).first()
        data = {"title": starter.title, "slug": starter.slug, "description": starter.description, "body": starter.body}
    r = client.post(f"/MOM/articles/{starter.id}", json={**data, "status": "published"}, headers=admin)
    assert r.status_code == 422 and "Placeholder" in r.json()["errors"]["body"]
