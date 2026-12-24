"""The one set of retry rules every download here shares."""

import requests
from requests.adapters import HTTPAdapter
from urllib3.util.retry import Retry


def retrying_session() -> requests.Session:
    """A session that waits and tries again when a server is busy or failing.

    The waits add up to about two minutes, because TfL's limit is per minute.
    POST has to be allowed by name, as urllib3 does not retry it by default: the
    batched Wikipedia lookups are POSTs, but only ever read.
    """
    session = requests.Session()
    session.mount("https://", HTTPAdapter(max_retries=Retry(
        total=5, backoff_factor=5, backoff_max=60, status_forcelist=(429, 500, 502, 503, 504),
        allowed_methods=Retry.DEFAULT_ALLOWED_METHODS | {"POST"})))
    return session
