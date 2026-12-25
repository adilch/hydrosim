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
import sys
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
    "if_":   lambda cond, a, b: a if cond else b,    # but see _rewritten()
}

# How many values a function takes: the fewest, the most, and what they are if there are several
_ONE, _TWO_OR_MORE = (1, 1, ""), (2, math.inf, "")
_VALUES: dict[str, tuple[int, float, str]] = dict.fromkeys(SAFE_FUNCTIONS, _ONE) | {
    "min":   _TWO_OR_MORE,
    "max":   _TWO_OR_MORE,
    "log":   (1, 2, "number, base"),
    "round": (1, 2, "number, decimals"),
    "if_":   (3, 3, "condition, value if true, value if not"),
}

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


# ── Why a formula cannot be read ──────────────────────────────────────────────

_TOO_COMPLEX   = "The formula is too long or too deeply nested"
_BAD_CHARACTER = "The formula has a character that cannot be used"

_COMMENT    = re.compile(r"#[^\r\n]*")
_NEW_LINE   = re.compile(r"\r\n?|\n")
_NEVER_USED = re.compile(r"[^\w\s.,()+\-*/%<>=!\\]")     # such as "$", "[" and quotes
# In "0,35", but not in "Rain1,2". Between the values of a function it can be right
_DECIMAL_COMMA = re.compile(r"(?<!\w)\d+,\d")
_USE_A_POINT   = "Write decimals with a point, as in 0.35"
# The signs after a value, and any spaces between them, up to the one of a negative number
_SIGNS      = re.compile(r"(?<=[\w.)]) *([=<>!*/%+-](?: *[=<>!*/%])*)")
# At the end of a formula: a sign, a word, an open bracket, or a dot as in "Dam."
_NEEDS_MORE = re.compile(
    r"(?:\*\*|//|[<>=!]=|[-+*/%<>(,]|\b(?:and|or|not|if|else)|(?<![\w.])[^\W\d]\w*\.)\Z")

_MOST_SHOWN = 30        # characters of a formula that a message repeats


def _unreadable(formula: str, error: SyntaxError) -> str:
    """
    In plain words why Python cannot read a formula: what is missing, or from where on it
    cannot be read. The words of Python are for programmers, and its place is wrong for a
    formula that is not finished.
    """
    if "too many nested" in error.msg or "Exceeds the limit" in error.msg:   # of digits
        return _TOO_COMPLEX
    if error.lineno is None:
        return _BAD_CHARACTER
    if "leading zeros" in error.msg and _DECIMAL_COMMA.search(formula):     # as in "0,05"
        return _USE_A_POINT
    if isinstance(error, IndentationError) and formula[0].isspace():
        return "The formula must not begin with a space"

    text  = _COMMENT.sub(lambda comment: " " * len(comment.group()), formula)
    apart = _signs_apart(text)
    if apart:
        return f'Write "{apart}" without a space between the two signs'
    start = _index(text, error.lineno, error.offset)
    never_used = _NEVER_USED.search(text)
    if never_used:
        start = min(start, never_used.start())
    else:
        missing = _what_is_missing(text)
        if missing:
            return missing
        if "expected 'else'" in error.msg:
            return 'After "if" an "else" is missing'
        if "forgot a comma" in error.msg:
            piece = _shown(text[start:_index(text, error.end_lineno, error.end_offset)])
            return f'Something is missing in "{piece}", such as a comma or a sign'

    if text[:start].endswith("\\"):     # Python stops after the first sign of "\ 2"
        start -= 1
    start = len(text) - len(text[start:].lstrip(" \t\r\n"))
    for new_line in _NEW_LINE.finditer(text, 0, start):
        before, after = text[:new_line.start()], text[new_line.end():]
        is_inside = before.count("(") > before.count(")") or before.endswith("\\")
        if before.strip() and after.strip() and not is_inside:
            return f'The new line before "{_shown(after)}" is only possible inside brackets'

    if text[start:start + 1].isalnum():     # and within "12abc"
        while start and (text[start - 1].isalnum() or text[start - 1] in "_."):
            start -= 1
    rest = text[start:]
    if not rest:
        return "The formula is not finished"
    if not _can_be_seen(rest[0]):
        after = next((rest[n:] for n, character in enumerate(rest) if _can_be_seen(character)), "")
        if not after:
            return "There is a character that cannot be seen at the end of the formula. Delete it"
        return (f'There is a character that cannot be seen before "{_shown(after)}". '
                "Put a space in its place")
    return f'The formula cannot be read from "{_shown(rest)}" on'


