# Vengeance UI Integration & Frontend Latency Architecture

RegulaAI's web interface (`src/regulaai/web/`) implements the design language, CSS tokens, typography, and signature interaction patterns of **[Vengeance UI](https://www.vengenceui.com/)** (`Ashutoshx11/VengeanceUI`), configured in [`components.json`](../components.json) with the `@vengeanceui` registry alias.

Instead of pulling in Three.js/WebGL loops or heavy client bundles that hurt dashboard responsiveness, every Vengeance UI primitive is distilled to **zero-dependency ES Modules + CSS Houdini `@property` + GPU-only `transform`/`opacity`** served directly from FastAPI.

## 1. Component Mapping (`Ashutoshx11/VengeanceUI` → `RegulaAI`)

| Vengeance UI Registry Component | Source / Adaptation | Role in RegulaAI |
| :--- | :--- | :--- |
| `vengeance-theme` (`vengeance-theme.json`) | `vengeance-ui.css` (`:root` & `.dark`) | Shared `--vng-*` tokens, radii, transition speed; overridden with **Obsidian `#09090b` + Financial Emerald `#10b981` (`hue=158`) + Amber `#f59e0b`** (zero purple/violet). |
| Typography (`layout.tsx` & `globals.css`) | `index.html` (`display=swap`) | `Inter` (UI prose), `Orbitron` (display brand/section labels), `Fira Code` (tabular metrics, SQL, chunk IDs, trace IDs). |
| `spotlight-navbar` | `#spotlight-nav` + `initSpotlightNav()` | Floating glass nav with mouse-tracked radial spotlight (`--spotlight-x`) and sliding active bottom ambience (`--ambience-x`). |
| `generate-button` | `.gen-btn` (`hue=158`) + `setGenButtonLabel()` | Primary query CTA with specular inset glow, flickering sparkle SVG, and staggered letter pulse during SSE streaming. |
| `animated-button` | `.vng-anim-btn` | Diagonal shine mask on hover for secondary controls (Feedback, Arena, Clear Cache). |
| `corner-button` | `.vng-corner-btn` | Technical corner-bracket CTA for Refresh Traces, Run Ablation, and JSONL Export. |
| `radial-glow-button` | `.rg-button` (CSS `@property`) | Houdini animated radial gradient button for HITL Approve / Reject actions. |
| `glow-border-card` / `border-beam` | `.vng-card-beam.is-active` | Rotating emerald→amber conic border beam **activated only** while streaming or on `PENDING_APPROVAL` HITL cards. |
| `kinetic-text-loader` | `#stream-loader` | Animated stage indicator showing real pipeline step progress during SSE streaming. |
| `stats-counter` | `animateNumber()` (`tabular-nums`) | Smooth `rAF` counters for Requests, Latency `p95`, `$/1k q`, Cache Hit %, and Pending HITL. |
| `line-hover-link` | `.link-hover` | `scale3d` underline animation on clickable `[DOC_ID#cN]` inline citations opening the source-chunk drawer. |
| `copy-button` | `#copy-answer-btn` | Clipboard copy button with emerald confirmation state. |
| `kbd` + `search-modal` | `.vng-kbd` + `#cmd-modal` (`⌘K` / `Ctrl+K`) | Keyboard-driven Quick Scenarios launcher for instant risk demos & red-team probes. |

## 2. Performance & Latency Budgets

- **Zero heavy runtime frameworks:** Total static asset footprint (`index.html` + `vengeance-ui.css` + `app.js`) is under 45 KB uncompressed with no build step.
- **60 FPS GPU-composited motion:** Only `transform`, `opacity`, and registered CSS custom properties (`@property`) animate; `BorderBeam` is off on idle cards so background GPU usage stays at zero.
- **`requestAnimationFrame` coalescing:** Both `SpotlightNavbar` pointer tracking and incoming SSE token deltas coalesce updates inside `rAF`, preventing layout thrashing during fast streaming bursts.
- **Rendering containment:** Trace waterfall rows, citation cards, and eval table rows use `content-visibility: auto`.
- **Non-blocking typography & accessibility:** Google Fonts load with `display=swap` and immediate system fallbacks; `@media (prefers-reduced-motion: reduce)` honors user accessibility preferences as required by Vengeance UI conventions.

## 3. Upgrading to Full Next.js + shadcn Registry (Optional)

If you later decouple the frontend into a standalone Next.js workspace, `components.json` is already pre-configured so you can install any upstream TSX component directly:

```bash
npx shadcn@latest add @vengeanceui/spotlight-navbar @vengeanceui/generate-button @vengeanceui/border-beam
```
