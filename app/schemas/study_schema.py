"""Whitelist public fields and keep recall answer keys private."""

from marshmallow import Schema, ValidationError, fields, validate, validates_schema

from app.schemas.diagnostic_schema import normalized, text_field
from app.utils.datetime_utils import iso_utc


class StartStudy(Schema):
    duration_minutes = fields.Integer(strict=True, load_default=15, validate=validate.OneOf((10, 15, 20)))


class StudyProgress(Schema):
    step_index = fields.Integer(strict=True, required=True, validate=validate.Range(min=0, max=9))
    drill_index = fields.Integer(strict=True, load_default=0, validate=validate.Range(min=0, max=5))
    user_answer = fields.String(required=True, validate=validate.OneOf(list("ABCDabcd")))


class Drill(Schema):
    question_text = text_field(1000)
    options_json = fields.List(text_field(1000), required=True, validate=validate.Length(equal=4))
    correct_answer = fields.String(required=True, validate=validate.OneOf(list("ABCD")))
    explanation = text_field(1000)

    @validates_schema
    def check_options(self, data, **kwargs):
        if len({normalized(choice) for choice in data["options_json"]}) != 4:
            raise ValidationError("Duplicate options.")


class Lesson(Schema):
    analogy_explanation = text_field()
    counter_examples = fields.List(text_field(1000), required=True, validate=validate.Length(min=1, max=3))
    active_recall_drills = fields.List(fields.Nested(Drill), required=True, validate=validate.Length(min=1, max=6))


class GeneratedSession(Schema):
    lessons = fields.Dict(keys=text_field(128), values=fields.Nested(Lesson), required=True,
                          validate=validate.Length(min=1, max=10))


def drill_answers(step: dict) -> list:
    # Older snapshots have a single answer on the step.
    return list(step.get("drill_answers", [step.get("user_answer")]))


def public_session(session) -> dict:
    content = session.lesson_content_json
    steps = []
    for index, step in enumerate(content["steps"]):
        drills = []
        latest = {"user_answer": None, "is_correct": None, "feedback": None}
        for j, (drill, choice) in enumerate(zip(step["active_recall_drills"], drill_answers(step), strict=True)):
            result = {"user_answer": choice, "is_correct": choice == drill["correct_answer"] if choice else None,
                      "feedback": drill["explanation"] if choice else None}
            if choice:
                latest = result
            drills.append({"drill_index": j, "question_text": drill["question_text"],
                           "options_json": drill["options_json"], **result})
        item = {key: step[key] for key in ("node_id", "title", "mastery_score", "mastery_status",
                                           "action", "is_root_cause", "minutes", "analogy_explanation",
                                           "counter_examples", "completed_at")}
        current = next((d["drill_index"] for d in drills if not d["is_correct"]), None)
        item.update(step_index=index, current_drill_index=current, active_recall_drills=drills, **latest)
        steps.append(item)
    done = sum(item["completed_at"] is not None for item in steps)
    return {"id": session.id, "subject_id": session.subject_id, "duration_minutes": session.duration_minutes,
            "is_completed": session.is_completed, "created_at": iso_utc(session.created_at),
            "completed_at": iso_utc(session.completed_at), "completed_steps": done,
            "current_step_index": done if done < len(steps) else None, "steps": steps,
            "reassessment_quiz_ids": content["reassessment_quiz_ids"]}
