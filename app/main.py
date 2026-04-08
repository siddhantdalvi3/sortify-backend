from fastapi import FastAPI, BackgroundTasks, WebSocket, WebSocketDisconnect
from fastapi.middleware.cors import CORSMiddleware
from pydantic import BaseModel
from app.services.processor import Sortify
import uvicorn
import asyncio
import os
import platform

app = FastAPI(title="Sortify API", version="0.2.0")

# Allow CORS for frontend
app.add_middleware(
    CORSMiddleware,
    allow_origins=["http://localhost:3000"],  # Next.js default port
    allow_credentials=True,
    allow_methods=["*"],
    allow_headers=["*"],
)


# --- WebSocket Manager ---
class ConnectionManager:

    def __init__(self):
        self.active_connections: list[WebSocket] = []

    async def connect(self, websocket: WebSocket):
        await websocket.accept()
        self.active_connections.append(websocket)

    def disconnect(self, websocket: WebSocket):
        if websocket in self.active_connections:
            self.active_connections.remove(websocket)

    async def broadcast(self, message: dict):
        disconnected = []
        for connection in list(self.active_connections):
            try:
                await connection.send_json(message)
            except Exception:
                disconnected.append(connection)

        for connection in disconnected:
            self.disconnect(connection)


manager = ConnectionManager()


# --- Event Callback ---
def broadcast_event(event_type, data):
    """
    Callback function passed to Sortify.
    Since Sortify runs in a sync context (for now), we need to bridge to async.
    However, BackgroundTasks run in a thread pool, so we can't directly await.
    We'll use a helper to run the async broadcast.
    """
    # Get the current stats to send with every update
    stats = sortify.db.get_stats()

    message = {"type": event_type, "data": data, "stats": stats}

    # Fire-and-forget broadcast that works from both sync threads and active event loops.
    try:
        loop = asyncio.get_running_loop()
        loop.create_task(manager.broadcast(message))
    except RuntimeError:
        asyncio.run(manager.broadcast(message))


# Initialize Sortify engine with callback
sortify = Sortify(event_callback=broadcast_event)


@app.get("/")
def read_root():
    return {"message": "Sortify API is running"}


@app.get("/stats")
def get_stats():
    return sortify.db.get_stats()


class ScanRequest(BaseModel):
    path: str | None = None


class SearchRequest(BaseModel):
    query: str
    path: str | None = None
    limit: int = 30
    min_score: float = 0.05


class WatchRequest(BaseModel):
    path: str


class DuplicateScanRequest(BaseModel):
    path: str
    include_hidden: bool = True


@app.post("/watch")
def start_watch(req: WatchRequest):
    sortify.start_watching(req.path)
    return {"message": f"Started watching {req.path}"}


@app.post("/unwatch")
def stop_watch(req: WatchRequest):
    sortify.stop_watching(req.path)
    return {"message": f"Stopped watching {req.path}"}


@app.post("/scan")
def trigger_scan(background_tasks: BackgroundTasks, req: ScanRequest = None):
    path = req.path if req else None

    # Auto-watch the scanned path
    if path:
        sortify.start_watching(path)

    background_tasks.add_task(sortify.scan_files, path)
    return {
        "message": f"Scan started in background for {path or 'default input'}"
    }


@app.post("/process")
def trigger_process(background_tasks: BackgroundTasks,
                    req: ScanRequest = None):
    path = req.path if req else None
    background_tasks.add_task(sortify.process_files, path)
    return {
        "message":
        f"Processing started in background for {path or 'all pending'}"
    }


# ... existing imports ...


class PathRequest(BaseModel):
    path: str


