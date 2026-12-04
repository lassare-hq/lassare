"""
Project Model

Represents a logical grouping of approval requests with project-specific settings.

Table Design (per data-model.md Entity #4):
- PK: COMPANY#{company_id}
- SK: ENV#{environment_id}#PROJECT#{project_id}

Configuration Inheritance:
Project.config → Environment.config → Company.config
(null values inherit from parent level)
"""


from pydantic import BaseModel, Field


class Project(BaseModel):
    """
    Project model for DynamoDB and API responses.

    Supports dual format (camelCase/snake_case) per Constitution API Conventions.
    """

    # Core identifiers
    project_id: str = Field(
        ...,
        alias="projectId",
        description="Unique project identifier (UUID)",
    )
    company_id: str = Field(
        ...,
        alias="companyId",
        description="Company ID (partition key)",
    )
    environment_id: str = Field(
        ...,
        alias="environmentId",
        description='Environment ID ("staging" | "production")',
        pattern="^(staging|production)$",
    )

    # Metadata
    project_name: str = Field(
        ...,
        alias="projectName",
        min_length=1,
        max_length=100,
        description="Project name (unique per company+environment)",
    )
    description: str | None = Field(
        None,
        max_length=500,
        description="Optional project description",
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
    created_by: str | None = Field(
        None,
        alias="createdBy",
        description="User ID who created the project (for audit)",
    )

    # Project-specific configuration
    # Overrides Environment → Company config
    config: dict = Field(
        default_factory=dict,
        description="Project-specific configuration (nullable values inherit from Environment/Company)",
    )

    # Promotion tracking
    linked_project_id: str | None = Field(
        default=None,
        alias="linkedProjectId",
        description="ID of linked project (staging → production mapping) for promotion tracking",
    )

    # Statistics (DEPRECATED - these stored fields are not updated)
    # Use Gateway queries for live counts. Kept for API backwards compatibility.
    # For company-wide totals, use UsageMetrics.
    total_requests: int = Field(
        default=0,
        alias="totalRequests",
        description="DEPRECATED: Always 0. Use Gateway query for live counts.",
        ge=0,
    )
    active_requests: int = Field(
        default=0,
        alias="activeRequests",
        description="DEPRECATED: Populated from Gateway query, not stored value.",
        ge=0,
    )

    class Config:
        """Pydantic model configuration"""

        # Enable field aliases for dual format support
        populate_by_name = True

        # JSON schema generation
        json_schema_extra = {
            "examples": [
                {
                    "projectId": "proj_abc123xyz789",
                    "companyId": "comp_test123",
                    "environmentId": "production",
                    "projectName": "Payment Processing",
                    "description": "Critical payment approval workflow",
                    "createdAt": "2025-01-11T00:00:00Z",
                    "updatedAt": "2025-01-11T12:00:00Z",
                    "config": {
                        "slackWorkspaceId": None,  # Inherit from Environment/Company
                        "defaultChannel": "#payments",  # Override
                        "assignees": ["approver@example.com"],
                    },
                    "linkedProjectId": "proj_staging123",  # Link to staging project
                    "totalRequests": 1234,
                    "activeRequests": 5,
                }
            ]
        }
