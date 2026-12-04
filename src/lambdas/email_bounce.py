"""
Email Bounce Handler Lambda

Lambda function to handle SES bounce and complaint notifications.

Subscribes to SNS topics:
- lassare-email-bounces
- lassare-email-complaints

Parses SES notifications and creates EmailSuppression records.
"""

import json
import logging
from datetime import datetime
from typing import Any

from src.models.email_suppression import EmailSuppression, SuppressionType
from src.repositories.email_repo import EmailSuppressionRepository
from src.utils.observability import get_metrics_service

logger = logging.getLogger(__name__)
metrics = get_metrics_service()


class EmailBounceHandler:
    """
    Handler for SES bounce and complaint notifications.

    Processes SNS messages from SES and updates suppression list.
    """

    def __init__(self):
        """Initialize handler with repository."""
        self.email_repo = EmailSuppressionRepository()

    def handle_sns_event(self, event: dict[str, Any]) -> dict[str, Any]:
        """
        Process SNS event containing SES notification.

        Args:
            event: Lambda event from SNS

        Returns:
            Dict with processing results
        """
        processed = 0
        errors = 0

        for record in event.get("Records", []):
            try:
                # Parse SNS message
                sns_message = json.loads(record["Sns"]["Message"])

                # Determine notification type
                notification_type = sns_message.get("notificationType")

                if notification_type == "Bounce":
                    self._handle_bounce(sns_message)
                    processed += 1
                elif notification_type == "Complaint":
                    self._handle_complaint(sns_message)
                    processed += 1
                else:
                    logger.warning(
                        f"Unknown notification type: {notification_type}", extra={"sns_message": sns_message}
                    )

            except Exception as e:
                logger.error(f"Error processing SNS record: {e}", extra={"record": record, "error": str(e)})
                errors += 1

        return {"statusCode": 200, "body": json.dumps({"processed": processed, "errors": errors})}

    def _handle_bounce(self, sns_message: dict[str, Any]) -> None:
        """
        Handle bounce notification.

        Args:
            sns_message: Parsed SNS message with bounce data
        """
        bounce = sns_message.get("bounce", {})
        bounce_type = bounce.get("bounceType", "").lower()

        # Parse bounce sub-type for more details
        bounce_subtype = bounce.get("bounceSubType", "")

        # Determine suppression type
        if bounce_type == "permanent":
            suppression_type = SuppressionType.HARD_BOUNCE
            metrics.put_metric("email.bounce.hard", 1)
        else:
            suppression_type = SuppressionType.SOFT_BOUNCE
            metrics.put_metric("email.bounce.soft", 1)

        # Process each bounced recipient
        for recipient in bounce.get("bouncedRecipients", []):
            email_address = recipient.get("emailAddress")
            diagnostic_code = recipient.get("diagnosticCode", "")
            status = recipient.get("status", "")

            reason = f"{bounce_type} bounce - {bounce_subtype}: {diagnostic_code} (status: {status})"

            logger.info(
                f"Processing {bounce_type} bounce",
                extra={
                    "email_address": email_address,
                    "bounce_type": bounce_type,
                    "bounce_subtype": bounce_subtype,
                    "diagnostic_code": diagnostic_code,
                },
            )

            # Get company_id from mail metadata if available
            mail = sns_message.get("mail", {})
            tags = mail.get("tags", {})
            company_id = tags.get("company_id", ["unknown"])[0]

            # Create or update suppression record
            try:
                self.email_repo.increment_bounce_count(
                    email_address=email_address, bounce_type=suppression_type, reason=reason, company_id=company_id
                )

                # Check if now suppressed
                if self.email_repo.is_suppressed(email_address):
                    logger.warning(
                        "Email address suppressed after bounce",
                        extra={"email_address": email_address, "suppression_type": suppression_type.value},
                    )

                # Update deliverability metric
                self._update_deliverability_rate()

            except Exception as e:
                logger.error(
                    f"Failed to create suppression record: {e}", extra={"email_address": email_address, "error": str(e)}
                )
                raise

    def _handle_complaint(self, sns_message: dict[str, Any]) -> None:
        """
        Handle complaint notification (spam report).

        Args:
            sns_message: Parsed SNS message with complaint data
        """
        complaint = sns_message.get("complaint", {})
        complaint_type = complaint.get("complaintFeedbackType", "unknown")

        metrics.put_metric("email.complaints", 1)

        # Process each complainant
        for recipient in complaint.get("complainedRecipients", []):
            email_address = recipient.get("emailAddress")

            reason = f"Spam complaint: {complaint_type}"

            logger.warning(
                "Processing spam complaint", extra={"email_address": email_address, "complaint_type": complaint_type}
            )

            # Get company_id from mail metadata
            mail = sns_message.get("mail", {})
            tags = mail.get("tags", {})
            company_id = tags.get("company_id", ["unknown"])[0]

            # Create suppression record (always suppress complaints)
            try:
                suppression = EmailSuppression(
                    email_address=email_address,
                    suppression_type=SuppressionType.COMPLAINT,
                    bounce_count=1,
                    first_bounce_time=datetime.utcnow(),
                    last_bounce_time=datetime.utcnow(),
                    reason=reason,
                    created_at=datetime.utcnow(),
                    company_id=company_id,
                )

                self.email_repo.create(suppression)

                logger.warning("Email address suppressed due to complaint", extra={"email_address": email_address})

                # Update deliverability metric
                self._update_deliverability_rate()

            except Exception as e:
                logger.error(
                    f"Failed to create suppression record: {e}", extra={"email_address": email_address, "error": str(e)}
                )
                raise

    def _update_deliverability_rate(self) -> None:
        """
        Calculate and emit deliverability rate metric.

        Formula: (successful sends - bounces - complaints) / total sends * 100
        Target: >99%

        Note: CloudWatch will calculate this using math expressions:
        deliverability_rate = (email.sent - email.bounce.hard - email.bounce.soft - email.complaints) / email.sent * 100

        This method increments counters that CloudWatch uses for the calculation.
        """
        # Individual metrics are already emitted by EmailConnector and bounce handlers:
        # - email.sent (EmailConnector)
        # - email.bounce.hard (this handler)
        # - email.bounce.soft (this handler)
        # - email.complaints (this handler)
        #
        # CloudWatch dashboard will use these to calculate deliverability rate
        # using a math expression metric
        pass


# Lambda handler entry point
handler_instance = EmailBounceHandler()


def lambda_handler(event: dict[str, Any], context: Any) -> dict[str, Any]:
    """
    AWS Lambda handler for SNS events.

    Args:
        event: Lambda event containing SNS records
        context: Lambda context

    Returns:
        Response dict with statusCode and body
    """
    try:
        return handler_instance.handle_sns_event(event)

    except Exception as e:
        logger.error(f"Unhandled error in lambda_handler: {e}", extra={"error": str(e)})
        return {"statusCode": 500, "body": json.dumps({"error": "Internal server error", "message": str(e)})}
