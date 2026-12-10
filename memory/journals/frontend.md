# Diario Episódico — `frontend` (Qwen4 Local Antigravity)

Descubrimientos técnicos verificados y trampas semánticas del ámbito `frontend`.

---

## [QW4-EP-004] Frontend ligero React+Vite estilo Antigravity y selector nativo de carpetas Windows
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `frontend`
- **Entorno / Herramientas:** `Windows 11 Pro, Node v26.13.1, Vite 6.4.6, React 18.3.1, TypeScript 5.7.2, FastAPI backend 127.0.0.1:8000`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** TS2339: Property 'env' does not exist on type 'ImportMeta' durante tsc --noEmit y necesidad de selector nativo de carpetas Windows desde navegador local.
- **Trampa Semántica (Hipótesis Descartadas):** Omitir vite-env.d.ts cuando no se usa el scaffolding create-vite completo, o lanzar FolderBrowserDialog sin el flag -Sta en PowerShell.
- **Causa Raíz:** Sin src/vite-env.d.ts, TypeScript estricto no reconoce ImportMeta.env en api.ts; ademas FolderBrowserDialog de Windows Forms desde FastAPI requiere powershell -Sta para renderizar el dialogo nativo en primer plano.
- **Solución Determinista:** Frontend React 18 + Vite 6 + TypeScript 5.7 con proxy Vite /api -> 127.0.0.1:8000 y /ws -> ws://127.0.0.1:8000, archivo src/vite-env.d.ts para tipar import.meta.env, y endpoint backend POST /api/system/pick-folder ejecutando powershell -Sta con FolderBrowserDialog.
- **Evidencia de Verificación (Provenance):** Verificado tras ultima edicion: tsc --noEmit (0 errores), vite build en 986 ms generando frontend/dist/index.html (110.90 kB gzip JS), y pytest -v en backend (9 passed, 1 skipped).

---

## [QW4-EP-005] Reemplazo de FolderBrowserDialog por explorador web nativo (/api/system/browse)
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `frontend`
- **Entorno / Herramientas:** `Windows 11 Pro, FastAPI + uvicorn --reload, React + Vite 6, Chrome local en http://127.0.0.1:5173`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** Al pulsar Examinar en el modal Abrir carpeta desde el navegador, el boton quedaba en 'Abriendo...' indefinidamente y el proceso powershell.exe con FolderBrowserDialog permanecia colgado.
- **Trampa Semántica (Hipótesis Descartadas):** Intentar abrir dialogos GUI WinForms (FolderBrowserDialog) desde un subproceso de servidor web detras del navegador; aunque se use -Sta y TopMost, sin ventana propietaria visible el dialogo puede quedar oculto esperando interaccion infinitamente.
- **Causa Raíz:** Lanzar System.Windows.Forms.FolderBrowserDialog desde powershell.exe ejecutado en segundo plano por FastAPI pasando un Form oculto ($top sin Show()) provoca que el dialogo quede invisible/colgado detras del navegador bloqueando la UI.
- **Solución Determinista:** Reemplazar el dialogo externo FolderBrowserDialog por un explorador integrado dentro del modal React conectado al endpoint GET /api/system/browse (unidades de disco, accesos rapidos y listado directo de subcarpetas en Python).
- **Evidencia de Verificación (Provenance):** Verificado en vivo contra el backend activo http://127.0.0.1:8000/api/system/browse (14 subcarpetas y unidades C:\, W:\ devueltas al instante), 10 passed + 1 skipped en pytest (1.43s) y tsc + vite build limpio en 962ms.
