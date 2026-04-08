"""
Phase 3: AI-assisted categorization.
Refines low-confidence rule-based categorization with AI hints.
"""

from __future__ import annotations

from typing import Dict, List, Optional

from app.services.ai_service import AIService


class AICategorizer:
    """Use AI signals to refine low-confidence category predictions."""

    def __init__(self, ai_service: Optional[AIService] = None):
        self.ai_service = ai_service or AIService()

    def classify_file(self, file_path: str) -> Optional[Dict]:
        """
        Return an AI category suggestion for a file.

        Returns:
            {
              "category": str,
              "confidence": float,
              "source": "ai"
            }
            or None when no AI suggestion is available.
        """
        try:
            suggestion = self.ai_service.suggest_path(file_path)
        except Exception:
            return None

        if not suggestion:
            return None

        category = self._map_suggestion_to_category(suggestion)
        if not category:
            return None

        return {"category": category, "confidence": 0.82, "source": "ai"}

    def refine_results(
        self,
        categorizations: List[Dict],
        min_confidence_for_ai: float = 0.75,
    ) -> List[Dict]:
        """
        Refine low-confidence results using AI.

        AI is invoked only for results below the threshold to keep usage cheap.
        """
        refined, _ = self.refine_results_with_stats(
            categorizations,
            min_confidence_for_ai=min_confidence_for_ai,
        )
        return refined

    def refine_results_with_stats(
        self,
        categorizations: List[Dict],
        min_confidence_for_ai: float = 0.75,
    ) -> tuple[List[Dict], Dict]:
        """
        Refine low-confidence results using AI and return run metrics.
        """
        refined: List[Dict] = []
        stats = {
            "enabled": True,
            "threshold": min_confidence_for_ai,
            "total_results": len(categorizations),
            "ai_checked": 0,
            "ai_suggested": 0,
            "ai_overrides": 0,
            "ai_kept_rule": 0,
            "ai_no_suggestion": 0,
        }

        for result in categorizations:
            if result.get("confidence", 0.0) >= min_confidence_for_ai:
                refined.append(result)
                continue

            stats["ai_checked"] += 1
            ai_result = self.classify_file(result["path"])
            if not ai_result:
                stats["ai_no_suggestion"] += 1
                refined.append(result)
                continue

            stats["ai_suggested"] += 1
            if ai_result["confidence"] > result.get("confidence", 0.0):
                updated = dict(result)
                updated["category"] = ai_result["category"]
                updated["confidence"] = ai_result["confidence"]
                updated["primary_rule"] = "ai_assist"
                updated["ai_assisted"] = True
                stats["ai_overrides"] += 1
                refined.append(updated)
            else:
                stats["ai_kept_rule"] += 1
                refined.append(result)

        return refined, stats

    def _map_suggestion_to_category(self, suggestion: str) -> Optional[str]:
        """Map AI path-like suggestion text to known Phase 2 categories."""
        normalized = suggestion.strip().lower().replace("\\", "/")
        first_segment = normalized.split("/")[0] if normalized else ""

        direct = {
            "development": "Development",
            "dev": "Development",
            "code": "Development",
            "images": "Images",
            "image": "Images",
            "photos": "Images",
            "videos": "Videos",
            "video": "Videos",
            "audio": "Audio",
            "music": "Audio",
            "documents": "Documents",
            "document": "Documents",
            "docs": "Documents",
            "archives": "Archives",
            "archive": "Archives",
            "system": "System",
            "media": "Media",
        }

        if first_segment in direct:
            return direct[first_segment]

        fallback_tokens = [
            ("receipt", "Documents"),
            ("invoice", "Documents"),
            ("contract", "Documents"),
            ("screenshot", "Images"),
            ("wallpaper", "Images"),
            ("movie", "Videos"),
            ("clip", "Videos"),
            ("song", "Audio"),
            ("podcast", "Audio"),
            ("project", "Development"),
            ("source", "Development"),
            ("binary", "System"),
            ("cache", "System"),
        ]

        for token, category in fallback_tokens:
            if token in normalized:
                return category

        return None
