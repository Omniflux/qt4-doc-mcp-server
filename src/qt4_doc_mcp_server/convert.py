"""HTML extraction, link normalization, section slicing, and HTML→Markdown.

This module parses pages with BeautifulSoup and converts them to Markdown
with markdownify. See DESIGN.md for detailed rules.
"""
from __future__ import annotations

import re
from typing import List
from urllib.parse import urljoin, urlparse, urlunparse

import markdownify
from bs4 import BeautifulSoup, PageElement, Tag

from .errors import DocumentationError
from .fetcher import canonicalize_path, html_to_markdown_path
from .flavors import Flavor, detect


def extract_main(
    html: str | BeautifulSoup, flavor: Flavor | None = None
) -> tuple[BeautifulSoup, Tag, str, Flavor]:
    """Return (soup, main_element, title, flavor) of a page.

    The page's flavor (see flavors.detect, unless given) removes its
    navigation and chrome and finds its title.  A parsed page is changed in
    place.
    """
    soup = BeautifulSoup(html, "lxml") if isinstance(html, str) else html
    flavor = flavor or detect(soup)
    main, title = flavor.parse(soup)
    return soup, main, title, flavor


def normalize_links(root, document_path: str) -> List[dict]:
    """Convert local HTML links to relative Markdown links and collect paths.

    The converted Markdown retains the source link's relative structure for
    filesystem browsing.  Link metadata contains a root-relative ``path`` for
    direct use with ``read_documentation``.
    """
    links: List[dict] = []
    base_url = "https://local.invalid/" + document_path
    for a in root.find_all("a"):
        href = a.get("href")
        if not href:
            continue
        parsed_href = urlparse(href)
        if parsed_href.scheme or parsed_href.netloc:
            links.append({"text": a.get_text(strip=True), "url": href})
            continue

        markdown_href = href
        if parsed_href.path:
            try:
                markdown_href = urlunparse(
                    parsed_href._replace(path=html_to_markdown_path(parsed_href.path))
                )
            except DocumentationError:
                links.append({"text": a.get_text(strip=True), "url": href})
                continue
        a["href"] = markdown_href

        links.append(
            _link_entry(a.get_text(strip=True), markdown_href, base_url, fallback_href=href)
        )
    return links


def _link_entry(text: str, href: str, base_url: str, fallback_href: str | None = None) -> dict:
    """Classify an already-normalized Markdown href into link metadata."""
    fallback = fallback_href if fallback_href is not None else href
    parsed = urlparse(href)
    if parsed.scheme or parsed.netloc:
        return {"text": text, "url": fallback}
    absolute = urljoin(base_url, href)
    resolved = urlparse(absolute)
    try:
        link_path = canonicalize_path(resolved.path)
    except DocumentationError:
        return {"text": text, "url": fallback}
    if resolved.fragment:
        link_path += "#" + resolved.fragment
    return {"text": text, "path": link_path}


def collect_links(root, document_path: str) -> List[dict]:
    """Collect link metadata from a subtree whose hrefs are already
    normalized by ``normalize_links`` (running that again would fail on the
    converted ``.md`` hrefs)."""
    links: List[dict] = []
    base_url = "https://local.invalid/" + document_path
    for a in root.find_all("a"):
        href = a.get("href")
        if not href:
            continue
        links.append(_link_entry(a.get_text(strip=True), href, base_url))
    return links


# The target of an inline Markdown link: "[text](target)" or "[text](<target>)".
_MARKDOWN_LINK_TARGET_RE = re.compile(r"\]\(\s*<?([^)\s>]+)")


def links_in_markdown(markdown: str, document_path: str, links: List[dict]) -> List[dict]:
    """Return the links whose targets appear in markdown, each once, in order.

    A paged read returns part of a page; listing every link of the page with
    each part would repeat them all (a large class page has thousands).
    """
    base_url = "https://local.invalid/" + document_path
    targets = set()
    for href in _MARKDOWN_LINK_TARGET_RE.findall(markdown):
        entry = _link_entry("", href, base_url)
        targets.add(entry.get("path") or entry.get("url"))
    kept: List[dict] = []
    seen = set()
    for link in links:
        target = link.get("path") or link.get("url")
        key = (link.get("text"), target)
        if target in targets and key not in seen:
            seen.add(key)
            kept.append(dict(link))
    return kept


def _heading_level(tag) -> int | None:
    name = getattr(tag, "name", None)
    if name and len(name) == 2 and name[0].lower() == "h" and name[1].isdigit():
        return int(name[1])
    return None


