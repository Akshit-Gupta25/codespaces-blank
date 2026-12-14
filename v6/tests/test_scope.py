from app.scope.classifier import classify_scope
def test_supported_domains():
 assert classify_scope("Improve dealer network performance").classification=="IN_SCOPE"
 assert classify_scope("Explain failed financial transactions").matched_domains==("finance",)
 assert classify_scope("Debug this Python API error").matched_domains==("it",)
def test_unrelated_queries_are_out_of_scope():
 assert classify_scope("What are todays cricket scores").classification=="OUT_OF_SCOPE"
 assert classify_scope("Write a romantic poem").classification=="OUT_OF_SCOPE"
def test_ambiguous_queries_do_not_default_to_business():
 assert classify_scope("Can you help me with this").classification=="AMBIGUOUS"
def test_new_topic_does_not_inherit_previous_scope():
 h=[{"role":"user","content":"Improve dealer performance"}]
 assert classify_scope("Tell me cricket scores",h).classification=="OUT_OF_SCOPE"

def test_common_finance_and_it_concepts_remain_in_scope():
 assert classify_scope("What is EBITDA?").classification == "IN_SCOPE"
 assert classify_scope("Explain binary search").classification == "IN_SCOPE"
