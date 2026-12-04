"""Deterministic c35 candidate materialization for the existing cg/joint plugin."""
from __future__ import annotations

import copy
import hashlib
import json
import math
from pathlib import Path
from typing import Callable, Mapping

from .optimization import (COEFFICIENT_BOUNDS, FORBIDDEN_COEFFICIENTS,
                           canonical_candidate, canonical_json)
from .symbolic_execution import (BYTECODE_VERSION, compile_symbolic_form,
                                 validate_symbolic_domain)


ROOT = Path(__file__).resolve().parents[1]
MODE_SPEC_PATH = ROOT / "protocols/c35-radial-modes-v1.json"
RADIAL_NAMES = ("radial_core", "radial_first_shell", "radial_shell_balance", "radial_tail")


def _has_tetrahedral_square_factor(node: object) -> bool:
    """Return true when an angular correction is explicitly proportional to (cos+1/3)^2."""
    target = {"op": "pow", "args": [
        {"op": "add", "args": ["cos_theta", 1.0 / 3.0]}, 2,
    ]}
    if node == target:
        return True
    return (isinstance(node, dict) and node.get("op") == "mul"
            and any(child == target for child in node.get("args", [])))


def load_mode_spec(path: Path = MODE_SPEC_PATH) -> dict:
    spec = json.loads(Path(path).read_text())
    if spec.get("kind") != "c35-radial-mode-specification" or spec.get("basis") != "piecewise-cubic-smoothstep":
        raise ValueError("unsupported radial-mode specification")
    if set(spec.get("modes", {})) != set(RADIAL_NAMES):
        raise ValueError("radial-mode specification has the wrong mode set")
    return spec


def _smooth_lobe(knots: list[float], lobe: Mapping[str, object]) -> Callable[[float], tuple[float, float]]:
    left, peak, right = (knots[int(lobe[key])] for key in ("left_knot", "peak_knot", "right_knot"))
    sign = float(lobe["sign"])
    if not left < peak < right or abs(sign) != 1.0:
        raise ValueError("radial lobe requires ordered knots and sign +/-1")

    def value_derivative(radius: float) -> tuple[float, float]:
        if radius <= left or radius >= right:
            return 0.0, 0.0
        if radius <= peak:
            width, t = peak - left, (radius - left) / (peak - left)
            return sign * (3 * t * t - 2 * t * t * t), sign * (6 * t - 6 * t * t) / width
        width, t = right - peak, (right - radius) / (right - peak)
        return sign * (3 * t * t - 2 * t * t * t), -sign * (6 * t - 6 * t * t) / width

    return value_derivative


def radial_mode_functions(knots: list[float], spec: Mapping[str, object] | None = None) -> dict[str, Callable[[float], tuple[float, float]]]:
    spec = dict(spec or load_mode_spec())
    result = {}
    for name in RADIAL_NAMES:
        lobes = [_smooth_lobe(knots, item) for item in spec["modes"][name]["lobes"]]

        def combined(radius: float, lobes=lobes) -> tuple[float, float]:
            values = [function(radius) for function in lobes]
            return sum(item[0] for item in values), sum(item[1] for item in values)

        result[name] = combined
    return result


def _hermite_coefficients(left: float, right: float, y0: float, d0: float,
                          y1: float, d1: float) -> list[float]:
    """Descending cubic coefficients in z=r-left."""
    width = right - left
    cubic = (2 * y0 - 2 * y1 + width * (d0 + d1)) / width**3
    quadratic = (-3 * y0 + 3 * y1 - width * (2 * d0 + d1)) / width**2
    return [cubic, quadratic, d0, y0]


def radial_mode_coefficients(knots: list[float], spec: Mapping[str, object] | None = None) -> dict[str, list[list[float]]]:
    functions = radial_mode_functions(knots, spec)
    result = {}
    for name, function in functions.items():
        segments = []
        for left, right in zip(knots, knots[1:]):
            y0, d0 = function(left)
            y1, d1 = function(right)
            segments.append(_hermite_coefficients(left, right, y0, d0, y1, d1))
        result[name] = segments
    return result


