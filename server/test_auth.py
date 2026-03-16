"""Quick script to debug auth issue"""
import jwt
import json
import urllib.request
import os

username = os.environ.get("TEST_AUTH_USERNAME")
password = os.environ.get("TEST_AUTH_PASSWORD")
if not username or not password:
    raise RuntimeError(
        "Please set TEST_AUTH_USERNAME and TEST_AUTH_PASSWORD environment variables "
        "before running server/test_auth.py"
    )

# Get fresh token
req = urllib.request.Request(
    "http://localhost:8000/auth/create_token",
    data=json.dumps({"username": username, "password": password}).encode(),
    headers={"Content-Type": "application/json"},
    method="POST",
)
resp = urllib.request.urlopen(req)
token = json.loads(resp.read())["access_token"]
print(f"Token: {token[:50]}...")

# Decode exactly like the middleware does
secret = "local-dev-secret-key-change-in-production"
try:
    payload = jwt.decode(token, secret, algorithms=["HS256"])
    print("PyJWT SUCCESS:", list(payload.keys()))
except Exception as e:
    print(f"PyJWT FAIL: {type(e).__name__}: {e}")

# Test the /vibe/generate call
req2 = urllib.request.Request(
    "http://localhost:8000/vibe/generate",
    data=json.dumps({"prompt": "Build a landing page", "model": "claude"}).encode(),
    headers={
        "Content-Type": "application/json",
        "Authorization": f"Bearer {token}",
    },
    method="POST",
)
try:
    resp2 = urllib.request.urlopen(req2)
    print("Generate SUCCESS:", resp2.read()[:200])
except urllib.error.HTTPError as e:
    print(f"Generate FAIL: {e.code} {e.reason}")
    print(f"Body: {e.read().decode()[:200]}")
