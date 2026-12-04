"""FastAPI dependencies for Portal API."""

from portal.backend.src.api.dependencies.auth import (
    get_current_user,
    get_current_user_from_token,
)
