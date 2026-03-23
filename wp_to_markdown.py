#!/usr/bin/env python3
"""WordPress WXR export to Hugo/Obsidian Markdown converter."""

import os
import re
import logging
from dataclasses import dataclass, field
from pathlib import Path
from typing import Dict, List, Tuple
from urllib.parse import urlparse, unquote

import click
import requests
import yaml
from lxml import etree
from markdownify import MarkdownConverter

logging.basicConfig(level=logging.INFO, format="%(levelname)s: %(message)s")
log = logging.getLogger(__name__)


# ---------------------------------------------------------------------------
# WXR Parsing
# ---------------------------------------------------------------------------

def detect_namespaces(root):
    """Detect WXR namespaces from the root element."""
    nsmap = dict(root.nsmap)
    # Provide defaults in case some are missing
    defaults = {
        "wp": "http://wordpress.org/export/1.2/",
        "content": "http://purl.org/rss/1.0/modules/content/",
        "dc": "http://purl.org/dc/elements/1.1/",
        "excerpt": "http://wordpress.org/export/1.2/excerpt/",
    }
    # Try to match by prefix first, then fall back to searching values
    ns = {}
    for prefix, default_uri in defaults.items():
        if prefix in nsmap:
            ns[prefix] = nsmap[prefix]
        else:
            # Search for a URI that contains the key pattern
            pattern = {"wp": "wordpress.org/export", "content": "purl.org/rss",
                       "dc": "purl.org/dc", "excerpt": "wordpress.org/export"}
            matched = False
            for uri in nsmap.values():
                if uri and pattern.get(prefix, "") in uri:
                    ns[prefix] = uri
                    matched = True
                    break
            if not matched:
                ns[prefix] = default_uri
    return ns


@dataclass
class WPPost:
    title: str = ""
    date: str = ""
    slug: str = ""
    post_id: str = ""
    status: str = "publish"
    post_type: str = "post"
    content_html: str = ""
    author: str = ""
    categories: list = field(default_factory=list)
    tags: list = field(default_factory=list)


def _strip_invalid_xml_chars(raw: bytes) -> bytes:
    """Remove characters that are illegal in XML 1.0."""
    return re.sub(
        rb'[\x00-\x08\x0b\x0c\x0e-\x1f]',
        b'',
        raw,
    )


def parse_wxr(filepath: str, post_types: List[str]):
    """Parse WXR XML and return (posts, attachment_map)."""
    raw = Path(filepath).read_bytes()
    raw = _strip_invalid_xml_chars(raw)
    parser = etree.XMLParser(resolve_entities=False, no_network=True, dtd_validation=False)
    root = etree.fromstring(raw, parser)
    ns = detect_namespaces(root)

    # Build attachment map: post_id -> URL
    attachment_map = {}
    for item in root.iter("item"):
        ptype = _text(item, f"./{{{ns['wp']}}}post_type")
        if ptype == "attachment":
            pid = _text(item, f"./{{{ns['wp']}}}post_id")
            url = _text(item, f"./{{{ns['wp']}}}attachment_url")
            if pid and url:
                attachment_map[pid] = url

    posts = []
    for item in root.iter("item"):
        ptype = _text(item, f"./{{{ns['wp']}}}post_type")
        if ptype not in post_types:
            continue
        status = _text(item, f"./{{{ns['wp']}}}status")
        if status == "trash":
            continue

        post = WPPost(
            title=_text(item, "title"),
            date=_text(item, f"./{{{ns['wp']}}}post_date"),
            slug=_text(item, f"./{{{ns['wp']}}}post_name"),
            post_id=_text(item, f"./{{{ns['wp']}}}post_id"),
            status=status,
            post_type=ptype,
            content_html=_text(item, f"./{{{ns['content']}}}encoded"),
            author=_text(item, f"./{{{ns['dc']}}}creator"),
        )

        for cat_el in item.findall("category"):
            domain = cat_el.get("domain", "")
            name = cat_el.text or cat_el.get("nicename", "")
            if not name:
                continue
            if domain == "category":
                post.categories.append(name)
            elif domain == "post_tag":
                post.tags.append(name)

        # Generate slug from title if missing
        if not post.slug:
            post.slug = re.sub(r"[^a-z0-9]+", "-", post.title.lower()).strip("-") or f"post-{post.post_id}"

        # Sanitize slug to prevent path traversal
        post.slug = re.sub(r"[./\\]", "-", post.slug).strip("-") or f"post-{post.post_id}"

        posts.append(post)

    return posts, attachment_map


