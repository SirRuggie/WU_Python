import asyncio
from copy import deepcopy
from types import SimpleNamespace
from unittest.mock import Mock

import pytest
import requests

from tools import scan_fwa_clanlist as scanner
from utils.fwa_blacklist import add_blacklisted, add_scanned_blacklisted


def row(tag="PQQ", label="FWA Blacklisted", *, color="red", name="Fixture opponent"):
    return (
        '<tr><td>Fixture home (<a href="clan.php?tag=9UGQ0GL">9UGQ0GL</a>)</td>'
        '<td><span>Official FWA</span></td><td>'
        '<a href="warinspect.php?n=123">Prep Day</a> (50) vs. '
        f'<a href="clan.php?tag={tag}">{name}</a>'
        f'<span>(<span style="color:{color};">{label}</span>)</span></td></tr>'
    )


def test_parse_exact_labels_deduplicates_and_counts_malformed_rows():
    html = "<table><tr><th>Clans</th></tr>" + "".join([
        row("PQQ"), row("PQQ"), row("PYY", "Cross-League Blacklisted"),
        row("PYP", "OL China Blacklisted"), row("QPY", "BL FWA"),
        row("GPP", "BL CL"), row("GRP", "BL OLCN"), row("GYP", "BL GFL"),
        row("GQQ", "BL 1945"), row("GYY", "BL BZLM"), row("GYPQ", "BL"),
        row("GPPQ", "BL OLFD"), row("GQP", "Official FWA", color="green"),
        '<tr><td>Malformed row</td></tr>',
    ]) + "</table>"
    parsed = scanner.parse_html(html)
    assert parsed.page_rows == 13
    assert parsed.red_opponents == 12
    assert len(parsed.rows) == 11
    assert len(parsed.failures) == 1
    assert parsed.unmapped == {"BL": 1, "BL OLFD": 1}
    classifications = {item["tag"]: item["classification"] for item in parsed.rows}
    assert classifications["QPY"] == "FWA Blacklisted"
    assert classifications["GPP"] == "Cross-League Blacklisted"
    assert classifications["GRP"] == "OL China Blacklisted"
    assert classifications["GYP"] == "GFL Blacklisted"
    assert classifications["GQQ"] == "1945 Blacklisted"
    assert classifications["GYY"] == "BZLM Blacklisted"
    assert classifications["GYPQ"] == "BL"
    assert classifications["GPPQ"] == "BL OLFD"
    assert "GQP" not in classifications


@pytest.mark.parametrize("color", ["red", " RED ", "#f00", "#FF0000", "rgb(255, 0, 0)"])
def test_red_foreground_variants_and_unicode_names(color):
    parsed = scanner.parse_html(row("%23pqq", color=color, name="✨Fixture &amp; family✨"))
    assert parsed.rows == [{"tag": "PQQ", "name": "✨Fixture & family✨", "classification": "FWA Blacklisted"}]


@pytest.mark.parametrize("label", ["bl fwa", "BL OLFD", "BL", "Other category"])
def test_only_exact_short_form_mappings(label):
    parsed = scanner.parse_html(row(label=label))
    assert parsed.rows[0]["classification"] == label
    assert parsed.unmapped == {label: 1}


def test_conflicting_labels_are_reported_and_tag_excluded():
    parsed = scanner.parse_html(row() + row(label="OL China Blacklisted"))
    assert parsed.rows == []
    assert parsed.red_opponents == 2
    assert len(parsed.failures) == 1


def test_invalid_opponent_and_empty_name_fail_without_using_home_tag():
    parsed = scanner.parse_html(row(tag="PQQ!bad") + row(name=""))
    assert parsed.rows == []
    assert len(parsed.failures) == 2


def test_background_red_is_not_a_red_label():
    parsed = scanner.parse_html(row().replace("color:red", "background-color:red"))
    assert parsed.red_opponents == 0
    assert parsed.rows == []


class Collection:
    def __init__(self):
        self.docs = {"PQQ": {"_id": "PQQ", "name": "Existing", "classification": "Old", "source": "manual"}}
        self.find_calls = []
        self.update_calls = []
        self.race_document = None
        self.fail_tag = None

    async def update_one(self, query, update, upsert=False):
        self.update_calls.append((deepcopy(query), deepcopy(update), upsert))
        tag = query["_id"]
        if self.race_document and tag == self.race_document["_id"]:
            self.docs[tag] = deepcopy(self.race_document)
            self.race_document = None
        if self.fail_tag == tag:
            raise RuntimeError("Synthetic database interruption")
        inserted = tag not in self.docs
        if inserted:
            assert upsert
            self.docs[tag] = {"_id": tag, **deepcopy(update.get("$setOnInsert", {}))}
        self.docs[tag].update(deepcopy(update.get("$set", {})))
        return SimpleNamespace(upserted_id=tag if inserted else None)

    def find(self, query, projection):
        self.find_calls.append((query, projection))
        async def to_list(length):
            return [deepcopy(item) for tag, item in self.docs.items() if tag in query["_id"]["$in"]]
        return SimpleNamespace(to_list=to_list)


