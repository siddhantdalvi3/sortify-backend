"""
Pydantic models for Sortify API requests and responses.
Phase 1: Enhanced file scanning & discovery
"""

from pydantic import BaseModel
from typing import Optional, List, Dict
from datetime import datetime

# ============================================================================
# Phase 1: File Scanning Models
# ============================================================================


class FileMetadataResponse(BaseModel):
    """Response model for file metadata."""
    id: int
    path: str
    file_hash: Optional[str]
    file_size: Optional[int]
    file_type: Optional[str]
    mime_type: Optional[str]
    is_hidden: bool
    is_symlink: bool
    is_directory: bool
    depth: Optional[int]
    parent_path: Optional[str]
    status: str
    scanned_at: Optional[datetime]
    last_modified: float

    class Config:
        from_attributes = True


class ScanRequest(BaseModel):
    """Request model for file scanning."""
    path: Optional[str] = None  # If None, uses default input directory
    include_hidden: bool = True
    recursive: bool = True
    skip_patterns: Optional[List[str]] = None


class ScanProgressResponse(BaseModel):
    """Response model for scan progress updates."""
    status: str  # "scanning", "completed", "failed"
    files_found: int
    current_file: Optional[str] = None
    total_size_bytes: int = 0
    elapsed_seconds: float = 0


class ScanSummaryResponse(BaseModel):
    """Response model for scan summary."""
    status: str  # "success", "partial", "failed"
    total_files: int
    total_directories: int
    total_hidden_files: int
    total_symlinks: int
    total_size_bytes: int
    scan_duration_seconds: float
    errors: int = 0
    error_message: Optional[str] = None


class FileTypeDistributionResponse(BaseModel):
    """Distribution of files by type."""
    file_type: str
    count: int
    total_size_bytes: int


class FileScanStatisticsResponse(BaseModel):
    """Detailed file scanning statistics."""
    total_files: int
    directories: int
    files: int
    hidden: int
    symlinks: int
    total_size_bytes: int
    status_counts: Dict[str, int]
    file_types: Dict[str, int]


class FileSearchResponse(BaseModel):
    """Response for file search queries."""
    query: str
    results: List[FileMetadataResponse]
    total_results: int


class FileHashLookupResponse(BaseModel):
    """Response for hash-based file lookup."""
    file_hash: str
    duplicates: List[FileMetadataResponse]
    total_duplicates: int


class BulkFileInsertRequest(BaseModel):
    """Request to bulk insert file records."""
    files: List[Dict]  # List of file metadata dicts


class BulkFileInsertResponse(BaseModel):
    """Response from bulk file insert."""
    inserted: int
    updated: int
    failed: int
    message: str


class DirectoryTreeResponse(BaseModel):
    """Response for directory tree structure."""
    path: str
    is_directory: bool
    children: List['DirectoryTreeResponse'] = []
    file_count: int = 0
    total_size: int = 0


# Enable forward references for recursive models
DirectoryTreeResponse.model_rebuild()

# ============================================================================
# Phase 2: Categorization Models
# ============================================================================


class CategoryDefinitionResponse(BaseModel):
    """Response model for category definition."""
    name: str
    description: str
    color: str
    rule_count: int
    rules: List[str]


class FileCategoryResponse(BaseModel):
    """Response model for file categorization result."""
    file_id: int
    path: str
    file_type: Optional[str]
    category: str
    confidence: float
    primary_rule: Optional[str]
    matches: List[Dict]  # List of alternative matches

    class Config:
        from_attributes = True


class CategorizationRequest(BaseModel):
    """Request to categorize files."""
    path: Optional[str] = None  # If None, categorize all pending files
    min_confidence: float = 0.0  # Minimum confidence threshold


class CategorizationProgressResponse(BaseModel):
    """Response for categorization progress."""
    job_id: str
    status: str  # "pending", "running", "completed", "failed"
    progress_percent: int
    files_processed: int
    total_files: int
    categorized_count: int
    uncategorized_count: int
    error: Optional[str] = None


class CategorizeStatisticsResponse(BaseModel):
    """Response for categorization statistics."""
    total_files: int
    categorized_files: int
    uncategorized_files: int
    average_confidence: float
    category_distribution: Dict[str, int]
    confidence_distribution: Dict[str, int]


class CategoryListResponse(BaseModel):
    """Response for list of categories."""
    categories: List[CategoryDefinitionResponse]


class CategoryStatsResponse(BaseModel):
    """Response for category statistics."""
    category_counts: Dict[str,
                          Dict[str,
                               float]]  # {category: {count, avg_confidence}}
    uncategorized_files: int
    average_confidence: float
    total_categorized: int
