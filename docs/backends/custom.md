**[Home](../README.md)** › **[Backends](README.md)** › **Custom Backends**

# Custom Backends

Implement any key-value store as a cachekit backend by satisfying the `BaseBackend` protocol. Five methods. No inheritance required.

## Implementation Guide

### Step 1: Implement Protocol

Create a class that implements all 5 required methods:

```python notest
from typing import Optional
import your_storage_library

class CustomBackend:
    """Backend for your custom storage."""

    def __init__(self, config: dict):
        self.client = your_storage_library.Client(config)

    def get(self, key: str) -> Optional[bytes]:
        value = self.client.retrieve(key)
        return value if value else None

    def set(self, key: str, value: bytes, ttl: Optional[int] = None) -> None:
        if ttl:
            self.client.store_with_ttl(key, value, ttl)
        else:
            self.client.store(key, value)

    def delete(self, key: str) -> bool:
        return self.client.remove(key)

    def exists(self, key: str) -> bool:
        return self.client.contains(key)

    def health_check(self) -> tuple[bool, dict]:
        try:
            self.client.ping()
            return True, {"backend_type": "custom", "latency_ms": 0}
        except Exception as e:
            return False, {"backend_type": "custom", "error": str(e)}
```

### Step 2: Error Handling

All methods should raise `BackendError` for storage failures:

```python notest
from cachekit.backends import BackendError

class CustomBackend:
    def get(self, key: str) -> Optional[bytes]:
        try:
            return self.client.retrieve(key)
        except ConnectionError as e:
            raise BackendError(f"Connection failed: {e}") from e
        except Exception as e:
            raise BackendError(f"Retrieval failed: {e}") from e
```

### Step 3: Use with Decorator

Pass your backend to the `@cache` decorator:

```python notest
from cachekit import cache

backend = CustomBackend({"host": "storage.example.com"})

@cache(backend=backend)
def cached_function(x):
    return expensive_computation(x)
```

### Key prefixes: expose them as `key_prefix`

