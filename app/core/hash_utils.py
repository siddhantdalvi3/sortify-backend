"""
Hash utilities for file integrity and git-like content addressing.
"""

import hashlib
import os
from pathlib import Path


class FileHasher:
    """Calculates and manages file hashes for integrity tracking."""

    CHUNK_SIZE = 8192  # 8KB chunks for memory efficiency
    ALGORITHM = "sha256"

    @staticmethod
    def calculate_hash(file_path: str) -> str:
        """
        Calculate SHA256 hash of a file.
        Uses streaming to handle large files efficiently.
        
        Args:
            file_path: Path to the file
            
        Returns:
            Hex string of SHA256 hash
        """
        try:
            hasher = hashlib.sha256()

            # Handle regular files
            if os.path.isfile(file_path):
                with open(file_path, "rb") as f:
                    while True:
                        chunk = f.read(FileHasher.CHUNK_SIZE)
                        if not chunk:
                            break
                        hasher.update(chunk)

            # Handle directories (hash their metadata)
            elif os.path.isdir(file_path):
                dir_hash = FileHasher._hash_directory(file_path)
                return dir_hash
            else:
                # Special files (symlinks, device files, etc.)
                stat_info = os.lstat(file_path)
                hasher.update(str(stat_info).encode())

            return hasher.hexdigest()
        except Exception as e:
            # Return error indicator as hash
            return f"error_{str(e)[:32]}"

    @staticmethod
    def _hash_directory(dir_path: str) -> str:
        """
        Hash a directory based on its contents and structure.
        
        Args:
            dir_path: Path to directory
            
        Returns:
            Hex string of SHA256 hash
        """
        hasher = hashlib.sha256()

        try:
            for root, dirs, files in os.walk(dir_path):
                # Sort for consistent ordering
                dirs.sort()
                files.sort()

                for file in files:
                    file_path = os.path.join(root, file)

                    # Hash relative path
                    rel_path = os.path.relpath(file_path, dir_path)
                    hasher.update(rel_path.encode("utf-8"))

                    # Hash file metadata (size, mtime)
                    try:
                        stat = os.stat(file_path)
                        hasher.update(
                            f"{stat.st_size}_{stat.st_mtime}".encode())
                    except OSError:
                        pass
        except Exception as e:
            hasher.update(f"error_{str(e)}".encode())

        return hasher.hexdigest()

    @staticmethod
    def hash_string(content: str) -> str:
        """
        Hash a string value.
        
        Args:
            content: String to hash
            
        Returns:
            Hex string of SHA256 hash
        """
        return hashlib.sha256(content.encode()).hexdigest()


def get_file_hash(file_path: str) -> str:
    """Convenience function to get file hash."""
    return FileHasher.calculate_hash(file_path)