def test_dry_run_single_lookup_and_no_write():
    collection = Collection()
    before = deepcopy(collection.docs)
    parsed = scanner.parse_html(row() + row("PYY"))
    result = asyncio.run(scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), parsed.rows, apply=False, retrieved_at="fixture"))
    assert result == {"existing": 1, "new": [{"tag": "PYY", "name": "Fixture opponent", "classification": "FWA Blacklisted"}], "inserted": 0}
    assert collection.docs == before
    assert collection.find_calls == [({"_id": {"$in": ["PQQ", "PYY"]}}, {"_id": 1})]


def response(status, text="saved fixture"):
    value = Mock(status_code=status, text=text)
    if status >= 400:
        value.raise_for_status.side_effect = requests.HTTPError(str(status))
    return value


def test_fetch_one_get_and_browser_headers(monkeypatch):
    get = Mock(return_value=response(200))
    monkeypatch.setattr(scanner.requests, "get", get)
    assert scanner.fetch_html() == "saved fixture"
    get.assert_called_once_with(scanner.PAGE_URL, headers=scanner.BROWSER_HEADERS, timeout=30, allow_redirects=False)


@pytest.mark.parametrize("first", [requests.Timeout(), response(500), response(503)])
def test_fetch_one_retry_for_timeout_or_server_failure(monkeypatch, first):
    get = Mock(side_effect=[first, response(200)])
    monkeypatch.setattr(scanner.requests, "get", get)
    assert scanner.fetch_html() == "saved fixture"
    assert get.call_count == 2


def test_fetch_403_never_retries(monkeypatch):
    get = Mock(return_value=response(403))
    monkeypatch.setattr(scanner.requests, "get", get)
    with pytest.raises(requests.HTTPError):
        scanner.fetch_html()
    assert get.call_count == 1


@pytest.mark.parametrize("failure", [requests.Timeout(), requests.HTTPError("403")])
def test_main_fetch_failure_never_opens_mongo(monkeypatch, failure):
    monkeypatch.setattr(scanner, "fetch_html", Mock(side_effect=failure))
    run = Mock(side_effect=AssertionError("Mongo must not open"))
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main([]) == 2
    run.assert_not_called()


def test_empty_layout_returns_2_before_mongo(tmp_path, monkeypatch):
    source = tmp_path / "fixture.html"
    source.write_text("<html><h1>Denied</h1></html>")
    run = Mock(side_effect=AssertionError("Mongo must not open"))
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source)]) == 2
    run.assert_not_called()


def test_saved_html_dry_run_report_and_explicit_save(tmp_path, monkeypatch, capsys):
    source = tmp_path / "fixture.html"
    html = row() + row("PYY", "BL")
    source.write_text(html)
    output = tmp_path / "copy.html"
    async def run(uri, parsed, *, apply, retrieved_at):
        assert uri == "mongodb://fixture"
        assert apply is False
        assert retrieved_at.endswith("+00:00")
        return {"existing": 1, "new": [parsed.rows[1]], "inserted": 0}
    monkeypatch.setenv("MONGODB_URI", "mongodb://fixture")
    monkeypatch.setattr(scanner, "_run", run)
    monkeypatch.setattr(scanner, "fetch_html", Mock(side_effect=AssertionError("No fetch")))
    assert scanner.main(["--from-html", str(source), "--save-html", str(output)]) == 0
    assert output.read_text() == html
    report = capsys.readouterr().out
    assert "DRY RUN" in report
    assert "page rows parsed: 2" in report
    assert "red-label opponents: 2" in report
    assert "already in blacklist: 1" in report
    assert "Fixture opponent | #PYY | BL" in report
    assert "unmapped labels: 1" in report
    assert "parse failures: 0" in report


def test_apply_parse_failures_stop_before_mongo(tmp_path, monkeypatch):
    source = tmp_path / "fixture.html"
    source.write_text(row() + '<tr><td>broken</td></tr>')
    run = Mock(side_effect=AssertionError("No partial apply"))
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source), "--apply"]) == 2
    run.assert_not_called()


