"""
Environment Model

Represents a deployment environment (staging, production) with environment-specific settings.

Table Design (per data-model.md Entity #3):
- PK: COMPANY#{company_id}
- SK: ENV#{environment_id}

Configuration Inheritance:
Project.config → Environment.config → Company.config
(null values inherit from parent level)
"""


from pydantic import BaseModel, Field


class Environment(BaseModel):
    """
    Environment model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    environment_id: str = Field(
        ...,
        alias="environmentId",
        description='Environment ID ("staging" | "production")',
        pattern="^(staging|production)$",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (partition key)",
    )

    # Metadata
    environment_name: str = Field(
        ...,
        alias="environmentName",
        min_length=1,
        max_length=100,
        description="Display name for environment",
    )
    created_at: str = Field(
        ...,
        alias="createdAt",
        description="Creation timestamp (ISO 8601)",
    )
    updated_at: str = Field(
        ...,
        alias="updatedAt",
        description="Last update timestamp (ISO 8601)",
    )

    # Environment-specific configuration
    # Overrides Company-level config (null = inherit)
    config: dict = Field(
        default_factory=dict,
        description="Environment-specific configuration (nullable values inherit from Company)",
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "environmentId": "staging",
                    "companyId": "comp_test123",
                    "environmentName": "Staging",
                    "createdAt": "2025-01-11T00:00:00Z",
                    "updatedAt": "2025-01-11T12:00:00Z",
                    "config": {
                        "slackWorkspaceId": "T123ABC456",
                        "defaultChannel": "#approvals-staging",
                        "webhookBaseUrl": "https://staging.example.com/webhooks",
                    },
                }
            ]
        }
