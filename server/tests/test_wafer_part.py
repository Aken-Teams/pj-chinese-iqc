from app.services.wafer_part import canonical, find_all


def test_k_and_pcs_fold_together():
    assert canonical("WAF903665") == canonical("WAF003665") == "WAF003665"
    assert canonical(" waf912801 ") == "WAF012801"
    assert canonical("WAF500121") == "WAF500121"      # not a k number
    assert canonical(None) is None and canonical("") is None


def test_numbers_found_in_folder_names():
    assert find_all("WAF013530同WAF012631 WMP0050A") == ["WAF013530", "WAF012631"]
    assert find_all("WAF912801  6TBN0180330AAASB--允收良率92%") == ["WAF012801"]


def test_suffix_kept_number_folded():
    assert canonical("WAF912256_CP") == "WAF012256_CP"
