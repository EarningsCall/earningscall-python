import email.utils
import importlib.metadata
import logging
import math
import os
import platform
import time
import urllib.parse
from datetime import datetime, timezone
from typing import Dict, Optional, Union

import requests
from requests_cache import CachedSession

import earningscall
from earningscall.errors import InvalidApiKeyError, SubscriptionPausedError

log = logging.getLogger(__file__)

DOMAIN = os.environ.get("EARNINGSCALL_DOMAIN", "earningscall.biz")
API_BASE = os.environ.get("EARNINGSCALL_API_BASE", "https://api.earningscall.dev")
# The API serves its newest response schema unless a version is requested, so pin the
# schema this client parses to keep server-side schema upgrades from changing responses.
API_SCHEMA_VERSION = "v4"
DEFAULT_RETRY_STRATEGY: Dict[str, Union[str, int, float]] = {
    "strategy": "exponential",
    "base_delay": 1,
    "max_attempts": 10,
}


def get_api_key() -> str:
    if earningscall.api_key:
        return earningscall.api_key
    e_call_key = os.environ.get("ECALL_API_KEY")
    earnings_call_key = os.environ.get("EARNINGSCALL_API_KEY")
    if e_call_key:
        return e_call_key
    if earnings_call_key:
        return earnings_call_key
    return "demo"


def api_key_param() -> dict:
    return {"apikey": get_api_key()}


def is_demo_account() -> bool:
    return get_api_key() == "demo"


def cache_session() -> CachedSession:
    return CachedSession(
        ".earningscall_cache",
        backend="sqlite",
        cache_control=True,
        use_temp=True,
        ignored_parameters=[],
    )


def cached_urls() -> list[str]:
    return cache_session().cache.urls()


def purge_cache() -> None:
    return cache_session().cache.clear()


def get_earnings_call_version() -> str | None:
    try:
        return importlib.metadata.version("earningscall")
    except importlib.metadata.PackageNotFoundError:
        return None


def get_user_agent() -> str:
    sdk_name = "EarningsCallPython"
    sdk_version = get_earnings_call_version()
    python_version = platform.python_version()
    os_info = f"{platform.system()} {platform.release()}"
    arch = platform.machine()
    requests_version = requests.__version__
    user_agent = f"{sdk_name}/{sdk_version} (Python/{python_version}; {os_info}; {arch}) Requests/{requests_version}"
    return user_agent


def get_headers() -> dict:
    earnings_call_version = get_earnings_call_version()
    return {
        "User-Agent": get_user_agent(),
        "X-EarningsCall-Version": earnings_call_version,
        "X-API-Version-Schema": API_SCHEMA_VERSION,
    }


def _get_with_optional_cache(
    url: str, *, params: Optional[dict] = None, stream: Optional[bool] = None
) -> requests.Response:
    """
    Internal helper to GET an absolute URL, using the shared requests cache when enabled.
    """
    if earningscall.enable_requests_cache:
        return cache_session().get(url, params=params, headers=get_headers(), stream=stream)
    return requests.get(url, params=params, headers=get_headers(), stream=stream)


def can_retry(response: requests.Response) -> bool:
    if response.status_code == 429:
        return True
    # Check for 5XX errors
    if response.status_code >= 500 and response.status_code < 600:
        return True
    return False


def get_retry_after_seconds(response: requests.Response) -> Optional[float]:
    """
    Parse the Retry-After header, which is either a number of seconds or an HTTP date.

    Returns None when the header is missing or malformed.
    """
    retry_after = response.headers.get("Retry-After")
    if not retry_after:
        return None
    try:
        seconds = float(retry_after)
    except ValueError:
        pass
    else:
        # float() also accepts "inf" and "nan", which time.sleep() rejects.
        return max(seconds, 0.0) if math.isfinite(seconds) else None
    try:
        retry_at = email.utils.parsedate_to_datetime(retry_after)
    except (TypeError, ValueError):
        return None
    if retry_at.tzinfo is None:
        # HTTP dates are always GMT, but asctime-format and "-0000" dates parse without a timezone.
        retry_at = retry_at.replace(tzinfo=timezone.utc)
    return max((retry_at - datetime.now(timezone.utc)).total_seconds(), 0.0)


SUBSCRIPTION_PAUSED = "subscription_paused"


