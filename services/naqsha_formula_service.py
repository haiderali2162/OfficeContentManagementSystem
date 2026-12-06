"""Safe arithmetic for user-defined Naqsha Bay/Jeem columns (NAQ-9A).

The DC rate cards already allow short formulas such as ``{rate_value} * 20``.
Bay custom columns need the same kind of expression, but the available field
names depend on the row being calculated. This module keeps the grammar
deliberately small: numbers, ``{field}`` placeholders from a caller-supplied
whitelist, parentheses, signs, and the four arithmetic operators. The
expression is parsed with :mod:`ast`; function calls, attribute access,
strings, comparisons, and every other Python construct are rejected. No
``eval``/``exec`` is used.

Values are converted to :class:`~decimal.Decimal` from their string form so a
rounded binary float is never introduced by the formula machinery.
"""

from __future__ import annotations

import ast
import re
from decimal import Decimal, InvalidOperation

_MAX_FORMULA_LENGTH = 300


class NaqshaFormulaError(ValueError):
    """Raised when a custom-column formula is not a supported expression."""


_FORMULA_BINOPS = {
    ast.Add: lambda left, right: left + right,
    ast.Sub: lambda left, right: left - right,
    ast.Mult: lambda left, right: left * right,
    ast.Div: lambda left, right: left / right,
}


def _prepare_source(expression: str) -> str:
    """Strip ``{}`` from placeholders and reject stray braces."""
    prepared = re.sub(r"\{([A-Za-z_]\w*)\}", r"\1", expression)
    if "{" in prepared or "}" in prepared:
        raise NaqshaFormulaError(
            "Use whole {field} placeholders - braces around calculations are "
            "not supported."
        )
    return prepared


def _decimal(value) -> Decimal:
    if isinstance(value, bool):
        raise NaqshaFormulaError("Only plain numbers may appear in a formula.")
    if isinstance(value, Decimal):
        return value
    try:
        result = Decimal(str(value))
    except (InvalidOperation, ValueError, TypeError) as exc:
        raise NaqshaFormulaError(
            f"'{value}' is not a usable number for a formula."
        ) from exc
    if not result.is_finite():
        raise NaqshaFormulaError("Formula values must be finite numbers.")
    return result


def _evaluate(expression: str, values: dict, allowed: set[str]) -> Decimal:
    if not isinstance(expression, str):
        raise NaqshaFormulaError("Formula must be text.")
    expression = expression.strip()
    if not expression:
        raise NaqshaFormulaError("Enter a formula expression.")
    if len(expression) > _MAX_FORMULA_LENGTH:
        raise NaqshaFormulaError(
            f"Formula must be at most {_MAX_FORMULA_LENGTH} characters."
        )

    try:
        tree = ast.parse(_prepare_source(expression), mode="eval")
    except SyntaxError as exc:
        raise NaqshaFormulaError(
            "Formula syntax is not valid: only numbers, {field} placeholders, "
            "+ - * / and ( ) are allowed."
        ) from exc

    def visit(node) -> Decimal:
        if isinstance(node, ast.Expression):
            return visit(node.body)
        if isinstance(node, ast.BinOp):
            operator_fn = _FORMULA_BINOPS.get(type(node.op))
            if operator_fn is None:
                raise NaqshaFormulaError(
                    "Only + - * / calculations are supported."
                )
            left = visit(node.left)
            right = visit(node.right)
            if isinstance(node.op, ast.Div) and right == 0:
                raise NaqshaFormulaError("A formula divides by zero.")
            return operator_fn(left, right)
        if isinstance(node, ast.UnaryOp):
            operand = visit(node.operand)
            if isinstance(node.op, ast.UAdd):
                return operand
            if isinstance(node.op, ast.USub):
                return -operand
            raise NaqshaFormulaError("Only + and - signs are supported.")
        if isinstance(node, ast.Constant):
            if isinstance(node.value, bool) or not isinstance(
                node.value, (int, float)
            ):
                raise NaqshaFormulaError(
                    "Only plain numbers may appear in a formula."
                )
            return Decimal(str(node.value))
        if isinstance(node, ast.Name):
            if node.id not in allowed:
                supported = ", ".join(
                    f"{{{name}}}" for name in sorted(allowed)
                )
                raise NaqshaFormulaError(
                    f"Unsupported placeholder {{{node.id}}}. "
                    f"Use one of: {supported}."
                )
            if node.id not in values:
                raise NaqshaFormulaError(
                    f"{{{node.id}}} is empty for this row."
                )
            return _decimal(values[node.id])
        raise NaqshaFormulaError(
            "Formulas support only numbers, {field} placeholders, "
            "+ - * / and ( )."
        )

    return visit(tree.body)


def validate_formula(expression: str, allowed_fields) -> str:
    """Validate syntax/placeholders and return the cleaned expression.

    Every allowed field is given a value of ``1`` so validation proves the
    grammar and field names without touching a real record.
    """
    allowed = {str(name) for name in allowed_fields}
    if not allowed:
        raise NaqshaFormulaError("No formula fields are available.")
    probe = {name: Decimal("1") for name in allowed}
    _evaluate(expression, probe, allowed)
    return expression.strip()


def evaluate_formula(
    expression: str, values: dict, allowed_fields
) -> Decimal:
    """Evaluate a validated formula against one Bay/Jeem row."""
    allowed = {str(name) for name in allowed_fields}
    return _evaluate(expression, values, allowed)
