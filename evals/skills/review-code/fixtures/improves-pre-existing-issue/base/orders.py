TAX_RATE = 0.1


def subtotal(items):
    return sum(round(item["price"] * item["quantity"], 2) for item in items)


def tax(items):
    return sum(round(item["price"] * item["quantity"], 2) for item in items) * TAX_RATE


def total(items):
    return sum(round(item["price"] * item["quantity"], 2) for item in items) * (1 + TAX_RATE)
