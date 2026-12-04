"""Question model for the ask tool."""

from datetime import datetime
from enum import Enum
from typing import Optional

from pydantic import BaseModel, Field


class QuestionStatus(str, Enum):
    """Status of a question in the ask flow."""
    PENDING = "pending"
    ANSWERED = "answered"
    TIMEOUT = "timeout"


class Question(BaseModel):
    """
    Ephemeral entity for freeform Q&A.
    Stored in Cloudflare KV with key: q_{id}
    TTL: timeout_seconds + 86400 (24 hour buffer for late reads/retries)
    """
    id: str = Field(..., description="Unique ID with q_ prefix", example="q_abc123")
    organization_id: str = Field(..., description="From API key")
    user_id: str = Field(..., description="API key owner who receives the question")

    # Question content
    status: QuestionStatus = Field(default=QuestionStatus.PENDING)
    question: str = Field(..., description="The question text", max_length=4000)
    context: Optional[str] = Field(None, description="Additional context", max_length=8000)
    metadata: Optional[dict] = Field(None, description="Agent metadata (project, file, etc.)")

    # Timing
    timeout_seconds: int = Field(default=3600, ge=60, le=86400)
    created_at: datetime
    expires_at: datetime

    # Answer (populated when answered)
    answer: Optional[str] = Field(None, max_length=8000)
    answered_at: Optional[datetime] = None
    answered_by: Optional[str] = Field(None, description="Slack user ID or email")

    # Slack references (for webhook matching)
    slack_channel_id: Optional[str] = Field(None, description="DM channel ID")
    slack_message_ts: Optional[str] = Field(None, description="Message timestamp for thread matching")

    # Callback for answer delivery
    callback_url: Optional[str] = Field(None, description="URL to POST answer to")


class QuestionCreate(BaseModel):
    """Request body for creating a new question."""
    question: str = Field(..., min_length=1, max_length=4000)
    context: Optional[str] = Field(None, max_length=8000)
    timeout_seconds: int = Field(default=3600, ge=60, le=86400)
    metadata: Optional[dict] = Field(None, description="Max 10 keys, values max 1000 chars")
    callback_url: Optional[str] = Field(None, description="URL to POST answer to")


class QuestionResponse(BaseModel):
    """Response when creating or fetching a question."""
    id: str
    status: QuestionStatus
    question: str
    context: Optional[str] = None
    timeout_seconds: int
    created_at: datetime
    expires_at: datetime
    answer: Optional[str] = None
    answered_at: Optional[datetime] = None
    answered_by: Optional[str] = None
