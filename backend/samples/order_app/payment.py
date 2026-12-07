def validate_payment(payment_amount, order_total, currency, order_currency):
    """Return the reason when a payment cannot be accepted."""
    if currency != order_currency:
        return "Payment currency must match the order currency"
    if payment_amount != order_total:
        return "Payment amount must match the order total"
    return None
