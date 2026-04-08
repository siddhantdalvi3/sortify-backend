"""
Enhanced file scanner for Phase 1: Scanning all dirs & files
- Scans all file types (including hidden files, symlinks, etc.)
- Collects comprehensive file metadata
- Calculates SHA256 hashes
- Git-like architecture support
"""

import os
import mimetypes
from pathlib import Path
from datetime import datetime, UTC
from app.core.hash_utils import FileHasher
from app.models.sql_models import FileRecord


class EnhancedFileScanner:
    """
    Comprehensive file scanner that collects all files with full metadata.
    Supports hidden files, symlinks, and all file types.
    """

    # Common patterns to skip (can be made configurable later)
    DEFAULT_SKIP_PATTERNS = {
        ".git",
        ".svn",
        ".hg",
        "__pycache__",
        "node_modules",
        ".env",
        ".venv",
        "venv",
        ".DS_Store",
        ".Trash",
        ".cache",
        ".npm",
    }

    def __init__(self, skip_patterns=None, include_hidden=True):
        """
        Initialize scanner.
        
        Args:
            skip_patterns: Set of directory/file patterns to skip
            include_hidden: Whether to include hidden files (starting with .)
        """
        self.skip_patterns = skip_patterns or self.DEFAULT_SKIP_PATTERNS
        self.include_hidden = include_hidden
        self.total_files = 0
        self.total_errors = 0

    def scan(self, root_path: str, callback=None) -> list[FileRecord]:
        """
        Scan a directory tree and return list of FileRecord objects.
        
        Args:
            root_path: Root directory to scan
            callback: Optional callback function(file_count, total_size, current_file)
                     for progress tracking
        
        Returns:
            List of FileRecord objects with full metadata
        """
        if not os.path.exists(root_path):
            raise ValueError(f"Path does not exist: {root_path}")

        if not os.path.isdir(root_path):
            raise ValueError(f"Path is not a directory: {root_path}")

        self.total_files = 0
        self.total_errors = 0
        files = []
        root_abs = os.path.abspath(root_path)

        for file_record in self._walk_directory(root_abs, root_abs):
            files.append(file_record)
            self.total_files += 1

            if callback:
                callback(self.total_files, len(files), file_record.path)

        return files

    def _walk_directory(self,
                        current_path: str,
                        root_path: str,
                        depth: int = 0):
        """
        Recursively walk directory tree yielding FileRecord objects.
        
        Args:
            current_path: Current directory being scanned
            root_path: Original root path (for relative calculations)
            depth: Current depth in tree
        """
        try:
            entries = os.listdir(current_path)
        except (PermissionError, OSError) as e:
            self.total_errors += 1
            return

        entries.sort()  # For consistent ordering

        for entry in entries:
            entry_path = os.path.join(current_path, entry)

            # Skip patterns
            if self._should_skip(entry, entry_path):
                continue

            # Skip hidden files if configured
            if not self.include_hidden and entry.startswith("."):
                continue

            try:
                file_record = self._create_file_record(entry_path, root_path,
                                                       depth)
                yield file_record

                # Recursively scan subdirectories
                if file_record.is_directory and not file_record.is_symlink:
                    yield from self._walk_directory(entry_path, root_path,
                                                    depth + 1)
            except Exception as e:
                self.total_errors += 1
                continue

    def _should_skip(self, entry_name: str, entry_path: str) -> bool:
        """Check if entry should be skipped."""
        # Check if entry name or path matches skip patterns
        for pattern in self.skip_patterns:
            if entry_name == pattern or entry_path.endswith(os.sep + pattern):
                return True
        return False

    def _create_file_record(self, file_path: str, root_path: str,
                            depth: int) -> FileRecord:
        """
        Create a FileRecord object with full metadata for a file/directory.
        
        Args:
            file_path: Full path to file/directory
            root_path: Root scan path (for relative paths)
            depth: Nesting depth
        
        Returns:
            FileRecord object
        """
        stat = os.lstat(file_path)  # Use lstat to not follow symlinks

        # Determine file properties
        is_dir = os.path.isdir(file_path)
        is_symlink = os.path.islink(file_path)
        is_hidden = os.path.basename(file_path).startswith(".")

        # Calculate hash (directories hashed differently)
        file_hash = FileHasher.calculate_hash(file_path)

        # Get MIME type
        mime_type, _ = mimetypes.guess_type(file_path)
        if is_dir:
            mime_type = "application/x-directory"

        # Get file extension
        _, ext = os.path.splitext(file_path)
        file_type = ext.lstrip(".") or ("directory"
                                        if is_dir else "no-extension")

        # Calculate relative path and parent
        rel_path = os.path.relpath(file_path, root_path)
        parent_path = os.path.dirname(file_path)

        record = FileRecord(
            path=file_path,
            file_hash=file_hash,
            file_size=stat.st_size,
            file_type=file_type,
            is_hidden=is_hidden,
            is_symlink=is_symlink,
            is_directory=is_dir,
            depth=depth,
            parent_path=parent_path,
            mime_type=mime_type,
            last_modified=stat.st_mtime,
            scanned_at=datetime.now(UTC),
            status="PENDING",
        )

        return record


def scan_directory(root_path: str,
                   skip_patterns=None,
                   include_hidden=True,
                   callback=None) -> list[FileRecord]:
    """
    Convenience function to scan a directory.
    
    Args:
        root_path: Directory to scan
        skip_patterns: Set of patterns to skip
        include_hidden: Include hidden files
        callback: Progress callback
    
    Returns:
        List of FileRecord objects
    """
    scanner = EnhancedFileScanner(skip_patterns=skip_patterns,
                                  include_hidden=include_hidden)
    return scanner.scan(root_path, callback=callback)
