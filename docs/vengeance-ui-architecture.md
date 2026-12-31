# Vengeance UI Integration & Monochrome Frontend Architecture

RegulaAI's public web interface (`src/regulaai/web/`) adapts the official homepage components, CSS tokens, typography, and motion choreography of **[Vengeance UI](https://www.vengenceui.com/)** (`Ashutoshx11/VengeanceUI`), registered in [`components.json`](../components.json) under `@vengeanceui`.

## 1. Visual & Language Direction

- **Strict Monochrome Black & White:**
  - Dark mode (default): pure black canvas (`#000000`), elevated obsidian surfaces (`#070708`), crisp white typography and architectural hairline borders (`rgba(255, 255, 255, 0.16)` / `0.48`).
  - Light mode: pure white canvas (`#ffffff`), crisp black typography and borders (`rgba(0, 0, 0, 0.15)` / `0.48`).
  - Zero purple/violet or saturated accent fills; state hierarchy relies on solid inverted pills, border contrast, and motion.
- **No `R` Icon or Logo Image:** The navbar renders **`REGULAAI`** directly as 3D kinetic typography (`FlipText`).
- **Plain Public Spanish:** All user-facing labels avoid internal AI/engineering jargon (`TTFT`, `TPOT`, `EDD`, `HITL`, `Cache ACL`, `Hybrid RRF`, raw SQL strings). Technical telemetry remains available via the REST API (`/api/metrics`, `/api/traces`, `/api/evals/latest`).

## 2. Official Vengeance UI Components Adapted (`Ashutoshx11/VengeanceUI`)

| Upstream Component | Source File | Implementation in RegulaAI |
| :--- | :--- | :--- |
| `FlipText` | `public/r/flip-text.json` + `globals.css` | Navbar **`REGULAAI`** 3D rotating wordmark (`perspective: 1000px`, `.flip-char`, `rotateX(-90deg)`). |
| `MorphText` | `public/r/morph-text.json` | Hero headline rotating `CLARAS` / `SEGURAS` / `REALES` via hidden SVG `<feColorMatrix>` threshold filter. |
| `IsometricHeroBox` + `IsometricGrid` | `src/components/landing/ui/isometric-hero-box.tsx` | Giant floating 3D isometric cube with spline float, isometric pedestal, embossed top **`REGULAAI`** face, and cycling `<foreignObject>` UI previews (paused off-screen via `IntersectionObserver`). |
| `SpotlightNavbar` | `public/r/spotlight-navbar.json` | Monochrome pill nav (`Consultar`, `Actividad`, `Calidad`, `Por confirmar`) with `rAF` radial cursor light. |
| `InteractionBuilderCell` (`motion-island`) | `src/components/landing/landing-page-grid.tsx` | 58px architectural hairline grid + rounded input capsule with blinking `.motion-caret` and typing pulse line. |
| `ImageTrail` (adapted as GPU Motion Trail) | `public/r/image-trail.json` | Pre-allocated pool of 10–12 recycled `translate3d` trail nodes gliding behind pointer movement across Hero & Input stage plus subtle keystroke pulses. |
| `GenerateButton`, `AnimatedButton`, `CornerButton`, `RadialGlowButton`, `BorderBeam`, `StatsCounter`, `LineHoverLink`, `CopyButton`, `Kbd` | `public/r/*.json` | Pure B&W CSS adaptations using Houdini `@property` and GPU-only `transform`/`opacity`. |

## 3. Performance & Accessibility Guardrails

- Zero build step and zero runtime JS frameworks; fast initial load from FastAPI.
- `BorderBeam` spins only on active streaming or pending confirmation cards.
- Pointer tracking, SSE streaming deltas, and motion trails coalesce through `requestAnimationFrame` with zero per-frame DOM allocations.
- `@media (prefers-reduced-motion: reduce)` disables all loops and motion trails automatically.
