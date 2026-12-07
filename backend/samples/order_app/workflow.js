export const orderTransitions = {
  draft: { submit: "submitted" },
  submitted: { confirmPayment: "paid", cancel: "cancelled" },
  paid: { ship: "shipped" },
  shipped: {},
  cancelled: {},
};
