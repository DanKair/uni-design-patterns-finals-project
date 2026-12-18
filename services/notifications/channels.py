"""
PATTERN: Template Method (Behavioral)  +  Factory (Creational)

Problem: every channel (in-app, e-mail, SMS) must do the same steps in the same
order — format the message, deliver it, save a record, log it — but the
"deliver" and "format" steps differ per channel. Copy-pasting the skeleton into
each channel duplicates code and lets the steps drift apart.

Solution: `NotificationChannel.send()` is the TEMPLATE METHOD: it fixes the
algorithm skeleton. Subclasses only override the hook methods `_format()` and
`_deliver()`.
"""
import logging
from abc import ABC, abstractmethod

from sqlalchemy.orm import Session

from models.notifications import Notification
from models.users import User
from repositories.misc import NotificationRepository

logger = logging.getLogger("electromarket.notifications")


class NotificationChannel(ABC):
    name: str

    def __init__(self, db: Session):
        self.db = db
        self.repository = NotificationRepository(db)

    # ---- the template method (do NOT override) --------------------------------
    def send(self, user: User, title: str, body: str) -> Notification:
        """
        Algorithm skeleton:
        1. _format()   - channel-specific text (SMS must be short, e-mail gets a greeting)
        2. _deliver()  - channel-specific transport
        3. save a Notification row (same for every channel)
        4. log (same for every channel)
        """
        text = self._format(user, title, body)
        self._deliver(user, title, text)
        record = self.repository.add(Notification(
            user_id=user.id, channel=self.name, title=title[:150], body=text[:500]))
        logger.info("[%s] -> %s: %s", self.name, user.email, title)
        return record

    # ---- hooks ---------------------------------------------------------------
    def _format(self, user: User, title: str, body: str) -> str:
        return body  # default: unchanged

    @abstractmethod
    def _deliver(self, user: User, title: str, text: str) -> None:
        ...


class InAppChannel(NotificationChannel):
    """Shown under the bell icon in the header. Delivery = the DB row itself."""
    name = "in_app"

    def _deliver(self, user, title, text):
        pass


class EmailChannel(NotificationChannel):
    """Simulated: a real project would call SMTP / SendGrid here."""
    name = "email"

    def _format(self, user, title, body):
        return f"Hello, {user.first_name}!\n\n{body}\n\n— ElectroMarket team"

    def _deliver(self, user, title, text):
        logger.info("EMAIL to %s | %s", user.email, title)


class SmsChannel(NotificationChannel):
    """Simulated: a real project would call an SMS gateway (e.g. Mobizon) here."""
    name = "sms"

    def _format(self, user, title, body):
        return f"ElectroMarket: {title}"[:160]  # SMS length limit

    def _deliver(self, user, title, text):
        if not user.phone:
            raise ValueError("user has no phone number")
        logger.info("SMS to %s | %s", user.phone, text)


class NotificationChannelFactory:
    """Creates channel objects by name — callers never write `if name == "sms"`."""
    _channels: dict[str, type[NotificationChannel]] = {
        InAppChannel.name: InAppChannel,
        EmailChannel.name: EmailChannel,
        SmsChannel.name: SmsChannel,
    }

    @classmethod
    def create(cls, name: str, db: Session) -> NotificationChannel:
        return cls._channels[name](db)
