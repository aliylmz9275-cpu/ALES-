# Project Skills — ALES

This file documents the agent skills installed for the ALES project (FastAPI backend + React/Vite/Electron frontend, WebSocket agent harness, pytest, Docker/Render deploy, free LLM providers). Skills are installed at **project scope** under `.claude/skills/` and are committed with the repo so they survive new Codespaces.

## How skills were discovered

The `find-skills` skill (vercel-labs/skills) was installed first, then `npx skills find <query>` was run for: fastapi, pytest testing, react vite, security review, systematic debugging, code review, git workflow, websocket, docker — plus the user-suggested candidates obra/superpowers, anthropics/skills (webapp-testing), and security-guidance.

Every candidate's `SKILL.md` was read **before** install. Per project policy, a skill is rejected if it tells you to read `.env`/keys, send data anywhere, run `curl|sh`, disable safety checks, or contact unknown servers. No installed skill violated those rules.

> Note on automated risk assessments: the installer prints Socket/Snyk risk badges (some MEDIUM, a couple CRITICAL heuristic flags such as `gptAnomaly`/`gptMalware`). These are automated ML heuristics, not confirmed malware. Each skill above was manually vetted by reading its full `SKILL.md`; none contains exfiltration, `curl | sh`, safety-disabling, or unknown-server instructions. Reinstall/refresh anytime with `npx skills update`.

## Installed skills

| # | Skill (source) | What it does (one line) | Installs | Why chosen |
|---|---|---|---|---|
| 1 | `systematic-debugging` — obra/superpowers | TDD-style systematic debugging: reproduce → isolate → fix → verify, with regression tests | 382.6K | User-suggested candidate; obra is a well-known source; highest-install systematic-debugging skill |
| 2 | `webapp-testing` — anthropics/skills | End-to-end web app testing: launch dev server, drive the UI, assert behavior (covers the React/Vite frontend) | 237.6K | User-suggested candidate; official Anthropic skill; very high install count |
| 3 | `code-review` — mattpocock/skills | Two-axis code review (Standards + Spec) via parallel sub-agents, reported side by side | 1M | Highest-install code-review skill; reputable author; complements systematic-debugging |
| 4 | `security-review` — getsentry/skills | Security code review with OWASP-aligned findings: secrets, auth, crypto, injection, access control | 27.3K | Sentry is a reputable security vendor; strong install count |
| 5 | `git-workflow-and-versioning` — addyosmani/agent-skills | Trunk-based git workflow, atomic commits, branches, PRs, semantic versioning, changelogs, tags | 89.7K | Addy Osmani (Google); high install count; matches the project's commit-after-each-fix workflow |
| 6 | `docker-compose-patterns` — docker/skills | Docker Compose best practices: images, networking, healthchecks, env files, secrets handling | 5K | Official Docker skill; project has Dockerfile + render.yaml |
| 7 | `fastapi` — fastapi/fastapi | Official FastAPI guidance: path ops, dependencies, Pydantic models, streaming, serving frontends | 18.5K | Official FastAPI repo skill; the backend is FastAPI |
| 8 | `security-guidance` — OWASP/secure-agent-playbook | OWASP ASVS-based security-first development guidance with inline requirement citations | 646 | User-suggested candidate; OWASP is the authoritative appsec source |
| 9 | `find-skills` — vercel-labs/skills | Discovers and installs skills from the open agent skills ecosystem (`npx skills find`) | — | Bootstraps skill discovery; used to find everything above |

Install location: `.claude/skills/<skill-name>/` (project scope, copied into Claude Code).

## Rejected skills and why

| Skill (source) | Installs | Reason rejected |
|---|---|---|
| `security-owasp-kit.surge.sh@systematic-debugging` | 13.3K | surge.sh mirror of unknown reputation; chose obra/superpowers (382.6K, reputable, higher install count) |
| `github/awesome-copilot@security-review` | 6.3K | Lower install count; chose getsentry/skills@security-review (27.3K, security-vendor source) |
| `affaan-m/ecc@security-review` | 23.3K | Good count, but getsentry (a dedicated security vendor) was preferred for a security-review skill |
| `fastapi-pydantic-kit.surge.sh@*` (various) | ≤22.5K | Unofficial surge.sh mirrors; chose official `fastapi/fastapi@fastapi` (18.5K) |
| `jeffallan/claude-skills@websocket-engineer` | 7.8K | WebSocket search hit, but no WebSocket-specific gap in the current task; skipped to stay under the 8-skill budget and avoid redundancy |

## How to find more skills

```bash
# Search by keyword
npx skills find <query>            # e.g. npx skills find fastapi
npx skills find <query> --owner <owner>

# Install a new skill at project scope
npx skills add <owner/repo> --skill <name> -p -a claude-code -y

# List installed skills
npx skills ls

# Update all installed skills
npx skills update
```

Browse the catalog at https://skills.sh/.

## Loading the skills

Project-scoped skills are copied into `.claude/skills/` and picked up by Claude Code automatically. If a newly installed skill does not appear, reload/restart Claude Code (fcc-claude) so it re-reads `.claude/skills/`.