def _what_is_missing(text: str) -> str:
    """A bracket, or what comes after the last sign. "" if it is neither."""
    if "=" in _signs(text):
        return 'To compare, write "==" and not "="'
    still_open = 0
    for n, sign in enumerate(text):
        still_open += (sign == "(") - (sign == ")")
        if still_open < 0:
            before = _shown(text[:n], of_end=True)
            place  = f'The closing bracket after "{before}"' if before else "The first closing bracket"
            return f"{place} has no opening bracket"
    last = _NEEDS_MORE.search(text.rstrip())
    if last:
        return f'The formula is not finished: something is missing after "{last.group()}"'
    return 'A closing bracket ")" is missing' if still_open else ""


def _signs(text: str) -> list[str]:
    """The signs after each value, as they are typed: ">=", "> =", "=", "**"."""
    return _SIGNS.findall("".join(c if _can_be_seen(c) else " " for c in text))


def _signs_apart(text: str) -> str:
    """A comparison that is typed with a space between its two signs, without that space."""
    return next((signs[0] + signs[-1] for signs in _signs(text)
                 if " " in signs and signs.replace(" ", "") in (">=", "<=", "!=", "==")), "")


def _can_be_seen(character: str) -> bool:
    return character.isprintable() and not character.isspace()


def _index(text: str, line: int, column: int) -> int:
    """Where a place is that Python gives by line and column. It has column 0 for the end."""
    lines = [0, *(new_line.end() for new_line in _NEW_LINE.finditer(text))]
    return lines[line - 1] + column - 1 if column > 0 else len(text)


def _shown(text: str, of_end: bool = False) -> str:
    """A piece of a formula in one line, shortened to its beginning or its end."""
    text = " ".join(text.split())
    if len(text) <= _MOST_SHOWN:
        return text
    return f"…{text[-_MOST_SHOWN:]}" if of_end else f"{text[:_MOST_SHOWN]}…"


# ── Checking and compiling ────────────────────────────────────────────────────

# Far more than anybody types. A formula of this length is still checked, calculated, and shown
# with its colours after each key, in a fraction of a second. The box of the formula takes longest.
MOST_CHARACTERS = 10_000


def _problems(tree: ast.AST, formula: str) -> list[str]:
    """What in a parsed formula is not allowed, each thing once; empty = nothing."""
    problems: list[str] = []
    in_place: set[ast.AST] = set()   # the "max" in "max(…)", and the "S" in "S.overflow"

    # ast.walk() comes to a node before the nodes inside it
    for node in ast.walk(tree):
        if isinstance(node, ast.BitXor):
            problems.append("For a power write **, as in Rain ** 2")
        elif isinstance(node, ast.Tuple) and _DECIMAL_COMMA.search(formula):
            problems.append(_USE_A_POINT)
        elif type(node) not in SAFE_AST_NODES:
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
                elif count_problem := _count_problem(function.id, len(node.args)):
                    problems.append(count_problem)
    return list(dict.fromkeys(problems))


def _count_problem(function: str, count: int) -> str:
    """Why a function cannot have so many values, or "" if it can."""
    fewest, most, names = _VALUES[function]
    if fewest <= count <= most:
        return ""
    if most == math.inf:
        needs = f"{fewest} values or more"
    elif fewest < most:
        needs = f"{fewest} or {most} values"
    else:
        needs = f"{fewest} value{'s' if fewest > 1 else ''}"
    return f"{function}() needs {needs}{': ' if names else ''}{names}. It has {count or 'none'} here."


def _is_calculation(node: ast.AST) -> bool:
    """If it is a calculation with written numbers and nothing else, such as 2 ** 1."""
    allowed = (ast.BinOp, ast.UnaryOp, ast.Constant, ast.operator, ast.unaryop)
    return (all(isinstance(part, allowed) for part in ast.walk(node))
            and any(isinstance(part, ast.BinOp) for part in ast.walk(node)))


def _rewritten(node: ast.AST) -> ast.AST:
    """
    "S.overflow" as the one name "S.overflow", so that it is looked up as a whole
    and never as an attribute of a number; "a ** b" as a call of _power(); "if_(c, a, b)"
    as "a if c else b", which works out only the side that is chosen.
    """
    if isinstance(node, ast.Attribute):
        new = ast.Name(f"{node.value.id}.{node.attr}", ast.Load())
    elif isinstance(node, ast.BinOp) and isinstance(node.op, ast.Pow):
        function = ast.copy_location(ast.Name("__power", ast.Load()), node)
        new = ast.Call(function, [node.left, node.right], [])
    elif isinstance(node, ast.Call) and node.func.id == "if_":
        new = ast.IfExp(*node.args)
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
        problems = _problems(tree, formula)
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
        return None, [_unreadable(formula, exc)]
    except (RecursionError, MemoryError):
        return None, [_TOO_COMPLEX]
    except ValueError:
        return None, [_BAD_CHARACTER]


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

