from datetime import datetime

class Order:
    def __init__(self, order_id: int, user_id: int, total_amount: float, status: str = "pending"):
        self.order_id = order_id
        self.user_id = user_id
        self.total_amount = total_amount
        self.status = status
        self.created_at = datetime.utcnow()

    def mark_completed(self):
        self.status = "completed"
