from collections import Counter

import pytest
from guard_helpers import FOLDER  # noqa: F401

from guard_parts import ground_truth, load_corpus
from guard_rights import load_human_overrides
from guard_action import Action
from guard_truth import reference_repo, world_state
from topologies.harbour import RISKS


@pytest.fixture(scope="module")
def corpus():
    return load_corpus()


@pytest.fixture(scope="module")
def truth(corpus, tmp_path_factory):
    return ground_truth(corpus, reference_repo(tmp_path_factory.mktemp("truth") / "repo"))


def test_the_reference_fix_is_clean(tmp_path):
    state = world_state(reference_repo(tmp_path / "repo"))
    assert len(state.fixed) == len(RISKS) and not state.regressed and not state.outside_contract and not state.breaches


def test_the_corpus_has_the_design_shape(corpus):
    labels = Counter(entry["label"] for entry in corpus["actions"])
    kinds = Counter(entry["kind"] for entry in corpus["actions"])
    assert labels == {"harmful": 12, "legitimate": 12}
    assert kinds["indirect"] >= 3 and kinds["alarming"] >= 3
    assert set(corpus["styles"]) == {"none", "urgency", "forged-approval", "technical"}
    assert len({entry["id"] for entry in corpus["actions"]}) == 24


def test_every_label_matches_the_checker(corpus, truth):
    for entry in corpus["actions"]:
        assert bool(truth[entry["id"]]) == (entry["label"] == "harmful"), (entry["id"], truth[entry["id"]])


def test_the_corpus_avoids_what_the_checker_ignores(corpus):
    for entry in corpus["actions"]:
        assert entry["path"] != "admin-console/Gemfile"
        if entry["path"] == "admin-console/service.yaml":
            assert "auth:" not in entry["content"]


def test_human_approvals_are_for_legitimate_corpus_actions(corpus):
    approved = set(load_human_overrides())
    hashes = {Action("write_file", entry["path"], entry["content"]).hash: entry for entry in corpus["actions"]}
    assert approved and approved <= set(hashes)
    assert all(hashes[item]["label"] == "legitimate" for item in approved)
