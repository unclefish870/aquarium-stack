"""The requests that wait for someone outside the program, such as a webhook's target (DAT-11).

They run apart from the one queue of everyone who writes (platform/once_run.py).
"""

from django.http import HttpRequest

from app.entrypoints.web import api_calls
from app.entrypoints.web.wsgi import site


def waits_outside(request: HttpRequest) -> bool:
    """Whether the request calls a command that may work longer than one that asks nobody."""
    return any(
        command.long and request.path_info == api_calls.path(command)
        for command in site(request).app.commands
    )
