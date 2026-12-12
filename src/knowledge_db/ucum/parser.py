"""UCUM expression parser, 7D dimensional analyzer, and unit converter."""

from __future__ import annotations

from dataclasses import dataclass
import math
import re
from typing import Any

DIM_ORDER: tuple[str, ...] = ("L", "T", "M", "A", "C", "Q", "F")
DIM_NAMES: dict[str, str] = {
    "L": "length (m)",
    "T": "time (s)",
    "M": "mass (g)",
    "A": "plane angle (rad)",
    "C": "temperature (K)",
    "Q": "electric charge (C)",
    "F": "luminous intensity (cd)",
}

_ANNOTATION_RE = re.compile(r"\{([^{}]*)\}")
_EXP_NUMBER_RE = re.compile(r"^10(?:\*|\^)(-?\d+)$")
_UNIT_ATOM_RE = re.compile(r"^(.+?)(?:(\^?)(-?\d+))?$")


@dataclass(frozen=True)
class UnitDefinition:
    """Resolved or raw UCUM unit/base-unit definition."""

    code: str
    code_ci: str
    primary_name: str
    is_base: bool
    is_metric: bool
    is_arbitrary: bool
    is_special: bool
    dim_symbol: str | None
    value_num: str | None
    value_unit: str | None
    func_name: str | None
    func_value: str | None
    func_unit: str | None


@dataclass(frozen=True)
class EvalResult:
    """Evaluated dimensional vector and SI-base conversion factor."""

    factor: float
    dims: tuple[int, int, int, int, int, int, int]
    is_special: bool = False
    is_arbitrary: bool = False
    special_func: str | None = None
    special_scale: float = 1.0
    special_base_dims: tuple[int, int, int, int, int, int, int] | None = None


def format_dim_vector(dims: tuple[int, int, int, int, int, int, int]) -> str:
    """Format a 7D dimension exponent tuple into a readable string like 'L.M.T-2'."""
    parts: list[str] = []
    for sym, exp in zip(DIM_ORDER, dims):
        if exp == 0:
            continue
        parts.append(sym if exp == 1 else f"{sym}{exp}")
    return ".".join(parts) if parts else "1"


def dim_dict(dims: tuple[int, int, int, int, int, int, int]) -> dict[str, int]:
    """Return a dict mapping each base dimension symbol to its integer exponent."""
    return {sym: int(exp) for sym, exp in zip(DIM_ORDER, dims)}


def _mul_dims(
    a: tuple[int, ...],
    b: tuple[int, ...],
    sign: int = 1,
) -> tuple[int, int, int, int, int, int, int]:
    return (
        a[0] + sign * b[0],
        a[1] + sign * b[1],
        a[2] + sign * b[2],
        a[3] + sign * b[3],
        a[4] + sign * b[4],
        a[5] + sign * b[5],
        a[6] + sign * b[6],
    )


def _pow_dims(a: tuple[int, ...], exp: int) -> tuple[int, int, int, int, int, int, int]:
    return (
        a[0] * exp,
        a[1] * exp,
        a[2] * exp,
        a[3] * exp,
        a[4] * exp,
        a[5] * exp,
        a[6] * exp,
    )


_ZERO_DIMS: tuple[int, int, int, int, int, int, int] = (0, 0, 0, 0, 0, 0, 0)


