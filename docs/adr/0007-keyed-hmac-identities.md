# ADR-0007: Keyed HMAC-SHA256 Consortium Identities (OPRF Upgrade Path)

- **Status:** Accepted
- **Date:** 2026-12-04
- **Deciders:** Amiya Chowdhury

## Context

In PRAHARI's DPIP-style consortium hub, participating banks must match beneficiary identifiers (mobile numbers, VPAs, account references, devices) across institutions without exchanging raw customer PII. However, Indian mobile numbers have a small space (~4 × 10⁹ valid `[6-9]\d{9}` numbers), so plain SHA-256 hashes can be reversed in minutes via brute-force dictionary attacks.

## Decision

Compute consortium identifiers (`net_id`) as **keyed HMAC-SHA256** digests (`HMAC_SHA256(consortium_key[kid], "<ID_TYPE>:<normalised>")`) with a key ID (`key_id`) stored alongside for rotation, separate from bank-local blind indexes (`blind_index_key`). Normalisation rules (E.164 `+91` mobiles, lowercased VPAs, `IFSC:account` preserving leading zeros) are shared across all banks.

## Alternatives Considered

- **Unsalted or plain SHA-256:** Rejected because mobile numbers are trivially enumerable.
- **Oblivious Pseudorandom Function (OPRF / PSI) in Layer 1:** Deferred to Layer 4 because it adds cryptographic protocol round-trips that are unnecessary while simulating the hub in a single backend; the `ConsortiumHasher` port boundary preserves a clean upgrade path.

## Consequences

- **Positive:** Prevents offline dictionary attacks against leaked consortium tables while remaining deterministic and sub-millisecond on the scoring critical path.
- **Negative / Trade-offs:** In Layer 1, the hub configuration holds the consortium HMAC key; banks trust the hub not to invert hashes.
- **Follow-up / Revisit Trigger:** Layer 4 security hardening replaces local hashing with an OPRF-based protocol so neither the hub nor peer banks hold a single shared inversion secret.
