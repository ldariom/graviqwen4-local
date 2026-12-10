# Diario Episódico — `infra` (Qwen4 Local Antigravity)

Descubrimientos técnicos verificados y trampas semánticas del ámbito `infra`.

---

## [QW4-EP-002] Descarga robusta de GGUF grandes desde Hugging Face sin HF_TOKEN en Windows
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `infra`
- **Entorno / Herramientas:** `Windows 11 Pro, Python 3.13 + httpx via uv run, descarga de unsloth/Qwen4-35B-A3B-GGUF sin HF_TOKEN hacia C:\models\qwen4 (NVMe)`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** huggingface_hub falla con HTTP 429 en Xet CAS (xet_get) o se queda en 0 MB, y curl HTTP/2 se cuelga tras ~70 MB al bajar shards GGUF de 10-16 GB.
- **Trampa Semántica (Hipótesis Descartadas):** Pensar que HF_HUB_DISABLE_XET=1 o curl.exe por defecto bastan para bajar GGUF de 16 GB sin token; sin Range por bloques ni HTTP/1.1 + speed-limit el stream unico se cuelga o cae en latencia extrema.
- **Causa Raíz:** La API Xet CAS de huggingface_hub devuelve HTTP 429 Too Many Requests en descargas anonimas grandes, y las descargas HTTP/2 largas de un solo hilo sobre xet-bridge-us se estancan en sockets colgados tras ~70 MB o se limitan fuertemente.
- **Solución Determinista:** Usar scripts/download_models.py con httpx (http2=False), 4 hilos paralelos por Range de 32 MiB y refresco automatico de la URL firmada 302 del CDN de Hugging Face, con estado persistido en .chunks.json y verificacion exacta de bytes.
- **Evidencia de Verificación (Provenance):** Ejecucion verificada de scripts/download_models.py completando mmproj-F16.gguf (899283200 B), shard 1 (17214963808 B) y shard 2 (11520258240 B) con coincidencia exacta de tamano en C:\models\qwen4.
