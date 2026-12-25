"""Tests for ExpressionParser."""
import itertools
import math
import re

import pytest
from hydrosim.engine.parser import _VALUES, SAFE_FUNCTIONS, ExpressionParser
from hydrosim.model import editing
from hydrosim.model.base import ExpressionEvaluationError, SimulationSettings
from hydrosim.model.graph import ModelGraph
from hydrosim.model.serialiser import ModelSerialiser
from hydrosim.model.validator import ModelValidator


# ── evaluate ─────────────────────────────────────────────────────────────────

def test_simple_multiplication():
    p = ExpressionParser("Rain * 0.3", {"rain": "id_rain"})
    assert p.evaluate({"Rain": 10.0}, t=0, dt=1) == pytest.approx(3.0)


def test_addition():
    p = ExpressionParser("A + B", {})
    assert p.evaluate({"A": 3.0, "B": 7.0}, t=0, dt=1) == pytest.approx(10.0)


def test_subtraction():
    p = ExpressionParser("A - B", {})
    assert p.evaluate({"A": 10.0, "B": 4.0}, t=0, dt=1) == pytest.approx(6.0)


def test_power():
    p = ExpressionParser("x ** 2", {})
    assert p.evaluate({"x": 3.0}, t=0, dt=1) == pytest.approx(9.0)


def test_special_variable_t():
    p = ExpressionParser("t * 2", {})
    assert p.evaluate({}, t=5.0, dt=1.0) == pytest.approx(10.0)


def test_special_variable_dt():
    p = ExpressionParser("dt + 1", {})
    assert p.evaluate({}, t=0.0, dt=0.5) == pytest.approx(1.5)


def test_builtin_sqrt():
    p = ExpressionParser("sqrt(Rain)", {})
    assert p.evaluate({"Rain": 9.0}, t=0, dt=1) == pytest.approx(3.0)


def test_builtin_abs():
    p = ExpressionParser("abs(x)", {})
    assert p.evaluate({"x": -5.0}, t=0, dt=1) == pytest.approx(5.0)


def test_builtin_min_max():
    p = ExpressionParser("min(a, b) + max(a, b)", {})
    assert p.evaluate({"a": 3.0, "b": 7.0}, t=0, dt=1) == pytest.approx(10.0)


def test_builtin_exp_log():
    import math
    p = ExpressionParser("log(exp(x))", {})
    assert p.evaluate({"x": 2.0}, t=0, dt=1) == pytest.approx(2.0)


def test_conditional_if_true():
    p = ExpressionParser("if_(x > 0, x, 0.0)", {})
    assert p.evaluate({"x": 5.0}, t=0, dt=1) == pytest.approx(5.0)


def test_conditional_if_false():
    p = ExpressionParser("if_(x > 0, x, 0.0)", {})
    assert p.evaluate({"x": -3.0}, t=0, dt=1) == pytest.approx(0.0)


def test_division_by_zero_returns_zero():
    p = ExpressionParser("1 / x", {})
    # Should not raise — returns 0.0
    assert p.evaluate({"x": 0.0}, t=0, dt=1) == pytest.approx(0.0)


def test_complex_formula():
    """Manning's Q ≈ (1/n) * A * R^(2/3) * S^0.5"""
    p = ExpressionParser("(1.0 / n) * A * R ** (2.0/3.0) * sqrt(S)", {})
    result = p.evaluate({"n": 0.035, "A": 10.0, "R": 1.5, "S": 0.001}, t=0, dt=1)
    assert result > 0


# ── validate_syntax ───────────────────────────────────────────────────────────

def test_valid_formula_no_errors():
    assert ExpressionParser.validate_syntax("Rain * 0.3") == []


def test_empty_formula_error():
    errors = ExpressionParser.validate_syntax("")
    assert len(errors) > 0


def test_syntax_error_detected():
    errors = ExpressionParser.validate_syntax("Rain * * 0.3")
    assert len(errors) > 0


def test_forbidden_import_rejected():
    errors = ExpressionParser.validate_syntax("__import__('os')")
    assert len(errors) > 0


def test_forbidden_exec_rejected():
    errors = ExpressionParser.validate_syntax("__builtins__")
    assert len(errors) > 0


def test_list_comprehension_rejected():
    errors = ExpressionParser.validate_syntax("[x for x in range(10)]")
    assert len(errors) > 0


def test_lambda_rejected():
    errors = ExpressionParser.validate_syntax("lambda x: x * 2")
    assert len(errors) > 0


def test_valid_with_sqrt():
    assert ExpressionParser.validate_syntax("sqrt(Rain)") == []


def test_valid_with_if():
    assert ExpressionParser.validate_syntax("if_(x > 0, x, 0.0)") == []


# ── with_references ───────────────────────────────────────────────────────────

