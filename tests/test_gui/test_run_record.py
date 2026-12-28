"""What the last check and the last runs said, and what the window shows of it. Without a window."""
import numpy as np
import pytest

from hydrosim.engine.results import ResultsStore
from hydrosim.gui.bottom_line import RunState
from hydrosim.gui.run_record import RunRecord
from hydrosim.model.elements import Constant
from hydrosim.model.graph import ModelGraph
from hydrosim.model.problems import Level, Problem

FAILED = Problem(Level.ERROR, "The run failed: 'Lake' has no volume", element_id="lake")
DRY    = Problem(Level.WARNING, "'Lake' was empty in 3 steps", element_id="lake")
CUT    = Problem(Level.NOTE, "'River' was cut off at 0", element_id="river")
CHECK  = Problem(Level.WARNING, "'River' has no unit", "Give it one", "river")


def model(*names):
    """A model with elements of these names, whose ids are the same in small letters."""
    graph = ModelGraph()
    for name in names or ("Lake", "River"):
        graph.add_element(Constant(name, element_id=name.lower()))
    return graph


def numbers(of):
    """What gives the numbers of the model as it is now."""
    return lambda: of


def nobody_asks():
    raise AssertionError("the numbers take a while, and there is nothing to compare them with")


def results(runs=1, steps=30, warnings=(), notes=()):
    store = ResultsStore(np.arange(float(steps)), [], {}, runs=runs)
    store.completed_steps = steps
    store.warnings, store.notes = list(warnings), list(notes)
    return store


def ran(record, of="A", **what):
    """A run of the model with these numbers gave results, which are shown at once."""
    store = results(**what)
    record.take_lines(store, model())
    record.take_results(store, of)
    return store


def test_a_new_record_says_ready():
    record = RunRecord()
    assert record.run_state(nobody_asks) == (RunState.READY, "Ready", False, "")
    assert record.told(model(), nobody_asks) == ([], [])
    assert record.marks([]) == {}
    assert record.problems == [] and record.results is None and not record.has_failed


@pytest.mark.parametrize("runs, text", [(1, "Finished, 30 steps"), (6, "Finished, 6 runs of 30 steps")])
def test_results_of_this_model_say_finished(runs, text):
    record = RunRecord()
    store = ran(record, runs=runs)
    assert record.run_state(numbers("A")) == (RunState.FINISHED, text, False, "")
    assert record.results is store and not record.out_of_date(numbers("A"))


def test_results_of_another_model_are_out_of_date():
    record = RunRecord()
    ran(record)
    assert record.run_state(numbers("B")) == (RunState.OUT_OF_DATE, "Results out of date", True, "")
    assert record.out_of_date(numbers("B"))


def test_what_was_said_last_stands_until_cleared():
    record = RunRecord()
    record.say("Model loaded")
    assert record.run_state(nobody_asks) == (RunState.READY, "Model loaded", False, "")
    ran(record)
    assert record.run_state(numbers("A")) == (RunState.READY, "Model loaded", False, "")
    assert record.run_state(numbers("B")) == (
        RunState.OUT_OF_DATE, "Model loaded, results out of date", True, "")
    record.say("The run failed", RunState.FAILED)
    assert record.run_state(numbers("B")) == (
        RunState.FAILED, "The run failed, results out of date", True, "")
    record.say_no_more()
    assert record.run_state(numbers("A"))[1] == "Finished, 30 steps"


def test_new_results_that_wait_are_said_to_wait():
    record = RunRecord()
    old, new = ran(record), results(warnings=[DRY.text])
    record.take_lines(new, model())
    record.let_wait(new, "B")
    record.say("Stopped")
    waiting = RunState.WAITING, "New results are ready"
    tip = "They are shown when you close the open dialog."
    assert record.run_state(numbers("B")) == (*waiting, False, tip)
    assert record.run_state(numbers("C")) == (*waiting, True, tip)
    # What they say counts already, while the old ones are still shown
    assert record.told(model(), numbers("B")) == ([DRY], [DRY])
    assert record.results is old and record.out_of_date(numbers("B"))

    record.take_results(new, "B")
    record.say_no_more()
    assert record.results is new and record.run_state(numbers("B"))[0] is RunState.FINISHED


