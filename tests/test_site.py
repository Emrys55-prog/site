import hashlib
import hmac
import json
import re
from datetime import timedelta

import pytest
from fastapi.testclient import TestClient
from sqlalchemy import select

from app import db
from app.main import app
from app.models import ContactMessage, Payment, Review, utcnow
from app.payments_client import normalize_phone
from app.ratelimit import limiter

client = TestClient(app)
SECRET = "test-webhook-secret"


@pytest.fixture(autouse=True)
def _clean_state(monkeypatch):
    """Every test: fresh in-memory database, empty rate limiter, no real email/payment/admin settings."""
    limiter.clear()
    db.configure("sqlite://")
    for var in ("SMTP_HOST", "SMTP_USER", "SMTP_PASSWORD", "CONTACT_TO", "PAYMENTS_API_URL", "PAYMENTS_STATUS_URL",
                "PAYMENTS_API_KEY", "WEBHOOK_SECRET", "ADMIN_PASSWORD", "ADMIN_USER"):
        monkeypatch.delenv(var, raising=False)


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
             "/articles", "/articles/stk-push-callback-not-arriving"]


# ---------- pages ----------
def test_health():
    assert client.get("/api/health").json() == {"status": "ok"}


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
               "/case-studies/daraja-platform", "/about", "/articles/stk-push-callback-not-arriving"]


@pytest.mark.parametrize("path", DRAFT_PAGES)
def test_draft_pages_are_noindex_with_a_banner(path):
    text = client.get(path).text
    assert 'name="robots" content="noindex"' in text and "draft-banner" in text


def test_sitemap_has_real_pages_only():
    xml = client.get("/sitemap.xml").text
    for path in ["/", "/crawpay", "/projects", "/privacy"]:
        assert f"<loc>https://techyamacraw.co.ke{path}</loc>" in xml if path != "/" else "<loc>https://techyamacraw.co.ke/</loc>" in xml
    for hidden in ["/services", "/about", "/articles", "/reviews", "/admin"]:
        assert f"techyamacraw.co.ke{hidden}<" not in xml


def test_sitemap_adds_pages_when_they_are_no_longer_drafts(monkeypatch):
    from app import content, main
    monkeypatch.setitem(content.ARTICLES[0], "draft", False)
    monkeypatch.setitem(main.PAGES["/about"], "draft", True)
    xml = client.get("/sitemap.xml").text
    assert "/articles/stk-push-callback-not-arriving" in xml and "<loc>https://techyamacraw.co.ke/articles</loc>" in xml
    text = client.get("/articles/stk-push-callback-not-arriving").text
    assert '"@type": "Article"' in text.replace('":"', '": "') or '"@type":"Article"' in text


def test_robots_hides_admin_and_api_and_lists_sitemap():
    text = client.get("/robots.txt").text
    assert "Disallow: /admin" in text and "Disallow: /api/" in text and "Sitemap:" in text


def test_security_txt():
    text = client.get("/.well-known/security.txt").text
    assert "Contact: mailto:hello@techyamacraw.co.ke" in text and "Expires:" in text


# ---------- open graph, social, translate, privacy ----------
def test_open_graph_and_twitter_tags_with_absolute_image():
    text = client.get("/").text
    assert 'property="og:image" content="https://techyamacraw.co.ke/static/images/og-image.png"' in text
    assert 'name="twitter:card" content="summary_large_image"' in text
    assert 'property="og:site_name"' in text and 'property="og:image:width" content="1200"' in text
    assert 'property="og:type" content="article"' in client.get("/articles/stk-push-callback-not-arriving").text
    assert client.get("/static/images/og-image.png").status_code == 200


def test_social_links_show_only_the_ones_with_urls():
    text = client.get("/").text
    assert 'class="social-rail"' in text
    assert "github.com/Emrys55-prog" in text and "wa.me/254725951925" in text and "mailto:hello@techyamacraw.co.ke" in text
    assert "linkedin.com" not in text and 'aria-label="LinkedIn"' not in text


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


@pytest.mark.parametrize("path", ALL_PAGES)
def test_no_inline_event_handlers_that_the_csp_would_block(path):
    assert not re.search(r"\son(error|click|load|submit|change)=", client.get(path).text)