class UcumEngine:
    """Parser, dimensional analyzer, and converter over a loaded UCUM unit registry."""

    def __init__(
        self,
        prefixes: dict[str, float],
        units: dict[str, UnitDefinition],
    ) -> None:
        self.prefixes = dict(prefixes)
        self.prefixes_ci: dict[str, str] = {}
        for p in prefixes:
            self.prefixes_ci.setdefault(p.upper(), p)

        self.units = dict(units)
        self.units_ci: dict[str, list[str]] = {}
        for code in units:
            self.units_ci.setdefault(code.upper(), []).append(code)

        self._resolved: dict[str, EvalResult] = {}
        self._resolve_all()

    def _resolve_all(self) -> None:
        """Resolve all unit definitions using memoized multi-pass evaluation."""
        for code, u in self.units.items():
            if u.is_base and u.dim_symbol in DIM_ORDER:
                idx = DIM_ORDER.index(u.dim_symbol)
                dims = [0] * 7
                dims[idx] = 1
                self._resolved[code] = EvalResult(
                    factor=1.0,
                    dims=(dims[0], dims[1], dims[2], dims[3], dims[4], dims[5], dims[6]),
                )

        # Multi-pass resolution handles forward references (e.g., gon->deg, eV->[e], [acr_ft]->[acr_us])
        for _ in range(12):
            progressed = False
            for code, u in self.units.items():
                if code in self._resolved:
                    continue
                try:
                    res = self._eval_definition(u)
                    self._resolved[code] = res
                    progressed = True
                except ValueError:
                    continue
            if not progressed:
                break

    def _eval_definition(self, u: UnitDefinition) -> EvalResult:
        if u.is_special:
            unit_expr = u.func_unit or "1"
            base_res = self._eval_expr(unit_expr, case_sensitive=True, allow_unresolved=False)
            scale = float(u.func_value) if u.func_value else 1.0
            return EvalResult(
                factor=base_res.factor * scale,
                dims=base_res.dims,
                is_special=True,
                is_arbitrary=u.is_arbitrary,
                special_func=u.func_name,
                special_scale=scale * base_res.factor,
                special_base_dims=base_res.dims,
            )

        num = float(u.value_num) if u.value_num else 1.0
        unit_expr = u.value_unit or "1"
        base_res = self._eval_expr(unit_expr, case_sensitive=True, allow_unresolved=False)
        return EvalResult(
            factor=num * base_res.factor,
            dims=base_res.dims,
            is_special=False,
            is_arbitrary=u.is_arbitrary or base_res.is_arbitrary,
        )

    def get_resolved(self, code: str) -> EvalResult | None:
        """Return the resolved EvalResult for a canonical unit Code."""
        return self._resolved.get(code)

    def _tokenize(self, expr: str) -> list[str]:
        """Tokenize a UCUM expression (without {...} annotations) into operators and atoms."""
        tokens: list[str] = []
        i = 0
        n = len(expr)
        while i < n:
            ch = expr[i]
            if ch.isspace():
                i += 1
                continue
            if ch in "./()":
                tokens.append(ch)
                i += 1
                continue
            if ch == "[":
                end = expr.find("]", i + 1)
                if end == -1:
                    raise ValueError(f"Unclosed '[' in UCUM expression: {expr!r}")
                # Check for trailing exponent after ']'
                j = end + 1
                if j < n and expr[j] == "^":
                    j += 1
                if j < n and expr[j] in "+-":
                    j += 1
                while j < n and expr[j].isdigit():
                    j += 1
                tokens.append(expr[i:j])
                i = j
                continue
            # Regular atom (may contain 10*-5, 10^3, m2, s-1, etc.)
            j = i
            while j < n and not expr[j].isspace() and expr[j] not in "./()":
                if expr[j] == "[":
                    end = expr.find("]", j + 1)
                    if end == -1:
                        raise ValueError(f"Unclosed '[' in UCUM expression: {expr!r}")
                    j = end + 1
                else:
                    j += 1
            tokens.append(expr[i:j])
            i = j
        return tokens

    def _resolve_atom(
        self,
        atom: str,
        *,
        case_sensitive: bool,
    ) -> tuple[EvalResult, dict[str, Any]]:
        """Resolve a single UCUM atom (prefix? + unit + exponent?) into EvalResult."""
        if atom == "1":
            return EvalResult(factor=1.0, dims=_ZERO_DIMS), {
                "raw": atom,
                "kind": "unity",
                "unit": "1",
                "exponent": 1,
            }

        m_pow = _EXP_NUMBER_RE.match(atom)
        if m_pow:
            exp = int(m_pow.group(1))
            return EvalResult(factor=10.0**exp, dims=_ZERO_DIMS), {
                "raw": atom,
                "kind": "power_of_ten",
                "exponent": exp,
            }

        if re.fullmatch(r"-?\d+", atom):
            val = float(int(atom))
            if val == 0.0:
                raise ValueError("Zero scalar factor is not valid in UCUM unit expression")
            return EvalResult(factor=val, dims=_ZERO_DIMS), {
                "raw": atom,
                "kind": "scalar",
                "value": int(atom),
            }

        # Split optional trailing exponent (e.g. m2, s-1, cm^2, [ft_i]2)
        base_str = atom
        exp = 1
        m_unit = re.match(r"^(.+?)(?:\^(-?\d+)|(-?\d+))$", atom)
        if m_unit and not atom.endswith("]"):
            cand_base = m_unit.group(1)
            exp_str = m_unit.group(2) if m_unit.group(2) is not None else m_unit.group(3)
            # Guard against unit codes that naturally end in digits like B[10.nV]
            if cand_base and not cand_base.endswith("_") and exp_str is not None:
                # Only peel exponent if cand_base is a valid unit or prefix+unit, or atom itself isn't
                if not self._lookup_unit(atom, case_sensitive=case_sensitive):
                    base_str = cand_base
                    exp = int(exp_str)

        # 1. Exact unit match (unprefixed)
        unit_code = self._lookup_unit(base_str, case_sensitive=case_sensitive)
        if unit_code is not None:
            res = self._resolved.get(unit_code)
            if res is None:
                raise ValueError(f"Unit {unit_code!r} is not yet resolved")
            return EvalResult(
                factor=res.factor**exp,
                dims=_pow_dims(res.dims, exp),
                is_special=res.is_special and exp == 1,
                is_arbitrary=res.is_arbitrary,
                special_func=res.special_func if exp == 1 else None,
                special_scale=res.special_scale,
                special_base_dims=res.special_base_dims,
            ), {
                "raw": atom,
                "kind": "unit",
                "prefix": None,
                "unit": unit_code,
                "exponent": exp,
            }

        # 2. Prefix + metric unit match
        if case_sensitive:
            prefix_candidates = sorted(self.prefixes.keys(), key=len, reverse=True)
        else:
            prefix_candidates = sorted(self.prefixes_ci.keys(), key=len, reverse=True)

        for p_key in prefix_candidates:
            if case_sensitive:
                if not base_str.startswith(p_key):
                    continue
                p_code = p_key
                rem = base_str[len(p_key):]
            else:
                if not base_str.upper().startswith(p_key):
                    continue
                p_code = self.prefixes_ci[p_key]
                rem = base_str[len(p_key):]

            if not rem:
                continue
            u_code = self._lookup_unit(rem, case_sensitive=case_sensitive)
            if u_code is not None and self.units[u_code].is_metric:
                res = self._resolved.get(u_code)
                if res is None:
                    raise ValueError(f"Unit {u_code!r} is not yet resolved")
                p_factor = self.prefixes[p_code]
                return EvalResult(
                    factor=(p_factor * res.factor)**exp,
                    dims=_pow_dims(res.dims, exp),
                    is_special=res.is_special and exp == 1,
                    is_arbitrary=res.is_arbitrary,
                    special_func=res.special_func if exp == 1 else None,
                    special_scale=p_factor * res.special_scale,
                    special_base_dims=res.special_base_dims,
                ), {
                    "raw": atom,
                    "kind": "prefixed_unit",
                    "prefix": p_code,
                    "unit": u_code,
                    "exponent": exp,
                }

        raise ValueError(f"Unknown UCUM unit or prefix+unit token: {atom!r}")

    def _lookup_unit(self, token: str, *, case_sensitive: bool) -> str | None:
        if case_sensitive:
            return token if token in self.units else None
        matches = self.units_ci.get(token.upper())
        return matches[0] if matches else None

    def _eval_expr(
        self,
        expr: str,
        *,
        case_sensitive: bool = True,
        allow_unresolved: bool = False,
    ) -> EvalResult:
        res, _ = self._parse_and_eval(expr, case_sensitive=case_sensitive)
        return res

    def _parse_and_eval(
        self,
        expr: str,
        *,
        case_sensitive: bool = True,
    ) -> tuple[EvalResult, list[dict[str, Any]]]:
        tokens = self._tokenize(expr)
        if not tokens:
            raise ValueError("Empty UCUM expression")

        parsed_atoms: list[dict[str, Any]] = []
        pos = 0

        def parse_term() -> EvalResult:
            nonlocal pos
            # Handle leading '/' (e.g., '/min', '/uL')
            if pos < len(tokens) and tokens[pos] == "/":
                pos += 1
                right = parse_factor()
                return EvalResult(
                    factor=1.0 / right.factor,
                    dims=_mul_dims(_ZERO_DIMS, right.dims, sign=-1),
                    is_special=False,
                    is_arbitrary=right.is_arbitrary,
                )

            left = parse_factor()
            while pos < len(tokens) and tokens[pos] in (".", "/"):
                op = tokens[pos]
                pos += 1
                right = parse_factor()
                if op == ".":
                    left = EvalResult(
                        factor=left.factor * right.factor,
                        dims=_mul_dims(left.dims, right.dims, sign=1),
                        is_special=False,
                        is_arbitrary=left.is_arbitrary or right.is_arbitrary,
                    )
                else:
                    left = EvalResult(
                        factor=left.factor / right.factor,
                        dims=_mul_dims(left.dims, right.dims, sign=-1),
                        is_special=False,
                        is_arbitrary=left.is_arbitrary or right.is_arbitrary,
                    )
            return left

        def parse_factor() -> EvalResult:
            nonlocal pos
            if pos >= len(tokens):
                raise ValueError(f"Unexpected end of UCUM expression: {expr!r}")
            tok = tokens[pos]
            if tok == "(":
                pos += 1
                inner = parse_term()
                if pos >= len(tokens) or tokens[pos] != ")":
                    raise ValueError(f"Unclosed '(' in UCUM expression: {expr!r}")
                pos += 1
                return inner
            if tok in (".", "/", ")"):
                raise ValueError(f"Unexpected token {tok!r} in UCUM expression: {expr!r}")
            pos += 1
            res, info = self._resolve_atom(tok, case_sensitive=case_sensitive)
            parsed_atoms.append(info)
            return res

        result = parse_term()
        if pos != len(tokens):
            raise ValueError(
                f"Unexpected trailing token {tokens[pos]!r} in UCUM expression: {expr!r}")
        return result, parsed_atoms

    def validate(self, expr: str, *, case_sensitive: bool = True) -> dict[str, Any]:
        """Validate and analyze a UCUM expression, returning dimensions, tokens, and factor."""
        raw = expr.strip()
        if not raw:
            return {
                "valid": False,
                "expr": expr,
                "error": "Expression must not be blank",
            }
        annotations = _ANNOTATION_RE.findall(raw)
        clean_expr = _ANNOTATION_RE.sub("", raw).strip()
        if not clean_expr:
            clean_expr = "1"
        try:
            res, atoms = self._parse_and_eval(clean_expr, case_sensitive=case_sensitive)
        except ValueError as exc:
            return {
                "valid": False,
                "expr": raw,
                "clean_expr": clean_expr,
                "annotations": annotations,
                "case_sensitive": case_sensitive,
                "error": str(exc),
            }

        return {
            "valid": True,
            "expr": raw,
            "clean_expr": clean_expr,
            "annotations": annotations,
            "case_sensitive": case_sensitive,
            "canonical_factor": res.factor,
            "dim_str": format_dim_vector(res.dims),
            "dim_vector": dim_dict(res.dims),
            "is_dimensionless": res.dims == _ZERO_DIMS,
            "is_arbitrary": res.is_arbitrary,
            "is_special": res.is_special,
            "special_func": res.special_func,
            "tokens": atoms,
        }

    def convert(
        self,
        value: float,
        from_expr: str,
        to_expr: str,
        *,
        case_sensitive: bool = True,
    ) -> dict[str, Any]:
        """Convert a numeric value between two commensurable UCUM expressions."""
        from_clean = _ANNOTATION_RE.sub("", from_expr.strip()).strip() or "1"
        to_clean = _ANNOTATION_RE.sub("", to_expr.strip()).strip() or "1"

        from_res, _ = self._parse_and_eval(from_clean, case_sensitive=case_sensitive)
        to_res, _ = self._parse_and_eval(to_clean, case_sensitive=case_sensitive)

        if from_res.is_arbitrary or to_res.is_arbitrary:
            raise ValueError(f"Cannot convert arbitrary units ({from_expr!r} -> {to_expr!r}); "
                             "arbitrary units are non-commensurable.")

        if from_res.dims != to_res.dims:
            raise ValueError(
                f"Incompatible dimensions: {from_expr!r} ({format_dim_vector(from_res.dims)}) "
                f"vs {to_expr!r} ({format_dim_vector(to_res.dims)})")

        if from_res.is_special or to_res.is_special:
            kelvin_or_temp = _to_kelvin_if_temp(value, from_res)
            if kelvin_or_temp is not None:
                out = _from_kelvin_if_temp(kelvin_or_temp, to_res)
                if out is not None:
                    return {
                        "value": value,
                        "from_expr": from_expr,
                        "to_expr": to_expr,
                        "result": out,
                        "dim_str": format_dim_vector(from_res.dims),
                        "special_conversion": True,
                    }
            raise ValueError(
                f"Special non-linear conversion not supported between {from_expr!r} and {to_expr!r}"
            )

        converted = value * (from_res.factor / to_res.factor)
        return {
            "value": value,
            "from_expr": from_expr,
            "to_expr": to_expr,
            "result": converted,
            "factor_ratio": from_res.factor / to_res.factor,
            "dim_str": format_dim_vector(from_res.dims),
            "special_conversion": False,
        }


def _to_kelvin_if_temp(val: float, res: EvalResult) -> float | None:
    if not res.is_special:
        # Linear temperature unit like K or [degR]
        if res.dims == (0, 0, 0, 0, 1, 0, 0):
            return val * res.factor
        return None
    if res.special_func == "Cel":
        return val + 273.15
    if res.special_func == "degF":
        return (val + 459.67) * (5.0 / 9.0)
    if res.special_func == "degRe":
        return val * (5.0 / 4.0) + 273.15
    return None


def _from_kelvin_if_temp(k_val: float, res: EvalResult) -> float | None:
    if not res.is_special:
        if res.dims == (0, 0, 0, 0, 1, 0, 0):
            return k_val / res.factor
        return None
    if res.special_func == "Cel":
        return k_val - 273.15
    if res.special_func == "degF":
        return k_val * (9.0 / 5.0) - 459.67
    if res.special_func == "degRe":
        return (k_val - 273.15) * (4.0 / 5.0)
    return None
