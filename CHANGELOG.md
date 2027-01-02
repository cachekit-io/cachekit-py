# Changelog

## [0.27.1](https://github.com/cachekit-io/cachekit-py/compare/v0.27.0...v0.27.1) (2027-01-02)


### Bug Fixes

* **cachekitio:** bound the writer's L1 copy by the PUT Fresh-For; 90-day TTL range (LAB-12090) ([#695](https://github.com/cachekit-io/cachekit-py/issues/695)) ([06379ca](https://github.com/cachekit-io/cachekit-py/commit/06379ca941f309a1b65369289edeb45d525a5d62))

## [0.27.0](https://github.com/cachekit-io/cachekit-py/compare/v0.26.0...v0.27.0) (2026-12-06)


### Features

* **backends:** native Google Cloud Storage backend (LAB-13743) ([#730](https://github.com/cachekit-io/cachekit-py/issues/730)) ([caae061](https://github.com/cachekit-io/cachekit-py/commit/caae0614a997051bf034fac1a4084522dbc8b4e4))
* **backends:** native S3 backend (LAB-14013) ([#731](https://github.com/cachekit-io/cachekit-py/issues/731)) ([65a390c](https://github.com/cachekit-io/cachekit-py/commit/65a390c73d40469c357ab2e4653c0bb00888cc68))


### Bug Fixes

* **deps:** raise the filelock floor to 4.3.0 (LAB-14189) ([#734](https://github.com/cachekit-io/cachekit-py/issues/734)) ([49bd0f9](https://github.com/cachekit-io/cachekit-py/commit/49bd0f95180344c62c533197214acc586628fc5c))
* **perf:** keep the instruction gate's workload directory off sys.path (LAB-12430) ([#727](https://github.com/cachekit-io/cachekit-py/issues/727)) ([af03ace](https://github.com/cachekit-io/cachekit-py/commit/af03ace489d03f0a76392776b7a58bd894b1625b))


### Performance Improvements

* **ir:** budget a 1 KiB ByteStorage store, and name estimate_compression's thread table (LAB-12169) ([#724](https://github.com/cachekit-io/cachekit-py/issues/724)) ([4e223d1](https://github.com/cachekit-io/cachekit-py/commit/4e223d1e2d3aa705e2da957da27c5b935b59ffbb))
* **serializers:** read StandardSerializer envelopes through ByteStorage.retrieve_data (LAB-12131) ([#725](https://github.com/cachekit-io/cachekit-py/issues/725)) ([2647733](https://github.com/cachekit-io/cachekit-py/commit/2647733a307d2f8f7f63dfa093b17710c3996e6f))

## [0.26.0](https://github.com/cachekit-io/cachekit-py/compare/v0.25.1...v0.26.0) (2026-11-08)


### ⚠ BREAKING CHANGES

* **decorators:** an L1-only cache (`@cache(backend=None)`, `@cache.local()`, or any plaintext, non-interop decorator that finds no backend configured) times its TTLs and its stale-while-revalidate refresh on the OS monotonic clock that the Rust extension reads, not on `time.monotonic()`. Patching `time.monotonic` (pytest's `monkeypatch`, freezegun's `freeze_time` or `tick`) no longer expires its entries or brings a refresh due: a test that needs an entry gone calls `fn.invalidate_cache(...)` or `fn.cache_clear()`. Caches with a backend are unchanged.

### Features

* **cachekitio:** report L1 hit latency and add a telemetry off switch (LAB-12079) ([#691](https://github.com/cachekit-io/cachekit-py/issues/691)) ([0cc1a9c](https://github.com/cachekit-io/cachekit-py/commit/0cc1a9ca0a5ddd81e3eabf3878d64adf81d89d5d))
* **decorators:** let async [@cache](https://github.com/cache) opt out of the miss-path distributed lock (LAB-7166) ([#667](https://github.com/cachekit-io/cachekit-py/issues/667)) ([1e2295d](https://github.com/cachekit-io/cachekit-py/commit/1e2295d5f0a6ed894805685caa30cdcae5b3efc0))


### Bug Fixes

* **decorators:** build an L1-only memoised key from one read of the names (LAB-12946) ([#720](https://github.com/cachekit-io/cachekit-py/issues/720)) ([7b06953](https://github.com/cachekit-io/cachekit-py/commit/7b06953fce4ba61f6508149b044cfebc549fd61d))
* **decorators:** clear an L1-only cache whole on invalidate-all and let the memo own the kill (LAB-12024) ([#677](https://github.com/cachekit-io/cachekit-py/issues/677)) ([5aeaa63](https://github.com/cachekit-io/cachekit-py/commit/5aeaa63249d869b114963ea952677eea2bdda41c))
* **decorators:** clear every [@cache](https://github.com/cache).local() entry on a no-args invalidate_cache() (LAB-12618) ([#714](https://github.com/cachekit-io/cachekit-py/issues/714)) ([720a5d1](https://github.com/cachekit-io/cachekit-py/commit/720a5d1fe28dba26fab892b3902fb3732be925d8))
* **decorators:** drop a fill's store when an invalidation in this process overlaps it (LAB-12149) ([#713](https://github.com/cachekit-io/cachekit-py/issues/713)) ([d99bf24](https://github.com/cachekit-io/cachekit-py/commit/d99bf249fb77b9a23ad456fa243dbf74cdf3ea1e))
* **decorators:** scope the L2 invalidation gate by tenant (LAB-12617) ([#715](https://github.com/cachekit-io/cachekit-py/issues/715)) ([a6f8f76](https://github.com/cachekit-io/cachekit-py/commit/a6f8f7636555bf6fcf277332765a980c9429c6d5))
* **metrics:** skip thread-state retirement once the interpreter is exiting (LAB-12087) ([#679](https://github.com/cachekit-io/cachekit-py/issues/679)) ([42d7aea](https://github.com/cachekit-io/cachekit-py/commit/42d7aea89d21f9c3a887cee57dd391a5ef35f9c4))
* **monitoring:** make enable_prometheus_metrics=False stop recording (LAB-12038) ([#681](https://github.com/cachekit-io/cachekit-py/issues/681)) ([3d81a93](https://github.com/cachekit-io/cachekit-py/commit/3d81a9369bc0e25690f5a69270521eacfb0a25ef))
* **perf:** name the cachekit, Python and CPU a terrain recording ran (LAB-11993) ([#687](https://github.com/cachekit-io/cachekit-py/issues/687)) ([251a2fa](https://github.com/cachekit-io/cachekit-py/commit/251a2fad4fe50aef1e5275f956d8a4b11cf33e7c))
* **perf:** terrain canary records the L2 label without its padding (LAB-11993) ([#676](https://github.com/cachekit-io/cachekit-py/issues/676)) ([4b2c65c](https://github.com/cachekit-io/cachekit-py/commit/4b2c65cca5b2e832dcf9cce840669be16bb613f7))
* **rust:** decode StandardSerializer MessagePack in safe Rust (LAB-12250) ([#694](https://github.com/cachekit-io/cachekit-py/issues/694)) ([53bd1f3](https://github.com/cachekit-io/cachekit-py/commit/53bd1f3df867849309e038933054fd47666ee897))
* **serializers:** bound AutoSerializer set revival against hash floods (LAB-12954) ([9e3a3e7](https://github.com/cachekit-io/cachekit-py/commit/9e3a3e783b6953d18dee822270074470173cc731))
* **serializers:** refuse AutoSerializer datetimes that read back as another value (LAB-12972) ([#723](https://github.com/cachekit-io/cachekit-py/issues/723)) ([53591b6](https://github.com/cachekit-io/cachekit-py/commit/53591b6f12293ca9b01ab96add607f0a7ca06dae))


### Performance Improvements

* **decorators:** a backed L1 hit skips the stats context and log kwargs (LAB-12115) ([#686](https://github.com/cachekit-io/cachekit-py/issues/686)) ([9c1bd7f](https://github.com/cachekit-io/cachekit-py/commit/9c1bd7f6fc2798683e69c4fdb88bf2a8b784acdb))
* **decorators:** answer a [@cache](https://github.com/cache).local() hit in one lock-free HitMemo call (LAB-12916) ([#718](https://github.com/cachekit-io/cachekit-py/issues/718)) ([487d042](https://github.com/cachekit-io/cachekit-py/commit/487d042bfb89991d6b55e98a427d57c479152c7b))
* **decorators:** answer the L1-only hit in one lock-free call into the extension (LAB-12024) ([#673](https://github.com/cachekit-io/cachekit-py/issues/673)) ([8b17e51](https://github.com/cachekit-io/cachekit-py/commit/8b17e5109a00b3332252af40930c9cd966eb51e8))
* **deps:** bump cachekit-core to 0.7.4 (LAB-12129) ([#684](https://github.com/cachekit-io/cachekit-py/issues/684)) ([9485ca8](https://github.com/cachekit-io/cachekit-py/commit/9485ca862dc23acafc9ae1a74d62cf9787c14671))
* **ir:** make measured startup the same in every run and re-record every budget (LAB-12297) ([#699](https://github.com/cachekit-io/cachekit-py/issues/699)) ([7146959](https://github.com/cachekit-io/cachekit-py/commit/71469596593cbd5adbd54423fee0d1463d0f4525))
* **ir:** run the 2,600 Ir/op paths over 300,000 calls (LAB-12245) ([#697](https://github.com/cachekit-io/cachekit-py/issues/697)) ([0e15cb6](https://github.com/cachekit-io/cachekit-py/commit/0e15cb6495a491edfbafe14915da8280974d6367))
* **l1:** auto and orjson L1 hits skip re-verification and the per-read copy (LAB-12119) ([#696](https://github.com/cachekit-io/cachekit-py/issues/696)) ([9ce58b6](https://github.com/cachekit-io/cachekit-py/commit/9ce58b6f6c5455640473c8eeccd3109181578070))
* **l1:** skip the structure walk and object hook on a kept L1 entry (LAB-12023) ([#671](https://github.com/cachekit-io/cachekit-py/issues/671)) ([7fbdfbe](https://github.com/cachekit-io/cachekit-py/commit/7fbdfbee51268198fae736245653a44f8fd7b2c8))
* **l1:** sweep expired entries from a deadline heap in short lock holds (LAB-12117) ([#683](https://github.com/cachekit-io/cachekit-py/issues/683)) ([63cf745](https://github.com/cachekit-io/cachekit-py/commit/63cf7452ec3c853a883826b0a25c71b2cc2a31b6))
* **memcached:** pick the server natively, as pymemcache's rendezvous hash does (LAB-12116) ([#680](https://github.com/cachekit-io/cachekit-py/issues/680)) ([a79cc90](https://github.com/cachekit-io/cachekit-py/commit/a79cc90323f3a0685492efeba29e7fb0feaf778b))
* **object-cache:** compact dead records a batch per store, not in one lock hold (LAB-12920) ([#717](https://github.com/cachekit-io/cachekit-py/issues/717)) ([140a078](https://github.com/cachekit-io/cachekit-py/commit/140a0783e1b45ec98a731589ac3439c9821d1d56))
* **redis:** an uncontended async miss waits on 3 round trips, not 5 (LAB-12118) ([#682](https://github.com/cachekit-io/cachekit-py/issues/682)) ([1ef1d05](https://github.com/cachekit-io/cachekit-py/commit/1ef1d05eafa112d6cf5f73cce86fb7d2804ff119))
* **serializers:** decode AutoSerializer and interop reads in Rust, bounds and decode in one pass (LAB-12917) ([#719](https://github.com/cachekit-io/cachekit-py/issues/719)) ([27dfe18](https://github.com/cachekit-io/cachekit-py/commit/27dfe183e05af617027d7c9b55e046ef4ac46b6e))
* **serializers:** decode StandardSerializer reads in Rust, bounds and decode in one pass (LAB-12030) ([#674](https://github.com/cachekit-io/cachekit-py/issues/674)) ([39b1bdf](https://github.com/cachekit-io/cachekit-py/commit/39b1bdf6d1ca59256e1d36f98a4ff4b7dbc4f9fc))
* **write-behind:** park an idle writer thread instead of starting one per miss (LAB-12005) ([#692](https://github.com/cachekit-io/cachekit-py/issues/692)) ([96141b7](https://github.com/cachekit-io/cachekit-py/commit/96141b7c6c5ccd15211815767f4e12e7ff44a3dc))

## [0.25.1](https://github.com/cachekit-io/cachekit-py/compare/v0.25.0...v0.25.1) (2026-10-30)


### Bug Fixes

* **tests:** compare Redis connection ids, not totals, in the flag-unset listener test (LAB-11835) ([#664](https://github.com/cachekit-io/cachekit-py/issues/664)) ([4db94e8](https://github.com/cachekit-io/cachekit-py/commit/4db94e89a1edb1794fe457210d0e07a073091502))


### Performance Improvements

* **l1:** keep verified MessagePack in L1 after an entry's first hit (LAB-7116) ([#662](https://github.com/cachekit-io/cachekit-py/issues/662)) ([844070d](https://github.com/cachekit-io/cachekit-py/commit/844070d302a66b2bbdd3326dede02765fb0d7e04))
* **metrics:** record cache operations into per-thread cells (LAB-7117) ([#661](https://github.com/cachekit-io/cachekit-py/issues/661)) ([d0febb6](https://github.com/cachekit-io/cachekit-py/commit/d0febb68b3e2bd57aab91e213f90f586920a54ad))
* **object-cache:** find expired entries with a deadline heap, not a scan (LAB-7106) ([#658](https://github.com/cachekit-io/cachekit-py/issues/658)) ([99047e1](https://github.com/cachekit-io/cachekit-py/commit/99047e11c6ee4d706003bf5fc09e3ca192ce62c3))
* **redis:** send the key-registry SADD+EXPIRE in the same pipeline as the SET (LAB-7115) ([#660](https://github.com/cachekit-io/cachekit-py/issues/660)) ([73e99e0](https://github.com/cachekit-io/cachekit-py/commit/73e99e0621371f7522dc9f0d772a33195c0576d4))

## [0.25.0](https://github.com/cachekit-io/cachekit-py/compare/v0.24.1...v0.25.0) (2026-10-28)


### ⚠ BREAKING CHANGES

* **config:** `cachekit.config.nested.CircuitBreakerConfig.validate()`, which `DecoratorConfig` runs, now raises `ConfigurationError`, and `cachekit.reliability.CircuitBreakerConfig` (exported as the top-level `cachekit.CircuitBreakerConfig`) now raises `ValueError`, unless each of `failure_threshold`, `success_threshold` and `half_open_requests` is an int or a NumPy integer scalar, not a bool, and >= 1. Before, the decorator config refused a count only when `value < 1` and the top-level class only when `value <= 0`, so these used to pass and are now refused: a float such as `5.0` (in the top-level class also `0.5`), a `Decimal` such as `Decimal(5)`, a `Fraction` such as `Fraction(5)` (in the top-level class also `Fraction(1, 2)`), a bool, a NumPy bool scalar, NaN, inf, a `np.timedelta64`, and a 0-d or one-element NumPy array; pass an int. `recovery_timeout` / `timeout_seconds` must now be an int, a float, a `Fraction` or a NumPy integer or float scalar, not a bool, finite and > 0; a bool, a NumPy bool scalar, a `Decimal`, a 0-d or one-element NumPy array, and a `np.timedelta64` that is unitless or in `ns`, `M` or `Y` units, which passed before when positive and finite, are now refused (a timedelta in other units, or `NaT`, used to raise `TypeError` and now raises the class's error). `BackpressureConfig.validate()` now refuses a 0-d integer NumPy array, which passed before, for `max_concurrent_requests`, `queue_size` and `timeout`, and an object with `__index__` that is not a `numbers.Integral` for all three.
* `cachekit.monitoring.CircuitBreakerProtocol` now requires a `get_stats() -> dict` method instead of the `state`, `failure_count`, `success_count` and `last_failure_time` properties. The dict holds `state` (the upper-case state name: `"CLOSED"`, `"OPEN"` or `"HALF_OPEN"`), `failure_count`, `success_count` and `last_failure_time` (epoch seconds of the last counted failure, `0.0` before the first). `HealthChecker` reads a circuit breaker only through `get_stats()`, and a state it does not recognise now reports UNHEALTHY instead of falling through to HEALTHY. `cachekit.reliability.CircuitBreaker` already implements the method. `BackpressureConfig.queue_size` and `timeout` now take effect. `BackpressureConfig.validate()`, which `DecoratorConfig` runs, raises `ConfigurationError` when `max_concurrent_requests` or `queue_size` is not a whole number >= 1 (a bool, a float or NaN included), or when `timeout` is not an int or float from 0 to `threading.TIMEOUT_MAX` (None, a str, a bool, a `Decimal`, a `Fraction` or NaN included). Those `queue_size` and `timeout` values were previously accepted and ignored, and such a `max_concurrent_requests` was accepted and disabled the limit.

### Features

* **build:** publish a free-threaded CPython 3.15 wheel (LAB-10969) ([#638](https://github.com/cachekit-io/cachekit-py/issues/638)) ([c9794b4](https://github.com/cachekit-io/cachekit-py/commit/c9794b4fe03e5a5d9a7f6e612c58656db46bcac1))
* **build:** publish CPython 3.15 wheels (LAB-10967) ([#633](https://github.com/cachekit-io/cachekit-py/issues/633)) ([2f9a661](https://github.com/cachekit-io/cachekit-py/commit/2f9a6612fc1a732279dc36177d7e8bae98288824))
* **decorators:** opt-in write_behind returns a miss before its L2 write lands (LAB-7161) ([#623](https://github.com/cachekit-io/cachekit-py/issues/623)) ([cbf4e85](https://github.com/cachekit-io/cachekit-py/commit/cbf4e85e0bbaadd026a5e22491c2773ca26ef7f9))
* **decorators:** share one trip for concurrent sync backed misses (LAB-8457) ([#655](https://github.com/cachekit-io/cachekit-py/issues/655)) ([258bd77](https://github.com/cachekit-io/cachekit-py/commit/258bd7785c6933af4d0af46189bde89d50759ae5))
* drop Python 3.10 support, require &gt;=3.11 (LAB-10968) ([#637](https://github.com/cachekit-io/cachekit-py/issues/637)) ([2911337](https://github.com/cachekit-io/cachekit-py/commit/2911337c0cd662616cb4a62eea1696f0ba1b1b64))


### Bug Fixes

* **config:** name the accepted types in the timeout messages (LAB-10984) ([#634](https://github.com/cachekit-io/cachekit-py/issues/634)) ([4188c1c](https://github.com/cachekit-io/cachekit-py/commit/4188c1ce427833657ea2c7145aab4acee774a34e))
* **config:** refuse non-whole circuit-breaker thresholds and non-numeric timeouts (LAB-10531) ([#631](https://github.com/cachekit-io/cachekit-py/issues/631)) ([c87f83b](https://github.com/cachekit-io/cachekit-py/commit/c87f83b22930db9391243ab0110c76e4ea5e1ff8))
* **deps:** floor filelock at 4.2.1 on Python 3.11+ for pip-audit (LAB-10807) ([#629](https://github.com/cachekit-io/cachekit-py/issues/629)) ([234e3e2](https://github.com/cachekit-io/cachekit-py/commit/234e3e2a822186de5dbb6c7cecc1ed27b91e855c))
* **make:** remove the pytest base temp after a passing test run (LAB-11059) ([#642](https://github.com/cachekit-io/cachekit-py/issues/642)) ([2e7443e](https://github.com/cachekit-io/cachekit-py/commit/2e7443e1c82ce1639d75f299ca02a79c580011b4))
* **perf:** wake the instruction-budget gate's wait so a signal is never slept through (LAB-10970) ([#641](https://github.com/cachekit-io/cachekit-py/issues/641)) ([f930482](https://github.com/cachekit-io/cachekit-py/commit/f930482512bc43a1133376ed57cc305ecf27afda))
* **readme:** replace the unmeasured performance figures with measured ones (LAB-10638) ([#622](https://github.com/cachekit-io/cachekit-py/issues/622)) ([9d00c5e](https://github.com/cachekit-io/cachekit-py/commit/9d00c5ece33af57b98111629373b0f7d63831fdd))
* **redis:** replace deprecated setex with set(ex=) (LAB-11029) ([#651](https://github.com/cachekit-io/cachekit-py/issues/651)) ([6b18341](https://github.com/cachekit-io/cachekit-py/commit/6b18341490079b0a6ea770589d2f7bc76e5ac067))
* **redis:** run on redis-py 8: invalidation listener and RESP3 error-frame tests (LAB-10979) ([fcd7f27](https://github.com/cachekit-io/cachekit-py/commit/fcd7f2724484ce05cc52fb6440bb60bd0afa3225))
* **security:** make security-medium mirror the Security Medium workflow (LAB-10606) ([#621](https://github.com/cachekit-io/cachekit-py/issues/621)) ([60c5182](https://github.com/cachekit-io/cachekit-py/commit/60c5182a92c161a8c311027ce845e3b1c767de89))
* **serializers:** count empty collections toward the nesting bound; the guard's ValueError replaces msgpack's StackError (LAB-6485) ([#618](https://github.com/cachekit-io/cachekit-py/issues/618)) ([39320e5](https://github.com/cachekit-io/cachekit-py/commit/39320e5218aaac21a25ec56c2c01c1bf779d3f59))
* six defects in health checks, backpressure wiring and serializer and breaker docs (LAB-10106) ([#615](https://github.com/cachekit-io/cachekit-py/issues/615)) ([a46c9c1](https://github.com/cachekit-io/cachekit-py/commit/a46c9c168bea6cb133c380191ec03588d38ba83b))


### Performance Improvements

* **decorators:** memoise generated keys and serve L1-only hits on a fast path (LAB-10663) ([#625](https://github.com/cachekit-io/cachekit-py/issues/625)) ([75440ff](https://github.com/cachekit-io/cachekit-py/commit/75440ffec434bc5b21ceb31b1243eb800dc9c54a))
* **deps:** bump cachekit-core to 0.7.2 (LAB-11012) ([#654](https://github.com/cachekit-io/cachekit-py/issues/654)) ([0b8aa83](https://github.com/cachekit-io/cachekit-py/commit/0b8aa83d51a15049aff38180b52cf29d49bb8e55))
* **deps:** update cachekit-core to 0.7.1 (LAB-10985) ([#636](https://github.com/cachekit-io/cachekit-py/issues/636)) ([c8ddc7d](https://github.com/cachekit-io/cachekit-py/commit/c8ddc7d92267721dbccb76ba833452854cd8e1c9))
* **encryption:** precompute the AAD prefix and bind the keyring to the tenant (LAB-7126) ([#644](https://github.com/cachekit-io/cachekit-py/issues/644)) ([986ed04](https://github.com/cachekit-io/cachekit-py/commit/986ed047233b142db17eb534db83e42c58de1636))
* **encryption:** read decrypt ciphertext from any buffer without a bytes() copy (LAB-7127) ([#647](https://github.com/cachekit-io/cachekit-py/issues/647)) ([ffa8cc0](https://github.com/cachekit-io/cachekit-py/commit/ffa8cc079e6fb566f2fd3e5d07f9b50761c024a8))

## [0.24.1](https://github.com/cachekit-io/cachekit-py/compare/v0.24.0...v0.24.1) (2026-10-21)


### Bug Fixes

* **deps:** floor certifi at 2026.10.19 for PYSEC-2026-4320 (LAB-10251) ([#598](https://github.com/cachekit-io/cachekit-py/issues/598)) ([00d8af5](https://github.com/cachekit-io/cachekit-py/commit/00d8af540b102c6011fa101a225c17bc43bbdf65))

## [0.24.0](https://github.com/cachekit-io/cachekit-py/compare/v0.23.0...v0.24.0) (2026-10-18)


### ⚠ BREAKING CHANGES

* **decorators:** a custom key= key carries the decorated function's identity (LAB-10003) ([#583](https://github.com/cachekit-io/cachekit-py/issues/583))

### Bug Fixes

* **arrow:** return writable pandas frames from single-batch Arrow reads (LAB-10013) ([#582](https://github.com/cachekit-io/cachekit-py/issues/582)) ([73e57c2](https://github.com/cachekit-io/cachekit-py/commit/73e57c23e1a640548e9430daee7f3b2c0bf0ac1d))
* **decorators:** a custom key= key carries the decorated function's identity (LAB-10003) ([#583](https://github.com/cachekit-io/cachekit-py/issues/583)) ([087d4af](https://github.com/cachekit-io/cachekit-py/commit/087d4af780327e051a5bb91545fa6f8eea30dada))


### Performance Improvements

* **arrow:** zero-copy File-backend reads for ArrowSerializer instances and Arrow/polars results (LAB-9999) ([#581](https://github.com/cachekit-io/cachekit-py/issues/581)) ([5d4e106](https://github.com/cachekit-io/cachekit-py/commit/5d4e10676b5707c6ff7a85f9ca5f1ca75752edea))

## [0.23.0](https://github.com/cachekit-io/cachekit-py/compare/v0.22.0...v0.23.0) (2026-10-18)


### ⚠ BREAKING CHANGES

* **decorators:** with nothing configured, @cache caches in L1 instead of dialling localhost Redis (LAB-10002) ([#580](https://github.com/cachekit-io/cachekit-py/issues/580))
* **monitoring:** removes `cachekit.monitoring.pool_monitor` (`PoolMonitor`, `PoolStats`, `CachedPoolMetrics`), `FeatureOrchestrator.set_pool_manager()` and its `pool_monitor` property, and `StructuredLogger.connection_pool_utilization()` with `HIGH_UTILIZATION_THRESHOLD`. No deprecation aliases are provided. Nothing in the package ever called `set_pool_manager()` or the acquire/release hooks; pool statistics remain available through `cachekit.health`, which is unchanged.
* **logging:** CachekitConfig.log_buffer_size, CachekitConfig.log_batch_size and CachekitConfig.log_flush_interval are removed, along with their env vars CACHEKIT_LOG_BUFFER_SIZE, CACHEKIT_LOG_BATCH_SIZE and CACHEKIT_LOG_FLUSH_INTERVAL. They configured the background log writer thread, which is deleted: structured log entries are now written synchronously. Passing one of these fields to the constructor now raises ValidationError. A still-exported env var is ignored, so startup is unaffected.
* **config:** refuse a malformed deployment UUID at load without quoting it (LAB-8772) ([#570](https://github.com/cachekit-io/cachekit-py/issues/570))
* **config:** refuse an invalid assignment to the loaded settings and write nothing (LAB-8739) ([#567](https://github.com/cachekit-io/cachekit-py/issues/567))
* **decorators:** share one call between concurrent misses on a key, run in its own task (LAB-7441) ([#547](https://github.com/cachekit-io/cachekit-py/issues/547))
* **redis:** code that reads redis-py's exception off the error stops seeing it. `BackendError.original_exception` and `__cause__` for a redis-py failure are now a `RedisClientError`, not redis-py's exception. Code that checked `isinstance(err.original_exception, redis.exceptions.AuthenticationError)` should check `issubclass(err.original_exception.exc_type, ...)`. A `RedisBackend` error carried no `original_exception` before; it now carries the same `RedisClientError`. `repr(RedisBackendConfig(...))` and `str(...)` no longer show `redis_url`; the attribute is unchanged.
* **observability:** the tracing surface, which never traced, is removed: `MonitoringConfig.enable_tracing` (passing it raises `TypeError`), the `enable_tracing` key of `DecoratorConfig.to_dict()`, `create_cache_wrapper(enable_tracing=)`, `FeatureOrchestrator.create_span`, `FeatureOrchestrator.set_span_attributes`, `FeatureOrchestrator.record_exception`, `handle_cache_error(span=)`, and `StructuredLogger.set_trace_id` / `clear_trace_id`. A failed sync client creation or L2 GET no longer records a second `cache_operations_total` sample with `operation="exception"`; it records one failure sample, as the async paths do.
* **config:** `master_key=` on `@cache`, `@cache.secure`, `DecoratorConfig.secure()`, `EncryptionConfig`, `CacheSerializationHandler` and `validate_encryption_config` raises `TypeError` for a `bytes`, `bytearray` or `memoryview` key: pass `key.hex()`. Only `EncryptionWrapper` takes raw key bytes. With encryption on, such a key already failed, with `AttributeError`. With encryption unset, the decorator raised `ConfigurationError` for it, and now raises `TypeError`. With encryption off (`encryption=False`, `EncryptionConfig(enabled=False)`) it was accepted, and failed only when an encrypted entry was read; it now raises where it is passed. On Python 3.14, `CacheSerializationHandler` read a bytes key holding ASCII hex digits as that hex; it now raises too.
* **decorators:** `@cache(config=..., encryption=...)` raises `ConfigurationError` when the config is encrypted (`DecoratorConfig.secure(...)`, or a config built with `encryption=EncryptionConfig(enabled=True, ...)`), and `@cache(config=DecoratorConfig.io(...), backend=...)` raises `ConfigurationError`. A keyword that names no `DecoratorConfig` field raises `ConfigurationError`, not `TypeError`, from `@cache`, from every preset but `@cache.local`, from the `DecoratorConfig` preset classmethods and beside `config=`; so does `encryption=` on `@cache.secure` and `DecoratorConfig.secure()`. `EncryptionWrapper(master_key=...)` raises `EncryptionError`, and `previous_master_keys=` raises `KeyringConfigurationError`, for a raw key that is not exactly 32 bytes: pass `bytes.fromhex(hex_key)`, never `hex_key.encode()`.
* **serializers:** `EncryptionWrapper` now raises `ConfigurationError` at construction when its serializer's class does not declare `cross_sdk_compatible = True`. `AutoSerializer` and unmarked custom serializers are refused. This is a breaking change for code that builds the wrapper directly around `AutoSerializer`.
* **cachekitio:** a subdomain of the two API hosts now needs `CACHEKIT_ALLOW_CUSTOM_HOST=true`. A custom host with non-ASCII characters must be given in its ASCII (`xn--`) form.
* **decorators:** `DecoratorConfig().backend` is `UNSET`, not `None`. `UNSET` is falsy, so `if config.backend:` reads as before, and `to_dict()` still reports an unset backend as `None`. Code that tests `config.backend is None` on an unset backend must test `is UNSET` instead. Type checkers now see `UNSET` in the field's type, so narrowing with `is not None` and then using the value as a backend is flagged; narrow with `if config.backend:` or `is not UNSET`. `DecoratorConfig(..., backend=None)` and every preset with `backend=None` now mean L1-only instead of "resolve the default backend". To keep the old behaviour, omit `backend` from the config. `DecoratorConfig.secure(..., backend=None)` and an interop config with `backend=None`, which decorated before, now raise `ConfigurationError` at decoration.
* **encryption:** encrypted entries written by earlier releases through a prefixing backend (`MemcachedBackend` with a `key_prefix`, the tenant-scoped Redis backend from env auto-detection or `RedisBackendProvider`, or a custom backend with a non-empty `key_prefix`) no longer authenticate. By default each one is read once as a miss, counted as `auth_tamper`, recomputed and overwritten. With `fail_closed=True`, every read of one raises `DecryptionAuthenticationError` until it expires or is deleted. Delete those entries, or move the cache to a fresh key space (a new `namespace` or Memcached `key_prefix`), rather than wait out the TTL. During a rolling upgrade, old and new processes read each other's writes as failed authentication, so give the new release a fresh key space or stop the old processes first. There is no fallback to the earlier AAD. Unaffected: a `RedisBackend` you construct yourself, `FileBackend`, `CachekitIOBackend`, and interop mode.

### Features

* **invalidation:** report the L2 delete outcome of an exact-key invalidation (LAB-9554) ([#576](https://github.com/cachekit-io/cachekit-py/issues/576)) ([27454b2](https://github.com/cachekit-io/cachekit-py/commit/27454b26e132d912902bb68a471ec5fec80a087a))


### Bug Fixes

* **backends:** declare with_timeout's decorated shape and restore the pool timeout after overlapping windows (LAB-4489) ([#558](https://github.com/cachekit-io/cachekit-py/issues/558)) ([93d4d93](https://github.com/cachekit-io/cachekit-py/commit/93d4d93b2b0339a1cb94ea4a167b0d4a46780012))
* **backends:** drop with_timeout windows a forked child inherits (LAB-4489) ([#559](https://github.com/cachekit-io/cachekit-py/issues/559)) ([70ffd59](https://github.com/cachekit-io/cachekit-py/commit/70ffd594e65fdcb26a6d86cb3f244602fa45b51c))
* **cachekitio:** hold a bytes api_key only wrapped when a later check raises (LAB-8288) ([#529](https://github.com/cachekit-io/cachekit-py/issues/529)) ([707aad2](https://github.com/cachekit-io/cachekit-py/commit/707aad2696b206226df7cfca729b9863b576499c))
* **cachekitio:** keep the API key off a failed request's exception chain (LAB-8304) ([#539](https://github.com/cachekit-io/cachekit-py/issues/539)) ([6919e13](https://github.com/cachekit-io/cachekit-py/commit/6919e13d3509de98ea2bd1e9ac97a103153e01f3))
* **cachekitio:** keep the API key off an interrupt raised mid-request (LAB-8339) ([#541](https://github.com/cachekit-io/cachekit-py/issues/541)) ([966f25f](https://github.com/cachekit-io/cachekit-py/commit/966f25f4275a2ad7bc0752d043962de6b22e1d58))
* **cachekitio:** re-lease a client that close_http_clients() closed (LAB-8032) ([#533](https://github.com/cachekit-io/cachekit-py/issues/533)) ([f2bf102](https://github.com/cachekit-io/cachekit-py/commit/f2bf102d75b0da14e1bf94536de5c646abb19d9a))
* **cachekitio:** send X-CacheKit-TTL alone and ceil sub-second TTLs (LAB-8206) ([#520](https://github.com/cachekit-io/cachekit-py/issues/520)) ([ead1a09](https://github.com/cachekit-io/cachekit-py/commit/ead1a097662fa92f1562688e8de9d567db80cde6))
* **cachekitio:** validate the host the HTTP client connects to (LAB-8207) ([#519](https://github.com/cachekit-io/cachekit-py/issues/519)) ([f38fd55](https://github.com/cachekit-io/cachekit-py/commit/f38fd55129119a2982ac83b3511a5711fd6ffa2f))
* **circuit-breaker:** count a probe's outcome only toward the cycle that admitted it (LAB-5374) ([#565](https://github.com/cachekit-io/cachekit-py/issues/565)) ([a2c5f2c](https://github.com/cachekit-io/cachekit-py/commit/a2c5f2ce31405772c67be280e20391ab007589db))
* **config:** refuse a bytes master_key where a hex string is taken (LAB-8281) ([#526](https://github.com/cachekit-io/cachekit-py/issues/526)) ([22d330b](https://github.com/cachekit-io/cachekit-py/commit/22d330b45c43387eb25df20ef9f7ea4d40e840f5))
* **config:** refuse a malformed deployment UUID at load without quoting it (LAB-8772) ([#570](https://github.com/cachekit-io/cachekit-py/issues/570)) ([277aac3](https://github.com/cachekit-io/cachekit-py/commit/277aac3206d5095ec6b48e266747056be68b907e))
* **config:** refuse an invalid assignment to the loaded settings and write nothing (LAB-8739) ([#567](https://github.com/cachekit-io/cachekit-py/issues/567)) ([29c6a59](https://github.com/cachekit-io/cachekit-py/commit/29c6a5946c38a15c6457910ca502b1ee9e37a410))
* **decorators:** count the async backed miss in cache_info() (LAB-8298) ([#538](https://github.com/cachekit-io/cachekit-py/issues/538)) ([904e4bb](https://github.com/cachekit-io/cachekit-py/commit/904e4bbe86af580fdde46aed3fcbb531b839c585))
* **decorators:** keep backend=None L1-only on reused decorators and in DecoratorConfig (LAB-8059) ([#515](https://github.com/cachekit-io/cachekit-py/issues/515)) ([da70f3a](https://github.com/cachekit-io/cachekit-py/commit/da70f3a0abad86ba5a2c4b4943453806fb68bf7f))
* **decorators:** refuse an out-of-model interop return on uncached calls (LAB-5375) ([#530](https://github.com/cachekit-io/cachekit-py/issues/530)) ([2e1fba5](https://github.com/cachekit-io/cachekit-py/commit/2e1fba57701de4847f29d6a3dcb1e1cc0a7b6e25))
* **decorators:** reject keywords a preset does not take, and raw keys that are not 32 bytes (LAB-8223) ([#524](https://github.com/cachekit-io/cachekit-py/issues/524)) ([9b3eb30](https://github.com/cachekit-io/cachekit-py/commit/9b3eb304a138d6a2b48feec426c243fc0463e520))
* **decorators:** restore the stats context on every sync exit, interrupts included (LAB-8741) ([#568](https://github.com/cachekit-io/cachekit-py/issues/568)) ([d2dc83a](https://github.com/cachekit-io/cachekit-py/commit/d2dc83a58afb7ce352afaf573d5b36aab08b4599))
* **decorators:** start no SWR refresh thread in a child forked without at-fork hooks (LAB-9129) ([#573](https://github.com/cachekit-io/cachekit-py/issues/573)) ([dc69e28](https://github.com/cachekit-io/cachekit-py/commit/dc69e2811794d0d8b50f88f68dd5f31931e9d93b))
* **decorators:** time each latency sample over the operation it names (LAB-7148) ([#554](https://github.com/cachekit-io/cachekit-py/issues/554)) ([e1a4f8f](https://github.com/cachekit-io/cachekit-py/commit/e1a4f8fe70adc5ecaaa4fac55f2a7142bd03a9fc))
* **decorators:** with nothing configured, [@cache](https://github.com/cache) caches in L1 instead of dialling localhost Redis (LAB-10002) ([#580](https://github.com/cachekit-io/cachekit-py/issues/580)) ([e0cbde5](https://github.com/cachekit-io/cachekit-py/commit/e0cbde540398fc86c8570c0a8ddf51c96330349b))
* **deps:** raise the data extra's pandas floor to 2.2.2 (LAB-10026) ([#585](https://github.com/cachekit-io/cachekit-py/issues/585)) ([c65e842](https://github.com/cachekit-io/cachekit-py/commit/c65e8422f36fb5827ebbb4c230dac99a623fcae3))
* **encryption:** bind the backend key prefix into the AES-GCM AAD (LAB-8115) ([#518](https://github.com/cachekit-io/cachekit-py/issues/518)) ([30201ee](https://github.com/cachekit-io/cachekit-py/commit/30201ee9999b16df213f55b69d14615c3174c808))
* **encryption:** refuse bare Arrow after decrypt and a non-bool compressed AAD token (LAB-8182) ([#517](https://github.com/cachekit-io/cachekit-py/issues/517)) ([256f01d](https://github.com/cachekit-io/cachekit-py/commit/256f01df5e41f73a7a4584ac4904b8d95c5daee0))
* **encryption:** refuse master_key= repeated in previous keys at decoration (LAB-8701) ([#563](https://github.com/cachekit-io/cachekit-py/issues/563)) ([97bc0b6](https://github.com/cachekit-io/cachekit-py/commit/97bc0b6ca0af651a872bba2a09acd963e18c2441))
* **file:** expire a File-backend entry at its expiry second (LAB-8073) ([#514](https://github.com/cachekit-io/cachekit-py/issues/514)) ([9312ba7](https://github.com/cachekit-io/cachekit-py/commit/9312ba7a02ca6663cef00baec1e18116d3712c1c))
* **fork:** start no thread where cachekit is first imported after a fork from C of a threaded parent (LAB-9128) ([#579](https://github.com/cachekit-io/cachekit-py/issues/579)) ([f79463d](https://github.com/cachekit-io/cachekit-py/commit/f79463d7953f9b7dc1366e181263baee3ec6583e))
* **interop:** decode non-string map keys; run interop-mode 1.3.0 and decode-bounds 1.2.0 vectors (LAB-8307) ([#537](https://github.com/cachekit-io/cachekit-py/issues/537)) ([819460b](https://github.com/cachekit-io/cachekit-py/commit/819460b4ac6003a92964ca84be9ad8b912d82053))
* **logging:** honour sub-percent sampling rates and gate the remaining sinks in a hookless child (LAB-9155) ([#574](https://github.com/cachekit-io/cachekit-py/issues/574)) ([a1e5d97](https://github.com/cachekit-io/cachekit-py/commit/a1e5d97ab411d07035367d980a602447386c2421))
* **logging:** write structured entries synchronously so a forked child keeps them (LAB-9130) ([#572](https://github.com/cachekit-io/cachekit-py/issues/572)) ([e06cc4c](https://github.com/cachekit-io/cachekit-py/commit/e06cc4c785ce8dd3eca2ac2daabe8017dbbe919e))
* **observability:** remove the no-op tracing surface (LAB-6369) ([#546](https://github.com/cachekit-io/cachekit-py/issues/546)) ([ba6368b](https://github.com/cachekit-io/cachekit-py/commit/ba6368b210fa600fc2f414c6474c92eda74740a2))
* **redis:** clear an interrupt's frames on its way out of a Redis operation (LAB-8396) ([#564](https://github.com/cachekit-io/cachekit-py/issues/564)) ([09c2b8a](https://github.com/cachekit-io/cachekit-py/commit/09c2b8aaab33b485fadaa94c3739aedfc76c512b))
* **redis:** free a failed op's frames on LOADING/WRONGPASS, and log a release failure after the lock block raised (LAB-8383) ([#551](https://github.com/cachekit-io/cachekit-py/issues/551)) ([67006b5](https://github.com/cachekit-io/cachekit-py/commit/67006b5ee31c4f7f828cae5353374e3678df001f))
* **redis:** keep the Redis password off a failed operation's traceback (LAB-8338) ([#542](https://github.com/cachekit-io/cachekit-py/issues/542)) ([84ec76c](https://github.com/cachekit-io/cachekit-py/commit/84ec76c14ec624fa7f3b3a027a39326345ca2ea7))
* **serializers:** EncryptionWrapper refuses a serializer that is not cross-SDK (LAB-8195) ([#521](https://github.com/cachekit-io/cachekit-py/issues/521)) ([fc45785](https://github.com/cachekit-io/cachekit-py/commit/fc45785cbf01570c5b2c2a967516120c4bf77d10))
* **serializers:** raise SerializationError when numpy or pandas cannot load on decode (LAB-8131) ([#534](https://github.com/cachekit-io/cachekit-py/issues/534)) ([7aeb26c](https://github.com/cachekit-io/cachekit-py/commit/7aeb26c112608f02bdad14777fed9f3cf69c77d1))
* **serializers:** skip the envelope probe on decrypted StandardSerializer reads (LAB-8371) ([#544](https://github.com/cachekit-io/cachekit-py/issues/544)) ([1e779a0](https://github.com/cachekit-io/cachekit-py/commit/1e779a0ca45ff231788dab13197e8de20d076f89))
* **tests:** draw redis_proc ports below the Kubernetes NodePort range (LAB-8072) ([#516](https://github.com/cachekit-io/cachekit-py/issues/516)) ([78d1fa6](https://github.com/cachekit-io/cachekit-py/commit/78d1fa6b33db38b29b5261249f7fe142a2df4128))


### Performance Improvements

* **cachekitio:** free a failed request's frames without the cyclic GC (LAB-8378) ([#552](https://github.com/cachekit-io/cachekit-py/issues/552)) ([c0b5cab](https://github.com/cachekit-io/cachekit-py/commit/c0b5cabfcf2fd10cff5b3c40893a90018d39d395))
* **decorators:** build the L2 cache handler once per backend; class-based backpressure permit (LAB-7112) ([#553](https://github.com/cachekit-io/cachekit-py/issues/553)) ([25bbabe](https://github.com/cachekit-io/cachekit-py/commit/25bbabeb63531e37fa6cc4c8ea7b86b98866b976))
* **decorators:** share one call between concurrent misses on a key, run in its own task (LAB-7441) ([#547](https://github.com/cachekit-io/cachekit-py/issues/547)) ([b8967d3](https://github.com/cachekit-io/cachekit-py/commit/b8967d33fd178af553c56c885e9979f85bdd56f1))
* **file:** keep entry count and bytes in counters instead of two directory scans per set (LAB-7107) ([#512](https://github.com/cachekit-io/cachekit-py/issues/512)) ([b1cfc89](https://github.com/cachekit-io/cachekit-py/commit/b1cfc896f602de44027b0da39ba5528466a51384))
* **file:** narrow the FileBackend lock to the rename commit and resolve cache_dir once (LAB-7076) ([#535](https://github.com/cachekit-io/cachekit-py/issues/535)) ([6ad08ae](https://github.com/cachekit-io/cachekit-py/commit/6ad08ae8f3c42a56f298e44e242e15bdb4a1619a))
* **ir:** ratchet four stale perf-ir budgets to main's cost (LAB-8629) ([#556](https://github.com/cachekit-io/cachekit-py/issues/556)) ([1c049a1](https://github.com/cachekit-io/cachekit-py/commit/1c049a19a12861fe0e5ab34cc9f711dc864019fa))
* **serializers:** load numpy, pandas and pyarrow on first use, not at import cachekit (LAB-7093) ([#509](https://github.com/cachekit-io/cachekit-py/issues/509)) ([9533b55](https://github.com/cachekit-io/cachekit-py/commit/9533b553e78f60f360c7a8603a21c59e3bfc8913))
* **serializers:** skip the standard object_hook's .get() calls on non-marker maps (LAB-7113) ([#508](https://github.com/cachekit-io/cachekit-py/issues/508)) ([3db2941](https://github.com/cachekit-io/cachekit-py/commit/3db2941b214667ec929a4058a3d418e30611e34a))
* **telemetry:** skip disabled cache-op logging and bind each Prometheus series once (LAB-7067) ([#555](https://github.com/cachekit-io/cachekit-py/issues/555)) ([fef0bb1](https://github.com/cachekit-io/cachekit-py/commit/fef0bb1cf818158af924a66bd48bbeafa49ecb3d))


### Code Refactoring

* **monitoring:** remove the unwired PoolMonitor and StructuredLogger.connection_pool_utilization (LAB-9448) ([7dcba73](https://github.com/cachekit-io/cachekit-py/commit/7dcba73f120c6687d20c0a82a1c3c3bcd9e65199))

## [0.22.0](https://github.com/cachekit-io/cachekit-py/compare/v0.21.0...v0.22.0) (2026-10-04)


### ⚠ BREAKING CHANGES

* **cachekitio:** replace httpx with urllib3 for CachekitIO requests (LAB-7931) ([#502](https://github.com/cachekit-io/cachekit-py/issues/502))
* **decorators:** refuse an encrypting serializer at decoration (LAB-5320) ([#467](https://github.com/cachekit-io/cachekit-py/issues/467))

### Features

* **cachekitio:** replace httpx with urllib3 for CachekitIO requests (LAB-7931) ([#502](https://github.com/cachekit-io/cachekit-py/issues/502)) ([3fe6772](https://github.com/cachekit-io/cachekit-py/commit/3fe6772899f23660d1c7f91496e7ca9f3752c710))
* **cachekitio:** send a cachekit-py/&lt;version&gt; User-Agent (LAB-7052) ([#479](https://github.com/cachekit-io/cachekit-py/issues/479)) ([9dc474a](https://github.com/cachekit-io/cachekit-py/commit/9dc474aefffec5cd4879909b037cc17475d2bee2))
* **invalidation:** announce each invalidation on a Redis pub/sub channel (LAB-652) ([#470](https://github.com/cachekit-io/cachekit-py/issues/470)) ([5733626](https://github.com/cachekit-io/cachekit-py/commit/57336262bea5f3a3c36d27db1f43b9bb1b4cd032))
* **invalidation:** detect a silent Redis peer on the listener with TCP_USER_TIMEOUT (LAB-7586) ([#499](https://github.com/cachekit-io/cachekit-py/issues/499)) ([986e4ff](https://github.com/cachekit-io/cachekit-py/commit/986e4ff30e89ae0c5bcb535efe63910cf3244158))
* **invalidation:** opt-in listener evicts L1 on other processes' invalidations (LAB-652) ([#472](https://github.com/cachekit-io/cachekit-py/issues/472)) ([1ae8f12](https://github.com/cachekit-io/cachekit-py/commit/1ae8f1244bd632229b5c09cd7ba246c899f0e6b9))
* **l1:** a forked child starts with an empty L1 (LAB-652) ([#471](https://github.com/cachekit-io/cachekit-py/issues/471)) ([5097c12](https://github.com/cachekit-io/cachekit-py/commit/5097c12930179303790beefc3bb6b6e586d93d4b))


### Bug Fixes

* **arrow:** reject dict values that pyarrow stores as the wrong column (LAB-7490) ([#459](https://github.com/cachekit-io/cachekit-py/issues/459)) ([5cec332](https://github.com/cachekit-io/cachekit-py/commit/5cec3326d7c545458e4bc45ddbb2cabfb7a40156))
* **cachekitio:** build the sync client on HTTP/1.1 with a 32-connection pool (LAB-7062) ([#489](https://github.com/cachekit-io/cachekit-py/issues/489)) ([80dbf5c](https://github.com/cachekit-io/cachekit-py/commit/80dbf5cdc79d3545db09c7711e53129021628925))
* **cachekitio:** never reuse a parent's pooled connection after fork (LAB-7146) ([#468](https://github.com/cachekit-io/cachekit-py/issues/468)) ([15c1351](https://github.com/cachekit-io/cachekit-py/commit/15c13514e6cbd2ef0df2c77eae82366bb803e542))
* **cachekitio:** parse X-CacheKit-Fresh-For with the spec grammar (LAB-7838) ([#504](https://github.com/cachekit-io/cachekit-py/issues/504)) ([6cb5f4d](https://github.com/cachekit-io/cachekit-py/commit/6cb5f4d1b91936cf87049fb68ba62f4587837d3a))
* **cachekitio:** retry a write once on 503 with a short Retry-After (LAB-7686) ([#477](https://github.com/cachekit-io/cachekit-py/issues/477)) ([77a16a5](https://github.com/cachekit-io/cachekit-py/commit/77a16a52ed5d6a984b1b6a9a77780bcba6f66d3c))
* **circuit-breaker:** stop the decorated function's exceptions tripping the breaker (LAB-5319) ([#485](https://github.com/cachekit-io/cachekit-py/issues/485)) ([af48926](https://github.com/cachekit-io/cachekit-py/commit/af489264b3597cf1e08df81256cea0c9d8188cf0))
* **decorators:** degrade on async lock errors instead of raising or polling (LAB-5346) ([#473](https://github.com/cachekit-io/cachekit-py/issues/473)) ([6f901f6](https://github.com/cachekit-io/cachekit-py/commit/6f901f649e91359ea057615add8b214cbfff7e30))
* **decorators:** refuse an encrypting serializer at decoration (LAB-5320) ([#467](https://github.com/cachekit-io/cachekit-py/issues/467)) ([ef4a7f2](https://github.com/cachekit-io/cachekit-py/commit/ef4a7f2db0136a6f415b7428aa171a84bab413bc))
* **invalidation:** delete the pre-0.20.0 twin on no-args invalidation (LAB-5308) ([#464](https://github.com/cachekit-io/cachekit-py/issues/464)) ([f8365d3](https://github.com/cachekit-io/cachekit-py/commit/f8365d380f4d9a93a6555b93b988bbc1255bf92f))
* **invalidation:** recommend --py-call-uwsgi-fork-hooks, never --py-call-osafterfork, for uWSGI (LAB-7855) ([#491](https://github.com/cachekit-io/cachekit-py/issues/491)) ([3e192f7](https://github.com/cachekit-io/cachekit-py/commit/3e192f7a4160d4ee75d7d5e0aebc27a76172bf28))
* **invalidation:** throttle the listener's reconnect WARNING to one a minute (LAB-7638) ([#482](https://github.com/cachekit-io/cachekit-py/issues/482)) ([b3a6c8a](https://github.com/cachekit-io/cachekit-py/commit/b3a6c8a55d8f54638e4c791347473ab90966dc3a))
* **l1:** bound one entry to an eighth of the L1 budget (LAB-7823) ([#487](https://github.com/cachekit-io/cachekit-py/issues/487)) ([35b6791](https://github.com/cachekit-io/cachekit-py/commit/35b6791467bf33a1cb2575d042171846f2b18bea))
* **metrics:** size the duration and size histogram buckets for ms and bytes (LAB-7587) ([#476](https://github.com/cachekit-io/cachekit-py/issues/476)) ([f1a52bd](https://github.com/cachekit-io/cachekit-py/commit/f1a52bd0e5d850aa989773c97f42a7e7aaf86e6f))
* **object-cache:** repair L1-only caches in a forked child (LAB-7856) ([#494](https://github.com/cachekit-io/cachekit-py/issues/494)) ([0a78131](https://github.com/cachekit-io/cachekit-py/commit/0a781311a10b2fa8c33b8e11ec5adf9656bc045d))
* **redaction:** digest keys holding an unpaired surrogate instead of raising (LAB-7624) ([#497](https://github.com/cachekit-io/cachekit-py/issues/497)) ([000b110](https://github.com/cachekit-io/cachekit-py/commit/000b1108f97a69da1b74858159be1327554aa9d5))
* **redis:** decide on hiredis before redis imports so 3.14t keeps the GIL off (LAB-7077) ([#465](https://github.com/cachekit-io/cachekit-py/issues/465)) ([c19ab6b](https://github.com/cachekit-io/cachekit-py/commit/c19ab6b8913fd26011617fc4afa806a9a67d3c64))
* **swr:** release refresh slots stranded on stopped event loops (LAB-7295) ([#488](https://github.com/cachekit-io/cachekit-py/issues/488)) ([b41c626](https://github.com/cachekit-io/cachekit-py/commit/b41c6267ac1e3ebbeae51e1b4e9817c0b51b783d))


### Performance Improvements

* **cachekitio:** fan out whole-function invalidation deletes, 16 at a time (LAB-7070) ([#478](https://github.com/cachekit-io/cachekit-py/issues/478)) ([72026b1](https://github.com/cachekit-io/cachekit-py/commit/72026b1b5f5d3ee93b643dd9b1d5d494099ebe94))
* **cachekitio:** keep idle connections 390 s with TCP keepalive 60/10/3 (LAB-7061) ([#483](https://github.com/cachekit-io/cachekit-py/issues/483)) ([c695bf2](https://github.com/cachekit-io/cachekit-py/commit/c695bf225210b7936b340cbdd3345dc92c079bd7))
* **cachekitio:** skip the uncontended double-check read and release the miss lock in the background (LAB-7064) ([#480](https://github.com/cachekit-io/cachekit-py/issues/480)) ([f4b8dfe](https://github.com/cachekit-io/cachekit-py/commit/f4b8dfe17e63880b95bfda9ffda94082de3ed12a))
* **decorators:** decide refresh_ttl_on_get from Fresh-For, refresh in the background (LAB-7074) ([#435](https://github.com/cachekit-io/cachekit-py/issues/435)) ([cc9bf65](https://github.com/cachekit-io/cachekit-py/commit/cc9bf65262193cc712e17d008b0730c00512409b))
* **metrics:** recover the perf-ir drift on the L2 and miss paths (LAB-7801) ([#481](https://github.com/cachekit-io/cachekit-py/issues/481)) ([d200c3a](https://github.com/cachekit-io/cachekit-py/commit/d200c3aa239270cf62ef4dbf5a0e75d0f4b0a079))
* **serializers:** memoize CK frame headers and pack AutoSerializer values without rebuilding the tree (LAB-7069) ([#441](https://github.com/cachekit-io/cachekit-py/issues/441)) ([c2e907a](https://github.com/cachekit-io/cachekit-py/commit/c2e907af30693bcadf924b992762c75fbbcebb24))

## [0.21.0](https://github.com/cachekit-io/cachekit-py/compare/v0.20.0...v0.21.0) (2026-10-03)


### ⚠ BREAKING CHANGES

* **reliability:** removed the cachekit.reliability.profiles module, with ReliabilityProfile, ProfileConfig, PROFILE_CONFIGS, get_profile_config, get_profile_description, recommend_profile, HIGH_THROUGHPUT_THRESHOLD_RPS and LOW_THROUGHPUT_THRESHOLD_RPS; cachekit.reliability no longer re-exports ReliabilityProfile, ProfileConfig, get_profile_config or recommend_profile. No cachekit API read these values, so no runtime behaviour changes.
* **encryption:** a master key with no stated encryption intent fails at construction (LAB-4739) ([#411](https://github.com/cachekit-io/cachekit-py/issues/411))
* **config:** CachekitConfig.l1_enabled, CachekitConfig.enable_prometheus_metrics, CachekitConfig.backend_provider_class and CachekitIOBackendConfig.max_retries are removed, along with their env vars CACHEKIT_L1_ENABLED, CACHEKIT_ENABLE_PROMETHEUS_METRICS, CACHEKIT_BACKEND_PROVIDER_CLASS and CACHEKIT_MAX_RETRIES. Passing one of these fields to the constructor now raises ValidationError. A still-exported env var is ignored, so startup is unaffected.
* **interop:** an interop namespace or operation containing `..` now raises `ConfigurationError` at decoration time, on every backend; the manual `generate_interop_key` helper raises `InteropError`. Rename the segment; its keys become a full cache miss.

### Features

* **encryption:** a master key with no stated encryption intent fails at construction (LAB-4739) ([#411](https://github.com/cachekit-io/cachekit-py/issues/411)) ([2baad1b](https://github.com/cachekit-io/cachekit-py/commit/2baad1be9a29be5fe85d7cd9c3a05e8b9b1a4adc))
* **l1-only:** back off a failed background refresh before retrying it (LAB-7442) ([#462](https://github.com/cachekit-io/cachekit-py/issues/462)) ([b6f3d46](https://github.com/cachekit-io/cachekit-py/commit/b6f3d46431669f9ac7e60913f8287f61b048762f))


### Bug Fixes

* **build:** remove build-pgo target and unused PGO profiles (LAB-7151) ([#426](https://github.com/cachekit-io/cachekit-py/issues/426)) ([a8c8f16](https://github.com/cachekit-io/cachekit-py/commit/a8c8f16b5d41fb6579d72bbb899fe994c769dcb8))
* **cachekitio:** DELETE never reports existence, so a 404 raises (LAB-5580) ([#447](https://github.com/cachekit-io/cachekit-py/issues/447)) ([e56a139](https://github.com/cachekit-io/cachekit-py/commit/e56a1397fcfc7cb3fa4060ceab76c2060cabc0e1))
* **cachekitio:** key the async client per running event loop (LAB-7102) ([#433](https://github.com/cachekit-io/cachekit-py/issues/433)) ([c6a04b9](https://github.com/cachekit-io/cachekit-py/commit/c6a04b9198ba139625f765338a631fba942e5361))
* **cachekitio:** reject the empty cache key client-side (LAB-6550) ([#397](https://github.com/cachekit-io/cachekit-py/issues/397)) ([9c2c2be](https://github.com/cachekit-io/cachekit-py/commit/9c2c2bee26543334010cdb1829be6139fface694))
* **config:** drop raw-input locals from RedactingSettings frames before raising (LAB-4766) ([#386](https://github.com/cachekit-io/cachekit-py/issues/386)) ([0722b08](https://github.com/cachekit-io/cachekit-py/commit/0722b0874346f2a5ee336d8b30477ce9a666102e))
* **config:** honour an explicit redis_url kwarg when REDIS_URL is set (LAB-6831) ([#418](https://github.com/cachekit-io/cachekit-py/issues/418)) ([74d12c1](https://github.com/cachekit-io/cachekit-py/commit/74d12c1256a017e67bcc28a03dcf094cc63a82bc))
* **config:** intent presets accept overrides of the fields they set (LAB-5361) ([#390](https://github.com/cachekit-io/cachekit-py/issues/390)) ([3d02435](https://github.com/cachekit-io/cachekit-py/commit/3d0243577a4766e39e5e5a49b7f736ff244c3090))
* **config:** redact config validation errors raised through the core schema (LAB-5213) ([#404](https://github.com/cachekit-io/cachekit-py/issues/404)) ([25baba1](https://github.com/cachekit-io/cachekit-py/commit/25baba1255b5d001b6a5d1e7449097d43e06a562))
* **config:** remove four config fields nothing reads (LAB-4765) ([#394](https://github.com/cachekit-io/cachekit-py/issues/394)) ([4307cd5](https://github.com/cachekit-io/cachekit-py/commit/4307cd59ed29f02877504c373403a1ed93feea70))
* **decorators:** async return value the cache write cannot serialize no longer counts toward the circuit breaker (LAB-7461) ([#442](https://github.com/cachekit-io/cachekit-py/issues/442)) ([e410aa7](https://github.com/cachekit-io/cachekit-py/commit/e410aa790136b2f8e548227841408c853d6b33bb))
* **decorators:** key and name the registry set by a str namespace's exact value (LAB-6197) ([#388](https://github.com/cachekit-io/cachekit-py/issues/388)) ([74937d5](https://github.com/cachekit-io/cachekit-py/commit/74937d5d90bb89f987d28edeb0d69bb01fd24625))
* **decorators:** key-generation failures no longer count toward the circuit breaker (LAB-5376) ([#381](https://github.com/cachekit-io/cachekit-py/issues/381)) ([67732fb](https://github.com/cachekit-io/cachekit-py/commit/67732fb98bd3974cf0ae775ef1987f74f88f051e))
* **decorators:** L1-only encryption refusal names the full backend resolution order (LAB-6738) ([#413](https://github.com/cachekit-io/cachekit-py/issues/413)) ([704db62](https://github.com/cachekit-io/cachekit-py/commit/704db62408a5148f0324f7937f19cfb0fb9afa3d))
* **decorators:** log failed L2 deletes of a no-args invalidation once, with the count (LAB-6074) ([#383](https://github.com/cachekit-io/cachekit-py/issues/383)) ([ff952ef](https://github.com/cachekit-io/cachekit-py/commit/ff952efe9217e8e2d55be44823d15e64b6c4163b))
* **decorators:** re-raise KeyringConfigurationError from [@cache](https://github.com/cache) L2 reads (LAB-4841) ([#393](https://github.com/cachekit-io/cachekit-py/issues/393)) ([eb6a6e4](https://github.com/cachekit-io/cachekit-py/commit/eb6a6e4b9dc65670e0ecdbbac93fdc2f5e05f408))
* **decorators:** re-raise KeyringConfigurationError from [@cache](https://github.com/cache) writes (LAB-6519) ([#396](https://github.com/cachekit-io/cachekit-py/issues/396)) ([08179ba](https://github.com/cachekit-io/cachekit-py/commit/08179badec6c429d94b86229c50d5fe2fe645622))
* **decorators:** re-track a key on any exception from its L2 delete (LAB-6198) ([#382](https://github.com/cachekit-io/cachekit-py/issues/382)) ([5bef998](https://github.com/cachekit-io/cachekit-py/commit/5bef998983529f8959274275cb6950716e0193d7))
* **decorators:** run a decorated function at most once when it raises BackendError (LAB-5360) ([#429](https://github.com/cachekit-io/cachekit-py/issues/429)) ([7be20d7](https://github.com/cachekit-io/cachekit-py/commit/7be20d7e228ed845906972867e0f6e50afb29dac))
* **decorators:** serve L1 hits whatever the circuit-breaker state (LAB-5351) ([#385](https://github.com/cachekit-io/cachekit-py/issues/385)) ([6407b58](https://github.com/cachekit-io/cachekit-py/commit/6407b58b10aabf3ba61b775682df9d67bc529ef1))
* **deps:** raise the redis-py floor to 4.6.0 and test it in CI (LAB-7560) ([#474](https://github.com/cachekit-io/cachekit-py/issues/474)) ([fe317c9](https://github.com/cachekit-io/cachekit-py/commit/fe317c9cee794068a488d505730118a4a35136f4))
* **deps:** raise urllib3 to 2.8.0 for three 2026-09-30 advisories (LAB-6743) ([#412](https://github.com/cachekit-io/cachekit-py/issues/412)) ([90d705c](https://github.com/cachekit-io/cachekit-py/commit/90d705c52e2a77486fac9dfb487e159604aec656))
* **encryption:** resolve the caller's tenant on encrypted reads (LAB-4260) ([#410](https://github.com/cachekit-io/cachekit-py/issues/410)) ([0f436f1](https://github.com/cachekit-io/cachekit-py/commit/0f436f1967ede100ec4d299a29825a310786f232))
* **file:** miss on nonzero header flags; correct File backend docs (LAB-7152) ([#431](https://github.com/cachekit-io/cachekit-py/issues/431)) ([6f649c9](https://github.com/cachekit-io/cachekit-py/commit/6f649c9ab9c7c6a24207eda046e762e04a6ef980))
* **interop:** hash str/int/float/bytes subclass arguments as their exact base-type value (LAB-6201) ([#384](https://github.com/cachekit-io/cachekit-py/issues/384)) ([4044866](https://github.com/cachekit-io/cachekit-py/commit/40448660d9041b8c880ca053f55e5508574f025e))
* **interop:** reject double-dot interop segments (LAB-5906) ([#391](https://github.com/cachekit-io/cachekit-py/issues/391)) ([5ade81d](https://github.com/cachekit-io/cachekit-py/commit/5ade81d72f49f40d63e2fc71a8871f0afc30b3d9))
* **l1:** at-fork hook repairs every cache even when its drop warning raises (LAB-6370) ([#392](https://github.com/cachekit-io/cachekit-py/issues/392)) ([b75bcbb](https://github.com/cachekit-io/cachekit-py/commit/b75bcbb446ece061abaed78bffc36f64910b13b7))
* **l1:** never clear a cache under a live lock holder on fork reset (LAB-6375) ([#416](https://github.com/cachekit-io/cachekit-py/issues/416)) ([468c7c8](https://github.com/cachekit-io/cachekit-py/commit/468c7c83118ddf11c8ac72c68627e42c98174c04))
* **l1:** remove the old entry before eviction on update (LAB-6897) ([#419](https://github.com/cachekit-io/cachekit-py/issues/419)) ([eb7af5f](https://github.com/cachekit-io/cachekit-py/commit/eb7af5f1724bf95b1c01489b5bce46cb2802c33c))
* **l1:** start no cleanup thread in a child forked without at-fork hooks (LAB-7271) ([#436](https://github.com/cachekit-io/cachekit-py/issues/436)) ([c3fabda](https://github.com/cachekit-io/cachekit-py/commit/c3fabdae03b2c9a6f6de8b075d5de8740a2c8fab))
* **memcached:** pool connections per server so threads never share a socket (LAB-6744) ([#414](https://github.com/cachekit-io/cachekit-py/issues/414)) ([7d5da3a](https://github.com/cachekit-io/cachekit-py/commit/7d5da3a934730ec6009cf6d5266b3072a9532ec4))
* **memcached:** raise when HashClient skips a command in its retry window (LAB-6740) ([#432](https://github.com/cachekit-io/cachekit-py/issues/432)) ([20fce0e](https://github.com/cachekit-io/cachekit-py/commit/20fce0e41119b4fa9b5e8426d145a6480ee0d2e7))
* **metrics:** export circuit_breaker_state to Prometheus as a per-state count (LAB-6403) ([#428](https://github.com/cachekit-io/cachekit-py/issues/428)) ([1f05bd4](https://github.com/cachekit-io/cachekit-py/commit/1f05bd45800c8c4422016bd4b3c6d8d18d87dd78))
* **metrics:** give a forked child its own batching state and record synchronously after shutdown (LAB-6779) ([#434](https://github.com/cachekit-io/cachekit-py/issues/434)) ([7b985b0](https://github.com/cachekit-io/cachekit-py/commit/7b985b032ab811aca3429319064f07a5c1d7078b))
* **metrics:** make the circuit breaker the only writer of circuit_breaker_state (LAB-7269) ([#463](https://github.com/cachekit-io/cachekit-py/issues/463)) ([0b27d40](https://github.com/cachekit-io/cachekit-py/commit/0b27d4027db162896ef36c88771a027dfb138836))
* **metrics:** record label-less generic counters and histograms (LAB-6389) ([#403](https://github.com/cachekit-io/cachekit-py/issues/403)) ([a57569c](https://github.com/cachekit-io/cachekit-py/commit/a57569c1f581a2554cf9281da483275f5e283333))
* **metrics:** restart the batching worker when auto-detect returns to batched mode (LAB-6376) ([#407](https://github.com/cachekit-io/cachekit-py/issues/407)) ([dab6b08](https://github.com/cachekit-io/cachekit-py/commit/dab6b085864b253f7956c6ad3e7aad07cd3718c8))
* **redis:** size every pool from config (default 50) and wait on exhaustion (LAB-7457) ([#444](https://github.com/cachekit-io/cachekit-py/issues/444)) ([e2a4c55](https://github.com/cachekit-io/cachekit-py/commit/e2a4c55e8204ccdc0d8764a2219ccff799de1cc6))
* **redis:** wire socket_keepalive into both connection pools (LAB-7150) ([#427](https://github.com/cachekit-io/cachekit-py/issues/427)) ([87ed6b8](https://github.com/cachekit-io/cachekit-py/commit/87ed6b8785b3cf3f38a752903fa51fd1d48ee4ec))
* **reliability:** count CLOSED breaker failures in a 60 s rolling window (LAB-5352) ([#405](https://github.com/cachekit-io/cachekit-py/issues/405)) ([22a4178](https://github.com/cachekit-io/cachekit-py/commit/22a4178a3348820e639941e2c9e7b8e99e9a415c))
* **security:** keep secrets wrapped in cachekit frames on raised errors (LAB-6515) ([#430](https://github.com/cachekit-io/cachekit-py/issues/430)) ([02fb730](https://github.com/cachekit-io/cachekit-py/commit/02fb73063bd4e273fd6dd1d7ce3970b641ca213f))
* **serializers:** classify a non-encodable compressed header as corruption (LAB-6354) ([#380](https://github.com/cachekit-io/cachekit-py/issues/380)) ([1971dd6](https://github.com/cachekit-io/cachekit-py/commit/1971dd6f97a123a4fbdfc485847db27c94606670))
* **serializers:** integrity-off AutoSerializer refuses a header format no writer emits (LAB-6359) ([#387](https://github.com/cachekit-io/cachekit-py/issues/387)) ([b475b6d](https://github.com/cachekit-io/cachekit-py/commit/b475b6d2315455ca24b005ce600f57931c58f438))
* **swr:** log failed and skipped background refreshes at WARNING (LAB-7456) ([#446](https://github.com/cachekit-io/cachekit-py/issues/446)) ([1ba3312](https://github.com/cachekit-io/cachekit-py/commit/1ba3312096e57bf7932c8d5d8183ac1f2749044c))


### Performance Improvements

* **backends:** batch L2 deletes in whole-function invalidation (LAB-6075) ([#408](https://github.com/cachekit-io/cachekit-py/issues/408)) ([db0345e](https://github.com/cachekit-io/cachekit-py/commit/db0345eb30175bb3e92652167269796b3e12a082))
* **cachekitio:** return the 404 miss before raise_for_status (LAB-7066) ([#423](https://github.com/cachekit-io/cachekit-py/issues/423)) ([d2934eb](https://github.com/cachekit-io/cachekit-py/commit/d2934eb8b4b861dd7afe92e5a01ec72ea6c86ba8))
* **keys:** fast-path exact primitives in key normalisation (LAB-7068) ([#422](https://github.com/cachekit-io/cachekit-py/issues/422)) ([84db725](https://github.com/cachekit-io/cachekit-py/commit/84db725cdefbe4a20a0b369f3fc4490956d3d92d))
* **keys:** skip func-name regex passes that cannot change the name (LAB-7405) ([#469](https://github.com/cachekit-io/cachekit-py/issues/469)) ([21c87b9](https://github.com/cachekit-io/cachekit-py/commit/21c87b9af898d52549286b8f9b0c67e56d049c66))
* **redis:** cache the redis.Redis client per PooledClientProvider (LAB-7075) ([#421](https://github.com/cachekit-io/cachekit-py/issues/421)) ([b3312de](https://github.com/cachekit-io/cachekit-py/commit/b3312de50cd577f61e471470cefefaa9726a42b7))
* **serializers:** hash checksummed Arrow/NumPy bodies once per read (LAB-6371) ([#406](https://github.com/cachekit-io/cachekit-py/issues/406)) ([df121d8](https://github.com/cachekit-io/cachekit-py/commit/df121d800779db803035230c1bf01d8fdbc14584))


### Code Refactoring

* **reliability:** delete unconsumed reliability profiles module (LAB-6352) ([#445](https://github.com/cachekit-io/cachekit-py/issues/445)) ([0b71441](https://github.com/cachekit-io/cachekit-py/commit/0b714419cb14c785ac9e09aa34c27c6fb32c5cb9))

## [0.20.0](https://github.com/cachekit-io/cachekit-py/compare/v0.19.0...v0.20.0) (2026-09-30)


### ⚠ BREAKING CHANGES

* **reliability:** removed cachekit.reliability.create_decorator_config and, from cachekit.reliability.profiles, get_decorator_kwargs, minimal_reliability_decorator, balanced_reliability_decorator and full_reliability_decorator. Their output raised TypeError when passed to @cache, so no working call is lost. cachekit.decorators.wrapper.create_cache_wrapper no longer accepts undeclared keyword arguments; it raises TypeError instead of ignoring them.
* **decorators:** `FeatureOrchestrator` (exported from `cachekit.decorators.__all__`) no longer defines `generate_correlation_id`, `create_correlation_id`, `set_correlation_id`, `clear_correlation_id`, `start_request`, `end_request`, or the `correlation_tracker` property. `FeatureOrchestrator.handle_cache_error` no longer accepts a `correlation_id` keyword argument. An explicit caller passing `correlation_id=` now flows it through `**extra_context`, and its log record is unchanged. The decorator's own `*_failed` error records no longer carry a `correlation_id` key; that value was a per-call UUID, or `None`, and nothing read it. `src/cachekit/monitoring/correlation_tracking.py` (`CorrelationTracker`, `LoggerIntegratedTracker`, module-level `generate_correlation_id`/`set_correlation_id`/`get_correlation_id`/`clear_correlation_id`/`correlation_context`) is removed entirely.
* **metrics:** `AsyncMetricsCollector.record_cache_operation()` and `FeatureOrchestrator.record_cache_operation()` no longer accept `hit`. Callers that pass it now raise `TypeError`. `FeatureOrchestrator.record_success()` no longer emits a metrics record.
* **config:** presets apply the canonical default TTLs; drop CACHEKIT_DEFAULT_TTL (LAB-4641) ([#318](https://github.com/cachekit-io/cachekit-py/issues/318))
* **intent:** .secure rejects integrity_checking=False on both paths (LAB-3970) ([#359](https://github.com/cachekit-io/cachekit-py/issues/359))
* **interop:** Existing deployments that use `ns` or `nsapi` as an interop namespace on Redis, Memcached or File backends worked before this change and must now rename the namespace. Renaming means a full cache miss for that namespace.
* **backends:** if your deployment used cachekit under more than one tenant (a call with no tenant set counts as `default`), purge the Redis entries that earlier releases wrote. In earlier releases a decorated function that resolved Redis from the environment (`CACHEKIT_REDIS_URL`, `REDIS_URL` or the localhost default), or a backend taken from `RedisBackendProvider.get_backend()`, stayed bound to the tenant current when that backend was first obtained, so every tenant's L2 writes through it landed under that one tenant's `t:<tenant>:` prefix. That tenant keeps reading those entries as its own after the upgrade, and some hold another tenant's value. Entries written with `ttl=None`, or kept alive by `refresh_ttl_on_get=True`, never expire, and a no-argument `invalidate_cache()` reaches only those the calling tenant has read in that process since it started, because no key registry recorded them. After the last process running an earlier release has stopped, delete every `t:*` key in each database cachekit uses. Run this with the Python that cachekit is installed in, since it uses cachekit's redis-py dependency; it prints `0 keys left` when it is done: `python -c 'import itertools, sys, redis; r = redis.Redis.from_url(sys.argv[1]); keys = r.scan_iter(match=sys.argv[2], count=1000); [r.unlink(*b) for b in iter(lambda: list(itertools.islice(keys, 1000)), [])]; print(sum(1 for _ in r.scan_iter(match=sys.argv[2], count=1000)), "keys left")' '<redis-url>' 't:*'`. Do not use a `redis-cli --scan` pipeline: a key set through `key=` can contain a newline or a NUL byte, which the pipeline turns into names that match nothing, so the key survives and the pipeline still exits 0. Run `FLUSHDB` instead only if that database is dedicated to cachekit. Then restart every process, because L1 keeps any entry a process read before the purge for up to the function's `ttl` (300 s with `ttl=None`), and expect a cold cache. On a shared database `t:*` also matches any other application's keys that start with `t:`, so run the same command with `'t:<tenant>:*'` in place of `'t:*'` for `default` and for each tenant you have set, the tenant percent-encoded with `urllib.parse.quote(tenant, safe='')`, an `int` or `UUID` tenant as its `str()` first (tenant `org:123` is `'t:org%3A123:*'`). A deployment that only ever used one tenant is unaffected. `RedisBackendProvider.get_backend()` no longer binds its backend to one tenant: the backend follows `tenant_context` on every operation and falls back to the tenant current at the `get_backend()` call only when the calling context has none; for a backend bound to one tenant, construct `cachekit.backends.redis.provider.PerRequestRedisBackend(client, tenant)` directly, with `client` a `redis.Redis`. A no-argument `invalidate_cache()` on the Redis backend now deletes only the calling tenant's L2 entries. Set `tenant_context` only to a `str`, `bytes`, `int` or `uuid.UUID`: the Redis backend checks each operation's tenant and raises `TypeError` for any other type, including a `bool`, an `IntEnum` member and a `bytearray`, so convert an `IntEnum` member with `int()` and a `bytearray` with `bytes()` first. `int` and `UUID` tenants now work, keyed by their `str()` form (`42` and `"42"` share `t:42:`), which no earlier release did.
* **backends:** the decorator namespace "ck" and any "ck:*" namespace are now reserved for cachekit's internal keys and raise ConfigurationError at decoration time. Rename any function cached under namespace="ck" or a "ck:" prefix before upgrading.
* **decorators:** configure the live circuit breaker from @cache(circuit_breaker=...) (LAB-5340) ([#340](https://github.com/cachekit-io/cachekit-py/issues/340))
* **decorators:** refuse encryption with backend=None — L1-only held plaintext (LAB-4665) ([#322](https://github.com/cachekit-io/cachekit-py/issues/322))
* **logging:** `cachekit.logging.JsonFormatter` is removed; importing it now raises ImportError. `StructuredLogger.circuit_breaker_state_change` and `StructuredLogger.set_correlation_id` are removed and now raise AttributeError. No deprecation aliases. Use `set_trace_id` / `clear_trace_id` (or `cachekit.monitoring.correlation_tracking`) for request correlation, and your own `logging.Formatter` subclass for JSON output.
* **reliability:** cachekit.reliability.create_optimized_decorator_config is renamed to cachekit.reliability.create_decorator_config. Update imports; no alias is provided. cachekit.hash_utils.fast_hash is renamed to blake3_hash (module-internal, never exported from the package).
* **keys:** cache keys for any serializer other than the default change identity on upgrade — no configuration change is required to be affected. A deployment using `serializer="auto"`, `"orjson"`, `"arrow"`, or any serializer passed as an instance was writing `:1s` keys and will now write `:1a`, `:1o`, `:1w` or an `x`-prefixed code. That function's entire working set recomputes once at deploy, so plan a cold cache or roll out behind existing warm-up / stampede controls. Deployments on the default serializer are unaffected: their keys were already `:1s` and stay `:1s`. Orphaned entries are also a retention question, not only a hit-rate one: once the key changes, `invalidate_cache()` computes the new key and can no longer reach the old copy, so a deletion for erasure, consent withdrawal or permission revocation reports success while the pre-upgrade entry survives to its TTL — or indefinitely where `ttl=None`. Flush the affected namespaces on upgrade if you cache personal data rather than relying on expiry.
* **config:** CachekitConfig drops retry_on_timeout, max_retries, retry_delay_ms, early_refresh_ratio, enable_corruption_detection and max_key_size, and no longer reads CACHEKIT_RETRY_ON_TIMEOUT, CACHEKIT_MAX_RETRIES, CACHEKIT_RETRY_DELAY_MS, CACHEKIT_EARLY_REFRESH_RATIO, CACHEKIT_ENABLE_CORRUPTION_DETECTION or CACHEKIT_MAX_KEY_SIZE. None of them changed behaviour. Passing one to CachekitConfig(...) now raises ValidationError; CachekitConfig ignores a still-exported env var, so startup is unaffected. CachekitIOBackendConfig declares its own max_retries under the same prefix and still parses CACHEKIT_MAX_RETRIES; this release does not change it. Integrity checking is set per decorator (integrity_checking=), refresh-ahead timing by L1CacheConfig.swr_threshold_ratio, and Memcached retries by MemcachedBackendConfig.retry_attempts.
* **decorators:** `CachekitIOBackend(...)` configuration errors (missing, empty or whitespace-containing API key; invalid API URL) now raise `cachekit.config.ConfigurationError` at construction instead of `ValueError` or pydantic `ValidationError`, so code catching `ValueError` there must catch `ConfigurationError`. `@cache.io(backend=...)` and `@cache.io(config=...)` now raise `ConfigurationError` instead of silently ignoring the argument. Under `set_default_backend()`, `@cache(config=...)` now uses the backend inside `config=` instead of the module default. `cachekit.backends.cachekitio.client.get_sync_http_client()` is replaced by `lease_sync_http_client()`, which returns a `SyncClientLease`: hold the lease for as long as its `.client` is used, because the client is closed when the lease is dropped.
* **encryption:** single-tenant tenant_id defaults to "default", not a deployment UUID (LAB-4666) ([#321](https://github.com/cachekit-io/cachekit-py/issues/321))

### Features

* **backends:** server-side key registry for cross-process whole-function invalidation (LAB-651) ([#343](https://github.com/cachekit-io/cachekit-py/issues/343)) ([d918a19](https://github.com/cachekit-io/cachekit-py/commit/d918a1927e64f04f8f1b4f2a64302748a79c76a7))
* **build:** publish CPython 3.14 wheels (LAB-6297) ([#361](https://github.com/cachekit-io/cachekit-py/issues/361)) ([63fbe14](https://github.com/cachekit-io/cachekit-py/commit/63fbe14773890f94f09d860f4de0c349e817386f))
* **encryption:** warn once when CACHEKIT_MASTER_KEY auto-activates encryption (LAB-4642) ([#319](https://github.com/cachekit-io/cachekit-py/issues/319)) ([6c8b1da](https://github.com/cachekit-io/cachekit-py/commit/6c8b1daa135e554a6001ddf4de1c014437e54e55))


### Bug Fixes

* **backends:** scope each Redis operation to the calling tenant, not the first caller (LAB-4773) ([#329](https://github.com/cachekit-io/cachekit-py/issues/329)) ([0386d44](https://github.com/cachekit-io/cachekit-py/commit/0386d44b67d3ed4ce7d260e966d75644a0b8c5dd))
* **cache_handler:** evict on corrupt CK frame header, not just payload (LAB-4075) ([#307](https://github.com/cachekit-io/cachekit-py/issues/307)) ([ed799c1](https://github.com/cachekit-io/cachekit-py/commit/ed799c133db435a39e87d363474bd23f5ff5624a))
* **cachekitio:** drain lock POST/DELETE so a cancel cannot orphan a granted lock (LAB-3648) ([#345](https://github.com/cachekit-io/cachekit-py/issues/345)) ([288cb0e](https://github.com/cachekit-io/cachekit-py/commit/288cb0e23be51d018d288deccb468e2822fb0864))
* **cachekitio:** pin the hpack logger at INFO so DEBUG logs cannot expose the API key (LAB-5914) ([#351](https://github.com/cachekit-io/cachekit-py/issues/351)) ([3738339](https://github.com/cachekit-io/cachekit-py/commit/3738339dcc6d817bf8c4d25cf2231929904fa54b))
* **cachekitio:** reject API keys outside the RFC 6750 bearer-token charset (LAB-5943) ([#352](https://github.com/cachekit-io/cachekit-py/issues/352)) ([c9c9a0e](https://github.com/cachekit-io/cachekit-py/commit/c9c9a0e4a5f8a9bdb10f2dc792258ec0c0e876a3))
* **cachekitio:** reject reserved key segments client-side (LAB-2880) ([#364](https://github.com/cachekit-io/cachekit-py/issues/364)) ([44b36f1](https://github.com/cachekit-io/cachekit-py/commit/44b36f1eb943c8e9741233727dd58d1eaf4c024d))
* **config:** presets apply the canonical default TTLs; drop CACHEKIT_DEFAULT_TTL (LAB-4641) ([#318](https://github.com/cachekit-io/cachekit-py/issues/318)) ([f838c60](https://github.com/cachekit-io/cachekit-py/commit/f838c60a0861710e13a50ccd3d7d0fbcb00b5bf3))
* **config:** redact inputs from backend config ValidationErrors (LAB-5038) ([#334](https://github.com/cachekit-io/cachekit-py/issues/334)) ([c949454](https://github.com/cachekit-io/cachekit-py/commit/c94945466fe0ff81a3863f2f3d8718fb93d1fc74))
* **decorators:** [@cache](https://github.com/cache).io accepts api_key= and rejects backend= (LAB-4643) ([#320](https://github.com/cachekit-io/cachekit-py/issues/320)) ([4d36167](https://github.com/cachekit-io/cachekit-py/commit/4d3616759cdf491ef46f9e103b47fa043e217d18))
* **decorators:** accept l1_enabled on intent presets and keep config= L1 tuning (LAB-4828) ([#358](https://github.com/cachekit-io/cachekit-py/issues/358)) ([3f5c1e0](https://github.com/cachekit-io/cachekit-py/commit/3f5c1e05325c08c3da41eeedcdf1f635982d38bd))
* **decorators:** async miss-store records carry serializer/hit like sync (LAB-3755) ([#295](https://github.com/cachekit-io/cachekit-py/issues/295)) ([b733196](https://github.com/cachekit-io/cachekit-py/commit/b733196b3f918a436947daa4e86d5208ff021d9c))
* **decorators:** configure the live circuit breaker from [@cache](https://github.com/cache)(circuit_breaker=...) (LAB-5340) ([#340](https://github.com/cachekit-io/cachekit-py/issues/340)) ([a20cc69](https://github.com/cachekit-io/cachekit-py/commit/a20cc69b6fe2e4fc20d3d9c0e283b8a10445a79b))
* **decorators:** invalidate_cache resolves the same key the write path wrote (LAB-4387) ([#312](https://github.com/cachekit-io/cachekit-py/issues/312)) ([bebfc1d](https://github.com/cachekit-io/cachekit-py/commit/bebfc1dc9a4a84e1d538fa936122d7c0a7344009))
* **decorators:** keep a key re-recorded during whole-function invalidation (LAB-5774) ([#348](https://github.com/cachekit-io/cachekit-py/issues/348)) ([c1b125b](https://github.com/cachekit-io/cachekit-py/commit/c1b125bd31c1c487a9b14a1baf5a85e4e191bba9))
* **decorators:** keep L2 decrypt and integrity failures out of circuit-breaker accounting (LAB-5865) ([1b30f43](https://github.com/cachekit-io/cachekit-py/commit/1b30f43ff124bf995e2c827eea365a503423e4d7))
* **decorators:** raise TypeError for an unsupported tenant id on sync as on async (LAB-5713) ([6612f39](https://github.com/cachekit-io/cachekit-py/commit/6612f39228eea519a2c6dcc9cccf91b09067100e))
* **decorators:** refuse encryption with backend=None — L1-only held plaintext (LAB-4665) ([#322](https://github.com/cachekit-io/cachekit-py/issues/322)) ([f5340f6](https://github.com/cachekit-io/cachekit-py/commit/f5340f65b40ff11ca8a918fa0d753bc58eee81f4))
* **encryption:** classify a non-string original_type header as corruption, not tamper (LAB-4350) ([#310](https://github.com/cachekit-io/cachekit-py/issues/310)) ([2403e7e](https://github.com/cachekit-io/cachekit-py/commit/2403e7ee437e6059c20469ca7237e0c0e2e22fbb))
* **encryption:** single-tenant tenant_id defaults to "default", not a deployment UUID (LAB-4666) ([#321](https://github.com/cachekit-io/cachekit-py/issues/321)) ([c5da48a](https://github.com/cachekit-io/cachekit-py/commit/c5da48a702840698546bcc1e369c1c475c7dcfa2))
* **encryption:** surface keyring config faults as KeyringConfigurationError (LAB-4818) ([93cafd3](https://github.com/cachekit-io/cachekit-py/commit/93cafd34c362b2cdf8c0d7656158e1ffad18178f))
* **intent:** .secure rejects integrity_checking=False on both paths (LAB-3970) ([#359](https://github.com/cachekit-io/cachekit-py/issues/359)) ([4f25185](https://github.com/cachekit-io/cachekit-py/commit/4f25185021db2fc9dd7f9c6707236221fb1dffd3))
* **interop:** key str-subclass segments by their exact str value (LAB-6196) ([#360](https://github.com/cachekit-io/cachekit-py/issues/360)) ([d067787](https://github.com/cachekit-io/cachekit-py/commit/d067787c200f3b650fc571883047c46970a9d405))
* **interop:** reject reserved namespaces ns and nsapi (LAB-5876) ([#350](https://github.com/cachekit-io/cachekit-py/issues/350)) ([6ba98a6](https://github.com/cachekit-io/cachekit-py/commit/6ba98a692e422cd19fa29fda51841ee8997547c7))
* **keys:** put the real serializer identity in the cache key (LAB-4351) ([#311](https://github.com/cachekit-io/cachekit-py/issues/311)) ([ee65250](https://github.com/cachekit-io/cachekit-py/commit/ee65250b9d9f2d8842eb760c0197190bd0b5b0a0))
* **l1:** restart the background cleanup thread in forked children (LAB-4772) ([#328](https://github.com/cachekit-io/cachekit-py/issues/328)) ([593c194](https://github.com/cachekit-io/cachekit-py/commit/593c194ac718733fc719bad70e71f904abf41ce8))
* **metrics:** drain queued records before batched worker exits (LAB-6351) ([#365](https://github.com/cachekit-io/cachekit-py/issues/365)) ([385229b](https://github.com/cachekit-io/cachekit-py/commit/385229ba7a99519be5263d1cfa2b488dde533ec7))
* **metrics:** record each cache operation once in cache_operations_total (LAB-3761) ([#346](https://github.com/cachekit-io/cachekit-py/issues/346)) ([d317494](https://github.com/cachekit-io/cachekit-py/commit/d317494586dc2e89e709d62ba96d075086e12e90))
* **metrics:** share Prometheus metric objects across collectors (LAB-6355) ([#366](https://github.com/cachekit-io/cachekit-py/issues/366)) ([e41c868](https://github.com/cachekit-io/cachekit-py/commit/e41c8681c30de4262c092ec8a19a25415b1b49dd))
* **redis:** classify ClusterDownError as TRANSIENT (LAB-5327) ([#339](https://github.com/cachekit-io/cachekit-py/issues/339)) ([e93b693](https://github.com/cachekit-io/cachekit-py/commit/e93b693ef6bb93fd0db8b4167c66ad0223bb13db))
* **redis:** classify TryAgainError transient, InvalidResponse/LockError permanent (LAB-5353) ([#344](https://github.com/cachekit-io/cachekit-py/issues/344)) ([fb9baa6](https://github.com/cachekit-io/cachekit-py/commit/fb9baa6c96f72326eec778f78c4602d9aebc4397))
* **redis:** release a lock won after acquire_lock cancellation (LAB-3606) ([#293](https://github.com/cachekit-io/cachekit-py/issues/293)) ([4cfdc63](https://github.com/cachekit-io/cachekit-py/commit/4cfdc63a67991f117d75275feb57912ab861b4b7))
* **reliability:** circuit breaker recovers from OPEN on the decorator path (LAB-5326) ([#341](https://github.com/cachekit-io/cachekit-py/issues/341)) ([9182092](https://github.com/cachekit-io/cachekit-py/commit/918209277f8155e89cdaef9e925f063b85506c68))
* **serializers:** integrity-off AutoSerializer refuses envelope-shaped values at write (LAB-6401) ([#377](https://github.com/cachekit-io/cachekit-py/issues/377)) ([ea1a039](https://github.com/cachekit-io/cachekit-py/commit/ea1a039c60a87995d97c2c01c50c859f823ed52e))
* **serializers:** refuse verified envelopes on integrity-off StandardSerializer reads (LAB-4329) ([#379](https://github.com/cachekit-io/cachekit-py/issues/379)) ([9502662](https://github.com/cachekit-io/cachekit-py/commit/950266251ab5bdb4e1d22740b9f65376f8722221))
* **serializers:** settle the envelope format by agreement, not by a winner (LAB-2736) ([#309](https://github.com/cachekit-io/cachekit-py/issues/309)) ([165c9b5](https://github.com/cachekit-io/cachekit-py/commit/165c9b5764836ec677c3130bef997a5f37ec308e))
* **serializers:** treat an entry with no serializer name as a mismatch (LAB-4432) ([#373](https://github.com/cachekit-io/cachekit-py/issues/373)) ([b3869a7](https://github.com/cachekit-io/cachekit-py/commit/b3869a7dd10af049e86dc870a7176ae09220f6a8))


### Code Refactoring

* **config:** remove six CachekitConfig knobs nothing reads (LAB-4740) ([#324](https://github.com/cachekit-io/cachekit-py/issues/324)) ([27e1f95](https://github.com/cachekit-io/cachekit-py/commit/27e1f95dc727e1b2c03ebed8c4dfd42f7caa1ad2))
* **decorators:** remove dead correlation-ID surface (LAB-4733) ([#323](https://github.com/cachekit-io/cachekit-py/issues/323)) ([841dba6](https://github.com/cachekit-io/cachekit-py/commit/841dba64bd1e0fd679296a554bdef993bb583623))
* **logging:** remove circuit_breaker_state_change, set_correlation_id and JsonFormatter (LAB-4638) ([#317](https://github.com/cachekit-io/cachekit-py/issues/317)) ([0a71361](https://github.com/cachekit-io/cachekit-py/commit/0a71361593a44f1df9ba7f7d14f73a1cf0795022))
* **reliability:** remove create_decorator_config family (LAB-4637) ([#338](https://github.com/cachekit-io/cachekit-py/issues/338)) ([4214448](https://github.com/cachekit-io/cachekit-py/commit/4214448c6b85ebd4362085370c7c9801b181fe5b))
* **reliability:** rename create_optimized_decorator_config and fast_hash (LAB-4619) ([#315](https://github.com/cachekit-io/cachekit-py/issues/315)) ([8d49e38](https://github.com/cachekit-io/cachekit-py/commit/8d49e38752b2c5e1a2c552b18b28f1f2d8eb4cd2))

## [0.19.0](https://github.com/cachekit-io/cachekit-py/compare/v0.18.0...v0.19.0) (2026-09-22)


### ⚠ BREAKING CHANGES

* **logging:** remove dead compat surface and Redis branding from StructuredLogger (LAB-4621) ([#316](https://github.com/cachekit-io/cachekit-py/issues/316))
* **logging:** `cachekit.logging.UltraOptimizedStructuredLogger` is now `StructuredLogger`; the `cachekit.logging.StructuredRedisLogger` alias is removed; `cachekit.monitoring.pool_monitor.OptimizedPoolMonitor` is now `PoolMonitor`. No deprecation aliases are provided. `get_structured_logger()` is unchanged and remains the supported entry point.
* **logging:** UltraOptimizedStructuredLogger.__init__ no longer accepts mask_sensitive; get_structured_logger() no longer accepts mask_sensitive and now keys _logger_instances on name alone; mask_sensitive_patterns is removed; ProfileConfig.mask_sensitive_data and ProfileConfig.lazy_pii_masking are removed. All were read by nothing and toggled no behavior. Constructors/callers passing them now raise TypeError instead of silently no-op'ing. Same removal shape as L1CacheConfig.namespace_index in v0.18.0 and L1CacheConfig.invalidation_enabled in v0.16.0 (LAB-520).

### Features

* **backend:** bound L1 backfill by the server's remaining freshness (LAB-557) ([#268](https://github.com/cachekit-io/cachekit-py/issues/268)) ([7bd5abf](https://github.com/cachekit-io/cachekit-py/commit/7bd5abf4ba838600b7ae333715a3575dc587143e))
* **concurrency:** free-threaded CPython support — memory-ordering fixes, gil_used=false, CI lane (LAB-511) ([#265](https://github.com/cachekit-io/cachekit-py/issues/265)) ([bda770b](https://github.com/cachekit-io/cachekit-py/commit/bda770bce822d9a6eff98e555c5f6fd92e509a9c))


### Bug Fixes

* **ci:** fail loudly on attestation lookup failure; decide the codecov pair (LAB-2528) ([#270](https://github.com/cachekit-io/cachekit-py/issues/270)) ([2a8b941](https://github.com/cachekit-io/cachekit-py/commit/2a8b941043e8bc3d9a143428495e13226aed4901))
* **ci:** make the Atheris fuzz job capable of failing + repair its dead targets (LAB-1140) ([#269](https://github.com/cachekit-io/cachekit-py/issues/269)) ([6ab0c28](https://github.com/cachekit-io/cachekit-py/commit/6ab0c289f8fe1e8891c30b94faed7a3501809e16))
* **decorators:** async get hits record serializer/size/hit like the sync path (LAB-3765) ([#297](https://github.com/cachekit-io/cachekit-py/issues/297)) ([9b96fd2](https://github.com/cachekit-io/cachekit-py/commit/9b96fd2b90364bd36ef3268bca6ff4df2daafe40))
* **decorators:** async lock double-check L2 hits record get telemetry (LAB-3769) ([#303](https://github.com/cachekit-io/cachekit-py/issues/303)) ([683b1c7](https://github.com/cachekit-io/cachekit-py/commit/683b1c7cc178948c922683551ae41e6c77beef24))
* **decorators:** honour set_default_backend() when called after decoration (LAB-4457) ([#313](https://github.com/cachekit-io/cachekit-py/issues/313)) ([d20204c](https://github.com/cachekit-io/cachekit-py/commit/d20204c4f16270e75ffa69e601995bdcc51f700c))
* **file:** guard eviction unlink against a concurrent rename (LAB-2685) ([#285](https://github.com/cachekit-io/cachekit-py/issues/285)) ([e917a57](https://github.com/cachekit-io/cachekit-py/commit/e917a57c4e6065eb161da8011a26d6805d49c327))
* **file:** write every byte or fail; evict a payload that shrank under read (LAB-2682) ([#272](https://github.com/cachekit-io/cachekit-py/issues/272)) ([068adb2](https://github.com/cachekit-io/cachekit-py/commit/068adb276c2b1f552b527e4ba91fc2904cd75be5))
* **logging:** redact raw cache keys on all log paths (LAB-304) ([#264](https://github.com/cachekit-io/cachekit-py/issues/264)) ([81f97fb](https://github.com/cachekit-io/cachekit-py/commit/81f97fb76245e3924bf91b61996e1b4e7639f702))
* **logging:** sanitise error kwarg at the structured cache-operation sinks (LAB-3666) ([#301](https://github.com/cachekit-io/cachekit-py/issues/301)) ([d27ec29](https://github.com/cachekit-io/cachekit-py/commit/d27ec29e0dbdfdf64e253a6fb5665b4d30639869))
* **redis:** stop lock waiters pinning executor threads (LAB-3596) ([#290](https://github.com/cachekit-io/cachekit-py/issues/290)) ([ddbeb91](https://github.com/cachekit-io/cachekit-py/commit/ddbeb910a9de7932ed93ebbcad4c8435278831e2))
* **serializers:** bound forged-entry error echoes; retire columnar dead code (LAB-3131) ([#289](https://github.com/cachekit-io/cachekit-py/issues/289)) ([10a1049](https://github.com/cachekit-io/cachekit-py/commit/10a10498d406bce7b4fd8dff6cb2e88e80f9b0a2))
* **serializers:** bound untrusted msgpack decode depth and header allocation (LAB-2503) ([#276](https://github.com/cachekit-io/cachekit-py/issues/276)) ([f7c087d](https://github.com/cachekit-io/cachekit-py/commit/f7c087dfbd7972bd711f32054949c1b739e00146))
* **serializers:** fail closed on unverified DataFrame/Series envelopes (LAB-2736) ([#304](https://github.com/cachekit-io/cachekit-py/issues/304)) ([60da54f](https://github.com/cachekit-io/cachekit-py/commit/60da54fd614717735f831c27831ed4cfe758ea35))
* **serializers:** take the format from the envelope, not the header; drop the header-gated fall-through (LAB-2736) ([#308](https://github.com/cachekit-io/cachekit-py/issues/308)) ([69db1c5](https://github.com/cachekit-io/cachekit-py/commit/69db1c5ef768195471c0e971965c73e77d2da9cd))
* **serializers:** type ByteStorage.retrieve failures and collapse duplicated columnar decode (LAB-2736) ([#287](https://github.com/cachekit-io/cachekit-py/issues/287)) ([0aa78ca](https://github.com/cachekit-io/cachekit-py/commit/0aa78ca8dc0749492e6078cdcfe2330743bb202f))


### Performance Improvements

* **decorators:** backfill L1 on sync L2 hits; size stats by envelope length (LAB-348) ([#294](https://github.com/cachekit-io/cachekit-py/issues/294)) ([c019b26](https://github.com/cachekit-io/cachekit-py/commit/c019b2659eb964408facb6d7191b85a26177342a))


### Code Refactoring

* **logging:** remove dead compat surface and Redis branding from StructuredLogger (LAB-4621) ([#316](https://github.com/cachekit-io/cachekit-py/issues/316)) ([98d616e](https://github.com/cachekit-io/cachekit-py/commit/98d616e6e5f5aec79ba7fe285909f662e8722c00))
* **logging:** remove dead PII-masking knobs (LAB-3797) ([#300](https://github.com/cachekit-io/cachekit-py/issues/300)) ([705640b](https://github.com/cachekit-io/cachekit-py/commit/705640bde14b73c249ed6d8b30733eb46752a9a2))
* **logging:** rename UltraOptimizedStructuredLogger to StructuredLogger, OptimizedPoolMonitor to PoolMonitor (LAB-4617) ([#314](https://github.com/cachekit-io/cachekit-py/issues/314)) ([2f7c979](https://github.com/cachekit-io/cachekit-py/commit/2f7c9799d5f9aa46db4134febb6710b72c15d457))

## [0.18.0](https://github.com/cachekit-io/cachekit-py/compare/v0.17.1...v0.18.0) (2026-09-03)


### ⚠ BREAKING CHANGES

* L1CacheConfig.namespace_index is removed. The flag was read by nothing and toggled no behavior, but it shipped in v0.17.1 and docs/configuration.md documented a copy-pasteable L1CacheConfig(..., namespace_index=True) example — L1CacheConfig is a frozen dataclass, so constructors still passing it now raise TypeError instead of silently lying. L1Cache.invalidate_by_key(), .invalidate_by_namespace() and .invalidate_all() are removed with it; per-key L1Cache.invalidate() is unaffected. Same removal shape as L1CacheConfig.invalidation_enabled in v0.16.0 (LAB-520).

### Features

* **encryption:** keyring rotation — previous_master_keys + fingerprint selection (LAB-684) ([#261](https://github.com/cachekit-io/cachekit-py/issues/261)) ([e1b05ce](https://github.com/cachekit-io/cachekit-py/commit/e1b05ce1b5f30c63d86ab0cab6f4ddbc9af8cef6))


### Bug Fixes

* **cachekitio:** percent-encode cache key in request path (LAB-2846) ([#279](https://github.com/cachekit-io/cachekit-py/issues/279)) ([f000ba3](https://github.com/cachekit-io/cachekit-py/commit/f000ba340f84d435f04fd19ba453bb60385e9dd0))
* **fuzz:** commit per-target corpus seeds cargo-fuzz actually loads (LAB-1149) ([#263](https://github.com/cachekit-io/cachekit-py/issues/263)) ([1b85f56](https://github.com/cachekit-io/cachekit-py/commit/1b85f5605b532bf001d3756b86a9a11a3e1ba705))
* **l1:** delete dead backed-mode SWR machinery; docs stop claiming backed SWR (LAB-388) ([#256](https://github.com/cachekit-io/cachekit-py/issues/256)) ([878ad08](https://github.com/cachekit-io/cachekit-py/commit/878ad0860a340477257d2ac4f19f3f107f0789b4))


### Performance Improvements

* **file:** eliminate two full-payload copies on the non-mmap read path (LAB-770) ([#267](https://github.com/cachekit-io/cachekit-py/issues/267)) ([f7e236b](https://github.com/cachekit-io/cachekit-py/commit/f7e236b522010f0b18233eed91f3655629f128d0))


### Code Refactoring

* delete dead L1 namespace-index/bulk-invalidation machinery (LAB-1433) ([#258](https://github.com/cachekit-io/cachekit-py/issues/258)) ([2607faf](https://github.com/cachekit-io/cachekit-py/commit/2607fafd3d0dcd974e94788b7e5d46ee676701d4))

## [0.17.1](https://github.com/cachekit-io/cachekit-py/compare/v0.17.0...v0.17.1) (2026-07-29)


### Bug Fixes

* **fuzz:** fuzz the codec that ships — core 0.4.0, all 14 targets, fail loudly (LAB-1136) ([#251](https://github.com/cachekit-io/cachekit-py/issues/251)) ([511b1e5](https://github.com/cachekit-io/cachekit-py/commit/511b1e520dc84a6722c5903e519d407d1647f408))

## [0.17.0](https://github.com/cachekit-io/cachekit-py/compare/v0.16.0...v0.17.0) (2026-07-29)


### Features

* **envelope:** pick up cachekit-core 0.4.0 bin envelopes (LAB-900) ([#249](https://github.com/cachekit-io/cachekit-py/issues/249)) ([fa9ea36](https://github.com/cachekit-io/cachekit-py/commit/fa9ea36ce0b3d8e0bd15166d9207f87b9ebb91d9))


### Bug Fixes

* **serializers:** byte-aware Arrow batch sizing holds the memory bound on skewed frames (LAB-110) ([#244](https://github.com/cachekit-io/cachekit-py/issues/244)) ([e67db58](https://github.com/cachekit-io/cachekit-py/commit/e67db58c5c8e2d99bea6514b9066e76404466789))


### Performance Improvements

* **arrow:** stream serialize-to-backend writes via BufferWritableBackend (LAB-766) ([#247](https://github.com/cachekit-io/cachekit-py/issues/247)) ([539fde9](https://github.com/cachekit-io/cachekit-py/commit/539fde98c0f954efd03b5f25a36b676966789a2d))

## [0.16.0](https://github.com/cachekit-io/cachekit-py/compare/v0.15.0...v0.16.0) (2026-07-24)


### ⚠ BREAKING CHANGES

* L1CacheConfig.invalidation_enabled is removed. The flag was read by nothing and toggled no behavior; constructors passing it now raise TypeError instead of silently lying.

### Bug Fixes

* **security:** EncryptionWrapper.deserialize fails closed on plaintext-claiming input (LAB-271) ([#242](https://github.com/cachekit-io/cachekit-py/issues/242)) ([6fcb115](https://github.com/cachekit-io/cachekit-py/commit/6fcb115d19d924cd7676b371fdc2e2afd2186424))


### Code Refactoring

* remove unwired cross-instance invalidation package (LAB-520) ([#237](https://github.com/cachekit-io/cachekit-py/issues/237)) ([c56ac0a](https://github.com/cachekit-io/cachekit-py/commit/c56ac0a0987eb8f3e4925034765431d060794277))

## [0.15.0](https://github.com/cachekit-io/cachekit-py/compare/v0.14.0...v0.15.0) (2026-07-23)


### ⚠ BREAKING CHANGES

* the no-op `adaptive_timeout` decorator kwarg, the `TimeoutConfig` nested config, `DecoratorConfig.timeout`, and `ProfileConfig.adaptive_timeout` are removed; `CircuitBreaker.call()` and `.call_async()` are removed (use should_allow_request() + record_success() / record_failure()). All were non-functional or dead in production.

### Code Refactoring

* remove non-functional adaptive timeout, dead CircuitBreaker.call, unused tenacity (LAB-522) ([#239](https://github.com/cachekit-io/cachekit-py/issues/239)) ([5ade101](https://github.com/cachekit-io/cachekit-py/commit/5ade10126f590f4469d99874beea6ecc6fdfab68))

## [0.14.0](https://github.com/cachekit-io/cachekit-py/compare/v0.13.0...v0.14.0) (2026-07-22)


### Features

* **cache:** stale-while-revalidate for cache.io — client transport + decorator surface (LAB-381) ([#228](https://github.com/cachekit-io/cachekit-py/issues/228)) ([7841ff0](https://github.com/cachekit-io/cachekit-py/commit/7841ff0d26870399c7e0fe2ddd62922d4f458280))


### Bug Fixes

* **decorators:** bind session counters to function identity, not wrapper instance ([#233](https://github.com/cachekit-io/cachekit-py/issues/233)) ([83b7c92](https://github.com/cachekit-io/cachekit-py/commit/83b7c9298d07f55ed893b7d8bbac0b17a7da00c5))
* **swr:** LAB-381 panel fast-follow — contextvar propagation, CWE-532 redaction, orphan cut ([#235](https://github.com/cachekit-io/cachekit-py/issues/235)) ([9e276b6](https://github.com/cachekit-io/cachekit-py/commit/9e276b67f82742ad94f576321ae7bb7695214dfd))

## [0.13.0](https://github.com/cachekit-io/cachekit-py/compare/v0.12.0...v0.13.0) (2026-07-21)


### Features

* **interop:** opt-in interop/v1 mode — cross-SDK keys + plain-MessagePack values (LAB-245) ([#220](https://github.com/cachekit-io/cachekit-py/issues/220)) ([e77fa6d](https://github.com/cachekit-io/cachekit-py/commit/e77fa6dc80649d93e990b681ba977bcdb6a4f01a))
* **security:** tamper telemetry + fail-closed decrypt policy (LAB-108) ([#218](https://github.com/cachekit-io/cachekit-py/issues/218)) ([52d6a46](https://github.com/cachekit-io/cachekit-py/commit/52d6a465ed081e23ef162a59352b12df855f6c2c))


### Bug Fixes

* address coderabbit review — run async interop guard before L1 lookup ([#227](https://github.com/cachekit-io/cachekit-py/issues/227)) ([1ae680f](https://github.com/cachekit-io/cachekit-py/commit/1ae680fd87561c82f34b6f2b4088c9ec111fbec6))
* **security:** route async decorator L2 reads through get_cached_value_async (LAB-111) ([#216](https://github.com/cachekit-io/cachekit-py/issues/216)) ([7df5860](https://github.com/cachekit-io/cachekit-py/commit/7df586059d6190ca847a8b18c1d30dc0a20a5a5f)), closes [#159](https://github.com/cachekit-io/cachekit-py/issues/159)

## [0.12.0](https://github.com/cachekit-io/cachekit-py/compare/v0.11.1...v0.12.0) (2026-07-20)


### ⚠ BREAKING CHANGES

* **config:** CachekitConfig fields enable_compression, compression_level and max_chunk_size_mb were removed; constructing CachekitConfig with them now raises a ValidationError (their CACHEKIT_* env vars were already no-ops and remain ignored). max_value_size is now enforced: serialized envelopes larger than it (default 100MB, CACHEKIT_MAX_VALUE_SIZE) are no longer cached.

### Features

* checksum FFI binding + benchmark (cachekit-core[#13](https://github.com/cachekit-io/cachekit-py/issues/13) Phase 2) ([#212](https://github.com/cachekit-io/cachekit-py/issues/212)) ([9245c30](https://github.com/cachekit-io/cachekit-py/commit/9245c300ad8d1a510592f991d3de0b63bcdf9795))


### Bug Fixes

* **config:** enforce l1_max_size_mb + max_value_size, remove dead zlib/chunk knobs (LAB-109) ([#217](https://github.com/cachekit-io/cachekit-py/issues/217)) ([a5a347c](https://github.com/cachekit-io/cachekit-py/commit/a5a347c4334f017e88f366ee32a3b762a1946f93))
* **decorators:** L1-only mode (backend=None) honors L1CacheConfig SWR + max_size_mb (LAB-106) ([#219](https://github.com/cachekit-io/cachekit-py/issues/219)) ([bef4c05](https://github.com/cachekit-io/cachekit-py/commit/bef4c05bb3442361fe6ac166ebbd4ddd966a6b3e))
* **redis:** honour redis_url, fix zero-config DI crash, add finite socket timeouts (LAB-352) ([#224](https://github.com/cachekit-io/cachekit-py/issues/224)) ([e45106e](https://github.com/cachekit-io/cachekit-py/commit/e45106e0ffd832f01280b123f249692ed9a3c7db))
* **security:** fail closed on plaintext frames when encryption is enabled (LAB-241) ([#215](https://github.com/cachekit-io/cachekit-py/issues/215)) ([7e5be4a](https://github.com/cachekit-io/cachekit-py/commit/7e5be4aee64d1a24b9e7278e5c628e3115154e45))
* **serializers:** AutoSerializer sets compressed metadata from the actual ByteStorage codec ([#211](https://github.com/cachekit-io/cachekit-py/issues/211)) ([47f8520](https://github.com/cachekit-io/cachekit-py/commit/47f85205bc0ea60ec6df4bd9a1e2945887a390a5))


### Performance Improvements

* release the GIL during ByteStorage compress/hash (LAB-347) ([#223](https://github.com/cachekit-io/cachekit-py/issues/223)) ([269aecf](https://github.com/cachekit-io/cachekit-py/commit/269aecf6d6b3b8993b0f5b9aa1f5c1f527b578ff))

## [0.11.1](https://github.com/cachekit-io/cachekit-py/compare/v0.11.0...v0.11.1) (2026-06-26)


### Bug Fixes

* re-read settings when CACHEKIT_MASTER_KEY appears + correct missing-key env var name ([#200](https://github.com/cachekit-io/cachekit-py/issues/200)) ([12c9fff](https://github.com/cachekit-io/cachekit-py/commit/12c9fffc5ac9249640610050160b1fa03501960d))

## [0.11.0](https://github.com/cachekit-io/cachekit-py/compare/v0.10.1...v0.11.0) (2026-06-20)


### ⚠ BREAKING CHANGES

* orjson is no longer installed by `pip install cachekit`. To use the orjson serializer (serializer="orjson" or OrjsonSerializer), install `cachekit[json]`. Without it, get_serializer("orjson") raises an ImportError with an actionable install hint.

### Features

* make orjson an optional dependency (cachekit[json]) ([#196](https://github.com/cachekit-io/cachekit-py/issues/196)) ([4512a2a](https://github.com/cachekit-io/cachekit-py/commit/4512a2a19240a38a2dd4eabf401ef4cbd4722be4))


### Security

* bump msgpack floor to 1.2.1 (GHSA-6v7p-g79w-8964) ([#197](https://github.com/cachekit-io/cachekit-py/issues/197)) ([fc1bb80](https://github.com/cachekit-io/cachekit-py/commit/fc1bb80d6f3fb02854b8447eac4043e99769013c))

## [0.10.1](https://github.com/cachekit-io/cachekit-py/compare/v0.10.0...v0.10.1) (2026-06-19)


### Bug Fixes

* canonicalize the pythonic serializer alias to auto ([#192](https://github.com/cachekit-io/cachekit-py/issues/192)) ([666d09c](https://github.com/cachekit-io/cachekit-py/commit/666d09c760bda72857ad1d41b2db84e71c905574))
* checksum-protect numpy serialization without compression overhead ([#189](https://github.com/cachekit-io/cachekit-py/issues/189)) ([3b0565f](https://github.com/cachekit-io/cachekit-py/commit/3b0565fbeb858dd96ed94932e771d4b4a83e2d2b))
* return writable numpy/Series reads and surface DataFrame/Series corruption clearly ([#191](https://github.com/cachekit-io/cachekit-py/issues/191)) ([46a3c3c](https://github.com/cachekit-io/cachekit-py/commit/46a3c3cdbb564377b3957fe6f8b2aae753d6def7))

## [0.10.0](https://github.com/cachekit-io/cachekit-py/compare/v0.9.1...v0.10.0) (2026-06-18)


### Features

* zero-copy mmap read path for large plaintext Arrow on the File backend ([#171](https://github.com/cachekit-io/cachekit-py/issues/171)) ([#187](https://github.com/cachekit-io/cachekit-py/issues/187)) ([1105454](https://github.com/cachekit-io/cachekit-py/commit/1105454381b7d1def92cffb780b8490286876dbf))


### Performance Improvements

* unwrap returns a zero-copy memoryview instead of copying the payload ([#162](https://github.com/cachekit-io/cachekit-py/issues/162)) ([#184](https://github.com/cachekit-io/cachekit-py/issues/184)) ([0901732](https://github.com/cachekit-io/cachekit-py/commit/0901732098f8f712f06b9866915f1563068e4c21))

## [0.9.1](https://github.com/cachekit-io/cachekit-py/compare/v0.9.0...v0.9.1) (2026-06-15)


### Bug Fixes

* **cachekitio:** surface HTTP 413 as a clear permanent "value too large" error ([#182](https://github.com/cachekit-io/cachekit-py/issues/182)) ([d76d526](https://github.com/cachekit-io/cachekit-py/commit/d76d5263699cf892b20d0fdeb63964466fda9b55))
* **deps:** bump pyo3 to 0.29 to clear RUSTSEC-2026-0176 and -0177 ([#183](https://github.com/cachekit-io/cachekit-py/issues/183)) ([beffbfc](https://github.com/cachekit-io/cachekit-py/commit/beffbfc1326c233549590a7b0cafb09913fd3980))


### Security

* send lock_id via X-CacheKit-Lock-Id header, not query string ([#131](https://github.com/cachekit-io/cachekit-py/issues/131)) ([#179](https://github.com/cachekit-io/cachekit-py/issues/179)) ([4cb00df](https://github.com/cachekit-io/cachekit-py/commit/4cb00dfe06bdba95c27386c3195e5819b21ab2a9))

## [0.9.0](https://github.com/cachekit-io/cachekit-py/compare/v0.8.0...v0.9.0) (2026-06-11)


### Features

* drop Python 3.9 support, require &gt;=3.10 ([#148](https://github.com/cachekit-io/cachekit-py/issues/148)) ([1bb9953](https://github.com/cachekit-io/cachekit-py/commit/1bb9953c0c275b5859c75b64e3306f31169a23df))
* honor user serializer under encryption via cross_sdk_compatible marker ([#153](https://github.com/cachekit-io/cachekit-py/issues/153)) ([2ad219d](https://github.com/cachekit-io/cachekit-py/commit/2ad219d290e8df22c4898c6b31bbcb650c8bb959)), closes [#134](https://github.com/cachekit-io/cachekit-py/issues/134)
* support explicit per-function encryption opt-out (tri-state) ([#151](https://github.com/cachekit-io/cachekit-py/issues/151)) ([bf86c43](https://github.com/cachekit-io/cachekit-py/commit/bf86c4374bdc9dae2982dac676a0c2d939fe490d))


### Bug Fixes

* bound memory for large DataFrame/Arrow caching (was OOMing at real sizes) ([#152](https://github.com/cachekit-io/cachekit-py/issues/152)) ([ccd32c5](https://github.com/cachekit-io/cachekit-py/commit/ccd32c5e6ef7e55f76a15066f3b7ec93931f7fe5))
* evict poisoned L2 entry on corruption at the read API ([#177](https://github.com/cachekit-io/cachekit-py/issues/177)) ([3a538fa](https://github.com/cachekit-io/cachekit-py/commit/3a538fa9a9dc77a5de1343a162bba8737131210e)), closes [#159](https://github.com/cachekit-io/cachekit-py/issues/159)
* handle pandas nullable/extension dtypes in no-pyarrow DataFrame fallback ([#176](https://github.com/cachekit-io/cachekit-py/issues/176)) ([4de3608](https://github.com/cachekit-io/cachekit-py/commit/4de36084ec40ee925da8c9e8ee414af98d7349c4))
* harden cache-envelope framing and compression config resolution ([#172](https://github.com/cachekit-io/cachekit-py/issues/172)) ([d079f79](https://github.com/cachekit-io/cachekit-py/commit/d079f7931c4610b6110b7d4dc512f009835f5fb0))
* reject non-finite (NaN/inf) TTL to prevent immortal cache entries ([#174](https://github.com/cachekit-io/cachekit-py/issues/174)) ([d90958c](https://github.com/cachekit-io/cachekit-py/commit/d90958c9aa0059f1f01600201b1668fac5097e27))
* stop legacy RedisBackend corrupting binary payloads ([#173](https://github.com/cachekit-io/cachekit-py/issues/173)) ([82d0417](https://github.com/cachekit-io/cachekit-py/commit/82d0417e2b40a9cf9e805173f7b822a18219e8c9))

## [0.8.0](https://github.com/cachekit-io/cachekit-py/compare/v0.7.0...v0.8.0) (2026-05-31)


### Features

* auto-detect memcached and file backends from environment ([#139](https://github.com/cachekit-io/cachekit-py/issues/139)) ([3f69e92](https://github.com/cachekit-io/cachekit-py/commit/3f69e921cfb00e12c18a23ad847032156434739e))


### Bug Fixes

* pass bare cache key to LockableBackend.acquire_lock ([#135](https://github.com/cachekit-io/cachekit-py/issues/135)) ([4d880b7](https://github.com/cachekit-io/cachekit-py/commit/4d880b7d4d12468c9863f3b2b98133b3d2380d3a))

## [0.7.0](https://github.com/cachekit-io/cachekit-py/compare/v0.6.1...v0.7.0) (2026-05-28)


### Features

* add tuple preservation to AutoSerializer and 'pythonic' alias ([#121](https://github.com/cachekit-io/cachekit-py/issues/121)) ([4ab03d8](https://github.com/cachekit-io/cachekit-py/commit/4ab03d82011c60b89329686caa9e59bb7d11a659))


### Bug Fixes

* 5 issues from encrypted-payload E2E testing ([#127](https://github.com/cachekit-io/cachekit-py/issues/127)) ([b1aab22](https://github.com/cachekit-io/cachekit-py/commit/b1aab222416efbe7e50d38497528b98874766690))
* conform CachekitIOBackend.acquire_lock to LockableBackend protocol ([#130](https://github.com/cachekit-io/cachekit-py/issues/130)) ([835d20b](https://github.com/cachekit-io/cachekit-py/commit/835d20b98221ec69f6a7fdc83ccbe3853ca773ee))
* preserve Python types in L1-only mode, allow cache_clear() on async ([#117](https://github.com/cachekit-io/cachekit-py/issues/117)) ([1fc506b](https://github.com/cachekit-io/cachekit-py/commit/1fc506bf517cb98b7674e081096a588f7cccec59))

## [0.6.1](https://github.com/cachekit-io/cachekit-py/compare/v0.6.0...v0.6.1) (2026-05-16)


### Bug Fixes

* invalidate_cache() with no args now clears all entries ([#108](https://github.com/cachekit-io/cachekit-py/issues/108)) ([f0dca32](https://github.com/cachekit-io/cachekit-py/commit/f0dca326325391eb878cfe8459aac5d4cfe15fcf))

## [0.6.0](https://github.com/cachekit-io/cachekit-py/compare/v0.5.1...v0.6.0) (2026-04-28)


### Features

* add [@cache](https://github.com/cache).local() for in-process reference caching ([#96](https://github.com/cachekit-io/cachekit-py/issues/96)) ([e5759f5](https://github.com/cachekit-io/cachekit-py/commit/e5759f524e5bf79b4fe39c7c219dbe7139061377))


### Bug Fixes

* use local&gt; preset ref for private renovate-config repo ([#99](https://github.com/cachekit-io/cachekit-py/issues/99)) ([bc30e7e](https://github.com/cachekit-io/cachekit-py/commit/bc30e7eef1164e4b7c935fbd4846e60538fb56d5))

## [0.5.1](https://github.com/cachekit-io/cachekit-py/compare/v0.5.0...v0.5.1) (2026-03-28)


### Bug Fixes

* fall back to CACHEKIT_MASTER_KEY env var in cache.secure decorator ([#79](https://github.com/cachekit-io/cachekit-py/issues/79)) ([7275e70](https://github.com/cachekit-io/cachekit-py/commit/7275e70f3face381270d41902f199ebc1690a1bf))

## [0.5.0](https://github.com/cachekit-io/cachekit-py/compare/v0.4.1...v0.5.0) (2026-03-27)


### Features

* add Memcached backend with pymemcache HashClient ([#67](https://github.com/cachekit-io/cachekit-py/issues/67)) ([a06e88a](https://github.com/cachekit-io/cachekit-py/commit/a06e88ad6fdd38b7e5ec11b93572da94e623a59d))

## [0.4.1](https://github.com/cachekit-io/cachekit-py/compare/v0.4.0...v0.4.1) (2026-03-23)


### Bug Fixes

* default L1-Status header for standalone CachekitIO usage ([#64](https://github.com/cachekit-io/cachekit-py/issues/64)) ([1eed9e4](https://github.com/cachekit-io/cachekit-py/commit/1eed9e4988eca248ae26e0061334fc0900bf5078))

## [0.4.0](https://github.com/cachekit-io/cachekit-py/compare/v0.3.1...v0.4.0) (2026-03-17)


### Features

* add CachekitIO SaaS backend with SSRF protection ([#60](https://github.com/cachekit-io/cachekit-py/issues/60)) ([472623e](https://github.com/cachekit-io/cachekit-py/commit/472623eed699e91eb1bfd1fc6356a76e2bc8605c))

## [0.3.1](https://github.com/cachekit-io/cachekit-py/compare/v0.3.0...v0.3.1) (2026-02-22)


### Bug Fixes

* async cache_clear() TypeError + nested numpy serialization ([#54](https://github.com/cachekit-io/cachekit-py/issues/54)) ([5a9c8ca](https://github.com/cachekit-io/cachekit-py/commit/5a9c8ca2f32bf56a6d222fba40fe99d0ebd3ebaf)), closes [#50](https://github.com/cachekit-io/cachekit-py/issues/50)
* lazy-load ArrowSerializer to avoid ImportError without pyarrow ([#44](https://github.com/cachekit-io/cachekit-py/issues/44)) ([065eb23](https://github.com/cachekit-io/cachekit-py/commit/065eb23a96957e01aa12b5b7f0bb4e8b42962467))

## [0.3.0](https://github.com/cachekit-io/cachekit-py/compare/v0.2.3...v0.3.0) (2025-12-18)


### Features

* extend key generator with Path, UUID, Decimal, Enum, datetime, and constrained numpy support ([#38](https://github.com/cachekit-io/cachekit-py/issues/38)) ([78e025a](https://github.com/cachekit-io/cachekit-py/commit/78e025a58658a89bac02634358422336ab5c3f2b))

## [0.2.3](https://github.com/cachekit-io/cachekit-py/compare/v0.2.2...v0.2.3) (2025-12-18)


### Bug Fixes

* downgrade to edition 2021 and MSRV 1.80 for stable Rust compatibility ([#32](https://github.com/cachekit-io/cachekit-py/issues/32)) ([9b13722](https://github.com/cachekit-io/cachekit-py/commit/9b137222f151208809d949e3e82757d8168bfc33))
* use AliasChoices for REDIS_URL env var fallback ([#35](https://github.com/cachekit-io/cachekit-py/issues/35)) ([274a925](https://github.com/cachekit-io/cachekit-py/commit/274a925848c4e4afd1c5b9cf02a87740e0b165da))

## [0.2.2](https://github.com/cachekit-io/cachekit-py/compare/v0.2.1...v0.2.2) (2025-12-18)


### Bug Fixes

* fail-fast import guard for ArrowSerializer when pyarrow missing ([#29](https://github.com/cachekit-io/cachekit-py/issues/29)) ([e6ab19e](https://github.com/cachekit-io/cachekit-py/commit/e6ab19ef63f8666d7f3726093ab40989533ddb93))

## [0.2.1](https://github.com/cachekit-io/cachekit-py/compare/v0.2.0...v0.2.1) (2025-12-17)


### Bug Fixes

* resolve async implementation bugs and race conditions ([#26](https://github.com/cachekit-io/cachekit-py/issues/26)) ([f75477a](https://github.com/cachekit-io/cachekit-py/commit/f75477ae16b651a1141649023b6592876ba7f120))

## [0.2.0](https://github.com/cachekit-io/cachekit-py/compare/v0.1.0...v0.2.0) (2025-12-16)


### Features

* add FileBackend for filesystem-based caching ([#18](https://github.com/cachekit-io/cachekit-py/issues/18)) ([e73b865](https://github.com/cachekit-io/cachekit-py/commit/e73b86567ea7f0a1cdaa87203aa5d16e5cc87778))

## 0.1.0 (2025-12-11)


### Features

* initial cachekit v0.1.0-alpha oss release ([a0800c3](https://github.com/cachekit-io/cachekit-py/commit/a0800c3869e29a9d3a3fd553ac32be3b6621e434))


### Bug Fixes

* backend=None uses L1 (in-memory) cache which works everywhere. ([7ce81e2](https://github.com/cachekit-io/cachekit-py/commit/7ce81e21d667cf47f935884fdd65adafa39581ba))
* L1-only mode (backend=None) should not attempt Redis connection ([0898986](https://github.com/cachekit-io/cachekit-py/commit/089898659d026a6b15fd8e09e05f6ef77f5e8e66))

## Changelog

All notable changes to this project will be documented in this file.

The format is based on [Keep a Changelog](https://keepachangelog.com/en/1.0.0/),
and this project adheres to [Semantic Versioning](https://semver.org/spec/v2.0.0.html).
