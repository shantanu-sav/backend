"""
Minimal ARQ Queue Monitor
Tracks jobs in queue, in progress, and completed jobs
"""
import asyncio
import redis.asyncio as redis
from datetime import datetime, UTC
from typing import Dict, List, Optional
import json
import re


class QueueMonitor:
    def __init__(self, redis_url: str = "redis://localhost:6379"):
        self.redis_url = redis_url
        self.redis_client = None
        
    async def connect(self):
        """Connect to Redis"""
        if not self.redis_client:
            self.redis_client = await redis.from_url(self.redis_url, decode_responses=False)
    
    async def close(self):
        """Close Redis connection"""
        if self.redis_client:
            await self.redis_client.aclose()
    
    def _parse_health_check(self, health_data: bytes) -> Dict:
        """Parse ARQ health check string"""
        try:
            health_str = health_data.decode('utf-8')
            
            # Parse: "Feb-12 16:22:52 j_complete=1 j_failed=0 j_retried=0 j_ongoing=0 queued=0"
            stats = {
                'completed': 0,
                'failed': 0,
                'retried': 0,
                'in_progress': 0,
                'queued': 0
            }
            
            # Extract values using regex
            if match := re.search(r'j_complete=(\d+)', health_str):
                stats['completed'] = int(match.group(1))
            if match := re.search(r'j_failed=(\d+)', health_str):
                stats['failed'] = int(match.group(1))
            if match := re.search(r'j_retried=(\d+)', health_str):
                stats['retried'] = int(match.group(1))
            if match := re.search(r'j_ongoing=(\d+)', health_str):
                stats['in_progress'] = int(match.group(1))
            if match := re.search(r'queued=(\d+)', health_str):
                stats['queued'] = int(match.group(1))
            
            return stats
        except:
            return {'completed': 0, 'failed': 0, 'retried': 0, 'in_progress': 0, 'queued': 0}
    
    async def get_queue_stats(self) -> Dict:
        """Get comprehensive queue statistics from ARQ health checks"""
        await self.connect()
        
        stats = {
            "timestamp": datetime.now(UTC).isoformat(),
            "workers": {},
            "totals": {
                "queued": 0,
                "in_progress": 0,
                "completed": 0,
                "failed": 0,
                "retried": 0
            }
        }
        
        # Look for health check keys
        all_keys = await self.redis_client.keys(b"arq:*:health-check")
        
        for key in all_keys:
            key_str = key.decode('utf-8')
            worker_name = key_str.replace('arq:', '').replace(':health-check', '')
            
            # Rename for clarity
            if worker_name == "queue":
                worker_name = "generation"
            
            health_data = await self.redis_client.get(key)
            if health_data:
                worker_stats = self._parse_health_check(health_data)
                stats["workers"][worker_name] = worker_stats
                
                # Add to totals
                for key in stats["totals"]:
                    stats["totals"][key] += worker_stats.get(key, 0)
        
        # Also count result keys for completed jobs
        result_keys = await self.redis_client.keys(b"arq:result:*")
        stats["cached_results"] = len(result_keys)
        
        return stats
    
    async def get_simple_stats(self) -> str:
        """Get simple one-line stats string"""
        stats = await self.get_queue_stats()
        totals = stats["totals"]
        
        return (f"Total: {totals['queued']} pending | "
                f"{totals['in_progress']} in progress | "
                f"{totals['completed']} completed | "
                f"{totals['failed']} failed")


async def main():
    """Simple CLI monitoring"""
    import os
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    
    monitor = QueueMonitor(redis_url)
    
    try:
        stats = await monitor.get_queue_stats()
        
        print("\n" + "="*60)
        print("ARQ WORKER MONITOR")
        print("="*60)
        print(f"Time: {stats['timestamp']}")
        print()
        
        if not stats["workers"]:
            print("❌ No active workers found")
        else:
            # Show each worker type
            for worker_name, worker_stats in sorted(stats["workers"].items()):
                print(f"\n{'='*60}")
                print(f"🔧 {worker_name.upper()} WORKER")
                print(f"{'='*60}")
                print(f"   ⏳ Queued (Pending):  {worker_stats['queued']}")
                print(f"   🔄 In Progress:       {worker_stats['in_progress']}")
                print(f"   ✅ Completed:         {worker_stats['completed']}")
                print(f"   ❌ Failed:            {worker_stats['failed']}")
                print(f"   🔁 Retried:           {worker_stats['retried']}")
            
            # Show totals
            print(f"\n{'='*60}")
            print(f"📊 TOTALS (ALL WORKERS)")
            print(f"{'='*60}")
            totals = stats["totals"]
            print(f"   ⏳ Queued:      {totals['queued']}")
            print(f"   🔄 In Progress: {totals['in_progress']}")
            print(f"   ✅ Completed:   {totals['completed']}")
            print(f"   ❌ Failed:      {totals['failed']}")
            print(f"   🔁 Retried:     {totals['retried']}")
        
        print(f"\n💾 Cached Results: {stats['cached_results']}")
        print("\n" + "="*60)
        print(await monitor.get_simple_stats())
        print("="*60 + "\n")
        
    finally:
        await monitor.close()


if __name__ == "__main__":
    asyncio.run(main())