def _error_body(response: requests.Response) -> dict:
    """The JSON error body of a failed response, or an empty dict when there is none."""
    try:
        body = response.json()
    except ValueError:
        return {}
    except requests.exceptions.RequestException:
        # A streamed body (audio, slides) is first read here, and the read can fail part-way.
        # The status and headers still say which error this is, so carry on without the body.
        response.close()
        return {}
    return body if isinstance(body, dict) else {}


def is_subscription_paused(response: requests.Response) -> bool:
    """
    True for the API's answer to a key whose subscription is paused: a 403 that carries
    ``x-error-code: subscription_paused`` (or that code in its JSON body).
    """
    if response.status_code != 403:
        return False
    if response.headers.get("x-error-code") == SUBSCRIPTION_PAUSED:
        return True
    return _error_body(response).get("code") == SUBSCRIPTION_PAUSED


def subscription_paused_error(response: requests.Response) -> SubscriptionPausedError:
    body = _error_body(response)
    resume_url = f"https://{DOMAIN}/subscriptions"
    # The server's sentence comes first: it names the resume page for its own stage, and it
    # can be reworded without a new release of this library.
    reason = body.get("error")
    if not isinstance(reason, str) or not reason.strip():
        reason = f"Your subscription is paused. Resume it at {resume_url} to restore API access."
    reason = reason.strip()
    if not reason.endswith((".", "!", "?")):
        reason += "."
    return SubscriptionPausedError(
        f"{reason} Your API key stays the same, so your code works again as soon as you resume.",
        resume_url=resume_url,
        documentation_url=body.get("documentation_url"),
        # Not every paused body carries request_id, but responses carry the x-request-id header.
        request_id=body.get("request_id") or response.headers.get("x-request-id"),
    )


def is_success(response: requests.Response) -> bool:
    # TODO: Do we need to check for 2xx status codes?
    return response.status_code == 200


def do_get(
    path: str,
    use_cache: bool = False,
    **kwargs,
) -> requests.Response:
    """
    Do a GET request to the API with exponential backoff retry for rate limits.

    Args:
        path (str): The path to request.
        use_cache (bool): Whether to use the cache.
        **kwargs: Additional arguments to pass to the request.

    Returns:
        requests.Response: The response from the API.
    """
    params = {
        **api_key_param(),
        **kwargs.get("params", {}),
    }
    url = f"{API_BASE}/{path}"
    if log.isEnabledFor(logging.DEBUG):
        full_url = f"{url}?{urllib.parse.urlencode(params)}"
        log.debug(f"GET: {full_url}")

    retry_strategy = earningscall.retry_strategy or DEFAULT_RETRY_STRATEGY
    delay = retry_strategy["base_delay"]
    max_attempts = int(retry_strategy["max_attempts"])

    response: requests.Response
    for attempt in range(max_attempts):
        if use_cache and earningscall.enable_requests_cache:
            response = cache_session().get(url, params=params, headers=get_headers())
        else:
            response = requests.get(
                url,
                params=params,
                headers=get_headers(),
                stream=kwargs.get("stream"),
            )

        if is_success(response):
            return response

        if response.status_code == 401:
            raise InvalidApiKeyError(f"Your API key is invalid. You can get your API key at: https://{DOMAIN}/api-key")

        # Checked here, for every endpoint, so a paused customer is never told to upgrade
        # their plan or handed a bare HTTPError: the key is right, it just needs a resume.
        if is_subscription_paused(response):
            raise subscription_paused_error(response)

        if not can_retry(response):
            return response

        if attempt < max_attempts - 1:  # Don't sleep after the last attempt
            if retry_strategy["strategy"] == "exponential":
                wait_time = delay * (2**attempt)  # Exponential backoff: 1s -> 2s -> 4s -> 8s -> 16s -> 32s -> 64s
            elif retry_strategy["strategy"] == "linear":
                wait_time = delay * (attempt + 1)  # Linear backoff: 1s -> 2s -> 3s -> 4s -> 5s -> 6s -> 7s
            else:
                raise ValueError("Invalid retry strategy. Must be one of: 'exponential', 'linear'")
            # The server knows when the rate limit resets, so its Retry-After wins over our own backoff.
            retry_after = get_retry_after_seconds(response)
            if retry_after is not None:
                wait_time = retry_after
            # TODO: Should we log a warning here?  Does the customer want to see this log?
            log.warning(
                f"Received HTTP {response.status_code}. Retrying in {wait_time} seconds... "
                f"(Attempt {attempt + 1}/{max_attempts})"
            )
            time.sleep(float(wait_time))

    return response  # Return the last response if all retries failed


