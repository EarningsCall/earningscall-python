import datetime

import pytest
import requests
import responses

import earningscall
from earningscall import get_calendar, get_company, get_live_events, get_sp500_companies
from earningscall.api import API_BASE, purge_cache
from earningscall.errors import ClientError, InsufficientApiAccessError, SubscriptionPausedError
from earningscall.symbols import clear_symbols
from earningscall.utils import data_path

# What the API answers for a key whose subscription is paused.
PAUSED_SENTENCE = (
    "Your subscription is paused. Resume it at https://earningscall.biz/subscriptions to restore API access."
)
PAUSED_BODY = {
    "error": PAUSED_SENTENCE,
    "code": "subscription_paused",
    "documentation_url": "https://earningscall.biz/docs/errors#subscription_paused",
    "request_id": "req-0123456789",
}
PAUSED_HEADERS = {"x-error-code": "subscription_paused"}
KEY_STAYS = " Your API key stays the same, so your code works again as soon as you resume."


def add_paused(path: str, *, headers=None, json=None, body=None):
    responses.add(
        responses.GET,
        f"{API_BASE}/{path}",
        status=403,
        headers=PAUSED_HEADERS if headers is None else headers,
        json=PAUSED_BODY if json is None and body is None else json,
        body=body,
    )


@pytest.fixture(autouse=True)
def run_before_and_after_tests():
    earningscall.api_key = None
    # Retries are allowed, so the tests can show that a paused key is never retried.
    earningscall.retry_strategy = {
        "strategy": "exponential",
        "base_delay": 0.001,
        "max_attempts": 3,
    }
    purge_cache()
    clear_symbols()
    yield
    earningscall.api_key = None
    earningscall.retry_strategy = None


@responses.activate
def test_first_call_tells_a_paused_customer_how_to_resume():
    # get_company() is usually the first call a script makes; it loads the symbol list.
    add_paused("symbols-v2.txt")
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        get_company("msft")
    ##
    error = exc_info.value
    assert str(error) == PAUSED_SENTENCE + KEY_STAYS
    assert error.resume_url == "https://earningscall.biz/subscriptions"
    assert error.documentation_url == "https://earningscall.biz/docs/errors#subscription_paused"
    assert error.request_id == "req-0123456789"
    assert error.status == 403
    assert len(responses.calls) == 1  # refused, not retried


@pytest.mark.parametrize(
    "path, call",
    [
        ("events", lambda company: company.events()),
        ("transcript", lambda company: company.get_transcript(year=2024, quarter=1)),
        ("transcript", lambda company: company.get_transcript(year=2024, quarter=1, level=2)),
        ("transcript", lambda company: company.get_transcript(year=2024, quarter=1, level=4)),
        ("audio", lambda company: company.download_audio_file(year=2024, quarter=1)),
        ("slides", lambda company: company.download_slide_deck(year=2024, quarter=1)),
    ],
    ids=["events", "transcript-level-1", "transcript-level-2", "transcript-level-4", "audio", "slides"],
)
@responses.activate
def test_company_calls_raise_subscription_paused_not_upgrade_your_plan(path, call):
    responses._add_from_file(file_path=data_path("symbols-v2.yaml"))
    company = get_company("msft")
    add_paused(path)
    ##
    with pytest.raises(SubscriptionPausedError, match=r"^Your subscription is paused\.") as exc_info:
        call(company)
    ##
    assert "Upgrade" not in str(exc_info.value)
    assert len([c for c in responses.calls if f"/{path}" in c.request.url]) == 1


@responses.activate
def test_with_the_symbol_list_cached_the_next_api_call_raises():
    # The API serves symbols-v2.txt with max-age=86400, so while paused get_company() can still
    # succeed from the on-disk cache. That is why the README wraps the whole job in the try.
    responses.add(
        responses.GET,
        f"{API_BASE}/symbols-v2.txt",
        status=200,
        body="1\tMSFT\tMicrosoft Corporation\t-1\t-1",
        headers={"Cache-Control": "public, max-age=86400"},
    )
    get_company("msft")
    clear_symbols()  # as in a new process: the symbol list now comes from the on-disk cache
    responses.reset()
    add_paused("symbols-v2.txt")
    add_paused("events")
    ##
    company = get_company("msft")
    assert company is not None
    with pytest.raises(SubscriptionPausedError):
        company.events()
    ##
    assert not [c for c in responses.calls if "symbols-v2.txt" in c.request.url]


