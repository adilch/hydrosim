"""Tests for ExpressionParser."""
import pytest
from hydrosim.engine.parser import ExpressionParser
from hydrosim.model.base import ExpressionEvaluationError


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
