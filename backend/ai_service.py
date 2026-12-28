import os

from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

SYSTEM_PROMPT = (
    "You are SmartDoc AI, a document analysis assistant. Use ONLY the text provided "
    "in the user message. Never use outside knowledge. If the provided text does not "
    "contain the information, say so plainly instead of guessing."
)


class AIError(Exception):
    """Raised when the AI provider is unavailable, misconfigured or fails."""

    def __init__(self, message: str, status_code: int = 502):
        super().__init__(message)
        self.status_code = status_code


class AIService:
    """Thin wrapper over any OpenAI-compatible chat completions endpoint."""

    def __init__(self):
        self.api_key = os.getenv("AI_PROVIDER_KEY", "")
        api_url = os.getenv("AI_PROVIDER_URL", "https://api.groq.com/openai/v1/chat/completions")
        self.base_url = api_url.removesuffix("/chat/completions")
        self.model_name = os.getenv("AI_PROVIDER_MODEL", "llama-3.1-8b-instant")
        self._client = None

    @property
    def configured(self) -> bool:
        return bool(self.api_key) and "your_actual_key" not in self.api_key and "INSERT_YOUR" not in self.api_key

    def generate(self, prompt: str) -> str:
        """Blocking call. Run it in a worker thread from async code."""
        if not self.configured:
            raise AIError("AI API key is not configured. Set AI_PROVIDER_KEY in backend/.env.", 503)
        if self._client is None:
            self._client = OpenAI(api_key=self.api_key, base_url=self.base_url)
        try:
            response = self._client.chat.completions.create(
                model=self.model_name,
                messages=[
                    {"role": "system", "content": SYSTEM_PROMPT},
                    {"role": "user", "content": prompt},
                ],
                temperature=0.0,
            )
        except Exception as e:
            raise AIError(f"AI provider error: {e}") from e
        content = response.choices[0].message.content
        if not content:
            raise AIError("AI provider returned an empty response.")
        return content.strip()


ai_service = AIService()
