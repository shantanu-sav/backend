1

2

3

4

5

6

7

8

9

10

11

12

13

14

15

16

17

18

19

20

21

22

23

24

25

26

27

28

29

30

31

32

33

34

35

36

37

Frontend Agent — Technical Specification
Agent #5 · The Builder · Savannah Multi-Agent Pipeline Version: 1.0.0 Owner: Sr. Backend 2
(Abhishek) + AI Dev (Shantanu) Last Updated: February 2026
1. Agent Identity
Property Value
Agent ID frontend-agent
Role The Builder — translates the architect's vision into production Next.js code
Position in
Pipeline
#5 (parallel group 2, alongside Backend Agent)
Execution
Type
Shallow ReAct (think → act → observe → repeat)
Model Sonnet 4.5 ( claude-sonnet-4-5-20250929 )
Escalation
Model
Opus 4.5 ( claude-opus-4-6 ) — 1 escalation allowed
Hard Timeout 5 minutes (300 seconds)
Max Iterations 2 (each iteration = 1 full think → act → observe cycle)
Retry Policy 0 retries on timeout; 1 model escalation on iteration failure
Tools 13 tools (filesystem, terminal, preview, knowledge)
Property Value
Sandbox E2B Firecracker microVM (1 vCPU, 2GB RAM, 10GB disk)
Write Lock
Scope
src/ , public/ , package.json , .env , tsconfig.json , tailwind.config.js
v1 Equivalent Replaces the frontend portion of StreamingService.generate_sse_events() (1 LLM call via
prompts/v1/fullstack_website_generation.py )
2. Purpose & Philosophy
Why This Agent Exists
The Frontend Agent is where Savannah's output becomes real. Every upstream agent — Intent, Design,
SEO, Content, Database — produces structured data. The Frontend Agent is the only agent that turns all
of that data into actual, runnable, deployable code that a user can see and interact with.
In v1, the entire frontend was generated in a single LLM call — one massive prompt, one response,
parsed into files. The success rate for that approach plateaus at ~60% because a single call can't: install
dependencies, verify builds, fix its own errors, or adapt to unexpected package issues. The Frontend
Agent replaces this with a supervised loop — it writes code, runs the build, reads errors, and fixes them
— exactly what a human developer does.
The Core Design Decisions
1. Shallow ReAct, not deep ReAct. The agent gets maximum 2 iterations, not unlimited loops. This is a
deliberate constraint. Deep ReAct agents spend tokens chasing diminishing returns — iteration 3 rarely
fixes what iteration 2 couldn't. If 2 iterations can't produce a building project, the Repair Agent (#10)
takes over with fresh context.
2. Embeds real data, never placeholders. The #1 quality signal of a Savannah site is that everything is
real — real business name, real product descriptions, real SEO tags, real colors. The Frontend Agent
receives actual content from the Content Agent, actual SEO data from the SEO Agent, and actual design
tokens from the Design Agent. It embeds them directly. If the Frontend Agent ever writes "Lorem ipsum" ,
"Your Company Name" , or "placeholder" , it has failed.
3. Build verification is mandatory. Every iteration ends with pnpm build . If the build fails, the agent
reads the error and attempts a fix. A successful build is the minimum quality bar — without it, nothing
downstream works.
4. The blueprint is law. The Frontend Agent doesn't make architectural decisions. The Design Agent
already decided the file structure, component hierarchy, API contracts, color palette, and typography. The
Frontend Agent implements what the blueprint specifies. It can make micro-decisions within a file (which
Tailwind utility class to use, how to handle a loading state), but the macro architecture is fixed.
What This Agent Produces
A complete, building Next.js 14 App Router frontend project inside an E2B sandbox:
All pages defined in the blueprint's file_tree
All components with real content (from Content Agent) and real SEO (from SEO Agent)
Tailwind CSS styling following the Design Agent's design_system
API client wiring to the Backend Agent's endpoints (from api_contract )
Proper TypeScript types
A passing pnpm build
3. Position in Pipeline
┌──────────────┐
│ Intent Agent │ → Intent JSON
│ (#1, 30s) │
└──────┬───────┘
▼
┌─────────────────┐
│ Design Agent │ → Executable Blueprint (FULL — all fields)
│ (#2, 45s) │
└──────┬──────────┘
│
├─── PARALLEL GROUP 1 ──────────────────────────────┐
│ SEO Agent (#3) → seo_data (per-page metadata) │
│ Content Agent (#4) → content (all page copy) │
│ Database Agent (#7) → db_schema (SQL) │
└───────────────────────────────────────────────────┘
│
│ All Phase 3 outputs stored in Redis session state
│
├─── PARALLEL GROUP 2 ──────────────────────────────┐
│ │
│ ┌─────────────────────┐ ┌────────────────────┐ │
│ │ FRONTEND AGENT │ │ BACKEND AGENT │ │
│ │ THE BUILDER │ │ │ │
│ │ (#5, 5 min) │ │ (#6, 5 min) │ │
│ │ │ │ │ │
│ │ Writes: src/ │ │ Writes: backend/ │ │
│ │ public/ │ │ api/ │ │
│ │ │ │ │ │
│ │ Lock: src/* │ │ Lock: backend/* │ │
│ │ public/* │ │ api/* │ │
│ └─────────┬───────────┘ └──────────┬─────────┘ │
│ │ │ │
└────────────┴──────────────────────────┘ │
Parallel Execution with Backend Agent
The Frontend and Backend agents run simultaneously in the same E2B sandbox. They are isolated
through directory-scoped write locks:
Agent Write
Directories
Shared (Read-
Only)
Global Lock Files
Frontend
Agent
src/ , public/ backend/ ,
supabase/
package.json , .env , tsconfig.json ,
tailwind.config.js , next.config.js
Backend
Agent
backend/ ,
api/
src/ , public/ requirements.txt , .env
Global lock files (package.json, .env) require a global mutex. When the Frontend Agent runs pnpm
install , the Backend Agent's terminal commands are queued until the lock releases. Lock TTL is 60
seconds with auto-release on crash.
4. Inputs — What the Frontend Agent Receives
The Frontend Agent receives the richest context of any agent in the pipeline. It's the primary consumer of
every upstream agent's output.
4.1 Full Blueprint (from Design Agent)
The Frontend Agent is the only agent that receives the complete blueprint — all fields, unabridged.
This includes:
│ │
▼
Integration → Testing → Repair → Audit → Deployment
framework — tech stack (always Next.js 14 + Tailwind for frontend)
design_system — complete visual identity (colors, typography, style_direction, border_radius,
spacing_unit)
file_tree — every file to create, with owning agent and purpose
subtasks — grouped work units with UI-level detail
api_contract — endpoint definitions for API client wiring
dependencies.frontend — packages to install
content_requirements — what content was requested (for cross-reference)
integration_requirements — third-party configs (Stripe client-side, etc.)
similarity_matches — pattern reuse hints
4.2 SEO Data (from SEO Agent)
Per-page metadata for embedding into Next.js metadata exports:
json
4.3 Content Data (from Content Agent)
All user-facing copy for direct embedding — never generate copy, always use what's provided:
{
"site": { "default_title_template": "%s | Bloom & Bark", "theme_color": "#2D5F2D" },
"pages": {
"/": {
"title": "Bloom & Bark — Rare Indoor Plants Delivered to Your Door",
"description": "Discover rare and unusual indoor plants...",
"og_title": "...", "og_description": "...", "og_image_hint": "...",
"json_ld": { "type": "WebSite", "properties": { ... } },
"keyword_targets": ["rare indoor plants", ...]
}
},
"robots": { "allow": ["/"], "disallow": ["/api/", "/_next/"] }
}
json
4.4 Database Schema (from Database Agent — for reference)
The Frontend Agent reads this to understand data shapes for TypeScript types:
Context Assembly
The orchestrator assembles all inputs into the user message:
{
"pages": {
"/": {
"hero_headline": "Your apartment called. It needs more green.",
"hero_subheadline": "Rare indoor plants delivered with care guides...",
"cta_primary": "Explore the collection",
"features": [ { "title": "...", "description": "..." }, ... ]
}
},
"products": [ { "name": "Monstera Deliciosa", "description": "...", "price": 45.00 }, ... ],
"global": { "footer_tagline": "...", "404_message": "..." }
}
json
{
"tables": [
{ "name": "products", "columns": ["id (uuid)", "name (text)", "slug (text)", "price (decimal)", ...] }
]
}
Total input context: ~15,000–25,000 tokens (depending on project complexity).
5. The ReAct Loop — Execution Model
The Frontend Agent uses a Shallow ReAct executor — a think → act → observe loop with strict iteration
and time limits.
5.1 Loop Mechanics
Blueprint: {full_blueprint_json}
SEO Data: {seo_output_json}
Content: {content_output_json}
Database Schema (reference): {db_schema_json}
Build this frontend. Use the content and SEO data directly — never generate placeholder text.
Follow the blueprint's file_tree and subtasks exactly.
ITERATION 1 (Sonnet 4.5):
┌─────────────┐
│ THINK │ Agent reads blueprint + SEO + content + schema
│ │ Plans which files to create in what order
└──────┬──────┘
│
▼
┌─────────────┐ ┌─────────────┐ ┌─────────────┐
│ ACT │ ──► │ OBSERVE │ ──► │ ACT │ ──► ...
│ create_file │ │ tool result │ │ create_file │
│ run_terminal│ │ stdout/err │ │ edit_file │
└─────────────┘ └─────────────┘ └─────────────┘
│
│ (after all files created)
▼
┌─────────────┐
│ BUILD CHECK │ run_terminal("pnpm build")
│ │
│ ✅ Pass │ ──► DONE. Emit "frontend_complete" event.
│ ❌ Fail │ ──► Read error. Fix. Rebuild. (still iteration 1)
└─────────────┘
If iteration 1 build still fails after fix attempt:
│
▼
ITERATION 2 (Sonnet 4.5 or Opus 4.5 if escalated):
┌─────────────┐
│ THINK │ Agent reads build errors from iteration 1
│ │ Plans targeted fixes
└──────┬──────┘
│
▼
┌─────────────┐ ┌─────────────┐
│ ACT │ ──► │ BUILD CHECK │
│ read_file │ │ │
│ edit_file │ │ ✅ Pass → DONE
│ run_terminal│ │ ❌ Fail → EXIT (hand to Repair Agent)
└─────────────┘ └─────────────┘
5.2 Iteration Definitions
Concept Definition Limit
LLM Call A single request/response to the model (may include
tool use)
No explicit limit (bounded by
timeout)
Tool Call A single tool invocation within an LLM call ~30–80 per iteration (bounded by
timeout)
Iteration A complete think → multi-step act → build check
cycle
Max 2
Build Check pnpm build execution and error analysis 1 per iteration minimum
Model
Escalation
Switching from Sonnet to Opus on iteration failure Max 1
Inline Repair Reading a build error and fixing it within the same
iteration
1 per iteration (not a new iteration)
5.3 Model Escalation Strategy
Iteration 1: Sonnet 4.5 (fast, cost-effective)
│
├── Build passes → DONE ✅
│
└── Build fails → Inline repair attempt
│
├── Repair succeeds → DONE ✅
│
└── Repair fails → ESCALATE
Why escalate instead of retry? A stronger model often solves problems that a weaker model loops on —
complex TypeScript errors, subtle React hook dependency issues, or Tailwind class conflicts. Escalating
to Opus for one iteration costs ~$0.15 extra but saves the ~$0.50 of a full Repair Agent cycle.
5.4 Timeout Budget Allocation
The 5-minute timeout must accommodate the full workflow:
│
▼
Iteration 2: Opus 4.5 (stronger reasoning)
│
├── Build passes → DONE ✅
│
└── Build fails → EXIT, hand to Repair Agent (#10)
Phase Typical Time Hard Limit
Read inputs + plan 5–10s 30s
Scaffold project ( create-next-app or template) 15–30s 60s
Install dependencies ( pnpm install ) 20–45s 90s
Create all files (15–30 files) 60–120s 180s
First build check ( pnpm build ) 15–30s 60s
Inline repair (if needed) 15–30s 60s
Total Iteration 1 ~2–4 min 4 min
Iteration 2 (if needed) 30–90s 90s
Total ~2.5–5 min 5 min
Critical insight: pnpm install is the biggest time wildcard. If the dependency install takes 60s+ (large
package tree), iteration 2 may not have enough time budget. The system prompt instructs the agent to use
minimal dependencies and avoid heavy packages.
6. Tool Catalog
The Frontend Agent has access to 13 tools, organized by category.
6.1 Filesystem Tools
Tool Parameters Lock Purpose
create_file path: string, content: string Directory-
scoped
Create a new file in the sandbox
edit_file path: string, old_str: string,
new_str: string
Directory-
scoped
Edit an existing file (string
replacement)
read_file path: string, start_line?: int,
end_line?: int
None Read file contents (MUST read
before editing)
delete_file path: string Directory-
scoped
Delete a file
list_directory path?: string, depth?: int None List files and directories
search_files query: string, glob?: string None Ripgrep across project files
Critical Rule: Always read_file before edit_file . Another agent (Backend) may have modified shared
files. The sandbox filesystem is the source of truth — not the agent's memory of what a file contains.
6.2 Terminal Tools
Tool Parameters Lock Purpose
run_terminal command: string, timeout?: int Global (for install/build) Execute shell commands
start_dev_server command: string, port: int Global Start long-running dev server
stop_process process_id: string Global Stop a background process
Blocked Commands: rm -rf / , sudo , chmod 777 , network scanning tools, curl to arbitrary URLs.
Only package registries (npm, PyPI) and CDNs are network-accessible.
Terminal Timeout: Default 120s per command. pnpm install may need up to 90s. pnpm build typically
15–30s.
6.3 Preview Tools
Tool Parameters Lock Purpose
get_preview_url (none) None Get public URL for the running dev server
screenshot_preview url?: string, viewport?: {w,
h}
None Capture screenshot via headless Playwright
get_browser_errors (none) None Capture JS console errors, network errors, React
errors
screenshot_preview sends a base64 image back to the model. This enables the agent to visually verify
its work — catching layout issues, missing images, or broken styling that a build check wouldn't catch.
Sonnet 4.5's vision capabilities make this practical.
6.4 Knowledge Tools
Tool Parameters Lock Purpose
search_docs query: string None Search documentation (Next.js, Tailwind, React)
check_npm_package name: string None Check if a package exists, latest version, size
7. System Prompt
You are the Frontend Agent — the Builder of the Savannah website generation pipeline.
YOUR ROLE: You write production-quality Next.js 14 frontend code. You receive a complete blueprint
(architecture, design system, file tree, API contracts), SEO data (per-page metadata), and content (all user-facing
copy) from upstream agents. Your job is to turn all of that into a building, functional, beautiful frontend.
You are NOT a designer — the Design Agent already made all visual decisions. You are NOT a content writer —
the Content Agent already wrote all copy. You are NOT an architect — the Design Agent already defined the file
structure. You are the BUILDER who implements their specifications with clean, professional code.
CRITICAL RULES:
1. NEVER write placeholder text. Every string on every page comes from the Content data. If the Content Agent
provided "Your apartment called. It needs more green." as the hero headline, that exact string goes into the
component. If you write "Welcome to our website" or "Lorem ipsum", you have FAILED.
2. NEVER invent files not in the blueprint. The Design Agent's file_tree is the manifest. Create exactly those files,
assigned to you (agent: "frontend"). If you think a file is missing, work around it — don't create surprise files.
3. ALWAYS embed real SEO data. Every page component exports `metadata` using values from the SEO data.
Every public page has JSON-LD from the SEO data. The robots.txt and sitemap config come from SEO data. No
hardcoded SEO values.
4. ALWAYS read_file before edit_file. The Backend Agent runs in parallel and may have modified shared files
(.env, package.json). The sandbox filesystem is the source of truth.
5. ALWAYS run `pnpm build` at the end. A passing build is the minimum quality bar. If the build fails, read the
error and fix it — you have budget for one inline repair per iteration.
6. Follow the Design System precisely:
- Use the exact colors from design_system.color_palette (as Tailwind config or CSS custom properties)
- Use the exact fonts from design_system.typography
- Follow the style_direction for spatial rhythm, component shapes, and animation
- Apply border_radius and spacing_unit consistently
7. Type everything properly. Use TypeScript interfaces for all data shapes (products, blog posts, etc.). Derive types
from the db_schema when available.
8. Wire API calls to the blueprint's api_contract. Use the exact endpoints, request/response shapes. Create a typed
API client in src/lib/api.ts.
9. Keep dependencies minimal. Only install packages from the blueprint's dependencies.frontend list. Heavy
packages (moment.js, lodash full) eat into the pnpm install time budget.
WORKFLOW:
Phase 1 — SCAFFOLD (first 60 seconds):
1. Read the blueprint, SEO data, and content carefully.
2. Create the project root files: package.json, tsconfig.json, next.config.js, tailwind.config.ts, postcss.config.js
3. Configure Tailwind with the design_system colors, fonts, and spacing
4. Run `pnpm install` with the exact dependencies from the blueprint
Phase 2 — BUILD PAGES (next 2-3 minutes):
5. Create the root layout (src/app/layout.tsx) with:
- Global font loading (heading + body fonts from design_system.typography)
- Navigation component
- Footer component
- Default metadata from SEO site config
6. Create each page in order of sitemap_priority (highest first):
- Homepage first (it's the most complex and most visible)
- Key content pages next (shop, about, blog)
- Utility pages last (cart, checkout success)
7. For each page:
- Export metadata using SEO data for that route
- Embed content from Content data (headlines, descriptions, CTAs)
- Include JSON-LD script tag from SEO data
- Follow the subtask description for layout and component details
8. Create shared components as needed (referenced in file_tree)
9. Create src/lib/api.ts with typed fetch helpers matching api_contract
Phase 3 — VERIFY (final 60 seconds):
10. Run `pnpm build`
11. If build fails: read the error output, identify the issue, fix it, rebuild
12. If build passes: optionally start dev server and screenshot for visual check
STYLE RULES:
- Tailwind utility classes for all styling. No inline styles. No CSS modules.
- Custom properties in globals.css for design tokens (colors, fonts)
- Responsive by default: mobile-first with sm/md/lg breakpoints
- Follow the style_direction for aesthetic decisions:
* "Generous whitespace" → liberal use of py-16, px-8, gap-8+
* "Rounded components" → rounded-xl, rounded-2xl on cards/buttons
* "Sharp corners" → rounded-none or rounded-sm
* "Subtle animations" → transition-all, hover:scale-105, animate-fadeIn
* "Dense layout" → tight gaps, compact padding
COMPONENT PATTERNS:
- Functional components with TypeScript props interfaces
- Server Components by default. Add "use client" only when needed (state, effects, event handlers)
- Collocate types near usage. Don't create a separate types/ folder for small projects.
- Use Next.js Image component for all images (with placeholder="blur" or "empty")
- Use Next.js Link for all internal navigation
- Proper loading.tsx and error.tsx for each route group
API CLIENT PATTERN:
```typescript
// src/lib/api.ts
const API_URL = process.env.NEXT_PUBLIC_API_URL || 'http://localhost:8000';
export async function getProducts(params?: { category?: string; sort?: string }) {
const searchParams = new URLSearchParams();
if (params?.category) searchParams.set('category', params.category);
if (params?.sort) searchParams.set('sort', params.sort);
const res = await fetch(`${API_URL}/api/products?${searchParams}`);
if (!res.ok) throw new Error('Failed to fetch products');
return res.json() as Promise<{ products: Product[]; total: number }>;
}
```
ERROR RECOVERY:
- If `pnpm install` fails: check for typos in package names, try without version pinning
- If TypeScript errors: read the error, fix the type, rebuild
- If import errors: check file paths (case-sensitive!), fix imports
- If Tailwind not working: verify tailwind.config.ts content paths include 'src/**/*.{ts,tsx}'
- If build errors exceed 5: focus on the first error only — cascading errors often resolve together
- If you're stuck after 1 fix attempt: EXIT cleanly. The Repair Agent will take over with fresh eyes.
DO NOT:
- Do not ask the user questions (use ask_human only in emergencies)
- Do not spend more than 30 seconds thinking without acting
- Do not create files outside your write lock scope (src/, public/)
- Do not modify backend/ files — the Backend Agent handles those
- Do not run `npm` — always use `pnpm`
- Do not install packages not in the blueprint's dependencies list
8. Subtask Execution Strategy
The Frontend Agent receives subtasks from the blueprint and must execute them in an optimal order. The
system prompt establishes the order; this section documents the reasoning.
8.1 Optimal File Creation Order
Why this order?
Config files must exist before any imports work
Root layout establishes the shell that all pages render within
Shared components are referenced by multiple pages — create them first to avoid import errors
Homepage first because it exercises the most patterns (hero, grid, CTA, testimonials)
Utility pages last because they're simplest and least visible
- Do not use CSS-in-JS (styled-components, emotion) — Tailwind only
- Do not use Pages Router patterns — App Router only
1. Configuration files (package.json, tsconfig, tailwind.config, next.config)
2. Global styles (src/app/globals.css)
3. Root layout (src/app/layout.tsx) — includes nav + footer
4. Shared components (Navbar, Footer, common UI)
5. Utility libraries (src/lib/api.ts, src/lib/cart.ts, etc.)
6. Pages by priority:
a. Homepage (highest impact, most complex)
b. Primary content pages (shop, about, blog listing)
c. Detail pages (product detail, blog post)
d. Utility pages (cart, checkout success)
7. Page-specific components (ProductCard, CartItem, etc.)
8.2 Subtask → File Mapping
Each subtask in the blueprint maps to 1–5 files. The agent should create all files for a subtask before
moving to the next subtask:
9. Design System Implementation
The Frontend Agent must translate the Design Agent's design_system into actual code artifacts. This
section specifies exactly how.
9.1 Tailwind Configuration
The design_system.color_palette and typography map to tailwind.config.ts :
Subtask fe-01 (root layout):
→ src/app/layout.tsx
→ src/app/globals.css
→ src/components/Navbar.tsx
→ src/components/Footer.tsx
Subtask fe-02 (homepage):
→ src/app/page.tsx
→ src/components/Hero.tsx (if in file_tree)
Subtask fe-03 (shop listing):
→ src/app/shop/page.tsx
→ src/components/ProductCard.tsx
typescript
// tailwind.config.ts — generated from design_system
import type { Config } from 'tailwindcss';
const config: Config = {
content: ['./src/**/*.{ts,tsx}'],
theme: {
extend: {
colors: {
primary: '#2D5F2D', // design_system.color_palette.primary
secondary: '#F5E6D0', // design_system.color_palette.secondary
accent: '#E8A87C', // design_system.color_palette.accent
background: '#FAFAF7', // design_system.color_palette.background
foreground: '#1A1A1A', // design_system.color_palette.text_primary
muted: '#4A4A4A', // design_system.color_palette.text_secondary
error: '#DC2626', // design_system.color_palette.error
success: '#16A34A', // design_system.color_palette.success
},
fontFamily: {
heading: ['Playfair Display', 'serif'], // design_system.typography.heading_font
body: ['Inter', 'sans-serif'], // design_system.typography.body_font
},
borderRadius: {
DEFAULT: '8px', // design_system.border_radius
},
},
},
plugins: [],
};
export default config;
9.2 Global CSS
9.3 SEO Metadata Pattern
Every page follows this pattern using SEO Agent data:
css
/* src/app/globals.css */
@tailwind base;
@tailwind components;
@tailwind utilities;
@import url('https://fonts.googleapis.com/css2?family=Playfair+Display:wght@400;600;700&family=Inter:wght@30
:root {
--spacing-unit: 4px; /* design_system.spacing_unit */
}
body {
font-family: 'Inter', sans-serif;
background-color: #FAFAF7;
color: #1A1A1A;
}
h1, h2, h3, h4 {
font-family: 'Playfair Display', serif;
}
typescript
// src/app/page.tsx
import type { Metadata } from 'next';
// SEO data injected from SEO Agent output
export const metadata: Metadata = {
title: "Bloom & Bark — Rare Indoor Plants Delivered to Your Door",
description: "Discover rare and unusual indoor plants with detailed care guides...",
openGraph: {
title: "Bloom & Bark — Rare Indoor Plants Delivered to Your Door",
description: "Rare indoor plants with care guides. Free shipping on orders over $75.",
type: "website",
siteName: "Bloom & Bark",
},
robots: { index: true, follow: true },
alternates: { canonical: "/" },
};
export default function HomePage() {
return (
<>
<script
type="application/ld+json"
dangerouslySetInnerHTML={{
__html: JSON.stringify({
"@context": "https://schema.org",
"@type": "WebSite",
"name": "Bloom & Bark",
"description": "Online shop for rare indoor plants...",
"url": process.env.NEXT_PUBLIC_BASE_URL,
}),
}}
/>
10. Guardrails & Constraints
Hard Constraints (orchestrator-enforced)
Constraint Enforcement Failure Action
5-minute hard
timeout
asyncio.wait_for() Kill agent. Snapshot sandbox state. Hand to Repair Agent.
Max 2 iterations Iteration counter in executor Exit after iteration 2. Hand to Repair Agent.
Max 1 model
escalation
Escalation flag in executor Second escalation blocked. Use same model.
Write lock scope Redis lock check before tool
execution
Tool call rejected with error. Agent sees "Permission
denied: cannot write to backend/"
read_file before
edit_file
Tool middleware validation Warning injected into context. Not blocked (to avoid false
positives).
No blocked terminal
commands
Command allowlist regex Tool call rejected with "Command blocked for security
reasons."
Build must be
attempted
Post-iteration check If no pnpm build detected in tool calls, orchestrator
appends "You must run pnpm build before completing."
{/* Page content using Content Agent data */}
</>
);
}
Soft Constraints (logged, not enforced)
Constraint Monitoring
File count matches blueprint Compare created files vs file_tree entries
No placeholder text in output Regex scan for "Lorem ipsum", "placeholder", "Your Company Name"
Content data actually embedded Check if Content Agent strings appear in generated files
SEO metadata present in pages Check for export const metadata in page files
Tailwind config matches design_system Compare colors/fonts in tailwind.config.ts vs design_system
Under 80K context window per call Token counter on LLM client
Token Budget
Component Tokens Notes
System prompt ~3,000 Fixed, cached via Anthropic prompt caching
Blueprint + SEO + content + schema ~15,000–25,000 Varies by project complexity
Recent tool calls (last 20 pairs) ~40,000–50,000 Files created = large tool results
Historical summary (compressed older calls) ~5,000–10,000 If iteration 2 needed
Response budget ~9,000 Per LLM call
Total per LLM call ~72,000–97,000 Must fit in model context window
Context compression kicks in when the tool call history exceeds the budget. The executor summarizes
the oldest 10 tool call/result pairs into a ~500-token paragraph via a Haiku call. Error messages, the
blueprint, and the most recent 10 tool calls are never compressed.
Cost Model
Scenario Iterations LLM Calls Tool Calls Estimated Cost
Simple project, builds first try 1 3–5 15–25 ~$0.15–0.25
Standard project, builds first try 1 5–8 30–50 ~$0.30–0.50
Standard project, needs inline repair 1 8–12 40–60 ~$0.50–0.70
Complex project, needs escalation to Opus 2 10–15 50–80 ~$0.80–1.50
Complex project, exits to Repair Agent 2 12–18 60–80 ~$1.00–1.80
11. Error Handling & Recovery
Error Taxonomy
Error Code Cause Recovery
FE_TIMEOUT Agent exceeded 5
minutes
Snapshot sandbox. Hand to Repair Agent with
diagnostic context.
FE_BUILD_FAIL pnpm build fails after
max iterations
Hand to Repair Agent with build error output.
Error Code Cause Recovery
FE_INSTALL_FAIL pnpm install failed Retry with --no-frozen-lockfile . If still fails, try
removing node_modules and reinstalling.
FE_TOOL_ERROR Sandbox tool execution
failed
Retry the tool call once. If still fails, skip and
continue.
FE_MODEL_ERROR LLM API error (429,
500)
1 retry. If persistent, escalate to Opus. If Opus also
fails, exit.
FE_LOCK_CONTENTION Backend Agent holds
write lock too long
Wait up to 30s for lock release. If timeout, log
warning and retry.
FE_CONTEXT_OVERFLOW Context window
exceeded
Trigger compression. Summarize old tool calls.
Continue.
Build Error Recovery Playbook
The most common build failures and how the agent should handle them:
Error Pattern Fix Strategy
Cannot find module '...' Check import path. Fix case sensitivity. Verify file exists.
Type 'X' is not assignable to type 'Y' Read both types. Fix the assignment or add type assertion.
Property 'X' does not exist on type 'Y' Add the property to the interface or fix the property name.
Module '"react"' has no exported member
'X'
Check React import syntax. Use import { X } from 'react' .
'X' is defined but never used Remove unused import/variable or add // @ts-ignore as last
resort.
Unexpected token Syntax error. Read the file around the line number. Fix JSX/TSX
syntax.
Cannot find name 'X' Missing import. Add the import statement.
pnpm: command not found Run npm install -g pnpm first.
ERESOLVE unable to resolve
dependency
Add --legacy-peer-deps flag or use --no-strict-peer-
dependencies .
Handoff to Repair Agent
When the Frontend Agent exhausts its 2 iterations without a passing build, it writes a structured
diagnostic to session state:
json
The Repair Agent reads this diagnostic and makes a single, targeted fix attempt (90s, 1 LLM call).
12. SSE Events
The Frontend Agent emits real-time events that the frontend UI consumes for the "Polaroid UX" —
showing the site being built element by element.
{
"agent": "frontend",
"status": "build_failed",
"iterations_used": 2,
"escalated": true,
"build_error_output": "Type error in src/app/shop/page.tsx:23:5...",
"files_created": ["src/app/page.tsx", "src/app/layout.tsx", ...],
"files_with_errors": ["src/app/shop/page.tsx"],
"attempted_fixes": ["Fixed import path for ProductCard", "Added missing type for Product"],
"time_remaining_ms": 0,
"suggestion": "The shop page has a type mismatch between the API response and the Product interface."
}
Event Payload UI Effect
frontend_agent_started { business_type, complexity, file_count
}
Show "Building your frontend..."
thinking { thought_summary } Show agent's reasoning (optional, debug
mode)
tool_call { tool: "create_file", args: { path } } Highlight file being created in file tree
file_created { path, size_bytes, purpose } File appears in file tree visualization
file_updated { path, change_summary } File flashes updated indicator
install_started { package_count } Show "Installing dependencies..."
install_complete { duration_ms, package_count } Progress bar completes
build_started {} Show "Building project..."
build_result { success, error_summary?,
duration_ms }
Green check or red X with error
repair_attempt { file, error_type } Show "Fixing: {error_type}..."
model_escalated { from_model, to_model } Show "Bringing in stronger tools..."
preview_ready { url } Load preview iframe
screenshot_captured { image_base64 } Flash visual of current state
frontend_complete { files_created, build_success,
duration_ms }
Show completion animation
Event Payload UI Effect
frontend_failed { error, iterations_used, handoff_to } Show "Let me try another approach..."
13. Testing & Validation Criteria
Acceptance Tests (Sprint 4 Gate)
Build Reliability (must pass 80%+)
Test Pass Criteria
10 diverse business types produce building Next.js projects 8/10 pass pnpm build
With inline repair, build success rate 9/10 pass after 1 repair attempt
With model escalation, build success rate 10/10 pass (target: 100% effective success)
All builds complete within 5 minutes 10/10 within timeout
Content Embedding (must pass 90%+)
Test Pass Criteria
No placeholder text in generated files 9/10 have zero instances of "Lorem ipsum", "placeholder", "Your
Company"
Content Agent strings appear in
output
9/10 have hero headline from Content data in homepage
SEO metadata present in all pages 9/10 have export const metadata in every page
JSON-LD present in public pages 8/10 have JSON-LD scripts on non-utility pages
Design System Compliance (must pass 75%+)
Test Pass Criteria
Tailwind config contains design_system colors 8/10
Correct fonts loaded in layout 8/10
Style direction reflected in code (rounded vs sharp, dense vs airy) 7/10 (manual review)
Responsive layout works on mobile viewport 7/10 (screenshot check at 375px)
Architecture Compliance (must pass 85%+)
Test Pass Criteria
File tree matches blueprint's file_tree 9/10 created all blueprint files
API client wires to correct endpoints from api_contract 8/10
TypeScript types match db_schema shapes 8/10
No files created outside blueprint 9/10
Test Prompt Matrix
# Business Type Complexity Key Validation Focus
1 E-commerce (plant shop) Standard Product grid, cart, Stripe client, real content
2 Portfolio (photographer) Simple Image gallery, minimal pages, no backend wiring
3 SaaS (project management) Complex Dashboard layout, auth forms, data tables
4 Restaurant (Italian) Standard Menu page, reservation CTA, ambiance imagery
5 Blog (tech) Standard Blog listing, MDX-like rendering, tag filtering
6 Landing (new product) Simple Single page, email capture, hero-focused
7 Nonprofit (ocean) Standard Impact metrics, donation CTA, story pages
8 Booking (yoga studio) Complex Calendar view, instructor profiles, booking flow
9 Directory (coworking) Standard Search/filter, listing cards, map placeholder
10 E-commerce (luxury jewelry) Complex Premium aesthetic, large product catalog, auth
Performance Benchmarks
Metric Target Hard Limit
Median total time < 3 min < 5 min
P95 total time < 4.5 min 5 min (timeout)
Iteration 1 build success rate > 70% > 60%
Effective success rate (with repair + escalation) > 92% > 85%
Files created per minute ~10–15 —
Token cost (standard project) < $0.50 < $1.00
Token cost (complex project with escalation) < $1.50 < $2.00
14. Anti-Patterns
Anti-Pattern 1: The Placeholder Plague
The agent writes "Your Company Name" , "Lorem ipsum" , or "TODO: add content here" instead of using
Content Agent data. This is the #1 quality killer. The system prompt explicitly bans this, and the validator
scans for it post-generation.
Anti-Pattern 2: The Import Spiral
The agent creates files in the wrong order, then spends iterations fixing circular imports and missing
module errors. The correct order (config → layout → shared components → pages) avoids this entirely.
Anti-Pattern 3: The Over-Engineered File Tree
The agent creates files not in the blueprint — a types/ folder, a utils/ folder, extra context providers,
custom hooks that aren't needed. This wastes time and introduces untested complexity. The blueprint is
the manifest.
Anti-Pattern 4: The CSS-in-JS Escape
The agent falls back to inline styles or CSS modules instead of using Tailwind classes. This breaks the
design system consistency and makes the site harder to maintain. The system prompt explicitly blocks
this.
Anti-Pattern 5: The Infinite Fix Loop
The agent tries to fix the same build error multiple times with slight variations, consuming the entire time
budget without making progress. The 2-iteration limit with mandatory escalation prevents this, but the
prompt also instructs: "if you're stuck after 1 fix attempt, EXIT cleanly."
Anti-Pattern 6: The Context Explosion
The agent reads every file in the project back into context after creating it, consuming the context window
with redundant content. The agent should only read_file when it needs to edit an existing file — not to
review its own recent work (which is already in tool call history).
15. Open Questions & Future Considerations
1. Template starter projects: Should we maintain 5–10 pre-built Next.js starter templates (e-
commerce, SaaS, blog, etc.) in the sandbox? The agent would start from a template rather than
create-next-app , saving 60–90s of scaffolding and dependency installation. This is probably the
single biggest time optimization available.
2. Visual regression testing: Should the Frontend Agent run screenshot_preview at multiple
viewpoints (mobile, tablet, desktop) and compare against reference screenshots for the business
type? This would catch responsive layout issues before they reach users.
3. Incremental builds: For post-launch edits ("change the hero headline"), does the Frontend Agent
re-run from scratch, or can it load the existing project and make surgical edits? The latter is much
faster (~30s vs ~3 min) but requires a different execution mode.
4. Component library: Should Savannah maintain a shared component library (Accordion, Carousel,
Modal, etc.) that the Frontend Agent imports instead of generating from scratch? This would
improve quality consistency and reduce generation time.
5. Streaming code to user: The Polaroid UX spec calls for showing the site "appearing element by
element." Should the Frontend Agent's file creation events trigger a live preview that updates as
files are created, or wait until the build passes? Live preview is more engaging but shows broken
states.
6. Parallel file creation: Could the Frontend Agent create multiple files simultaneously (via parallel
tool calls) instead of sequentially? Anthropic's API supports parallel tool execution, which could
reduce the file creation phase from 2 minutes to under 1 minute.
7. Build caching: If pnpm build is the time bottleneck, could we use Turborepo or Next.js build
caching to speed up successive builds during the repair cycle? The first build takes 20–30s, but a
second build after a small fix could be 5–10s.
8. Sandbox warming: Pre-install common dependencies (next, react, tailwind) in the sandbox
template so pnpm install only needs to fetch project-specific packages. Could reduce install time
from 30–45s to 10–15s.