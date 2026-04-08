import os
import time
import shutil
import json
from datetime import datetime, UTC
from app.core.database import Database
from app.services.ai_service import AIService
from app.services.watcher import FileWatcher
from app.services.file_scanner import EnhancedFileScanner
from app.services.multimodal_transformer import MultimodalTransformer


class Sortify:

    def __init__(self, inp_dir=None, out_dir=None, event_callback=None):
        self.setup_dirs(inp_dir, out_dir)
        self.db = Database()
        self.event_callback = event_callback
        self.ai = AIService()
        self.transformer = MultimodalTransformer()
        self.watcher = FileWatcher(self.handle_file_event)
        self.scanner = EnhancedFileScanner(include_hidden=True)
        self._last_ai_assist_stats = {
            "enabled": False,
            "message": "No AI-assisted categorization run yet",
        }

    def handle_file_event(self, event_type, data):
        print(f"File Event: {event_type} - {data}")

        if event_type in ["created", "modified"]:
            path = data
            try:
                mtime = os.path.getmtime(path)
                if self.db.upsert_file(path, mtime):
                    self._emit("file_found", {"path": path})
            except OSError:
                pass

        elif event_type == "deleted":
            # Ideally we should remove from DB or mark as deleted
            # For now, we just emit the event
            self._emit("file_deleted", {"path": data})

        elif event_type == "moved":
            # Handle rename/move
            self._emit("file_moved", data)

    def start_watching(self, path):
        self.watcher.start_watching(path)

    def stop_watching(self, path=None):
        self.watcher.stop_watching(path)

    def _emit(self, event_type, data=None):
        if self.event_callback:
            self.event_callback(event_type, data)

    def setup_dirs(self, inp_dir=None, out_dir=None):
        self.inp_dir = os.path.join(os.getcwd(),
                                    "input") if inp_dir is None else inp_dir
        self.out_dir = os.path.join(os.getcwd(),
                                    "output") if out_dir is None else out_dir

        for _dir in [self.inp_dir, self.out_dir]:
            if not os.path.exists(_dir):
                os.makedirs(_dir)

    # ============================================================================
    # Phase 1: Enhanced file scanning with metadata
    # ============================================================================

    def scan_files_enhanced(self,
                            target_path=None,
                            include_hidden=True,
                            use_transformer=True):
        """
        Phase 1: Enhanced scan with full metadata collection.
        Scans all files including hidden, calculates hashes, collects metadata.
        
        Args:
            target_path: Path to scan (default: input directory)
            include_hidden: Include hidden files/directories
            use_transformer: Build multimodal searchable metadata for files
            
        Returns:
            Scan summary dict
        """
        scan_dir = target_path if target_path else self.inp_dir

        if not os.path.exists(scan_dir):
            self._emit("scan_failed", {"error": f"Path not found: {scan_dir}"})
            return {"status": "failed", "error": f"Path not found: {scan_dir}"}

        start_time = time.time()
        self._emit("scan_started", {"path": scan_dir})

        def progress_callback(file_count, total_files, current_file):
            """Emit progress events during scan."""
            self._emit(
                "scan_progress", {
                    "files_found": file_count,
                    "current_file": current_file,
                    "elapsed": time.time() - start_time
                })

        try:
            # Respect request-level hidden files option.
            self.scanner.include_hidden = include_hidden

            # Use enhanced scanner
            file_records = self.scanner.scan(scan_dir,
                                             callback=progress_callback)

            # Bulk insert into database
            inserted, updated = self.db.bulk_insert_files(file_records)

            transformer_summary = {
                "enabled": use_transformer,
                "indexed": 0,
                "failed": 0,
            }

            if use_transformer:
                transformer_summary = self.index_files_with_transformer(
                    path_prefix=scan_dir)

            elapsed = time.time() - start_time

            # Get detailed statistics
            stats = self.db.get_scan_statistics()

            summary = {
                "status": "success",
                "path": scan_dir,
                "total_files": len(file_records),
                "inserted": inserted,
                "updated": updated,
                "directories": sum(1 for f in file_records if f.is_directory),
                "hidden_files": sum(1 for f in file_records if f.is_hidden),
                "symlinks": sum(1 for f in file_records if f.is_symlink),
                "total_size": sum(f.file_size or 0 for f in file_records),
                "scan_duration": elapsed,
                "errors": self.scanner.total_errors,
                "transformer": transformer_summary,
            }

            self._emit("scan_complete", summary)
            return summary

        except Exception as e:
            error_msg = str(e)
            self._emit("scan_failed", {"error": error_msg})
            return {"status": "failed", "error": error_msg}

    def index_files_with_transformer(self, path_prefix: str | None = None):
        """
        Build multimodal searchable features for files in DB.
        """
        files = self.db.get_files_for_transformer(path_prefix=path_prefix)
        total = len(files)
        indexed = 0
        failed = 0

        for idx, file_record in enumerate(files, start=1):
            try:
                features = self.transformer.process_file(
                    file_record.path, file_record.mime_type)
                self.db.update_file_record(
                    file_record.path,
                    transformer_status="COMPLETED",
                    transformer_processed_at=datetime.now(UTC),
                    transformer_error=None,
                    search_text=features.search_text,
                    document_excerpt=features.document_excerpt,
                    detected_objects=json.dumps(features.detected_objects),
                    detected_colors=json.dumps(features.detected_colors),
                    face_count=features.face_count,
                    embedding_json=json.dumps(features.embedding)
                    if features.embedding else None,
                )
                indexed += 1
            except Exception as exc:
                failed += 1
                self.db.update_file_record(
                    file_record.path,
                    transformer_status="FAILED",
                    transformer_error=str(exc),
                    transformer_processed_at=datetime.now(UTC),
                )

            self._emit(
                "transformer_progress", {
                    "indexed": indexed,
                    "failed": failed,
                    "total": total,
                    "current_file": file_record.path,
                    "current": idx,
                })

        summary = {
            "enabled": True,
            "total": total,
            "indexed": indexed,
            "failed": failed,
        }
        self._emit("transformer_complete", summary)
        return summary

    def semantic_search(self,
                        query: str,
                        path_prefix: str | None = None,
                        limit: int = 30,
                        min_score: float = 0.05):
        """Search across documents, images and videos using multimodal features."""
        if not query.strip():
            return []

        candidates = []
        for file in self.db.get_search_candidates(path_prefix=path_prefix):
            item = self._file_record_to_dict(file)
            item["embedding_json"] = file.embedding_json
            candidates.append(item)

        ranked = self.transformer.rank_candidates(query,
                                                  candidates,
                                                  limit=limit,
                                                  min_score=min_score)
        for item in ranked:
            item.pop("embedding_json", None)
        return ranked

    def get_scan_statistics(self):
        """
        Get detailed file scanning statistics from database.
        
        Returns:
            Statistics dict
        """
        return self.db.get_scan_statistics()

    def get_files_by_type(self, file_type: str, limit=100):
        """
        Get all files of a specific type/extension.
        
        Args:
            file_type: File extension (e.g., 'py', 'jpg')
            limit: Max results
            
        Returns:
            List of file records
        """
        files = self.db.get_files_by_type(file_type, limit)
        return [self._file_record_to_dict(file) for file in files]

    def get_duplicate_files(self, file_hash: str):
        """
        Find all files with the same hash (duplicates).
        Uses git-like content addressing.
        
        Args:
            file_hash: SHA256 hash to search for
            
        Returns:
            List of file records with matching hash
        """
        files = self.db.get_files_by_hash(file_hash)
        return [self._file_record_to_dict(file) for file in files]

    def detect_duplicate_files(self,
                               target_path: str,
                               include_hidden: bool = True):
        """
        Detect duplicate files by content hash inside a selected folder.
        Scans recursively through nested child folders.

        Args:
            target_path: Root folder to scan
            include_hidden: Include hidden files and directories

        Returns:
            Summary dict with duplicate groups and original+duplicate paths
        """
        if not target_path:
            return {
                "status": "failed",
                "error": "target_path is required",
            }

        if not os.path.exists(target_path):
            return {
                "status": "failed",
                "error": f"Path not found: {target_path}",
            }

        if not os.path.isdir(target_path):
            return {
                "status": "failed",
                "error": f"Path is not a directory: {target_path}",
            }

        start_time = time.time()
        self._emit("duplicate_scan_started", {"path": target_path})

        try:
            scanner = EnhancedFileScanner(
                skip_patterns=set(self.scanner.skip_patterns),
                include_hidden=include_hidden,
            )

            scanned_records = scanner.scan(target_path)
            self.db.bulk_insert_files(scanned_records)

            file_records = [
                record for record in scanned_records
                if not record.is_directory and record.file_hash
                and not str(record.file_hash).startswith("error_")
            ]

            files_by_hash = {}
            for record in file_records:
                files_by_hash.setdefault(record.file_hash, []).append(record)

            groups = []
            duplicate_files_count = 0
            wasted_space_bytes = 0

            for file_hash, records in files_by_hash.items():
                if len(records) < 2:
                    continue

                sorted_records = sorted(
                    records,
                    key=lambda item: item.path.lower(),
                )

                original = sorted_records[0]
                duplicates = sorted_records[1:]

                duplicate_files_count += len(duplicates)
                wasted_space_bytes += (original.file_size
                                       or 0) * len(duplicates)

                groups.append({
                    "file_hash":
                    file_hash,
                    "file_size":
                    original.file_size or 0,
                    "total_files":
                    len(sorted_records),
                    "original":
                    self._serialize_duplicate_file(original),
                    "duplicates": [
                        self._serialize_duplicate_file(file_record)
                        for file_record in duplicates
                    ],
                    "all_files": [
                        self._serialize_duplicate_file(file_record)
                        for file_record in sorted_records
                    ],
                })

            groups.sort(key=lambda group: (
                -group["total_files"],
                -group["file_size"],
                group["original"]["path"],
            ))

            summary = {
                "status": "success",
                "path": target_path,
                "total_files_scanned": len(file_records),
                "duplicate_groups_count": len(groups),
                "duplicate_files_count": duplicate_files_count,
                "estimated_wasted_space_bytes": wasted_space_bytes,
                "scan_duration": time.time() - start_time,
                "groups": groups,
            }

            self._emit("duplicate_scan_complete", summary)
            return summary

        except Exception as e:
            error_msg = str(e)
            self._emit("duplicate_scan_failed", {"error": error_msg})
            return {
                "status": "failed",
                "error": error_msg,
            }

    # ============================================================================
    # Phase 2: Semantic Categorization
    # ============================================================================

    def categorize_files(self,
                         target_path: str = None,
                         min_confidence: float = 0.0,
                         ai_assist: bool = False,
                         ai_min_confidence: float = 0.75):
        """
        Phase 2: Categorize files using rule-based engine.
        
        Args:
            target_path: Specific path to categorize (default: all pending)
            min_confidence: Minimum confidence threshold
            ai_assist: Enable AI-assisted refinement for low-confidence results
            ai_min_confidence: Rule confidence threshold under which AI may refine
            
        Returns:
            Categorization summary dict
        """
        from app.services.categorizer import Categorizer
        from app.core.hash_utils import FileHasher

        start_time = time.time()
        self._emit("categorization_started", {"path": target_path})

        try:
            # Get pending files to categorize
            if target_path:
                # Categorize specific path
                from app.models.sql_models import FileRecord
                with self.db.SessionLocal() as session:
                    files = session.query(FileRecord).filter(
                        FileRecord.path.like(f"{target_path}%")).all()
            else:
                # Categorize all files without category
                from app.models.sql_models import FileRecord
                with self.db.SessionLocal() as session:
                    files = session.query(FileRecord).filter(
                        FileRecord.category_id.is_(None)).all()

            if not files:
                self._last_ai_assist_stats = {
                    "enabled": ai_assist,
                    "threshold": ai_min_confidence,
                    "total_results": 0,
                    "ai_checked": 0,
                    "ai_suggested": 0,
                    "ai_overrides": 0,
                    "ai_kept_rule": 0,
                    "ai_no_suggestion": 0,
                }
                self._emit("categorization_complete", {
                    "categorized": 0,
                    "duration": time.time() - start_time
                })
                return {
                    "status": "success",
                    "categorized": 0,
                    "total": 0,
                    "duration": time.time() - start_time
                }

            # Initialize categorizer
            categorizer = Categorizer()

            # Initialize default categories in database
            for cat_name, cat_def in categorizer.categories.items():
                self.db.get_or_create_category(name=cat_name,
                                               description=cat_def.description,
                                               color=cat_def.color)

            # Categorize files
            categorized_count = 0
            categorizations = categorizer.categorize_files(
                files, min_confidence)

            if ai_assist:
                from app.services.ai_categorizer import AICategorizer
                ai_categorizer = AICategorizer(self.ai)
                categorizations, ai_stats = ai_categorizer.refine_results_with_stats(
                    categorizations,
                    min_confidence_for_ai=ai_min_confidence,
                )
                self._last_ai_assist_stats = ai_stats
            else:
                self._last_ai_assist_stats = {
                    "enabled": False,
                    "threshold": ai_min_confidence,
                    "total_results": len(categorizations),
                    "ai_checked": 0,
                    "ai_suggested": 0,
                    "ai_overrides": 0,
                    "ai_kept_rule": 0,
                    "ai_no_suggestion": 0,
                }

            # Build category lookup once, then bulk-update for lower DB overhead.
            from app.models.sql_models import Category
            with self.db.SessionLocal() as session:
                categories = session.query(Category).all()
                category_id_by_name = {cat.name: cat.id for cat in categories}

            db_updates = []
            for result in categorizations:
                category_id = category_id_by_name.get(result["category"])
                if category_id is not None:
                    db_updates.append({
                        "file_id":
                        result["file_id"],
                        "category_id":
                        category_id,
                        "confidence":
                        result["confidence"],
                        "category_hash":
                        FileHasher.hash_string(result["category"]),
                    })
                    categorized_count += 1

                self._emit(
                    "categorization_progress", {
                        "categorized": categorized_count,
                        "total": len(files),
                        "current_file": result["path"],
                        "category": result["category"]
                    })

            if db_updates:
                self.db.bulk_update_categories(db_updates)

            elapsed = time.time() - start_time
            stats = self.db.get_categorization_statistics()

            summary = {
                "status": "success",
                "categorized": categorized_count,
                "total": len(files),
                "duration": elapsed,
                "statistics": stats,
                "ai_assist": self._last_ai_assist_stats,
            }

            self._emit("categorization_complete", summary)
            return summary

        except Exception as e:
            error_msg = str(e)
            self._emit("categorization_failed", {"error": error_msg})
            return {"status": "failed", "error": error_msg}

    def get_categorization_statistics(self):
        """Get categorization statistics."""
        return self.db.get_categorization_statistics()

    def get_ai_assist_statistics(self):
        """Get metrics from the latest AI-assisted categorization run."""
        return self._last_ai_assist_stats

    def get_files_by_category(self, category_id: int, limit: int = 1000):
        """Get files in a category."""
        files = self.db.get_files_by_category(category_id, limit)
        return [self._file_record_to_dict(file) for file in files]

    def list_categories(self):
        """List available categories."""
        from app.services.categorizer import Categorizer
        categorizer = Categorizer()
        return categorizer.list_categories()

    @staticmethod
    def _file_record_to_dict(file_record):
        """Convert ORM FileRecord into a JSON-safe dictionary."""
        objects = []
        colors = []
        if file_record.detected_objects:
            try:
                objects = json.loads(file_record.detected_objects)
            except Exception:
                objects = []
        if file_record.detected_colors:
            try:
                colors = json.loads(file_record.detected_colors)
            except Exception:
                colors = []

        return {
            "id":
            file_record.id,
            "path":
            file_record.path,
            "last_modified":
            file_record.last_modified,
            "file_hash":
            file_record.file_hash,
            "file_size":
            file_record.file_size,
            "file_type":
            file_record.file_type,
            "is_hidden":
            file_record.is_hidden,
            "is_symlink":
            file_record.is_symlink,
            "is_directory":
            file_record.is_directory,
            "depth":
            file_record.depth,
            "parent_path":
            file_record.parent_path,
            "mime_type":
            file_record.mime_type,
            "status":
            file_record.status,
            "error_message":
            file_record.error_message,
            "processed_at":
            file_record.processed_at.isoformat()
            if file_record.processed_at else None,
            "created_at":
            file_record.created_at.isoformat()
            if file_record.created_at else None,
            "scanned_at":
            file_record.scanned_at.isoformat()
            if file_record.scanned_at else None,
            "category_id":
            file_record.category_id,
            "category_confidence":
            file_record.category_confidence,
            "categorized_at":
            file_record.categorized_at.isoformat()
            if file_record.categorized_at else None,
            "category_hash":
            file_record.category_hash,
            "transformer_status":
            file_record.transformer_status,
            "transformer_processed_at":
            file_record.transformer_processed_at.isoformat()
            if file_record.transformer_processed_at else None,
            "transformer_error":
            file_record.transformer_error,
            "search_text":
            file_record.search_text,
            "detected_objects":
            objects,
            "detected_colors":
            colors,
            "face_count":
            file_record.face_count,
            "document_excerpt":
            file_record.document_excerpt,
        }

    @staticmethod
    def _serialize_duplicate_file(file_record):
        """Serialize duplicate detection file metadata."""
        return {
            "path": file_record.path,
            "file_size": file_record.file_size,
            "file_type": file_record.file_type,
            "mime_type": file_record.mime_type,
            "last_modified": file_record.last_modified,
            "depth": file_record.depth,
            "is_hidden": file_record.is_hidden,
            "is_symlink": file_record.is_symlink,
        }

    # ============================================================================
    # Legacy scanning (backward compatible)
    # ============================================================================

    def scan_files(self, target_path=None):
        """
        Scans the input directory (or target_path) and updates the database.
        This ensures we catch new files and modified files.
        Legacy method - uses enhanced scanner internally.
        """
        scan_dir = target_path if target_path else self.inp_dir
        print(f"Scanning {scan_dir}...")
        count = 0
        for root, _, files in os.walk(scan_dir):
            for file in files:
                file_path = os.path.join(root, file)
                try:
                    mtime = os.path.getmtime(file_path)
                    if self.db.upsert_file(file_path, mtime):
                        count += 1
                        self._emit("file_found", {"path": file_path})
                except OSError:
                    continue  # File might have been deleted or locked
        print(f"Scan complete. Found {count} files to process/update.")
        self._emit("scan_complete", {"count": count})

    def process_files(self, target_path=None):
        """
        Fetches pending files from DB and processes them.
        This handles the 'resume' functionality.
        """
        pending_files = self.db.get_pending_files(path_prefix=target_path)

        if not pending_files:
            print("No files to process.")
            return

        print(f"Processing {len(pending_files)} files...")

        for row in pending_files:
            file_path = row['path']

            # Double check file still exists
            if not os.path.exists(file_path):
                self.db.mark_failed(file_path, "File not found on disk")
                continue

            self.db.mark_processing(file_path)
            self._emit("processing_start", {"path": file_path})

            try:
                # --- AI PROCESSING LOGIC ---
                print(f"Processing: {file_path}")

                # 1. Get suggested path from AI
                suggested_path = self.ai.suggest_path(file_path)

                # 2. Construct new full path
                filename = os.path.basename(file_path)
                destination_dir = os.path.join(self.out_dir, suggested_path)
                destination_path = os.path.join(destination_dir, filename)

                # Handle duplicate filenames
                if os.path.exists(destination_path):
                    base, ext = os.path.splitext(filename)
                    timestamp = int(time.time())
                    destination_path = os.path.join(
                        destination_dir, f"{base}_{timestamp}{ext}")

                # 3. Create dir if not exists
                os.makedirs(destination_dir, exist_ok=True)

                # 4. Move file
                shutil.move(file_path, destination_path)

                # 5. Update DB
                self.db.mark_completed(file_path)
                self._emit("processing_complete", {
                    "path": file_path,
                    "new_path": destination_path
                })

            except Exception as e:
                print(f"Error processing {file_path}: {e}")
                self.db.mark_failed(file_path, str(e))
                self._emit("processing_failed", {
                    "path": file_path,
                    "error": str(e)
                })

    def run(self):
        self.scan_files()
        self.process_files()


if __name__ == "__main__":
    # Create dummy input folder for testing if it doesn't exist
    if not os.path.exists("input"):
        os.makedirs("input")

    app = Sortify()
    app.run()
