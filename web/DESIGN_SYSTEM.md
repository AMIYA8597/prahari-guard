# PRAHARI Design System (`web/DESIGN_SYSTEM.md`)

> **UI Milestone 1 Deliverable** | Financial Intelligence Operations Design Language.

---

## 1. Design Thesis

PRAHARI is a regulated financial-risk operations console designed around five principles:
**Trust. Precision. Intelligence. Control. Evidence.**

- No generic neon-purple AI gradients or decorative dark-mode clutter.
- High-contrast light operational default (`#F8FAFC` slate canvas, `#FFFFFF` elevated surfaces, `#0F172A` deep navy primary ink, `#0B2545` midnight navy brand chrome, `#0D9488` / `#0F766E` muted teal secondary, `#0284C7` controlled cyan accent) paired with an accessible dark navy theme (`#07111F` canvas, `#0D1B2A` surface, `#E2E8F0` ink).
- Every risk or status signal pairs colour with explicit readable labels, borders, and icons so colour is never the sole indicator (WCAG 2.2 AA).

---

## 2. Colour Tokens

| Token | Light Mode | Dark Mode | Usage |
| --- | --- | --- | --- |
| `--bg-canvas` | `#F8FAFC` | `#07111F` | Application page canvas |
| `--bg-surface` | `#FFFFFF` | `#0D1B2A` | Cards, panels, tables, drawers |
| `--bg-subtle` | `#F1F5F9` | `#13263B` | Secondary table headers, muted wells |
| `--border-default` | `#CBD5E1` | `#1E3A5F` | Card & table hairline borders |
| `--ink-primary` | `#0F172A` | `#F1F5F9` | Primary headings & financial amounts |
| `--ink-secondary` | `#334155` | `#CBD5E1` | Body text & descriptions |
| `--ink-muted` | `#64748B` | `#94A3B8` | Metadata, timestamps, secondary labels |
| `--brand-navy` | `#0B2545` | `#1D4ED8` | Primary CTA, active nav highlight |
| `--brand-teal` | `#0F766E` | `#14B8A6` | Secondary intelligence accent |
| `--brand-cyan` | `#0369A1` | `#38BDF8` | Graph active focus, accessible link colour |

### Semantic Risk Scale (Consistent Across All Modules)
| Band | Foreground | Background | Border | Label |
| --- | --- | --- | --- | --- |
| `LOW` | `#15803D` | `#DCFCE7` | `#86EFAC` | Low Risk |
| `GUARDED` | `#0F766E` | `#CCFBF1` | `#5EEAD4` | Guarded |
| `MEDIUM` | `#B45309` | `#FEF3C7` | `#FCD34D` | Medium Risk |
| `HIGH` | `#C2410C` | `#FFEDD5` | `#FDBA74` | High Risk |
| `CRITICAL` | `#B91C1C` | `#FEE2E2` | `#FCA5A5` | Critical Risk |
| `UNKNOWN` / `UNAVAILABLE` / `STALE` | `#475569` | `#F1F5F9` | `#CBD5E1` | Unavailable / Stale |

> **Rule:** Never render `UNKNOWN`, `UNAVAILABLE`, or `STALE` assessments as `LOW` risk.

---

## 3. Typography & Numeric Precision

- **Primary Sans:** `Inter` (`--font-sans`) with tabular figures (`tabular-nums`) for all currency amounts, scores, counts, and timestamps.
- **Monospace:** `JetBrains Mono` (`--font-mono`) for UUIDs, transaction RRNs, `EV:<KIND>:<id>` evidence references, pseudonymous `net_id` digests, and SHA-256 audit hashes.
- **Money Formatting:** All backend amounts are integer **paise** (`bigint`). Format strictly at the UI edge using Indian digit grouping (`en-IN`, e.g., `₹4,80,000.00`).
- **Timezones:** Store/transport UTC RFC 3339; display clearly in IST (`Asia/Kolkata`) with explicit timezone label (`IST`) and relative deadline countdowns where applicable.

---

## 4. Spacing, Density & Responsive Breakpoints

| Breakpoint | Width | Layout Adaptation |
| --- | --- | --- |
| Small Phone | `360px` | Single-column stacked cards; navigation drawer; card list replaces wide tables |
| Modern Phone | `390px` | Single-column stacked cards; sticky primary action bar in detail drawers |
| Tablet | `768px` | Collapsible rail/drawer; 2-column summary grid; compact filter toolbar |
| Small Laptop | `1024px` | Collapsible left sidebar (`240px` / `64px`); 2–3 column operational grids |
| Desktop | `1440px` | Full sidebar + main content + optional `360px` contextual evidence/detail drawer |
| Large Desktop | `1920px` | `max-w-[1600px]` prose/container guard so text lines never exceed readable widths |

---

## 5. Forms, Dialogs & Confirmation Patterns

- Every form input uses an explicit `<label>` (never placeholder-only), descriptive helper text, Zod schema validation, inline field error text (`aria-invalid` + `aria-describedby`), loading spinner on submit, and RFC 9457 `problem+json` server error mapping.
- Consequential operations (hold approve/second-approve/reject/decide, case close, alert dismiss, policy activate, model promote, draft approve/reject) require an explicit `ConfirmationDialog` with mandatory remarks where the backend requires remarks.

---

## 6. Motion & Accessibility Standards

- **WCAG 2.2 AA:** Minimum 4.5:1 contrast for body text, 3:1 for UI borders/graphics, visible `2px` focus rings (`focus-visible:ring-2`), semantic landmarks (`<nav>`, `<main>`, `<aside>`), keyboard navigation across menus, tabs, tables, and dialogs.
- **Reduced Motion:** `prefers-reduced-motion: reduce` and the user's in-app Accessibility Preference toggle disable Motion springs, GSAP narrative timelines, and the optional 3D scene immediately.
- **Graph Accessibility:** Cytoscape.js graph views always provide a keyboard-accessible Node & Edge Table alternative tab/toggle.
