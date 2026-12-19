from flask import current_app
from flask_sqlalchemy import SQLAlchemy
from flask_migrate import Migrate
from flask_jwt_extended import JWTManager
from flasgger import Swagger
from redis import Redis


class RedisExtension:
    """Flask extension managing a lazily connected Redis client per app instance."""

    def init_app(self, app):
        custom_client = app.config.get("REDIS_CLIENT")
        if custom_client is not None:
            app.extensions["redis"] = custom_client
            return custom_client

        socket_timeout = float(app.config.get("REDIS_SOCKET_TIMEOUT_SECONDS", 5))
        socket_connect_timeout = float(app.config.get("REDIS_SOCKET_CONNECT_TIMEOUT_SECONDS", 5))
        redis_url = str(app.config.get("REDIS_URL") or "").strip()

        if redis_url:
            client = Redis.from_url(
                redis_url,
                decode_responses=True,
                socket_timeout=socket_timeout,
                socket_connect_timeout=socket_connect_timeout,
            )
        else:
            client = Redis(
                host=str(app.config.get("REDIS_HOST", "127.0.0.1")).strip() or "127.0.0.1",
                port=int(app.config.get("REDIS_PORT", 6379)),
                db=int(app.config.get("REDIS_DB", 0)),
                password=app.config.get("REDIS_PASSWORD") or None,
                decode_responses=True,
                socket_timeout=socket_timeout,
                socket_connect_timeout=socket_connect_timeout,
            )

        app.extensions["redis"] = client
        return client

    @property
    def client(self):
        client = current_app.extensions.get("redis")
        if client is None:
            raise RuntimeError("Redis extension is not initialized for this Flask application.")
        return client


