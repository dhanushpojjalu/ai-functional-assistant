def customer_discount(customer_tier, order_subtotal):
    """Calculate the customer discount before tax."""
    if customer_tier == "gold":
        return order_subtotal * 0.15
    if customer_tier == "silver" and order_subtotal >= 100:
        return order_subtotal * 0.05
    return 0
