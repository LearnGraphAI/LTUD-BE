import logging
import requests

logger = logging.getLogger(__name__)


class AiServiceError(Exception):
    def __init__(self, message, code="AI_SERVICE_ERROR", status_code=502, errors=None):
        super().__init__(message)
        self.code = code
        self.status_code = status_code
        self.errors = errors


class AiService:
    @staticmethod
    def _headers(api_key):
        if not api_key:
            raise AiServiceError("AI service is not configured", "SERVICE_UNAVAILABLE", 503)
        return {"X-Internal-Key": api_key}

    @staticmethod
    def _base_url(config):
        url = (config.get("AI_SERVICE_URL") or "").strip().rstrip("/")
        if not url:
            raise AiServiceError("AI service URL is not configured", "SERVICE_UNAVAILABLE", 503)
        return url

    @staticmethod
    def _handle_upstream_response(resp):
        try:
            body = resp.json()
        except ValueError as exc:
            raise AiServiceError("Invalid response from AI service", "AI_SERVICE_ERROR", 502) from exc

        if not isinstance(body, dict):
            raise AiServiceError("Invalid response from AI service", "AI_SERVICE_ERROR", 502)

        if not 200 <= resp.status_code < 300 or body.get("success") is not True:
            # Never forward upstream exception text, payloads or signed URLs to clients.
            code = body.get("code")
            public_errors = {
                (400, "BAD_REQUEST"): "Unable to read the uploaded file",
                (413, "IMAGE_TOO_LARGE"): "Image exceeds the supported size",
                (413, "FILE_TOO_LARGE"): "File exceeds the supported size",
                (422, "VALIDATION_ERROR"): "AI input validation failed",
                (422, "UNREADABLE_DOCUMENT"): "Document is unreadable",
                (503, "SERVICE_UNAVAILABLE"): "AI service is unavailable",
                (503, "AI_SERVICE_ERROR"): "AI service is unavailable",
                (504, "AI_SERVICE_TIMEOUT"): "AI service timed out",
            }
            message = public_errors.get((resp.status_code, code)) if isinstance(code, str) else None
            if message:
                errors = {"_schema": [message]} if code == "VALIDATION_ERROR" else None
                raise AiServiceError(message, code, resp.status_code, errors)
            raise AiServiceError("AI service request failed")

        return body.get("data")

    @classmethod
    def _post_json(cls, config, path, payload, timeout_seconds):
        base_url = cls._base_url(config)
        headers = cls._headers(config.get("AI_INTERNAL_API_KEY") or "")
        headers["Content-Type"] = "application/json"

        try:
            resp = requests.post(
                f"{base_url}{path}",
                headers=headers,
                json=payload,
                timeout=timeout_seconds,
                allow_redirects=False,
            )
        except requests.Timeout as exc:
            raise AiServiceError("AI service timed out", "AI_SERVICE_TIMEOUT", 504) from exc
        except requests.ConnectionError as exc:
            raise AiServiceError("AI service is unavailable", "SERVICE_UNAVAILABLE", 503) from exc
        except requests.RequestException as exc:
            logger.error("AI proxy request failed: %s", type(exc).__name__)
            raise AiServiceError("Failed to communicate with AI service", "AI_SERVICE_ERROR", 502) from exc

        return cls._handle_upstream_response(resp)

    @classmethod
    def tutor_chat(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/tutor/chat", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def generate_flashcards(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/generate-flashcards", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def generate_micro_session(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/generate-micro-session", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def analyze_mistake(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/analyze-mistake", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def generate_probes(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/generate-probe-question", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def generate_quiz(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/generate-diagnostic-quiz", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def evaluate_answer(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/evaluate-answer", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def assess_mastery(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/assess-mastery", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def extract_graph(cls, config, payload):
        timeout = int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90))
        return cls._post_json(config, "/internal/v1/extract-graph", payload, timeout)

    @classmethod
    def extract_graph_pdf(cls, config, payload):
        timeout = int(config.get("AI_PDF_TIMEOUT_SECONDS", 180))
        return cls._post_json(config, "/internal/v1/extract-graph-pdf", payload, timeout)

    @classmethod
    def summarize_document(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/summarize-document", payload,
                              int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)))

    @classmethod
    def summarize_subject(cls, config: dict, payload: dict) -> dict:
        return cls._post_json(config, "/internal/v1/summarize-subject", payload,
                              int(config.get("AI_PDF_TIMEOUT_SECONDS", 180)))

    @classmethod
    def merge_summaries(cls, config: dict, payload: dict) -> dict:
        timeout = min(int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)), 20)
        return cls._post_json(config, "/internal/v1/merge-concept-summaries", payload, timeout)

    @classmethod
    def layout_graph(cls, config, payload):
        timeout = min(int(config.get("AI_SERVICE_TIMEOUT_SECONDS", 90)), 30)
        return cls._post_json(config, "/internal/v1/layout-graph", payload, timeout)
