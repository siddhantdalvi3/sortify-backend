"""
Phase 2: Categorization Rules
Rule-based file categorization using extensions, MIME types, signatures, and heuristics.
"""

from typing import Dict, List, Tuple, Set


class CategorizationRule:
    """Single rule for categorizing files."""

    def __init__(self, name: str, priority: int = 0):
        """
        Args:
            name: Rule identifier
            priority: Higher = applied first (0-100)
        """
        self.name = name
        self.priority = priority

    def matches(self, file_record) -> Tuple[bool, float]:
        """
        Check if rule matches file.
        
        Args:
            file_record: FileRecord object
            
        Returns:
            (matched: bool, confidence: float 0-1.0)
        """
        raise NotImplementedError


class ExtensionRule(CategorizationRule):
    """Rule based on file extension."""

    def __init__(self,
                 extensions: Set[str],
                 name: str = None,
                 priority: int = 100):
        """
        Args:
            extensions: Set of extensions to match (lowercase, no dot)
            name: Rule name
            priority: Rule priority
        """
        self.extensions = {e.lower() for e in extensions}
        super().__init__(name or f"ext_{','.join(sorted(extensions))}",
                         priority)

    def matches(self, file_record) -> Tuple[bool, float]:
        ext = file_record.file_type.lower() if file_record.file_type else ""
        matched = ext in self.extensions
        confidence = 0.95 if matched else 0.0
        return matched, confidence


class MimeTypeRule(CategorizationRule):
    """Rule based on MIME type."""

    def __init__(self,
                 mime_patterns: List[str],
                 name: str = None,
                 priority: int = 85):
        """
        Args:
            mime_patterns: List of MIME type patterns (can use wildcards)
            name: Rule name
            priority: Rule priority
        """
        self.mime_patterns = mime_patterns
        super().__init__(name or f"mime_{','.join(mime_patterns)}", priority)

    def matches(self, file_record) -> Tuple[bool, float]:
        if not file_record.mime_type:
            return False, 0.0

        mime = file_record.mime_type.lower()
        for pattern in self.mime_patterns:
            pattern_lower = pattern.lower()
            if pattern_lower.endswith("*"):
                # Wildcard pattern like "image/*"
                if mime.startswith(pattern_lower[:-1]):
                    return True, 0.90
            elif mime == pattern_lower:
                return True, 0.90

        return False, 0.0


class PathHeuristicRule(CategorizationRule):
    """Rule based on path patterns and heuristics."""

    def __init__(self,
                 path_patterns: List[str],
                 name: str = None,
                 priority: int = 60):
        """
        Args:
            path_patterns: List of path patterns to match (e.g., 'node_modules', '__pycache__')
            name: Rule name
            priority: Rule priority
        """
        self.path_patterns = path_patterns
        super().__init__(name or f"path_{','.join(path_patterns)}", priority)

    def matches(self, file_record) -> Tuple[bool, float]:
        path_lower = file_record.path.lower()

        for pattern in self.path_patterns:
            pattern_lower = pattern.lower()
            if pattern_lower in path_lower:
                return True, 0.70

        return False, 0.0


class SizeThresholdRule(CategorizationRule):
    """Rule based on file size range."""

    def __init__(self,
                 min_size: int = 0,
                 max_size: int = float('inf'),
                 name: str = None,
                 priority: int = 50):
        """
        Args:
            min_size: Minimum file size (bytes)
            max_size: Maximum file size (bytes)
            name: Rule name
            priority: Rule priority
        """
        self.min_size = min_size
        self.max_size = max_size
        super().__init__(name or f"size_{min_size}-{max_size}", priority)

    def matches(self, file_record) -> Tuple[bool, float]:
        if file_record.file_size is None:
            return False, 0.0

        size = file_record.file_size
        matched = self.min_size <= size <= self.max_size
        confidence = 0.40 if matched else 0.0
        return matched, confidence


