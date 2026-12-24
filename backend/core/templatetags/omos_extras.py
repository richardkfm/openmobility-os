"""Custom template filters for OpenMobility OS."""

import re

from django import template
from django.utils.dateparse import parse_date, parse_datetime
from django.utils.formats import date_format
from django.utils.html import escape
from django.utils.safestring import mark_safe
from django.utils.translation import get_language, pgettext

register = template.Library()


@register.filter
def get_item(dictionary, key):
    """dict|get_item:key — safe dict lookup in templates."""
    if isinstance(dictionary, dict):
        return dictionary.get(key, "")
    return ""


@register.filter
def replace(value, arg):
    """value|replace:'old:new' — simple string replacement."""
    if ":" not in arg:
        return value
    old, new = arg.split(":", 1)
    return str(value).replace(old, new)


@register.filter
def pprint(value):
    """Pretty-print JSON/dict values."""
    import json

    if isinstance(value, (dict, list)):
        return json.dumps(value, indent=2, ensure_ascii=False)
    return str(value)


@register.filter
def localized(obj, field):
    """obj|localized:"title" — the field in the reader's language.

    Content that comes from data rather than from a .po file lives in paired
    ``<field>_de`` / ``<field>_en`` attributes. Falls back to the other language
    when the reader's own is empty, because a foreign sentence still beats a
    blank heading.
    """
    code = (get_language() or "").split("-")[0]
    order = ("de", "en") if code == "de" else ("en", "de")
    for lang in order:
        value = getattr(obj, f"{field}_{lang}", "")
        if value:
            return value
    return ""


@register.filter
def evidence_label(level):
    """The word for an evidence level; see datasets/evidence.py."""
    from datasets.evidence import level_label

    return level_label(level)


@register.filter
def evidence_hint(level):
    from datasets.evidence import level_hint

    return level_hint(level)


@register.filter
def iso_date(value):
    """A stored ISO timestamp as a short date in the reader's language."""
    moment = parse_datetime(value) if isinstance(value, str) else value
    if moment is None and isinstance(value, str):
        moment = parse_date(value)
    return day(moment)


@register.filter
def day(value):
    """A date with the month as a word: 12/11 means two things in English."""
    # Translators: Django date format; German puts a dot after the day.
    return date_format(value, pgettext("date format", "j M Y")) if value else ""


_BOLD = re.compile(r"\*\*(.+?)\*\*")


@register.filter
def simple_markdown(text):
    """Render the Markdown subset the measure rules write.

    Headings, bullet lists, bold and paragraphs — nothing else, so no Markdown
    dependency is needed. Everything is escaped before any tag is added, which
    keeps hand-written measure texts from injecting markup.
    """
    out, bullets, para = [], [], []

    def flush():
        if para:
            out.append(f"<p>{' '.join(para)}</p>")
            para.clear()
        if bullets:
            items = "".join(f"<li>{b}</li>" for b in bullets)
            out.append(f"<ul>{items}</ul>")
            bullets.clear()

    for raw in str(text or "").splitlines():
        line = _BOLD.sub(r"<strong>\1</strong>", escape(raw.strip()))
        if not line:
            flush()
        elif line.startswith("#"):
            flush()
            out.append(f"<h3>{line.lstrip('#').strip()}</h3>")
        elif line.startswith("- "):
            if para:
                flush()
            bullets.append(line[2:])
        else:
            if bullets:
                flush()
            para.append(line)
    flush()
    return mark_safe("".join(out))  # noqa: S308 — escaped line by line above