def _baseline_segments(model: Mapping[str, object]) -> list[list[float]]:
    columns = model["pair_coefficients_descending"]
    if len(columns) != 4 or len({len(column) for column in columns}) != 1:
        raise ValueError("baseline radial coefficients must have four equal columns")
    return [[float(columns[degree][segment]) for degree in range(4)] for segment in range(len(columns[0]))]


def materialize_candidate(candidate: Mapping[str, object], baseline: Mapping[str, object],
                          *, mode_spec: Mapping[str, object] | None = None) -> dict:
    """Create model JSON and plugin parameter bytes without writing mutable files."""
    phase = "symbolic" if isinstance(candidate.get("symbolic_form"), dict) else "coefficients"
    validated = canonical_candidate(candidate, phase=phase)
    values = validated["coefficients"]
    model = copy.deepcopy(dict(baseline))
    knots = [float(value) for value in model["pair_knots_A"]]
    segments = _baseline_segments(model)
    resolved_spec = dict(mode_spec or load_mode_spec())
    corrections = radial_mode_coefficients(knots, resolved_spec)
    for name in RADIAL_NAMES:
        amplitude = float(values.get(name, 0.0))
        for segment, delta in zip(segments, corrections[name]):
            for degree in range(4):
                segment[degree] += amplitude * delta[degree]
    model["pair_coefficients_descending"] = [
        [segments[segment][degree] for segment in range(len(segments))] for degree in range(4)
    ]

    embedding = model["embedding"]
    undercoordination = model["undercoordination"]
    angular_poly = model["angular_polynomial"]
    for name in ("K1", "K2", "h4", "n0", "rd"):
        if name in values:
            embedding[name] = float(values[name])
    if "A4" in values:
        undercoordination["A4"] = float(values["A4"])
    if "A3" in values:
        undercoordination["A3"] = float(values["A3"])
    if "l0" in values:
        angular_poly["l0"] = float(values["l0"])
    for name in ("l1", "l2"):
        if name in values:
            angular_poly[name] = float(values[name])
    if "h3" in values:
        embedding["h3"] = float(values["h3"])
    angular_scale = float(values.get("angular_scale", 1.0))
    q_factor = angular_scale ** 0.25
    model["angular_weight"]["coefficients_ascending"] = [
        float(value) * q_factor for value in model["angular_weight"]["coefficients_ascending"]
    ]
    model["c35_materialization"] = {
        "candidate_id": hashlib.sha256(canonical_json(validated)).hexdigest(),
        "mode_spec": resolved_spec.get("name"),
        "mode_spec_sha256": hashlib.sha256(canonical_json(resolved_spec)).hexdigest(),
        "radial_amplitudes_kJ_mol": {name: float(values.get(name, 0.0)) for name in RADIAL_NAMES},
        "angular_scale": angular_scale,
    }
    if phase == "symbolic":
        compiled = compile_symbolic_form(validated["symbolic_form"], parameters=set(values))
        new_parameters = set(values) - set(COEFFICIENT_BOUNDS) - FORBIDDEN_COEFFICIENTS
        unused = new_parameters - set(compiled.parameters)
        if unused:
            raise ValueError(f"unused symbolic coefficients: {sorted(unused)}")
        symbolic_ast_bytes = canonical_json(compiled.ast)
        bytecode = compiled.bytecode(values)
        domain_validation = validate_symbolic_domain(
            compiled, values, pair_cutoff=float(knots[-1]))
        coordination_guard = compiled.scope in {"coordination", "angular"}
        stiffness_guard = (compiled.scope == "angular"
                           and _has_tetrahedral_square_factor(compiled.correction_ast))
        runtime_guard = {
            "fail_closed": True,
            "maximum_coordination": (float(domain_validation["domain"]["coordination"][1])
                                     if coordination_guard else None),
            "minimum_effective_angular_stiffness_kJ_mol": (0.0 if stiffness_guard else None),
            "coordination_guard": coordination_guard,
            "effective_angular_stiffness_guard": stiffness_guard,
        }
        model["c35_materialization"]["symbolic_execution"] = {
            "schema_version": 1,
            "ast": compiled.ast,
            "ast_sha256": hashlib.sha256(symbolic_ast_bytes).hexdigest(),
            "scope": compiled.scope,
            "aggregation_contract": compiled.contract(),
            "correction_ast": compiled.correction_ast,
            "parameters": list(compiled.parameters),
            "node_count": compiled.node_count,
            "maximum_depth": compiled.maximum_depth,
            "reference_backend": "waterpot-symbolic-reference-v1",
            "bytecode_version": BYTECODE_VERSION,
            "bytecode": [[opcode, operand] for opcode, operand in bytecode],
            "bytecode_sha256": hashlib.sha256(canonical_json(bytecode)).hexdigest(),
            "domain_validation": domain_validation,
            "runtime_guard": runtime_guard,
            "md_backend": "cg-joint-symbolic-v1",
            "md_backend_ready": True,
        }
    model_bytes = canonical_json(model) + b"\n"
    parameter_bytes = serialize_parameter_file(model)
    return {
        "candidate_id": model["c35_materialization"]["candidate_id"],
        "model": model, "model_bytes": model_bytes, "parameter_bytes": parameter_bytes,
        "model_sha256": hashlib.sha256(model_bytes).hexdigest(),
        "parameter_sha256": hashlib.sha256(parameter_bytes).hexdigest(),
    }


