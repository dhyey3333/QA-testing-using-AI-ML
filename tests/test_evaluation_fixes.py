"""The fixes for what an outside evaluation found (2026-12-16): eleven specs written blind on three practice
sites Nightshift had never seen. These tests use their own pages; the evaluation's sites are never used here.

1. A model timeout on a first attempt, then a pass, was reported as a "flaky" Low defect, and the client
   report quoted the local model server's address.
2. A sale price read inline with its crossed-out original made the judge take the old price.
3. The log showed only a check's first quote, which made a well-proven claim look unproven.
"""

import json

from nightshift.client_report import write_client_report
from nightshift.judge import verify
from nightshift.observe import observe
from nightshift.outcome import ENV_ISSUE, categorize
from nightshift.result import Check, RunResult
from nightshift.runner import _combine, _proof
from nightshift.spec import Spec

MODEL_DOWN = "environment: model call failed: could not reach http://localhost:11434/v1 (ReadTimeout)"


def _attempt(verdict, reason="r", mode="agent"):
    result = RunResult(spec="s", url="https://shop.example/", model="m", verdict=verdict, mode=mode, reason=reason)
    result.category = categorize(result)
    return result


# --- 1. the tester's own failures are not the app's -------------------------------------------------------

def test_a_model_timeout_then_a_pass_is_a_pass_not_flaky():
    combined = _combine([_attempt("error", MODEL_DOWN), _attempt("pass", "every expected result is shown")])
    assert combined.verdict == "pass"
    assert "could not test" in combined.warnings[0] and "tested it and passed" in combined.warnings[0]


def test_a_site_that_did_not_load_then_a_pass_is_a_pass():
    timeout = "environment: browser error: Page.goto: Timeout 30000ms exceeded."
    assert _combine([_attempt("error", timeout), _attempt("pass")]).verdict == "pass"


def test_a_real_failure_then_a_pass_is_still_flaky():
    # Only attempts that tested nothing are set aside: a slip by the tester, or a real intermittent bug, stays flaky.
    assert _combine([_attempt("fail", "not shown: the total"), _attempt("pass")]).verdict == "flaky"


def test_a_failure_counts_only_the_attempts_that_tested():
    combined = _combine([_attempt("error", MODEL_DOWN), _attempt("fail", "not shown: the total is 24.00")])
    assert combined.verdict == "fail"
    assert combined.reason == "not shown: the total is 24.00 (failed 1 of 1 runs; 1 more could not test)"


def test_the_client_report_says_a_tool_problem_in_plain_words(tmp_path):
    untested = _attempt("error", MODEL_DOWN)
    assert untested.category == ENV_ISSUE
    run_dir = tmp_path / "run"
    out_dir = run_dir / "s"
    out_dir.mkdir(parents=True)
    untested.out_dir = str(out_dir)
    (out_dir / "result.json").write_text(json.dumps(untested.to_json()), encoding="utf-8")
    (run_dir / "summary.json").write_text(json.dumps([untested.summary()]), encoding="utf-8")
    html = write_client_report(run_dir, client="Acme", brand="Your QA Co").read_text(encoding="utf-8")
    assert "a problem in the testing tool, not in your site" in html
    assert "localhost" not in html and "11434" not in html
    assert "Not ready to release" not in html  # nothing was tested, so nothing was found


# --- 2. crossed-out prices ---------------------------------------------------------------------------------

SHOP = """
<h1>Books</h1>
<div class="item"><a href="#">Computing and Internet</a>
  <div><span style="text-decoration: line-through">30.00</span> <span class="price">10.00</span></div></div>
<div class="item"><a href="#">Fiction</a> <div><del>35.00</del> <span class="price">24.00</span></div></div>
<p style="text-decoration: line-through">""" + "This whole paragraph is struck through and far too long to be a price. " * 4 + """</p>
"""


def test_crossed_out_text_leaves_the_running_text_and_gets_its_own_line(browser):
    page = browser.new_page()
    try:
        page.set_content(SHOP)
        text = observe(page).text
    finally:
        page.close()
    lines = text.splitlines()
    assert "[crossed out] 30.00" in lines and "[crossed out] 35.00" in lines
    body = [line for line in lines if not line.startswith("[")]
    assert "30.00" not in " ".join(body) and "35.00" not in " ".join(body)
    assert "10.00" in body and "24.00" in body  # the price a person pays is still read in place
    assert any("far too long to be a price" in line for line in body)  # a long struck section stays as it was


def test_the_judge_can_prove_the_current_price_and_the_old_one(browser):
    page = browser.new_page()
    try:
        page.set_content(SHOP)
        observation = observe(page)
    finally:
        page.close()
    spec = Spec(name="s", url="https://shop.example/", steps=(),
                expect=("the first book listed costs 10.00", "the old price 30.00 is crossed out"))
    raw = {"checks": [
        {"expected": spec.expect[0], "evidence": ["Computing and Internet", "10.00"], "holds": True},
        {"expected": spec.expect[1], "evidence": ["[crossed out] 30.00"], "holds": True},
    ]}
    checks, problems = verify(raw, spec, observation)
    assert problems == [] and all(check.holds for check in checks)


# --- 3. the log shows every quote ------------------------------------------------------------------------

def test_the_log_shows_every_quote_a_check_rests_on():
    check = Check("the total is £2.50", ["Total (GBP)", "£2.50"], "", True)
    assert _proof(check.evidence) == ' <- "Total (GBP)" + "£2.50"'
    assert _proof([]) == ""
