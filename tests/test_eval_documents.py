from scripts.eval_documents import score


def test_score_reports_missed_extra_and_wrong():
    s = score({"Pasal 1": "MODIFIED", "Pasal 2": "DELETED", "Pasal 3": "ADDED"},
              {"Pasal 1": "MODIFIED", "Pasal 2": "MODIFIED", "Pasal 9": "ADDED"})
    assert s == {"correct": 1, "total": 3, "missed": ["Pasal 3"], "extra": ["Pasal 9"], "wrong": ["Pasal 2"]}
