"""
Debug script to see actual Redis structure
"""
import asyncio
import redis.asyncio as redis
import os


async def inspect_redis():
    redis_url = os.getenv("REDIS_URL", "redis://localhost:6379")
    client = await redis.from_url(redis_url, decode_responses=False)  # Handle binary data
    
    try:
        print("\n" + "="*60)
        print("REDIS STRUCTURE INSPECTION")
        print("="*60)
        
        # Get all ARQ keys
        all_keys = await client.keys(b"arq:*")
        print(f"\n📦 Found {len(all_keys)} ARQ keys\n")
        
        if not all_keys:
            print("❌ No ARQ keys found in Redis!")
            print("\nTip: Make sure workers are running and jobs have been queued")
            return
        
        def safe_decode(value):
            """Safely decode bytes to string"""
            if isinstance(value, bytes):
                try:
                    return value.decode('utf-8')
                except:
                    return f"<binary:{len(value)} bytes>"
            return str(value)
        
        for key in sorted(all_keys):
            key_str = safe_decode(key)
            try:
                key_type = safe_decode(await client.type(key))
                
                if key_type == "list":
                    length = await client.llen(key)
                    print(f"📝 {key_str}")
                    print(f"   Type: LIST | Length: {length}")
                    
                elif key_type == "zset":
                    count = await client.zcard(key)
                    print(f"📊 {key_str}")
                    print(f"   Type: SORTED SET | Count: {count}")
                    if count > 0 and count <= 5:
                        items = await client.zrange(key, 0, -1, withscores=True)
                        for item, score in items:
                            print(f"      - {safe_decode(item)}: {score}")
                            
                elif key_type == "hash":
                    count = await client.hlen(key)
                    print(f"🗂️  {key_str}")
                    print(f"   Type: HASH | Fields: {count}")
                    
                elif key_type == "string":
                    value = await client.get(key)
                    print(f"📄 {key_str}")
                    print(f"   Type: STRING | Value: {safe_decode(value)[:100]}...")
                    
                elif key_type == "set":
                    count = await client.scard(key)
                    print(f"🎯 {key_str}")
                    print(f"   Type: SET | Members: {count}")
                
                print()
                
            except Exception as e:
                print(f"⚠️  {key_str}")
                print(f"   Error: {e}")
                print()
        
        print("="*60)
        
    finally:
        await client.aclose()


if __name__ == "__main__":
    asyncio.run(inspect_redis())
