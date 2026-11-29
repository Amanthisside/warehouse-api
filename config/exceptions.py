from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler


class Conflict(APIException):
    status_code = 409
    default_detail = 'That action conflicts with the current state of the warehouse.'
    default_code = 'conflict'


def api_exception_handler(exc, context):
    response = exception_handler(exc, context)
    if response is not None and isinstance(response.data, list):
        response.data = {'detail': ' '.join(str(item) for item in response.data)}
    return response
