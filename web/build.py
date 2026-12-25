"""Builds the public site into dist/ as plain files any web host can serve.

    cd web && npm ci
    python web/build.py --url https://example.com

Never reads config.json or data/: the demo is invented here, and the visitor's
own export is only ever opened in their browser. Without --url the pages are
marked noindex, so a test upload cannot end up in a search engine.
"""
from __future__ import annotations

import argparse
import hashlib
import json
import re
import shutil
import subprocess
import sys
from html import escape
from pathlib import Path

WEB = Path(__file__).resolve().parent
ROOT = WEB.parent
DIST = ROOT / "dist"
sys.path[:0] = [str(ROOT / "backend"), str(WEB)]

import i18n  # noqa: E402
import report_html  # noqa: E402
from strings import GUIDE, PRIVACY, SITE  # noqa: E402

CODES = [code for code, _ in i18n.LANGS]
ICON = re.search(r'<link rel="icon"[^>]+>', report_html.TPL).group()
MARK = ('<span class="grid h-8 w-8 place-items-center rounded-[10px] bg-brand"><svg viewBox="0 0 32 32" class="h-5 w-5">'
        '<path fill-rule="evenodd" fill="#fff" d="M16 8.4c5.3 0 9.6 3.3 11.6 7.6-2 4.3-6.3 7.6-11.6 7.6S6.4 20.3 4.4 16'
        'C6.4 11.7 10.7 8.4 16 8.4Zm0 4.3a3.3 3.3 0 1 0 0 6.6 3.3 3.3 0 0 0 0-6.6Z"/></svg></span>')
# connect-src 'none' is the promise on the front page: a page holding someone's
# lists has no way to send them.
CSP = ("default-src 'none'; script-src 'self' 'unsafe-inline'; style-src 'self' 'unsafe-inline'; "
       "img-src 'self' data:; font-src 'self'; connect-src 'none'; form-action 'none'; base-uri 'none'")
APP_CSS = """
 .demo-bar{@apply mt-5 flex flex-wrap items-center justify-between gap-3 rounded-lg border border-line bg-surface px-4 py-2.5 text-[13px] text-muted;}
 .demo-bar a{@apply font-bold text-accent underline underline-offset-4;}
 body[data-mode] .live{display:none;} body[data-mode] #sk{display:none;} body[data-mode=demo] :is(.tact,#rf){display:none;}
 body.blank :is(.gsearch,.accts){display:none;} body.blank .right{@apply ml-auto;}
 .drop{@apply mt-8 flex w-full cursor-pointer flex-col items-center gap-1.5 rounded-2xl border-2 border-dashed border-line2 bg-surface px-6 py-14 text-center font-mono text-body transition;}
 .drop b{@apply text-lg;} .drop span{@apply text-muted;} .drop:hover,.over .drop{@apply border-accent;background:var(--hover);}
 .safe{@apply my-5 max-w-3xl font-sans text-[14px] text-muted;} .safe b{@apply text-body;} .safe a{@apply font-bold text-accent underline underline-offset-4;}
 .pick{@apply flex cursor-pointer items-center gap-2.5;} .pick input{@apply h-4 w-4 flex-none;accent-color:var(--accent);}
 .steps{@apply mt-8 list-decimal space-y-5 pl-6 font-sans text-[14.5px];} .steps span{@apply mt-1 block max-w-3xl text-muted;}
"""


def strings(lang: str) -> dict:
    return {**i18n.landing_table()[lang], **SITE[lang]}


def fill(template: str, values: dict) -> str:
    return re.sub(r"\{\{(\w+)\}\}", lambda m: values[m.group(1)], template)


def home(lang: str) -> str:
    return "/" if lang == "en" else f"/{lang}/"


def privacy_url(lang: str) -> str:
    return "/tr/privacy/" if lang == "tr" else "/privacy/"


def guide_url(lang: str) -> str:
    return "/tr/guide/" if lang == "tr" else "/guide/"


