"""Small BeautifulSoup helpers shared by site extractors."""
from bs4 import BeautifulSoup, Tag

_BLOCK_TAGS = ("p", "li", "h1", "h2", "h3", "h4", "h5", "h6", "div", "br", "tr", "section", "ul", "ol")


def soup_of(html: str) -> BeautifulSoup:
    # "html.parser" is Python's built-in parser: no native lxml dependency.
    return BeautifulSoup(html or "", "html.parser")


def text_of(node: Tag | None, strip_label: str | None = None) -> str | None:
    """Visible text of one element, whitespace-collapsed. Optionally drops a leading label ("Location:")."""
    if node is None:
        return None
    text = " ".join(node.get_text(" ", strip=True).split())
    if strip_label and text.lower().startswith(strip_label.lower()):
        text = text[len(strip_label):].strip(" :")
    return text or None


def block_text(node: Tag | None) -> str:
    """Text of a block of HTML with one line per paragraph / list item / heading,
    so section detection ("Requirements:", "Nice to have:") still works afterwards."""
    if node is None:
        return ""
    lines = []
    for el in node.find_all(_BLOCK_TAGS):
        if el.find(_BLOCK_TAGS):  # container: its children produce the lines
            continue
        text = " ".join(el.get_text(" ", strip=True).split())
        if text:
            lines.append(text)
    if not lines:
        lines = [" ".join(node.get_text(" ", strip=True).split())]
    return "\n".join(lines)