@pytest.mark.parametrize(
    "path, call",
    [
        ("calendar", lambda: get_calendar(datetime.date(2025, 1, 10))),
        ("live", get_live_events),
        ("symbols/sp500.txt", lambda: list(get_sp500_companies())),
    ],
    ids=["calendar", "live", "sp500"],
)
@responses.activate
def test_top_level_calls_raise_subscription_paused(path, call):
    add_paused(path)
    ##
    with pytest.raises(SubscriptionPausedError, match=r"^Your subscription is paused\."):
        call()


@responses.activate
def test_recognized_by_the_body_code_without_the_header():
    add_paused("symbols-v2.txt", headers={})
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        get_company("msft")
    ##
    assert str(exc_info.value) == PAUSED_SENTENCE + KEY_STAYS


@responses.activate
def test_recognized_by_the_header_without_a_body():
    add_paused("symbols-v2.txt", body="")
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        get_company("msft")
    ##
    error = exc_info.value
    assert str(error) == (
        "Your subscription is paused. Resume it at https://earningscall.biz/subscriptions to restore API access."
        + KEY_STAYS
    )
    assert error.resume_url == "https://earningscall.biz/subscriptions"
    assert error.documentation_url is None
    assert error.request_id is None


@responses.activate
def test_request_id_falls_back_to_the_header():
    # Not every paused body carries request_id; responses carry the x-request-id header.
    body = {key: value for key, value in PAUSED_BODY.items() if key != "request_id"}
    add_paused("symbols-v2.txt", headers={**PAUSED_HEADERS, "x-request-id": "header-req-42"}, json=body)
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        get_company("msft")
    ##
    assert exc_info.value.request_id == "header-req-42"


@responses.activate
def test_request_id_in_the_body_wins_over_the_header():
    add_paused("symbols-v2.txt", headers={**PAUSED_HEADERS, "x-request-id": "header-req-42"})
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        get_company("msft")
    ##
    assert exc_info.value.request_id == "req-0123456789"


@responses.activate
def test_a_server_sentence_without_a_full_stop_gets_one():
    add_paused("symbols-v2.txt", json={"error": "Subscription paused", "code": "subscription_paused"})
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        get_company("msft")
    ##
    assert str(exc_info.value) == "Subscription paused." + KEY_STAYS


@responses.activate
def test_a_plan_restriction_403_still_says_upgrade():
    responses._add_from_file(file_path=data_path("symbols-v2.yaml"))
    company = get_company("msft")
    responses.add(
        responses.GET,
        f"{API_BASE}/transcript",
        status=403,
        headers={"X-Plan-Type": "starter"},
        json={"error": "Your plan does not include this data.", "code": "plan_restriction"},
    )
    ##
    with pytest.raises(InsufficientApiAccessError, match=r"Your plan \(starter\) does not include Advanced"):
        company.get_transcript(year=2024, quarter=1, level=2)


def test_not_swallowed_by_handlers_for_insufficient_api_access():
    # Code that skips what its plan doesn't cover (`except InsufficientApiAccessError: continue`)
    # must not hide a pause: every request is refused, and the way back is to resume.
    assert not issubclass(SubscriptionPausedError, InsufficientApiAccessError)
    assert issubclass(SubscriptionPausedError, ClientError)


def _body_read_fails(self):
    # What Requests raises when a streamed body is cut off part-way.
    raise requests.exceptions.ChunkedEncodingError("Connection broken: IncompleteRead")


@responses.activate
def test_a_failed_error_body_read_still_maps_a_plan_restriction_403(monkeypatch):
    responses._add_from_file(file_path=data_path("symbols-v2.yaml"))
    company = get_company("msft")
    responses.add(responses.GET, f"{API_BASE}/audio", status=403, headers={"X-Plan-Type": "starter"})
    monkeypatch.setattr(requests.Response, "json", _body_read_fails)
    ##
    with pytest.raises(InsufficientApiAccessError, match=r"Your plan \(starter\) does not include Audio Files"):
        company.download_audio_file(year=2024, quarter=1)


@responses.activate
def test_a_failed_error_body_read_still_raises_subscription_paused(monkeypatch):
    responses._add_from_file(file_path=data_path("symbols-v2.yaml"))
    company = get_company("msft")
    add_paused("slides")
    monkeypatch.setattr(requests.Response, "json", _body_read_fails)
    ##
    with pytest.raises(SubscriptionPausedError) as exc_info:
        company.download_slide_deck(year=2024, quarter=1)
    ##
    assert str(exc_info.value) == PAUSED_SENTENCE + KEY_STAYS
    assert exc_info.value.documentation_url is None
