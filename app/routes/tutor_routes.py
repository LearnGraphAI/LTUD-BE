from flasgger import swag_from
from flask import Blueprint
from flask_jwt_extended import jwt_required

from app.controllers import tutor_controller
from app.schemas.tutor_swagger import operation

tutor_bp = Blueprint("tutor", __name__)
BASE = "/tutor/conversations"
THREAD = BASE + "/<int:conversation_id>"
MESSAGES = THREAD + "/messages"


@tutor_bp.post(BASE)
@jwt_required()
@swag_from(operation("create"))
def create():
    return tutor_controller.create()


@tutor_bp.get(BASE)
@jwt_required()
@swag_from(operation("conversations"))
def conversations():
    return tutor_controller.conversations()


@tutor_bp.get(MESSAGES)
@jwt_required()
@swag_from(operation("messages"))
def messages(conversation_id):
    return tutor_controller.messages(conversation_id)


@tutor_bp.post(MESSAGES)
@jwt_required()
@swag_from(operation("send"))
def send(conversation_id):
    return tutor_controller.send(conversation_id)


@tutor_bp.patch(THREAD)
@jwt_required()
@swag_from(operation("rename"))
def rename(conversation_id):
    return tutor_controller.rename(conversation_id)


@tutor_bp.delete(THREAD)
@jwt_required()
@swag_from(operation("remove"))
def remove(conversation_id):
    return tutor_controller.remove(conversation_id)
