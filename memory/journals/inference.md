# Diario Episódico — `inference` (Qwen4 Local Antigravity)

Descubrimientos técnicos verificados y trampas semánticas del ámbito `inference`.

---

## [QW4-EP-001] Calibracion y benchmarks Fase 0 de Qwen4-35B-A3B (UD-IQ3_XXS) en RTX 5070 Ti
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `inference`
- **Entorno / Herramientas:** `Windows 11 Pro, i7-14700KF, 31.76 GB RAM, RTX 5070 Ti 16 GB (Driver 621.47 / CUDA 13.5), pantalla 4K, llama.cpp b12977, Qwen4-35B-A3B-UD-IQ3_XXS + mmproj-F16.gguf`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** Necesidad de calibrar reparto VRAM/RAM y validar velocidad, vision, reasoning_effort y tool calling en Fase 0 antes de construir el backend/frontend de Antigravity local.
- **Trampa Semántica (Hipótesis Descartadas):** Asumir que --spec-type draft-mtp siempre acelera (con --n-cpu-moe 28 fue mas lento: 58.86 vs 63.51 tok/s) o que -ngl 99 sin limite cabe en 16 GB VRAM con pantalla 4K activa. Tambien evitar interpretar llamadas validas a grep_search/read_file previas a edit_file en prompts sin contexto previo como errores de formato JSON (--jinja produjo 20/20 tool_calls JSON validos).
- **Causa Raíz:** Con escritorio 4K + navegador/apps consumiendo ~3.6-3.9 GB VRAM y ~12.9 GB RAM de partida, -ngl 99 sin --n-cpu-moe satura VRAM; ademas, con 28 capas MoE en CPU el cabezal MTP introduce sobrecarga de ancho de banda mayor que la ganancia especulativa y consume ~1.2 GB VRAM/RAM extra. Por otro lado, los archivos mmap de PLE (20.5B) van ocupando cache de RAM durante la sesion hasta dejar ~0.72 GB libres si el escritorio ya parte de 12.9 GB usados.
- **Solución Determinista:** Usar llama.cpp b12977 CUDA 13.5 + cudart con: -np 1 --n-cpu-moe 28 -ngl 99 --load-mode mmap --lazy-mode on -ot per_layer_token_embd=CPU --flash-attn on --jinja --reasoning-format deepseek. Desactivar MTP (--spec-type draft-mtp) por defecto con offload CPU alto, ya que MTP OFF rinde 63.51 tok/s vs 58.86 tok/s y libera ~1.2 GB VRAM. Redimensionar capturas 4K a <=1280 px antes de enviarlas por image_url.
- **Evidencia de Verificación (Provenance):** Ejecucion real de scripts/calibrate_vram.py y scripts/benchmark_qwen4.py el 2026-12-04: benchmarks/phase0_report.json, benchmarks/phase0_results.md y logs/calibrate_ncmoe_28.log (exit_code=0, zero llama-server processes left).

---

## [QW4-EP-006] Truncado por max_tokens=2048 en tool_calls largos, fallo Jinja en reintento y telemetria de progreso en vivo
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `inference`
- **Entorno / Herramientas:** `Windows 11 Pro, llama.cpp b12977 (--jinja), FastAPI backend + React/Vite frontend en vivo (sesion pruebaFeed)`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** El agente quedaba aparentemente colgado mas de 30s escribiendo un backend largo y terminaba sin responder tras truncarse el JSON de write_file.
- **Trampa Semántica (Hipótesis Descartadas):** Asumir que max_tokens=2048 basta para write_file de archivos medianos/grandes o que reenviar tool_calls truncados en el historial del turno de recuperacion es inocuo con --jinja.
- **Causa Raíz:** max_tokens=2048 trunco una llamada grande a write_file a mitad del JSON; al reenviar ese JSON truncado en assistant.tool_calls en la siguiente iteracion, el parser --jinja de llama-server devolvio error HTTP, y ademas el cliente SSE silenciaba los fragmentos de tool_calls hasta el final del turno.
- **Solución Determinista:** Elevar max_output_tokens a 8192, emitir eventos llm_phase y tool_call_progress cada 150 chars desde llm_client.py, sanitizar argumentos JSON truncados en _build_llm_messages antes de reenviar historial a llama-server (--jinja), y mostrar fase, reloj en vivo, progreso de tool_calls y /slots is_processing en el frontend.
- **Evidencia de Verificación (Provenance):** Diagnosticado en vivo sobre sesion 15b4208f5ef34605b7db7d5cde4acfec (completion_tokens=2048, 8073 chars en write_file truncado) y verificado tras el fix con 11 passed + 1 skipped en pytest (1.97s), tsc + vite build (1.10s) y GET /api/telemetry en vivo devolviendo llama_is_processing.

