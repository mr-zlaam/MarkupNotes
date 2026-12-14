"""Sticky Scroll heading hierarchy helpers for Markdown documents."""

from __future__ import annotations

from dataclasses import dataclass
import re
from typing import List, Sequence

ATX_HEADING_RE = re.compile(r"^\s{0,3}(#{1,6})\s+(.+?)\s*#*\s*$")


@dataclass(slots=True, frozen=True)
class HeadingEntry:
    """Represents a Markdown ATX heading block and its document Y coordinate."""

    block_number: int
    level: int
    text: str
    y_top: float


def compute_sticky_headings(
    headings: Sequence[HeadingEntry],
    scroll_y: float,
    row_height: float,
    max_levels: int = 4,
) -> List[HeadingEntry]:
    """Return the active stacked heading hierarchy for the current scroll_y."""
    if scroll_y <= 0.0 or not headings or max_levels <= 0:
        return []

    stack: List[HeadingEntry] = []
    for heading in headings:
        kept_count = sum(1 for item in stack if item.level < heading.level)
        if kept_count > max_levels:
            kept_count = max_levels
        threshold = scroll_y + kept_count * row_height
        if heading.y_top < threshold:
            while stack and stack[-1].level >= heading.level:
                stack.pop()
            stack.append(heading)
        else:
            break

    if len(stack) > max_levels:
        return stack[-max_levels:]
    return stack