@app.get("/system/drives")
def get_drives():
    drives = []
    system = platform.system()

    if system == "Windows":
        import string
        from ctypes import windll
        bitmask = windll.kernel32.GetLogicalDrives()
        for letter in string.ascii_uppercase:
            if bitmask & 1:
                drives.append({"name": f"{letter}:", "path": f"{letter}:\\"})
            bitmask >>= 1
    else:
        # macOS / Linux
        drives.append({"name": "Macintosh HD", "path": "/"})
        if os.path.exists("/Volumes"):
            for d in os.listdir("/Volumes"):
                if not d.startswith(".") and d != "Macintosh HD":
                    drives.append({
                        "name": d,
                        "path": os.path.join("/Volumes", d)
                    })

    return drives


@app.post("/system/list")
def list_directory(req: PathRequest):
    if not os.path.exists(req.path):
        return {"error": f"Path not found: {req.path}"}

    items = []
    try:
        with os.scandir(req.path) as it:
            for entry in it:
                if not entry.name.startswith("."):
                    # Skip the root volume link inside /Volumes to prevent recursion
                    # This handles the case where /Volumes/Macintosh HD -> /
                    if req.path == "/Volumes" and os.path.realpath(
                            entry.path) == "/":
                        continue

                    items.append({
                        "name": entry.name,
                        "path": entry.path,
                        "is_dir": entry.is_dir()
                    })
    except PermissionError:
        return {"error": "Permission denied"}
    except Exception as e:
        return {"error": str(e)}

    # Sort: Directories first, then files
    items.sort(key=lambda x: (not x['is_dir'], x['name'].lower()))
    return items


