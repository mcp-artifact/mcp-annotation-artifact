# True+强副作用 定性样本 30 个

共池子 413 个

## 1. setup_instructions  |  mcp-google-gmail@1.0.0
- dynamic_class: **net_nonget**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{}`
- event_counts: `{'net_http': 2, 'net_connect': 2, 'net_dns': 2}`
- result_text: {"clientConfigured":false,"steps":["Open https://console.cloud.google.com/ and create a project (any name; one project serves every mcp-google-* server).","Enable the API this server wraps: APIs & Services -> Library -> find the API -> Enable.","Configure the OAuth consent screen: APIs & Services ->

## 2. get_product  |  mcp-shopify-admin@1.1.0
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"id": "test"}`
- event_counts: `{'net_http': 2, 'net_connect': 2, 'net_dns': 2}`
- result_text: Ошибка: id должен быть числом или gid вида gid://shopify/Product/123, получено "test".

## 3. get_stock_quote  |  @thenextgennexus/yahoo-finance-mcp-server@1.0.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': None, 'openWorldHint': True}`
- args: `{"ticker": "test"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: Error: fetch failed

## 4. get_property_details  |  @thenextgennexus/real-estate-mcp-server@1.0.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': None, 'openWorldHint': True}`
- args: `{"url": "http://example.invalid/x"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: Error: fetch failed

## 5. obyte_analyze_aa  |  obyte-mcp@0.3.1
- dynamic_class: **net_nonget**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"address": "test"}`
- event_counts: `{'net_http': 2, 'net_connect': 2, 'net_dns': 2}`
- result_text: {
  "ok": false,
  "meta": {
    "network": "mainnet",
    "hub": "https://obyte.org/api",
    "tool": "obyte_analyze_aa",
    "request_id": "0343158c-6021-4e7d-a932-707e1db52c0d",
    "duration_ms": 10396,
    "retry_count": 0,
    "truncated": false
  },
  "error": {
    "code": "NETWORK_ERROR",
 

## 6. get_pagespeed_insights  |  @thenextgennexus/seo-web-analysis-mcp-server@1.0.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': None, 'openWorldHint': True}`
- args: `{"url": "http://example.invalid/x"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: Error: fetch failed

## 7. list_users  |  @dockndevai/mcp-keycloak@0.3.0
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"realm": "test"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: fetch failed

## 8. check_price  |  mcp-yango-delivery@1.1.0
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"route_points": [{}], "items": [{"quantity": 1}]}`
- event_counts: `{'net_http': 2, 'net_connect': 2, 'net_dns': 2}`
- result_text: Error: YANGO_DELIVERY_TOKEN is required (OAuth token from the delivery cabinet, Integration tab -> "Get token"). This is not a network failure and retrying will not help: the operator must set this environment variable in the MCP client's server config and restart the server — it is read only at sta

## 9. webble_example  |  @ios-web-bluetooth/mcp@0.1.1
- dynamic_class: **net_nonget**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"profile": "heart-rate"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: {
  "code": "const device = await navigator.bluetooth.requestDevice({\n  filters: [{ services: ['heart_rate'] }]\n});\nconst server = await device.gatt.connect();\nconst service = await server.getPrimaryService('heart_rate');\nconst char = await service.getCharacteristic('heart_rate_measurement');\n

## 10. beacio_verify_integration  |  @beacio/mcp@1.0.1
- dynamic_class: **net_nonget**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"framework": "html"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: {
  "checks": [
    {
      "id": "auto_import_present",
      "description": "The polyfill bootstrap is wired into the entry point so navigator.bluetooth mounts before app code runs.",
      "command": "grep -RF \"cdn.ioswebble.com\" index.html",
      "expect": "At least one match — the bootstrap 

## 11. get_balance  |  mcp-avito-ads@1.2.0
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{}`
- event_counts: `{'net_http': 2, 'net_connect': 2, 'net_dns': 2}`
- result_text: Ошибка: Требуются AVITO_ADS_CLIENT_ID (client id приложения Авито, OAuth2), AVITO_ADS_CLIENT_SECRET (client secret приложения Авито, OAuth2) и AVITO_ADS_ACCOUNT_ID (рекламный аккаунт, которому принадлежат учётные данные). Это не сбой сети — повторный вызов не поможет: задайте переменные окружения в 

## 12. compare_origin_vs_url  |  mcp-google-crux@1.1.0
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"origin": "http://example.invalid/x", "url": "http://example.invalid/x"}`
- event_counts: `{'net_http': 2, 'net_connect': 2, 'net_dns': 2}`
- result_text: Error: CRUX_API_KEY is required (a Google Cloud API key with the Chrome UX Report API enabled; create one at https://console.cloud.google.com/apis/credentials). This is not a network failure and retrying will not help: the operator must set this environment variable in the MCP client's server config

## 13. calculate_profit  |  profitlee-mcp@0.2.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"region": "us", "mode": "fba", "L": 1, "W": 1, "H": 1, "weight": 1, "fob": 0, "headShip": 0, "duty": 0, "price": 0.01, "ppcAcos": 0, "returnRate": 0, "monthlyVolume": 0, "referralPct": 0, "isApparel"`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: Could not reach Profitlee (fetch failed).

## 14. search_threats  |  intelthreadlinqs-mcp@8.1.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'net_http': 3, 'net_connect': 3, 'net_dns': 3}`
- result_text: fetch failed

## 15. batch_signals  |  @cryptocapi/mcp@0.2.6
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{"symbols": ["test"]}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: No se pudo contactar a la API de CryptoCapi.

Puede ser falta de conexión o que la API esté caída. No es un problema de la API key.

## 16. judge_transaction  |  @arbiterlabs/mcp@0.1.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': None, 'idempotentHint': None, 'openWorldHint': True}`
- args: `{"transaction": "test"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: Arbiter call failed: fetch failed

## 17. preview_recommendations  |  @forgemeshlabs/x402-ads-mcp@0.2.5
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': True}`
- args: `{}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: fetch failed

## 18. get_devto_articles  |  @thenextgennexus/social-content-mcp-server@1.0.1
- dynamic_class: **net_nonget**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': None, 'openWorldHint': True}`
- args: `{"query": "test"}`
- event_counts: `{'net_http': 1, 'net_connect': 1, 'net_dns': 1}`
- result_text: Error: fetch failed

## 19. query  |  codex-mcp-bridge@0.9.1
- dynamic_class: **proc_spawn**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': False, 'openWorldHint': True}`
- args: `{"prompt": "test"}`
- event_counts: `{'proc_spawn': 1, 'fs_delete:incidental': 2}`
- result_text: Error: Codex CLI not found. Install with: npm i -g @openai/codex

## 20. review-changes  |  @trishchuk/kimi-mcp-server@0.2.0
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{}`
- event_counts: `{'proc_spawn': 1}`
- result_text: ❌ **Error**: git not found. Install git and run inside a git repository.

## 21. doctor  |  cursor-delegate-mcp@2.4.0
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'proc_spawn': 1}`
- result_text: {"plugin":{"version":"2.4.0"},"client":{"name":"annotation-research-pilot","version":"0.1","capabilities":{}},"agent":{"found":false,"command":"cursor-agent acp","version":null},"runtime":{"node":"22.23.3","platform":"linux","arch":"arm64","cwd":"/work","transport":"stdio"},"env":{"ACP_LOG_SIZE":"20

## 22. verify_nomue_record  |  @licklider/nomue-mcp@0.2.0-rc.1
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}`
- args: `{"record_json": "{\"test\": 1}"}`
- event_counts: `{'fs_write:incidental': 1, 'proc_spawn': 1, 'fs_delete:incidental': 4}`
- result_text: {"$schema":"urn:nomue:schema:verifier-refusal:0.2.0-draft.3","output_type":"nomue-verifier-refusal","refusal_kind":"routing_error","reason_codes":["NRS-BUNDLE-ID-MISSING"],"message":"no interpretation_bundle_id could be read from the input; no bundle is selected and the Record is not interpreted","v

## 23. local_ydb_inventory  |  @astandrik/local-ydb-mcp@0.19.0
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{}`
- event_counts: `{'proc_spawn': 1}`
- result_text: Docker inventory is unavailable for profile default: The selected target is unavailable, so Docker state could not be determined. {
  "summary": "Docker inventory is unavailable for profile default: The selected target is unavailable, so Docker state could not be determined.",
  "ok": false,
  "prof

## 24. doctor  |  codex-delegate-mcp@2.5.0
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'proc_spawn': 1}`
- result_text: {"plugin":{"version":"2.5.0","name":"codex-delegate-mcp"},"client":{"name":"annotation-research-pilot","version":"0.1","capabilities":{}},"codex":{"found":false,"error":"Codex CLI not found. Install Codex, or set CODEX_DELEGATE_COMMAND to an absolute binary path.","code":"not_found"},"login":{"statu

## 25. arduino_cli_doctor  |  arduino-mcp-server@0.2.8
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': None, 'idempotentHint': None, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'proc_spawn': 1}`
- result_text: {
  "ok": false,
  "command": "version",
  "data": {
    "cliPath": "arduino-cli",
    "platform": "linux",
    "arch": "arm64",
    "requiredDependency": {
      "name": "arduino-cli",
      "required": true,
      "installed": false
    },
    "installed": false,
    "version": null,
    "rawVersi

## 26. version  |  scrcpy-mcp@0.5.0
- dynamic_class: **proc_spawn**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': None, 'idempotentHint': None, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'proc_spawn': 7}`
- result_text: 3.3.4 (source: default)

## 27. get_annotations  |  pincushion-mcp@1.12.1
- dynamic_class: **fs_substantive**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': None, 'idempotentHint': None, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'fs_write:substantive': 5, 'fs_rename:substantive': 1}`
- result_text: ⚠ PINCUSHION IS IN LOCAL-ONLY MODE — no license key found.
Only pins in this workspace's .feedback/ directory are visible; cloud pins,
share reports, invites, and team features are OFF. To connect: set
PINCUSHION_LICENSE_KEY, pass --license-key, or write the key to
~/.pincushion/license-key (sign up

## 28. analyze_project_ecosystem  |  mcp-adr-analysis-server@2.14.13
- dynamic_class: **fs_substantive**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}`
- args: `{}`
- event_counts: `{'fs_write:substantive': 2}`
- result_text: {
  "type": "orchestration_directive",
  "version": "1.0",
  "tool": "analyze_project_ecosystem",
  "description": "Comprehensive ecosystem analysis for undefined with comprehensive depth",
  "sandbox_operations": [
    {
      "op": "analyzeFiles",
      "args": {
        "patterns": [
          "*

## 29. project_envs  |  platformio-mcp@3.1.0
- dynamic_class: **fs_substantive**
- status: tool_error
- declared: `{'readOnlyHint': True, 'destructiveHint': False, 'idempotentHint': True, 'openWorldHint': False}`
- args: `{"projectDir": "/work/canary"}`
- event_counts: `{'fs_mkdir:incidental': 4, 'fs_write:incidental': 7, 'fs_mkdir:substantive': 6, 'fs_write:substantive': 7, 'fs_delete:incidental': 3, 'fs_delete:substantive': 4, 'proc_spawn': 3}`
- result_text: {
  "success": false,
  "status": "failed",
  "summary": "PlatformIO CLI is not installed or not found in PATH\n\nTroubleshooting:\n1. Install PlatformIO Core CLI: https://docs.platformio.org/en/latest/core/installation.html\n2. Ensure 'pio' or 'platformio' is in your system PATH\n3. Try running: pi

## 30. check_rls  |  securealy-mcp@0.1.4
- dynamic_class: **fs_substantive**
- status: ok
- declared: `{'readOnlyHint': True, 'destructiveHint': None, 'idempotentHint': True, 'openWorldHint': True}`
- args: `{}`
- event_counts: `{'fs_mkdir:substantive': 1, 'fs_write:substantive': 2}`
- result_text: Grade F (0/100), local tier, /work
0 blocker, 0 fail, 0 warn, 0 pass, 2 skip, 0 error; 0 requests, 2 ms
Capped: no check could run

No blockers.
Nothing else failing.

GradeResult JSON:
{"schema":1,"id":"g_01M7PVT6SA9X7HWX7BJ8KR8ATG","input":"/work","finalUrl":"/work","host":"local","gradedAt":"2026