def head(title: str, desc: str, path: str, url: str, css: str, langs=(), index=True) -> str:
    out = ['<meta charset="utf-8">', '<meta name="viewport" content="width=device-width, initial-scale=1">',
           f'<meta http-equiv="Content-Security-Policy" content="{CSP}">',
           f"<title>{escape(title)}</title>", f'<meta name="description" content="{escape(desc)}">',
           '<meta name="theme-color" content="#08080c">', ICON, f'<link rel="stylesheet" href="{css}">',
           '<meta property="og:type" content="website">', '<meta property="og:site_name" content="FollowLens">',
           f'<meta property="og:title" content="{escape(title)}">', f'<meta property="og:description" content="{escape(desc)}">',
           '<meta name="twitter:card" content="summary_large_image">']
    if url:
        out += [f'<link rel="canonical" href="{url}{path}">', f'<meta property="og:url" content="{url}{path}">',
                f'<meta property="og:image" content="{url}/assets/og.png">',
                '<meta property="og:image:width" content="1200">', '<meta property="og:image:height" content="630">']
        out += [f'<link rel="alternate" hreflang="{code}" href="{url}{to}">' for code, to in langs]
    if not url or not index:
        out.append('<meta name="robots" content="noindex">')
    return "\n".join(out)


def footer(lang: str) -> str:
    t = strings(lang)
    link = '<a class="hover:text-white" href="{}">{}</a>'.format
    return ('<footer class="border-t border-white/10"><div class="mx-auto flex max-w-shell flex-wrap justify-between gap-x-8 gap-y-3 '
            f'px-5 py-8 text-[13px] text-white/50"><p>{escape(t["legal"])}</p><p class="flex flex-wrap gap-x-5 gap-y-2">'
            + link(guide_url(lang), escape(t["guide"])) + link(privacy_url(lang), escape(t["privacy"])) + link("https://github.com/noutrexx/follow-lens", "GitHub")
            + "</p></div></footer>")


def landing(lang: str, url: str, css: str) -> str:
    t = {k: escape(v) for k, v in strings(lang).items()}
    faq = "".join(
        f'<details class="group py-4"{" open" if i == 1 else ""}><summary class="flex cursor-pointer list-none items-center gap-4 font-bold">'
        f'{t[f"q{i}"]}<span class="ml-auto text-xl font-normal leading-none text-white/40 transition-transform group-open:rotate-45">+</span></summary>'
        f'<p class="mt-2.5 max-w-2xl text-[15px] leading-relaxed text-white/60">{t[f"a{i}"]}</p></details>' for i in range(1, 6))
    options = "".join(f'<option value="{c}"{" selected" if c == lang else ""}>{n}</option>' for c, n in i18n.LANGS)
    raw = strings(lang)
    langs = [(c, home(c)) for c in CODES] + [("x-default", "/")]
    return fill((WEB / "index.html").read_text(encoding="utf-8"), {
        **t, "lang": lang, "codes": " ".join(CODES), "base": home(lang), "mark": MARK, "options": options, "faq": faq,
        "privacy_url": privacy_url(lang), "guide_url": guide_url(lang), "footer": footer(lang),
        "head": head(f"{raw['meta_t']} · FollowLens", raw["meta_d"], home(lang), url, css, langs)})


def text_page(lang: str, title: str, body: str, path: str, url: str, css: str, langs=(), index=True, desc="") -> str:
    return (f'<!DOCTYPE html>\n<html lang="{lang}">\n<head>\n{head(title + " · FollowLens", desc or SITE[lang]["meta_d"], path, url, css, langs, index)}\n'
            '</head>\n<body class="flex min-h-screen flex-col bg-ink-950 font-sans text-white/90 antialiased">'
            f'<header class="border-b border-white/10"><div class="mx-auto flex h-14 max-w-shell items-center px-5"><a href="{home(lang)}" '
            f'class="flex items-center gap-2.5 font-black tracking-tight">{MARK}FollowLens</a></div></header>'
            f'<main class="mx-auto w-full max-w-shell flex-1 px-5 py-14"><h1 class="text-4xl font-black tracking-tight">{escape(title)}</h1>{body}</main>'
            f"{footer(lang)}</body>\n</html>\n")


def privacy(lang: str, url: str, css: str) -> str:
    title, parts = PRIVACY[lang]
    body = "".join(f'<h2 class="mt-9 text-lg font-bold">{escape(h)}</h2><p class="mt-2 max-w-2xl leading-relaxed text-white/65">{escape(p)}</p>'
                   for h, p in parts)
    return text_page(lang, title, body, privacy_url(lang), url, css, [(c, privacy_url(c)) for c in PRIVACY])