@app.get("/api/v1/system/schema-status")
def get_schema_status():
    """Return schema compatibility and auto-upgrade status."""
    try:
        return {
            "status": "success",
            "data": sortify.db.get_schema_upgrade_report()
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


# ============================================================================
# Phase 1: Enhanced File Scanning & Discovery Endpoints
# ============================================================================


@app.post("/api/v1/scan-enhanced")
def scan_enhanced(background_tasks: BackgroundTasks,
                  path: str | None = None,
                  include_hidden: bool = True,
                  use_transformer: bool = True):
    """
    Phase 1: Enhanced scan with full metadata collection.
    Scans all files (including hidden), calculates hashes, collects metadata.
    Runs in background and emits progress via WebSocket.
    
    Args:
        path: Directory to scan (default: input directory)
        include_hidden: Include hidden files/directories
        use_transformer: Run multimodal indexing for media/document search
    """
    background_tasks.add_task(sortify.scan_files_enhanced,
                              target_path=path,
                              include_hidden=include_hidden,
                              use_transformer=use_transformer)
    return {
        "message": "Enhanced scan started in background",
        "path": path or "default input directory",
        "include_hidden": include_hidden,
        "use_transformer": use_transformer,
    }


@app.post("/api/v1/search")
def semantic_search(req: SearchRequest):
    """
    Semantic search across images, videos and documents.
    Uses transformer-generated multimodal metadata and embeddings.
    """
    try:
        results = sortify.semantic_search(query=req.query,
                                          path_prefix=req.path,
                                          limit=req.limit,
                                          min_score=req.min_score)
        return {
            "status": "success",
            "query": req.query,
            "count": len(results),
            "results": results,
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/v1/scan-statistics")
def get_scan_stats():
    """
    Get detailed file scanning statistics from database.
    Includes: file counts, sizes, types, status distribution, etc.
    """
    try:
        stats = sortify.get_scan_statistics()
        return {"status": "success", "data": stats}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/v1/files/by-type/{file_type}")
def get_files_by_type(file_type: str, limit: int = 100):
    """
    Get all files of a specific type/extension.
    
    Args:
        file_type: File extension (e.g., 'py', 'jpg')
        limit: Maximum results (default: 100)
    """
    try:
        files = sortify.get_files_by_type(file_type, limit)
        return {
            "status": "success",
            "file_type": file_type,
            "count": len(files),
            "files": files
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/v1/files/duplicates/{file_hash}")
def find_duplicates(file_hash: str):
    """
    Find all files with the same hash (duplicates).
    Uses git-like content addressing.
    
    Args:
        file_hash: SHA256 hash to search for
    """
    try:
        duplicates = sortify.get_duplicate_files(file_hash)
        return {
            "status": "success",
            "file_hash": file_hash,
            "duplicate_count": len(duplicates),
            "files": duplicates
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/v1/files/duplicates/detect")
def detect_duplicates(req: DuplicateScanRequest):
    """
    Detect duplicate files by content in a selected folder recursively.

    Args:
        req.path: Folder path to scan
        req.include_hidden: Include hidden files/directories
    """
    try:
        result = sortify.detect_duplicate_files(
            target_path=req.path,
            include_hidden=req.include_hidden,
        )

        if result.get("status") == "failed":
            return {
                "status": "error",
                "message": result.get("error", "Duplicate detection failed"),
            }

        return result
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.post("/api/v1/files/rescan")
def rescan_directory(background_tasks: BackgroundTasks, path: str):
    """
    Rescan a specific directory for changes.
    Updates hash and metadata for changed files.
    
    Args:
        path: Directory to rescan
    """
    if not os.path.exists(path):
        return {"status": "error", "message": f"Path not found: {path}"}

    background_tasks.add_task(sortify.scan_files_enhanced,
                              target_path=path,
                              include_hidden=True)

    return {"message": f"Rescan started for {path}", "status": "queued"}


# ============================================================================
# Phase 2: Semantic Categorization Endpoints
# ============================================================================


@app.post("/api/v1/categorize")
def start_categorization(background_tasks: BackgroundTasks,
                         path: str | None = None,
                         ai_assist: bool = False,
                         ai_min_confidence: float = 0.75):
    """
    Phase 2: Start semantic file categorization.
    Applies rule-based engine to categorize files.
    
    Args:
        path: Specific path to categorize (optional)
        ai_assist: Enable AI-assisted refinement for low-confidence results
        ai_min_confidence: Rule confidence threshold under which AI may refine
    """
    background_tasks.add_task(sortify.categorize_files,
                              target_path=path,
                              min_confidence=0.0,
                              ai_assist=ai_assist,
                              ai_min_confidence=ai_min_confidence)

    return {
        "message": "Categorization started in background",
        "path": path or "all uncategorized files",
        "ai_assist": ai_assist,
        "ai_min_confidence": ai_min_confidence,
        "status": "queued"
    }


@app.get("/api/v1/categories")
def list_categories():
    """
    Get list of all available categories with rules.
    
    Returns:
        List of category definitions
    """
    try:
        categories = sortify.list_categories()
        return {
            "status": "success",
            "total": len(categories),
            "categories": categories
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/v1/category-statistics")
def get_category_statistics():
    """
    Get categorization statistics.
    
    Returns:
        Statistics about categorized files
    """
    try:
        stats = sortify.get_categorization_statistics()
        return {"status": "success", "data": stats}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/v1/phase3/ai-statistics")
def get_ai_statistics():
    """Get metrics from the latest AI-assisted categorization run."""
    try:
        stats = sortify.get_ai_assist_statistics()
        return {"status": "success", "data": stats}
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.get("/api/v1/files/by-category/{category_id}")
def get_files_by_category(category_id: int, limit: int = 100):
    """
    Get all files in a specific category.
    
    Args:
        category_id: Category ID
        limit: Maximum results (default: 100)
    """
    try:
        files = sortify.get_files_by_category(category_id, limit)
        return {
            "status": "success",
            "category_id": category_id,
            "count": len(files),
            "files": files
        }
    except Exception as e:
        return {"status": "error", "message": str(e)}


@app.websocket("/ws")
async def websocket_endpoint(websocket: WebSocket):
    await manager.connect(websocket)
    try:
        while True:
            # Keep connection alive
            await websocket.receive_text()
    except WebSocketDisconnect:
        manager.disconnect(websocket)


if __name__ == "__main__":
    uvicorn.run("app.main:app", host="0.0.0.0", port=8000, reload=True)
