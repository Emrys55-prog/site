"""Content helpers: slugs, reading data for the public pages, and the starter content."""
import re
import unicodedata

from sqlalchemy import func, select

from app import db, markup
from app.content import ARTICLES as STARTER_ARTICLES, CONTENT_PAGES
from app.models import Article, Faq, Project, SitePage, SiteSetting, utcnow

SLUG_RE = re.compile(r"[a-z0-9]+(?:-[a-z0-9]+)*")
ICONS = ("generic", "payments", "code", "globe", "phone", "chart")


def slugify(text: str) -> str:
    text = unicodedata.normalize("NFKD", text).encode("ascii", "ignore").decode()
    return re.sub(r"[^a-z0-9]+", "-", text.lower()).strip("-")[:70].strip("-")


def unique_slug(session, model, base: str, exclude_id=None) -> str:
    base = base or "item"
    slug, n = base, 2
    while True:
        query = select(model.id).where(model.slug == slug)
        if exclude_id:
            query = query.where(model.id != exclude_id)
        if session.scalar(query) is None:
            return slug
        slug, n = f"{base}-{n}", n + 1


def read_minutes(body: str) -> int:
    return max(1, round(len((body or "").split()) / 200))


def article_dict(a: Article, with_body: bool = False) -> dict:
    d = {"id": a.id, "slug": a.slug, "title": a.title, "description": a.description, "status": a.status,
         "date": (a.published_at or a.created_at).strftime("%Y-%m-%d"), "modified": a.updated_at.strftime("%Y-%m-%d"),
         "read_min": read_minutes(a.body), "draft": a.status != "published"}
    if with_body:
        d["body"] = a.body
        d["body_html"] = markup.render(a.body)
    return d


def project_dict(p: Project, with_body: bool = False) -> dict:
    d = {"id": p.id, "slug": p.slug, "name": p.name, "tag": p.tag, "status": p.status_label, "summary": p.summary,
         "icon": p.icon, "url": f"/projects/{p.slug}", "link_url": p.link_url or "", "publish_status": p.status,
         "modified": p.updated_at.strftime("%Y-%m-%d")}
    if with_body:
        d["body"] = p.body
        d["body_html"] = markup.render(p.body)
    return d


def published_articles(limit: int | None = None) -> list[dict]:
    with db.session() as s:
        query = select(Article).where(Article.status == "published").order_by(Article.published_at.desc(), Article.id.desc())
        if limit:
            query = query.limit(limit)
        return [article_dict(a) for a in s.scalars(query)]


def published_projects() -> list[dict]:
    with db.session() as s:
        rows = s.scalars(select(Project).where(Project.status == "published").order_by(Project.published_at.desc(), Project.id.desc()))
        return [project_dict(p) for p in rows]


def faq_list(published_only: bool = True) -> list[dict]:
    with db.session() as s:
        query = select(Faq).order_by(Faq.position, Faq.id)
        if published_only:
            query = query.where(Faq.published.is_(True))
        return [{"id": f.id, "question": f.question, "answer": f.answer, "answer_html": markup.render(f.answer),
                 "published": f.published, "position": f.position} for f in s.scalars(query)]


DEFAULT_FAQS = [
    ("How much does it cost?", "The first consultation is free and small projects start from KES 500. Larger work is quoted after we agree the scope."),
    ("Do I need a Safaricom developer account?", "Yes, M-Pesa integrations run on credentials from Safaricom's Daraja platform. I can guide you through getting them."),
    ("Is my customers' payment data safe?", "Secrets stay on the server and never in the browser, and each business's data is kept separate from the others."),
    ("Can you fix an existing M-Pesa integration?", "Yes. Common problems like STK Push timeouts or callbacks that never arrive are things I work on."),
]


def _starter_body(sections) -> str:
    parts = []
    for s in sections:
        parts.append(f"## {s['h']}")
        parts.extend(s.get("paras", []))
        if s.get("items"):
            parts.append("\n".join(f"- {i}" for i in s["items"]))
    return "\n\n".join(parts)


def seed_defaults() -> None:
    """Add the starter FAQs and the three draft articles once, on a brand new database."""
    with db.session() as s:
        if s.get(SiteSetting, "seeded_v1") is not None:
            return
        if not s.scalar(select(func.count(Faq.id))):
            for position, (q, a) in enumerate(DEFAULT_FAQS, start=1):
                s.add(Faq(question=q, answer=a, position=position, published=True))
        if not s.scalar(select(func.count(Article.id))):
            for a in STARTER_ARTICLES:
                s.add(Article(slug=a["slug"], title=a["title"], description=a["description"], status="draft",
                              body=_starter_body(a["sections"])))
        s.add(SiteSetting(key="seeded_v1", value="1"))
        s.commit()


# ---------- editable content pages (services, case study, About) ----------
PAGE_KEYS = {path.strip("/").replace("/", "--"): path for path in CONTENT_PAGES}   # "services--hosting" -> "/services/hosting"


def has_placeholder(*texts: str) -> bool:
    """True while any "[Placeholder: ...]" note is still in the text. Such text must not go live."""
    return any("[placeholder" in (t or "").lower() for t in texts)


def faq_to_text(pairs) -> str:
    return "\n\n".join(f"Q: {q}\nA: {a}" for q, a in pairs)


def parse_faq(text: str):
    """Read "Q: question" / "A: answer" blocks. Returns (list of (question, answer), error or None)."""
    items, question, answer = [], None, []

    def close():
        if question is None:
            return None
        a = "\n".join(answer).strip()
        if not question.strip() or not a:
            return f'Every question needs an answer: "{question.strip()[:40]}"'
        items.append((question.strip(), a))
        return None

    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.startswith("Q:"):
            problem = close()
            if problem:
                return [], problem
            question, answer = line[2:].strip(), []
        elif line.startswith("A:"):
            if question is None:
                return [], "Start with a line beginning Q: before the first answer."
            answer.append(line[2:].strip())
        elif line:
            if question is None:
                return [], "Start with a line beginning Q: for the first question."
            if answer:
                answer.append(line)
            else:
                question += " " + line
        elif answer:
            answer.append("")
    problem = close()
    return (items, None) if problem is None else ([], problem)


def _page_defaults(path: str) -> dict:
    c = CONTENT_PAGES[path]
    return {"title": c["title"], "description": c["description"], "h1": c["h1"], "lead": c["lead"],
            "body": _starter_body(c["sections"]) if c.get("sections") else "",
            "faq": faq_to_text(c.get("faq", [])), "status": "draft" if c["draft"] else "published"}


def page_fields(path: str) -> dict:
    """The editable fields of a page: what is saved in the database, or the starter text."""
    data = _page_defaults(path)
    with db.session() as s:
        row = s.get(SitePage, path)
    if row is not None:
        data.update(title=row.title, description=row.description, h1=row.h1, lead=row.lead,
                    body=row.body, faq=row.faq, status=row.status)
    return data


def get_page(path: str) -> dict:
    """Everything a content page needs: the fixed layout plus the editable text, ready to show."""
    c, data = CONTENT_PAGES[path], page_fields(path)
    pairs, _ = parse_faq(data["faq"])
    return {"path": path, "label": c["label"], "crumbs": c["crumbs"], "cta": c.get("cta"), "cards": c.get("cards"),
            "title": data["title"], "description": data["description"], "h1": data["h1"], "lead": data["lead"],
            "status": data["status"], "draft": data["status"] != "published",
            "body": data["body"], "body_html": markup.render(data["body"]),
            "faq": [(q, markup.render(a)) for q, a in pairs]}

