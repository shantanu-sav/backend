"""
Redis handler abstractions for Streams and Pub/Sub operations.

This module provides:
- StreamHandler: Abstract Redis Streams operations (xadd, xread, xinfo)
- PubSubHandler: Abstract Redis Pub/Sub operations (publish, subscribe)
- HeartbeatHandler: Periodic heartbeat management for SSE connections
- Consistent error handling and retry logic
- No code duplication across workers and services
"""

import json
import time
import logging
import asyncio
from typing import Dict, Any, List, Optional, Tuple, AsyncIterator
from redis.asyncio import Redis

logger = logging.getLogger(__name__)


class StreamHandler:
    """
    Handler for Redis Streams operations with built-in retry and circuit breaker.
    
    Consolidates all stream operations used across workers and services:
    - xadd: Add events to streams
    - xread: Read events from streams
    - xinfo: Get stream metadata
    - Consistent event format and error handling
    """
    
    def __init__(self, redis_client):
        """
        Args:
            redis_client: RedisClient instance with circuit breaker
        """
        self.redis_client = redis_client
    
    async def add_event(
        self,
        session_id: str,
        event_type: str,
        event_data: Dict[str, Any],
        maxlen: int = 5000,
        stream_prefix: str = "events"
    ) -> str:
        """
        Add event to Redis Stream with automatic retry and circuit breaker.
        
        Args:
            session_id: Session/project identifier
            event_type: Event type (e.g., "chunk", "status", "error")
            event_data: Event payload data
            maxlen: Maximum stream length (default: 5000)
            stream_prefix: Stream key prefix (default: "events")
            
        Returns:
            Event ID from Redis (e.g., "1234567890123-0")
            
        Raises:
            Exception: If operation fails after retries
            
        Example:
            event_id = await handler.add_event(
                session_id="abc123",
                event_type="chunk",
                event_data={"content": "Hello world"},
                maxlen=1000
            )
        """
        stream_key = f"{stream_prefix}:{session_id}"
        
        # Prepare event payload
        event_payload = {
            "type": event_type,
            "data": json.dumps(event_data),
            "timestamp": str(time.time())
        }
        
        # Execute with retry and circuit breaker
        async def _xadd_operation():
            redis = self.redis_client.redis
            # Upstash Redis requires approximate=True for MAXLEN
            # This ensures compatibility with both local Redis and Upstash
            event_id = await redis.xadd(
                stream_key,
                event_payload,
                maxlen=maxlen,
                approximate=True  # Required for Upstash/Fly Redis
            )
            logger.debug(
                f"✅ Added event to stream '{stream_key}': "
                f"event_id={event_id}, type={event_type}"
            )
            return event_id
        
        return await self.redis_client.execute_with_retry(_xadd_operation)
    
    async def read_events(
        self,
        session_id: str,
        last_event_id: str = "0-0",
        count: int = 1000,
        stream_prefix: str = "events"
    ) -> List[Tuple[str, Dict[str, Any]]]:
        """
        Read events from Redis Stream.
        
        Args:
            session_id: Session/project identifier
            last_event_id: Read events after this ID (default: "0-0" for all)
            count: Maximum events to read (default: 1000)
            stream_prefix: Stream key prefix (default: "events")
            
        Returns:
            List of (event_id, event_data) tuples
            Event data is parsed with type and data fields
            
        Example:
            events = await handler.read_events(
                session_id="abc123",
                last_event_id="1234567890123-0",
                count=100
            )
            for event_id, event_data in events:
                print(f"{event_id}: {event_data['type']}")
        """
        stream_key = f"{stream_prefix}:{session_id}"
        
        # Normalize "0" to "0-0" for reading from beginning
        if last_event_id == "0":
            last_event_id = "0-0"
        
        # For "0-0" (read from beginning), use XRANGE which is inclusive
        # This fixes Upstash/Fly Redis where XREAD with "0-0" skips events
        use_xrange = last_event_id == "0-0"
        
        async def _xread_operation():
            redis = self.redis_client.redis
            
            if use_xrange:
                # XRANGE is inclusive - reads FROM start including first event
                logger.info(f"🔍 Using XRANGE to read from beginning: stream='{stream_key}', count={count}")
                messages = await redis.xrange(stream_key, min="-", max="+", count=count)
                logger.info(f"📦 XRANGE returned {len(messages)} messages")
            else:
                # XREAD is exclusive - reads AFTER the given ID (normal resume behavior)
                logger.info(f"🔍 Using XREAD to resume: stream='{stream_key}', last_event_id='{last_event_id}', count={count}")
                results = await redis.xread(
                    {stream_key: last_event_id},
                    count=count
                )
                # Extract messages from XREAD result
                messages = []
                if results:
                    for _, msgs in results:
                        messages.extend(msgs)
                logger.info(f"📦 XREAD returned {len(messages)} messages")
            
            # Parse results (same format for both XRANGE and XREAD)
            events = []
            for event_id, raw_data in messages:
                # Handle bytes vs string (different Redis client versions)
                event_id_str = event_id.decode() if isinstance(event_id, bytes) else event_id
                
                # Parse event data
                event_type = raw_data.get(b"type") or raw_data.get("type")
                event_json = raw_data.get(b"data") or raw_data.get("data")
                event_timestamp = raw_data.get(b"timestamp") or raw_data.get("timestamp")
                
                # Decode bytes if needed
                if isinstance(event_type, bytes):
                    event_type = event_type.decode()
                if isinstance(event_json, bytes):
                    event_json = event_json.decode()
                if isinstance(event_timestamp, bytes):
                    event_timestamp = event_timestamp.decode()
                
                # Parse JSON data
                try:
                    parsed_data = json.loads(event_json)
                except (json.JSONDecodeError, TypeError):
                    parsed_data = event_json
                
                events.append((event_id_str, {
                    "type": event_type,
                    "data": parsed_data,
                    "timestamp": event_timestamp
                }))
            
            logger.debug(f"📖 Read {len(events)} events from stream '{stream_key}'")
            return events
        
        return await self.redis_client.execute_with_retry(_xread_operation)
    
    async def get_stream_info(
        self,
        session_id: str,
        stream_prefix: str = "events"
    ) -> Dict[str, Any]:
        """
        Get stream metadata (length, first/last entry).
        
        Args:
            session_id: Session/project identifier
            stream_prefix: Stream key prefix (default: "events")
            
        Returns:
            Dict with stream info:
            - length: Total events in stream
            - first_entry: First event ID
            - last_entry: Last event ID
            - exists: Whether stream exists
            
        Example:
            info = await handler.get_stream_info("abc123")
            print(f"Stream has {info['length']} events")
        """
        stream_key = f"{stream_prefix}:{session_id}"
        
        async def _xinfo_operation():
            redis = self.redis_client.redis
            try:
                # Use XLEN for Upstash Redis compatibility (XINFO STREAM not supported)
                logger.debug(f"🔍 Checking stream length for '{stream_key}' using XLEN")
                length = await redis.xlen(stream_key)
                logger.info(f"📊 Stream '{stream_key}' has {length} events (XLEN)")
                
                if length > 0:
                    # Get first and last entry using XRANGE (more compatible than XINFO)
                    logger.debug(f"🔍 Getting first/last entries for '{stream_key}'")
                    first_entries = await redis.xrange(stream_key, min="-", max="+", count=1)
                    last_entries = await redis.xrevrange(stream_key, max="+", min="-", count=1)
                    
                    first_entry = first_entries[0] if first_entries else None
                    last_entry = last_entries[0] if last_entries else None
                    
                    if first_entry:
                        logger.debug(f"📌 First entry: {first_entry[0] if isinstance(first_entry, tuple) else first_entry}")
                    if last_entry:
                        logger.debug(f"📌 Last entry: {last_entry[0] if isinstance(last_entry, tuple) else last_entry}")
                else:
                    logger.warning(f"⚠️ Stream '{stream_key}' exists but has 0 events")
                    first_entry = None
                    last_entry = None
                
                return {
                    "exists": True,
                    "length": length,
                    "first_entry": first_entry,
                    "last_entry": last_entry
                }
            except Exception as e:
                logger.warning(f"❌ Stream '{stream_key}' error: {type(e).__name__}: {e}")
                return {
                    "exists": False,
                    "length": 0,
                    "first_entry": None,
                    "last_entry": None
                }
        
        return await self.redis_client.execute_with_retry(_xinfo_operation)
    
    async def read_all_events(
        self,
        session_id: str,
        last_event_id: str = "0-0",
        stream_prefix: str = "events",
        max_count: int = 5000
    ) -> List[Tuple[str, Dict[str, Any]]]:
        """
        Read events from stream starting from a specific event ID.
        
        Args:
            session_id: Session/project identifier
            last_event_id: Event ID to start reading from (default: "0-0" for all events)
            stream_prefix: Stream key prefix (default: "events")
            max_count: Maximum events to read (default: 5000)
            
        Returns:
            List of (event_id, event_data) tuples
        """
        return await self.read_events(
            session_id=session_id,
            last_event_id=last_event_id,
            count=max_count,
            stream_prefix=stream_prefix
        )
    
    async def clear_stream(
        self,
        session_id: str,
        stream_prefix: str = "events"
    ) -> bool:
        """
        Clear a Redis Stream completely (compatible with Upstash/Fly Redis).
        Uses XTRIM to remove all events, which works reliably across Redis implementations.
        
        Args:
            session_id: Session/project identifier
            stream_prefix: Stream key prefix (default: "events")
            
        Returns:
            True if stream was cleared/deleted, False if it didn't exist
            
        Example:
            cleared = await handler.clear_stream("abc123")
            if cleared:
                print("Stream cleared successfully")
        """
        stream_key = f"{stream_prefix}:{session_id}"
        
        async def _clear_operation():
            logger.info(f"🔍 _clear_operation called for stream: {stream_key}")
            redis = self.redis_client.redis
            
            # Directly try XTRIM (Upstash doesn't support XINFO STREAM)
            try:
                # XTRIM MAXLEN 0 removes all events (Upstash/Fly compatible)
                trimmed = await redis.xtrim(stream_key, maxlen=0, approximate=False)
                
                if trimmed == 0:
                    logger.info(f"ℹ️ Stream '{stream_key}' was already empty or doesn't exist (0 events trimmed)")
                    return False
                
                logger.info(f"🗑️ Cleared {trimmed} events from Redis stream '{stream_key}'")
                return True
                
            except Exception as e:
                # XTRIM failed, try deleting the key instead
                logger.warning(f"⚠️ XTRIM failed for '{stream_key}': {e}, trying DELETE")
                try:
                    deleted = await redis.delete(stream_key)
                    if deleted > 0:
                        logger.info(f"🗑️ Deleted stream key '{stream_key}' (fallback)")
                        return True
                    return False
                except Exception as delete_error:
                    logger.error(f"❌ Failed to delete stream '{stream_key}': {delete_error}")
                    return False
        
        return await self.redis_client.execute_with_retry(_clear_operation)