# ---------- hero, cv, assets, workflow, forms ----------
def test_hero_has_download_cv_and_no_stk_demo_wording():
    text = client.get("/").text
    assert "Download CV" in text and 'href="/cv"' in text
    for gone in ["Try the payment demo", "Try an M-Pesa prompt", "Try M-Pesa Express"]:
        assert gone not in text


def test_cv_404_when_missing_and_download_when_present(monkeypatch, tmp_path):
    monkeypatch.setattr("app.main.CV_FILE", tmp_path / "missing.pdf")
    assert client.get("/cv").status_code == 404
    cv = tmp_path / "Emmanuel-Juma-Odero-CV.pdf"
    cv.write_bytes(b"%PDF-1.4 test")
    monkeypatch.setattr("app.main.CV_FILE", cv)
    r = client.get("/cv")
    assert r.status_code == 200 and r.headers["content-type"] == "application/pdf" and "attachment" in r.headers["content-disposition"]


def test_static_urls_are_versioned_and_theme_toggle_present():
    text = client.get("/").text
    assert "/static/css/style.css?v=" in text and "/static/js/site.js?v=" in text
    assert 'id="theme-toggle"' in text and 'localStorage.getItem("theme")' in text


def test_home_sections_forms_workflow_and_review_dialog():
    text = client.get("/").text
    for marker in ['id="services"', 'id="work"', 'id="process"', 'id="faq"', 'id="contact"', 'id="pay-form"',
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
    codes = [client.post("/api/contact", json=GOOD_CONTACT).status_code for _ in range(6)]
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


def test_pay_same_phone_is_limited(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {})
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
    assert client.get("/admin", headers=basic()).status_code == 404


def test_admin_requires_login(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.get("/admin").status_code == 401
    assert client.get("/admin", headers=basic(password="wrong")).status_code == 401
    r = client.get("/admin", headers=basic())
    assert r.status_code == 200 and 'name="robots" content="noindex"' in r.text
    assert r.headers["cache-control"] == "no-store"


def test_admin_shows_pending_reviews_and_messages(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), status="pending", text="Please approve me")
    client.post("/api/contact", json=GOOD_CONTACT)
    text = client.get("/admin", headers=basic()).text
    assert "Please approve me" in text and "jane@example.com" in text and "I need STK Push" in text


def test_admin_approve_and_reject_need_login_and_the_custom_header(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), status="pending")
    assert client.post("/admin/reviews/1/approve").status_code == 401
    assert client.post("/admin/reviews/1/approve", headers=basic()).status_code == 403          # no X-Admin-Action
    ok = {**basic(), "x-admin-action": "1"}
    assert client.post("/admin/reviews/1/bogus", headers=ok).status_code == 404
    assert client.post("/admin/reviews/99/approve", headers=ok).status_code == 404
    assert client.post("/admin/reviews/1/approve", headers=ok).json()["status"] == "approved"
    assert client.post("/admin/reviews/1/reject", headers=ok).json()["status"] == "rejected"