def _unit_level(tag: PageElement | None) -> int | None:
    """Return the heading level a tag starts a section at, or None.

    A heading starts one, and so does an element holding only headings, such
    as Qt 6's ``div.fngroup`` of overloads that share one description.
    """
    level = _heading_level(tag)
    if level is not None:
        return level
    children = tag.find_all(True, recursive=False) if hasattr(tag, "find_all") else []
    levels = [_heading_level(child) for child in children]
    if levels and None not in levels:
        return min(levels)
    return None


def _first_content(tag: PageElement) -> Tag | None:
    """Return an element's first child element that is not an empty anchor
    (``<div class="descr"><a name="details"></a><h2>`` gives the h2)."""
    children = tag.find_all(True, recursive=False) if hasattr(tag, "find_all") else []
    for child in children:
        if child.name == "a" and not child.get_text(strip=True):
            continue
        return child
    return None


def _section_nodes(start: Tag, level: int) -> list[PageElement]:
    """Return a section's start and the siblings before the next section of its level or above.

    An element that begins with such a heading starts one too (Qt 4's
    ``<div class="func"><h2>Member Function Documentation</h2>``).  In a
    whole page the section ends with its own enclosing element first; in
    part of one (a search result's preview), that element's start may be
    cut off and the next one become a sibling.
    """
    nodes = [start]
    for sib in start.find_next_siblings():
        sib_level = _unit_level(sib)
        if sib_level is None:
            sib_level = _heading_level(_first_content(sib))
        if sib_level is not None and sib_level <= level:
            break
        nodes.append(sib)
    return nodes


def _anchors(tag: Tag) -> set[str]:
    """Return the ids and anchor names on a tag and its descendants."""
    names = {tag.get("id"), tag.get("name")}
    names.update(el["id"] for el in tag.find_all(id=True))
    names.update(el["name"] for el in tag.find_all(attrs={"name": True}))
    return {name for name in names if name}


def slice_fragment(soup, root, fragment: str | None, section_only: bool, flavor: Flavor):
    """Return root, or with section_only the section the fragment names.

    With section_only, a fragment that is not on the page gives None.

    The flavor delimits a member's section where its generator marks one
    (see Flavor.member_section); otherwise headings do (see _heading_section).
    """
    if not fragment:
        return root
    frag = fragment.lstrip("#")
    target = root.find(id=frag)
    if target is None:
        # legacy name anchors
        target = root.find(attrs={"name": frag})
    if not section_only:
        return root
    if target is None:
        return None
    nodes = flavor.member_section(target)
    if nodes is None:
        nodes = _heading_section(target, frag, flavor)
    # The nodes are all collected before any is moved: appending to the
    # wrapper detaches a node, which would break sibling traversal.
    wrapper = soup.new_tag("div")
    for node in nodes:
        wrapper.append(node)
    return wrapper


# How much HTML after (and before) a fragment's anchor fragment_preview
# reads, and the length of the preview it returns.
PREVIEW_HTML_CHARS = 8192
PREVIEW_LEAD_CHARS = 512
_OPENING_TAG_RE = re.compile(r"<[A-Za-z]")
# How far before an anchor fragment_preview looks for a table enclosing it.
PREVIEW_TABLE_CHARS = 65536
_TABLE_TAG_RE = re.compile(r"<(/?)table\b", re.IGNORECASE)
PREVIEW_CHARS = 200
_PREVIEW_HEAD_CHARS = 8192


