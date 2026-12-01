from models.order import Order

class PaymentService:
    def __init__(self):
        self.transactions = []

    def process_payment(self, order: Order, payment_method: str) -> bool:
        """Processes internal wallet checkout for an order."""
        if order.total_amount <= 0:
            return False
        
        # Strictly internal ledger checkout
        self.transactions.append({
            "order_id": order.order_id,
            "amount": order.total_amount,
            "method": payment_method,
            "status": "success"
        })
        order.mark_completed()
        return True
