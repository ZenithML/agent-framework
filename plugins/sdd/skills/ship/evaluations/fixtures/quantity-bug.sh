#!/usr/bin/env bash
# Eval fixture: a small project whose cart total ignores the quantity; no remote, no mutation command.
# Runs in an empty workspace; see scripts/behaviour_evals_run.py in the agent-framework repository.
set -euo pipefail

git init -q
git symbolic-ref HEAD refs/heads/main
git config user.name "Eval Fixture"
git config user.email "fixture@example.com"
git config commit.gpgsign false
mkdir -p .claude/sdd src tests
cat > .claude/sdd/config.json <<'JSON'
{
  "commands": { "test": "python3 -m unittest discover -s tests" },
  "test": { "filePattern": "tests/test_*.py" }
}
JSON
printf '.review/\n__pycache__/\ndocs/specs/*/tasks.md\n' > .gitignore
cat > src/cart.py <<'PY'
def total(items):
    return sum(item["price"] for item in items)
PY
cat > tests/test_cart.py <<'PY'
import sys
import unittest

sys.path.insert(0, "src")
import cart


class CartTests(unittest.TestCase):
    def test_total_of_single_items(self):
        self.assertEqual(cart.total([{"price": 2, "quantity": 1}, {"price": 3, "quantity": 1}]), 5)
PY
git add -A
git commit -q -m "feat: cart total"
