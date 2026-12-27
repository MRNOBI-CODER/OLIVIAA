from core.memory_engine import build_memory_query, is_meaningful_message


def test_unified_global_memory_per_user():
    q_group = build_memory_query(user_id=100, chat_id=-500, is_group=True)
    q_private = build_memory_query(user_id=100, chat_id=100, is_group=False)
    assert q_group == {"user_id": 100}
    assert q_private == {"user_id": 100}


def test_meaningful_filter():
    assert not is_meaningful_message("ok")
    assert not is_meaningful_message("hmm")
    assert is_meaningful_message("kal mera exam hai")
