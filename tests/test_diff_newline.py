from src.tools.diff_tools import generate_diff


def test_diff_preserves_missing_final_newline():
    assert generate_diff("x = 1", "x = 1\n", "module.py").splitlines() == [
        "--- a/module.py", "+++ b/module.py", "@@ -1 +1 @@", "-x = 1",
        r"\ No newline at end of file", "+x = 1",
    ]
