"""
Portal Data Repositories

DynamoDB repositories for Portal entities with:
- Multi-tenancy enforcement
- Single-table design patterns
- GSI queries
- Type-safe operations
"""

from portal.backend.src.repositories.base import DynamoDBBaseRepository
from portal.backend.src.repositories.channel_config_repo import ProjectChannelConfigRepository
from portal.backend.src.repositories.company_repo import CompanyRepository
from portal.backend.src.repositories.notification_audit_repo import (
    NotificationAuditRepository,
)
from portal.backend.src.repositories.user_repo import UserRepository

__all__ = [
    "DynamoDBBaseRepository",
    "CompanyRepository",
    "NotificationAuditRepository",
    "ProjectChannelConfigRepository",
    "UserRepository",
]