def fragment_preview(html: str, fragment: str, terms: List[str]) -> str | None:
    """Return the start of the section a fragment names, or None.

    This is a search result's preview of the member it names: a page's own
    search snippet is the part of the page with the most query words, often
    another member.  Only the HTML around the anchor is parsed, so a
    preview of a large class page takes milliseconds; the page's flavor,
    detected from its head, parses and tidies it as it would the page (no
    footer; Doxygen signature tables read as one line).  A fragment naming
    a later overload previews from that overload, not from an earlier one
    before the anchor.  Whole words matching terms are
    marked <b>...</b>, as in search snippets, and a cut preview ends in '…'.
    """
    name = re.escape(fragment.lstrip("#"))
    # In the body only, and only a whole id or name attribute: the head's
    # '<meta name="description">' is no anchor '#description', nor is a
    # 'data-name' attribute.
    body = re.search(r"<body\b", html, re.IGNORECASE)
    found = re.compile(rf"""<[^<>]*\s(?:id|name)\s*=\s*["']{name}["']""").search(
        html, body.start() if body else 0
    )
    if found is None:
        return None
    flavor = detect(BeautifulSoup(html[:_PREVIEW_HEAD_CHARS], "lxml"))
    # The piece starts a little before the anchor, so the heading an anchor
    # sits in (Qt's <h3><a name=...>) is whole, or at the table it sits in
    # (a Doxygen enum value's row: lxml drops rows without their table),
    # and at an opening tag, as lxml reads input that begins with an end tag
    # ("</h3>...") as an empty document.  Slicing the member's section, as
    # section_only reads it, drops what comes before it and stops the
    # preview before the next member.
    lead = min(
        max(0, found.start() - PREVIEW_LEAD_CHARS),
        _enclosing_table_start(html, found.start()),
    )
    # The anchor's own tag opens at found.start() ('<h3 id=...'), when
    # nothing opens in the lead (a long comment before a Qt 6 heading).
    opening = _OPENING_TAG_RE.search(html, lead, found.start() + 2)
    start = opening.start() if opening else found.start()
    piece = BeautifulSoup(html[start:found.start() + PREVIEW_HTML_CHARS], "lxml")
    # The flavor drops what it drops from a whole page (a footer after the
    # last member); the piece has no title to read.
    root, _title = flavor.parse(piece)
    frag = fragment.lstrip("#")
    target = root.find(id=frag) or root.find(attrs={"name": frag})
    # A section holding several overloads (Doxygen) starts with the first,
    # which the lead may take in; an anchor before the section's nodes, not
    # inside one, starts its own overload, so what precedes it goes.
    after = {id(el) for el in target.find_all_next()} if target else set()
    holders = {id(target), *(id(el) for el in target.parents)} if target else set()
    root = slice_fragment(piece, root, fragment, True, flavor)
    if root is None:
        return None
    nodes = [node for node in root.contents if isinstance(node, Tag)]
    if any(id(node) in after for node in nodes) and not any(
        id(node) in holders for node in nodes
    ):
        for node in nodes:
            if id(node) in after:
                break
            node.extract()
    flavor.tidy(root)
    text = " ".join(root.get_text(" ", strip=True).split())
    if not text:
        return None
    if len(text) > PREVIEW_CHARS:
        text = text[:PREVIEW_CHARS].rsplit(" ", 1)[0] + "…"
    words = sorted({t for t in terms if t}, key=len, reverse=True)
    if words:
        pattern = re.compile(
            r"(?<!\w)(" + "|".join(re.escape(w) for w in words) + r")(?!\w)", re.IGNORECASE
        )
        text = pattern.sub(r"<b>\1</b>", text)
    return text


def _enclosing_table_start(html: str, position: int) -> int:
    """Return where the innermost table enclosing position opens, if it opens
    within PREVIEW_TABLE_CHARS before it; otherwise position."""
    window = max(0, position - PREVIEW_TABLE_CHARS)
    opened: list[int] = []
    for tag in _TABLE_TAG_RE.finditer(html, window, position):
        if tag.group(1):
            if opened:
                opened.pop()
        else:
            opened.append(tag.start())
    return opened[-1] if opened else position


def _heading_section(target: Tag, frag: str, flavor: Flavor) -> list[PageElement]:
    """Return the section of the heading an anchor belongs to.

    A member's section comes with its overloads: the sections whose anchors
    match the flavor's overload pattern (see Flavor.overload_pattern) within
    the same enclosing section, wherever they are (Qt 6 does not always keep
    them together), so one read covers every overload.
    """
    # Anchors are often empty <a> tags placed inside the heading (Qt
    # function docs) or just before it (Qt guide sections); resolve the
    # anchor to the heading that owns the section.
    heading = target if _heading_level(target) is not None else None
    if heading is None:
        heading = target.find_parent(lambda t: _heading_level(t) is not None)
    if heading is None:
        heading = target.find_next(lambda t: _heading_level(t) is not None)
    if heading is None:
        return [target]
    level = _heading_level(heading)
    # A heading in a group of headings shares the description after the group.
    start = heading.parent if _unit_level(heading.parent) == level else heading
    nodes = _section_nodes(start, level)
    overload = flavor.overload_pattern(frag)
    if overload is not None:
        sib = nodes[-1].find_next_sibling()
        while sib is not None:
            sib_level = _unit_level(sib)
            if sib_level is not None and sib_level < level:
                break  # the end of the enclosing section
            if sib_level == level and any(overload.fullmatch(a) for a in _anchors(sib)):
                section = _section_nodes(sib, level)
                nodes.extend(section)
                sib = section[-1].find_next_sibling()
            else:
                sib = sib.find_next_sibling()
    return nodes


def to_markdown(root: Tag, flavor: Flavor) -> str:
    """Convert a page or section to Markdown, after the flavor tidies it."""
    flavor.tidy(root)
    return markdownify.markdownify(str(root), heading_style="ATX")
