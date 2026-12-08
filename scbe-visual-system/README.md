# SCBE Visual System

**Quantum-Safe Fleet Tablet OS | USPTO #63/961,403**

A complete visual operating system built on SCBE-AETHERMOORE's 14-layer quantum-resistant security framework. Designed for tablets, phones, and computers.

---

## Features

### Security Suite

| App            | Description                                                        |
| -------------- | ------------------------------------------------------------------ |
| **Security**   | 14-layer real-time monitoring with attack simulation               |
| **Crypto Lab** | PQC encryption (Kyber-768, Dilithium-3, SHA3-256)                  |
| **Agents**     | Multi-headed AI coordination (Orchestrator → Navigator → Executor) |
| **Fleet**      | Distributed AI agent monitoring and control                        |

### AI Workspaces

| App           | Description                                       |
| ------------- | ------------------------------------------------- |
| **Polly Pad** | Personal AI workspace with notes, sketches, tools |
| **IDE**       | Sandboxed code editor with live preview           |
| **Automator** | Workflow automation                               |

### Productivity & Utilities

| App        | Description                   |
| ---------- | ----------------------------- |
| **Mail**   | Secure communications         |
| **Slides** | Presentations                 |
| **Games**  | Alien Defense, Sudoku, Wordle |

---

## Quick Start

```bash
# Install dependencies
npm install

# Development mode
npm run dev

# Production build
npm run build
```

**Prerequisites:** Node.js 22+, optionally Python 3.9+ for backend API

---

## Multi-Agent Architecture

```
┌──────────────────┐
│   ORCHESTRATOR   │  DR Tier (Doctorate)
│   Task Steering  │  Architectural decisions
└────────┬─────────┘
         │
         ▼
┌──────────────────┐
│    NAVIGATOR     │  CA Tier (High School)
│  Context & Maps  │  Logic & planning
└────────┬─────────┘
         │
         ▼
┌──────────────────┐
│    EXECUTOR      │  AV Tier (Elementary)
│  Code & I/O      │  Tool invocation
└──────────────────┘
```

---

## 14-Layer Security Stack

| #   | Layer               | Function              |
| --- | ------------------- | --------------------- |
| 1   | Input Validation    | Request sanitization  |
| 2   | Authentication      | Multi-factor identity |
| 3   | Authorization       | Role-based access     |
| 4   | Session Management  | Secure sessions       |
| 5   | PQC Encryption      | Kyber-768             |
| 6   | Integrity Check     | Data verification     |
| 7   | Rate Limiting       | DDoS protection       |
| 8   | Logging & Audit     | Audit trails          |
| 9   | Error Handling      | Secure errors         |
| 10  | API Security        | Endpoint protection   |
| 11  | Network Security    | TLS/transport         |
| 12  | Hyperbolic Boundary | Geometric trust       |
| 13  | Harmonic Resonance  | 6-gate verification   |
| 14  | Quantum Lattice     | LWE/SVP hardness      |

---

## Polly Pads: Agent Workspaces

Each AI agent gets a personal "Kindle pad" that grows over time:

- **Notes** - Text content (+10 XP)
- **Sketches** - Visual diagrams (+15 XP)
- **Tools** - Custom automations (+25 XP)

Governance tiers work like school grades:

- KO (Kindergarten) → DR (Doctorate)

Dimensional flux states:

- **POLLY** (ν ≥ 0.8) - Full participation
- **QUASI** (0.5 ≤ ν < 0.8) - Partial sync
- **DEMI** (0.1 ≤ ν < 0.5) - Minimal
- **COLLAPSED** (ν < 0.1) - Archived

---

## Environment Variables

```env
# IMPORTANT: Do not put vendor API keys in the Vite renderer.
# Gemini keys are configured on the SCBE API server (FastAPI) only.
#
# Server-side (SCBE API):
#   GEMINI_API_KEY=...
#   # or GOOGLE_API_KEY=...
#
# Client-side (optional, local dev only):
#   The SCBE API key is sent as `x-api-key` when calling `/api/v1/llm/...`.
#   By default, the client uses `demo_key_12345` unless you set `localStorage.scbe_api_key`.
```

---

## License

MIT License

**USPTO Patent #63/961,403** (Provisional)

---

**Issac Davis / Aethermoor Games**

_"Invitation over Command, Connection over Control"_
