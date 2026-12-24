"""
ExpressionParser — safe formula evaluator using Python's built-in ast + eval.
No external dependencies. A formula is compiled only if everything in it is on a
list of what is allowed, and is then executed with a restricted namespace
(no builtins, only whitelisted math functions and element values).
"""
from __future__ import annotations

import ast
import difflib
import keyword
import math
import re
from collections.abc import Callable
from types import CodeType

from hydrosim.model.base import ExpressionEvaluationError


# ── What a formula may contain ──────────────────────────────────────────────────

SAFE_AST_NODES = frozenset({
    ast.Expression, ast.BinOp, ast.UnaryOp, ast.Call,
    ast.Constant, ast.Name, ast.IfExp, ast.Compare,
    ast.BoolOp, ast.Attribute, ast.keyword,
    # Operators
    ast.Add, ast.Sub, ast.Mult, ast.Div, ast.Pow, ast.Mod,
    ast.USub, ast.UAdd,
    ast.Eq, ast.NotEq, ast.Lt, ast.LtE, ast.Gt, ast.GtE,
    ast.And, ast.Or, ast.Not,
    # Context nodes that appear when walking Name/Attribute nodes
    ast.Load,
})

_NUMBER_TYPES = (bool, int, float)

# ── Math function namespace ───────────────────────────────────────────────────


def _round(number: float, digits: int | None = None) -> float:
    # Of a float: rounding a whole number to a huge power of ten never returns
    return round(float(number), digits)


def _power(base: float, exponent: float) -> float:
    # In floats: a huge power of whole numbers never returns, of floats it overflows
    return float(base) ** float(exponent)


def _whole(number: float) -> float:
    # The digits of round() as a calculation: 2 ** 1 is 2.0, and round() takes only 2
    return int(number) if isinstance(number, float) and number.is_integer() else number


SAFE_FUNCTIONS: dict[str, object] = {
    "abs":   abs,
    "sqrt":  math.sqrt,
    "exp":   math.exp,
    "log":   math.log,
    "log10": math.log10,
    "sin":   math.sin,
    "cos":   math.cos,
    "tan":   math.tan,
    "min":   min,
    "max":   max,
    "round": _round,
    "floor": math.floor,
    "ceil":  math.ceil,
    "if_":   lambda cond, a, b: a if cond else b,
}
# As they are typed, because Python names them in its messages: "round() takes …"
for _name in ("round", "if_"):
    SAFE_FUNCTIONS[_name].__qualname__ = _name

# Restricted globals — no builtins at all; only our functions are available.
# A formula cannot name "__power" itself: names that start with "__" are refused.
_RESTRICTED_GLOBALS: dict[str, object] = {
    "__builtins__": {}, "__power": _power, "__whole": _whole, **SAFE_FUNCTIONS,
}

_RESERVED = frozenset(SAFE_FUNCTIONS.keys()) | {"t", "dt", "True", "False", "None"}

_NAME_RE = re.compile(r"[A-Za-z_][A-Za-z0-9_]*")


def spelling_problem(name: str) -> str:
    """Why a formula could not use something of this name, or "" if it can."""
    if not name.strip():
        return "Name is required"
    if not _NAME_RE.fullmatch(name):
        return ("Name must start with a letter/underscore and contain only "
                "letters, digits, underscores")
    if name.startswith("__"):
        return "Name must not start with two underscores"
    if keyword.iskeyword(name) or name in _RESERVED:
        return f"Name '{name}' has its own meaning in formulas and cannot be used"
    return ""


# ── Checking and compiling ────────────────────────────────────────────────────

# Far more than anybody types. A formula of this length is still checked, calculated, and shown
# with its colours after each key, in a fraction of a second. The box of the formula takes longest.
MOST_CHARACTERS = 10_000

_TOO_COMPLEX = "The formula is too long or too deeply nested"


def _problems(tree: ast.AST) -> list[str]:
    """What in a parsed formula is not allowed, each thing once; empty = nothing."""
    problems: list[str] = []
    in_place: set[ast.AST] = set()   # the "max" in "max(…)", and the "S" in "S.overflow"

    # ast.walk() comes to a node before the nodes inside it
    for node in ast.walk(tree):
        if type(node) not in SAFE_AST_NODES:
            problems.append(
                "Only numbers, names, functions, + - * / ** %, comparisons, "
                "and, or, not can be used"
            )
        elif isinstance(node, ast.Constant):
            if type(node.value) not in _NUMBER_TYPES:
                problems.append("Only numbers can be used as values, such as 2.5")
        elif isinstance(node, ast.Name):
            if node.id.startswith("__"):
                problems.append(f'A name cannot start with two underscores: "{node.id}"')
            elif node.id in SAFE_FUNCTIONS and node not in in_place:
                problems.append(f'"{node.id}" is a function and needs brackets')
        elif isinstance(node, ast.Attribute):
            if not isinstance(node.value, ast.Name):
                problems.append("A dot can only follow the name of an element, as in S.overflow")
            elif node.attr.startswith("__"):
                problems.append(f'A name cannot start with two underscores: "{node.attr}"')
            else:
                in_place.add(node.value)
        elif isinstance(node, ast.Call):
            function = node.func
            if not isinstance(function, ast.Name):
                problems.append("Brackets for values can only follow the name of a function")
            elif function.id not in SAFE_FUNCTIONS:
                problems.append(f'"{function.id}" is not a function')
            else:
                in_place.add(function)
                if node.keywords:
                    problems.append(f'"{function.id}" takes its values without names')
    return list(dict.fromkeys(problems))


