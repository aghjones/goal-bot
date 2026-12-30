"""
This module defines a list of all highlights that have been processed.
"""

from typing import Dict, Optional

from src.data.highlight import Highlight

class HighlightList:
    """
    This class defines a list of all highlights that have been processed.
    """

    def __init__(self) -> None:
        self.highlights : Dict[int, Highlight] = {}


    def add(self, highlight : Highlight) -> None:
        """
        Add a new highlight to the list.
        """
        if highlight.id not in self.highlights:
            self.highlights[highlight.id] = highlight


    def update(self, highlight : Highlight) -> None:
        """
        Update an existing highlight in the list.
        """
        self.highlights[highlight.id] = highlight


    def exists(self, highlight : Highlight) -> bool:
        """
        Return a boolean indicating whether or not this highlight ID exists in the list of
        processed highlights.
        """
        return highlight.id in self.highlights


    def get(self, highlight_id : int) -> Optional[Highlight]:
        """
        Return the highlight with the given ID from the list.
        """
        if highlight_id in self.highlights:
            return self.highlights[highlight_id]
        return None


    def find_same_goal(self, highlight : Highlight) -> Optional[Highlight]:
        """
        Return the stored highlight for the same goal, if any. The NHL sometimes replaces the clip
        for a goal, which gives the highlight a new ID.
        """
        if highlight.event is None:
            return None
        for existing in self.highlights.values():
            if existing.event is not None and existing.event.is_same_goal(highlight.event):
                return existing
        return None


    def clear(self) -> None:
        """
        Clear the list of highlights.
        """
        self.highlights = {}