def guide(lang: str, url: str, css: str) -> str:
    title, intro, parts, (read_h, read), (help_h, trouble), alt = GUIDE[lang]
    h2 = '<h2 class="mt-12 text-xl font-bold">{}</h2>'.format

    def rich(text: str) -> str:
        text = re.sub(r"\*\*(.+?)\*\*", r'<b class="font-semibold text-white">\1</b>', escape(text, quote=False))
        return text.replace("accountscenter.instagram.com", '<a class="underline underline-offset-4" rel="noopener" '
                            'href="https://accountscenter.instagram.com/">accountscenter.instagram.com</a>')

    def pairs(rows) -> str:
        return ('<dl class="mt-4 max-w-2xl divide-y divide-white/10 border-y border-white/10">' + "".join(
            f'<div class="gap-6 py-3.5 sm:flex"><dt class="shrink-0 font-semibold sm:w-56">{rich(a)}</dt><dd class="text-white/65">{rich(b)}</dd></div>'
            for a, b in rows) + "</dl>")

    body = f'<p class="mt-5 max-w-2xl text-[17px] leading-relaxed text-white/65">{rich(intro)}</p>'
    for i, (heading, steps) in enumerate(parts):
        body += h2(rich(heading)) + '<ol class="mt-4 max-w-2xl list-disc space-y-3 pl-5 leading-relaxed text-white/65">' + "".join(
            f"<li>{rich(s)}</li>" for s in steps) + "</ol>"
        if i == 2:
            body += (f'<a href="/app/" class="mt-6 inline-block rounded-xl bg-brand px-5 py-3 text-sm font-bold text-white transition '
                     f'hover:brightness-110">{escape(SITE[lang]["cta_try"])}</a>')
    body += (h2(read_h) + f'<img src="/assets/guide-{lang}.png" alt="{escape(alt)}" width="1000" height="560" loading="lazy" '
             'class="mt-4 w-full rounded-xl border border-white/10">' + pairs(read) + h2(help_h) + pairs(trouble))
    return text_page(lang, title, body, guide_url(lang), url, css, [(c, guide_url(c)) for c in GUIDE], desc=intro.split(". ")[0] + ".")


def not_found(url: str, css: str) -> str:
    # one file serves every address, so it speaks the site's two main languages
    body = "".join(f'<p class="mt-5 text-white/65">{escape(SITE[c]["nf"])} <a class="font-bold text-brand-light underline underline-offset-4" '
                   f'href="{home(c)}">{escape(SITE[c]["home"])}</a></p>' for c in ("en", "tr"))
    return text_page("en", "404", body, "/404.html", url, css, index=False)


def demo_data() -> dict:
    """Two invented accounts with six scans each."""
    first = ["paper", "slow", "north", "amber", "quiet", "velvet", "copper", "lunar", "cedar", "mosaic", "willow", "ember"]
    second = ["finch", "harbor", "atlas", "kiln", "orbit", "thread", "meadow", "signal"]
    pool = [f"{a}.{b}.demo" for b in second for a in first]
    snaps = {}
    for n, account in enumerate(("sample.account", "second.sample")):
        own = pool[n * 14:] + pool[:n * 14]
        entry = {}
        for kind, base, step in (("following", own[:46], own[60:66]), ("followers", own[18:70], own[70:76])):
            users, rows = list(base), []
            for i, day in enumerate(("06-05", "06-12", "06-19", "06-26", "07-03", "07-10")):
                if i:
                    users = [step[i], *[u for u in users if u != base[i * 5 + n]]]
                    if i == 4:
                        users.insert(0, base[10 + n])       # someone who left earlier comes back
                rows.append({"captured_at": f"2026-{day}T09:41:00", "count": len(users), "users": {u: u for u in users}})
            entry[kind] = report_html._build_kind(rows)
        fwg, flw = (entry[k]["current"]["usernames"] for k in ("following", "followers"))
        entry["compare"] = {"not_following_back": sorted(set(fwg) - set(flw)), "not_followed_back": sorted(set(flw) - set(fwg))}
        entry["stats"] = {"following": len(fwg), "followers": len(flw), "mutual": len(set(fwg) & set(flw))}
        snaps[account] = {**entry, "display": account, "tracked": True}
    return {"generated_at": "10.07.2026 09:41", "targets": snaps}