def _is_calculation(node: ast.AST) -> bool:
    """If it is a calculation with written numbers and nothing else, such as 2 ** 1."""
    allowed = (ast.BinOp, ast.UnaryOp, ast.Constant, ast.operator, ast.unaryop)
    return (all(isinstance(part, allowed) for part in ast.walk(node))
            and any(isinstance(part, ast.BinOp) for part in ast.walk(node)))


def _rewritten(node: ast.AST) -> ast.AST:
    """
    "S.overflow" as the one name "S.overflow", so that it is looked up as a whole
    and never as an attribute of a number; "a ** b" as a call of _power().
    """
    if isinstance(node, ast.Attribute):
        new = ast.Name(f"{node.value.id}.{node.attr}", ast.Load())
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        function = ast.copy_location(ast.Name("__power", ast.Load()), node)
        new = ast.Call(function, [node.left, node.right], [])
    else:
        return node
    return ast.copy_location(new, node)


def _compile(formula: str) -> tuple[CodeType | None, list[str]]:
    """The code of a formula, or None and what is wrong with it."""
    if not formula.strip():
        return None, ["Formula is empty"]
    if len(formula) > MOST_CHARACTERS:
        return None, [f"The formula is too long: it has {len(formula)} characters, "
                      f"and {MOST_CHARACTERS} is the most"]
    try:
        tree = ast.parse(formula, mode="eval")
        problems = _problems(tree)
        if problems:
            return None, problems
        for node in ast.walk(tree):
            if (isinstance(node, ast.Call) and node.func.id == "round"
                    and len(node.args) == 2 and _is_calculation(node.args[1])):
                digits   = node.args[1]
                function = ast.copy_location(ast.Name("__whole", ast.Load()), digits)
                node.args[1] = ast.copy_location(ast.Call(function, [digits], []), digits)
        # Bottom up, without recursion, which a long sum would take too deep
        for node in reversed(list(ast.walk(tree))):
            for field, value in ast.iter_fields(node):
                if isinstance(value, ast.AST):
                    setattr(node, field, _rewritten(value))
                elif isinstance(value, list):
                    value[:] = [_rewritten(item) for item in value]
        return compile(tree, "<formula>", "eval"), []
    except SyntaxError as exc:
        return None, [f"Syntax error: {exc.msg} at position {exc.offset}"]
    except (RecursionError, MemoryError):
        return None, [_TOO_COMPLEX]
    except ValueError as exc:
        return None, [f"Syntax error: {exc}"]


def _reference_nodes(formula: str) -> list[ast.Name | ast.Attribute]:
    """Where a formula names an element, "A" or "S.overflow". Empty if it cannot be read."""
    if not formula.strip() or len(formula) > MOST_CHARACTERS:
        return []
    try:
        tree = ast.parse(formula, mode="eval")
    except (SyntaxError, ValueError, RecursionError, MemoryError):
        return []

    found: list[ast.Name | ast.Attribute] = []
    stack: list[ast.AST] = [tree]   # no recursion: a long sum is very deep
    while stack:
        node = stack.pop()
        if isinstance(node, ast.Attribute) and isinstance(node.value, ast.Name):
            found.append(node)      # and not the Name in it
        elif isinstance(node, ast.Name):
            if node.id not in _RESERVED:
                found.append(node)
        else:
            stack.extend(reversed(list(ast.iter_child_nodes(node))))
    return found


def _reference(node: ast.Name | ast.Attribute) -> str:
    return node.id if isinstance(node, ast.Name) else f"{node.value.id}.{node.attr}"


# ── ExpressionParser ──────────────────────────────────────────────────────────

