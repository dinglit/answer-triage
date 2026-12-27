from collections import Counter
from pathlib import Path

from app.config import DEFAULT_DATASET_PATH
from app.uqlm_runner import build_prompt, load_dataset


def test_pilot_dataset_shape_and_balance():
    items = load_dataset(DEFAULT_DATASET_PATH)
    assert len(items) == 30
    assert Counter(item["split"] for item in items) == {"dev": 15, "test": 15}
    assert Counter(item["category"] for item in items) == {
        "报名与缴费": 6,
        "课程与考勤": 6,
        "考试与成绩": 6,
        "证书与退费": 6,
        "学习支持与奖励": 6,
    }
    assert len({item["id"] for item in items}) == 30


def test_dataset_answers_are_in_their_alias_lists():
    for item in load_dataset(DEFAULT_DATASET_PATH):
        assert item["answer"] in item["aliases"], item["id"]
        assert item["context"].strip()
        assert item["question"].strip()


def test_prompt_contains_context_question_and_answer_format():
    item = load_dataset(DEFAULT_DATASET_PATH)[0]
    prompt = build_prompt(item)
    assert item["context"] in prompt
    assert item["question"] in prompt
    assert "只输出最终答案" in prompt


def test_dataset_file_is_tracked_at_expected_path():
    assert Path(DEFAULT_DATASET_PATH).name == "qinghe_handbook_miniqa.jsonl"
