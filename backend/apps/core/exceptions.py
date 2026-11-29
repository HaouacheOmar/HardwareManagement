from rest_framework.exceptions import APIException
from rest_framework.views import exception_handler


class BusinessLogicError(Exception):
    status_code=400
    default_code="business_logic_err"

    def __init__(self, msg, *, code=None):
        self.msg=msg
        self.code=code or self.default_code
        super().__init__(*args)

class StockInsuffisantError(BusinessLogicError) : 
    status_code=409
    default_code='stock_insuffisant'


class TransitionStatuInvalideError(BusinessLogicError):
    status_code=409
    default_code="transition_statut_invalide"


class ServiceITRequisError(BusinessLogicError):
    status_code=403
    default_code="service_it_requis"

def custom_exception_handler(exec, context) : 
    if isinstance(exec, BusinessLogicError) : 
        api_exception = APIException(detail=exec.msg, code=exec.code)
        api_exception.status_code= exec.status_code
        exec = api_exception
    return exception_handler(exec, context)


class AuthErr(BusinessLogicError) : 
    status_code=400
    default_code="auth err"

class InvalidRefresh(BusinessLogicError) : 
    status_code=401
    default_code="refresh error"
