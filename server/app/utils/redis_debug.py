"""
ARQ Queue Dashboard — Human-readable job status overview.
Run: python redis_debug.py
"""
import asyncio
import pickle
import re
import redis.asyncio as redis
import os
from datetime import datetime, timezone


def safe_decode(value):
    if isinstance(value, bytes):
        try:
            return value.decode("utf-8")
        except Exception:
            return None
    return str(value)


def try_deserialize(raw):
    """Try every known method to deserialize ARQ job/result payload."""
    # Method 1: pickle (ARQ default serializer)
    try:
        return pickle.loads(raw)
    except Exception:
        pass

    # Method 2: msgpack
    try:
        import msgpack
        return msgpack.unpackb(raw, raw=False)
    except Exception:
        pass

    # Method 3: msgpack with strict_map_key=False
    try:
        import msgpack
        return msgpack.unpackb(raw, raw=False, strict_map_key=False)
    except Exception:
        pass

    return None


def extract_strings_from_bytes(raw, min_len=4):
    """Fallback: extract readable ASCII/UTF-8 strings from raw binary data."""
    strings = []
    try:
        # Find sequences of printable characters
        found = re.findall(rb'[\x20-\x7e]{%d,}' % min_len, raw)
        strings = [s.decode('ascii', errors='ignore') for s in found]
    except Exception:
        pass
    return strings


def extract_job_details(data):
    """Extract function, project_uid, prompt from deserialized data (any shape)."""
    info = {}

    if isinstance(data, dict):
        # Direct dict: {function, args, kwargs, ...}
        info["function"] = str(data.get("function") or data.get("f") or "?")
        args = data.get("args") or data.get("a") or ()
        kwargs = data.get("kwargs") or data.get("kw") or {}
        if isinstance(args, (list, tuple)) and len(args) > 0:
            info["project_uid"] = str(args[0])
        if isinstance(kwargs, dict):
            if kwargs.get("project_uid"):
                info["project_uid"] = str(kwargs["project_uid"])
            if kwargs.get("prompt"):
                info["prompt"] = str(kwargs["prompt"])
            if kwargs.get("user_id"):
                info["user_id"] = str(kwargs["user_id"])
        if isinstance(args, (list, tuple)) and len(args) > 1 and not info.get("prompt"):
            info["prompt"] = str(args[1])

        # For result dicts
        if "success" in data:
            info["success"] = data["success"]
        if "duration_seconds" in data:
            info["duration"] = data["duration_seconds"]
        if "result" in data and isinstance(data["result"], dict):
            info["success"] = data["result"].get("success", "?")
            info["duration"] = data["result"].get("duration_seconds", "?")
        if "error" in data and data["error"]:
            info["error"] = str(data["error"])[:100]

    elif isinstance(data, (list, tuple)):
        # Tuple format: (function, args, kwargs, job_try, enqueue_time, ...)
        if len(data) > 0:
            info["function"] = str(data[0])
        args = data[1] if len(data) > 1 and isinstance(data[1], (list, tuple)) else ()
        kwargs = data[2] if len(data) > 2 and isinstance(data[2], dict) else {}
        if args and len(args) > 0:
            info["project_uid"] = str(args[0])
        if kwargs.get("project_uid"):
            info["project_uid"] = str(kwargs["project_uid"])
        if kwargs.get("prompt"):
            info["prompt"] = str(kwargs["prompt"])
        elif len(args) > 1:
            info["prompt"] = str(args[1])

    # Truncate prompt
    if info.get("prompt") and len(info["prompt"]) > 80:
        info["prompt"] = info["prompt"][:80] + "..."

    return info


def extract_result_details(data):
    """Extract result info — handles ARQ's wrapper format."""
    info = {}
    
    if isinstance(data, dict):
        # ARQ wraps results as: {t: timestamp, r: actual_result, s: success}
        # or: {success: bool, duration_seconds: float, ...}
        actual = data
        if "r" in data:
            actual = data.get("r", data)
            if isinstance(actual, dict):
                info["success"] = actual.get("success", "?")
                info["duration"] = actual.get("duration_seconds", "?")
                if actual.get("error"):
                    info["error"] = str(actual["error"])[:100]
                if actual.get("project_uid"):
                    info["project_uid"] = str(actual["project_uid"])
            info["arq_success"] = data.get("s", "?")
        else:
            info["success"] = actual.get("success", "?")
            info["duration"] = actual.get("duration_seconds") or actual.get("duration", "?")
            if actual.get("error"):
                info["error"] = str(actual["error"])[:100]
            if actual.get("project_uid"):
                info["project_uid"] = str(actual["project_uid"])
    
    elif isinstance(data, (list, tuple)) and len(data) >= 2:
        # Could be (timestamp, result_dict, success_bool)
        for item in data:
            if isinstance(item, dict):
                info = extract_result_details(item)
                break
    
    return info