def test_a_failure_is_newer_than_the_results():
    record = RunRecord()
    ran(record, warnings=[DRY.text], notes=[CUT.text])
    record.begin_run()
    record.fail("'Lake' has no volume", model(), "B")
    record.say("The run failed", RunState.FAILED)
    assert record.has_failed
    assert record.told(model(), numbers("B")) == ([FAILED], [FAILED])
    # Back at the model of the results, whose lines count again. The bottom line still speaks of the failure
    assert record.told(model(), numbers("A")) == ([DRY, CUT], [FAILED, DRY, CUT])
    record.say_no_more()
    assert record.told(model(), numbers("A")) == ([DRY, CUT], [DRY, CUT])
    assert record.told(model(), numbers("C")) == ([], [FAILED])

    record.begin_run()
    assert not record.has_failed and record.told(model(), numbers("C")) == ([], [DRY, CUT])


def test_lines_of_a_run_count_only_for_the_model_that_ran():
    record = RunRecord()
    record.problems = [CHECK]
    ran(record, warnings=[DRY.text], notes=[CUT.text])
    counted, shown = record.told(model(), numbers("A"))
    assert counted == [CHECK, DRY, CUT] and shown == [DRY, CUT]
    assert record.marks(counted).keys() == {"lake", "river"}
    counted, shown = record.told(model(), numbers("B"))
    assert counted == [CHECK] and shown == [DRY, CUT]
    assert record.marks(counted).keys() == {"river"}


def test_a_line_about_an_element_that_is_gone_belongs_to_no_element():
    record = RunRecord()
    ran(record, warnings=[DRY.text], notes=[CUT.text])
    of_none = Problem(DRY.level, DRY.text)
    assert record.told(model("River"), numbers("B")) == ([], [of_none, CUT])
    assert record.told(model(), numbers("A")) == ([DRY, CUT], [DRY, CUT])      # an undo brought it back

    record.fail("'Lake' has no volume", model(), "B")
    assert record.told(model("River"), numbers("B"))[1] == [Problem(FAILED.level, FAILED.text)]


def test_a_note_marks_no_card():
    assert RunRecord.marks([CUT, Problem(Level.ERROR, "The model has no steps")]) == {}


def test_the_worst_level_marks_a_card():
    empty, wrong = Problem(Level.WARNING, "It is empty", "", "lake"), Problem(Level.ERROR, "It is wrong", "", "lake")
    assert RunRecord.marks([empty, CUT, wrong]) == {"lake": (Level.ERROR, ["It is empty", "It is wrong"])}
    assert RunRecord.marks([wrong, empty]) == {"lake": (Level.ERROR, ["It is wrong", "It is empty"])}


def test_the_numbers_are_not_asked_for_without_results():
    record = RunRecord()
    record.problems = [CHECK]
    record.say("Saved")
    assert record.run_state(nobody_asks)[1] == "Saved"
    assert record.told(model(), nobody_asks) == ([CHECK], [])
    assert not record.out_of_date(nobody_asks)
    record.fail("'Lake' has no volume", model(), "A")
    assert record.run_state(nobody_asks)[1] == "Saved"      # a failure has no results to be out of date


def test_clear_forgets_all_but_the_problems_of_the_check():
    record = RunRecord()
    record.problems = [CHECK]
    ran(record, warnings=[DRY.text])
    record.let_wait(results(), "B")
    record.fail("'Lake' has no volume", model(), "C")
    record.say("The run failed", RunState.FAILED)
    record.clear()
    assert record.results is None and record.run_numbers is None and not record.has_failed
    assert record.run_state(nobody_asks) == (RunState.READY, "Ready", False, "")
    assert record.told(model(), nobody_asks) == ([CHECK], [])
    ran(record)
    assert record.told(model(), numbers("A")) == ([CHECK], [])
