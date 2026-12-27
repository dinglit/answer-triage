import pytest

from app.grading import grade_response, normalize_answer


@pytest.mark.parametrize(
    ("response", "answer", "aliases", "expected"),
    [
        ("280元。", "280元", ["280"], True),
        ("答案：60分", "60分", ["60"], True),
        ("最终答案: 60", "60分", ["60"], True),
        ("【最终答案】400元。", "400元", ["400"], True),
        ("【最终答案】400元。", "280元", ["280"], False),
        ("8人", "8人", ["八人"], True),
        ("最低开班人数为8人。", "8人", ["八人"], True),
        ("共32学时，每周2次。", "32学时", ["32"], False),
        ("春季班线上报名截止时间为2月28日18:00。", "2月28日18:00", ["2月28日18点"], True),
        ("答案不是60分，是85分", "60分", [], False),
        ("60分不对，应为85分", "60分", [], False),
        ("2次", "2次", ["两次"], True),
        ("最多调课2次。", "2次", ["两次"], True),
        ("有11次机会", "1次", ["一次"], False),
        ("青禾云课堂", "青禾云课堂", [], True),
        ("我不知道", "8人", [], False),
        ("", "8人", [], False),
        ("不能，只能线上支付", "不可以", ["不能", "不支持"], True),
        ("不可以", "不可以", ["不能"], True),
        ("可以", "不可以", ["不能"], False),
        ("不是60分，是85分", "60分", [], False),
    ],
)
def test_grade_response(response, answer, aliases, expected):
    assert grade_response(response, answer, aliases)[0] is expected


def test_normalization_handles_width_and_answer_prefix():
    assert normalize_answer("  答案：８人。") == "8人"
    assert normalize_answer("**答案：** 60 分") == "60分"
    assert normalize_answer("90％") == "90%"
