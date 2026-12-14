from app.routing import fallback_routes


def test_business_request_routes_to_business():
    assert fallback_routes("Suggest a business strategy to improve dealer performance") == ["business"]


def test_transaction_request_routes_to_finance():
    assert fallback_routes("Retrieve successful transactions") == ["finance"]


def test_debugging_request_routes_to_it():
    assert fallback_routes("Debug this Python traceback") == ["it"]


def test_business_proposal_with_roi_routes_to_business_and_finance():
    routes = fallback_routes("Evaluate this business proposal and calculate ROI")
    assert "business" in routes
    assert "finance" in routes


def test_unknown_query_does_not_default_to_business():
    assert fallback_routes("Tell me a random fact") == []
