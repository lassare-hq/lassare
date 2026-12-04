"""
Portal Domain Models

Pydantic models for Portal entities with:
- Field aliases for dual format support (snake_case/camelCase)
- Validation rules
- Type safety
"""

from portal.backend.src.models.company import Company
from portal.backend.src.models.project_channel_config import (
    ChannelConfigResponse,
    ChannelConfigUpdateRequest,
    ChannelsConfig,
    EmailChannelConfig,
    EscalationConfig,
    ProjectChannelConfig,
    SlackChannelConfig,
    UrgencyLevel,
    WebhookChannelConfig,
)
from portal.backend.src.models.user import User, UserRole

__all__ = [
    "ChannelConfigResponse",
    "ChannelConfigUpdateRequest",
    "ChannelsConfig",
    "Company",
    "EmailChannelConfig",
    "EscalationConfig",
    "ProjectChannelConfig",
    "SlackChannelConfig",
    "UrgencyLevel",
    "User",
    "UserRole",
    "WebhookChannelConfig",
]
