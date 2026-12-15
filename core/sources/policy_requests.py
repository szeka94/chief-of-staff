"""Daily pi permission review. Copy into the manager's sources and set enabled = True."""

from __future__ import annotations

import datetime as dt
import time
from collections import Counter, defaultdict
from pathlib import Path

import hub
import instance
import policy
from watch import INFO, TEXT_LIMIT, Signal, Source


class PolicyRequests(Source):
    enabled = False
    every = 600
    home: Path = None
    root: Path = None
    clock = staticmethod(time.time)

    def poll(self, memory: dict) -> list:
        if not self.enabled:
            return []
        inst = instance.load(self.home)
        today = dt.datetime.fromtimestamp(self.clock()).date()
        if inst.kind != "manager" or memory.get("day") == today.isoformat():
            return []
        root = self.root or hub.default_spool()
        start = dt.datetime.combine(today - dt.timedelta(days=1), dt.time()).timestamp()
        end = dt.datetime.combine(today, dt.time()).timestamp()
        home = str(inst.home.resolve())
        denials, requests, answers = defaultdict(Counter), Counter(), defaultdict(list)
        for folder, glob in (("denials", "d-*.json"), ("requests", "r-*.json")):
            for path in (root / folder).glob(glob):
                try:
                    row = policy.record(root, folder, path.stem)
                    if folder == "denials" and row["home"] == home:
                        when = dt.datetime.fromisoformat(row["when"]).timestamp()
                        if start <= when < end:
                            args = row["call"]["input"]
                            tool = policy.translate(row["call"]["tool"], args, tuple(row["servers"]))
                            call = tool.name or row["call"]["tool"]
                            if tool.name == "Bash" and isinstance(args.get("command"), str):
                                call = args["command"].strip() or call
                            elif tool.name in policy.READS + policy.WRITES:
                                target = args.get("path", args.get("file_path"))
                                if isinstance(target, str) and target:
                                    call = f"{call}({target})"
                            denials[row["initiative"]][call] += 1
                    elif folder == "requests" and row["identity"][0] == home:
                        name = row["identity"][1]
                        if start <= row["when"] < end:
                            requests[name] += 1
                        decided = row.get("decided")
                        if decided is not None and start <= decided < end:
                            answers[name].append(decided - row["when"])
                except (OSError, ValueError, KeyError, IndexError, TypeError):
                    continue  # One old or unreadable record cannot hide the rest.
        if not self.dry_run:
            policy.expire(inst.home, now=dt.datetime.fromtimestamp(self.clock()).astimezone())
        lines = []
        for name in sorted(set(hub.known(inst.home)) | denials.keys() | requests.keys() | answers.keys()):
            waits = answers[name]
            timing = f"{sum(waits) / len(waits) / 60:.1f} min on average ({len(waits)} answered)" if waits else "no answers"
            count = requests[name]
            noun = "request" if count == 1 else "requests"
            prefix, suffix = f"Yesterday: {count} {noun}; most denied: ", f"; {timing}"
            calls = [(call, f" ({n})") for call, n in denials[name].most_common(3)]
            top = ", ".join(call + tally for call, tally in calls) or "none"
            if len(prefix + top + suffix) > TEXT_LIMIT:
                # Leave room for every count, separator and the answer timing before shortening calls.
                budget = TEXT_LIMIT - len(prefix + suffix) - sum(len(tally) + 2 for _, tally in calls)
                width = budget // max(1, len(calls))
                top = ", ".join((call if len(call) <= width else call[:width - 1] + "…") + tally
                                for call, tally in calls)
            lines.append(Signal("policy_requests", f"{prefix}{top}{suffix}",
                                "review repeated requests with the grant-permission skill", tag=name, level=INFO))
        memory["day"] = today.isoformat()
        return lines
