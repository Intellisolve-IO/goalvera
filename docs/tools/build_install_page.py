#!/usr/bin/env python3
"""Build site/install.html from docs/DEPLOY-SCHOOLS.md (the single source of truth).

    pip install markdown
    python3 docs/tools/build_install_page.py          # rewrite site/install.html
    python3 docs/tools/build_install_page.py --check  # exit 1 if site/install.html is out of date

Fenced blocks tagged ```prompt become copy-able "Prompt for Claude" cards; other code blocks get a Copy button.
"""
from __future__ import annotations

import html
import re
import sys
from pathlib import Path

import markdown

ROOT = Path(__file__).resolve().parents[2]
SRC = ROOT / "docs" / "DEPLOY-SCHOOLS.md"
OUT = ROOT / "site" / "install.html"
GH = "https://github.com/Intellisolve-IO/goalvera/blob/main/"

HEAD = """<!DOCTYPE html>
<html lang="en">
<head>
<meta charset="utf-8">
<meta name="viewport" content="width=device-width, initial-scale=1">
<title>Deploy Goalvera in your school's Google Cloud · Goalvera</title>
<meta name="description" content="A step-by-step guide for school IT managers to deploy the open-source Goalvera classroom recorder backend into their own Google Cloud project, with ready-to-paste prompts for Claude or any AI assistant.">
<link rel="icon" href="/favicon.svg" type="image/svg+xml">
<link rel="icon" href="/favicon-32.png" sizes="32x32" type="image/png">
<link rel="preconnect" href="https://fonts.googleapis.com">
<link rel="preconnect" href="https://fonts.gstatic.com" crossorigin>
<link href="https://fonts.googleapis.com/css2?family=Inter:wght@400;500;600;700&family=JetBrains+Mono:wght@400;500&family=Lexend:wght@500;600;700&display=swap" rel="stylesheet">
<link rel="stylesheet" href="/install.css">
</head>
<body>
<a class="skip" href="#main">Skip to the guide</a>
<header class="top">
  <div class="bar">
    <a href="/" class="logo"><img src="/img/goalvera-B2-large-oneword-light.svg" alt="Goalvera home" width="200" height="50"></a>
    <nav aria-label="Main">
      <a href="/">Home</a>
      <a href="/install" aria-current="page">School install guide</a>
      <a class="gh" href="https://github.com/Intellisolve-IO/goalvera" target="_blank" rel="noopener noreferrer">GitHub</a>
    </nav>
  </div>
</header>
<section class="hero">
  <div class="inner">
    <p class="eyebrow">For school IT managers</p>
    <h1>Deploy Goalvera in your school's Google Cloud</h1>
    <p class="lead">A plain-language, step-by-step guide for people who run school technology but don't deploy software for a living. Every phase has a prompt you can paste into Claude or any AI assistant.</p>
    <p class="meta"><a class="btn" href="#known-gaps-read-this-first">Start with the known gaps</a> <a class="btn alt" href="https://github.com/Intellisolve-IO/goalvera/blob/main/docs/DEPLOY-SCHOOLS.md" target="_blank" rel="noopener noreferrer">Read it on GitHub</a></p>
  </div>
</section>
<main id="main" class="inner doc">
"""

FOOT = """</main>
<footer>
  <div class="bar">
    <div class="fl"><img src="/img/goalvera-B2-large-oneword-dark.svg" alt="Goalvera" width="128" height="32"><span>An Intellisolve project &bull; Apache 2.0 Open Source</span></div>
    <div class="fr">
      <a href="/">Home</a>
      <a href="/install">School install guide</a>
      <a href="mailto:sales@intellisolve.io">Email sales@intellisolve.io</a>
      <a href="https://github.com/Intellisolve-IO/goalvera" target="_blank" rel="noopener noreferrer">GitHub Repository</a>
    </div>
  </div>
</footer>
<script src="/install.js" defer></script>
</body>
</html>
"""


def slugify(value: str, sep: str) -> str:
    value = re.sub(r"[^\w\s-]", "", value.lower())
    return re.sub(r"[\s_-]+", sep, value).strip(sep)


def render() -> str:
    text = SRC.read_text()
    # drop the H1 (the page hero carries the title) and the intro's own Contents block stays as "On this page"
    text = re.sub(r"\A# .*\n", "", text, count=1)
    # relative repo links -> GitHub
    text = re.sub(r"\]\(\.\./([A-Za-z0-9_./-]+)\)", lambda m: f"]({GH}{m.group(1)})", text)
    md = markdown.Markdown(extensions=["fenced_code", "tables", "toc", "sane_lists"],
                           extension_configs={"toc": {"slugify": slugify}})
    body = md.convert(text)

    def code(m: re.Match) -> str:
        lang, inner = m.group(1), m.group(2)
        if lang == "prompt":
            return ('<div class="prompt"><div class="prompt-head"><span>Prompt for Claude or any AI assistant</span>'
                    '<button type="button" class="copy" data-copy>Copy prompt</button></div>'
                    f'<pre><code>{inner}</code></pre></div>')
        return (f'<div class="code"><button type="button" class="copy" data-copy>Copy</button>'
                f'<pre><code>{inner}</code></pre></div>')

    # the card header already says "Prompt for Claude"; drop the Markdown label above each card
    body = re.sub(r'<p><strong>Prompt for Claude[^<]*</strong></p>\s*(?=<pre><code class="language-prompt">)', '', body)
    body = re.sub(r'<pre><code(?: class="language-([a-z]+)")?>(.*?)</code></pre>', code, body, flags=re.S)
    # external links open in a new tab
    body = re.sub(r'<a href="(https?://[^"]+)"', r'<a href="\1" target="_blank" rel="noopener noreferrer"', body)
    # wrap tables so they scroll on phones
    body = body.replace("<table>", '<div class="tablewrap"><table>').replace("</table>", "</table></div>")
    # first top-level list is the table of contents
    body = body.replace("<ol>", '<nav class="toc" aria-label="On this page"><p>On this page</p><ol>', 1)
    body = body.replace("</ol>", "</ol></nav>", 1)
    # the Ops placeholder gets a visible frame
    body = re.sub(r'(<h2 id="before-you-go-live">.*?</h2>)(.*?)(?=<hr />|<h2)',
                  r'<div class="ops-slot">\1\2</div>', body, count=1, flags=re.S)
    return HEAD + body + FOOT


def main() -> int:
    out = render()
    if "--check" in sys.argv:
        if not OUT.exists() or OUT.read_text() != out:
            print("site/install.html is out of date: run python3 docs/tools/build_install_page.py", file=sys.stderr)
            return 1
        return 0
    OUT.write_text(out)
    print(f"wrote {OUT.relative_to(ROOT)} ({len(out)} bytes)")
    return 0


if __name__ == "__main__":
    sys.exit(main())