db = SQLAlchemy()
migrate = Migrate()
jwt = JWTManager()
redis_client = RedisExtension()
swagger = Swagger(template={
    "securityDefinitions": {"Bearer": {"type": "apiKey", "name": "Authorization", "in": "header", "description": "Bearer <JWT>"}},
    "definitions": {
        "DocumentSummary": {"type": "object", "x-nullable": True,
            "required": ["overview", "key_points", "important_formulas", "key_takeaways"],
            "properties": {
                "overview": {"type": "string", "example": "BFS visits vertices by level."},
                "key_points": {"type": "array", "items": {"type": "string"}},
                "important_formulas": {"type": "array", "items": {"type": "object",
                    "required": ["name", "latex"], "properties": {"name": {"type": "string"}, "latex": {"type": "string"}}}},
                "key_takeaways": {"type": "array", "items": {"type": "string"}},
            }},
        "SubjectSummary": {"type": "object", "properties": {
            "overview": {"type": "string"},
            "topics": {"type": "array", "items": {"type": "object", "properties": {
                "title": {"type": "string"}, "concepts": {"type": "array", "items": {"type": "string"}},
            }}},
            "key_takeaways": {"type": "array", "items": {"type": "string"}},
            "source_document_ids": {"type": "array", "items": {"type": "integer"}, "example": [101, 102]},
        }},
        "UserPreviewListEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "required": ["total", "previews"], "properties": {
                "total": {"type": "integer", "minimum": 0, "example": 1},
                "previews": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "integer", "example": 42},
                    "subject_id": {"type": "integer", "example": 7},
                    "subject_name": {"type": "string", "example": "Calculus"},
                    "title": {"type": "string", "example": "Integrals"},
                    "mime_type": {"type": "string", "example": "application/pdf"},
                    "status": {"type": "string", "enum": ["PREVIEW"]},
                    "expires_at": {"$ref": "#/definitions/UtcTimestamp"},
                    "created_at": {"$ref": "#/definitions/UtcTimestamp"},
                }}},
            }},
        }}]},
        "PreviewListEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "previews": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "integer"}, "subject_id": {"type": "integer"}, "title": {"type": "string"},
                    "status": {"type": "string", "enum": ["PREVIEW"]},
                    "expires_at": {"$ref": "#/definitions/UtcTimestamp"},
                    "created_at": {"$ref": "#/definitions/UtcTimestamp"},
                }}},
            }},
        }}]},
        "ExtractionEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "status": {"type": "string", "enum": ["PREVIEW"]},
                "subject_id": {"type": "integer"}, "document_title": {"type": "string"},
                "expires_at": {"$ref": "#/definitions/UtcTimestamp"}, "file_url": {"type": "string"},
                "total_pages": {"type": "integer"}, "pages_processed": {"type": "integer"},
                "ocr_engines_used": {"type": "array", "items": {"type": "string"}},
                "vision_fallback_pages": {"type": "array", "items": {"type": "integer"}},
                "ocr_engine_used": {"type": "string"}, "used_vision_fallback": {"type": "boolean"},
                "scan_id": {"type": "integer"}, "document_summary": {"$ref": "#/definitions/DocumentSummary"},
                "extracted_markdown": {"type": "string"}, "warnings": {"type": "array", "items": {"type": "string"}},
                "nodes": {"type": "array", "items": {"type": "object"}},
                "edges": {"type": "array", "items": {"type": "object"}},
            }},
        }}]},
        "DocumentSummaryEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "scan_id": {"type": "integer"}, "cached": {"type": "boolean"},
                "document_summary": {"$ref": "#/definitions/DocumentSummary"},
            }},
        }}]},
        "SubjectSummaryEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "subject_id": {"type": "integer"}, "cached": {"type": "boolean"},
                "summary_updated_at": {"$ref": "#/definitions/UtcTimestamp"},
                "subject_summary": {"$ref": "#/definitions/SubjectSummary"},
            }},
        }}]},
        "UtcTimestamp": {"type": "string", "format": "date-time", "description": "ISO 8601 UTC with millisecond precision and Z suffix", "example": "2023-11-14T22:13:20.000Z"},
        "Subject": {"type": "object", "required": ["id", "user_id", "name", "code", "description", "color_hex", "coverage_percent", "document_count", "gap_count", "created_at", "updated_at"], "properties": {
            "id": {"type": "integer"}, "user_id": {"type": "string"}, "name": {"type": "string"},
            "code": {"type": "string", "x-nullable": True}, "description": {"type": "string", "x-nullable": True},
            "color_hex": {"type": "string"}, "coverage_percent": {"type": "integer"},
            "document_count": {"type": "integer"}, "gap_count": {"type": "integer"},
            "created_at": {"$ref": "#/definitions/UtcTimestamp"},
            "updated_at": {"$ref": "#/definitions/UtcTimestamp"},
        }},
        "Flashcard": {"type": "object", "required": ["id", "user_id", "subject_id", "node_id", "front", "back", "difficulty", "is_suspended", "repetitions", "interval_days", "ease_factor", "lapses", "last_reviewed_at", "next_review_at", "created_at", "updated_at"], "properties": {
            "id": {"type": "integer"}, "user_id": {"type": "string"}, "subject_id": {"type": "integer"},
            "node_id": {"type": "integer", "x-nullable": True}, "front": {"type": "string"}, "back": {"type": "string"},
            "difficulty": {"type": "integer"}, "is_suspended": {"type": "boolean"},
            "repetitions": {"type": "integer"}, "interval_days": {"type": "integer"},
            "ease_factor": {"type": "number"}, "lapses": {"type": "integer"},
            "last_reviewed_at": {"type": "string", "format": "date-time", "x-nullable": True, "description": "ISO 8601 UTC with milliseconds and Z, or null"},
            "next_review_at": {"$ref": "#/definitions/UtcTimestamp"},
            "created_at": {"$ref": "#/definitions/UtcTimestamp"},
            "updated_at": {"$ref": "#/definitions/UtcTimestamp"},
        }},
        "GraphEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "subject": {"$ref": "#/definitions/Subject"},
                "scan": {"type": "object", "properties": {
                    "id": {"type": "integer"}, "document_summary": {"$ref": "#/definitions/DocumentSummary"},
                }},
                "warnings": {"type": "array", "items": {"type": "string"}},
                "nodes": {"type": "array", "items": {"type": "object", "properties": {
                    "id": {"type": "integer"}, "canonical_key": {"type": "string"},
                    "document_id": {"type": "integer", "x-nullable": True, "description": "Primary scan"},
                    "document_ids": {"type": "array", "items": {"type": "integer"}, "example": [101, 102]},
                    "summary": {"type": "string", "description": "Combined concept summary"},
                    "formula_latex": {"type": "string", "x-nullable": True},
                }}},
                "edges": {"type": "array", "items": {"type": "object"}},
            }},
        }}]},
        "ScanDetailEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "status": {"type": "string", "enum": ["PENDING", "PROCESSING", "PREVIEW", "COMPLETED", "FAILED"]},
                "expires_at": {"type": "string", "format": "date-time", "x-nullable": True},
                "confirmed_at": {"type": "string", "format": "date-time", "x-nullable": True},
                "id": {"type": "integer"}, "extracted_markdown": {"type": "string", "x-nullable": True},
                "document_summary": {"$ref": "#/definitions/DocumentSummary"},
                "file_url": {"type": "string", "x-nullable": True},
                "concepts": {"type": "array", "items": {"type": "object", "properties": {
                    "node_id": {"type": "integer"}, "source_summary": {"type": "string"},
                    "source_formula_latex": {"type": "string", "x-nullable": True},
                    "created_at": {"$ref": "#/definitions/UtcTimestamp"},
                }}},
            }},
        }}]},
        "SubjectEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"$ref": "#/definitions/Subject"},
        }}]},
        "SubjectListEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "array", "items": {"$ref": "#/definitions/Subject"}},
        }}]},
        "FlashcardEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"$ref": "#/definitions/Flashcard"},
        }}]},
        "FlashcardListEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "array", "items": {"$ref": "#/definitions/Flashcard"}},
        }}]},
        "SearchDocument": {"type": "object", "required": ["id", "subject_id", "subject_name", "title", "status", "created_at"], "properties": {
            "id": {"type": "integer"}, "subject_id": {"type": "integer"}, "subject_name": {"type": "string"},
            "title": {"type": "string"}, "status": {"type": "string"},
            "created_at": {"$ref": "#/definitions/UtcTimestamp"},
        }},
        "SearchEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "required": ["query", "subjects", "documents", "concepts"], "properties": {
                "query": {"type": "string"}, "subjects": {"type": "array", "items": {"type": "object"}},
                "documents": {"type": "array", "items": {"$ref": "#/definitions/SearchDocument"}},
                "concepts": {"type": "array", "items": {"type": "object"}},
            }},
        }}]},
        "ReviewSubmitEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "object", "properties": {
                "flashcard": {"$ref": "#/definitions/Flashcard"},
                "review": {"type": "object", "properties": {
                    "quality": {"type": "integer"}, "previous_interval_days": {"type": "integer"},
                    "next_review_at": {"$ref": "#/definitions/UtcTimestamp"},
                    "new_interval_days": {"type": "integer"},
                    "ease_factor": {"type": "number"}, "repetitions": {"type": "integer"},
                }},
            }},
        }}]},
        "ChallengeRequest": {"type": "object", "required": ["challenge_id"], "properties": {"challenge_id": {"type": "string"}}},
        "OtpVerification": {"type": "object", "required": ["challenge_id", "otp"], "properties": {"challenge_id": {"type": "string"}, "otp": {"type": "string", "pattern": "^[0-9]{6}$"}}},
        "Envelope": {
            "type": "object",
            "required": ["success", "code", "message", "data", "errors", "meta"],
            "properties": {
                "success": {"type": "boolean"},
                "code": {"type": "string"},
                "message": {"type": "string"},
                "data": {"description": "Object, array, or null; see the operation's response schema", "x-nullable": True},
                "errors": {"type": "object", "x-nullable": True},
                "meta": {"type": "object", "x-nullable": True},
            },
        },
        "SafeUser": {
            "type": "object",
            "required": ["id", "full_name", "email", "avatar_url", "university", "major", "auth_provider", "created_at"],
            "properties": {
                "id": {"type": "string"},
                "full_name": {"type": "string"},
                "email": {"type": "string", "x-nullable": True},
                "avatar_url": {"type": "string", "x-nullable": True},
                "university": {"type": "string", "x-nullable": True},
                "major": {"type": "string", "x-nullable": True},
                "auth_provider": {"type": "string"},
                "created_at": {"type": "string", "format": "date-time", "description": "ISO 8601 UTC with milliseconds and Z suffix", "example": "2023-11-14T22:13:20.000Z"},
            },
        },
        "SafeUserEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"$ref": "#/definitions/SafeUser"},
        }}]},
        "SafeUserListEnvelope": {"allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
            "data": {"type": "array", "items": {"$ref": "#/definitions/SafeUser"}},
        }}]},
        "UserEnvelope": {
            "allOf": [{"$ref": "#/definitions/Envelope"}, {"type": "object", "properties": {
                "data": {"type": "object", "required": ["user"], "properties": {"user": {"$ref": "#/definitions/SafeUser"}}},
            }}],
        },
        "LoginEnvelope": {
            "allOf": [{"$ref": "#/definitions/UserEnvelope"}, {"type": "object", "properties": {
                "data": {"type": "object", "required": ["user", "access_token", "refresh_token", "token_type", "expires_in", "refresh_expires_in"],
                         "properties": {"user": {"$ref": "#/definitions/SafeUser"}, "access_token": {"type": "string"},
                                        "refresh_token": {"type": "string"}, "token_type": {"type": "string"},
                                        "expires_in": {"type": "integer"}, "refresh_expires_in": {"type": "integer"}}},
            }}],
        },
    }
})
