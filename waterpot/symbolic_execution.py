"""Fail-closed reference execution for the c35 symbolic expression grammar.

This module is deliberately independent of LAMMPS.  It gives symbolic proposals
one deterministic numerical meaning and exact first derivatives before a form is
allowed near the compiled MD backend.
"""
from __future__ import annotations

import math
from dataclasses import dataclass
from typing import Mapping

from .optimization import canonical_symbolic_ast, canonical_json


VARIABLES = ("r", "coordination", "cos_theta")
MAXIMUM_AST_NODES = 64
MAXIMUM_AST_DEPTH = 12
MINIMUM_DIVISOR = 1e-14
MAXIMUM_ABSOLUTE_VALUE = 1e8
BYTECODE_VERSION = 1
BYTECODE_OPS = {
    "constant": 0, "r": 1, "coordination": 2, "cos_theta": 3,
    "add": 10, "sub": 11, "mul": 12, "div": 13, "pow": 14,
    "neg": 15, "exp": 16,
}


@dataclass(frozen=True)
class SymbolicValue:
    value: float
    gradient: tuple[float, float, float]

    def derivative(self, name: str) -> float:
        return self.gradient[VARIABLES.index(name)]


@dataclass(frozen=True)
class CompiledSymbolicForm:
    ast: object
    correction_ast: object
    parameters: tuple[str, ...]
    scope: str
    aggregation: str
    node_count: int
    maximum_depth: int

    def evaluate(self, *, baseline: float, r: float, coordination: float,
                 cos_theta: float, coefficients: Mapping[str, float]) -> SymbolicValue:
        missing = set(self.parameters) - set(coefficients)
        if missing:
            raise ValueError(f"missing symbolic coefficients: {sorted(missing)}")
        context = {
            "baseline": _constant(baseline),
            "r": SymbolicValue(float(r), (1.0, 0.0, 0.0)),
            "coordination": SymbolicValue(float(coordination), (0.0, 1.0, 0.0)),
            "cos_theta": SymbolicValue(float(cos_theta), (0.0, 0.0, 1.0)),
        }
        context.update({name: _constant(coefficients[name]) for name in self.parameters})
        result = _evaluate(self.ast, context)
        if not math.isfinite(result.value) or not all(map(math.isfinite, result.gradient)):
            raise ValueError("symbolic expression produced a nonfinite value or derivative")
        return result

    def evaluate_correction(self, *, r: float, coordination: float, cos_theta: float,
                            coefficients: Mapping[str, float]) -> SymbolicValue:
        """Evaluate only the additive correction used by the aggregation contract."""
        correction = CompiledSymbolicForm(
            self.correction_ast, self.correction_ast, self.parameters, self.scope,
            self.aggregation, self.node_count, self.maximum_depth)
        return correction.evaluate(baseline=0.0, r=r, coordination=coordination,
                                   cos_theta=cos_theta, coefficients=coefficients)

    def contract(self) -> dict:
        common = {
            "schema_version": 1,
            "energy_units": "kJ/mol",
            "expression": "E_baseline + delta_E",
            "scope": self.scope,
            "aggregation": self.aggregation,
        }
        if self.scope == "radial":
            common.update({
                "sum": "unique-pairs",
                "domain": "r < pair_cutoff",
                "cutoff_rule": "delta_E and d(delta_E)/dr must approach zero at pair_cutoff",
            })
        elif self.scope == "coordination":
            common.update({
                "sum": "central-sites",
                "coordination_definition": "embedding smooth coordination with cutoff rd",
            })
        else:
            common.update({
                "sum": "central-sites-and-unordered-neighbor-pairs",
                "term_weight": "w(r_ij) * w(r_ik)",
                "angle_definition": "cos_theta = unit(r_ij) dot unit(r_ik)",
                "cutoff_rule": "existing smooth angular weights enforce the spatial cutoff",
            })
        return common

    def bytecode(self, coefficients: Mapping[str, float]) -> tuple[tuple[int, float], ...]:
        """Compile the correction to deterministic postfix instructions."""
        missing = set(self.parameters) - set(coefficients)
        if missing:
            raise ValueError(f"missing symbolic coefficients: {sorted(missing)}")
        instructions: list[tuple[int, float]] = []
        _emit_bytecode(self.correction_ast, coefficients, instructions)
        if len(instructions) > MAXIMUM_AST_NODES * 2:
            raise ValueError("symbolic bytecode exceeds the execution limit")
        return tuple(instructions)