def with_main_output(formula, name="Weir", output="Town"):
    """The formula with "Weir.Town" wherever it says only "Weir"."""
    return ExpressionParser.with_references(
        formula, lambda text: f"{text}.{output}" if text.lower() == name.lower() else text)


@pytest.mark.parametrize("before, after", [
    ("Weir", "Weir.Town"),
    ("WEIR * 2 - weir", "WEIR.Town * 2 - weir.Town"),
    ("max(Weir,Weir)/ Weir if t > Weir else -Weir**2",
     "max(Weir.Town,Weir.Town)/ Weir.Town if t > Weir.Town else -Weir.Town**2"),
    ("Weir + Weir.Town", "Weir.Town + Weir.Town"),
    ("Weir .Farm + Weir. Farm + Weir . Farm + Weir + 1",
     "Weir .Farm + Weir. Farm + Weir . Farm + Weir.Town + 1"),
    ("(Weir).Farm + (Weir)", "(Weir).Farm + (Weir.Town)"),
    ("Dam.Weir + Dam . weir + Weir", "Dam.Weir + Dam . weir + Weir.Town"),
    ("Weirs + Old_Weir + Weir2 + _Weir + Weir", "Weirs + Old_Weir + Weir2 + _Weir + Weir.Town"),
    ("(Weir\n + 2 *\r\n Weir\r + Weir)", "(Weir.Town\n + 2 *\r\n Weir.Town\r + Weir.Town)"),
    ("Zufluß + Weir + Überlauf.Weir - Weir", "Zufluß + Weir.Town + Überlauf.Weir - Weir.Town"),
    ("Rain * 2", "Rain * 2"),
    ("", ""),
    ("Weir +", "Weir +"),       # has no inputs either
])
def test_an_output_is_added_to_a_name(before, after):
    assert with_main_output(before) == after


def test_the_words_of_formulas_are_no_names():
    assert with_main_output("max(Max, t, T)", "Max") == "max(Max.Town, t, T)"
    assert with_main_output("max(Max, t, T)", "T") == "max(Max, t, T.Town)"


@pytest.mark.parametrize("before, after", [
    ("Weir.Town", "Lake.City"),
    ("Weir", "Lake"),
    ("(Weir).Town + ((Weir)) . Town", "(Lake).City + ((Lake)) . City"),
    ("(Weir\n  .\r\n Town\r + Weir)", "(Lake\n  .\r\n City\r + Lake)"),
    ("(Weir  # Weir.Town\n .Town)  # Town", "(Lake  # Weir.Town\n .City)  # Town"),
    ("Weir. \\\n\tTown*2", "Lake. \\\n\tCity*2"),
    ("Überlauf.Town + Weir.Town/Überlauf", "Überlauf.Town + Lake.City/Überlauf"),
    # Python reads these letters as "Weir" and "Town"
    ("Ｗeir.Ｔown + 1", "Lake.City + 1"),
    ("Town + Dam.Town + Weirs.Town + Weir.Towns", "Town + Dam.Town + Weirs.Town + Lake.Towns"),
    ("2 if(Weir.Town)else-Weir.Town*2", "2 if(Lake.City)else-Lake.City*2"),
])
def test_names_get_their_new_ones_where_the_parser_finds_them(before, after):
    def new_name(reference):
        name, dot, output = reference.partition(".")
        return ("Lake" + dot + {"Town": "City"}.get(output, output)) if name == "Weir" else reference

    assert ExpressionParser.with_references(before, new_name) == after
    old, new = map(ExpressionParser.extract_references, (before, after))
    assert new == [new_name(reference) for reference in old]


@pytest.mark.parametrize("formula", ["(Weir := 2) + 1", "Weir + ", "Weir.Town +* 2", "Weir\ud800"])
def test_a_text_that_cannot_take_the_name_stays_as_it_is(formula):
    """None of them can be used as a formula, but a file can hold them."""
    assert with_main_output(formula) == formula


# ── extract_references ────────────────────────────────────────────────────────

def test_extract_simple_names():
    refs = ExpressionParser.extract_references("Daily_Rainfall * RunoffCoeff")
    assert "Daily_Rainfall" in refs
    assert "RunoffCoeff"    in refs


def test_extract_dot_notation():
    refs = ExpressionParser.extract_references("SoilMoisture.storage * 0.01")
    assert "SoilMoisture.storage" in refs
    assert "SoilMoisture"         not in refs


def test_extract_no_builtins():
    refs = ExpressionParser.extract_references("sqrt(Rain) + abs(Flow)")
    assert "sqrt" not in refs
    assert "abs"  not in refs
    assert "Rain" in refs
    assert "Flow" in refs


