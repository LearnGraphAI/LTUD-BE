from flask_jwt_extended import get_jwt_identity
from marshmallow import ValidationError

from app.controllers.graph_errors import graph_error
from app.services.graph_errors import GraphServiceError
from app.schemas.flashcard_schema import (
    FlashcardCreateSchema,
    ReviewSubmitSchema,
    serialize_flashcard,
)
from app.services.flashcard_service import FlashcardService, FlashcardServiceError
from app.utils.response import error_response, success_response


class FlashcardController:
    @staticmethod
    def create_flashcard(payload: dict):
        try:
            values = FlashcardCreateSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
        try:
            card = FlashcardService.create_flashcard(get_jwt_identity(), values)
        except FlashcardServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(
            data=serialize_flashcard(card),
            message="Flashcard created",
            code="CREATED",
            status_code=201,
        )

    @staticmethod
    def list_flashcards(page: int, limit: int, subject_id: int | None, is_suspended: bool | None,
                        node_id: int | None, job_id: int | None):
        try:
            cards, meta = FlashcardService.list_flashcards(
                get_jwt_identity(),
                page,
                limit,
                subject_id=subject_id,
                is_suspended=is_suspended,
                node_id=node_id,
                job_id=job_id,
            )
        except FlashcardServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(
            data=[serialize_flashcard(card) for card in cards],
            message="Request successful",
            code="SUCCESS",
            status_code=200,
            meta=meta,
        )

    @staticmethod
    def list_due_reviews(page: int, limit: int, subject_id: int | None, include_later_today: bool):
        try:
            cards, meta = FlashcardService.list_due_reviews(
                get_jwt_identity(),
                page,
                limit,
                subject_id=subject_id,
                include_later_today=include_later_today,
            )
        except FlashcardServiceError as exc:
            return error_response(str(exc), code=exc.code, status_code=exc.status_code, errors=exc.errors)
        return success_response(
            data=[serialize_flashcard(card) for card in cards],
            message="Request successful",
            code="SUCCESS",
            status_code=200,
            meta=meta,
        )

    @staticmethod
    def submit_review(flashcard_id: int, payload: dict):
        try:
            values = ReviewSubmitSchema().load(payload)
        except ValidationError as exc:
            return error_response("Request validation failed", "VALIDATION_ERROR", 422, exc.messages)
        try:
            if not 1 <= flashcard_id <= 2**63 - 1:
                return error_response("Invalid card ID", "VALIDATION_ERROR", 422,
                                      {"flashcard_id": ["Expected a positive ID."]})
            card, review_summary = FlashcardService.submit_review(
                get_jwt_identity(),
                flashcard_id,
                values["quality"],
                values.get("request_id"),
                include_later_today=values["include_later_today"],
            )
        except GraphServiceError as exc:
            return graph_error(exc)
        return success_response(
            data={"flashcard": card, "review": review_summary},
            message="Review submitted",
            code="SUCCESS",
            status_code=200,
        )
