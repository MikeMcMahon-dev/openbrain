"""Branch-protection canary - DO NOT MERGE.

Fails on purpose so the PR that carries it proves `test` is a required check on main: with every
other gate satisfied (review approved), GitHub must still refuse the merge. Close the PR after.
"""


def test_branch_protection_canary_must_block_merge():
    assert False, "deliberate failure: this PR must be unmergeable while `test` is required"
