import datetime

from obdmind import cli, menu


class Keys:
    """Answers typed at the keyboard, in order; records what was asked."""

    def __init__(self, *answers):
        self.answers = list(answers)
        self.asked = []

    def __call__(self, prompt):
        self.asked.append(prompt)
        if not self.answers:
            raise EOFError
        return self.answers.pop(0)


def make(*answers, link="sim:demo"):
    out, runs = [], []
    m = menu.Menu(link, ask=Keys(*answers), say=out.append, run=lambda argv: runs.append(argv) or 0)
    return m, out, runs


def test_read_scan_and_demo_run_the_commands():
    m, out, runs = make("1", "", "4", "", "5", "", "0", link="mx:COM12")
    assert m.loop() == 0
    assert runs == [["--link", "mx:COM12", "report"], ["--link", "mx:COM12", "scan"],
                    ["--link", "sim:demo", "report"]]
    assert "  1. Read trouble codes (report in your browser)" in out


def test_unknown_choice_and_quit():
    m, out, runs = make("9", "0")
    assert m.loop() == 0 and runs == [] and "Type one of the numbers shown." in out


def test_service_reset_asks_date_and_miles_then_runs_the_plan(obdmind_home, monkeypatch):
    monkeypatch.setenv("OBDMIND_UNITS", "us")
    m, out, runs = make("3", "12-04-2027", "", "", "0", link="sim:motorrad-demo")
    m.loop()
    assert runs and runs[0][:4] == ["--link", "sim:motorrad-demo", "plan", "run"]
    from obdmind.plans import Plan

    plan = Plan.load(runs[0][4])
    assert "2E E1 2C 04 0C 07 EB" in [s.request for s in plan.steps]        # 4 Dec 2027
    assert "2E E1 2D 27 10" in [s.request for s in plan.steps]              # 6000 mi -> 10,000 km
    assert plan.verified and "bmw-motorrad-r1250gs" in m.vehicle


def test_clear_makes_a_plan_and_hands_it_to_plan_run(obdmind_home):
    m, out, runs = make("2", "", "0", link="sim:demo")
    m.loop()
    assert runs and runs[0][2:4] == ["plan", "run"]
    from obdmind.plans import Plan

    assert Plan.load(runs[0][4]).steps[0].request == "04"                   # generic OBD-II clear


def test_no_recipe_says_so(obdmind_home):
    m, out, runs = make("3", "", "0", link="sim:demo")
    m.loop()
    assert runs == [] and any("no service-reset recipe" in line for line in out)
    assert any("BMW R 1250 GS" in line for line in out)


def test_errors_return_to_the_menu():
    def boom(argv):
        raise OSError("port busy")

    out = []
    m = menu.Menu("mx:COM12", ask=Keys("1", "", "0"), say=out.append, run=boom)
    assert m.loop() == 0 and "Error: port busy" in out


def test_dates():
    assert menu.parse_date("12-04-2027") == datetime.date(2027, 12, 4)
    assert menu.parse_date("12/04/2027") == datetime.date(2027, 12, 4)
    assert menu.parse_date("2027-12-04") == datetime.date(2027, 12, 4)
    assert menu.parse_date("next year") is None
    assert menu._next_year(datetime.date(2028, 2, 29)) == datetime.date(2029, 2, 28)


def test_no_command_starts_the_menu_only_at_a_keyboard(capsys):
    assert cli.main([]) == 2                       # pytest's stdin is not a keyboard
    assert "needs a person at the keyboard" in capsys.readouterr().out


def test_clear_is_generic_only_and_not_over_enet(obdmind_home):
    m, out, runs = make("2", "", "0", link="sim:motorrad-demo")
    m.loop()
    from obdmind.plans import Plan

    assert [s.request for s in Plan.load(runs[0][4]).steps] == ["04"]      # no module clears
    m, out, runs = make("2", "", "0", link="enet:auto")
    m.loop()
    assert runs == [] and any("needs an OBD adapter" in line for line in out)