class PubSubHandler:
    """
    Handler for Redis Pub/Sub operations with built-in retry and circuit breaker.
    
    Consolidates all pub/sub operations used across workers and services:
    - publish: Publish events to channels
    - subscribe: Subscribe to channels and receive messages
    - Consistent event format and error handling
    """
    
    def __init__(self, redis_client):
        """
        Args:
            redis_client: RedisClient instance with circuit breaker
        """
        self.redis_client = redis_client
    
    async def publish_event(
        self,
        session_id: str,
        event_type: str,
        event_data: Dict[str, Any],
        event_id: Optional[str] = None,
        channel_prefix: str = "events"
    ) -> int:
        """
        Publish event to Redis Pub/Sub channel.
        
        Args:
            session_id: Session/project identifier
            event_type: Event type (e.g., "chunk", "status", "error")
            event_data: Event payload data
            event_id: Optional event ID from stream
            channel_prefix: Channel name prefix (default: "events")
            
        Returns:
            Number of subscribers that received the message
            
        Example:
            await handler.publish_event(
                session_id="abc123",
                event_type="chunk",
                event_data={"content": "Hello"},
                event_id="1234567890123-0"
            )
        """
        channel = f"{channel_prefix}:{session_id}"
        
        # Prepare message payload
        message = {
            "type": event_type,
            "data": event_data
        }
        if event_id:
            message["id"] = event_id
        
        async def _publish_operation():
            redis = self.redis_client.redis
            subscriber_count = await redis.publish(
                channel,
                json.dumps(message)
            )
            logger.debug(
                f"📤 Published event to channel '{channel}': "
                f"type={event_type}, subscribers={subscriber_count}"
            )
            return subscriber_count
        
        return await self.redis_client.execute_with_retry(_publish_operation)
    
    async def subscribe_to_channel(
        self,
        session_id: str,
        channel_prefix: str = "events"
    ) -> AsyncIterator[Dict[str, Any]]:
        """
        Subscribe to Redis Pub/Sub channel and yield messages.
        
        Args:
            session_id: Session/project identifier
            channel_prefix: Channel name prefix (default: "events")
            
        Yields:
            Parsed event dictionaries with type and data
            
        Example:
            async for event in handler.subscribe_to_channel("abc123"):
                print(f"Received: {event['type']}")
                if event['type'] == 'done':
                    break
        """
        channel = f"{channel_prefix}:{session_id}"
        redis = self.redis_client.redis
        pubsub = redis.pubsub()
        
        try:
            await pubsub.subscribe(channel)
            logger.info(f"📡 Subscribed to channel '{channel}'")
            
            async for message in pubsub.listen():
                if message["type"] == "message":
                    try:
                        # Parse JSON message
                        event_data = json.loads(message["data"])
                        yield event_data
                    except (json.JSONDecodeError, TypeError) as e:
                        logger.error(f"Error parsing pub/sub message: {e}")
                        continue
                        
        except Exception as e:
            logger.error(f"Error in pub/sub subscription for '{channel}': {e}")
            raise
        finally:
            await pubsub.unsubscribe(channel)
            await pubsub.close()
            logger.info(f"📡 Unsubscribed from channel '{channel}'")
    
    async def publish_to_stream_and_pubsub(
        self,
        session_id: str,
        event_type: str,
        event_data: Dict[str, Any],
        stream_handler: StreamHandler,
        maxlen: int = 5000
    ) -> Tuple[str, int]:
        """
        Publish event to BOTH Redis Stream (persistence) and Pub/Sub (real-time).
        
        This is the most common pattern: write to Stream for history,
        publish to Pub/Sub for real-time delivery.
        
        Args:
            session_id: Session/project identifier
            event_type: Event type
            event_data: Event payload data
            stream_handler: StreamHandler instance for xadd
            maxlen: Maximum stream length
            
        Returns:
            Tuple of (event_id, subscriber_count)
            
        Example:
            event_id, subs = await pubsub_handler.publish_to_stream_and_pubsub(
                session_id="abc123",
                event_type="chunk",
                event_data={"content": "Hello"},
                stream_handler=stream_handler
            )
        """
        # Write to Stream first (persistence)
        event_id = await stream_handler.add_event(
            session_id=session_id,
            event_type=event_type,
            event_data=event_data,
            maxlen=maxlen
        )
        
        # Publish to Pub/Sub (real-time fanout)
        subscriber_count = await self.publish_event(
            session_id=session_id,
            event_type=event_type,
            event_data=event_data,
            event_id=event_id
        )
        
        return event_id, subscriber_count


