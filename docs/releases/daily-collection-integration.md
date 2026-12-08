# Daily collection integration — 2026-12-05

> 历史发布证据（2026-12-08归档）。仅用于追溯当时实现与验证，不作为当前操作指南；当前入口见[功能架构总览](../功能架构总览.md)。

Implemented on local branch zys and deployed to the existing production backend.
Mini program source remains local; no WeChat release or GitHub push was performed.

## Behavior

The daily page starts the independent campus media collector through
POST /api/wx/daily-reports/collect and polls GET /collect/{job_id}.
GET /collect/latest resumes progress after navigation. All routes require the
existing mini program authentication. Excel sample tasks are unrelated.
The start button prevents repeated taps; polling stops when the page is hidden.
Completion refreshes materials; failure and busy responses remain visible.

DAILY_COLLECTOR_URL is https://zhuiguang.click: the upstream sets Secure session
cookies, so the bridge uses HTTPS without weakening cookie or TLS validation.
DAILY_COLLECTOR_USERNAME and DAILY_COLLECTOR_PASSWORD reference the existing
operator account and exist only in the server's mode-600 .env file.
The bridge authenticates once per operation, sanitizes job responses, and never
returns upstream errors, cookies or credentials to the mini program.

Materials are persisted on the server. Completed job status is returned only after
its recent media rows have been archived transactionally in data/daily_materials.db
(override with DAILY_MATERIAL_DATABASE). Job IDs prevent repeated imports.
History and report generation read the original read-only snapshot plus this local
archive; neither makes an upstream network request. The existing five-minute
server snapshot sync continues independently, so collection data remains stored
even if the mini program is closed before completion. No history data is deleted.

Verified with upstream calls forced to fail: December 4 returned six materials in
118.2 ms, December 5 returned five in 105.8 ms on the production server. These are
backend material-read timings, not end-to-end phone latency. The phone still needs
one HTTPS request to the mini program backend.

## Source configuration

Merged config/daily_media_sources.json into the upstream media_board.board_items,
preserving the production-only original SJTU source. Totals: 19 university,
12 SJTU, 11 science/education entries. total_budget is 145 (sum of source limits),
so the appended sources are not starved by the original global result limit.
The JSON is a versioned manifest; the actual runtime configuration is campus.yaml.
No new scheduler was added; the existing production monitoring scheduler remains.
The upstream media job shares a crawl slot with opinion monitoring: HTTP 409 means
busy, and the user can retry later. It does not mean that Excel scraping is running.

## Real validation

- Wechat Devtools: POST collect HTTP 200; polling HTTP 200.
- Job crawl-20261205-220704 ran 22:07:04–22:09:26, completed successfully.
  Upstream summary: fetched_count 230, media_report_count 40, media_status success.
  The fetched count includes adapter candidates; it is not a claim of 230 new articles.
- New university sources including RUC, Tongji, Nankai, Xiamen, Shandong,
  Sichuan, Dalian Technology, Northeastern and ECUST produced candidates.
  Not every configured source produced recent eligible articles.
- SJTU official news produced two articles dated December 4; December 5 has no
  eligible SJTU article. Dates were not rewritten to fill the empty section.
- December 5 materials refreshed to include Nankai in the mini program.
- Real report generation HTTP 200; Word download HTTP 200. Saved DOCX validates
  with python-docx: 38,752 bytes, 20 paragraphs, title 网络信息舆情日报.
- Local public-network requests intermittently timed out while campus VPN was
  active. Polling recovered automatically. Material refresh succeeded after
  clicking Retry; the server-side collection had already completed normally.
- December 4 shows the full 1/3/2 selection including SJTU official news,
  Northeastern and Nankai. Generating this six-article report returned HTTP 200
  in 16.63 seconds; downloading its Word file returned HTTP 200 in 6.32 seconds.
- Domain validation remains enabled.
- 33 Python daily tests, 6 JS page-state tests and 87 existing wx API checks pass.

## Operations and rollback

Current production host is root@10.119.4.36 through campus VPN. The previous IPv6
address is obsolete according to the production CONTEXT.md. No SSH password is
stored in this repository. Backend service: harmful-sample-web; collector:
docker-campus-api-1. Backups are in /root/backups/daily-20261205 on the server.
Restore api_daily.py, sources.py and sample.env to their original locations to
roll back the bridge, remove the newly added collector.py if necessary, and
restart harmful-sample-web. Restore campus.yaml and restart campus-api only when
its active crawl jobs have finished. Existing data is not deleted by rollback.