def test_redirect_does_not_fetch_another_page(monkeypatch):
    get = Mock(return_value=response(302))
    monkeypatch.setattr(scanner.requests, "get", get)
    with pytest.raises(requests.HTTPError, match="redirected"):
        scanner.fetch_html()
    assert get.call_count == 1


def test_non_clan_layout_is_not_a_parsed_page(tmp_path, monkeypatch):
    source = tmp_path / "fixture.html"
    source.write_text("<table><tr><td>Site maintenance</td><td>Later</td></tr></table>")
    run = Mock(side_effect=AssertionError("Mongo must not open"))
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source)]) == 2
    run.assert_not_called()


def test_apply_inserts_complete_new_entry_and_preserves_existing_and_reruns():
    collection = Collection()
    existing = deepcopy(collection.docs["PQQ"])
    rows = scanner.parse_html(row() + row("PYY", "BL CL")).rows
    mongo = SimpleNamespace(fwa_blacklist=collection)
    result = asyncio.run(scanner.scan_rows(mongo, rows, apply=True, retrieved_at="2026-12-16T02:00:00+00:00"))
    assert result["inserted"] == 1
    assert collection.docs["PQQ"] == existing
    created = collection.docs["PYY"]
    assert created == {
        "_id": "PYY", "name": "Fixture opponent", "last_seen_clan_tag": None,
        "last_war_end_time": None, "added_at": created["added_at"], "added_by_id": 0,
        "added_by_name": "clanlist-scan", "source": "clanlist-scan",
        "classification": "Cross-League Blacklisted", "imported_from": scanner.PAGE_URL,
        "retrieved_at": "2026-12-16T02:00:00+00:00",
    }
    assert len(collection.update_calls) == 1
    assert set(collection.update_calls[0][1]) == {"$setOnInsert"}
    before = deepcopy(collection.docs)
    second = asyncio.run(scanner.scan_rows(mongo, rows, apply=True, retrieved_at="2027-01-01T00:00:00+00:00"))
    assert second["inserted"] == 0 and second["existing"] == 2
    assert collection.docs == before
    assert len(collection.update_calls) == 1


def test_concurrent_staff_insert_is_preserved_byte_for_byte():
    collection = Collection()
    staff = {"_id": "PYY", "name": "Staff choice", "source": "manual", "classification": "Other", "custom": {"nested": True}}
    collection.race_document = deepcopy(staff)
    rows = scanner.parse_html(row("PYY")).rows
    result = asyncio.run(scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), rows, apply=True, retrieved_at="fixture"))
    assert result["inserted"] == 0
    assert collection.docs["PYY"] == staff
    assert len(collection.find_calls) == 1
    assert len(collection.update_calls) == 1


def test_failed_atomic_insert_leaves_no_partial_entry_and_counts_completed_rows():
    collection = Collection()
    collection.fail_tag = "PYY"
    rows = scanner.parse_html(row("PYP") + row("PYY")).rows
    with pytest.raises(RuntimeError, match="after 1 confirmed inserts"):
        asyncio.run(scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), rows, apply=True, retrieved_at="fixture"))
    assert "PYY" not in collection.docs
    assert collection.docs["PYP"]["classification"] == "FWA Blacklisted"
    assert collection.docs["PYP"]["source"] == "clanlist-scan"
    assert collection.docs["PYP"]["retrieved_at"] == "fixture"


def test_owner_helper_reports_insert_and_existing_refresh_path_still_works():
    collection = Collection()
    mongo = SimpleNamespace(fwa_blacklist=collection)
    assert asyncio.run(add_scanned_blacklisted(mongo, "#PYY", "Scan", "FWA Blacklisted", scanner.PAGE_URL, "fixture")) is True
    assert asyncio.run(add_scanned_blacklisted(mongo, "#PYY", "Changed", "Other", "other", "later")) is False
    first = deepcopy(collection.docs["PYY"])
    assert first["name"] == "Scan"
    assert asyncio.run(add_blacklisted(mongo, "#PYY", "Refreshed", 123, "Staff", "manual")) == "PYY"
    assert collection.docs["PYY"]["name"] == "Refreshed"
    assert collection.docs["PYY"]["added_at"] == first["added_at"]
    assert collection.docs["PYY"]["classification"] == first["classification"]
    assert collection.docs["PYY"]["source"] == "clanlist-scan"


