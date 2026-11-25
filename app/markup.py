"""A tiny, safe text format for articles, project pages and FAQ answers.

What you can write in the admin editor:
    ## Heading            (also ### for a smaller one; a single # becomes ## too)
    - bullet               1. numbered
    **bold**   *italic*   `code`   [link text](https://example.com)
    ```                    a block of code between two lines of three backticks
    code here
    ```
A blank line starts a new paragraph. Everything is escaped first, so nothing a writer
types can add scripts or raw HTML to the page. Only http, https, mailto and site-relative links work.
"""
import html
import re

_SAFE_URL = ("http://", "https://", "mailto:", "/", "#")


def _link(match: re.Match) -> str:
    text, url = match.group(1), match.group(2)
    plain = html.unescape(url)
    if not plain.startswith(_SAFE_URL) or plain.startswith("//"):
        return text                      # unsafe address: keep the words, drop the link
    external = plain.startswith(("http://", "https://"))
    extra = ' target="_blank" rel="noopener noreferrer"' if external else ""
    return f'<a href="{url}"{extra}>{text}</a>'


def inline(text: str) -> str:
    s = html.escape(text)
    s = re.sub(r"`([^`]+)`", r"<code>\1</code>", s)
    s = re.sub(r"\*\*([^*]+)\*\*", r"<strong>\1</strong>", s)
    s = re.sub(r"(?<!\*)\*([^*\s][^*]*)\*(?!\*)", r"<em>\1</em>", s)
    s = re.sub(r"\[([^\]]+)\]\(([^)\s]+)\)", _link, s)
    return s


def render(text: str) -> str:
    out, para, items, kind, code, in_code = [], [], [], None, [], False

    def flush_para():
        if para:
            out.append("<p>" + inline(" ".join(para)) + "</p>")
            para.clear()

    def flush_list():
        nonlocal kind
        if items:
            tag = "ol" if kind == "ol" else "ul"
            out.append(f"<{tag}>" + "".join(f"<li>{inline(i)}</li>" for i in items) + f"</{tag}>")
            items.clear()
        kind = None

    for raw in (text or "").replace("\r\n", "\n").split("\n"):
        line = raw.strip()
        if line.startswith("```"):
            if in_code:
                out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
                code.clear()
                in_code = False
            else:
                flush_para(); flush_list()
                in_code = True
            continue
        if in_code:
            code.append(raw.rstrip())
            continue
        if not line:
            flush_para(); flush_list()
            continue
        heading = re.match(r"(#{1,3})\s+(.+)", line)
        if heading:
            flush_para(); flush_list()
            level = max(2, len(heading.group(1)))       # the page title is the only h1
            out.append(f"<h{level}>{inline(heading.group(2))}</h{level}>")
            continue
        bullet = re.match(r"[-*]\s+(.+)", line)
        number = re.match(r"\d+\.\s+(.+)", line)
        if bullet or number:
            flush_para()
            wanted = "ul" if bullet else "ol"
            if kind not in (None, wanted):
                flush_list()
            kind = wanted
            items.append((bullet or number).group(1))
            continue
        flush_list()
        para.append(line)

    if in_code:
        out.append("<pre><code>" + html.escape("\n".join(code)) + "</code></pre>")
    flush_para(); flush_list()
    return "\n".join(out)
