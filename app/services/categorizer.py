"""
Phase 2: Categorization Engine
Intelligent file categorization using rules and confidence scoring.
"""

from typing import Dict, List, Tuple, Optional
from app.models.sql_models import FileRecord
from app.services.category_rules import (CategoryDefinition,
                                         create_default_categories,
                                         get_category_hash)


class Categorizer:
    """
    Main categorization engine for Phase 2.
    Applies rules to categorize files with confidence scores.
    """

    def __init__(self, categories: Dict[str, CategoryDefinition] = None):
        """
        Initialize categorizer with categories.
        
        Args:
            categories: Dict of category definitions. Uses defaults if None.
        """
        self.categories = categories or create_default_categories()
        self.categorization_log = []

    def categorize_file(self, file_record: FileRecord) -> Dict:
        """
        Categorize a single file.
        
        Args:
            file_record: FileRecord to categorize
            
        Returns:
            Dict with:
            - category: str (top match or None)
            - confidence: float (0-1.0)
            - matches: List of all matching categories with confidence
            - primary_rule: str (rule that matched)
        """
        matches = []

        # Check each category
        for category_name, category_def in self.categories.items():
            matched, confidence = category_def.categorize_file(file_record)

            if matched:
                # Find which rule matched
                rule_name = None
                for rule in category_def.rules:
                    rule_matched, rule_conf = rule.matches(file_record)
                    if rule_matched:
                        rule_name = rule.name
                        break

                matches.append({
                    "category": category_name,
                    "confidence": confidence,
                    "rule": rule_name
                })

        # Sort by confidence (highest first)
        matches.sort(key=lambda x: x["confidence"], reverse=True)

        # Primary match is highest confidence
        if matches:
            primary = matches[0]
            return {
                "category": primary["category"],
                "confidence": primary["confidence"],
                "matches": matches,
                "primary_rule": primary["rule"]
            }

        # No match - categorize as "Other"
        return {
            "category": "Other",
            "confidence": 0.0,
            "matches": [],
            "primary_rule": None
        }

    def categorize_files(self,
                         file_records: List[FileRecord],
                         min_confidence: float = 0.0) -> List[Dict]:
        """
        Categorize multiple files.
        
        Args:
            file_records: List of FileRecord objects
            min_confidence: Minimum confidence to return (0-1.0)
            
        Returns:
            List of categorization results
        """
        results = []

        for file_record in file_records:
            result = self.categorize_file(file_record)

            # Only include if meets confidence threshold
            if result["confidence"] >= min_confidence:
                results.append({
                    "file_id": file_record.id,
                    "path": file_record.path,
                    "file_type": file_record.file_type,
                    **result
                })

        return results

    def get_category_statistics(self, file_records: List[FileRecord]) -> Dict:
        """
        Get statistics about categorization results.
        
        Args:
            file_records: List of FileRecord objects
            
        Returns:
            Statistics dict with:
            - category_counts: Count of files per category
            - confidence_distribution: Histogram of confidence scores
            - uncategorized: Count of files in "Other"
            - average_confidence: Mean confidence score
        """
        categorizations = self.categorize_files(file_records)

        # Count by category
        category_counts = {}
        for cat_name in self.categories.keys():
            category_counts[cat_name] = 0
        category_counts["Other"] = 0

        confidences = []

        for result in categorizations:
            cat = result["category"]
            category_counts[cat] += 1
            confidences.append(result["confidence"])

        # Confidence distribution (buckets)
        confidence_dist = {
            "0.0-0.25": 0,
            "0.25-0.50": 0,
            "0.50-0.75": 0,
            "0.75-1.00": 0
        }

        for conf in confidences:
            if conf < 0.25:
                confidence_dist["0.0-0.25"] += 1
            elif conf < 0.50:
                confidence_dist["0.25-0.50"] += 1
            elif conf < 0.75:
                confidence_dist["0.50-0.75"] += 1
            else:
                confidence_dist["0.75-1.00"] += 1

        avg_confidence = sum(confidences) / len(
            confidences) if confidences else 0

        return {
            "category_counts": category_counts,
            "confidence_distribution": confidence_dist,
            "uncategorized": category_counts.get("Other", 0),
            "average_confidence": avg_confidence,
            "total_categorized": len(categorizations)
        }

    def add_category(self, category_def: CategoryDefinition):
        """Add a new category."""
        self.categories[category_def.name] = category_def

    def get_category(self, name: str) -> Optional[CategoryDefinition]:
        """Get category definition by name."""
        return self.categories.get(name)

    def list_categories(self) -> List[Dict]:
        """
        Get list of all categories with metadata.
        
        Returns:
            List of category dicts
        """
        categories = []

        for name, cat_def in self.categories.items():
            categories.append({
                "name": name,
                "description": cat_def.description,
                "color": cat_def.color,
                "rule_count": len(cat_def.rules),
                "rules": [r.name for r in cat_def.rules]
            })

        return sorted(categories, key=lambda x: x["name"])


class CategorizationJob:
    """Track categorization job state and progress."""

    def __init__(self, job_id: str, file_count: int):
        self.job_id = job_id
        self.file_count = file_count
        self.processed = 0
        self.categorized = 0
        self.uncategorized = 0
        self.status = "pending"  # pending, running, completed, failed
        self.error = None
        self.results = []

    def start(self):
        self.status = "running"

    def update(self,
               processed: int,
               categorized: int = None,
               uncategorized: int = None):
        self.processed = processed
        if categorized is not None:
            self.categorized = categorized
        if uncategorized is not None:
            self.uncategorized = uncategorized

    def complete(self, results: List[Dict] = None):
        self.status = "completed"
        if results:
            self.results = results

    def fail(self, error: str):
        self.status = "failed"
        self.error = error

    def to_dict(self) -> Dict:
        return {
            "job_id":
            self.job_id,
            "status":
            self.status,
            "file_count":
            self.file_count,
            "processed":
            self.processed,
            "progress_percent":
            int(self.processed / self.file_count *
                100) if self.file_count > 0 else 0,
            "categorized":
            self.categorized,
            "uncategorized":
            self.uncategorized,
            "error":
            self.error
        }


class CategorizationManager:
    """Manage multiple categorization jobs."""

    def __init__(self, categorizer: Categorizer = None):
        self.categorizer = categorizer or Categorizer()
        self.jobs: Dict[str, CategorizationJob] = {}

    def create_job(self, job_id: str, file_count: int) -> CategorizationJob:
        """Create new categorization job."""
        job = CategorizationJob(job_id, file_count)
        self.jobs[job_id] = job
        return job

    def get_job(self, job_id: str) -> Optional[CategorizationJob]:
        """Get job by ID."""
        return self.jobs.get(job_id)

    def list_jobs(self) -> List[Dict]:
        """List all jobs with their status."""
        return [job.to_dict() for job in self.jobs.values()]
