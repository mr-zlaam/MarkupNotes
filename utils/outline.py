"""Pure document outline tree builder and active-heading lookup helpers."""

from __future__ import annotations

from dataclasses import dataclass, field
from typing import List, Optional

from utils.sticky_scroll import HeadingEntry


@dataclass(slots=True)
class OutlineNode:
    """Hierarchical heading node for the Document Outline sidebar."""

    block_number: int
    level: int
    text: str
    children: List["OutlineNode"] = field(default_factory=list)


def build_outline_tree(headings: List[HeadingEntry]) -> List[OutlineNode]:
    """Convert a flat list of HeadingEntry items into a nested OutlineNode forest."""
    roots: List[OutlineNode] = []
    stack: List[OutlineNode] = []

    for h in headings:
        node = OutlineNode(block_number=h.block_number, level=h.level, text=h.text)
        while stack and stack[-1].level >= node.level:
            stack.pop()
        if stack:
            stack[-1].children.append(node)
        else:
            roots.append(node)
        stack.append(node)

    return roots


def filter_outline_tree(nodes: List[OutlineNode], query: str) -> List[OutlineNode]:
    """Return a pruned copy of `nodes` keeping branches that match `query` case-insensitively."""
    q = query.strip().lower()
    if not q:
        return nodes

    filtered: List[OutlineNode] = []
    for n in nodes:
        matched_children = filter_outline_tree(n.children, q)
        if q in n.text.lower() or matched_children:
            filtered.append(
                OutlineNode(
                    block_number=n.block_number,
                    level=n.level,
                    text=n.text,
                    children=matched_children,
                )
            )
    return filtered


def find_active_heading_block(headings: List[HeadingEntry], current_block: int) -> Optional[int]:
    """Return the block_number of the nearest heading at or before `current_block`."""
    active: Optional[int] = None
    for h in headings:
        if h.block_number <= current_block:
            active = h.block_number
        else:
            break
    return active
