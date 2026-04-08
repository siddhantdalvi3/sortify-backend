import os
from sqlalchemy import create_engine, func, inspect, text
from sqlalchemy.orm import sessionmaker
from app.models.sql_models import Base, FileRecord
from datetime import datetime


class Database:

    def __init__(self, db_url=None):
        self._schema_upgrade_report = {
            "database_url": None,
            "upgrades_applied": [],
            "indexes_ensured": [],
        }

        if db_url is None:
            # Default to SQLite if no URL provided
            # Check env var first
            env_url = os.getenv("DATABASE_URL")
            if env_url:
                self.db_url = env_url
            else:
                # Use absolute path for sqlite to avoid CWD issues
                base_dir = os.getcwd()
                self.db_url = f"sqlite:///{os.path.join(base_dir, 'sortify.db')}"
        else:
            self.db_url = db_url

        self._schema_upgrade_report["database_url"] = self.db_url

        # Create engine
        # check_same_thread=False is needed for SQLite only
        connect_args = {}
        if self.db_url.startswith("sqlite"):
            connect_args["check_same_thread"] = False

        self.engine = create_engine(self.db_url, connect_args=connect_args)
        self.SessionLocal = sessionmaker(autocommit=False,
                                         autoflush=False,
                                         expire_on_commit=False,
                                         bind=self.engine)

        # Create tables
        Base.metadata.create_all(bind=self.engine)

        # Ensure older databases are upgraded for Phase 1/2 columns.
        self._ensure_schema_compatibility()

    def _ensure_schema_compatibility(self):
        """
        Best-effort schema compatibility upgrade for legacy databases.
        SQLAlchemy create_all does not alter existing tables, so we add missing
        Phase 1/2 columns to `files` when needed.
        """
        inspector = inspect(self.engine)
        tables = set(inspector.get_table_names())

        if "files" not in tables:
            return

        existing_columns = {
            col["name"]
            for col in inspector.get_columns("files")
        }
        required_columns = {
            "file_hash": "TEXT",
            "file_size": "INTEGER",
            "file_type": "VARCHAR",
            "is_hidden": "BOOLEAN DEFAULT 0",
            "is_symlink": "BOOLEAN DEFAULT 0",
            "depth": "INTEGER",
            "parent_path": "VARCHAR",
            "is_directory": "BOOLEAN DEFAULT 0",
            "mime_type": "VARCHAR",
            "created_at": "DATETIME",
            "scanned_at": "DATETIME",
            "category_id": "INTEGER",
            "category_confidence": "FLOAT DEFAULT 0.0",
            "categorized_at": "DATETIME",
            "category_hash": "VARCHAR(64)",
            "transformer_status": "VARCHAR DEFAULT 'PENDING'",
            "transformer_processed_at": "DATETIME",
            "transformer_error": "VARCHAR",
            "search_text": "TEXT",
            "embedding_json": "TEXT",
            "detected_objects": "TEXT",
            "detected_colors": "TEXT",
            "face_count": "INTEGER DEFAULT 0",
            "document_excerpt": "TEXT",
        }

        with self.engine.begin() as conn:
            for column_name, column_type in required_columns.items():
                if column_name not in existing_columns:
                    conn.execute(
                        text(
                            f"ALTER TABLE files ADD COLUMN {column_name} {column_type}"
                        ))
                    self._schema_upgrade_report["upgrades_applied"].append(
                        f"files.{column_name}")

            # Add helpful indexes when missing (SQLite-safe IF NOT EXISTS).
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_files_file_hash ON files (file_hash)"
                ))
            self._schema_upgrade_report["indexes_ensured"].append(
                "ix_files_file_hash")
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_files_parent_path ON files (parent_path)"
                ))
            self._schema_upgrade_report["indexes_ensured"].append(
                "ix_files_parent_path")
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_files_category_id ON files (category_id)"
                ))
            self._schema_upgrade_report["indexes_ensured"].append(
                "ix_files_category_id")
            conn.execute(
                text(
                    "CREATE INDEX IF NOT EXISTS ix_files_transformer_status ON files (transformer_status)"
                ))
            self._schema_upgrade_report["indexes_ensured"].append(
                "ix_files_transformer_status")

    def get_schema_upgrade_report(self):
        """Return schema compatibility status for diagnostics and APIs."""
        return {
            "database_url":
            self._schema_upgrade_report["database_url"],
            "upgrades_applied":
            list(self._schema_upgrade_report["upgrades_applied"]),
            "indexes_ensured":
            list(self._schema_upgrade_report["indexes_ensured"]),
            "compatibility_mode":
            True,
        }

    def upsert_file(self, path, last_modified):
        """
        Insert a new file or update an existing one if it has been modified.
        Returns True if the file is 'new' or 'modified' (needs processing), False otherwise.
        """
        with self.SessionLocal() as session:
            existing = session.query(FileRecord).filter(
                FileRecord.path == path).first()

            if existing:
                # If file on disk is newer than DB record, mark as PENDING
                if last_modified > existing.last_modified:
                    existing.last_modified = last_modified
                    existing.status = "PENDING"
                    existing.error_message = None
                    existing.processed_at = None
                    session.commit()
                    return True

                # If file is already pending, it needs processing
                if existing.status == 'PENDING':
                    return True

                return False
            else:
                new_file = FileRecord(path=path,
                                      last_modified=last_modified,
                                      status="PENDING")
                session.add(new_file)
                session.commit()
                return True

    def get_pending_files(self, path_prefix=None):
        """
        Get all files that need processing.
        ORDER BY id DESC ensures that newly discovered files (higher IDs) 
        are processed BEFORE the old pending files (lower IDs).
        """
        with self.SessionLocal() as session:
            query = session.query(FileRecord).filter(
                FileRecord.status == "PENDING")
            if path_prefix:
                query = query.filter(FileRecord.path.like(f"{path_prefix}%"))

            query = query.order_by(FileRecord.id.desc())
            files = query.all()

            # Return as list of dicts to match previous interface
            return [{
                "id": f.id,
                "path": f.path,
                "last_modified": f.last_modified
            } for f in files]

    def mark_processing(self, path):
        with self.SessionLocal() as session:
            file = session.query(FileRecord).filter(
                FileRecord.path == path).first()
            if file:
                file.status = "PROCESSING"
                session.commit()

    def mark_completed(self, path):
        with self.SessionLocal() as session:
            file = session.query(FileRecord).filter(
                FileRecord.path == path).first()
            if file:
                file.status = "COMPLETED"
                file.processed_at = datetime.now()
                session.commit()

    def mark_failed(self, path, error):
        with self.SessionLocal() as session:
            file = session.query(FileRecord).filter(
                FileRecord.path == path).first()
            if file:
                file.status = "FAILED"
                file.error_message = str(error)
                session.commit()

    def get_stats(self):
        with self.SessionLocal() as session:
            results = session.query(FileRecord.status,
                                    func.count(FileRecord.status)).group_by(
                                        FileRecord.status).all()
            return {status: count for status, count in results}

    # ============================================================================
    # Phase 1: Enhanced file scanning & discovery methods
    # ============================================================================

    def bulk_insert_files(self, file_records: list):
        """
        Bulk insert multiple FileRecord objects into database.
        Handles duplicates by updating existing records.
        
        Args:
            file_records: List of FileRecord objects to insert
            
        Returns:
            Tuple of (inserted_count, updated_count)
        """
        with self.SessionLocal() as session:
            inserted = 0
            updated = 0

            for record in file_records:
                existing = session.query(FileRecord).filter(
                    FileRecord.path == record.path).first()

                if existing:
                    # Update existing record if hash differs
                    if existing.file_hash != record.file_hash:
                        existing.file_hash = record.file_hash
                        existing.file_size = record.file_size
                        existing.file_type = record.file_type
                        existing.is_hidden = record.is_hidden
                        existing.is_symlink = record.is_symlink
                        existing.depth = record.depth
                        existing.parent_path = record.parent_path
                        existing.mime_type = record.mime_type
                        existing.last_modified = record.last_modified
                        existing.scanned_at = record.scanned_at
                        existing.is_directory = record.is_directory
                        existing.status = "PENDING"  # Mark for reprocessing
                        updated += 1
                else:
                    session.add(record)
                    inserted += 1

            session.commit()
            return inserted, updated

    def get_files_by_type(self, file_type: str, limit=100):
        """
        Get files filtered by type/extension.
        
        Args:
            file_type: File extension or type (e.g., 'py', 'jpg')
            limit: Maximum results
            
        Returns:
            List of file records
        """
        with self.SessionLocal() as session:
            files = session.query(FileRecord).filter(
                FileRecord.file_type == file_type).limit(limit).all()
            return files

    def get_files_by_hash(self, file_hash: str):
        """
        Get all files with matching hash (for deduplication).
        
        Args:
            file_hash: SHA256 hash to search for
            
        Returns:
            List of file records
        """
        with self.SessionLocal() as session:
            files = session.query(FileRecord).filter(
                FileRecord.file_hash == file_hash).all()
            return files

    def get_scan_statistics(self):
        """
        Get detailed scanning statistics.
        
        Returns:
            Dict with various statistics
        """
        with self.SessionLocal() as session:
            total = session.query(func.count(FileRecord.id)).scalar()

            dir_count = session.query(func.count(FileRecord.id)).filter(
                FileRecord.is_directory == True).scalar()

            file_count = session.query(func.count(FileRecord.id)).filter(
                FileRecord.is_directory == False).scalar()

            hidden_count = session.query(func.count(
                FileRecord.id)).filter(FileRecord.is_hidden == True).scalar()

            symlink_count = session.query(func.count(
                FileRecord.id)).filter(FileRecord.is_symlink == True).scalar()

            total_size = session.query(func.sum(
                FileRecord.file_size)).scalar() or 0

            status_stats = session.query(FileRecord.status,
                                         func.count(
                                             FileRecord.status)).group_by(
                                                 FileRecord.status).all()

            status_dict = {status: count for status, count in status_stats}

            # Get file types distribution
            type_stats = session.query(
                FileRecord.file_type, func.count(FileRecord.id)).group_by(
                    FileRecord.file_type).limit(20).all()

            type_dict = {file_type: count for file_type, count in type_stats}

            return {
                "total_files": total,
                "directories": dir_count,
                "files": file_count,
                "hidden": hidden_count,
                "symlinks": symlink_count,
                "total_size_bytes": total_size,
                "status_counts": status_dict,
                "file_types": type_dict,
            }

    def get_files_by_depth(self, min_depth=None, max_depth=None):
        """
        Get files filtered by depth in directory tree.
        
        Args:
            min_depth: Minimum depth (inclusive)
            max_depth: Maximum depth (inclusive)
            
        Returns:
            List of file records
        """
        with self.SessionLocal() as session:
            query = session.query(FileRecord)

            if min_depth is not None:
                query = query.filter(FileRecord.depth >= min_depth)

            if max_depth is not None:
                query = query.filter(FileRecord.depth <= max_depth)

            return query.all()

    def get_files_for_transformer(self,
                                  path_prefix: str | None = None,
                                  limit: int = 2000):
        """
        Get files that should be (re)indexed by multimodal transformer stage.

        Selection logic:
        - Non-directory files only
        - Not indexed yet, failed previously, or rescanned since last indexing
        """
        with self.SessionLocal() as session:
            query = session.query(FileRecord).filter(
                FileRecord.is_directory == False, )

            if path_prefix:
                query = query.filter(FileRecord.path.like(f"{path_prefix}%"))

            query = query.filter(
                (FileRecord.transformer_processed_at.is_(None))
                | (FileRecord.transformer_status == "FAILED") |
                (FileRecord.scanned_at > FileRecord.transformer_processed_at))

            return query.order_by(FileRecord.id.desc()).limit(limit).all()

    def get_search_candidates(self,
                              path_prefix: str | None = None,
                              limit: int = 5000):
        """Return file records that contain searchable multimodal text."""
        with self.SessionLocal() as session:
            query = session.query(FileRecord).filter(
                FileRecord.is_directory == False,
                FileRecord.search_text.is_not(None),
            )

            if path_prefix:
                query = query.filter(FileRecord.path.like(f"{path_prefix}%"))

            return query.order_by(FileRecord.id.desc()).limit(limit).all()

    def update_file_record(self, path: str, **kwargs):
        """
        Update specific fields of a file record.
        
        Args:
            path: File path
            **kwargs: Fields to update
        """
        with self.SessionLocal() as session:
            file = session.query(FileRecord).filter(
                FileRecord.path == path).first()

            if file:
                for key, value in kwargs.items():
                    if hasattr(file, key):
                        setattr(file, key, value)
                session.commit()

    # ============================================================================
    # Phase 2: Categorization methods
    # ============================================================================

    def get_or_create_category(self,
                               name: str,
                               description: str = "",
                               color: str = "#808080"):
        """
        Get or create a category.
        
        Args:
            name: Category name
            description: Category description
            color: Hex color
            
        Returns:
            Category object
        """
        from app.models.sql_models import Category

        with self.SessionLocal() as session:
            category = session.query(Category).filter(
                Category.name == name).first()

            if not category:
                category = Category(name=name,
                                    description=description,
                                    color=color)
                session.add(category)
                session.commit()

            return category

    def update_file_category(self,
                             file_id: int,
                             category_id: int,
                             confidence: float,
                             category_hash: str = None):
        """
        Update a file's category.
        
        Args:
            file_id: File record ID
            category_id: Category ID
            confidence: Confidence score (0-1.0)
            category_hash: Hash of category name
        """
        with self.SessionLocal() as session:
            file = session.query(FileRecord).filter(
                FileRecord.id == file_id).first()

            if file:
                file.category_id = category_id
                file.category_confidence = confidence
                file.category_hash = category_hash
                file.categorized_at = datetime.now()
                session.commit()

    def bulk_update_categories(self, categorizations: list):
        """
        Bulk update file categories.
        
        Args:
            categorizations: List of dicts with file_id, category_id, confidence
        """
        with self.SessionLocal() as session:
            for cat in categorizations:
                file = session.query(FileRecord).filter(
                    FileRecord.id == cat["file_id"]).first()

                if file:
                    file.category_id = cat.get("category_id")
                    file.category_confidence = cat.get("confidence", 0.0)
                    file.category_hash = cat.get("category_hash")
                    file.categorized_at = datetime.now()

            session.commit()

    def get_files_by_category(self, category_id: int, limit: int = 1000):
        """
        Get all files in a category.
        
        Args:
            category_id: Category ID
            limit: Max results
            
        Returns:
            List of FileRecord objects
        """
        with self.SessionLocal() as session:
            files = session.query(FileRecord).filter(
                FileRecord.category_id == category_id).order_by(
                    FileRecord.category_confidence.desc()).limit(limit).all()
            return files

    def get_categorization_statistics(self):
        """
        Get statistics about categorization.
        
        Returns:
            Dict with categorization stats
        """
        with self.SessionLocal() as session:
            from app.models.sql_models import Category

            # Count by category
            cat_stats = session.query(
                Category.name, func.count(FileRecord.id),
                func.avg(FileRecord.category_confidence)).outerjoin(
                    FileRecord).group_by(Category.id, Category.name).all()

            # Count uncategorized
            uncategorized = session.query(func.count(FileRecord.id)).filter(
                FileRecord.category_id.is_(None)).scalar()

            # Average category confidence
            avg_confidence = session.query(
                func.avg(FileRecord.category_confidence)).filter(
                    FileRecord.category_id.is_not(None)).scalar() or 0.0

            category_counts = {
                cat_name: {
                    "count": count,
                    "avg_confidence": conf or 0.0
                }
                for cat_name, count, conf in cat_stats
            }

            return {
                "category_counts":
                category_counts,
                "uncategorized_files":
                uncategorized,
                "average_confidence":
                float(avg_confidence),
                "total_categorized":
                sum(c["count"] for c in category_counts.values())
            }

    def close(self):
        # SQLAlchemy engine manages connections, but we can dispose it if needed
        self.engine.dispose()