class ExpressionParser:
    """
    Safe formula evaluator using stdlib ast + eval.
    No external dependencies.

    Safety model:
      1. A formula is compiled only if _problems() finds nothing: everything in it
         has to be on the list of what is allowed. Otherwise the constructor raises.
      2. evaluate() calls eval() with __builtins__ set to {} so no Python
         built-ins are reachable — only the explicit SAFE_FUNCTIONS namespace
         plus the injected element values. There is no attribute access.
    """

    def __init__(self, formula: str, name_to_id: dict[str, str]):
        self.formula    = formula
        self.name_to_id = name_to_id
        # Pre-compile the formula for faster repeated evaluation
        self._code, problems = _compile(formula)
        if problems:
            raise ExpressionEvaluationError(problems[0])

    def evaluate(
        self,
        input_values: dict[str, float],
        t:  float,
        dt: float,
    ) -> float:
        """
        Evaluate the formula with current element values.
        Returns float result.
        Raises ExpressionEvaluationError on failure (except ZeroDivisionError → 0.0).
        """
        local_ns = {"t": t, "dt": dt, **input_values}

        try:
            # Safe: see the class docstring
            result = eval(self._code, _RESTRICTED_GLOBALS, local_ns)  # noqa: S307
            result = float(result)
            if not math.isfinite(result):
                raise ExpressionEvaluationError(
                    f"Formula produced non-finite result: {result}"
                )
            return result
        except ExpressionEvaluationError:
            raise
        except ZeroDivisionError:
            return 0.0
        except OverflowError as exc:
            raise ExpressionEvaluationError("The result is too large") from exc
        except NameError as exc:
            raise ExpressionEvaluationError(f"Unknown variable: {exc}") from exc
        except TypeError as exc:
            # Only a power can give a complex number, which nothing but abs() takes
            message = "A number below 0 can only be raised to a whole power"
            raise ExpressionEvaluationError(message if "complex" in str(exc) else str(exc)) from exc
        except Exception as exc:
            raise ExpressionEvaluationError(str(exc)) from exc

    # ── Static utilities ──────────────────────────────────────────────────────

    @staticmethod
    def validate_syntax(formula: str) -> list[str]:
        """
        Check that the formula holds only what is allowed.
        Returns list of error strings; empty = valid.
        """
        return _compile(formula)[1]

    @staticmethod
    def extract_references(formula: str) -> list[str]:
        """
        Return all element name references in left-to-right first-occurrence order.
        Simple: "A + B" → ["A", "B"]
        Dot notation: "Store.storage * 0.01" → ["Store.storage"]
        """
        # Without doubles
        return list(dict.fromkeys(map(_reference, _reference_nodes(formula))))

    @staticmethod
    def with_references(formula: str, new_name: Callable[[str], str]) -> str:
        """
        The formula with new_name(reference) for each reference that extract_references()
        finds: "Weir" can become "Lake" or "Weir.Town", and "Weir.Town" another output of
        another element. All else stays as it was typed, also spaces, brackets and line
        breaks in "( Weir ) . Town". A text that would not hold the new references stays
        as it is; that can only be one that cannot be used as a formula, "(Weir := 1)", or
        one that would have more than MOST_CHARACTERS.
        """
        nodes = _reference_nodes(formula)
        if not nodes:
            return formula
        text  = formula.encode()                # Python counts the columns in bytes
        lines = [0, *(end.end() for end in re.finditer(rb"\r\n?|\n", text))]
        parts: list[tuple[int, int, str]] = []  # start and end in the text, and what goes there
        for node in nodes:
            name,     _, output     = _reference(node).partition(".")
            new_word, _, new_output = new_name(_reference(node)).partition(".")
            word  = node if isinstance(node, ast.Name) else node.value
            start = lines[word.lineno - 1] + word.col_offset
            end   = lines[word.end_lineno - 1] + word.end_col_offset
            if new_word != name:
                parts.append((start, end, new_word))
            if new_output == output:
                continue
            if word is node:
                parts.append((end, end, f".{new_output}"))
            else:
                stop  = lines[node.end_lineno - 1] + node.end_col_offset
                typed = re.search(rb"[^\s.]+\Z", text[end:stop])
                parts.append((end + typed.start(), stop, new_output))

        for start, end, part in sorted(parts, reverse=True):
            text = text[:start] + part.encode() + text[end:]
        changed  = text.decode()
        expected = dict.fromkeys(new_name(_reference(node)) for node in nodes)
        return changed if ExpressionParser.extract_references(changed) == [*expected] else formula

    @staticmethod
    def suggest_correction(unknown_name: str, known_names: list[str]) -> str | None:
        """Return the closest known name (edit-distance ≤ 2), or None."""
        matches = difflib.get_close_matches(
            unknown_name.lower(),
            [n.lower() for n in known_names],
            n=1,
            cutoff=0.6,
        )
        if not matches:
            return None
        lower_to_orig = {n.lower(): n for n in known_names}
        return lower_to_orig.get(matches[0])
