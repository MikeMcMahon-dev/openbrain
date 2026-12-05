"""Branch-protection canary #2 - DO NOT MERGE.

After the Repository admin bypass was removed (2026-12-05), an approved PR with a failing
required check must be unmergeable for EVERYONE - the merge box must offer no bypass. Close after.
"""


def test_branch_protection_canary_no_bypass():
    assert False, "deliberate failure: no one, admins included, may merge this PR"
