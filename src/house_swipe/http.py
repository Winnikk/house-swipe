import random
import time
from collections.abc import Callable
from typing import NamedTuple


class Fetchers(NamedTuple):
    html: Callable[[str], str]
    binary: Callable[[str], bytes]


def polite_fetchers(min_delay: float = 2.0, max_delay: float = 5.0) -> Fetchers:
    from curl_cffi import requests

    session = requests.Session(impersonate="chrome")

    def get(url: str, delay: tuple[float, float]):
        time.sleep(random.uniform(*delay))
        response = session.get(url, timeout=30)
        response.raise_for_status()
        return response

    return Fetchers(
        html=lambda url: get(url, (min_delay, max_delay)).text,
        binary=lambda url: get(url, (0.3, 1.0)).content,
    )