def _constant(value: float) -> SymbolicValue:
    value = float(value)
    if not math.isfinite(value):
        raise ValueError("symbolic inputs must be finite")
    return SymbolicValue(value, (0.0, 0.0, 0.0))


def _shape(node: object, depth: int = 1) -> tuple[int, int]:
    if not isinstance(node, dict):
        return 1, depth
    shapes = [_shape(child, depth + 1) for child in node["args"]]
    return 1 + sum(item[0] for item in shapes), max(item[1] for item in shapes)


def _names(node: object) -> list[str]:
    if isinstance(node, str):
        return [node]
    if not isinstance(node, dict):
        return []
    return [name for child in node["args"] for name in _names(child)]


def compile_symbolic_form(node: object, *, parameters: set[str]) -> CompiledSymbolicForm:
    """Validate, canonicalize, bound, and assign an executable evaluation scope."""
    ast = canonical_symbolic_ast(node, parameters=parameters)
    count, depth = _shape(ast)
    if count > MAXIMUM_AST_NODES:
        raise ValueError(f"symbolic AST exceeds {MAXIMUM_AST_NODES} nodes")
    if depth > MAXIMUM_AST_DEPTH:
        raise ValueError(f"symbolic AST exceeds depth {MAXIMUM_AST_DEPTH}")
    names = _names(ast)
    if names.count("baseline") != 1:
        raise ValueError("symbolic form must contain baseline exactly once")
    if not isinstance(ast, dict) or ast["op"] != "add" or "baseline" not in ast["args"]:
        raise ValueError("baseline must be a direct additive term in E_baseline + delta_E")
    correction_args = [item for item in ast["args"] if item != "baseline"]
    if not correction_args:
        raise ValueError("symbolic form must contain a nonempty additive correction")
    correction_ast = correction_args[0] if len(correction_args) == 1 else {
        "op": "add", "args": correction_args}
    _validate_execution_operations(correction_ast)
    correction_names = _names(correction_ast)
    dependencies = set(correction_names) & set(VARIABLES)
    if not dependencies:
        raise ValueError("symbolic correction must depend on r, coordination, or cos_theta")
    if dependencies <= {"r"}:
        scope, aggregation = "radial", "sum-over-unique-pairs"
    elif dependencies <= {"coordination"}:
        scope, aggregation = "coordination", "sum-over-central-sites"
    elif dependencies <= {"coordination", "cos_theta"} and "cos_theta" in dependencies:
        scope, aggregation = "angular", "weighted-sum-over-unordered-neighbor-pairs"
    else:
        raise ValueError(f"unsupported mixed symbolic scope: {sorted(dependencies)}")
    # Force traversal now so malformed canonical objects cannot reach evaluation.
    canonical_json(ast)
    referenced_parameters = tuple(sorted(set(correction_names) & parameters))
    return CompiledSymbolicForm(ast, correction_ast, referenced_parameters, scope,
                                aggregation, count, depth)


def validate_symbolic_domain(form: CompiledSymbolicForm, coefficients: Mapping[str, float],
                             *, pair_cutoff: float, maximum_coordination: float = 16.0) -> dict:
    """Deterministically probe the complete declared execution domain."""
    if form.scope == "radial":
        points = ((pair_cutoff * index / 512, 0.0, 0.0) for index in range(513))
    elif form.scope == "coordination":
        points = ((0.0, maximum_coordination * index / 512, 0.0) for index in range(513))
    else:
        points = ((0.0, maximum_coordination * ni / 64, -1.0 + 2.0 * ci / 80)
                  for ni in range(65) for ci in range(81))
    count, maximum_value, maximum_gradient = 0, 0.0, 0.0
    for radius, coordination, cosine in points:
        result = form.evaluate_correction(r=radius, coordination=coordination,
                                          cos_theta=cosine, coefficients=coefficients)
        count += 1
        maximum_value = max(maximum_value, abs(result.value))
        maximum_gradient = max(maximum_gradient, *(abs(value) for value in result.gradient))
        if maximum_value > MAXIMUM_ABSOLUTE_VALUE or maximum_gradient > MAXIMUM_ABSOLUTE_VALUE:
            raise ValueError("symbolic expression exceeds the static value or derivative limit")
    return {
        "domain": {"r_A": [0.0, float(pair_cutoff)],
                   "coordination": [0.0, float(maximum_coordination)],
                   "cos_theta": [-1.0, 1.0]},
        "samples": count,
        "maximum_absolute_value_kJ_mol": maximum_value,
        "maximum_absolute_gradient": maximum_gradient,
        "limit": MAXIMUM_ABSOLUTE_VALUE,
    }


