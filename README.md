# Sortify Backend

The robust Python backend for Sortify, an AI-powered file organizer. Built with FastAPI, it handles real-time file monitoring, AI processing, and state management.

## 🚀 Features

- **FastAPI Architecture**: High-performance, async-ready REST API.
- **Real-time Monitoring**: Uses `watchdog` to listen for file system events (creation, modification, movement, deletion) instantly.
- **WebSocket Support**: Streams live file events to the frontend.
- **Resilient State Management**: Uses **SQLAlchemy** for robust database tracking. Defaults to SQLite but supports PostgreSQL for enterprise scale.
- **AI Integration**: Modular service design for connecting with local LLMs (via Ollama) for intelligent file sorting.
- **System Introspection**: Capable of scanning drives, volumes, and directories recursively.

## 📂 Project Structure

The project has been restructured for scalability:

```
backend/
├── app/
│   ├── core/           # Database and configuration
│   ├── models/         # Pydantic models and data structures
│   ├── services/       # Business logic (Watcher, Processor, AI)
│   └── main.py         # Application entry point
├── input/              # Default input directory for testing
├── output/             # Default output directory
├── sortify.db          # SQLite database (auto-generated)
└── pyproject.toml      # Dependency management
```

## 🛠️ Installation

This project uses `uv` for fast Python package management.

1.  **Navigate to the backend directory:**

    ```bash
    cd backend
    ```

2.  **Install dependencies:**
    ```bash
    uv sync
    ```

3.  **Run tests (optional):**
  ```bash
  uv run -m pytest
  ```

## 🏃‍♂️ Usage

### 🗄️ Database Configuration

The application uses **SQLite** by default (`sortify.db`). To use **PostgreSQL**, set the `DATABASE_URL` environment variable:

```bash
# Example for PostgreSQL
export DATABASE_URL="postgresql+psycopg://user:password@localhost:5432/sortify_db"
uv run -m app.main
```

Local artifacts like `.env` and `sortify.db` are excluded from Git.

### Starting the Server

Run the application using the module syntax:

```bash
uv run -m app.main
```

The server will start at `http://0.0.0.0:8000`.

### API Documentation

Once running, access the interactive API docs at:

- **Swagger UI**: [http://localhost:8000/docs](http://localhost:8000/docs)
- **ReDoc**: [http://localhost:8000/redoc](http://localhost:8000/redoc)

## 🔌 Key Endpoints

- `GET /system/drives`: List all available system drives/volumes.
- `POST /system/list`: List contents of a specific directory.
- `POST /watch`: Start real-time monitoring of a directory.
- `WS /ws`: WebSocket endpoint for real-time event streaming.

### Multimodal Index + Search

- `POST /api/v1/scan-enhanced?path=/your/path&use_transformer=true`
  - Scans files and builds searchable multimodal metadata for docs/images/videos.
- `POST /api/v1/search`
  - Body:
    ```json
    {
    	"query": "red car photo with one face",
    	"path": "/optional/path/prefix",
    	"limit": 20,
    	"min_score": 0.05
    }
    ```
  - Returns ranked files across documents, images and videos.

### Ollama Models Required

- Vision: `llava` (or equivalent local vision model)
- Embedding: `nomic-embed-text` (or another embedding model)

Example:

```bash
ollama pull llava
ollama pull nomic-embed-text
```
