import ollama
import mimetypes
import os


class AIService:

    def __init__(self, model_vision="llava", model_text="llama3"):
        self.model_vision = model_vision
        self.model_text = model_text

    def suggest_path(self, file_path):
        # Ensure mimetypes is initialized
        if not mimetypes.inited:
            mimetypes.init()

        mime_type, _ = mimetypes.guess_type(file_path)

        if not mime_type:
            # Fallback for common extensions if mime guess fails
            if file_path.lower().endswith(('.png', '.jpg', '.jpeg', '.webp')):
                return self._analyze_image(file_path)
            if file_path.lower().endswith(
                ('.txt', '.md', '.py', '.js', '.json')):
                return self._analyze_text(file_path)
            return "Uncategorized"

        try:
            if mime_type.startswith("image"):
                return self._analyze_image(file_path)
            elif mime_type.startswith("text"):
                return self._analyze_text(file_path)
            else:
                return f"Others/{mime_type.split('/')[0]}"
        except Exception as e:
            print(f"AI Error: {e}")
            # Fallback if AI fails
            return "Errors"

    def _analyze_image(self, file_path):
        prompt = "You are a file organizer. Analyze this image and suggest a folder structure to save it. Return ONLY the folder path (e.g., 'Finance/Receipts' or 'Personal/Vacation'). Do not add any explanation, quotes, or markdown."

        try:
            response = ollama.chat(model=self.model_vision,
                                   messages=[{
                                       'role': 'user',
                                       'content': prompt,
                                       'images': [file_path]
                                   }])
            return self._clean_path(response['message']['content'])
        except Exception as e:
            print(f"Ollama Vision Error: {e}")
            raise e

    def _analyze_text(self, file_path):
        try:
            with open(file_path, 'r', errors='ignore') as f:
                content = f.read()[:2000]  # Read first 2k chars
        except Exception:
            return "Documents/Unreadable"

        prompt = f"You are a file organizer. Analyze the following text content and suggest a folder structure to save it. Return ONLY the folder path (e.g., 'Documents/Legal' or 'Notes/Ideas'). Do not add any explanation, quotes, or markdown. Content: {content}"

        try:
            response = ollama.chat(model=self.model_text,
                                   messages=[{
                                       'role': 'user',
                                       'content': prompt
                                   }])
            return self._clean_path(response['message']['content'])
        except Exception as e:
            print(f"Ollama Text Error: {e}")
            raise e

    def _clean_path(self, text):
        # Remove quotes, extra whitespace, or markdown code blocks if the model adds them
        text = text.strip().replace('"', '').replace("'", "").replace("`", "")
        # Ensure it doesn't start with /
        if text.startswith("/"):
            text = text[1:]
        # Fallback if model returns empty or weird string
        if not text or len(text) > 50:
            return "AI_Sorted"
        return text
