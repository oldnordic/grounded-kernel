"""Unit tests verifying RepeatToolReminder consecutive tracking, thresholds, and reset."""

import ast
from grounded_kernel.driver import RepeatToolReminder


def test_repeat_tool_consecutive_tracking():
    guard = RepeatToolReminder(thresholds=[2, 3])
    
    # Sequence A, B, A should NOT trigger threshold=2 because it is not consecutive
    code_a1 = ast.parse("k.read('file_a.py')")
    code_b = ast.parse("k.read('file_b.py')")
    code_a2 = ast.parse("k.read('file_a.py')")
    
    assert guard.observe(code_a1) is None
    assert guard.observe(code_b) is None
    # Prior implementation would count file_a.py twice and false-positive!
    assert guard.observe(code_a2) is None
    
    # Calling A consecutively should trigger threshold 2
    code_a3 = ast.parse("k.read('file_a.py')")
    notice_2 = guard.observe(code_a3)
    assert notice_2 is not None
    assert "[REPEAT TOOL NOTICE]" in notice_2
    
    # Calling A a third time consecutively triggers threshold 3
    code_a4 = ast.parse("k.read('file_a.py')")
    notice_3 = guard.observe(code_a4)
    assert notice_3 is not None
    assert "[REPEATED TOOL CALL INTERVENTION]" in notice_3


def test_repeat_tool_reset():
    guard = RepeatToolReminder(thresholds=[2, 3])
    code = ast.parse("k.read('file_a.py')")
    
    guard.observe(code)
    # External reset (e.g. user message)
    guard.reset()
    
    # First call after reset should count as 1, not 2
    assert guard.observe(code) is None
