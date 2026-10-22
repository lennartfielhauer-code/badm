"""Extracts a chatbot theme (colors, font, logo, name) from a website's HTML and CSS."""

from __future__ import annotations

import colorsys
import re
from collections import Counter
from urllib.parse import urljoin

import httpx
from bs4 import BeautifulSoup

from .crawler import USER_AGENT

HEX_RE = re.compile(r"#([0-9a-fA-F]{6}|[0-9a-fA-F]{3})\b")
RGB_RE = re.compile(r"rgba?\(\s*(\d+)[,\s]+(\d+)[,\s]+(\d+)")
RULE_RE = re.compile(r"([^{}]+)\{([^{}]*)\}")
FONT_RE = re.compile(r"font-family\s*:\s*([^;}]+)", re.I)
# Selectors that usually carry the brand color.
BRAND_SELECTOR_RE = re.compile(r"(btn|button|primary|cta|accent|brand|header|navbar|\ba\b|link)", re.I)
GENERIC_FONTS = {"inherit", "initial", "unset", "var"}

DEFAULT_THEME = {
    "primary": "#2563eb",
    "text_on_primary": "#ffffff",
    "font": "system-ui, -apple-system, Segoe UI, Roboto, sans-serif",
    "radius": "12px",
}


def _to_rgb(value: str) -> tuple[int, int, int] | None:
    if m := HEX_RE.fullmatch(value.strip()):
        h = m.group(1)
        if len(h) == 3:
            h = "".join(c * 2 for c in h)
        return tuple(int(h[i : i + 2], 16) for i in (0, 2, 4))
    if m := RGB_RE.match(value.strip()):
        return tuple(int(m.group(i)) for i in (1, 2, 3))
    return None


def _hex(rgb: tuple[int, int, int]) -> str:
    return "#{:02x}{:02x}{:02x}".format(*rgb)


def _is_brandish(rgb: tuple[int, int, int]) -> bool:
    """Filters out near-white, near-black and grey tones, which are rarely the brand color."""
    h, l, s = colorsys.rgb_to_hls(*(c / 255 for c in rgb))
    return s > 0.25 and 0.15 < l < 0.85


def _luminance(rgb: tuple[int, int, int]) -> float:
    def channel(c: float) -> float:
        c /= 255
        return c / 12.92 if c <= 0.03928 else ((c + 0.055) / 1.055) ** 2.4

    r, g, b = (channel(c) for c in rgb)
    return 0.2126 * r + 0.7152 * g + 0.0722 * b


def _colors_in(text: str) -> list[tuple[int, int, int]]:
    found = [m.group(0) for m in HEX_RE.finditer(text)] + [m.group(0) for m in RGB_RE.finditer(text)]
    return [rgb for v in found if (rgb := _to_rgb(v))]


def _collect_css(soup: BeautifulSoup, base_url: str, client: httpx.Client) -> str:
    css = [tag.get_text() for tag in soup.find_all("style")]
    css += [tag["style"] for tag in soup.find_all(style=True)]
    for link in soup.find_all("link", rel=lambda r: r and "stylesheet" in r)[:8]:
        if href := link.get("href"):
            try:
                resp = client.get(urljoin(base_url, href))
                if resp.status_code == 200:
                    css.append(resp.text)
            except httpx.HTTPError:
                continue
    return "\n".join(css)


def _pick_primary(soup: BeautifulSoup, css: str) -> str | None:
    meta = soup.find("meta", attrs={"name": "theme-color"})
    if meta and (rgb := _to_rgb(meta.get("content", ""))) and _is_brandish(rgb):
        return _hex(rgb)

    scores: Counter = Counter()
    # CSS custom properties like --primary / --brand-color are strong signals.
    for name, value in re.findall(r"--([\w-]*(?:primary|brand|accent|main)[\w-]*)\s*:\s*([^;}]+)", css, re.I):
        for rgb in _colors_in(value):
            if _is_brandish(rgb):
                scores[_hex(rgb)] += 10
    for selector, body in RULE_RE.findall(css):
        weight = 3 if BRAND_SELECTOR_RE.search(selector) else 1
        for rgb in _colors_in(body):
            if _is_brandish(rgb):
                scores[_hex(rgb)] += weight
    return scores.most_common(1)[0][0] if scores else None


