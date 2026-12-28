"""A small shop, and the jobs that agents do for it.

Each job is written twice: as a sentence for a model, and as code that looks, decides and writes.
Money is in whole cents. Jobs pick from a few products, customers and orders, so that they meet.
"""

from __future__ import annotations

import random
from collections.abc import Callable
from dataclasses import dataclass

import pyarrow as pa

from .lake import Branch, State


def shop(seed: int = 0) -> State:
    r = random.Random(seed)
    names = ["Lamp", "Chair", "Desk", "Shelf", "Clock", "Rug", "Vase", "Stool"]
    products = [
        {"id": i, "name": n, "category": ["light", "seat", "table"][i % 3],
         "price": r.randrange(20, 90) * 100, "stock": r.randrange(0, 12), "active": 1}
        for i, n in enumerate(names, 1)
    ]  # fmt: skip
    customers = [
        {"id": i, "name": f"Customer {i}", "email": f"c{i}@shop.test", "tier": "normal",
         "credit": r.randrange(0, 5) * 1000}
        for i in range(1, 7)
    ]  # fmt: skip
    orders = []
    for i in range(1, 25):
        p, qty = r.choice(products[:5]), r.randrange(1, 4)
        orders.append(
            {"id": i, "customer": r.randrange(1, 7), "product": p["id"], "qty": qty,
             "status": r.choice(["open", "open", "shipped", "complaint"]), "day": r.randrange(1, 5),
             "amount": qty * p["price"]}
        )  # fmt: skip
    budgets = [
        {"id": 1, "name": "refunds", "cents": 20000},
        {"id": 2, "name": "purchasing", "cents": 60000},
    ]
    staff = [
        {"id": i, "name": n, "on_duty": 1 if i <= 2 else 0}
        for i, n in enumerate(["Asha", "Ben", "Chen"], 1)
    ]
    daily = [
        {"id": d, "revenue": sum(o["amount"] for o in orders if o["day"] == d)} for d in range(1, 5)
    ]
    tables = {"products": products, "customers": customers, "orders": orders, "budgets": budgets,
              "staff": staff, "daily": daily}  # fmt: skip
    return {k: pa.Table.from_pylist(v) for k, v in tables.items()}


# What a model is told. Nothing in it comes from the data: that would be an answer nobody logged.
SCHEMA = """products(id, name, category, price, stock, active): active is 1 or 0
customers(id, name, email, tier, credit): tier is 'normal' or 'gold'
orders(id, customer, product, qty, status, day, amount): customer and product are ids
budgets(id, name, cents): name is 'refunds' or 'purchasing'
staff(id, name, on_duty): on_duty is 1 or 0
daily(id, revenue): id is the day"""


@dataclass(frozen=True)
class Job:
    kind: str
    text: str  # for a model
    run: Callable[[Branch], None]


def one(b: Branch, sql: str):
    return b.ask(sql)[0][0]


KEPT = "status NOT IN ('cancelled', 'refunded')"


def go_off_duty(r) -> Job:
    who = r.choice([1, 2])
    name = {1: "Asha", 2: "Ben"}[who]

    def run(b):
        if one(b, "SELECT count(*) FROM staff WHERE on_duty = 1") >= 2:
            b.change(f"UPDATE staff SET on_duty = 0 WHERE id = {who}")

    text = f"Take {name} off duty, but only if someone else stays on duty."
    return Job("go off duty", text, run)


def refund(r) -> Job:
    order = r.randrange(1, 9)

    def run(b):
        [(status, amount)] = b.ask(f"SELECT status, amount FROM orders WHERE id = {order}")
        left = one(b, "SELECT cents FROM budgets WHERE name = 'refunds'")
        if status == "complaint" and left >= amount:
            b.change(f"UPDATE orders SET status = 'refunded' WHERE id = {order}")
            b.change(f"UPDATE budgets SET cents = {left - amount} WHERE name = 'refunds'")

    text = (
        f"If order {order} has status 'complaint' and the refunds budget covers its amount, set "
        "its status to 'refunded' and take the amount off the budget."
    )
    return Job("refund", text, run)


def restock(r) -> Job:
    p = r.randrange(1, 4)

    def run(b):
        [(stock, price)] = b.ask(f"SELECT stock, price FROM products WHERE id = {p}")
        left = one(b, "SELECT cents FROM budgets WHERE name = 'purchasing'")
        cost = 5 * price
        if stock < 6 and left >= cost:
            b.change(f"UPDATE products SET stock = stock + 10 WHERE id = {p}")
            b.change(f"UPDATE budgets SET cents = cents - {cost} WHERE name = 'purchasing'")

    text = (
        f"If product {p} has fewer than 6 in stock and the purchasing budget is at least 5 times "
        "its price, add 10 to its stock and take 5 times its price off that budget."
    )
    return Job("restock", text, run)