def _text(el, path):
    child = el.find(path)
    return (child.text or "").strip() if child is not None else ""


# ---------------------------------------------------------------------------
# Shortcode Pre-processing
# ---------------------------------------------------------------------------

def preprocess_shortcodes(html: str, attachment_map: dict) -> str:
    """Convert WordPress shortcodes to plain HTML before Markdown conversion."""

    # [caption]...[/caption]
    def replace_caption(m):
        inner = m.group(1)
        # Extract img tag
        img_match = re.search(r"<img[^>]+>", inner, re.IGNORECASE)
        img_tag = img_match.group(0) if img_match else ""
        # Caption text is everything after the img tag
        caption = re.sub(r"<img[^>]+>", "", inner, flags=re.IGNORECASE).strip()
        caption = re.sub(r"</?a[^>]*>", "", caption).strip()
        if caption:
            return f"{img_tag}\n<p><em>{caption}</em></p>"
        return img_tag

    html = re.sub(r"\[caption[^\]]*\](.*?)\[/caption\]", replace_caption, html, flags=re.DOTALL | re.IGNORECASE)

    # [gallery ids="1,2,3"]
    def replace_gallery(m):
        ids_str = m.group(1)
        ids = [i.strip() for i in ids_str.split(",") if i.strip()]
        imgs = []
        for aid in ids:
            url = attachment_map.get(aid, "")
            if url:
                imgs.append(f'<img src="{url}" />')
        return "\n".join(imgs)

    html = re.sub(r'\[gallery[^\]]*ids="([^"]+)"[^\]]*\]', replace_gallery, html, flags=re.IGNORECASE)

    # [embed]url[/embed] -> just the URL
    html = re.sub(r"\[embed\](.*?)\[/embed\]", r"\1", html, flags=re.DOTALL | re.IGNORECASE)

    # Strip any remaining shortcodes but keep inner content
    html = re.sub(r"\[/?[a-zA-Z_][^\]]*\]", "", html)

    return html


# ---------------------------------------------------------------------------
# HTML to Markdown with image collection
# ---------------------------------------------------------------------------

class WPMarkdownConverter(MarkdownConverter):
    """Custom converter that collects image URLs."""

    def __init__(self, collected_images: list, **kwargs):
        super().__init__(**kwargs)
        self.collected_images = collected_images

    def convert_img(self, el, text, **kwargs):
        src = el.get("src", "")
        alt = el.get("alt", "")
        if src:
            self.collected_images.append(src)
        return f"![{alt}]({src})"


def html_to_markdown(html: str, attachment_map: dict) -> Tuple[str, List[str]]:
    """Convert HTML to Markdown, return (markdown, image_urls)."""
    html = preprocess_shortcodes(html, attachment_map)

    collected_images = []
    converter = WPMarkdownConverter(
        collected_images=collected_images,
        heading_style="atx",
        bullets="-",
        strip=["script", "style"],
    )
    md = converter.convert(html)

    # Clean up excessive blank lines
    md = re.sub(r"\n{3,}", "\n\n", md)
    md = md.strip()

    return md, collected_images


# ---------------------------------------------------------------------------
# Image Downloading
# ---------------------------------------------------------------------------

def download_images(image_urls: List[str], dest_dir: Path, session: requests.Session) -> Dict[str, str]:
    """Download images and return {original_url: local_filename} map."""
    url_to_local = {}
    seen_filenames = set()

    for url in image_urls:
        if url in url_to_local:
            continue
        if not url.startswith("http://") and not url.startswith("https://"):
            continue

        # Derive filename
        parsed = urlparse(url)
        filename = unquote(Path(parsed.path).name)
        if not filename or filename == "/":
            filename = f"image-{len(seen_filenames)}.jpg"

        # Strip query params from filename
        filename = re.sub(r"\?.*$", "", filename)

        # Ensure filename has an image extension
        base, ext = os.path.splitext(filename)
        if not ext or ext.lower() not in (".jpg", ".jpeg", ".png", ".gif", ".webp", ".svg", ".bmp", ".ico"):
            filename = f"{base or 'image'}.jpg"
            base, ext = os.path.splitext(filename)

        # Handle duplicates
        counter = 1
        while filename in seen_filenames:
            filename = f"{base}-{counter}{ext}"
            counter += 1
        seen_filenames.add(filename)

        dest_path = (dest_dir / filename).resolve()
        if not str(dest_path).startswith(str(dest_dir.resolve())):
            log.warning(f"Skipping image with unsafe filename: {filename}")
            continue
        if dest_path.exists():
            url_to_local[url] = filename
            log.debug(f"Already exists: {filename}")
            continue

        try:
            resp = session.get(url, timeout=30)
            resp.raise_for_status()
            dest_path.write_bytes(resp.content)
            url_to_local[url] = filename
            log.debug(f"Downloaded: {filename}")
        except Exception as e:
            log.warning(f"Failed to download {url}: {e}")

    return url_to_local


