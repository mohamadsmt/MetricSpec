from metricspec.text import normalize_metric_name, text_direction


def test_text_direction_detects_rtl() -> None:
    assert text_direction("نرخ شکایت کاربران") == "rtl"
    assert text_direction("Activation Rate") == "ltr"
    assert text_direction("") == "auto"


def test_normalize_metric_name_groups_team_variants() -> None:
    assert normalize_metric_name("Active Merchant Finance") == "active_merchant"
    assert normalize_metric_name("Active Merchant Product") == "active_merchant"
