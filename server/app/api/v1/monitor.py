"""
Simple monitoring API endpoint
"""
from fastapi import APIRouter, Depends
from app.utils.queue_monitor import QueueMonitor
from app.core.dependencies import get_redis_url
import os

router = APIRouter(prefix="/monitor", tags=["monitoring"])


@router.get("/queue")
async def get_queue_status():
    """
    Get current queue statistics
    Returns pending, in-progress, and stuck job counts
    """
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    monitor = QueueMonitor(redis_url)
    
    try:
        stats = await monitor.get_queue_stats()
        
        # Calculate totals
        total_pending = sum(q["pending"] for q in stats["queues"].values())
        total_in_progress = sum(q["in_progress"] for q in stats["queues"].values())
        total_stuck = sum(q["stuck"] for q in stats["queues"].values())
        
        return {
            "status": "healthy" if total_stuck == 0 else "warning",
            "summary": {
                "total_pending": total_pending,
                "total_in_progress": total_in_progress,
                "total_stuck": total_stuck
            },
            "queues": stats["queues"],
            "timestamp": stats["timestamp"]
        }
    finally:
        await monitor.close()


@router.get("/queue/simple")
async def get_queue_simple():
    """
    Get simple queue status (minimal response)
    """
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    monitor = QueueMonitor(redis_url)
    
    try:
        stats = await monitor.get_queue_stats()
        
        total_pending = sum(q["pending"] for q in stats["queues"].values())
        total_in_progress = sum(q["in_progress"] for q in stats["queues"].values())
        total_stuck = sum(q["stuck"] for q in stats["queues"].values())
        
        return {
            "pending": total_pending,
            "in_progress": total_in_progress,
            "stuck": total_stuck,
            "healthy": total_stuck == 0
        }
    finally:
        await monitor.close()