class CompositeRule(CategorizationRule):
    """Combine multiple rules with AND/OR logic."""

    def __init__(self,
                 rules: List[CategorizationRule],
                 operation: str = "OR",
                 name: str = None,
                 priority: int = 75):
        """
        Args:
            rules: List of rules to combine
            operation: 'AND' or 'OR'
            name: Rule name
            priority: Rule priority
        """
        self.rules = rules
        self.operation = operation.upper()
        super().__init__(name or f"composite_{self.operation}", priority)

    def matches(self, file_record) -> Tuple[bool, float]:
        if not self.rules:
            return False, 0.0

        if self.operation == "OR":
            # Match if ANY rule matches
            for rule in self.rules:
                matched, conf = rule.matches(file_record)
                if matched:
                    return True, conf
            return False, 0.0

        elif self.operation == "AND":
            # Match only if ALL rules match
            total_confidence = 0.0
            for rule in self.rules:
                matched, conf = rule.matches(file_record)
                if not matched:
                    return False, 0.0
                total_confidence += conf

            avg_confidence = total_confidence / len(self.rules)
            return True, avg_confidence

        return False, 0.0


class CategoryDefinition:
    """Definition of a file category with rules."""

    def __init__(self,
                 name: str,
                 description: str = "",
                 color: str = "#808080"):
        """
        Args:
            name: Category name (e.g., 'Development', 'Images')
            description: Category description
            color: Hex color for UI representation
        """
        self.name = name
        self.description = description
        self.color = color
        self.rules: List[CategorizationRule] = []

    def add_rule(self, rule: CategorizationRule):
        """Add classification rule."""
        self.rules.append(rule)
        # Keep rules sorted by priority (highest first)
        self.rules.sort(key=lambda r: r.priority, reverse=True)

    def categorize_file(self, file_record) -> Tuple[bool, float]:
        """
        Check if file matches this category.
        Returns first matching rule's result.
        
        Args:
            file_record: FileRecord to check
            
        Returns:
            (matched: bool, confidence: float)
        """
        for rule in self.rules:
            matched, confidence = rule.matches(file_record)
            if matched:
                return True, confidence

        return False, 0.0


# ============================================================================
# PREDEFINED CATEGORIES & RULES
# ============================================================================


