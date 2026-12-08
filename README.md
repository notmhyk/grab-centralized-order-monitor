# Grab Centralized Order Monitor

A Windows desktop system that lets **one Kitchen PC monitor 25–35+ GrabFood merchant stores at the same time**, with a live order board, loud order alerts, and self-healing store tabs.

Built for a multi-brand cloud kitchen, where each virtual restaurant brand has its own Grab Merchant account and the Grab Merchant portal allows only **one logged-in store per browser profile**.

> **Showcase repository.** This is a cleaned public copy of a system used in daily operations. Credentials, store accounts and company data were removed, and the screenshots use **fictional stores and orders**. The production version is kept private.

---

## Screenshots

**Live order board with 25 monitored stores**
![Order dashboard](docs/screenshots/09-order-system-dashboard.png)

**System alerts: a logged-out store and a closed tab, detected automatically**
![Alerts and store status](docs/screenshots/10-order-system-alerts-and-store-status.png)

**Admin settings: add/remove stores live, dock windows, sound, shut down**
![Settings menu](docs/screenshots/11-order-system-settings-menu.png)

**Bulk store setup (1–100 isolated store containers)**
![Setup stores](docs/screenshots/12-order-system-setup-stores.png)

---

## The Problem

- Grab Merchant allows one logged-in store per browser profile, so monitoring 30+ brands meant 30+ browser profiles, high RAM use, and a cluttered desktop.
- Orders were missed when they arrived in a background tab, and nobody noticed when a store got logged out.
- Kitchen PCs are operated by non-technical staff, so installs and updates had to be one click.

## The Solution: 2 Windows, 1 Browser

| Window | What it shows |
| :--- | :--- |
| **Left (38%) – Order Dashboard** | Real-time order tickets, store status table, system alerts, CPU/RAM telemetry |
| **Right (62%) – Store Browser** | One Firefox window with 25–35+ **isolated container tabs**, each with its own cookies and Grab login that survive restarts |

## Key Features

- **Real-time order tickets** pushed over WebSocket, with duplicate and false-positive filtering.
- **Dual audio alerts:** a Grab ringtone on every new order, and a separate alarm only when a store is logged out or its tab is closed. Store tabs are muted so orders never ring twice.
- **Automatic clean-up** of picked-up orders: removed only after an order is missing for 3 scans over at least 6 seconds.
- **Self-recovery:** reopens closed store tabs, the dashboard, or the whole browser with logins intact.
- **Live store management:** set up 1–100 stores, or add/remove stores without restarting the others.
- **Window docking** (38% / 62% side-by-side) and **live telemetry** (CPU, RAM, browser memory).
- **Non-technical deployment:** portable bundled Python runtime, hidden taskbar launcher, and a one-click updater that pulls new versions from GitHub without Git or admin rights.

## Architecture

```mermaid
flowchart LR
    subgraph Firefox["Firefox (Playwright-bundled) – 1 window"]
        T1["Store 01 container tab"]
        T2["Store 02 container tab"]
        TN["... Store 35"]
        EXT["Custom WebExtension<br/>(order detection + bridge)"]
    end
    T1 & T2 & TN --> EXT
    EXT -->|REST| API["FastAPI server<br/>127.0.0.1:8767"]
    API --> DB[("SQLite (WAL)<br/>order audit log")]
    API -->|WebSocket| UI["Order Dashboard<br/>(HTML/CSS/JS)"]
    API --> WIN["Win32 window docking<br/>+ audio fallback"]
```

## Tech Stack

| Layer | Technologies |
| :--- | :--- |
| Backend | Python 3.12, FastAPI, Uvicorn, WebSockets, SQLite (WAL) |
| Browser | Playwright-managed Firefox, Firefox Multi-Account Containers, custom WebExtension (Manifest V2) |
| Frontend | Vanilla HTML, CSS, JavaScript (no build step), Web Audio |
| Windows integration | pywin32, psutil, ctypes (Job Objects, window hooks), PowerShell |
| Deployment | Batch/PowerShell launcher, portable Python runtime, GitHub-based auto-updater |

## Running It

1. Copy `config/stores_accounts.sample.json` to `config/stores_accounts.json` and fill in your own store accounts (this file is git-ignored).
2. Double-click `start.bat`. The dashboard opens on the left and the store browser on the right.
3. Log in to each store tab once. Sessions are saved and restored on restart.

See [`PROJECT_DOCUMENTATION.md`](PROJECT_DOCUMENTATION.md) for the full technical documentation.

## Author

**John Mhyk A. Magdangal** · [github.com/notmhyk](https://github.com/notmhyk)
