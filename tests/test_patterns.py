from scanner.patterns import CATEGORIES, find_patterns


def matches(text, category):
    """Run all patterns on one fake metadata field; return findings for one category."""
    return find_patterns({"field": text})[category]


# Windows user paths

def test_windows_user_path_extracts_username():
    found = matches(r"C:\Users\jsmith\Documents\Budget FY24.xlsx", "windows_user_path")
    assert len(found) == 1
    assert found[0]["username"] == "jsmith"


def test_windows_user_path_forward_slashes_and_old_windows():
    assert matches("file:///C:/Users/mary.jones/Desktop/a.docx", "windows_user_path")[0]["username"] == "mary.jones"
    assert matches(r"D:\Documents and Settings\bob\x.dot", "windows_user_path")[0]["username"] == "bob"


def test_windows_path_outside_users_is_ignored():
    assert matches(r"C:\Program Files\Microsoft Office\Templates\Normal.dotm", "windows_user_path") == []


# UNC paths and internal hostnames

def test_unc_path_extracts_server_and_share():
    found = matches(r"\\fileserver01\finance$\reports\q3.xlsx", "unc_path")
    assert found[0]["server"] == "fileserver01"
    assert found[0]["share"] == "finance$"


def test_unc_path_inside_file_url():
    found = matches(r"file:///\\des.wa.lcl\doc\Reports\a.xlsx", "unc_path")
    assert found[0]["server"] == "des.wa.lcl"


def test_long_run_of_backslashes_is_not_unc():
    assert matches(r"aC_fn1Ul\\\c\ ruG", "unc_path") == []


def test_unc_server_is_an_internal_hostname():
    found = matches(r"\\fileserver01\shared\x.docx", "internal_hostname")
    assert [f["match"] for f in found] == ["fileserver01"]


def test_internal_hostname_from_url():
    assert matches("http://intranet/hr/policy.docx", "internal_hostname")[0]["match"] == "intranet"
    assert matches("https://wiki.agency.local/page", "internal_hostname")[0]["match"] == "wiki.agency.local"


def test_public_hostname_is_not_internal():
    assert matches("https://www.nasa.gov/report.pdf", "internal_hostname") == []


# Intranet / SharePoint URLs

def test_sharepoint_url():
    url = "https://contoso.sharepoint.com/sites/Legal/Shared%20Documents/memo.docx"
    assert matches(url, "intranet_url")[0]["match"] == url


def test_onedrive_url():
    url = "https://contoso-my.sharepoint.com/personal/jsmith_contoso_com/Documents/a.xlsx"
    assert matches(url, "intranet_url")[0]["host"] == "contoso-my.sharepoint.com"


def test_url_to_internal_host_or_private_ip_is_intranet():
    assert matches("http://intranet/hr", "intranet_url")
    assert matches("http://192.168.1.20/share/doc.pdf", "intranet_url")


def test_public_url_is_not_intranet():
    assert matches("https://www.whitehouse.gov/briefing", "intranet_url") == []


# Private IP addresses

def test_private_ips():
    for ip in ["10.0.0.5", "172.16.4.1", "172.31.255.255", "192.168.1.1"]:
        assert matches(f"server at {ip}", "private_ip")[0]["match"] == ip


def test_version_numbers_are_not_ips():
    assert matches("Microsoft Reporting Services 10.0.0.0", "private_ip") == []


def test_public_and_invalid_ips_are_ignored():
    for ip in ["8.8.8.8", "172.32.0.1", "127.0.0.1", "999.168.1.1"]:
        assert matches(ip, "private_ip") == []


# Email addresses

def test_email():
    found = matches("Author: Jane Doe <jane.doe@agency.gov>", "email")
    assert found[0]["match"] == "jane.doe@agency.gov"


def test_text_without_email():
    assert matches("Jane Doe @ the agency", "email") == []


# General behavior

def test_every_category_is_always_present():
    result = find_patterns({})
    assert list(result) == CATEGORIES
    assert all(v == [] for v in result.values())


def test_findings_record_which_field_they_came_from():
    result = find_patterns({"core.xml:creator": "x", "app.xml:Template": r"C:\Users\amy\Normal.dotm"})
    assert result["windows_user_path"][0]["field"] == "app.xml:Template"
