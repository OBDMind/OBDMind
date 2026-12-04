"""User interfaces. No AI needed: every UI runs on OBDMind's own code.

Layout:
    model.py     UI-neutral view of one read (vehicle, modules, codes). Built from a code read
                 (`obdmind dtc`) or a scan capture; every UI displays this and nothing else.
    report/      UI 1: a static, self-contained HTML report (`obdmind report`).

To add a UI (a live page with Connect / Read buttons, a desktop window, ...): make a package next
to report/ that gets a ReadView from model.py and shows it. Reading the vehicle stays in
api.Session, so the safety gate and audit log apply to every UI.
"""
