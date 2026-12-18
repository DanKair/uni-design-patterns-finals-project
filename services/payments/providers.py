"""
SIMULATED third-party SDKs.

In real life these come from pip packages written by Kaspi / a card processor.
We cannot change their method names, argument units or return formats — and
they are all DIFFERENT. That is exactly the situation the Adapter pattern solves
(see adapters.py).

Test hooks: `fail_next_calls` makes the next N calls time out, so we can
demonstrate the Retry decorator; amounts above `decline_above` are declined.
"""
import uuid


class KaspiPaySDK:
    """Pretend Kaspi Pay SDK: amounts in TIYN (1 ₸ = 100 tiyn), returns dicts with 'state'."""
    fail_next_calls = 0  # class-level so tests can flip it

    def create_invoice(self, phone: str, amount_tiyn: int, external_id: str) -> dict:
        if KaspiPaySDK.fail_next_calls > 0:
            KaspiPaySDK.fail_next_calls -= 1
            raise TimeoutError("Kaspi gateway timeout")
        return {"invoice_id": f"KSP-{uuid.uuid4().hex[:10].upper()}", "state": "PROCESSED",
                "external_id": external_id, "amount": amount_tiyn}

    def return_payment(self, invoice_id: str, amount_tiyn: int) -> dict:
        return {"invoice_id": invoice_id, "state": "RETURNED"}


class CardProcessorClient:
    """Pretend international card processor: amounts as decimal STRINGS, uses exceptions for declines."""
    fail_next_calls = 0
    decline_above = 3_000_000  # ₸ — demo "insufficient funds"

    class CardDeclined(Exception):
        pass

    def authorize_and_capture(self, amount: str, currency: str, reference: str) -> str:
        if CardProcessorClient.fail_next_calls > 0:
            CardProcessorClient.fail_next_calls -= 1
            raise ConnectionError("processor unavailable (503)")
        if float(amount) > CardProcessorClient.decline_above:
            raise CardProcessorClient.CardDeclined("insufficient_funds")
        return f"ch_{uuid.uuid4().hex[:16]}"

    def reverse(self, charge_id: str) -> bool:
        return True