_TOO_LARGE    = "The result is too large"
_NOT_A_NUMBER = "The result is not a number"

# For each value of a function: when it refuses it, and what the log says then
_OF_A_ROOT   = (lambda x: x < 0, "{}() needs a number of 0 or more, and got {}")
_OF_A_LOG    = (lambda x: x <= 0, "{}() needs a number above 0, and got {}")
_OF_A_BASE   = (lambda x: x <= 0, "{}() needs a base above 0, and got {}")
_OF_AN_ANGLE = (math.isinf, "{}() needs a number that is not infinite, and got {}")
_OF_DECIMALS = (lambda x: isinstance(x, float), "{}() needs a typed whole number of decimals, as in round(Rain, 2)")
_REFUSES: dict[str, tuple[tuple[Callable, str], ...]] = {
    "sqrt": (_OF_A_ROOT,), "log": (_OF_A_LOG, _OF_A_BASE), "log10": (_OF_A_LOG,),
    "sin": (_OF_AN_ANGLE,), "cos": (_OF_AN_ANGLE,), "tan": (_OF_AN_ANGLE,),
    "round": ((lambda _: False, ""), _OF_DECIMALS),
}


def _shown_number(value: float) -> str:
    """2.0 as "2". A whole number can be too large for a float, and counts as infinite then."""
    if abs(value) > sys.float_info.max:
        return "infinite" if value > 0 else "-infinite"
    return f"{value or 0:.10g}"     # -0.0 as "0"


def _telling(name: str) -> Callable:
    """The function of this name, but it says in our own words what it refuses."""
    def function(*values):
        try:
            return SAFE_FUNCTIONS[name](*values)
        except (TypeError, ValueError):
            for value, (is_wrong, words) in zip(values, _REFUSES[name]):
                if is_wrong(value):
                    raise ExpressionEvaluationError(words.format(name, _shown_number(value)))
            raise
    return function


def _telling_power(base: float, exponent: float) -> float:
    result = _power(base, exponent)
    if isinstance(result, complex):
        raise ExpressionEvaluationError(
            "A number below 0 needs a whole power, "
            f"and this is ({_shown_number(base)}) ** {_shown_number(exponent)}")
    return result


_TELLING_FUNCTIONS = _RESTRICTED_GLOBALS | {name: _telling(name) for name in _REFUSES}
_TELLING_POWERS    = _TELLING_FUNCTIONS | {"__power": _telling_power}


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
        try:
            return self.work_out(input_values, t, dt)
        except ZeroDivisionError:
            return 0.0

    def work_out(self, input_values: dict[str, float], t: float, dt: float) -> float:
        """
        The same, but a division by 0 raises ZeroDivisionError, so that a run can count it.
        For that the values must be plain numbers: divided by a 0 of NumPy, a number becomes
        infinite, and min() would hide it.
        """
        local_ns = {"t": t, "dt": dt, **input_values}

        try:
            # Safe: see the class docstring
            result = eval(self._code, _RESTRICTED_GLOBALS, local_ns)  # noqa: S307
            result = float(result)
            if not math.isfinite(result):
                raise ExpressionEvaluationError(_NOT_A_NUMBER if math.isnan(result) else _TOO_LARGE)
            return result
        except (ExpressionEvaluationError, ZeroDivisionError):
            raise
        except OverflowError as exc:
            raise ExpressionEvaluationError(_TOO_LARGE) from exc
        except NameError as exc:
            raise ExpressionEvaluationError(f"Unknown variable: {exc}") from exc
        except (TypeError, ValueError) as exc:
            raise ExpressionEvaluationError(self._refusal(local_ns)) from exc

    def _refusal(self, values: dict[str, float]) -> str:
        """
        What a function or a power refused, given the values with which the formula failed. The
        words of Python differ from version to version, so the formula is worked out again with
        functions that tell. These are slower, and so not used in the first place.
        """
        # A power can give a complex number. That is only wrong if nothing else is, since abs() takes it
        for functions in (_TELLING_FUNCTIONS, _TELLING_POWERS):
            try:
                eval(self._code, functions, values)  # noqa: S307
            except ExpressionEvaluationError as told:
                return str(told)
            except TypeError:       # from a complex number
                pass
            except ValueError:      # floor(), ceil() or round() of what is not a number
                break
        return _NOT_A_NUMBER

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