def _physical_dependencies(node: object) -> set[str]:
    return set(_names(node)) & set(VARIABLES)


def _validate_execution_operations(node: object) -> None:
    if not isinstance(node, dict):
        return
    op, args = node["op"], node["args"]
    if op == "div" and _physical_dependencies(args[1]):
        raise ValueError("symbolic division denominator cannot depend on physical variables")
    if op == "pow":
        exponent = args[1]
        if (not isinstance(exponent, (int, float)) or isinstance(exponent, bool)
                or not float(exponent).is_integer() or not 0 <= int(exponent) <= 8):
            raise ValueError("symbolic power requires a literal integer exponent from 0 to 8")
    for child in args:
        _validate_execution_operations(child)


def _combine(left: SymbolicValue, right: SymbolicValue, value: float,
             left_factor: float, right_factor: float) -> SymbolicValue:
    return SymbolicValue(value, tuple(left_factor * a + right_factor * b
                                      for a, b in zip(left.gradient, right.gradient)))


def _evaluate(node: object, context: Mapping[str, SymbolicValue]) -> SymbolicValue:
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        return _constant(node)
    if isinstance(node, str):
        return context[node]
    op = node["op"]
    args = [_evaluate(child, context) for child in node["args"]]
    if op == "add":
        result = _constant(0.0)
        for item in args:
            result = _combine(result, item, result.value + item.value, 1.0, 1.0)
        return result
    if op == "mul":
        result = _constant(1.0)
        for item in args:
            result = _combine(result, item, result.value * item.value, item.value, result.value)
        return result
    if op == "sub":
        return _combine(args[0], args[1], args[0].value - args[1].value, 1.0, -1.0)
    if op == "neg":
        return SymbolicValue(-args[0].value, tuple(-x for x in args[0].gradient))
    if op == "div":
        denominator = args[1].value
        if abs(denominator) < MINIMUM_DIVISOR:
            raise ValueError("symbolic division is singular or ill-conditioned")
        return _combine(args[0], args[1], args[0].value / denominator,
                        1.0 / denominator, -args[0].value / denominator**2)
    if op == "exp":
        try:
            value = math.exp(args[0].value)
        except OverflowError as exc:
            raise ValueError("symbolic exponential overflow") from exc
        return SymbolicValue(value, tuple(value * x for x in args[0].gradient))
    if op == "pow":
        base, exponent = args
        if any(exponent.gradient):
            if base.value <= 0:
                raise ValueError("variable symbolic exponent requires a positive base")
            value = base.value ** exponent.value
            gradient = tuple(value * (db * exponent.value / base.value + de * math.log(base.value))
                             for db, de in zip(base.gradient, exponent.gradient))
            return SymbolicValue(value, gradient)
        try:
            value = base.value ** exponent.value
            factor = exponent.value * base.value ** (exponent.value - 1.0)
        except (OverflowError, ValueError, ZeroDivisionError) as exc:
            raise ValueError("symbolic power is outside its real finite domain") from exc
        if isinstance(value, complex) or not math.isfinite(value) or not math.isfinite(factor):
            raise ValueError("symbolic power is outside its real finite domain")
        return SymbolicValue(float(value), tuple(factor * x for x in base.gradient))
    raise AssertionError(f"unreachable symbolic operation: {op}")


def _emit_bytecode(node: object, coefficients: Mapping[str, float],
                   output: list[tuple[int, float]]) -> None:
    if isinstance(node, (int, float)) and not isinstance(node, bool):
        output.append((BYTECODE_OPS["constant"], float(node)))
        return
    if isinstance(node, str):
        if node in VARIABLES:
            output.append((BYTECODE_OPS[node], 0.0))
        else:
            output.append((BYTECODE_OPS["constant"], float(coefficients[node])))
        return
    op, args = node["op"], node["args"]
    _emit_bytecode(args[0], coefficients, output)
    if op in {"neg", "exp"}:
        output.append((BYTECODE_OPS[op], 0.0))
        return
    for child in args[1:]:
        _emit_bytecode(child, coefficients, output)
        output.append((BYTECODE_OPS[op], 0.0))