If your backend adds a prefix to every key before it reaches the store, expose that prefix as a
`key_prefix` property (a `str`, `""` for none). cachekit reads it on every operation. Interop mode
refuses a backend with a non-empty `key_prefix`, because other SDKs would not find its keys. An
encrypted cache binds it into each entry's AAD ahead of the cache key, so an entry moved under
another prefix fails authentication ([Cache Key Binding](../features/zero-knowledge-encryption.md#cache-key-binding)).
A prefix the backend adds without exposing it as `key_prefix` is not bound into the AAD, and
interop mode may not refuse it. Encodings of the whole key (hashing it into a file name, percent-encoding it into
a URL) are not prefixes and stay out of `key_prefix`.

---

## HTTPBackend Example

A generic HTTP API backend — useful as a starting point for integrating cloud-based cache services (Cloudflare KV, Vercel KV, etc.). For managed CacheKit Cloud storage, use [`CachekitIOBackend`](cachekitio.md) instead.

```python notest
from typing import Optional

from cachekit import cache
from cachekit.backends.errors import BackendError, BackendErrorType
import httpx

class HTTPBackend:
    """Custom backend storing cache in HTTP API."""

    def __init__(self, api_url: str):
        self.api_url = api_url
        self.client = httpx.Client()

    def _request(self, method: str, key: str, **kwargs) -> httpx.Response:
        """Send a request. Raise BackendError: @cache counts nothing else toward its circuit breaker."""
        try:
            response = self.client.request(method, f"{self.api_url}/cache/{key}", **kwargs)
        except httpx.TimeoutException as e:
            raise BackendError("HTTP timeout", error_type=BackendErrorType.TIMEOUT) from e
        except httpx.HTTPError as e:
            raise BackendError("HTTP request failed", error_type=BackendErrorType.TRANSIENT) from e
        if response.status_code in (401, 403):
            raise BackendError("HTTP credentials refused", error_type=BackendErrorType.AUTHENTICATION)
        if response.status_code == 429 or response.status_code >= 500:
            raise BackendError("HTTP server error", error_type=BackendErrorType.TRANSIENT)
        if response.status_code >= 400 and response.status_code != 404:
            raise BackendError("HTTP request refused", error_type=BackendErrorType.PERMANENT)
        return response

    def get(self, key: str) -> Optional[bytes]:
        """Retrieve from HTTP API."""
        response = self._request("GET", key)
        return None if response.status_code == 404 else response.content

    def set(self, key: str, value: bytes, ttl: Optional[int] = None) -> None:
        """Store to HTTP API."""
        response = self._request("PUT", key, content=value, params={"ttl": ttl} if ttl else {})
        if response.status_code == 404:
            raise BackendError("HTTP endpoint not found", error_type=BackendErrorType.PERMANENT)

    def delete(self, key: str) -> bool:
        """Delete from HTTP API."""
        return self._request("DELETE", key).status_code == 200

    def exists(self, key: str) -> bool:
        """Check existence via HTTP HEAD."""
        return self._request("HEAD", key).status_code == 200

# Use custom backend
http_backend = HTTPBackend("https://cache-api.company.com")

@cache(backend=http_backend)
def api_cached_function():
    return fetch_data()
```

**When to use**:
- Integrating a custom internal cache service with a non-standard API
- Cloud-based cache services (Cloudflare KV, Vercel KV)
- Microservices with dedicated cache service

**Characteristics**:
- Network latency: one HTTP request per operation, which depends on your network, region and service ([not measured here](../performance.md#not-measured-here))
- Works across process/machine boundaries
- Requires HTTP endpoint availability
- Good for distributed systems

---

## DynamoDBBackend Example

Store cache in AWS DynamoDB:

```python notest
import boto3
from typing import Optional
from decimal import Decimal

class DynamoDBBackend:
    """Backend storing cache in AWS DynamoDB."""

    def __init__(self, table_name: str, region: str = "us-east-1"):
        self.dynamodb = boto3.resource("dynamodb", region_name=region)
        self.table = self.dynamodb.Table(table_name)

    def get(self, key: str) -> Optional[bytes]:
        """Retrieve from DynamoDB."""
        response = self.table.get_item(Key={"key": key})
        if "Item" not in response:
            return None
        # DynamoDB returns binary data as bytes
        return response["Item"]["value"]

    def set(self, key: str, value: bytes, ttl: Optional[int] = None) -> None:
        """Store to DynamoDB with optional TTL."""
        item = {
            "key": key,
            "value": value,
        }
        if ttl:
            import time
            # DynamoDB TTL is Unix timestamp
            item["ttl"] = int(time.time()) + ttl

        self.table.put_item(Item=item)

    def delete(self, key: str) -> bool:
        """Delete from DynamoDB."""
        response = self.table.delete_item(Key={"key": key})
        # DynamoDB always succeeds, check if item existed
        return response.get("Attributes") is not None

    def exists(self, key: str) -> bool:
        """Check existence in DynamoDB."""
        response = self.table.get_item(Key={"key": key}, ProjectionExpression="key")
        return "Item" in response
```

**When to use**:
- AWS-native applications
- Need for automatic TTL (DynamoDB streams)
- Scale without managing infrastructure

**Characteristics**:
- Serverless (pay per request)
- Automatic TTL support via DynamoDB TTL attribute
- One DynamoDB API request per operation, which depends on your region ([not measured here](../performance.md#not-measured-here))
- Good for low-traffic applications

---

## Testing Your Backend

The `test_custom_backend` function below is a reusable test harness. Substitute `CustomBackend()` with your own implementation:

```python
def test_custom_backend():
    backend = CustomBackend()

    # Test set/get
    backend.set("key", b"value")
    assert backend.get("key") == b"value"

    # Test delete
    assert backend.delete("key")
    assert backend.get("key") is None

    # Test exists
    backend.set("key2", b"value2")
    assert backend.exists("key2")

    # Test TTL (if applicable)
    backend.set("ttl_key", b"value", ttl=1)
    import time
    time.sleep(1.5)
    assert backend.get("ttl_key") is None  # Expired
```

## See Also

- [Backend Guide](README.md) — Backend comparison and resolution priority
- [CacheKit Cloud Backend](cachekitio.md) — Managed backend (no custom implementation needed)
- [Redis Backend](redis.md) — Recommended production backend
- [API Reference](../api-reference.md) — Decorator parameters

---

<div align="center">

**[GitHub Issues](https://github.com/cachekit-io/cachekit-py/issues)** · **[Documentation](../README.md)**

</div>
