from __future__ import annotations

import ast
import operator
from decimal import Decimal, InvalidOperation
from typing import Any


class FormulaError(Exception):
    pass


ALLOWED_BINOPS = {
    ast.Add: operator.add,
    ast.Sub: operator.sub,
    ast.Mult: operator.mul,
    ast.Div: operator.truediv,
    ast.Pow: operator.pow,
}
ALLOWED_UNARYOPS = {
    ast.UAdd: operator.pos,
    ast.USub: operator.neg,
}


def validate_formula(formula: str, allowed_names: set[str]) -> set[str]:
    try:
        tree = ast.parse(formula, mode="eval")
    except SyntaxError as exc:
        raise FormulaError(f"invalid formula syntax: {exc.msg}") from exc
    names: set[str] = set()
    for node in ast.walk(tree):
        if isinstance(node, ast.Name):
            names.add(node.id)
            if node.id not in allowed_names:
                raise FormulaError(f"unknown formula name: {node.id}")
        elif isinstance(node, ast.BinOp) and type(node.op) not in ALLOWED_BINOPS:
            raise FormulaError(f"operator is not allowed: {type(node.op).__name__}")
        elif isinstance(node, ast.UnaryOp) and type(node.op) not in ALLOWED_UNARYOPS:
            raise FormulaError(f"operator is not allowed: {type(node.op).__name__}")
        elif isinstance(
            node,
            (
                ast.Expression,
                ast.BinOp,
                ast.UnaryOp,
                ast.Load,
                ast.Constant,
                ast.Name,
                ast.Add,
                ast.Sub,
                ast.Mult,
                ast.Div,
                ast.Pow,
                ast.UAdd,
                ast.USub,
            ),
        ):
            continue
        else:
            raise FormulaError(f"formula node is not allowed: {type(node).__name__}")
    return names


def evaluate_formula(formula: str, values: dict[str, Any]) -> float | None:
    tree = ast.parse(formula, mode="eval")
    result = _eval_node(tree.body, values)
    return _to_float(result)


def _eval_node(node: ast.AST, values: dict[str, Any]) -> Decimal:
    if isinstance(node, ast.Constant):
        return _to_decimal(node.value)
    if isinstance(node, ast.Name):
        return _to_decimal(values.get(node.id))
    if isinstance(node, ast.UnaryOp) and type(node.op) in ALLOWED_UNARYOPS:
        return ALLOWED_UNARYOPS[type(node.op)](_eval_node(node.operand, values))
    if isinstance(node, ast.BinOp) and type(node.op) in ALLOWED_BINOPS:
        left = _eval_node(node.left, values)
        right = _eval_node(node.right, values)
        if isinstance(node.op, ast.Div) and right == 0:
            raise FormulaError("division by zero")
        return ALLOWED_BINOPS[type(node.op)](left, right)
    raise FormulaError(f"formula node is not allowed: {type(node).__name__}")


def _to_decimal(value: Any) -> Decimal:
    if value in (None, ""):
        raise FormulaError("missing numeric value")
    try:
        return Decimal(str(value))
    except (InvalidOperation, ValueError) as exc:
        raise FormulaError(f"not numeric: {value}") from exc


def _to_float(value: Decimal) -> float | None:
    try:
        return float(value)
    except (InvalidOperation, ValueError, OverflowError):
        return None
