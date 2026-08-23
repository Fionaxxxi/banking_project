from contextvars import ContextVar
from .models import AccessContext

current_access_context: ContextVar[AccessContext] = ContextVar("current_access_context", default=AccessContext())