def _resolve_vars(value: str, css_vars: dict[str, str], depth: int = 0) -> str:
    """Replaces var(--x, fallback) with the variable's value, recursively."""
    def repl(m: re.Match) -> str:
        name, fallback = m.group(1), (m.group(2) or "").strip()
        return css_vars.get(name, fallback)

    for _ in range(5):
        new = re.sub(r"var\(\s*(--[\w-]+)\s*(?:,\s*([^()]*))?\)", repl, value)
        if new == value:
            break
        value = new
    return value


def _pick_font(css: str) -> str | None:
    css_vars = dict(re.findall(r"(--[\w-]+)\s*:\s*([^;}]+)", css))
    body_fonts = []
    for selector, body in RULE_RE.findall(css):
        if re.search(r"(^|[\s,])(body|html|:root)\b", selector):
            body_fonts += FONT_RE.findall(body)
    candidates = body_fonts or FONT_RE.findall(css)
    for font in candidates:
        font = _resolve_vars(font.replace("!important", "").strip(), css_vars)
        if font and "monospace" not in font and font.split("(")[0].lower() not in GENERIC_FONTS:
            return font
    return None


def _pick_logo(soup: BeautifulSoup, base_url: str) -> str | None:
    for img in soup.find_all("img"):
        attrs = " ".join([img.get("src", ""), img.get("alt", ""), " ".join(img.get("class", [])), img.get("id", "")])
        if "logo" in attrs.lower() and img.get("src"):
            return urljoin(base_url, img["src"])
    for rel in ("apple-touch-icon", "icon", "shortcut icon"):
        link = soup.find("link", rel=lambda r, rel=rel: r and rel in " ".join(r).lower())
        if link and link.get("href"):
            return urljoin(base_url, link["href"])
    return urljoin(base_url, "/favicon.ico")


def _pick_name(soup: BeautifulSoup) -> str:
    og = soup.find("meta", property="og:site_name")
    if og and og.get("content"):
        return og["content"].strip()
    # The brand name usually sits as text inside the logo link, e.g. <a class="logo"><img><span>Name<small>…
    header = soup.find("header") or soup
    for el in header.find_all(class_=re.compile(r"logo|brand", re.I)):
        for text in el.find_all(string=True):
            # Skip <small> taglines and SVG <title>/<desc> accessibility text.
            if text.parent.name not in ("small", "script", "style", "title", "desc") and 2 < len(text.strip()) < 60:
                return text.strip()
    title = soup.title.string if soup.title and soup.title.string else ""
    # "Page title | Brand" -> "Brand"
    parts = re.split(r"\s[|\-–—·]\s", title)
    return parts[-1].strip() if parts and parts[-1].strip() else "Assistant"


def extract_theme(url: str) -> dict:
    with httpx.Client(headers={"User-Agent": USER_AGENT}, follow_redirects=True, timeout=15) as client:
        resp = client.get(url)
        base = str(resp.url)
        soup = BeautifulSoup(resp.text, "html.parser")
        css = _collect_css(soup, base, client)

    theme = dict(DEFAULT_THEME)
    if primary := _pick_primary(soup, css):
        theme["primary"] = primary
        # WCAG contrast: white wins against colors darker than relative luminance ~0.18.
        theme["text_on_primary"] = "#ffffff" if _luminance(_to_rgb(primary)) < 0.179 else "#111111"
    if font := _pick_font(css):
        theme["font"] = f"{font}, {DEFAULT_THEME['font']}"
    theme["logo"] = _pick_logo(soup, base)
    theme["name"] = _pick_name(soup)
    html_tag = soup.find("html")
    theme["lang"] = (html_tag.get("lang", "") if html_tag else "")[:2].lower() or "de"
    return theme
