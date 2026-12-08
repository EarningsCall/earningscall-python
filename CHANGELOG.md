# Changelog

## Release `3.3.0` - 2026-12-08

* Add `SubscriptionPausedError`. When the API refuses a key because its subscription is paused (HTTP 403 with `x-error-code: subscription_paused`), every call now raises it with the server's message, which links to the resume page, and a reminder that the API key is unchanged. It carries `resume_url`, `documentation_url`, and `request_id`. Previously a paused customer saw "Your plan does not include … Upgrade your plan" from transcripts, audio, and slides, "Unexpected error code" from level 1 transcripts, and a bare `HTTPError` from `get_company()`, events, the calendar, and live events.
* `SubscriptionPausedError` is a `ClientError` but deliberately not an `InsufficientApiAccessError`, so handlers that skip resources outside a plan do not swallow a pause, which refuses every request.

## Release `3.2.0` - 2026-10-18

* Add `get_live_events()`, which returns the earnings calls that are live right now as `LiveEvent` objects, each with an HLS `streaming_url`. The `live_transcript` links on each event are experimental and may change. Missing fields become `None`, and a `live_transcript` that is not an object is dropped rather than failing the whole call.

## Release `3.1.0` - 2026-10-18

* Switch to the new API endpoint, `https://api.earningscall.dev`. Override it with the `EARNINGSCALL_API_BASE` environment variable.
* Pin the API response schema to `v4` with the `X-API-Version-Schema` request header, so server-side schema upgrades can't change the responses this library parses.
* Schema v4 inlines speaker names and titles in transcripts. They are mapped onto the existing `Speaker.speaker`, `Speaker.speaker_info`, and `Transcript.speaker_name_map_v2` fields, so transcript results are unchanged.
* Schema v4 wraps calendar results as `{"events": [...]}`. `get_calendar()` handles both shapes.
* When the API is rate limited (HTTP 429) or unavailable (HTTP 5xx), retries now wait for the duration in the `Retry-After` header, falling back to the configured `retry_strategy` backoff when the header is missing.
* Bugfix: `download_audio_file()` and `download_slide_deck()` raised `KeyError` instead of `InsufficientApiAccessError` when a 403 response lacked the `X-Plan-Name` header. The plan name now falls back to `X-Plan-Type`.
* Bugfix: the invalid API key error message now includes the actual link instead of a literal `{DOMAIN}`.

## Release `3.0.0` - 2026-10-18

* **Breaking**: Drop support for Python 3.10, which reached end-of-life in October 2026. Minimum required version is now Python 3.11.
* Add Python 3.15 to supported versions.

## Release `2.0.1` - 2026-03-11

* Bugfix: `get_symbols_v2()`, `get_sp500_companies_txt_file()`, `get_events()`, and `get_exchanges_json()` now raise `HTTPError` on failed API responses instead of silently returning the raw response. Previously, non-200 responses were passed through to callers, which would then crash with `AttributeError` (e.g., calling `.split()` on a non-text response) or return corrupt data.
* Bugfix: `_get_events()` in `Company` now handles `HTTPError` (returns `[]` on 404), consistent with `get_transcript()`, `download_audio_file()`, and `download_slide_deck()`.
* Add return type hints to all public functions in `api.py`.

## Release `2.0.0` - 2026-03-04

* **Breaking**: Drop support for Python 3.8 and 3.9. Minimum required version is now Python 3.10.
* Add Python 3.14 to supported versions.

## Release `1.4.0` - 2025-09-15

* Implement dynamic loading of exchanges.

## Release `1.3.2` - 2025-07-25

* Bugfix: handle case where conference date has a 'Z' UTC suffix, which fails on Python 3.10 and below.

## Release `1.3.1` - 2025-07-18

* Update README.md with new slide deck download example.

## Release `1.3.0` - 2025-07-17

* Add `download_slide_deck` function to the `Company` class.

## Release `1.2.1` - 2025-04-04

* Bugfix: handle case where Q&A section is missing from the transcript for level 4 transcription.

## Release `1.2.0` - 2025-02-12

* Add `get_calendar` function to get the calendar for a given date.

## Release `1.1.1` - 2025-01-26

* Modify default retry strategy to use 1s base delay and 10 max attempts (necessary for starter plan).
* Check for HTTP 401 Unauthorized status code from server and raise a helpful error message to the user.
* Update documentation and example scripts to reflect new retry configuration

## Release `1.1.0` - 2025-01-26

* Add backoff and retry logic to all API calls.
* Add tests for rate limiting.

## Release `1.0.2` - 2024-12-24

* Add STO exchange to the list of exchanges.

## Release `1.0.1` - 2024-12-20

* Update User-Agent string to standardized format used in the industry.

## Release `1.0.0` - 2024-12-16

* Release the first major version of EarningsCall.

## Release `0.0.26` - 2024-12-15

* Bump gh-action-sigstore-python to version 3.0.0.

## Release `0.0.25` - 2024-12-15

* Bump version for PyPI release (no changes to the code).

## Release `0.0.24` - 2024-12-15

* Remove extraneous debug logging.
* Add CBOE exchange to the list of exchanges.
* Support env variable "EARNINGSCALL_API_KEY" for key.

## Release `0.0.23` - 2024-11-24

* Allow `None` for optional fields in SpeakerInfo data structure.
* Update logging format for API calls.
* Update logging level to DEBUG in unit tests.

## Release `0.0.22` - 2024-10-07

* Add **experimental feature**: Speaker Names and Titles

## Release `0.0.21` - 2024-10-07

* Bump version for PyPI release: updated README docs.

## Release `0.0.20` - 2024-10-07

* Bugfix: Fix importlib error.

## Release `0.0.19` - 2024-10-07

* Add Advanced Transcript Data structures (Beta: and subject to change in the future).
* Add additional client-side verification and parameter checking.
* Don't throw an exception when audio file is missing, just return `None`.
* Throw useful error in the case of not authorized to download Audio Files.
* Add additional unit test coverage.

## Release `0.0.18` - 2024-10-01

* Add Download Audio File Feature: add `download_audio_file` function to the `Company` class.
* Add "LSE" to the list of exchanges.

## Release `0.0.17` - 2024-08-04

* Remove apikey from the ignored parameters list.

When `apikey=demo`, the API will return different results.  If we change
apikey to some other value, then the old result from when `apikey=demo`
would be returned.  This is incorrect.

## Release `0.0.16` - 2024-06-12
* Bump version number.

## Release `0.0.15` - 2024-06-12
* Remove `dataclasses` as a project dependency.  It is built directly into Python.

## Release `0.0.14` - 2024-06-08
* Add caching to improve client performance.
* Add `company_info` attribute in `Company` class.