def rewrite_image_urls(markdown: str, url_map: Dict[str, str]) -> str:
    """Replace remote image URLs with local relative paths."""
    for url, local_name in url_map.items():
        markdown = markdown.replace(url, local_name)
    return markdown


# ---------------------------------------------------------------------------
# Front Matter & Output
# ---------------------------------------------------------------------------

def build_front_matter(post: WPPost) -> str:
    """Build YAML front matter for a post."""
    meta = {}
    meta["title"] = post.title
    if post.date:
        meta["date"] = post.date
    meta["draft"] = post.status != "publish"
    meta["slug"] = post.slug
    if post.author:
        meta["author"] = post.author
    if post.categories:
        meta["categories"] = post.categories
    if post.tags:
        meta["tags"] = post.tags

    # Build aliases for old WordPress URLs
    aliases = []
    if post.date and post.slug:
        try:
            date_part = post.date[:10].replace("-", "/")
            aliases.append(f"/{date_part}/{post.slug}/")
        except (IndexError, ValueError):
            pass
    if post.post_id:
        aliases.append(f"/?p={post.post_id}")
    if aliases:
        meta["aliases"] = aliases

    # Use yaml.dump with allow_unicode for Japanese content
    yaml_str = yaml.dump(meta, default_flow_style=False, allow_unicode=True, sort_keys=False)
    return f"---\n{yaml_str}---\n"


def write_post(post: WPPost, markdown: str, front_matter: str, output_dir: Path):
    """Write a post as a Hugo page bundle."""
    if post.post_type == "page":
        post_dir = output_dir / "content" / "pages" / post.slug
    else:
        post_dir = output_dir / "content" / "posts" / post.slug

    post_dir.mkdir(parents=True, exist_ok=True)
    content = front_matter + "\n" + markdown + "\n"
    (post_dir / "index.md").write_text(content, encoding="utf-8")
    return post_dir


# ---------------------------------------------------------------------------
# CLI
# ---------------------------------------------------------------------------

@click.command()
@click.argument("export_file", type=click.Path(exists=True))
@click.option("-o", "--output", "output_dir", default="./output", help="Output directory")
@click.option("--download-images/--no-download-images", "dl_images", default=True, help="Download images")
@click.option("--post-types", default="post,page", help="Comma-separated post types to convert")
def main(export_file, output_dir, dl_images, post_types):
    """Convert WordPress WXR export to Hugo/Obsidian Markdown."""
    output_path = Path(output_dir)
    types = [t.strip() for t in post_types.split(",")]

    log.info(f"Parsing {export_file}...")
    posts, attachment_map = parse_wxr(export_file, types)
    log.info(f"Found {len(posts)} items ({', '.join(types)})")

    if not posts:
        log.warning("No posts found. Check the file and --post-types option.")
        return

    session = requests.Session()
    session.headers["User-Agent"] = "wp-to-markdown/1.0"

    converted = 0
    total_images = 0

    with click.progressbar(posts, label="Converting", show_pos=True) as bar:
        for post in bar:
            # Convert HTML to Markdown
            md, image_urls = html_to_markdown(post.content_html, attachment_map)

            # Build front matter
            fm = build_front_matter(post)

            # Write post (need dir path for images)
            post_dir = write_post(post, md, fm, output_path)

            # Download and rewrite images
            if dl_images and image_urls:
                url_map = download_images(image_urls, post_dir, session)
                if url_map:
                    md = rewrite_image_urls(md, url_map)
                    # Re-write with updated image paths
                    content = fm + "\n" + md + "\n"
                    (post_dir / "index.md").write_text(content, encoding="utf-8")
                    total_images += len(url_map)

            converted += 1

    log.info(f"Done! Converted {converted} posts to {output_path}/content/")
    if dl_images:
        log.info(f"Downloaded {total_images} images")


if __name__ == "__main__":
    main()
