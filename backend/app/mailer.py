"""The ONE place where an email is "sent".

Sending is SIMULATED: we only mark the message as sent and log it, nothing leaves this machine.
To go live, replace the body of send() with a call to SMTP / SendGrid / Amazon SES, using
the lead's email address. Everything else (agent, approval inbox, scheduler) stays the same.
"""

import logging
from datetime import datetime, timezone

from app.models import Message

log = logging.getLogger(__name__)


def send(message: Message, to_address: str) -> None:
    message.status = "sent"
    message.sent_at = datetime.now(timezone.utc)
    log.info("SIMULATED SEND to %s | %s", to_address, message.subject)