def test_apply_main_reports_inserted_count(tmp_path, monkeypatch, capsys):
    source = tmp_path / "fixture.html"
    source.write_text(row("PYY"))
    async def run(uri, parsed, *, apply, retrieved_at):
        assert apply is True
        return await scanner.scan_rows(SimpleNamespace(fwa_blacklist=Collection()), parsed.rows, apply=True, retrieved_at=retrieved_at)
    monkeypatch.setenv("MONGODB_URI", "mongodb://fixture")
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source), "--apply"]) == 0
    output = capsys.readouterr().out
    assert "APPLY" in output
    assert "inserted: 1" in output


def test_repeated_timeout_stops_after_two_attempts_before_mongo(monkeypatch):
    get = Mock(side_effect=requests.Timeout("fixture"))
    monkeypatch.setattr(scanner.requests, "get", get)
    run = Mock(side_effect=AssertionError("Mongo must not open"))
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--apply"]) == 2
    assert get.call_count == 2
    run.assert_not_called()


def test_server_failure_followed_by_403_stops_without_third_request(monkeypatch):
    get = Mock(side_effect=[response(500), response(403)])
    monkeypatch.setattr(scanner.requests, "get", get)
    with pytest.raises(requests.HTTPError):
        scanner.fetch_html()
    assert get.call_count == 2


def test_from_html_saves_nothing_by_default(tmp_path, monkeypatch):
    source = tmp_path / "fixture.html"
    source.write_text(row("PYY"))
    async def run(uri, parsed, *, apply, retrieved_at):
        return await scanner.scan_rows(SimpleNamespace(fwa_blacklist=Collection()), parsed.rows, apply=apply, retrieved_at=retrieved_at)
    monkeypatch.setenv("MONGODB_URI", "mongodb://fixture")
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source)]) == 0
    assert list(tmp_path.iterdir()) == [source]


def test_apply_failure_exits_2_and_explains_confirmed_insert_count(tmp_path, monkeypatch, capsys):
    source = tmp_path / "fixture.html"
    source.write_text(row("PYP") + row("PYY"))
    collection = Collection()
    collection.fail_tag = "PYY"
    async def run(uri, parsed, *, apply, retrieved_at):
        return await scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), parsed.rows, apply=apply, retrieved_at=retrieved_at)
    monkeypatch.setenv("MONGODB_URI", "mongodb://fixture")
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source), "--apply"]) == 2
    assert "after 1 confirmed inserts" in capsys.readouterr().out
    assert "PYP" in collection.docs and "PYY" not in collection.docs


@pytest.mark.parametrize("status", [
    '<a href="warinspect.php?n=123" style="color:red">Prep Day</a>',
    '<a href="warinspect.php?n=123"><span style="color:red">Battle Day</span></a>',
])
def test_red_war_status_does_not_classify_a_green_opponent(status):
    html = row(color="green").replace('<a href="warinspect.php?n=123">Prep Day</a>', status)
    parsed = scanner.parse_html(html)
    assert parsed.rows == []
    assert parsed.red_opponents == 0
    assert parsed.failures == []


@pytest.mark.parametrize("annotation", [
    '<span>(<span style="color:red">FWA <b>Blacklisted</b></span>)</span>',
    ' (<span style="color:red">FWA</span> <span style="color:red">Blacklisted</span>)',
    '<span><span>(</span><span style="color:red">FWA Blacklisted</span><span>)</span></span>',
    '<font color="red">(FWA Blacklisted)</font>',
])
def test_nested_opponent_annotation_combines_red_spans(annotation):
    html = row().replace('<span>(<span style="color:red;">FWA Blacklisted</span>)</span>', annotation)
    parsed = scanner.parse_html(html)
    assert parsed.rows == [{"tag": "PQQ", "name": "Fixture opponent", "classification": "FWA Blacklisted"}]
    assert parsed.failures == []


def test_unrelated_red_siblings_after_green_annotation_are_ignored():
    html = row(color="green").replace('</td></tr>', '<span style="color:red">Warning</span></td></tr>')
    parsed = scanner.parse_html(html)
    assert parsed.rows == []
    assert parsed.red_opponents == 0


def test_red_name_or_preceding_parenthesis_does_not_classify_opponent():
    html = row(color="green", name='<span style="color:red">Fixture opponent</span>')
    html = html.replace('(50) vs.', '(<span style="color:red">Prep Day</span>) vs.')
    parsed = scanner.parse_html(html)
    assert parsed.rows == []
    assert parsed.red_opponents == 0



