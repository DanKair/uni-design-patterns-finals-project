"""
PATTERN: Decorator (Structural)

Problem: network calls to payment providers sometimes fail for a moment
(timeouts, 503). We want automatic retries for EVERY provider, without copying
retry loops into each adapter and without changing them.

Solution: `RetryingPaymentGateway` IS a PaymentGateway (same interface) and HAS a
PaymentGateway inside. It adds behaviour (retry with exponential backoff) and
then delegates. Decorators can be stacked: Logging(Retrying(KaspiPayAdapter())).
"""
import logging
import time
from typing import Optional

from models.payments import PaymentStatus
from services.payments.base import PaymentGateway, PaymentResult, TransientPaymentError

logger = logging.getLogger("electromarket.payments")


class RetryingPaymentGateway(PaymentGateway):
    def __init__(self, inner: PaymentGateway, max_attempts: int = 3, base_delay: float = 0.05):
        self.inner = inner
        self.name = inner.name
        self.max_attempts = max_attempts
        self.base_delay = base_delay

    def charge(self, *, amount: int, order_reference: str, customer_phone: Optional[str]) -> PaymentResult:
        for attempt in range(1, self.max_attempts + 1):
            try:
                result = self.inner.charge(amount=amount, order_reference=order_reference,
                                           customer_phone=customer_phone)
                result.attempts = attempt
                return result
            except TransientPaymentError as error:
                logger.warning("%s charge attempt %s/%s failed: %s", self.name, attempt, self.max_attempts, error)
                if attempt < self.max_attempts:
                    time.sleep(self.base_delay * 2 ** (attempt - 1))   # 50ms, 100ms, 200ms...

        return PaymentResult(False, PaymentStatus.FAILED.value,
                             error=f"{self.name} unavailable after {self.max_attempts} attempts",
                             attempts=self.max_attempts)

    def refund(self, *, transaction_id: str, amount: int) -> PaymentResult:
        return self.inner.refund(transaction_id=transaction_id, amount=amount)


class LoggingPaymentGateway(PaymentGateway):
    """Second decorator: shows that decorators stack. Logs every call and its outcome."""

    def __init__(self, inner: PaymentGateway):
        self.inner = inner
        self.name = inner.name

    def charge(self, *, amount: int, order_reference: str, customer_phone: Optional[str]) -> PaymentResult:
        logger.info("charge %s ₸ via %s for %s", amount, self.name, order_reference)
        result = self.inner.charge(amount=amount, order_reference=order_reference, customer_phone=customer_phone)
        logger.info("charge result %s (attempts=%s)", result.status, result.attempts)
        return result

    def refund(self, *, transaction_id: str, amount: int) -> PaymentResult:
        logger.info("refund %s ₸ via %s (%s)", amount, self.name, transaction_id)
        return self.inner.refund(transaction_id=transaction_id, amount=amount)
