from sqlalchemy import Column, Integer, String, Float, DateTime, Boolean, Text, ForeignKey
from sqlalchemy.orm import DeclarativeBase, relationship
from datetime import datetime, UTC


def utc_now():
    return datetime.now(UTC)


class Base(DeclarativeBase):
    pass


class FileRecord(Base):
    __tablename__ = "files"

    id = Column(Integer, primary_key=True, autoincrement=True)
    path = Column(String, unique=True, nullable=False, index=True)
    last_modified = Column(Float, nullable=False)

    # Phase 1: Enhanced file scanning & discovery
    file_hash = Column(String(64), nullable=True,
                       index=True)  # SHA256 hash (git-like)
    file_size = Column(Integer, nullable=True)  # File size in bytes
    file_type = Column(String, nullable=True)  # File extension or MIME type
    is_hidden = Column(Boolean,
                       default=False)  # Is file/dir hidden (starts with .)
    is_symlink = Column(Boolean, default=False)  # Is this a symbolic link
    depth = Column(Integer, nullable=True)  # Folder nesting level from root
    parent_path = Column(String, nullable=True,
                         index=True)  # Parent directory path

    # Status & processing
    status = Column(
        String, default="PENDING")  # PENDING, PROCESSING, COMPLETED, FAILED
    error_message = Column(String, nullable=True)
    processed_at = Column(DateTime, nullable=True)

    # Metadata
    is_directory = Column(Boolean, default=False)
    mime_type = Column(String, nullable=True)
    created_at = Column(DateTime, default=utc_now)
    scanned_at = Column(DateTime, nullable=True)

    # Phase 2: Categorization
    category_id = Column(Integer,
                         ForeignKey("categories.id"),
                         nullable=True,
                         index=True)
    category_confidence = Column(Float,
                                 default=0.0)  # Confidence score (0-1.0)
    categorized_at = Column(DateTime, nullable=True)
    category_hash = Column(
        String(64),
        nullable=True)  # Hash of category name (for change detection)

    # Phase 4: Multimodal transformer indexing
    transformer_status = Column(String,
                                default="PENDING")  # PENDING/COMPLETED/FAILED
    transformer_processed_at = Column(DateTime, nullable=True)
    transformer_error = Column(String, nullable=True)
    search_text = Column(Text, nullable=True)
    embedding_json = Column(Text, nullable=True)
    detected_objects = Column(Text, nullable=True)  # JSON array
    detected_colors = Column(Text, nullable=True)  # JSON array
    face_count = Column(Integer, default=0)
    document_excerpt = Column(Text, nullable=True)

    # Relationships
    category = relationship("Category", back_populates="files")


class Category(Base):
    __tablename__ = "categories"

    id = Column(Integer, primary_key=True, autoincrement=True)
    name = Column(String, unique=True, nullable=False,
                  index=True)  # e.g., "Development", "Images"
    description = Column(String, nullable=True)
    color = Column(String, default="#808080")  # Hex color for UI
    created_at = Column(DateTime, default=utc_now)
    updated_at = Column(DateTime, default=utc_now, onupdate=utc_now)

    # Relationships
    files = relationship("FileRecord", back_populates="category")
    rules = relationship("CategorizationRuleRecord",
                         back_populates="category",
                         cascade="all, delete-orphan")


class CategorizationRuleRecord(Base):
    __tablename__ = "categorization_rules"

    id = Column(Integer, primary_key=True, autoincrement=True)
    category_id = Column(Integer, ForeignKey("categories.id"), nullable=False)
    rule_name = Column(String,
                       nullable=False)  # e.g., "source_code", "dev_folders"
    rule_type = Column(
        String,
        nullable=False)  # "extension", "mime", "path", "size", "composite"
    rule_config = Column(Text, nullable=True)  # JSON config for rule
    priority = Column(Integer, default=0)
    created_at = Column(DateTime, default=utc_now)

    # Relationships
    category = relationship("Category", back_populates="rules")