---

## [QW4-EP-012] Recalibracion en RTX 5090 (32 GB) con UD-IQ4_XS: nucleo entero en GPU, MTP ON gana y el tool calling estricto no mejora
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-07`
- **Ámbito:** `inference`
- **Entorno / Herramientas:** `Windows 11, Core Ultra 9 285K, 127.71 GB RAM, RTX 5090 32 GB (Driver 610.88 / CUDA 13.5), llama.cpp b12977, Qwen4-35B-A3B-UD-IQ4_XS + mmproj-F16.gguf`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** calibrate_vram.py tenia fijado UD-IQ3_XXS y nunca probaba menos de --n-cpu-moe 8; benchmark_qwen4.py sobrescribia phase0_report.json y phase0_results.md de la 5070 Ti; start_llama.ps1 ignoraba config/llama_profile.json; criterio de tool calling en rojo (16/20) en la Fase 0 original.
- **Trampa Semántica (Hipótesis Descartadas):** Asumir que una cuantizacion mayor (UD-IQ4_XS) corrige el 80 % de tool calling: da 15/20 en "herramienta esperada" (identico en 4 ejecuciones) y 20/20 llamadas validas. Los fallos son inspeccion previa (grep_search/read_file antes de edit_file sobre un archivo no leido, mas un list_dir antes de un read_file), no JSON invalido. Tampoco generalizar "MTP OFF es mas rapido" (EP-001): con todo el nucleo en GPU, MTP ON rinde 210.62 vs 189.22 tok/s.
- **Causa Raíz:** La metrica estricta de la suite penaliza inspeccionar antes de editar y es independiente de la cuantizacion. La perdida con MTP en la 5070 Ti venia del offload de 28 capas MoE a CPU, no del cabezal MTP. En 32 GB el shard 1 de IQ4_XS (20.5 GB) + mmproj + KV-cache cabe entero en VRAM.
- **Solución Determinista:** scripts/download_models.py --variant UD-IQ4_XS (el shard 2 es identico byte a byte al de UD-IQ3_XXS, sha256 419b9385...); scripts/calibrate_vram.py --variant UD-IQ4_XS --profile-out config/llama_profile.local.json (prueba primero 0 capas en CPU si shard 1 + mmproj + 4 GB de reserva caben en la VRAM libre); scripts/benchmark_qwen4.py --profile ... --tag ... (reportes con sufijo y dos metricas de tool calling: llamada valida y herramienta esperada). Perfil local: --n-cpu-moe 0, MTP ON, ctx 131072. start_llama.ps1 y backend/app/config.py usan config/llama_profile.local.json (sin versionar) si existe.
- **Evidencia de Verificación (Provenance):** benchmarks/phase0_report_rtx5090_ud-iq4_xs.json y phase0_results_rtx5090_ud-iq4_xs.md del 2026-12-07: VRAM 22.75 GB en carga y 23.14 GB pico vision, RAM libre minima 86.66 GB, 210.62 tok/s (MTP ON), vision 4/4, 64K OK. Sonda ctx 131072 con prompt de 100965 tokens: aguja encontrada, 6941.6 tok/s prefill, 180.8 tok/s gen, 26642 MiB VRAM usados. sha256 de los 3 GGUF y los 2 zips de llama.cpp verificados; pytest 17 passed + 1 skipped; GET /api/telemetry devolviendo ctx_size=131072, n_cpu_moe=0 y mtp_enabled=true; zero procesos llama-server residuales.