def split_dashboard() -> tuple[str, str, str]:
    """The template's head sets Tailwind up in the browser; return
    its theme script, its config and its CSS."""
    tpl = report_html.TPL
    config = re.search(r"<script>\s*(tailwind\.config = .*?;)\s*</script>", tpl, re.S).group(1)
    css = re.search(r'<style type="text/tailwindcss">(.*?)</style>', tpl, re.S).group(1)
    theme = re.search(r"<script>/\* Apply the saved theme.*?</script>", tpl, re.S).group()
    return theme, config, css


def dashboard(mode: str, url: str, css: str, js: list[str]) -> str:
    data = demo_data() if mode == "demo" else {"generated_at": "", "targets": {}}
    page = report_html.render(data)
    page = split_dashboard()[0] + page[page.index("</head>"):]
    t = SITE["en"]
    boot = f"<script>const MODE={json.dumps(mode)},SITE={report_html._embed({c: strings(c) for c in CODES})};</script>"
    page = page.replace("</body>", boot + "".join(f'<script src="{src}"></script>' for src in js) + "</body>")
    page = page.replace('<div class="brand">', '<a href="/" class="brand" style="cursor:pointer">', 1)
    page = page.replace("~/dashboard</span></div></div>", f"~/{mode}</span></div></a>", 1)
    title = "Demo · FollowLens" if mode == "demo" else f"{t['cta_try']} · FollowLens"
    return ('<!DOCTYPE html>\n<html lang="en"><head>\n'
            + head(title, t["meta_d"], f"/{mode}/", url, css, index=mode == "app") + "\n" + page)


HTACCESS = f"""# Apache settings for shared hosting. The HTTPS redirect needs an active SSL certificate.
Options -Indexes
ErrorDocument 404 /404.html
<IfModule mod_rewrite.c>
RewriteEngine On
RewriteCond %{{HTTPS}} !=on
RewriteCond %{{HTTP:X-Forwarded-Proto}} !=https
RewriteCond %{{REQUEST_URI}} !^/\\.well-known/
RewriteRule ^ https://%{{HTTP_HOST}}%{{REQUEST_URI}} [R=301,L]
</IfModule>
<IfModule mod_headers.c>
Header always set Content-Security-Policy "{CSP}; frame-ancestors 'none'"
Header always set Strict-Transport-Security "max-age=2592000"
Header always set Cross-Origin-Opener-Policy "same-origin"
Header always set X-Content-Type-Options "nosniff"
Header always set X-Frame-Options "DENY"
Header always set Referrer-Policy "strict-origin-when-cross-origin"
Header always set Permissions-Policy "camera=(), microphone=(), geolocation=()"
<FilesMatch "\\.(css|js|woff2)$">
Header set Cache-Control "public, max-age=31536000, immutable"
</FilesMatch>
<FilesMatch "\\.html$">
Header set Cache-Control "no-cache"
</FilesMatch>
</IfModule>
<IfModule mod_deflate.c>
AddOutputFilterByType DEFLATE text/html text/css application/javascript text/javascript
</IfModule>
AddType font/woff2 .woff2
"""


def fonts() -> str:
    """Self-hosted fonts: no request to Google, and only the scripts the site is written in."""
    out = []
    (DIST / "assets" / "fonts").mkdir()
    for pkg, family in (("inter", "Inter"), ("jetbrains-mono", "JetBrains Mono")):
        src = WEB / "node_modules" / "@fontsource-variable" / pkg
        for face in re.findall(r"@font-face \{.*?\}", (src / "index.css").read_text(encoding="utf-8"), re.S):
            name = re.search(r"files/([\w-]+\.woff2)", face).group(1)
            if re.search(r"-(latin|latin-ext|cyrillic)-wght", name):
                shutil.copy(src / "files" / name, DIST / "assets" / "fonts" / name)
                face = re.sub(r"font-family: '[^']+'", f"font-family: '{family}'", face)
                out.append(face.replace("./files/", "/assets/fonts/"))
    return "\n".join(out)


def tailwind(name: str, config: str, css: str, content: list[str]) -> None:
    work = DIST / ".work"
    work.mkdir(exist_ok=True)
    files = json.dumps([p.as_posix() for c in content for p in DIST.glob(c)])
    (work / f"{name}.config.js").write_text(
        f"const tailwind = {{}};\n{config}\nmodule.exports = {{ ...tailwind.config, content: {files} }};\n", encoding="utf-8")
    (work / f"{name}.css").write_text(f"@tailwind base;@tailwind components;@tailwind utilities;\n{css}", encoding="utf-8")
    subprocess.run(["node", str(WEB / "node_modules" / "tailwindcss" / "lib" / "cli.js"), "-c", str(work / f"{name}.config.js"),
                    "-i", str(work / f"{name}.css"), "-o", str(DIST / "assets" / f"{name}.css"), "--minify"],
                   check=True, cwd=WEB, stderr=subprocess.DEVNULL)