def test_extract_no_t_dt():
    refs = ExpressionParser.extract_references("Rain * t + dt")
    assert "t"    not in refs
    assert "dt"   not in refs
    assert "Rain" in refs


def test_extract_deduplicated():
    refs = ExpressionParser.extract_references("A + A * A")
    assert refs.count("A") == 1


def test_extract_empty_formula():
    assert ExpressionParser.extract_references("") == []


def test_extract_preserves_order():
    refs = ExpressionParser.extract_references("B + A + C")
    assert refs.index("B") < refs.index("A") < refs.index("C")


# ── suggest_correction ────────────────────────────────────────────────────────

def test_suggest_correction_close_match():
    suggestion = ExpressionParser.suggest_correction(
        "Rainfal", ["Rainfall", "Runoff", "ET"]
    )
    assert suggestion == "Rainfall"


def test_suggest_correction_no_match():
    suggestion = ExpressionParser.suggest_correction(
        "XYZ123", ["Rainfall", "Runoff"]
    )
    assert suggestion is None


def test_suggest_correction_exact_case_insensitive():
    suggestion = ExpressionParser.suggest_correction(
        "rainfall", ["Rainfall"]
    )
    assert suggestion == "Rainfall"


# ── bare name and dotted name together ────────────────────────────────────────

@pytest.mark.parametrize("formula, expected", [
    ("S - S.overflow", 97.0), ("S.overflow + S", 103.0), ("max(S, S.storage) * 2", 200.0), ("-S", -100.0),
])
def test_bare_name_and_dotted_name_together(formula, expected):
    values = {"S": 100.0, "S.overflow": 3.0, "S.storage": 100.0}
    assert ExpressionParser(formula, {}).evaluate(values, 0.0, 1.0) == expected


# ── only what is on the list ──────────────────────────────────────────────────

@pytest.mark.parametrize("formula", [
    "(1).__class__", "S.__class__", "S.overflow.real", "__x + 1", "S.pop()", "S(1)", "max(1, 2).real",
    "'a'", "1j", "round(number=1)", "abs", "max + 1", "sum(1)",
    "None", "max(*S)", "S[0]", "(a, b)", "a // b", "a if a is b else b",
])
def test_unsafe_or_meaningless_formulas_are_refused(formula):
    assert ExpressionParser.validate_syntax(formula)
    with pytest.raises(ExpressionEvaluationError):
        ExpressionParser(formula, {})


def test_a_function_without_brackets_is_named():
    assert ExpressionParser.validate_syntax("max + 1") == ['"max" is a function and needs brackets']


@pytest.mark.parametrize("formula", ["1" + "+1" * 100000, "-" * 100000 + "1"],
                         ids=["long sum", "many signs"])
def test_a_formula_too_long_to_read_is_refused(formula):
    assert ExpressionParser.validate_syntax(formula)
    assert ExpressionParser.extract_references(formula) == []
    with pytest.raises(ExpressionEvaluationError):
        ExpressionParser(formula, {})


def test_a_long_formula_still_works():
    formula = "a" + " + a ** 1" * 600
    assert ExpressionParser.extract_references(formula) == ["a"]
    assert ExpressionParser(formula, {}).evaluate({"a": 1.0}, 0.0, 1.0) == 601.0


@pytest.mark.parametrize("formula", ["9**9**9", "floor(9)**floor(9)**floor(9)"])
def test_huge_powers_fail_at_once(formula):
    with pytest.raises(ExpressionEvaluationError, match="too large"):
        ExpressionParser(formula, {}).evaluate({}, 0.0, 1.0)


def test_rounding_to_a_huge_power_of_ten_returns_at_once():
    assert ExpressionParser("round(5, -999999999)", {}).evaluate({}, 0.0, 1.0) == 0.0


def test_output_named_like_a_number_attribute():
    assert ExpressionParser("S + S.real", {}).evaluate({"S": 1.0, "S.real": 5.0}, 0.0, 1.0) == 6.0


def test_unknown_output_is_an_error():
    with pytest.raises(ExpressionEvaluationError, match="S.nope"):
        ExpressionParser("S + S.nope", {}).evaluate({"S": 1.0}, 0.0, 1.0)


@pytest.mark.parametrize("formula, expected", [
    ("a > 0 and b > 0", 0.0), ("a > 0 or b > 0", 1.0), ("not b", 1.0), ("a >= 1", 1.0),
])
def test_logic_in_formulas(formula, expected):
    assert ExpressionParser(formula, {}).evaluate({"a": 1.0, "b": 0.0}, 0.0, 1.0) == expected


# ── plain answers for odd formulas ────────────────────────────────────────────

def value_of(formula, **values):
    return ExpressionParser(formula, {}).evaluate(values, 0.0, 1.0)


