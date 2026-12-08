# PRAHARI Architecture Overview

PRAHARI uses a **hexagonal modular monolith backend** (`backend/`), an **optional in-process AI/ML engine** (`ai/`), a **Next.js 15 BFF + analyst console** (`web/`), and **PostgreSQL with forced Row-Level Security + Redis** (`supabase/`, `docker-compose.yml`).

- **Canonical Full Architecture & Mermaid Diagrams**: See [FINAL_SYSTEM_ARCHITECTURE.md](FINAL_SYSTEM_ARCHITECTURE.md) and `docs/architecture/*.mmd`.
- **Product Boundaries & Non-Claims**: See [PRODUCT_SCOPE.md](PRODUCT_SCOPE.md), [SYSTEM_CAPABILITIES.md](SYSTEM_CAPABILITIES.md), and [SYSTEM_LIMITATIONS.md](SYSTEM_LIMITATIONS.md).
- **Integration Choices**: See [INTEGRATION_DECISIONS.md](INTEGRATION_DECISIONS.md).
