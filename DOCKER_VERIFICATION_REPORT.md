# PART 6 — Milestone 1: Docker Verification Report

- **Date**: 2026-12-06 (IST)
- **Host**: Windows 11 (`x86_64`), PowerShell 5.1, non-elevated standard user
- **Overall Docker Verification Status**: **BLOCKED (`DOCKER_OFFLINE` / Host Elevation & WSL2 Kernel Absent)**

---

## 1. Environment & Prerequisite Inspection

| Check | Command | Observed Output | Status |
| --- | --- | --- | --- |
| Docker CLI | `docker --version` | `Docker version 29.7.2, build a7dcaa6` | **PASS** (CLI present) |
| Docker Compose CLI | `docker compose version` | `Docker Compose version v5.3.1` | **PASS** (CLI present) |
| Docker Desktop Service | `Get-Service *docker*` | `com.docker.service` — `Status: Stopped`, `StartType: Manual` | **BLOCKED** |
| Service Start Attempt | `Start-Service com.docker.service` | `Cannot open com.docker.service service on computer '.'` (non-elevated session; user not in `Administrators` or `docker-users`) | **BLOCKED** |
| Docker Daemon Socket | `docker info` | `failed to connect to the docker API at npipe:////./pipe/dockerDesktopLinuxEngine: The system cannot find the file specified` | **BLOCKED** |
| WSL2 Subsystem | `wsl --status; wsl -l -v` | `The WSL 2 kernel file is not found.` / `Windows Subsystem for Linux has no installed distributions.` | **BLOCKED** |
| Disk Space | `Get-PSDrive -PSProvider FileSystem` | `C:` `39.13 GB` free (`197.08 GB` used); `D:` `34.20 GB` free (`112.28 GB` used) | **PASS** |
| Local PostgreSQL 18 | `Get-CimInstance Win32_Service -Filter "Name='postgresql-x64-18'"` | `Running` (`C:\Program Files\PostgreSQL\18\bin\pg_ctl.exe`, `initdb.exe`, `psql.exe`, `pg_dump.exe`, `pg_restore.exe` present) | **PASS** (Native PG18 available) |
| Local Redis | `Get-Command redis-server, redis-cli, memurai` | Not installed; no Redis daemon listening on `6379` | **BLOCKED** (Requires Docker or admin MSI install) |

---

## 2. Exact Blocker Summary

1. **Docker Daemon Unreachable (`DOCKER_OFFLINE`)**: `com.docker.service` is stopped and requires host Administrator elevation to start; additionally, WSL2 has no Linux distribution and reports a missing WSL2 kernel file (`wsl --update` required by an administrator).
2. **Impact**:
   - Container builds (`docker build` for `backend/Dockerfile` and `web/Dockerfile`) are **`BLOCKED`**.
   - `docker compose --profile app up` (including `redis:7-alpine`) and Docker-based `supabase start` (including `pg_cron`, `pg_net`, GoTrue, Studio, Supavisor) are **`BLOCKED`**.
3. **Authorized Alternative Environment Activated**:
   - An **isolated, user-owned PostgreSQL 18.0 server** was initialized via `initdb.exe` in scratch storage and started on `127.0.0.1:54322` (separate from the host's port `5432` service), allowing real SQLAlchemy + `asyncpg` + RLS + trigger + concurrency + backup/restore verification in Milestones 1–8.
   - Redis remains **`BLOCKED`** and is never substituted with mocks when reporting live Redis tests.
