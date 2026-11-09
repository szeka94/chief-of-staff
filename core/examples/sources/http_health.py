"""HTTP health: a site or API stops answering (urgent), and comes back (info).

A worked example of core/templates/source.py. Copy it to sources/ and set HEALTH_URL to use it.
It shows: changes, not states (one line when it goes down, one when it recovers), a threshold
against blips, an urgent wait for what can't wait, and a bounded network call.
"""

from __future__ import annotations

import os
import urllib.error
import urllib.request
from typing import List, Optional

from watch import INFO, URGENT, Signal, Source

URL = os.environ.get("HEALTH_URL", "")   # e.g. https://example.com/health
TAG = ""                                  # the initiative it belongs to
DOWN_AFTER = 3                            # failed checks in a row before it counts as down


class HttpHealth(Source):
    every = 60

    def poll(self, memory: dict) -> List[Signal]:
        if not URL:
            raise RuntimeError("HEALTH_URL is not set")
        problem = self.check()
        failures = memory.get("failures", 0) + 1 if problem else 0
        memory["failures"] = failures
        down = memory.get("down", False)

        if failures >= DOWN_AFTER and not down:
            memory["down"] = True
            return [Signal("outage", f"{URL} failing {failures} checks in a row: {problem}",
                           "check it now and tell the owner at once", tag=TAG, level=URGENT)]
        if failures == 0 and down:
            memory["down"] = False
            return [Signal("recovered", f"{URL} answers again", "note it for the briefing",
                           tag=TAG, level=INFO)]
        return []

    @staticmethod
    def check() -> Optional[str]:
        """None when healthy, else what went wrong. The site being down is data, not a failure
        of this source, so it is returned, never raised."""
        try:
            req = urllib.request.Request(URL, headers={"User-Agent": "chief-of-staff-health/1"})
            with urllib.request.urlopen(req, timeout=15) as resp:
                return None if 200 <= resp.status < 300 else f"HTTP {resp.status}"
        except urllib.error.HTTPError as exc:
            return f"HTTP {exc.code}"
        except OSError as exc:
            return str(exc)[:120]
