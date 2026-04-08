import json
import os
import tempfile
from dataclasses import dataclass
from typing import Any

import mimetypes
import ollama


@dataclass
class TransformerFeatures:
    search_text: str
    document_excerpt: str | None
    detected_objects: list[str]
    detected_colors: list[str]
    face_count: int
    embedding: list[float] | None


class MultimodalTransformer:
    """
    Builds searchable multimodal metadata for files.

    Strategy:
    - Text/doc/code: extract text snippet and embed it.
    - Image: vision model extracts objects/colors/faces, then embed summary.
    - Video: sample frames (if OpenCV available), run image analysis on frames.
    - Fallback: filename/path-based text for searchable indexing.
    """

    def __init__(
        self,
        vision_model: str = "llava",
        embedding_model: str = "nomic-embed-text",
    ):
        self.vision_model = vision_model
        self.embedding_model = embedding_model

    def process_file(self,
                     file_path: str,
                     mime_type: str | None = None) -> TransformerFeatures:
        mime = mime_type or mimetypes.guess_type(
            file_path)[0] or "application/octet-stream"

        if mime.startswith("image/"):
            return self._process_image(file_path)
        if mime.startswith("video/"):
            return self._process_video(file_path)
        return self._process_document(file_path, mime)

    def rank_candidates(
        self,
        query: str,
        candidates: list[dict[str, Any]],
        limit: int = 30,
        min_score: float = 0.05,
    ) -> list[dict[str, Any]]:
        query_embedding = self._embed_text(query)

        ranked: list[dict[str, Any]] = []
        for item in candidates:
            score = self._score_item(query, query_embedding, item)
            if score >= min_score:
                enriched = dict(item)
                enriched["score"] = score
                ranked.append(enriched)

        ranked.sort(key=lambda x: x["score"], reverse=True)
        return ranked[:limit]

    def _process_document(self, file_path: str,
                          mime: str) -> TransformerFeatures:
        text = self._extract_document_text(file_path)
        excerpt = text[:2000] if text else ""

        if not excerpt:
            excerpt = f"filename: {os.path.basename(file_path)} path: {file_path}"

        search_text = f"{os.path.basename(file_path)}\n{file_path}\n{excerpt}".strip(
        )
        embedding = self._embed_text(search_text)

        return TransformerFeatures(
            search_text=search_text,
            document_excerpt=excerpt,
            detected_objects=[],
            detected_colors=[],
            face_count=0,
            embedding=embedding,
        )

    def _process_image(self, file_path: str) -> TransformerFeatures:
        analysis = self._analyze_image_with_vision(file_path)
        objects = analysis.get("objects", [])
        colors = analysis.get("colors", [])
        face_count = int(analysis.get("face_count", 0) or 0)
        scene = analysis.get("scene", "")

        search_text = (f"{os.path.basename(file_path)}\n"
                       f"path: {file_path}\n"
                       f"scene: {scene}\n"
                       f"objects: {' '.join(objects)}\n"
                       f"colors: {' '.join(colors)}\n"
                       f"faces: {face_count}")

        return TransformerFeatures(
            search_text=search_text,
            document_excerpt=scene[:500] if scene else None,
            detected_objects=objects,
            detected_colors=colors,
            face_count=face_count,
            embedding=self._embed_text(search_text),
        )

    def _process_video(self, file_path: str) -> TransformerFeatures:
        frame_paths = self._extract_video_frames(file_path)
        if not frame_paths:
            fallback_text = f"video file {os.path.basename(file_path)} at {file_path}"
            return TransformerFeatures(
                search_text=fallback_text,
                document_excerpt=None,
                detected_objects=[],
                detected_colors=[],
                face_count=0,
                embedding=self._embed_text(fallback_text),
            )

        aggregated_objects: set[str] = set()
        aggregated_colors: set[str] = set()
        face_count = 0
        scene_descriptions: list[str] = []

        try:
            for frame_path in frame_paths:
                analysis = self._analyze_image_with_vision(frame_path)
                aggregated_objects.update(analysis.get("objects", []))
                aggregated_colors.update(analysis.get("colors", []))
                face_count = max(face_count,
                                 int(analysis.get("face_count", 0) or 0))
                scene = analysis.get("scene", "")
                if scene:
                    scene_descriptions.append(scene)
        finally:
            for frame_path in frame_paths:
                try:
                    os.remove(frame_path)
                except OSError:
                    pass

        scenes = " ".join(scene_descriptions[:3])
        objects = sorted(aggregated_objects)
        colors = sorted(aggregated_colors)

        search_text = (f"video {os.path.basename(file_path)}\n"
                       f"path: {file_path}\n"
                       f"scenes: {scenes}\n"
                       f"objects: {' '.join(objects)}\n"
                       f"colors: {' '.join(colors)}\n"
                       f"faces: {face_count}")

        return TransformerFeatures(
            search_text=search_text,
            document_excerpt=scenes[:500] if scenes else None,
            detected_objects=objects,
            detected_colors=colors,
            face_count=face_count,
            embedding=self._embed_text(search_text),
        )

    def _analyze_image_with_vision(self, image_path: str) -> dict[str, Any]:
        prompt = (
            "Analyze this image and return STRICT JSON with keys: "
            "scene (string), objects (array of strings), colors (array of strings), "
            "face_count (integer). No markdown, no extra text.")
        try:
            response = ollama.chat(
                model=self.vision_model,
                messages=[{
                    "role": "user",
                    "content": prompt,
                    "images": [image_path]
                }],
            )
            content = response["message"]["content"]
            return self._parse_json_response(content)
        except Exception:
            return {"scene": "", "objects": [], "colors": [], "face_count": 0}

    def _extract_document_text(self, file_path: str) -> str:
        lower = file_path.lower()

        if lower.endswith((
                ".txt",
                ".md",
                ".py",
                ".js",
                ".ts",
                ".tsx",
                ".jsx",
                ".json",
                ".yaml",
                ".yml",
                ".toml",
                ".csv",
                ".log",
                ".ini",
                ".xml",
                ".html",
                ".css",
        )):
            return self._safe_text_read(file_path)

        if lower.endswith(".pdf"):
            try:
                from pypdf import PdfReader

                reader = PdfReader(file_path)
                pages = []
                for page in reader.pages[:5]:
                    pages.append(page.extract_text() or "")
                return "\n".join(pages)
            except Exception:
                return ""

        if lower.endswith(".docx"):
            try:
                from docx import Document

                doc = Document(file_path)
                lines = [p.text for p in doc.paragraphs[:200]]
                return "\n".join(lines)
            except Exception:
                return ""

        return ""

    def _safe_text_read(self, file_path: str, limit: int = 8000) -> str:
        try:
            with open(file_path, "r", errors="ignore") as f:
                return f.read(limit)
        except Exception:
            return ""

    def _extract_video_frames(self,
                              file_path: str,
                              max_frames: int = 3) -> list[str]:
        try:
            import cv2
        except Exception:
            return []

        cap = cv2.VideoCapture(file_path)
        if not cap.isOpened():
            return []

        frame_count = int(cap.get(cv2.CAP_PROP_FRAME_COUNT) or 0)
        fps = int(cap.get(cv2.CAP_PROP_FPS) or 0)

        if frame_count <= 0:
            cap.release()
            return []

        indices: list[int]
        if fps > 0:
            step = max(fps * 2, 1)
            indices = [
                min(i * step, frame_count - 1) for i in range(max_frames)
            ]
        else:
            step = max(frame_count // max_frames, 1)
            indices = [
                min(i * step, frame_count - 1) for i in range(max_frames)
            ]

        output: list[str] = []
        for idx in indices:
            cap.set(cv2.CAP_PROP_POS_FRAMES, idx)
            ok, frame = cap.read()
            if not ok:
                continue
            fd, frame_path = tempfile.mkstemp(prefix="sortify_frame_",
                                              suffix=".jpg")
            os.close(fd)
            cv2.imwrite(frame_path, frame)
            output.append(frame_path)

        cap.release()
        return output

    def _embed_text(self, text: str) -> list[float] | None:
        if not text.strip():
            return None

        try:
            response = ollama.embed(model=self.embedding_model, input=text)
            embeddings = response.get("embeddings") or []
            return embeddings[0] if embeddings else None
        except Exception:
            pass

        try:
            response = ollama.embeddings(model=self.embedding_model,
                                         prompt=text)
            return response.get("embedding")
        except Exception:
            return None

    def _parse_json_response(self, content: str) -> dict[str, Any]:
        raw = content.strip()
        if "```" in raw:
            raw = raw.replace("```json", "").replace("```", "").strip()

        try:
            parsed = json.loads(raw)
            return {
                "scene": str(parsed.get("scene", "")),
                "objects":
                [str(x).lower() for x in parsed.get("objects", [])[:20]],
                "colors":
                [str(x).lower() for x in parsed.get("colors", [])[:20]],
                "face_count": int(parsed.get("face_count", 0) or 0),
            }
        except Exception:
            return {"scene": "", "objects": [], "colors": [], "face_count": 0}

    def _score_item(
        self,
        query: str,
        query_embedding: list[float] | None,
        item: dict[str, Any],
    ) -> float:
        text = (item.get("search_text") or "").lower()
        keyword_score = self._keyword_score(query.lower(), text)

        emb_json = item.get("embedding_json")
        embedding_score = 0.0
        if query_embedding and emb_json:
            try:
                file_embedding = json.loads(emb_json)
                embedding_score = self._cosine_similarity(
                    query_embedding, file_embedding)
            except Exception:
                embedding_score = 0.0

        if query_embedding is None:
            return keyword_score

        return 0.75 * embedding_score + 0.25 * keyword_score

    def _keyword_score(self, query: str, text: str) -> float:
        if not query or not text:
            return 0.0
        terms = [t for t in query.split() if t]
        if not terms:
            return 0.0

        matches = sum(1 for t in terms if t in text)
        return matches / len(terms)

    def _cosine_similarity(self, a: list[float], b: list[float]) -> float:
        if not a or not b or len(a) != len(b):
            return 0.0

        dot = sum(x * y for x, y in zip(a, b))
        norm_a = sum(x * x for x in a)**0.5
        norm_b = sum(y * y for y in b)**0.5
        if norm_a == 0 or norm_b == 0:
            return 0.0
        return dot / (norm_a * norm_b)