def fmt_ts(epoch_ms):
    try:
        dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        return dt.strftime("%H:%M:%S UTC")
    except Exception:
        return str(epoch_ms)


def age_str(epoch_ms):
    try:
        now = datetime.now(tz=timezone.utc)
        dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        secs = int((now - dt).total_seconds())
        if secs < 0:
            return "scheduled"
        if secs < 60:
            return f"{secs}s ago"
        elif secs < 3600:
            return f"{secs // 60}m {secs % 60}s ago"
        else:
            return f"{secs // 3600}h {(secs % 3600) // 60}m ago"
    except Exception:
        return "?"


async def inspect_redis():
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    client = await redis.from_url(redis_url, decode_responses=False)

    try:
        all_keys = [safe_decode(k) for k in await client.keys(b"arq:*") if safe_decode(k)]

        # ── Collect job IDs ──
        job_ids = set()
        for k in all_keys:
            for prefix in ("arq:job:", "arq:in-progress:", "arq:retry:", "arq:result:"):
                if k.startswith(prefix):
                    job_ids.add(k[len(prefix):])

        # Collect from queue sorted sets
        queue_names = [k for k in all_keys if k.startswith("arq:queue") and ":health-check" not in k
                       and k.startswith("arq:queue")]
        # Also check arq:context sorted set
        context_sets = [k for k in all_keys if k == "arq:context"]
        queue_names.extend(context_sets)
        
        queued_ids = {}
        for qname in queue_names:
            try:
                items = await client.zrange(qname, 0, -1, withscores=True)
                for member, score in items:
                    jid = safe_decode(member)
                    if jid:
                        job_ids.add(jid)
                        queued_ids[jid] = (qname, score)
            except Exception:
                pass

        # ── Gather per-job info ──
        jobs = []
        for jid in sorted(job_ids):
            info = {"id": jid[:12], "full_id": jid}

            # ── Job payload ──
            raw_job = await client.get(f"arq:job:{jid}".encode())
            if raw_job:
                data = try_deserialize(raw_job)
                if data:
                    details = extract_job_details(data)
                    info.update(details)
                
                # Fallback: extract strings from raw bytes
                if not info.get("function") or info.get("function") == "?":
                    raw_strings = extract_strings_from_bytes(raw_job, min_len=8)
                    for s in raw_strings:
                        if "task" in s.lower() or "generate" in s.lower():
                            info["function"] = s
                            break
                    # Try to find project_uid pattern (UUID-like)
                    if not info.get("project_uid"):
                        for s in raw_strings:
                            if len(s) >= 20 and "-" in s:
                                info["project_uid"] = s
                                break

            # ── Determine queue type ──
            if jid in queued_ids:
                qname = queued_ids[jid][0]
                if "context" in qname:
                    info.setdefault("queue", "context")
                else:
                    info.setdefault("queue", "generation")

            # ── Status ──
            in_progress = await client.exists(f"arq:in-progress:{jid}".encode())
            retry_raw = await client.get(f"arq:retry:{jid}".encode())
            has_result = await client.exists(f"arq:result:{jid}".encode())
            in_queue = jid in queued_ids

            retry_count = 0
            if retry_raw:
                try:
                    retry_count = int(safe_decode(retry_raw) or 0)
                except Exception:
                    retry_count = 1

            # Check how long the job has been in-progress using the key's TTL.
            # ARQ sets TTL = job_timeout on arq:in-progress:{jid}. If the TTL
            # is gone (key persisted without expiry) or very low relative to
            # the original timeout, the job is likely stuck. We use a threshold
            # of 1200s (max job_timeout across workers) to detect truly stuck jobs.
            in_progress_ttl = -2  # default: key doesn't exist
            if in_progress:
                in_progress_ttl = await client.ttl(f"arq:in-progress:{jid}".encode())
                # ttl returns -2 if key missing, -1 if no expiry set

            # A job is stuck if: in-progress with no TTL (orphaned key) or
            # in-progress with retries AND the TTL is very low (nearly expired,
            # meaning it's been running for almost the full timeout).
            STUCK_TTL_THRESHOLD = 60  # seconds remaining — nearly expired
            is_stuck = (
                in_progress
                and retry_count > 0
                and (in_progress_ttl == -1 or (0 < in_progress_ttl < STUCK_TTL_THRESHOLD))
            )

            if has_result and not in_progress:
                info["status"] = "✅ COMPLETED"
                raw_result = await client.get(f"arq:result:{jid}".encode())
                if raw_result:
                    result_data = try_deserialize(raw_result)
                    if result_data:
                        result_info = extract_result_details(result_data)
                        # Don't overwrite job-level project_uid with result
                        proj = info.get("project_uid")
                        info.update(result_info)
                        if proj:
                            info["project_uid"] = proj
                    else:
                        # Fallback: extract from raw bytes
                        raw_strings = extract_strings_from_bytes(raw_result, min_len=8)
                        for s in raw_strings:
                            if "true" in s.lower():
                                info["success"] = True
                                break
                            elif "false" in s.lower():
                                info["success"] = False
                                break

            elif in_progress and is_stuck:
                info["status"] = f"🔴 STUCK (retry={retry_count}, ttl={in_progress_ttl}s)"
            elif in_progress and retry_count > 0:
                info["status"] = f"🟡 RUNNING (retry={retry_count})"
            elif in_progress:
                info["status"] = "🟡 RUNNING"
            elif in_queue:
                info["status"] = "⏳ QUEUED"
                _, enq_time = queued_ids[jid]
                info["queued_at"] = fmt_ts(enq_time)
                info["waiting"] = age_str(enq_time)
            elif retry_count > 0 and not has_result:
                info["status"] = f"🟠 RETRYING (attempt {retry_count + 1})"
            else:
                info["status"] = "❓ UNKNOWN"

            jobs.append(info)

        # ── Health checks ──
        health_keys = [k for k in all_keys if "health-check" in k]
        health_info = {}
        for hk in health_keys:
            raw = await client.get(hk.encode())
            if raw:
                health_info[hk] = safe_decode(raw) or "<binary>"

        # ═══════════════════════════════════════════════════════════════════
        #  PRINT DASHBOARD
        # ═══════════════════════════════════════════════════════════════════
        print("\n" + "=" * 74)
        print("  ARQ QUEUE DASHBOARD")
        print("=" * 74)

        if health_info:
            print("\n📊 WORKER HEALTH:")
            for hk, val in health_info.items():
                label = hk.replace("arq:", "").replace(":health-check", "") or "default"
                print(f"   [{label}] {val}")

        # Categorize
        stuck = [j for j in jobs if "STUCK" in j.get("status", "")]
        running = [j for j in jobs if "RUNNING" in j.get("status", "")]
        queued = [j for j in jobs if "QUEUED" in j.get("status", "")]
        completed = [j for j in jobs if "COMPLETED" in j.get("status", "")]

        print(f"\n📈 SUMMARY: {len(jobs)} jobs — "
              f"✅ {len(completed)} done | 🟡 {len(running)} running | "
              f"⏳ {len(queued)} queued | 🔴 {len(stuck)} stuck")

        # ── Stuck ──
        if stuck:
            print(f"\n{'='*74}")
            print(f"  🔴 STUCK JOBS ({len(stuck)})")
            print(f"{'='*74}")
            for j in stuck:
                fn = j.get("function", "?")
                proj = j.get("project_uid", "unknown")
                q = j.get("queue", "?")
                uid = j.get("user_id", "?")
                prompt = j.get("prompt", "")
                print(f"\n  Job ID:      {j['full_id']}")
                print(f"  Status:      {j['status']}")
                print(f"  Function:    {fn}")
                print(f"  Queue:       {q}")
                print(f"  Project UID: {proj}")
                print(f"  User ID:     {uid}")
                if prompt:
                    print(f"  Prompt:      {prompt}")
                print(f"  🔧 Fix: redis-cli DEL arq:in-progress:{j['full_id']} arq:retry:{j['full_id']}")

        # ── Running ──
        if running:
            print(f"\n{'='*74}")
            print(f"  🟡 RUNNING ({len(running)})")
            print(f"{'='*74}")
            for j in running:
                fn = j.get("function", "?")
                proj = j.get("project_uid", "?")
                print(f"  {j['id']}  fn={fn}  project={proj}")

        # ── Queued ──
        if queued:
            print(f"\n{'='*74}")
            print(f"  ⏳ QUEUED ({len(queued)})")
            print(f"{'='*74}")
            for j in queued:
                fn = j.get("function", "?")
                proj = j.get("project_uid", "?")
                wait = j.get("waiting", "?")
                print(f"  {j['id']}  fn={fn}  project={proj}  waiting={wait}")

        # ── Completed ──
        if completed:
            print(f"\n{'='*74}")
            print(f"  ✅ COMPLETED ({len(completed)})")
            print(f"{'='*74}")
            for j in completed:
                fn = j.get("function", "?")
                proj = j.get("project_uid", "unknown")
                dur = j.get("duration", "?")
                success = j.get("success", "?")
                err = j.get("error", "")
                print(f"  {j['id']}  fn={fn}  project={proj}  duration={dur}s  success={success}", end="")
                if err:
                    print(f"  error={err}", end="")
                print()

        if not jobs:
            print("\n  🟢 Queue is empty — no jobs in Redis.")

        # ── Cleanup command ──
        if stuck:
            print(f"\n{'='*74}")
            print("  🧹 CLEANUP: Run this to clear ALL stuck jobs:")
            parts = []
            for j in stuck:
                parts.append(f"arq:in-progress:{j['full_id']}")
                parts.append(f"arq:retry:{j['full_id']}")
            print(f"  redis-cli DEL {' '.join(parts)}")

        print("\n" + "=" * 74)

    finally:
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(inspect_redis())