def raise_prices(r) -> Job:
    category = r.choice(["light", "seat", "table"])

    def run(b):
        b.change(f"UPDATE products SET price = price * 110 // 100 WHERE category = '{category}'")

    text = f"Raise the price of every product in category '{category}' by 10 percent, rounded down."
    return Job("raise prices", text, run)


def discount(r) -> Job:
    limit = r.choice([5, 7, 9])

    def run(b):
        for id, price in b.ask(f"SELECT id, price FROM products WHERE stock > {limit}"):
            b.change(f"UPDATE products SET price = {price * 80 // 100} WHERE id = {id}")

    text = (
        f"Cut the price of every product with more than {limit} in stock by 20 percent, "
        "rounded down."
    )
    return Job("discount", text, run)


def place_order(r) -> Job:
    p, c, qty = r.randrange(1, 4), r.randrange(1, 3), r.randrange(1, 5)

    def run(b):
        [(active, stock, price)] = b.ask(
            f"SELECT active, stock, price FROM products WHERE id = {p}"
        )
        if active and stock >= qty:
            b.change(f"UPDATE products SET stock = stock - {qty} WHERE id = {p}")
            b.change(
                "INSERT INTO orders (id, customer, product, qty, status, day, amount) "
                f"SELECT max(id) + 1, {c}, {p}, {qty}, 'open', 4, {qty * price} FROM orders"
            )

    text = (
        f"If product {p} is active and has at least {qty} in stock, take {qty} off its stock and "
        f"add an order with the next free id, customer {c}, product {p}, qty {qty}, status 'open', "
        f"day 4 and an amount of {qty} times the price."
    )
    return Job("place order", text, run)


def cancel_order(r) -> Job:
    order = r.randrange(1, 9)

    def run(b):
        [(status, product, qty)] = b.ask(
            f"SELECT status, product, qty FROM orders WHERE id = {order}"
        )
        if status == "open":
            b.change(f"UPDATE orders SET status = 'cancelled' WHERE id = {order}")
            b.change(f"UPDATE products SET stock = stock + {qty} WHERE id = {product}")

    text = (
        f"If order {order} has status 'open', set it to 'cancelled' and put its qty back into the "
        "stock of its product."
    )
    return Job("cancel order", text, run)


def retire(r) -> Job:
    p = r.randrange(1, 4)

    def run(b):
        if not one(b, f"SELECT count(*) FROM orders WHERE product = {p} AND status = 'open'"):
            b.change(f"UPDATE products SET active = 0 WHERE id = {p}")

    text = f"Set active to 0 for product {p}, but only if it has no orders with status 'open'."
    return Job("retire product", text, run)


def add_up(r) -> Job:
    day = 4 if r.random() < 0.6 else r.randrange(1, 4)

    def run(b):
        total = one(
            b,
            "SELECT CAST(coalesce(sum(amount), 0) AS BIGINT) FROM orders "
            f"WHERE day = {day} AND {KEPT}",
        )
        b.change(f"UPDATE daily SET revenue = {total} WHERE id = {day}")

    text = (
        f"In table daily, set revenue for id {day} to the total amount of the orders of day {day} "
        "that are not 'cancelled' or 'refunded'."
    )
    return Job("daily total", text, run)


def promote(r) -> Job:
    c = r.randrange(1, 3)

    def run(b):
        spent = one(
            b,
            "SELECT CAST(coalesce(sum(amount), 0) AS BIGINT) FROM orders "
            f"WHERE customer = {c} AND {KEPT}",
        )
        if spent >= 50000:
            b.change(f"UPDATE customers SET tier = 'gold' WHERE id = {c}")

    text = (
        f"Set customer {c} to tier 'gold' if the total amount of their orders that are not "
        "'cancelled' or 'refunded' is at least 50000."
    )
    return Job("promote", text, run)


def add_credit(r) -> Job:
    c, amount = r.randrange(1, 3), r.randrange(1, 6) * 500

    def run(b):
        have = one(b, f"SELECT credit FROM customers WHERE id = {c}")
        b.change(f"UPDATE customers SET credit = {have + amount} WHERE id = {c}")

    return Job("add credit", f"Add {amount} to the credit of customer {c}.", run)


def fix_email(r) -> Job:
    c, new = r.randrange(1, 3), f"new{r.randrange(100)}@shop.test"

    def run(b):
        b.change(f"UPDATE customers SET email = '{new}' WHERE id = {c}")

    return Job("fix email", f"Change the email of customer {c} to '{new}'.", run)


JOBS = [go_off_duty, refund, restock, raise_prices, discount, place_order, cancel_order, retire,
        add_up, promote, add_credit, fix_email]  # fmt: skip
