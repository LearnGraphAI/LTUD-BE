"""Public submissions and private, strictly checked LTUD-AI responses."""

import re

from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from app.utils.datetime_utils import iso_utc

MAX_ID = 2**63 - 1
TYPES = ("MCQ", "SOCRATIC_OPEN")


def identifier(**kwargs):
    return fields.Integer(strict=True, validate=validate.Range(min=1, max=MAX_ID), **kwargs)


def text_field(limit=4000):
    def check(value):
        if not value.strip() or "\x00" in value:
            raise ValidationError("Expected nonblank text without null characters.")
        try:
            value.encode("utf-8")
        except UnicodeError as exc:
            raise ValidationError("Invalid Unicode text.") from exc

    return fields.String(required=True, validate=[validate.Length(max=limit), check])


class GenerateQuiz(Schema):
    node_ids = fields.List(identifier(), validate=validate.Length(min=1, max=50))
    scan_id = identifier()
    question_count = fields.Integer(strict=True, load_default=5, validate=validate.Range(min=3, max=5))
    question_types = fields.List(fields.String(validate=validate.OneOf(TYPES)),
                                 load_default=lambda: list(TYPES), validate=validate.Length(min=1, max=2))

    @validates_schema
    def scope(self, data, **kwargs):
        if ("node_ids" in data) == ("scan_id" in data):
            raise ValidationError("Provide either node_ids or scan_id.")
        for key in ("node_ids", "question_types"):
            items = data.get(key, [])
            if len(items) != len(set(items)):
                raise ValidationError("Duplicates are not allowed.", key)


class SubmitAnswer(Schema):
    question_id = identifier(required=True)
    user_answer = text_field()


class HistoryPage(Schema):
    page = fields.Integer(load_default=1, validate=validate.Range(min=1, max=2147483647))
    limit = fields.Integer(load_default=20, validate=validate.Range(min=1, max=100))


def normalized(text: str) -> str:
    return " ".join(text.casefold().split())


class PrivateQuestion(Schema):
    canonical_key = text_field(128)
    question_type = fields.String(required=True, validate=validate.OneOf(TYPES))
    question_text = text_field()
    options_json = fields.List(text_field(1000), required=True, allow_none=True, validate=validate.Length(equal=4))
    difficulty = fields.Integer(strict=True, required=True, validate=validate.Range(min=1, max=3))
    correct_answer = text_field()
    explanation = text_field()

    @validates_schema
    def options(self, data, **kwargs):
        options = data["options_json"]
        if data["question_type"] == "MCQ":
            if (not options or len({normalized(o) for o in options}) != 4
                    or data["correct_answer"] not in ("A", "B", "C", "D")):
                raise ValidationError("Invalid MCQ.")
        elif options is not None:
            raise ValidationError("Unexpected open question options.")


class PathQuery(Schema):
    duration_minutes = fields.Integer(load_default=15, validate=validate.OneOf((10, 15, 20)))


class Hypothesis(Schema):
    canonical_key = text_field(128)
    reason = text_field(1000)


class MistakeAnalysis(Schema):
    analysis = text_field()
    hypotheses = fields.List(fields.Nested(Hypothesis), required=True, validate=validate.Length(max=3))


class ProbeBatch(Schema):
    questions = fields.List(fields.Nested(PrivateQuestion), required=True, validate=validate.Length(min=1, max=3))


class GeneratedQuiz(Schema):
    questions = fields.List(fields.Nested(PrivateQuestion), required=True, validate=validate.Length(min=3, max=10))


class ReviewedQuiz(GeneratedQuiz):
    standalone_checked = fields.Raw(required=True)

    @validates_schema
    def reviewed(self, data, **kwargs):
        if data["standalone_checked"] is not True:
            raise ValidationError("Quiz independence check missing.")
        # Guard obvious cross-references even if the semantic check missed one.
        for item in data["questions"]:
            for value in [item["question_text"], *(item["options_json"] or [])]:
                if re.search(r"\b(?:câu(?: hỏi)? (?:ở )?(?:trước|trên|tiếp theo)|"
                             r"(?:như|theo|từ|ở) câu(?: hỏi)? (?:số )?\d+|"
                             r"(?:previous|preceding|next) question)\b", normalized(value)):
                    raise ValidationError("Quiz question refers to another question.")


class Evidence(Schema):
    canonical_key = text_field(128)
    question_id = identifier(required=True)
    score = fields.Integer(strict=True, required=True, validate=validate.Range(min=0, max=100))


class Evaluation(Schema):
    evidence = fields.Nested(Evidence, required=True)
    is_correct = fields.Boolean(required=True)
    ai_feedback = text_field()
    follow_up_question = fields.Nested(PrivateQuestion, required=True, allow_none=True)


class DetailedEvaluation(Evaluation):
    strengths = fields.List(text_field(1000), required=True, validate=validate.Length(max=5))
    missing_points = fields.List(text_field(1000), required=True, validate=validate.Length(max=5))

    @validates_schema
    def check_details(self, data, **kwargs):
        score = data["evidence"]["score"]
        if bool(data["strengths"]) != (score > 0) or bool(data["missing_points"]) != (score < 100):
            raise ValidationError("Feedback does not match score.")
        points = data["strengths"] + data["missing_points"]
        if len({normalized(p) for p in points}) != len(points):
            raise ValidationError("Duplicate feedback points.")


class Assessment(Schema):
    canonical_key = text_field(128)
    evaluated_count = fields.Integer(strict=True, required=True)
    assessment_score = fields.Integer(strict=True, required=True, validate=validate.Range(min=0, max=100))
    suggested_status = fields.String(required=True, validate=validate.OneOf(("GAP", "FRAGILE", "MASTERED")))


class Mastery(Schema):
    assessments = fields.List(fields.Nested(Assessment), required=True, validate=validate.Length(equal=1))


def public_question(row, archived: bool) -> dict:
    return {
        "question_id": row.id, "node_id": row.node_id, "parent_question_id": row.parent_question_id,
        "question_type": row.question_type, "question_text": row.question_text, "options_json": row.options_json,
        "difficulty": row.difficulty, "is_archived": archived,
    }


def public_attempt(row) -> dict:
    details = {}
    if row.session_id is not None:
        feedback = row.feedback_details or {}
        details = {"strengths": feedback.get("strengths", []), "missing_points": feedback.get("missing_points", [])}
    return {
        **details,
        "attempt_id": row.id, "question_id": row.question_id, "user_answer": row.user_answer,
        "is_correct": row.is_correct, "score": row.score, "ai_feedback": row.ai_feedback,
        "timestamp": iso_utc(row.timestamp),
    }