def test_the_longest_formula():
    """One of 10,000 characters works. One more is refused before Python reads it."""
    start, more = "max(abs(a)", ",abs(a)"
    formula = start + more * ((10_000 - len(start) - 1) // len(more))
    formula += " " * (9_999 - len(formula)) + ")"
    assert len(formula) == 10_000 and value_of(formula, a=-2.0) == 2.0
    assert ExpressionParser.extract_references(formula) == ["a"]

    message = "The formula is too long: it has 10001 characters, and 10000 is the most"
    assert ExpressionParser.validate_syntax(formula + " ") == [message]
    assert ExpressionParser.extract_references(formula + " ") == []
    with pytest.raises(ExpressionEvaluationError, match=message):
        ExpressionParser(formula + " ", {})


@pytest.mark.parametrize("formula, problems", [
    ("abs + abs * (max - abs)", ['"abs" is a function and needs brackets', '"max" is a function and needs brackets']),
    ("'a' + 'b'", ["Only numbers can be used as values, such as 2.5"]),
    ("[1] + [2] + 'a'", ["Only numbers, names, functions, + - * / ** %, comparisons, and, or, not can be used",
                         "Only numbers can be used as values, such as 2.5"]),
])
def test_the_same_problem_is_told_once(formula, problems):
    assert sorted(ExpressionParser.validate_syntax(formula)) == sorted(problems)


POWER, POINT = "For a power write **, as in Rain ** 2", "Write decimals with a point, as in 0.35"
OTHERS = "Only numbers, names, functions, + - * / ** %, comparisons, and, or, not can be used"


@pytest.mark.parametrize("formula, problems", [
    ("Rain^2", [POWER]), ("2 ^ (Rain ^ 2)", [POWER]), ("max(Rain ^ 2, 1)", [POWER]), ("Rain^0,5", [POWER, POINT]),
    ("0,35*Rain", [POINT]), ("Rain * 1,5 + 2", [POINT]), ("max(2, (0,35*Rain))", [POINT]), ("0,35", [POINT]),
    ("0,05*Rain", [POINT]), ("Rain*0,08", [POINT]), ("max(0,05*Rain, 1)", [POINT]),      # Python takes no 05
    ("Rain, Snow", [OTHERS]), ("(Rain, 1)", [OTHERS]), ("Rain | 2", [OTHERS]), ("Rain1,2*Snow", [OTHERS]),
])
def test_two_common_typing_errors(formula, problems):
    assert sorted(ExpressionParser.validate_syntax(formula)) == sorted(problems)


@pytest.mark.parametrize("formula, value", [("max(1,2)", 2), ("min(0,35, 7)", 0), ("max(0.35,2)", 2), ("if_(1,2,3)", 2)])
def test_a_comma_between_the_values_of_a_function(formula, value):
    """Without a space too. What was meant with min(0,35, x) cannot be known."""
    assert value_of(formula) == value


@pytest.mark.parametrize("formula, name", [("round(1, 2, 3)", "round"), ("round()", "round"), ("if_(1, 2)", "if_")])
def test_a_wrong_number_of_values_names_the_function_as_it_was_typed(formula, name):
    with pytest.raises(ExpressionEvaluationError) as caught:
        value_of(formula)
    assert str(caught.value).startswith(f"{name}() ")


@pytest.mark.parametrize("formula, expected", [
    ("round(2.346, 2**1)", 2.35), ("round(1234, -(2**1))", 1200), ("round(2.346, 3 - 2**1)", 2.3),
    ("round(2.346, 4 / 2)", 2.35), ("round(2.346, 1 + 1)", 2.35), ("round(round(2.346, 2**1), 2**0)", 2.4),
    ("round(a, 2**1) + round(a)", 4.35),
])
def test_a_calculated_number_of_digits(formula, expected):
    assert value_of(formula, a=2.346) == pytest.approx(expected, abs=1e-12)


@pytest.mark.parametrize("digits", ["2.0", "-2.0", "a", "a ** 1", "a * 2**1", "2 ** 0.5", "5 / 2", "max(1, 2) ** 1"])
def test_other_numbers_of_digits_are_still_refused(digits):
    """The value of an element is no written number, whatever it is."""
    with pytest.raises(ExpressionEvaluationError):
        value_of(f"round(5, {digits})", a=2.0)


def test_a_huge_calculated_number_of_digits():
    """The value is that of a written one, and it comes at once."""
    written = "1" + "0" * 300
    assert value_of("round(5, 10 ** 300)") == value_of(f"round(5, {written})") == 5
    assert value_of("round(5, -(10 ** 300))") == value_of(f"round(5, -{written})") == 0
    for digits in ("10 ** 400", "9 ** 9 ** 9"):
        with pytest.raises(ExpressionEvaluationError, match="too large"):
            value_of(f"round(5, {digits})")


@pytest.mark.parametrize("formula", [
    "(-8) ** 0.5", "a ** 0.5", "a ** 0.5 + 1", "-(a ** 0.5)", "max(1, a ** 0.5)", "sqrt(a ** 0.5)", "round(a ** 0.5)",
    "round(1, (-8) ** 0.5)", "floor(a ** 0.5)", "a ** 0.5 % 2", "a ** 0.5 < 1", "(a ** 0.5) ** 2"])
def test_a_root_of_a_number_below_0(formula):
    with pytest.raises(ExpressionEvaluationError) as caught:
        value_of(formula, a=-8.0)
    assert str(caught.value) == "A number below 0 needs a whole power, and this is (-8) ** 0.5"


def test_every_reason_is_in_our_own_words():
    """Whatever a function or a power refuses. Those of Python differ from version to version."""
    values = [0.0, -0.0, 0.5, -0.5, 1.0, 2.0, -3.0, 1e308, -1e308, math.inf, -math.inf, math.nan, 0, 1, -2, -(10 ** 400)]
    formulas = ["a ** b", "sqrt(a ** b)", "min(a ** b, 1)", "a % b", "a / b"] + [
        f"{name}({', '.join('abc'[:count])})" for name, (fewest, most, _) in _VALUES.items()
        for count in range(fewest, min(most, 3) + 1)]
    ours = re.compile(
        r"The result is (too large|not a number)|round\(\) needs a typed whole number of decimals, as in round\(Rain, 2\)"
        r"|(sqrt|log|log10|sin|cos|tan)\(\) needs a (number|base) (of 0 or more|above 0|that is not infinite), "
        r"and got (-?infinite|-?\d[\d.e+]*)"
        r"|A number below 0 needs a whole power, and this is \(-(infinite|[\d.e+]+)\) \*\* -?[\d.e+]+")
    refused = set()
    for formula in formulas:
        parser = ExpressionParser(formula, {})
        for a, b, c in itertools.product(values, values, (1.0, -3.0)):
            try:
                parser.work_out({"a": a, "b": b, "c": c}, 0.0, 1.0)
            except ZeroDivisionError:
                assert formula.startswith(("log(a, b", "a", "sqrt(a **", "min(a **"))
            except ExpressionEvaluationError as exc:
                assert ours.fullmatch(str(exc)), (formula, a, b, c, str(exc))
                refused.add(str(exc).partition("(")[0])
    assert refused >= {"sqrt", "log", "log10", "sin", "cos", "tan", "round"}


@pytest.mark.parametrize("base", ["1", "a / 8"])
def test_a_logarithm_to_base_1_is_a_division_by_0(base):
    with pytest.raises(ZeroDivisionError):
        ExpressionParser(f"log(5, {base})", {}).work_out({"a": 8.0}, 0.0, 1.0)


@pytest.mark.parametrize("formula, expected", [
    ("(-8) ** 3", -512), ("a ** -1", -0.125), ("if_(a < 0, 5, a ** 0.5)", 5), ("5 if a < 0 else a ** 0.5", 5),
    ("abs(a ** 0.5)", 8 ** 0.5),
])
def test_a_root_that_does_no_harm(formula, expected):
    """In the side of an if_() that is not chosen, and in abs(), which takes such a number."""
    assert value_of(formula, a=-8.0) == pytest.approx(expected)


# ── if_ works out only the side that is chosen ────────────────────────────────

@pytest.mark.parametrize("formula, expected", [
    ("if_(Area > 0, Rain / Area, 5)", 5), ("if_(Area == 0, 5, Rain / Area)", 5), ("if_ ( Area, Rain / Area, 5 )", 5),
    ("Rain + if_(Area > 0, Rain / Area, 5)", 35), ("max(1, 2 * if_(Area > 0, Rain % Area, 5))", 10),
    ("if_(Area > 0, 1 / Area, if_(Rain > 0, 7, 1 / Area))", 7), ("if_(if_(Area, 1 / Area, 0), 1 / Area, 5)", 5),
    ("if_(Area > 0, log(Area), 5)", 5), ("if_(Area > 0, Rain / Area, 5) ** 2", 25), ("-if_(Area, 1 / Area, 5)", -5),
    ("round(if_(Area, 1 / Area, 5.26), if_(Area, 0, 1))", 5.3), ("2 if Rain else if_(Area, 1, 1 / Area)", 2),
    ("if_(Pit.area > 0, Rain / Pit.area, 5)", 5),
])
def test_if_works_out_only_the_side_that_is_chosen(formula, expected):
    assert value_of(formula, **{"Area": 0.0, "Rain": 30.0, "Pit.area": 0.0}) == pytest.approx(expected)


@pytest.mark.parametrize("formula", ["if_(1 / Area, 2, 3)", "if_(Area == 0, 1 / Area, 5)", "if_(Area > 0, 5, 1 / Area)"])
def test_a_division_by_0_in_what_an_if_works_out(formula):
    """It is still 0 for the whole formula: in the condition, and in the side that is chosen."""
    assert value_of(formula, Area=0.0) == 0


@pytest.mark.parametrize("formula, message", [
    ("if_()", "if_() needs 3 values"), ("if_(1, 2)", "if_() needs 3 values"), ("if_(1, 2, 3, 4)", "if_() needs 3 values"),
    ("if_(0, 1, if_(1, 2))", "if_() needs 3 values"), ("if_ + 1", '"if_" is a function and needs brackets'),
    ("If_(1, 2, 3)", '"If_" is not a function'), ("if_(1, 2, b=3)", '"if_" takes its values without names'),
    ("if_(1, 2, sqrt)", '"sqrt" is a function and needs brackets'), ("if_(1, 2, __power)", "A name cannot start with two "),
    ("if_(1, 2, [3])", "Only numbers, names, functions, "), ("if_(1, 2, 'a')", "Only numbers can be used as values"),
])
def test_what_an_if_does_not_take(formula, message):
    """Also in the side that is not chosen: all of a formula is checked before it is used."""
    with pytest.raises(ExpressionEvaluationError) as caught:
        value_of(formula)
    assert str(caught.value).startswith(message)


# ── The number of values of a function ────────────────────────────────────────

IF_NEEDS = "if_() needs 3 values: condition, value if true, value if not. It has "


@pytest.mark.parametrize("formula, message", [
    ("if_()", IF_NEEDS + "none here."), ("if_(1, 2)", IF_NEEDS + "2 here."), ("if_(1, 2, 3, 4)", IF_NEEDS + "4 here."),
    ("max(5)", "max() needs 2 values or more. It has 1 here."), ("min()", "min() needs 2 values or more. It has none here."),
    ("sqrt(5, 2)", "sqrt() needs 1 value. It has 2 here."), ("abs()", "abs() needs 1 value. It has none here."),
    ("round(1, 2, 3)", "round() needs 1 or 2 values: number, decimals. It has 3 here."),
    ("log()", "log() needs 1 or 2 values: number, base. It has none here."),
])
def test_a_wrong_number_of_values(formula, message):
    """Wherever it stands, also in a side that is not chosen or a part that is not worked out."""
    for text in (formula, f"1 + 2 * {formula}", f"if_(Dam < 300, 3, {formula})", f"{formula} if Dam > 300 else 3",
                 f"if_(Dam < 300, 3, if_(Dam < 600, 4, {formula}))", f"Dam < 300 or {formula}", f"max(1, {formula})"):
        assert ExpressionParser.validate_syntax(text) == [message]
        with pytest.raises(ExpressionEvaluationError) as caught:
            value_of(text, Dam=0.0)
        assert str(caught.value) == message


def test_each_wrong_number_is_told_once():
    assert sorted(ExpressionParser.validate_syntax("max(1) + max(2) + sqrt(1, 2) + max()")) == [
        "max() needs 2 values or more. It has 1 here.", "max() needs 2 values or more. It has none here.",
        "sqrt() needs 1 value. It has 2 here."]


@pytest.mark.parametrize("name", SAFE_FUNCTIONS)
def test_the_number_of_values_is_the_one_that_the_function_takes(name):
    for count in range(6):
        values = [3, 2, 4, 5, 6][:count]
        try:
            SAFE_FUNCTIONS[name](*values)
            takes = True
        except TypeError:
            takes = False
        assert (ExpressionParser.validate_syntax(f"{name}{tuple(values)}".replace(",)", ")")) == []) == takes, count


@pytest.mark.parametrize("start, end", [("if_(", ", 1, 2)"), ("if_(1, ", ", 2)"), ("if_(0, 2, ", ")")])
def test_ifs_within_ifs(start, end):
    """As many as brackets in brackets, which Python limits to 200."""
    assert value_of(start * 200 + "3" + end * 200) == (3 if start != "if_(" else 1)
    assert ExpressionParser.validate_syntax(start * 201 + "3" + end * 201) == [
        "The formula is too long or too deeply nested"]


# ── plain words for what cannot be read ───────────────────────────────────────

@pytest.mark.parametrize("formula, message", [
    # Not finished
    ("Rain >", 'The formula is not finished: something is missing after ">"'),
    ("Rain * ", 'The formula is not finished: something is missing after "*"'),
    ("Rain **", 'The formula is not finished: something is missing after "**"'),
    ("Rain ==", 'The formula is not finished: something is missing after "=="'),
    ("Rain > 0 and", 'The formula is not finished: something is missing after "and"'),
    ("not", 'The formula is not finished: something is missing after "not"'),
    ("-", 'The formula is not finished: something is missing after "-"'),
    ("Dam.", 'The formula is not finished: something is missing after "Dam."'),
    ("(Rain + ", 'The formula is not finished: something is missing after "+"'),
    ("max(Rain, ", 'The formula is not finished: something is missing after ","'),
    ("max(", 'The formula is not finished: something is missing after "("'),
    ("Rain + # per day", 'The formula is not finished: something is missing after "+"'),
    ("Rain if Dam > 3", 'After "if" an "else" is missing'),
    ("Rain if Dam else", 'The formula is not finished: something is missing after "else"'),
    # Brackets
    ("max(1, 2", 'A closing bracket ")" is missing'),
    ("(Rain + 3.", 'A closing bracket ")" is missing'),
    ("2 * ((Rain + Band)", 'A closing bracket ")" is missing'),
    ("Rain + 2)", 'The closing bracket after "Rain + 2" has no opening bracket'),
    ("(Rain + 2)) * 3 + (1", 'The closing bracket after "(Rain + 2)" has no opening bracket'),
    (")", "The first closing bracket has no opening bracket"),
    # Elsewhere, with the place
    ("Rain * * 0.3", 'The formula cannot be read from "* 0.3" on'),
    ("Rain 0.3", 'The formula cannot be read from "0.3" on'),
    ("2x + 1", 'The formula cannot be read from "2x + 1" on'),
    ("12abc", 'The formula cannot be read from "12abc" on'),
    ("Dam. + 3", 'The formula cannot be read from "+ 3" on'),
    ("(Rain +)", 'The formula cannot be read from ")" on'),
    ("5 × Rain", 'The formula cannot be read from "× Rain" on'),
    ("Rain && Dam", 'The formula cannot be read from "&& Dam" on'),
    ("Rain * [3)", 'The formula cannot be read from "[3)" on'),
    ("'Rain", """The formula cannot be read from "'Rain" on"""),
    ("Zufluß * * 2", 'The formula cannot be read from "* 2" on'),
    ("(Rain\n + * 3)", 'The formula cannot be read from "* 3)" on'),
    ("Rain 0.3" + " + 1" * 20, 'The formula cannot be read from "0.3 + 1 + 1 + 1 + 1 + 1 + 1 + …" on'),
    ("max(Rain Dam)", 'Something is missing in "Rain Dam", such as a comma or a sign'),
    ("if_(Rain = 3, 1, 0)", 'To compare, write "==" and not "="'),
    ("Rain = 3", 'To compare, write "==" and not "="'),
    ("(Rain) = -3", 'To compare, write "==" and not "="'),
    ("Rain > = 3", 'Write ">=" without a space between the two signs'),
    ("Rain < = -3", 'Write "<=" without a space between the two signs'),
    ("if_(Rain !  = 3, 1, 0)", 'Write "!=" without a space between the two signs'),
    ("Rain = = 3", 'Write "==" without a space between the two signs'),
    ("Rain >\u00a0= 3", 'Write ">=" without a space between the two signs'),
    ("Rain >\u200b= 3", 'Write ">=" without a space between the two signs'),
    ("x += 3", 'The formula cannot be read from "+= 3" on'),
    ("Rain *= 2", 'The formula cannot be read from "*= 2" on'),
    ("Rain * = 2", 'The formula cannot be read from "= 2" on'),
    ("Rain => 3", 'The formula cannot be read from "=> 3" on'),
    ("Rain > = = 3", 'The formula cannot be read from "= = 3" on'),
    ("= Rain * 2", 'The formula cannot be read from "= Rain * 2" on'),
    ("Rain\u00a0* 2", 'There is a character that cannot be seen before "* 2". Put a space in its place'),
    ("Rain\u200b\u200b* 2", 'There is a character that cannot be seen before "* 2". Put a space in its place'),
    ("Rain\u200b", "There is a character that cannot be seen at the end of the formula. Delete it"),
    ("Rain * 2\u200b \u200b ", "There is a character that cannot be seen at the end of the formula. Delete it"),
    ("Rain * 2\u00a0", "There is a character that cannot be seen at the end of the formula. Delete it"),
    ("Rain\ufeff  # per day", "There is a character that cannot be seen at the end of the formula. Delete it"),
    ("Rain\n+ 3", 'The new line before "+ 3" is only possible inside brackets'),
    ("Rain +\r\n3", 'The new line before "3" is only possible inside brackets'),
    ("Rain * * 3\n+ 2", 'The formula cannot be read from "* 3 + 2" on'),
    ("Rain +  # per day\n3", 'The new line before "3" is only possible inside brackets'),
    ("# per day\n $", 'The formula cannot be read from "$" on'),
    ("lambda", "The formula is not finished"),
    ("  Rain", "The formula must not begin with a space"),
    ("Rain\0", "The formula has a character that cannot be used"),
    ("Rain\ud800", "The formula has a character that cannot be used"),
    ("Rain \\ 2", 'The formula cannot be read from "\\ 2" on'),
    ("1" * 5000, "The formula is too long or too deeply nested"),
    ("(" * 300 + "1" + ")" * 300, "The formula is too long or too deeply nested"),
])
def test_what_cannot_be_read_is_said_in_plain_words(formula, message):
    assert ExpressionParser.validate_syntax(formula) == [message]
    with pytest.raises(ExpressionEvaluationError) as caught:
        ExpressionParser(formula, {})
    assert str(caught.value) == message


@pytest.mark.filterwarnings("ignore::SyntaxWarning")     # Python's own, about "3x"
def test_every_unfinished_formula_gets_plain_words():
    """Whatever is cut off or typed twice."""
    whole = "if_(Rain > 2.5 and not Dam.storage <= 3, max(Rain, 1e3) ** 2, -Dam % 4) if t == 3 else (Rain + 1) / 2"
    texts = [whole[:n] for n in range(1, len(whole))]
    texts += [whole[:n] + sign + whole[n:] for n in range(1, len(whole)) for sign in "*(),. =3x$é'\\\n"]
    refused = [text for text in texts if ExpressionParser.validate_syntax(text)]
    assert len(refused) > 700
    for text in refused:
        (message, *_) = ExpressionParser.validate_syntax(text)
        assert not {"syntax", "invalid", "position", "literal", "expression"} & set(message.lower().split())
        assert "  " not in message and '""' not in message


@pytest.mark.parametrize("sign", [">", "<", "!", "="])
def test_the_advice_about_a_sign_leads_to_a_formula_that_can_be_read(sign):
    wrong = f"if_(Rain {sign} = 3, 1, 0)"
    (message,) = ExpressionParser.validate_syntax(wrong)
    advised = message.split('"')[1]
    assert ExpressionParser.validate_syntax(wrong.replace(f"{sign} =", advised)) == []


@pytest.mark.parametrize("formula, message", [
    ("Rain >", 'The formula is not finished: something is missing after ">"'),
    ("if_(Rain < 300, 3, if_(Rain < 600, 4))", IF_NEEDS + "2 here."),
])
def test_all_places_say_the_same(formula, message):
    from hydrosim.model.elements import Expression, Selector
    graph = ModelGraph()
    (error,) = Expression("X", formula).validate()
    assert error.message == f"'X': {message}"
    (error,) = Selector("Pick", cases=[[formula, "1"]], otherwise="0").validate()
    assert error.message == f"'Pick': Cases, row 1, If: {message}"
    reader = Expression("X", "1")
    editing.add(graph, reader)
    assert editing.formula_problem(graph, reader.id, formula) == message


def test_a_file_with_a_wrong_number_of_values_opens(tmp_path):
    """The formula keeps its text and its links, and the model check names it before a run."""
    from hydrosim.model.elements import Constant, Expression, TimeHistoryResult
    formula = "if_(Dam < 300, 3, if_(Dam < 600, 4))"
    graph, chart = ModelGraph(), TimeHistoryResult("Chart")
    for element in (Constant("Dam", 100), Expression("Release", formula), chart):
        editing.add(graph, element)
    editing.link(graph, graph.get_element_by_name("Release").id, "value", chart.id, "series_1")
    settings = SimulationSettings(0, 3, 1, "elapsed", None)
    ModelSerialiser.save(graph, settings, tmp_path / "model.hydrosim")
    opened, settings, _ = ModelSerialiser.load(tmp_path / "model.hydrosim")
    release = opened.get_element_by_name("Release")
    assert release.formula == formula and len(opened.get_connections_to(release.id)) == 1
    assert [error.message for error in ModelValidator(opened).validate_all(settings)] == [
        f"'Release': {IF_NEEDS}2 here."]


@pytest.mark.parametrize("formula", ["if_(Dam < 300, 3, Dma)", "3 if Dam < 300 else Dma", "Dam < 300 or Dma > 1"])
def test_an_unknown_name_in_a_side_that_is_not_chosen(formula):
    """The model check names it, and OK in the dialog as well."""
    from hydrosim.model.elements import Constant, Expression
    graph = ModelGraph()
    for element in (Constant("Dam", 100), Expression("Release", formula)):
        editing.add(graph, element)
    found = [error.message for error in ModelValidator(graph).validate_all()]
    assert "'Release': formula references unknown element 'Dma'" in found and len(found) == 2
    assert editing.unknown_names(graph, formula) == "Unknown element(s): Dma"
