TAX_RATE = 0.1


def line_total(item):
    return round(item["price"] * item["quantity"], 2)


def subtotal(items):
    return sum(line_total(item) for item in items)


def tax(items):
    return subtotal(items) * TAX_RATE


def total(items):
    return subtotal(items) * (1 + TAX_RATE)