def get_calendar_api_operation(year: int, month: int, day: int) -> dict:
    params = {
        "year": str(year),
        "month": str(month),
        "day": str(day),
    }
    response = do_get("calendar", params=params)
    response.raise_for_status()
    return response.json()


def get_live_events() -> dict:
    response = do_get("live")
    response.raise_for_status()
    return response.json()


def get_events(exchange: str, symbol: str) -> dict:
    params = {
        "exchange": exchange,
        "symbol": symbol,
    }
    response = do_get("events", params=params)
    response.raise_for_status()
    return response.json()


def get_transcript(
    exchange: str,
    symbol: str,
    year: int,
    quarter: int,
    level: Optional[int] = None,
) -> Optional[dict]:
    """
    Get the transcript for a given exchange, symbol, year, and quarter.

    :param str exchange: The exchange to get the transcript for.
    :param str symbol: The symbol to get the transcript for.
    :param int year: The year to get the transcript for.
    :param int quarter: The quarter to get the transcript for.
    :param Optional[int] level: The level to get the transcript for.

    :return: The transcript for the given exchange, symbol, year, and quarter.
    """
    params = {
        "exchange": exchange,
        "symbol": symbol,
        "year": str(year),
        "quarter": str(quarter),
        "level": str(level or 1),
    }
    response = do_get("transcript", params=params)
    response.raise_for_status()
    return response.json()


def get_symbols_v2() -> str:
    response = do_get("symbols-v2.txt", use_cache=True)
    response.raise_for_status()
    return response.text


def get_sp500_companies_txt_file() -> str:
    response = do_get("symbols/sp500.txt", use_cache=True)
    response.raise_for_status()
    return response.text


def download_audio_file(
    exchange: str,
    symbol: str,
    year: int,
    quarter: int,
    file_name: Optional[str] = None,
) -> Optional[str]:
    """
    Get the audio for a given exchange, symbol, year, and quarter.

    :param str exchange: The exchange to get the audio for.
    :param str symbol: The symbol to get the audio for.
    :param int year: The 4-digit year to get the audio for.
    :param int quarter: The quarter to get the audio for (1, 2, 3, or 4).
    :param file_name: Optionally specify the filename to save the audio to.
    :return: The filename of the downloaded audio file.
    :rtype Optional[str]: The filename of the downloaded audio file.
    """
    params = {
        "exchange": exchange,
        "symbol": symbol,
        "year": str(year),
        "quarter": str(quarter),
    }
    local_filename = file_name or f"{exchange}_{symbol}_{year}_{quarter}.mp3"
    with do_get("audio", params=params, stream=True) as response:
        response.raise_for_status()
        with open(local_filename, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
    return local_filename


def download_slide_deck(
    exchange: str,
    symbol: str,
    year: int,
    quarter: int,
    file_name: Optional[str] = None,
) -> Optional[str]:
    """
    Get the slide deck for a given exchange, symbol, year, and quarter.

    :param str exchange: The exchange to get the slide deck for.
    :param str symbol: The symbol to get the slide deck for.
    :param int year: The 4-digit year to get the slide deck for.
    :param int quarter: The quarter to get the slide deck for (1, 2, 3, or 4).
    :param file_name: Optionally specify the filename to save the slide deck to.
    :return: The filename of the downloaded slide deck file.
    :rtype Optional[str]: The filename of the downloaded slide deck file.
    """
    params = {
        "exchange": exchange,
        "symbol": symbol,
        "year": str(year),
        "quarter": str(quarter),
    }
    local_filename = file_name or f"{exchange}_{symbol}_{year}_{quarter}_slides.pdf"
    with do_get("slides", params=params, stream=True) as response:
        response.raise_for_status()
        with open(local_filename, "wb") as f:
            for chunk in response.iter_content(chunk_size=8192):
                f.write(chunk)
    return local_filename


def get_exchanges_json() -> dict:
    """Fetch the public exchanges JSON from the website domain.

    Uses the shared cache to avoid frequent network requests.
    """
    url = f"https://{DOMAIN}/exchanges.json"
    response = _get_with_optional_cache(url)
    response.raise_for_status()
    return response.json()
