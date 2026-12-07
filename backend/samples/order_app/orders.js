export function validateOrder(order) {
  if (!order.customerId) return "Customer is required";
  if (!order.items.length) return "At least one item is required";
  if (order.items.some(item => item.quantity < 1)) return "Item quantities must be positive";
  return null;
}