def test_admin_locks_out_after_repeated_wrong_passwords(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    codes = [client.get("/admin", headers=basic(password="nope")).status_code for _ in range(11)]
    assert codes[:10] == [401] * 10 and codes[10] == 429
    assert client.get("/admin", headers=basic()).status_code == 429       # even the right password waits


# ---------- payment reason ----------
def test_pay_form_has_a_reason_field_and_the_notice_mentions_it():
    assert 'name="reason"' in client.get("/").text
    assert "reason or invoice number" in client.get("/privacy").text


def test_pay_reason_is_saved_cleaned_and_limited(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {})
    r = client.post("/api/pay", json={**GOOD_PAY, "reason": "  INV-1042 \n deposit\x00 "})
    assert r.status_code == 200
    with db.session() as s:
        assert s.scalar(select(Payment)).reason == "INV-1042 deposit"
    assert client.post("/api/pay", json={**GOOD_PAY, "phone": "0722000111", "reason": "x" * 81}).status_code == 422


def test_pay_reason_is_optional(monkeypatch):
    monkeypatch.setattr("app.main.request_stk_push", lambda *a, **k: {})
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
    assert client.post("/admin/reviews", json={"bad": "body"}).status_code == 401
    assert client.post("/admin/reviews", json={"bad": "body"}, headers=basic()).status_code == 403


def test_admin_can_delete_a_message(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    client.post("/api/contact", json=GOOD_CONTACT)
    assert client.post("/admin/messages/1/delete").status_code == 401
    assert client.post("/admin/messages/1/delete", headers=basic()).status_code == 403
    assert client.post("/admin/messages/99/delete", headers=ADMIN_OK()).status_code == 404
    assert client.post("/admin/messages/1/delete", headers=ADMIN_OK()).json() == {"ok": True}
    with db.session() as s:
        assert s.scalar(select(ContactMessage)) is None
    assert "jane@example.com" not in client.get("/admin", headers=basic()).text


def test_admin_can_add_a_review_by_hand_and_it_is_not_marked_verified(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    r = client.post("/admin/reviews", json={"name": "Jane W.", "rating": 5, "text": "Built my shop payments."}, headers=ADMIN_OK())
    assert r.status_code == 200
    home = client.get("/").text
    assert "Built my shop payments." in home and "Jane W." in home
    assert "Verified payment" not in home
    assert "<loc>https://techyamacraw.co.ke/reviews</loc>" in client.get("/sitemap.xml").text


def test_manual_reviews_are_validated_and_do_not_count_as_payments(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert client.post("/admin/reviews", json={"rating": 9, "text": "ok fine"}, headers=ADMIN_OK()).status_code == 422
    assert client.post("/admin/reviews", json={"rating": 5, "text": ""}, headers=ADMIN_OK()).status_code == 422
    client.post("/admin/reviews", json={"rating": 5, "text": "Great work"}, headers=ADMIN_OK())
    page = client.get("/admin", headers=basic()).text
    assert "0 payments (0 completed)" in page and "1 published reviews" in page and "added by hand" in page


def test_admin_lists_payments_with_reason_and_status(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    with db.session() as s:
        s.add(Payment(public_id="a" * 32, phone_masked="2547****678", amount=12500, status="completed", reason="INV-1042", receipt="SGL9"))
        s.add(Payment(public_id="b" * 32, phone_masked="2547****111", amount=300, status="failed"))
        s.commit()
    page = client.get("/admin", headers=basic()).text
    for text in ["INV-1042", "KES 12,500", "SGL9", "2547****678", "status-chip completed", "status-chip failed"]:
        assert text in page


def test_admin_can_unpublish_a_review(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    make_review(make_payment(), text="Visible now")
    assert "Visible now" in client.get("/").text
    assert client.post("/admin/reviews/1/reject", headers=ADMIN_OK()).json()["status"] == "rejected"
    assert "Visible now" not in client.get("/").text


# ---------- upgrading an older database ----------
def test_an_old_database_gets_the_new_columns(tmp_path):
    import sqlite3
    path = tmp_path / "old.db"
    con = sqlite3.connect(path)
    con.execute("CREATE TABLE payments (id INTEGER PRIMARY KEY, public_id VARCHAR(32) UNIQUE, phone_masked VARCHAR(20), "
                "amount INTEGER, status VARCHAR(12), gateway_ref VARCHAR(100), receipt VARCHAR(40), created_at DATETIME, completed_at DATETIME)")
    con.execute("INSERT INTO payments (public_id, phone_masked, amount, status, created_at) VALUES ('x', '2547****000', 100, 'completed', '2026-01-01')")
    con.commit()
    con.close()
    db.configure(f"sqlite:///{path}")
    with db.session() as s:
        old = s.scalar(select(Payment))
        assert old.source == "site" and old.reason is None
        s.add(Payment(public_id="y", phone_masked="2547****111", amount=5, reason="after upgrade"))
        s.commit()


def test_review_popup_is_switched_off_on_the_admin_page(monkeypatch):
    monkeypatch.setenv("ADMIN_PASSWORD", "pw")
    assert "data-no-review" in client.get("/admin", headers=basic()).text
    assert "data-no-review" not in client.get("/").text