def test_three_candidate_failure_reports_untouched_tail_and_reruns_safely(tmp_path, monkeypatch, capsys):
    source = tmp_path / "fixture.html"
    source.write_text(row("GPY") + row("PYP") + row("PYY"))
    collection = Collection()
    collection.fail_tag = "PYP"
    async def run(uri, parsed, *, apply, retrieved_at):
        return await scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), parsed.rows, apply=apply, retrieved_at=retrieved_at)
    monkeypatch.setenv("MONGODB_URI", "mongodb://fixture")
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source), "--apply"]) == 2
    first_output = capsys.readouterr().out
    assert "inserted: 1" in first_output
    assert "Confirmed inserts: #GPY" in first_output
    assert "Failed attempt: #PYP; write outcome unconfirmed" in first_output
    assert "Not attempted: #PYY" in first_output
    assert "PYP" not in collection.docs and "PYY" not in collection.docs
    assert [call[0]["_id"] for call in collection.update_calls] == ["GPY", "PYP"]
    first = deepcopy(collection.docs["GPY"])
    assert first["source"] == "clanlist-scan" and first["classification"] == "FWA Blacklisted"
    assert first["imported_from"] == scanner.PAGE_URL and first["retrieved_at"]
    collection.fail_tag = None
    assert scanner.main(["--from-html", str(source), "--apply"]) == 0
    rerun_output = capsys.readouterr().out
    assert "inserted: 2" in rerun_output
    assert collection.docs["GPY"] == first
    assert [call[0]["_id"] for call in collection.update_calls] == ["GPY", "PYP", "PYP", "PYY"]


def test_lost_acknowledgment_keeps_complete_entry_and_rerun_skips_it(tmp_path, monkeypatch, capsys):
    source = tmp_path / "fixture.html"
    source.write_text(row("PYP") + row("PYY"))
    collection = Collection()
    original_update = collection.update_one
    async def lost_ack(query, update, upsert=False):
        await original_update(query, update, upsert)
        raise RuntimeError("Synthetic lost acknowledgment")
    collection.update_one = lost_ack
    async def run(uri, parsed, *, apply, retrieved_at):
        return await scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), parsed.rows, apply=apply, retrieved_at=retrieved_at)
    monkeypatch.setenv("MONGODB_URI", "mongodb://fixture")
    monkeypatch.setattr(scanner, "_run", run)
    assert scanner.main(["--from-html", str(source), "--apply"]) == 2
    output = capsys.readouterr().out
    assert "Confirmed inserts: none" in output
    assert "Failed attempt: #PYP; write outcome unconfirmed" in output
    assert "Not attempted: #PYY" in output
    saved = deepcopy(collection.docs["PYP"])
    assert saved["classification"] == "FWA Blacklisted" and saved["retrieved_at"]
    assert "PYY" not in collection.docs
    collection.update_one = original_update
    assert scanner.main(["--from-html", str(source), "--apply"]) == 0
    assert "inserted: 1" in capsys.readouterr().out
    assert collection.docs["PYP"] == saved


def test_candidate_preflight_finds_invalid_tail_before_any_write():
    collection = Collection()
    rows = [
        {"tag": "PYP", "name": "Valid", "classification": "FWA Blacklisted"},
        {"tag": "PYY", "name": "", "classification": "FWA Blacklisted"},
    ]
    with pytest.raises(ValueError, match="Invalid scan candidate"):
        asyncio.run(scanner.scan_rows(SimpleNamespace(fwa_blacklist=collection), rows, apply=True, retrieved_at="fixture"))
    assert collection.update_calls == []
    assert collection.find_calls == []


@pytest.mark.parametrize("annotation", [
    '<span style="color:red">FWA Blacklisted</span>',
    '<span><span style="color:red">Cross-League <b>Blacklisted</b></span></span>',
])
def test_direct_red_annotation_after_opponent_is_accepted(annotation):
    html = row().replace('<span>(<span style="color:red;">FWA Blacklisted</span>)</span>', annotation)
    parsed = scanner.parse_html(html)
    assert len(parsed.rows) == 1
    assert parsed.rows[0]["classification"] in {"FWA Blacklisted", "Cross-League Blacklisted"}
    assert parsed.failures == []


def test_green_direct_annotation_prevents_later_red_sibling_capture():
    html = row().replace('<span>(<span style="color:red;">FWA Blacklisted</span>)</span>',
        '<span style="color:green">Official FWA</span><span style="color:red">FWA Blacklisted</span>')
    assert scanner.parse_html(html).rows == []
