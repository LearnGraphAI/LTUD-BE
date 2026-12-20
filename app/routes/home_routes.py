from flask import Blueprint
from flask_jwt_extended import jwt_required

from app.controllers.home_controller import get_home

home_bp = Blueprint("home", __name__)


@home_bp.get("/home")
@jwt_required()
def home():
    """Get the signed-in user's home data and up to three prioritized actions.
    ---
    tags: [Home]
    security: [{Bearer: []}]
    produces: [application/json]
    responses:
      200:
        description: Signed-in profile name, UTC study streak, priority subject and up to three actions
        schema:
          allOf:
            - {$ref: '#/definitions/Envelope'}
            - type: object
              properties:
                data:
                  type: object
                  required: [full_name, streak, focus_subject, recommendations]
                  properties:
                    full_name: {type: string}
                    streak:
                      type: object
                      properties:
                        current_days: {type: integer}
                        longest_days: {type: integer}
                    focus_subject:
                      type: object
                      x-nullable: true
                      properties:
                        id: {type: integer}
                        name: {type: string}
                        unlearned_count: {type: integer}
                        gap_count: {type: integer}
                        review_count: {type: integer}
                    recommendations:
                      type: array
                      maxItems: 3
                      items:
                        type: object
                        properties:
                          type: {type: string, enum: [REVIEW_FLASHCARDS, FILL_GAP, LEARN_CONCEPT, REVIEW_CONCEPT]}
                          subject_id: {type: integer}
                          node_id: {type: integer, x-nullable: true}
                          flashcard_id: {type: integer, x-nullable: true}
                          title: {type: string}
                          description: {type: string}
                          count: {type: integer}
      401: {description: Authorization required, schema: {$ref: '#/definitions/Envelope'}}
    """
    return get_home()
