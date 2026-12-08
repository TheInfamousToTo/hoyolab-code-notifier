# Product

<!-- impeccable:product-schema 1 -->

## Platform

web

## Users

Primarily the maintainer: a homelab owner who runs the app on their own server (pi8, behind a Heimdall dashboard tile) and checks it now and then, from a desktop browser and from a phone. It is also published (GitHub, Docker Hub), so other self-hosters install it, but the confirmed priority is the owner's own use: dense and fast beats hand-holding.

## Product Purpose

Watches for new redemption codes for HoYoverse games and posts each new code once to the Discord webhooks that opted into that game. Success means a code reaches the right Discord channels soon after release, never twice, and the owner can confirm at a glance that the checker is running and what was sent.

## Positioning

A small self-hosted bridge from code sources to Discord, with per-webhook, per-game routing and a local record of every code it has sent.

## Operating Context

- Runs as a single Docker container (Flask + gunicorn, port 5050 on the host), configured entirely through this one web page or `config.json`.
- Code sources: api.ennead.cc for Genshin, Star Rail and Zenless; HoYoLab's official game pages (livestream codes) for all four games, and the only source for Petit Planet.
- Notifications are Discord webhook embeds with a per-game mascot name and avatar.
- Statistics come from the notifier's own history. The external statistics backend (hoyolab-backend.satrawi.com) adds a community row: anonymous installs, Discord channels and notifications across everyone running the notifier. That row is hidden when the backend is off or unreachable.

## Capabilities and Constraints

- Games: Genshin Impact, Honkai: Star Rail, Zenless Zone Zero, Petit Planet (keys `genshin`, `starrail`, `zenless`, `planet`). More HoYoverse games may be added later, so game lists must not be hard-wired in more places than necessary.
- Settings: check interval in seconds (minimum 60) and a timezone for expiration display.
- Webhooks: add, edit, delete, test, per-game toggles, and a per-webhook support reminder.
- Sent codes history per game, with expiration status where known (most codes have none).
- Actions: Check now, Clear history, Send support reminder (global).
- Statistics: total and per-game counts, 30-day frequency chart, CSV/JSON export.
- Petit Planet's web redemption page is planet.hoyoverse.com/en-us/redeem (launched with the game on 2026-12-04).
- Single HTML template (`templates/index.html`) with inline CSS and vanilla JS; no build step.

## Brand Commitments

- Name: "HoYoLab Code Notifier".
- Official HoYoverse game icons are used for each game.
- Support links must stay: GitHub Sponsors, Buy Me a Coffee, Ko-fi, star on GitHub, and the Genshin UID gift option, plus the support reminder actions.

## Evidence on Hand

Real data from the owner's instance: 118 Genshin, 5 Star Rail, 24 Zenless codes sent; two webhooks ("Main Webhook", "Utopian gamers"). No testimonials or usage numbers exist and none may be invented.

## Product Principles

1. Status first: whether the checker is running and when it last checked must be readable in one glance.
2. Routing is the core control: which webhook gets which game should be quick to read and change, on a phone too.
3. Every game is a first-class citizen; no game may be buried by another's volume.
4. Support asks stay present but never block or crowd the task.

## Accessibility & Inclusion

Usable one-handed on a phone: touch targets at least 44px, no hover-only controls.