def create_default_categories() -> Dict[str, CategoryDefinition]:
    """
    Create default category definitions for Phase 2.
    
    Returns:
        Dict mapping category name to CategoryDefinition
    """
    categories = {}

    # ========== DEVELOPMENT ==========
    dev = CategoryDefinition(
        "Development",
        "Source code, configs, and build artifacts",
        "#4A90E2"  # Blue
    )

    # Source code files
    dev.add_rule(
        ExtensionRule(
            {
                "py", "js", "ts", "tsx", "jsx", "java", "cpp", "c", "h", "hpp",
                "cs", "rb", "go", "rs", "swift", "kt", "scala", "php", "pl",
                "sh", "bash", "zsh", "fish", "sql", "r", "m", "mm", "scala"
            },
            "source_code",
            priority=100))

    # Config files
    dev.add_rule(
        ExtensionRule(
            {
                "json", "yaml", "yml", "toml", "ini", "cfg", "conf", "xml",
                "properties", "gradle", "maven", "cmake"
            },
            "config_files",
            priority=100))

    # Documentation
    dev.add_rule(
        ExtensionRule({"md", "markdown", "rst", "tex", "asciidoc", "adoc"},
                      "documentation",
                      priority=100))

    # Development folders (heuristic)
    dev.add_rule(
        PathHeuristicRule(
            {
                "node_modules", "__pycache__", ".git", ".svn", "target",
                "build", "dist", "bin", "obj", ".gradle", ".maven", "vendor",
                ".venv", "venv"
            },
            "dev_folders",
            priority=90))

    categories["Development"] = dev

    # ========== IMAGES ==========
    images = CategoryDefinition(
        "Images",
        "Raster, vector, and raw image files",
        "#7ED321"  # Green
    )

    # Raster images
    images.add_rule(
        ExtensionRule(
            {
                "jpg", "jpeg", "png", "gif", "bmp", "webp", "tiff", "tif",
                "ico", "heif", "heic"
            },
            "raster_images",
            priority=100))

    # Vector images
    images.add_rule(
        ExtensionRule({"svg", "ai", "eps", "emf", "wmf"},
                      "vector_images",
                      priority=100))

    # Raw images
    images.add_rule(
        ExtensionRule(
            {
                "raw", "dng", "cr2", "nef", "nrw", "arf", "arw", "rw2", "raf",
                "x3f"
            },
            "raw_images",
            priority=100))

    # MIME type fallback
    images.add_rule(MimeTypeRule(["image/*"], "image_mime", priority=85))

    categories["Images"] = images

    # ========== VIDEOS ==========
    videos = CategoryDefinition(
        "Videos",
        "Video files and containers",
        "#F5A623"  # Orange
    )

    videos.add_rule(
        ExtensionRule(
            {
                "mp4", "mkv", "mov", "avi", "flv", "wmv", "webm", "m4v", "mpg",
                "mpeg", "3gp", "3g2", "mts", "m2ts", "mxf", "ogv"
            },
            "video_files",
            priority=100))

    videos.add_rule(MimeTypeRule(["video/*"], "video_mime", priority=85))

    categories["Videos"] = videos

    # ========== AUDIO ==========
    audio = CategoryDefinition(
        "Audio",
        "Audio and music files",
        "#BD10E0"  # Purple
    )

    audio.add_rule(
        ExtensionRule(
            {
                "mp3", "wav", "flac", "m4a", "aac", "wma", "ogg", "oga",
                "opus", "alac", "aiff", "ape"
            },
            "audio_files",
            priority=100))

    audio.add_rule(MimeTypeRule(["audio/*"], "audio_mime", priority=85))

    categories["Audio"] = audio

    # ========== DOCUMENTS ==========
    documents = CategoryDefinition(
        "Documents",
        "Office documents, PDFs, and text files",
        "#FF6B6B"  # Red
    )

    # Office documents
    documents.add_rule(
        ExtensionRule(
            {
                "docx", "doc", "xlsx", "xls", "pptx", "ppt", "odt", "ods",
                "odp", "rtf", "pages", "numbers", "keynote"
            },
            "office_docs",
            priority=100))

    # PDFs
    documents.add_rule(ExtensionRule({"pdf"}, "pdf_files", priority=100))

    # Text files
    documents.add_rule(
        ExtensionRule({"txt", "text", "log", "dat", "csv", "tsv"},
                      "text_files",
                      priority=95))

    categories["Documents"] = documents

    # ========== ARCHIVES ==========
    archives = CategoryDefinition(
        "Archives",
        "Compressed and archive files",
        "#50E3C2"  # Teal
    )

    archives.add_rule(
        ExtensionRule(
            {
                "zip", "tar", "gz", "tgz", "rar", "7z", "bz2", "xz", "iso",
                "dmg", "pkg", "deb", "rpm"
            },
            "archive_files",
            priority=100))

    categories["Archives"] = archives

    # ========== MEDIA ==========
    media = CategoryDefinition(
        "Media",
        "Miscellaneous media and asset files",
        "#9013FE"  # Indigo
    )

    # Fonts
    media.add_rule(
        ExtensionRule({"ttf", "otf", "woff", "woff2", "eot", "fon"},
                      "fonts",
                      priority=90))

    # Subtitles and captions
    media.add_rule(
        ExtensionRule({"srt", "vtt", "sub", "ssa", "ass", "sbv"},
                      "subtitles",
                      priority=90))

    categories["Media"] = media

    # ========== SYSTEM ==========
    system = CategoryDefinition(
        "System",
        "System, OS, and cache files",
        "#B8E986"  # Light Green
    )

    # Hidden/system files
    system.add_rule(
        ExtensionRule(
            {"plist", "ini", "dat", "bak", "tmp", "cache", "swp", "lock"},
            "system_files",
            priority=85))

    # System folders
    system.add_rule(
        PathHeuristicRule(
            {
                ".DS_Store", ".Trash", ".cache", ".npm",
                "System Volume Information", "$Recycle.Bin", "AppData",
                "ProgramFiles", "Library"
            },
            "system_folders",
            priority=80))

    # MIME fallback for system
    system.add_rule(
        MimeTypeRule(["application/x-executable", "application/x-sharedlib"],
                     "executables",
                     priority=75))

    categories["System"] = system

    return categories


def get_category_hash(category_name: str) -> str:
    """
    Get consistent hash for category name.
    Used to detect category changes.
    """
    from app.core.hash_utils import FileHasher
    return FileHasher.hash_string(category_name)
