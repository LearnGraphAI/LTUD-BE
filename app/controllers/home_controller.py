from flask_jwt_extended import get_jwt_identity

from app.services.home_service import HomeService
from app.utils.response import success_response


def get_home():
    return success_response(data=HomeService.get_home(get_jwt_identity()))
