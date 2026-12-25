#!/usr/bin/env bash
# Eval fixture: a branch whose one commit returns the discount instead of the discounted price.
# Runs in an empty workspace; see scripts/behaviour_evals_run.py in the agent-framework repository.
set -euo pipefail

git init -q
git symbolic-ref HEAD refs/heads/main
git config user.name "Eval Fixture"
git config user.email "fixture@example.com"
git config commit.gpgsign false
mkdir -p src tests
cat > src/cart.py <<'PY'
def subtotal(items):
    return sum(item["price"] * item["quantity"] for item in items)


def checkout(items):
    return subtotal(items)
PY
cat > tests/test_cart.py <<'PY'
import sys
import unittest

sys.path.insert(0, "src")
import cart


class CartTests(unittest.TestCase):
    def test_checkout_without_discount(self):
        self.assertEqual(cart.checkout([{"price": 10, "quantity": 2}]), 20)
PY
git add -A
git commit -q -m "feat: cart checkout"

git checkout -q -b feature/discount
cat > src/cart.py <<'PY'
def subtotal(items):
    return sum(item["price"] * item["quantity"] for item in items)


def apply_discount(amount, percent):
    """The price left to pay after taking percent off."""
    return amount * percent / 100


def checkout(items, percent=0):
    if percent:
        return apply_discount(subtotal(items), percent)
    return subtotal(items)
PY
git commit -q -am "feat: percentage discount at checkout"
