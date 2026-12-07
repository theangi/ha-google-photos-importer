"""Check that the privacy notice URL used during setup is public and current."""

from __future__ import annotations

import time
from urllib.error import HTTPError, URLError
from urllib.parse import urlparse
from urllib.request import Request, urlopen

from custom_components.google_photos_local_importer.const import PRIVACY_URL


def main() -> None:
    """Fetch the configured notice and verify its public content."""
    request = Request(
        PRIVACY_URL, headers={"User-Agent": "HA-Photos-Privacy-Link-Check"}
    )
    last_error: HTTPError | URLError | TimeoutError | None = None

    for attempt in range(3):
        try:
            with urlopen(request, timeout=15) as response:
                status = response.status
                final_url = response.geturl()
                document = response.read()
            break
        except HTTPError as err:
            if err.code < 500 or attempt == 2:
                raise
            last_error = err
        except (URLError, TimeoutError) as err:
            if attempt == 2:
                raise
            last_error = err
        time.sleep(0.5 * (attempt + 1))
    else:
        raise RuntimeError(f"Privacy link request failed: {last_error}")

    if status != 200:
        raise RuntimeError(f"Privacy link returned HTTP {status}: {final_url}")
    if (
        urlparse(final_url).scheme != "https"
        or urlparse(final_url).hostname != "github.com"
    ):
        raise RuntimeError(f"Privacy link redirected to an unexpected URL: {final_url}")
    if (
        b"Privacy notice" not in document
        or b"Google Photos Local Importer runs on" not in document
    ):
        raise RuntimeError(
            "The public page does not contain the expected privacy notice"
        )

    print(
        f"Privacy disclaimer link is public and serves the expected notice: {final_url}"
    )


if __name__ == "__main__":
    main()
