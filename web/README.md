# Public site

Static pages for any web host: the landing page in eight languages, a demo with
invented accounts, and `/app/`, which opens a visitor's own Instagram export in
their browser. The local dashboard and scanner are not part of it.

```bash
cd web && npm ci && cd ..
python web/build.py --url https://example.com
```

Türkçe anlatım: [docs/YAYINLAMA.md](../docs/YAYINLAMA.md)

This writes `dist/` and the same files as `followlens-site.zip`. On shared hosting
(cPanel and similar):

1. Point the domain at the hosting account and turn on its SSL certificate.
2. Upload `followlens-site.zip` to the domain's document root (usually `public_html`) and extract it there.
3. Check that the hidden `.htaccess` file arrived. It handles HTTPS, caching and the 404 page on Apache and LiteSpeed.

The site must sit at the root of a domain or subdomain, not in a subfolder.
Build with the real `--url`; without it the pages ask search engines not to index them.

`npm test` covers the export reader, `tests/test_web.py` the pages.