def _numbers(values) -> str:
    return " ".join(format(float(value), ".17g") for value in values)


def serialize_parameter_file(model: Mapping[str, object]) -> bytes:
    """Serialize exactly the token grammar consumed by cg_moment.cpp::coeff."""
    knots = model["pair_knots_A"]
    segments = _baseline_segments(model)
    embedding, under = model["embedding"], model["undercoordination"]
    coord, angular = model["angular_coordination"], model["angular_polynomial"]
    q = model["angular_weight"]["coefficients_ascending"]
    lines = [
        f"{len(knots)} {format(float(model['lambda_kJ_mol']), '.17g')} {format(float(model['angular_cutoff_A']), '.17g')}",
        _numbers(knots), _numbers(value for segment in segments for value in segment),
        _numbers([embedding["K2"], embedding["K1"], embedding["n0"], embedding["rd"]]),
        _numbers([under["A3"], under["A4"], under["nstar"], coord["b"], coord["nref"]]),
        f"{len(q) - 1} {_numbers(q)}",
        f"1 {_numbers([angular['l0'], angular['l1'], angular['l2'], angular['nref'], embedding['h3'], embedding['h4']])}",
    ]
    symbolic = model.get("c35_materialization", {}).get("symbolic_execution")
    if symbolic is not None:
        if not symbolic.get("md_backend_ready") or symbolic.get("scope") not in {"radial", "coordination", "angular"}:
            raise ValueError("symbolic form does not have an MD serialization backend")
        scope_code = {"radial": 1, "coordination": 2, "angular": 3}[symbolic["scope"]]
        bytecode = symbolic["bytecode"]
        guard = symbolic.get("runtime_guard", {})
        flags = (int(bool(guard.get("coordination_guard")))
                 | (2 * int(bool(guard.get("effective_angular_stiffness_guard")))))
        maximum_coordination = guard.get("maximum_coordination")
        minimum_stiffness = guard.get("minimum_effective_angular_stiffness_kJ_mol")
        lines.append(_numbers([
            int(symbolic["bytecode_version"]), scope_code, len(bytecode), flags,
            0.0 if maximum_coordination is None else maximum_coordination,
            0.0 if minimum_stiffness is None else minimum_stiffness,
        ]))
        lines.extend(f"{int(opcode)} {format(float(operand), '.17g')}" for opcode, operand in bytecode)
    return ("\n".join(lines) + "\n").encode()
