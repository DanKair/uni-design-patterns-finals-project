"""
PATTERN: Adapter (Structural)

Problem: Kaspi's SDK wants tiyn and returns dicts; the card processor wants
decimal strings and throws exceptions for declines. Our checkout wants ONE
interface: `charge(amount=..., ...) -> PaymentResult`.

Solution: one small adapter class per provider translates our interface into
the provider's calls (units, argument names, error handling, result format).
Adding a new provider = adding a new adapter; checkout code is never touched.
"""
from typing import Optional

from models.payments import PaymentStatus
from services.payments.base import PaymentGateway, PaymentResult, TransientPaymentError
from services.payments.providers import CardProcessorClient, KaspiPaySDK


class KaspiPayAdapter(PaymentGateway):
    name = "kaspi"

    def __init__(self, sdk: Optional[KaspiPaySDK] = None):
        self.sdk = sdk or KaspiPaySDK()

    def charge(self, *, amount: int, order_reference: str, customer_phone: Optional[str]) -> PaymentResult:
        try:
            response = self.sdk.create_invoice(
                phone=customer_phone or "+77000000000",
                amount_tiyn=amount * 100,            # ₸ -> tiyn
                external_id=order_reference,
            )
        except TimeoutError as error:
            raise TransientPaymentError(str(error))  # translate to OUR error type

        if response["state"] == "PROCESSED":
            return PaymentResult(True, PaymentStatus.SUCCEEDED.value, response["invoice_id"])
        return PaymentResult(False, PaymentStatus.FAILED.value, error=f"Kaspi state {response['state']}")

    def refund(self, *, transaction_id: str, amount: int) -> PaymentResult:
        self.sdk.return_payment(transaction_id, amount * 100)
        return PaymentResult(True, PaymentStatus.REFUNDED.value, transaction_id)


class CardGatewayAdapter(PaymentGateway):
    name = "card"

    def __init__(self, client: Optional[CardProcessorClient] = None):
        self.client = client or CardProcessorClient()

    def charge(self, *, amount: int, order_reference: str, customer_phone: Optional[str]) -> PaymentResult:
        try:
            charge_id = self.client.authorize_and_capture(
                amount=f"{amount:.2f}", currency="KZT", reference=order_reference
            )
        except ConnectionError as error:
            raise TransientPaymentError(str(error))
        except CardProcessorClient.CardDeclined as declined:
            return PaymentResult(False, PaymentStatus.FAILED.value, error=f"Card declined: {declined}")
        return PaymentResult(True, PaymentStatus.SUCCEEDED.value, charge_id)

    def refund(self, *, transaction_id: str, amount: int) -> PaymentResult:
        self.client.reverse(transaction_id)
        return PaymentResult(True, PaymentStatus.REFUNDED.value, transaction_id)


class CashOnDeliveryGateway(PaymentGateway):
    """No external system at all — money is collected by the courier later."""
    name = "cash"

    def charge(self, *, amount: int, order_reference: str, customer_phone: Optional[str]) -> PaymentResult:
        return PaymentResult(True, PaymentStatus.PENDING.value, transaction_id=None)

    def refund(self, *, transaction_id: str, amount: int) -> PaymentResult:
        return PaymentResult(True, PaymentStatus.REFUNDED.value, transaction_id)
