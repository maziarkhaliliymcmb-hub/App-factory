# R2-G — Strict JSON Payload Contract

**Status:** Implemented and exact-head CI validated in PR #11 (Unit: 106 passed; PostgreSQL concurrency: 7 passed). No merge or runtime activation.

## Objective

Make Task, Inbox, Outbox, and Message Broker payload hashing and persistence use one strict, deterministic JSON contract. Reject Python values that JSON storage layers may coerce, serialize inconsistently, or reject differently across SQLite and PostgreSQL.

## Accepted value domain

The root payload/result must be a JSON object. Recursively accepted values are:
- Objects with string keys only
- Arrays (Python lists)
- Strings representable as valid UTF-8
- Finite floating-point numbers and integers
- Booleans and null

The validator rejects NaN, positive/negative infinity, non-string object keys (including nested keys), tuples, sets, bytes, custom objects, circular references, invalid surrogate strings, PostgreSQL-incompatible U+0000 NUL characters, and unsupported Python container/scalar types. Values are rejected rather than silently coerced.

## Enforcement points

- canonical_payload_hash() validates the complete object graph before hashing and serializes with allow_nan=False, sorted keys, compact separators, and UTF-8 encoding.
- enqueue_task() validates before persistence or idempotency lookup, so generic Tasks and all adapters that enqueue through it share the contract.
- finish_task() validates non-null result objects before any Task state mutation.
- Inbox and Outbox idempotency digests use canonical_payload_hash() over their full routing/content envelopes, so nested payloads are validated before a record is inserted.
- MessageEnvelope validates its payload at construction; publish then passes through the same Task Engine boundary.

## Compatibility and semantics

No coercion or schema migration is performed. Previously accepted Python-only values are now rejected at API boundaries. JSON-compatible values retain their existing canonical hash behavior. None remains valid only as a nested JSON null; a Task payload and a non-null Task result must be objects.

## Validation

The feature tests cover:
- Non-finite floats, nested non-string keys, tuples, sets, bytes, custom objects, circular references, and NUL strings/keys.
- Rejection before Task persistence and before completion state mutation.
- Inbox and Outbox nested payload rejection before records are persisted.
- Message Envelope rejection before publication, including PostgreSQL-incompatible NUL strings.
- Existing Task Engine, Worker Runtime, Message Broker, Inbox/Outbox, DAG, migration, repository-contract, and PostgreSQL concurrency suites.

## Exact-head CI evidence

- Final head: `82cc8b4f1baa2b5376e3c98a83d344c0d5d92eab`.
- Push run [47056363881](https://github.com/maziarkhaliliymcmb-hub/App-factory/actions/runs/47056363881): PASS; Unit 106 passed and PostgreSQL concurrency 7 passed.
- Pull Request run [47056372142](https://github.com/maziarkhaliliymcmb-hub/App-factory/actions/runs/47056372142): PASS; Unit 106 passed and PostgreSQL concurrency 7 passed.
- SQLite migration, repository contract validation, and PostgreSQL 16 migration upgrade passed.

## Safety boundary

This is data-contract hardening only. It does not add a dispatcher, worker, scheduler, network listener, external provider, Effect Gateway, remote authentication, or side-effecting handler. PR #11 is stacked on PR #10 and must not be merged independently to main.