class HeartbeatHandler:
    """
    Handler for periodic heartbeat management in async SSE streams.
    
    Provides:
    - Automatic heartbeat interval tracking
    - SSE-formatted heartbeat messages
    - Works with any async streaming pattern
    - Lightweight and stateless
    """
    
    def __init__(self, interval: int = 15):
        """
        Initialize heartbeat handler.
        
        Args:
            interval: Seconds between heartbeats (default: 15)
        """
        self.interval = interval
        self.last_heartbeat = 0.0
    
    def should_send_heartbeat(self) -> bool:
        """
        Check if it's time to send a heartbeat.
        
        Returns:
            True if heartbeat interval has elapsed, False otherwise
            
        Example:
            handler = HeartbeatHandler(interval=15)
            if handler.should_send_heartbeat():
                yield handler.get_heartbeat_sse()
        """
        current_time = asyncio.get_event_loop().time()
        if current_time - self.last_heartbeat >= self.interval:
            self.last_heartbeat = current_time
            return True
        return False
    
    def get_heartbeat_sse(self) -> str:
        """
        Get SSE-formatted ping/heartbeat message.
        
        Returns:
            SSE heartbeat string ready to yield to client
            
        Format:
            event: ping
            data: {"status": "ok", "timestamp": 1234567890.123}
            
        Example:
            heartbeat_msg = handler.get_heartbeat_sse()
            yield heartbeat_msg  # Sends to SSE client
        """
        timestamp = asyncio.get_event_loop().time()
        return f"event: ping\ndata: {json.dumps({'status': 'streaming', 'timestamp': timestamp})}\n\n"
    
    def reset(self):
        """
        Reset heartbeat timer to current time.
        
        Useful when manually sending messages and want to postpone
        the next automatic heartbeat.
        
        Example:
            handler.reset()  # Restart interval from now
        """
        self.last_heartbeat = asyncio.get_event_loop().time()
    
    def get_time_until_next_heartbeat(self) -> float:
        """
        Get seconds remaining until next heartbeat.
        
        Returns:
            Seconds until next heartbeat (0.0 if overdue)
            
        Example:
            remaining = handler.get_time_until_next_heartbeat()
            print(f"Next heartbeat in {remaining:.1f}s")
        """
        current_time = asyncio.get_event_loop().time()
        elapsed = current_time - self.last_heartbeat
        remaining = max(0.0, self.interval - elapsed)
        return remaining