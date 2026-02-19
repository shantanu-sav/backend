"""
ARQ Queue Dashboard — Human-readable job status overview.
Run: python redis_debug.py
"""
import asyncio
import pickle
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


def try_unpickle(raw):
    """Try to deserialize an ARQ job/result payload."""
    try:
        return pickle.loads(raw)
    except Exception:
        return None


def fmt_ts(epoch_ms):
    """Format epoch milliseconds to readable time."""
    try:
        dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        return dt.strftime("%Y-%m-%d %H:%M:%S UTC")
    except Exception:
        return str(epoch_ms)


def age_str(epoch_ms):
    """How long ago in human terms."""
    try:
        now = datetime.now(tz=timezone.utc)
        dt = datetime.fromtimestamp(epoch_ms / 1000, tz=timezone.utc)
        delta = now - dt
        secs = int(delta.total_seconds())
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

        # ── Collect job IDs from all sources ──
        job_ids = set()
        for k in all_keys:
            for prefix in ("arq:job:", "arq:in-progress:", "arq:retry:", "arq:result:"):
                if k.startswith(prefix):
                    job_ids.add(k[len(prefix):])

        # Also collect from queue sorted sets
        queue_names = [k for k in all_keys if k.startswith("arq:queue") and ":health-check" not in k]
        queued_ids = {}  # job_id -> (queue_name, enqueue_time_ms)
        for qname in queue_names:
            items = await client.zrange(qname, 0, -1, withscores=True)
            for member, score in items:
                jid = safe_decode(member)
                if jid:
                    job_ids.add(jid)
                    queued_ids[jid] = (qname, score)

        # ── Gather per-job info ──
        jobs = []
        for jid in sorted(job_ids):
            info = {"id": jid[:12], "full_id": jid}

            # Job payload
            raw_job = await client.get(f"arq:job:{jid}".encode())
            if raw_job:
                data = try_unpickle(raw_job)
                if data and isinstance(data, dict):
                    info["function"] = data.get("function", "?")
                    info["enqueue_time"] = data.get("enqueue_time", None)
                    # Try to extract project_uid from args/kwargs
                    args = data.get("args", ())
                    kwargs = data.get("kwargs", {})
                    info["project_uid"] = kwargs.get("project_uid") or (args[0] if args else None)
                    info["prompt"] = (kwargs.get("prompt") or (args[1] if len(args) > 1 else ""))
                    if info["prompt"] and len(info["prompt"]) > 60:
                        info["prompt"] = info["prompt"][:60] + "..."
                elif data and isinstance(data, (list, tuple)):
                    # ARQ stores as tuple: (function, args, kwargs, ...)
                    info["function"] = data[0] if len(data) > 0 else "?"
                    args = data[1] if len(data) > 1 else ()
                    kwargs = data[2] if len(data) > 2 else {}
                    info["project_uid"] = kwargs.get("project_uid") or (args[0] if args else None)
                    info["prompt"] = (kwargs.get("prompt") or (args[1] if len(args) > 1 else ""))
                    if info["prompt"] and len(str(info["prompt"])) > 60:
                        info["prompt"] = str(info["prompt"])[:60] + "..."

            # Status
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

            if has_result and not in_progress:
                info["status"] = "✅ COMPLETED"
                # Try to read result
                raw_result = await client.get(f"arq:result:{jid}".encode())
                if raw_result:
                    result_data = try_unpickle(raw_result)
                    if result_data and isinstance(result_data, dict):
                        info["success"] = result_data.get("success", "?")
                        info["duration"] = result_data.get("duration_seconds") or result_data.get("duration", "?")
                        err = result_data.get("error")
                        if err:
                            info["error"] = str(err)[:80]
            elif in_progress and retry_count > 0:
                info["status"] = f"🔴 STUCK (in-progress + retry={retry_count})"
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

        # ── Print Dashboard ──
        print("\n" + "=" * 70)
        print("  ARQ QUEUE DASHBOARD")
        print("=" * 70)

        # Health summary
        if health_info:
            print("\n📊 WORKER HEALTH:")
            for hk, val in health_info.items():
                queue_label = hk.replace("arq:", "").replace(":health-check", "") or "default"
                print(f"   [{queue_label}] {val}")

        # Categorize jobs
        stuck = [j for j in jobs if "STUCK" in j.get("status", "")]
        running = [j for j in jobs if "RUNNING" in j.get("status", "")]
        queued = [j for j in jobs if "QUEUED" in j.get("status", "")]
        completed = [j for j in jobs if "COMPLETED" in j.get("status", "")]
        other = [j for j in jobs if j not in stuck + running + queued + completed]

        # Summary counts
        print(f"\n📈 SUMMARY: {len(jobs)} total jobs — "
              f"✅ {len(completed)} done | 🟡 {len(running)} running | "
              f"⏳ {len(queued)} queued | 🔴 {len(stuck)} stuck")

        # ── Stuck jobs (most important) ──
        if stuck:
            print(f"\n🔴 STUCK JOBS ({len(stuck)}) — These need attention!")
            print("-" * 70)
            for j in stuck:
                print(f"  Job:      {j['full_id']}")
                print(f"  Status:   {j['status']}")
                if "function" in j:
                    print(f"  Function: {j['function']}")
                if j.get("project_uid"):
                    print(f"  Project:  {j['project_uid']}")
                if j.get("prompt"):
                    print(f"  Prompt:   {j['prompt']}")
                print(f"  Fix:      redis-cli DEL arq:in-progress:{j['full_id']} arq:retry:{j['full_id']}")
                print()

        # ── Running jobs ──
        if running:
            print(f"\n🟡 RUNNING ({len(running)}):")
            print("-" * 70)
            for j in running:
                fn = j.get("function", "?")
                proj = j.get("project_uid", "?")
                print(f"  {j['id']}  {fn}  project={proj}")

        # ── Queued jobs ──
        if queued:
            print(f"\n⏳ QUEUED ({len(queued)}):")
            print("-" * 70)
            for j in queued:
                fn = j.get("function", "?")
                wait = j.get("waiting", "?")
                print(f"  {j['id']}  {fn}  waiting={wait}")

        # ── Completed jobs ──
        if completed:
            print(f"\n✅ COMPLETED ({len(completed)}):")
            print("-" * 70)
            for j in completed:
                fn = j.get("function", "?")
                dur = j.get("duration", "?")
                success = j.get("success", "?")
                err = j.get("error", "")
                line = f"  {j['id']}  {fn}  duration={dur}s  success={success}"
                if err:
                    line += f"  error={err}"
                print(line)

        if not jobs:
            print("\n  No jobs found in Redis. Queue is empty.")

        print("\n" + "=" * 70)

    finally:
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(inspect_redis())
