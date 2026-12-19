"""The interface a documentation generator's rules implement.

A flavor holds everything specific to one HTML documentation generator: how
its pages are recognized, which parts of a page are navigation and chrome,
where the title is, how its pages are classified and named, and how member
sections are delimited.  Code outside this package stays generator-neutral
and asks the page's flavor (see ``detect``).
"""
from __future__ import annotations

import re

from bs4 import BeautifulSoup, Tag

# Page kinds.  "page" is any ordinary page (class reference, guide, example).
KIND_PAGE = "page"
KIND_MEMBERS = "members"          # per-class "all members" lists (incl. inherited)
KIND_OBSOLETE = "obsolete"        # Qt obsolete-member pages
KIND_COMPAT = "compat"            # Qt 3 support member pages (-qt3)
KIND_MEMBER_INDEX = "member-index"  # indexes of many classes' members
KIND_SOURCE = "source"            # source file listings
KIND_FILE = "file"                # file references (the declarations of a header)


class Flavor:
    """Rules for the pages of one documentation generator."""

    name: str = ""

    # The license notice returned with the generator's pages, or None when
    # the content's license is not known (it is the documented project's).
    attribution: str | None = None

    def matches(self, soup: BeautifulSoup) -> bool:
        """Return whether a parsed page was made by this generator."""
        raise NotImplementedError

    def parse(self, soup: BeautifulSoup) -> tuple[Tag, str]:
        """Remove a page's navigation and chrome; return (main element, title).

        The soup is changed in place.
        """
        raise NotImplementedError

    def page_kind(self, stem: str, title: str, page: BeautifulSoup | None = None) -> str:
        """Classify a page by its file stem, title and, if given, the parsed
        page (as parse left it).

        Member lists named ``<page>-members`` are classified before this is
        asked, as every supported generator names them so.
        """
        return KIND_PAGE

    def symbols(
        self, soup: BeautifulSoup, page_path: str, anchors: set[tuple[str, str]]
    ) -> set[tuple[str, str]]:
        """Return the anchors among a page's that name a symbol it documents.

        anchors are the page's own (name, anchor) pairs: its element ids and
        anchor names (name and anchor alike) and its links to anchors on
        itself (link text, anchor).  page_path is the page's root-relative
        HTML path.  A one-word query naming a symbol documented on few pages
        finds them at its anchor, as 'qobject_cast' or 'LIB_EXPORT' (see
        search._symbol_pages).
        """
        return set()

    def member_anchors(self, soup: BeautifulSoup) -> set[tuple[str, str]]:
        """Return (name, anchor) pairs for members a page documents under
        another member's anchor, beyond its own anchors and links.

        A 'Class::member' query naming one gets that anchor as its fragment
        (see search._member_fragment).
        """
        return set()

    def instances(self, soup: BeautifulSoup, page_path: str) -> set[tuple[str, str, str]]:
        """Return (name, class, class page) for the variables a page declares
        as instances of a documented class.

        page_path is the page's root-relative HTML path, and class page the
        class's.  A query naming the variable's member ('scene.getNode')
        names the class's (see search._instance_members).
        """
        return set()

    def entity_name(self, title: str) -> str:
        """Return a page title without the generator's page-type words."""
        return title

    def query_names(self, query: str) -> list[str]:
        """Return names a query may give for a page this generator titles.

        A query has no page, so every flavor is asked: "QObject Class" names
        the Qt page titled "QObject Class Reference".
        """
        return [self.entity_name(query)]

    def tidy(self, root: Tag) -> None:
        """Rewrite markup that Markdown conversion renders badly, in place.

        Called on what is about to be converted (a page or a section),
        after its links are normalized; indexed text is taken without it.
        """

    def member_section(self, target: Tag) -> list[Tag] | None:
        """Return the elements of the member section an anchor names.

        target is the element with the fragment's id or name.  None means
        the generator delimits the section by headings (see
        convert.slice_fragment).
        """
        return None

    def overload_pattern(self, fragment: str) -> re.Pattern[str] | None:
        """Return a pattern for the anchors of a fragment's other overloads.

        Their sections are read along with the fragment's own.  None means
        the generator does not relate overloads by anchor name.
        """
        return None
