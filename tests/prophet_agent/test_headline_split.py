"""Audit 2026-12-20 (research answer headline against its body): split_headline must never take the headline from inside a
fenced code block, and a '+ ' bullet is a list item, not prose."""
from prophet_agent.artifacts.report_content import split_headline

LONG = "This is a long clear sentence of plain prose that is well over sixty characters in length for the test."


def test_a_code_block_with_a_blank_line_is_never_the_headline():
    ans = ("Intro.\n\n```python\nfoo = 1\n\n"
           "this is a very long line inside the code block that exceeds sixty characters\n```\n\n" + LONG)
    head, rest = split_headline(ans)
    assert head == LONG
    assert "```" in rest and rest.count("```") == 2, rest      # the fence stays whole in the body


def test_a_plus_bullet_is_not_the_headline():
    ans = ("Short.\n\n+ a bullet written with plus that is quite long and reads like a real sentence of prose here\n\n" + LONG)
    head, _ = split_headline(ans)
    assert head == LONG


def test_an_unclosed_fence_does_not_swallow_the_prose_after_it_as_code():
    # a fence that never closes is still a fence: nothing after it may be read as a headline (none found: empty)
    head, rest = split_headline("```\nlong line of code that goes on and on past sixty characters for certain yes\n\n")
    assert head == ""