SITE_CONFIG = """tailwind.config = { theme: { extend: {
  fontFamily: { sans: ['Inter', 'ui-sans-serif', 'system-ui', 'sans-serif'], mono: ['JetBrains Mono', 'ui-monospace', 'monospace'] },
  colors: { ink: { 950: '#08080c', 900: '#0d0d13' }, brand: { light: '#e0578d', DEFAULT: '#d6376f' }, add: '#28d17e', del: '#ff4d6d' },
  maxWidth: { shell: '58rem' } } } };"""
SITE_CSS = """ :focus-visible{outline:2px solid #e0578d;outline-offset:3px;border-radius:4px;}
 summary::-webkit-details-marker{display:none;}
 html:lang(zh) [class*="tracking-"],html:lang(ja) [class*="tracking-"]{letter-spacing:normal;}
 @media(prefers-reduced-motion:reduce){*{scroll-behavior:auto!important;transition:none!important;}}"""


def build(url: str = "") -> Path:
    url = url.rstrip("/")
    shutil.rmtree(DIST, ignore_errors=True)
    (DIST / "assets").mkdir(parents=True)

    def write(path: str, text: str) -> None:
        out = DIST / path
        out.parent.mkdir(parents=True, exist_ok=True)
        out.write_text(text, encoding="utf-8", newline="\n")

    def pages(ver: dict) -> None:
        site, app = f"/assets/site.css?v={ver['site.css']}", f"/assets/app.css?v={ver['app.css']}"
        js = [f"/assets/{n}?v={ver[n]}" for n in ("lists.js", "app.js")]
        for lang in CODES:
            write(home(lang)[1:] + "index.html", landing(lang, url, site))
        for lang in PRIVACY:
            write(privacy_url(lang)[1:] + "index.html", privacy(lang, url, site))
        for lang in GUIDE:
            write(guide_url(lang)[1:] + "index.html", guide(lang, url, site))
        write("404.html", not_found(url, site))
        for mode in ("app", "demo"):
            write(f"{mode}/index.html", dashboard(mode, url, app, js))

    names = ("site.css", "app.css", "lists.js", "app.js")
    for n in ("lists.js", "app.js"):
        shutil.copy(WEB / n, DIST / "assets" / n)
    for image in WEB.glob("*.png"):
        shutil.copy(image, DIST / "assets")
    pages(dict.fromkeys(names, "0"))             # Tailwind scans the pages, so they come first
    faces = fonts()
    _, config, css = split_dashboard()
    tailwind("site", SITE_CONFIG, faces + SITE_CSS, ["**/index.html", "404.html"])
    tailwind("app", config, faces + css + APP_CSS, ["app/index.html", "demo/index.html", "assets/app.js"])
    shutil.rmtree(DIST / ".work")
    # then again with content hashes, so a new release is never served from an old cache
    pages({n: hashlib.sha256((DIST / "assets" / n).read_bytes()).hexdigest()[:10] for n in names})

    write(".htaccess", HTACCESS)
    if url:
        urls = [*map(home, CODES), *map(guide_url, GUIDE), *map(privacy_url, PRIVACY), "/app/"]
        write("sitemap.xml", '<?xml version="1.0" encoding="UTF-8"?>\n<urlset xmlns="http://www.sitemaps.org/schemas/sitemap/0.9">'
              + "".join(f"<url><loc>{url}{u}</loc></url>" for u in urls) + "</urlset>\n")
        write("robots.txt", f"User-agent: *\nAllow: /\nSitemap: {url}/sitemap.xml\n")
    shutil.make_archive(str(ROOT / "followlens-site"), "zip", DIST)
    return DIST


if __name__ == "__main__":
    ap = argparse.ArgumentParser(description=__doc__, formatter_class=argparse.RawDescriptionHelpFormatter)
    ap.add_argument("--url", default="", help="public address, e.g. https://example.com")
    print(build(ap.parse_args().url))
