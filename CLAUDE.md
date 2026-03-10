# CLAUDE.md — AI Assistant Guide for TheEkopolitanOfficial

## Repository Overview

This is a **GitHub Profile README repository** — a special GitHub feature where the repository name matches the account name (`TheEkopolitanOfficial/TheEkopolitanOfficial`). The sole purpose of this repository is to display a personal introduction on the GitHub profile page at `github.com/TheEkopolitanOfficial`.

### What Makes This Repository Special

GitHub automatically renders the `README.md` from a same-name repository as a profile card visible to anyone who visits the account. It is not an application, library, or project — it is a public-facing bio.

---

## Repository Structure

```
TheEkopolitanOfficial/
└── README.md        # The GitHub profile bio (the only file that matters)
```

There is no:
- Source code or application logic
- Build system, package manager, or dependencies
- Test suite or CI/CD pipeline
- Database, schema, or infrastructure config

---

## The README.md — Content & Conventions

**File:** `README.md`
**Purpose:** Displayed on the GitHub profile page as a public-facing introduction.

### Current Content Summary

| Field | Value |
|---|---|
| Identity | @TheEkopolitanOfficial |
| Interests | Emerging markets, obsessive curiosity |
| Currently learning | SQL, Data Spreads |
| Open to collaborating on | Digital tokenisation, Web3, smart contracts in healthcare |
| Contact | akin@medicash.co |

### Writing Conventions

- Written in standard GitHub-flavored Markdown (GFM).
- Uses emoji bullet points (GitHub renders these natively).
- Kept concise — profile READMEs are skimmed, not read deeply.
- The HTML comment block at the bottom (`<!-- ... -->`) is a GitHub-generated hint and should be left in place or removed harmlessly; it has no functional effect.

---

## Development Workflow

Since this repository has no build system or tests, the workflow is straightforward:

### Making Changes

1. Edit `README.md` directly.
2. Commit with a clear message describing what changed (e.g., `Update skills section`, `Add project showcase`).
3. Push to `master` — GitHub immediately reflects the change on the profile page.

### Commit Message Style

Use imperative mood, lowercase, no trailing period:
```
update interests section
add GitHub stats widget
fix typo in contact email
```

### No CI, No Tests

There are no automated checks. GitHub profile READMEs render as-is. Preview changes locally or use GitHub's preview tab in the web editor.

---

## Common Enhancement Patterns

If expanding this profile README, follow GitHub profile README best practices:

### Widgets & Badges
- **GitHub Stats:** `github-readme-stats.vercel.app` (third-party, widely used)
- **Shields.io badges:** for skills, social links
- **GitHub streak stats:** `github-readme-streak-stats.herokuapp.com`

### Sections to Consider Adding
- Featured projects with links
- Skills / technology stack icons
- Blog post feed (via GitHub Actions)
- Social media / LinkedIn link

### Markdown Best Practices
- Use `<br>` sparingly for spacing; prefer blank lines.
- Center-align banners using `<div align="center">`.
- Keep images hosted on stable URLs (GitHub CDN or a dedicated assets repo).
- Avoid large animated GIFs — they increase profile load time.

---

## Key Constraints for AI Assistants

- **Do not create application code** — this is not a software project.
- **Do not add a build system** unless the user explicitly requests a GitHub Actions workflow (e.g., for auto-updating sections).
- **Do not create new directories** — all content lives at the root.
- **Preserve the contact email** (`akin@medicash.co`) unless explicitly asked to change it.
- **Keep the tone** professional yet approachable; avoid overly formal or overly casual language.
- **Do not introduce broken Markdown** — test any new syntax mentally before writing.
- All changes should be committed and pushed to `master` (or the active feature branch) once approved.

---

## Git Branch Context

| Branch | Purpose |
|---|---|
| `master` | Default branch; what GitHub displays as the live profile |
| `claude/*` | Temporary AI-assisted development branches (merge to master when done) |

When working on `claude/*` branches, create a pull request targeting `master` rather than pushing directly.
