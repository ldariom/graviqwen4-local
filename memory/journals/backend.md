# Diario Episódico — `backend` (Qwen4 Local Antigravity)

Descubrimientos técnicos verificados y trampas semánticas del ámbito `backend`.

---

## [QW4-EP-003] Arquitectura backend FastAPI + agente local Qwen4 y fix FastAPI 0.165.1 telemetry
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `backend`
- **Entorno / Herramientas:** `Windows 11 Pro, Python 3.12.16 (uv venv en backend/.venv), FastAPI 0.165.1, opentelemetry-api 1.46.0, pytest 9.2.0, llama.cpp b12977 CUDA 13.5, Qwen4-35B-A3B UD-IQ3_XXS`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** TypeError: get_logger() takes 1 positional argument but 3 positional arguments were given al invocar endpoints ASGI en FastAPI 0.165.1 y ModuleNotFoundError: No module named 'app' al lanzar pytest desde la raiz.
- **Trampa Semántica (Hipótesis Descartadas):** Suponer que FastAPI(...) sin argumentos funciona sin errores cuando resuelve dependencias recientes (0.165.1 + opentelemetry-api 1.46.0), o que uv run --project backend resuelve imports de app sin ajustar pythonpath/directory.
- **Causa Raíz:** FastAPI 0.165.1 activa por defecto middleware de telemetria que invoca opentelemetry._logs.get_logger con 3 argumentos posicionales incompatibles con opentelemetry-api 1.46.0 (TypeError en TestClient/ASGI). Ademas, ejecutar pytest desde la raiz sin pythonpath=["."] impedia importar el paquete app.
- **Solución Determinista:** Pasar telemetry={"tracing": False, "metrics": False, "logs": False, "operation_spans": False} al instanciar FastAPI(...) en app/main.py, y configurar pythonpath=["."] en backend/pyproject.toml mas tests/conftest.py. Para el agente local, usar system prompt determinista sin datos volatiles para maximizar Prefix Caching en llama-server (MTP OFF, --n-cpu-moe 28).
- **Evidencia de Verificación (Provenance):** Verificado tras edicion final: 9 passed + 1 skipped en suite unitaria/integracion (1.41s) y 1 passed en test_e2e_live_qwen4.py (25.83s, RUN_LIVE_QWEN4=1), con zero procesos llama-server/uvicorn residuales.

---

## [QW4-EP-007] NotImplementedError en asyncio.create_subprocess_exec bajo uvicorn --reload en Windows y aprobaciones huerfanas
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `backend`
- **Entorno / Herramientas:** `Windows 11 Pro, Python 3.12.16, uvicorn --reload (SelectorEventLoop), FastAPI + SQLite + WebSocket`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** Qwen4 reporta NotImplementedError al invocar run_command desde el backend con uvicorn --reload en Windows, y las tarjetas pendientes quedan inactivas al pulsar Ejecutar.
- **Trampa Semántica (Hipótesis Descartadas):** Suponer que asyncio.create_subprocess_exec funciona en Windows bajo uvicorn solo porque funciono en pytest (pytest-asyncio usa ProactorEventLoop por defecto en Windows, mientras que uvicorn --reload fuerza SelectorEventLoop).
- **Causa Raíz:** En Windows, uvicorn --reload arranca bajo asyncio.SelectorEventLoop donde asyncio.create_subprocess_exec lanza NotImplementedError; ademas, al quedar filas pending en SQLite sin Future vivo tras un error o recarga, el endpoint de decision solo resolvia futures en memoria sin ejecutar ni actualizar la BD.
- **Solución Determinista:** Ejecutar comandos PowerShell mediante subprocess.run dentro de asyncio.to_thread (helper execute_powershell_command en tools.py) en lugar de asyncio.create_subprocess_exec, e implementar fallback en REST/WS (handle_command_decision y handle_diff_decision) para ejecutar o rechazar aprobaciones huerfanas en estado pending tras reinicios/errores.
- **Evidencia de Verificación (Provenance):** Verificado con pytest (13 passed, 1 skipped) incluyendo test_run_command_works_on_windows_selector_event_loop y test_orphaned_pending_command_approval_can_be_executed_and_rejected, mas healthcheck del servidor en vivo en 127.0.0.1:8000.

---

## [QW4-EP-008] Fuga de .venv de uv hacia subprocesos del usuario, reinicio de uvicorn --reload y reconexion WS
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `backend`
- **Entorno / Herramientas:** `Windows 11 Pro, uv run --directory backend, uvicorn --reload, Python 3.13 sistema + backend/.venv (Python 3.12 sin pip), React + Vite`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** python -m pip falla dentro de run_command y python -m ensurepip provoca WS Sin sesion dejando la aprobacion colgada; ademas Ctx mostraba 221.757/32.768 (100%).
- **Trampa Semántica (Hipótesis Descartadas):** Ejecutar subprocesos del proyecto del usuario heredando PATH/VIRTUAL_ENV de uv run o lanzar uvicorn --reload sin --reload-dir app cerca de un .venv.
- **Causa Raíz:** uv run inyecta backend/.venv (sin pip) en PATH y VIRTUAL_ENV; al ejecutar python -m ensurepip en el proyecto del usuario modifico backend/.venv y disparo un reinicio completo de uvicorn --reload (que vigilaba todo backend/), cortando el WebSocket en mitad del comando. Ademas TelemetryBar mostraba total_prompt_tokens acumulado.
- **Solución Determinista:** Limpiar VIRTUAL_ENV, UV_PROJECT_ENVIRONMENT y entradas de backend/.venv en PATH mediante _clean_child_env() antes de lanzar subprocess.run en execute_powershell_command, acotar uvicorn --reload con --reload-dir backend/app en start_backend.ps1, anadir reconexion automatica WS en App.tsx y mostrar en TelemetryBar los prompt_tokens del ultimo turno en lugar del acumulado historico.
- **Evidencia de Verificación (Provenance):** Verificado con pytest (14 passed, 1 skipped, incluyendo test_clean_child_env_strips_backend_venv_and_exposes_system_pip), tsc + vite build (1.01s) y healthcheck vivo en 127.0.0.1:8000.

---

## [QW4-EP-009] Bucle repetitivo por perdida del turno user tras compactacion (history[-4:]) y breaker anti-duplicados
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `backend`
- **Entorno / Herramientas:** `Windows 11 Pro, FastAPI + SQLite WAL + React/Vite en sesion real pruebaFeed (Qwen4-35B-A3B UD-IQ3_XXS)`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** El agente repite exactamente el mismo comando (requests.get a dummyjson) decenas de veces pidiendo permiso cada vez y luego se detiene sin mensaje final.
- **Trampa Semántica (Hipótesis Descartadas):** Usar un slice fijo como history[-4:] cuando compacted_summary esta activo sin fijar un cursor (compacted_before_rowid) ni garantizar la presencia del turno user activo.
- **Causa Raíz:** Tras dispararse una compactacion previa, _build_llm_messages recortaba invariablemente history[-4:] en cada iteracion, eliminando el ultimo mensaje de usuario y dejando solo los 4 mensajes assistant/tool mas recientes. Sin meta ni objetivo visible, Qwen4 repetia el mismo run_command 20 veces seguidas hasta agotar max_iterations y detenerse en silencio.
- **Solución Determinista:** Persistir compacted_before_rowid en sessions (storage.py) para recortar solo mensajes anteriores al ultimo turno user activo en _build_llm_messages (evitando history[-4:]), anadir detector de tool_calls consecutivos identicos en agent_loop.py (error sintetico en la 2a llamada y loop_detected en la 3a), y mostrar avisos de max_iterations / loop_detected en App.tsx.
- **Evidencia de Verificación (Provenance):** Verificado con pytest (15 passed, 1 skipped, incluyendo test_auto_compaction_triggers_at_threshold y test_duplicate_tool_call_loop_breaker), tsc + vite build (1.08s) y healthcheck vivo en 127.0.0.1:8000.

---

## [QW4-EP-010] Resumen final persistido al agotar max_iterations/bucle y desacoplo de desconexion WS
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-04`
- **Ámbito:** `backend`
- **Entorno / Herramientas:** `Windows 11 Pro, FastAPI + SQLite + WebSocket en sesion real pruebaFeed (166 mensajes, 52 mensajes tras el ultimo user)`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** El agente se detiene tras muchos pasos dejando la sesion parada sin mensaje final visible ni explicacion tras recargar la pagina.
- **Trampa Semántica (Hipótesis Descartadas):** Emitir unicamente un evento WebSocket run_finished cuando se agota max_iterations sin persistir un mensaje assistant en SQLite, y acoplar la vida del turno agéntico a una sola conexion WebSocket.
- **Causa Raíz:** Al alcanzar max_iterations=20 inspeccionando codigo, el bucle salia sin guardar ningun mensaje final de assistant en SQLite (dejando un ultimo mensaje tool); ademas, cualquier recarga de pagina o desconexion WS disparaba orchestrator.cancel_session en el finally de session_ws.
- **Solución Determinista:** Subir max_iterations por defecto a 30 en config.py, anadir _finalize_interrupted_turn en agent_loop.py para generar y guardar siempre un mensaje final del asistente en SQLite cuando termina por max_iterations o loop_detected, y quitar cancel_session del bloque finally de session_ws en main.py para que un F5 o reconexion WS nunca aborte un turno activo.
- **Evidencia de Verificación (Provenance):** Verificado con pytest (16 passed, 1 skipped, incluyendo test_duplicate_tool_call_loop_breaker y test_max_iterations_persists_final_summary_message) y healthcheck vivo en 127.0.0.1:8000.

---

## [QW4-EP-011] El system prompt pedia `; ... $LASTEXITCODE` y la allowlist rechaza cualquier `;`: aprobaciones manuales innecesarias y E2E colgado 10 min
- **Estado:** `VERIFIED`
- **Fecha:** `2026-12-07`
- **Ámbito:** `backend`
- **Entorno / Herramientas:** `Windows 11, RTX 5090 32 GB, llama.cpp b12977 CUDA 13.5, Qwen4-35B-A3B UD-IQ3_XXS y UD-IQ4_XS, FastAPI + SQLite, test_e2e_live_qwen4.py con RUN_LIVE_QWEN4=1, Python de sistema sin pytest`
- **Ocurrencias:** `1`
- **Regla Promovida:** `Ninguna`
- **Síntoma / Log Exacto:** Con UD-IQ4_XS, test_e2e_live_qwen4.py tarda 616 s y falla en assert any(c["exit_code"] == 0 and "pytest" in c["command"] ...); en SQLite el comando python -m pytest; echo "EXIT: $LASTEXITCODE" queda rejected justo 600 s despues de proponerse. Con UD-IQ3_XXS el primer python -m pytest pasa, pero el agente lanza despues un python -m pytest; $LASTEXITCODE redundante que tambien exige aprobacion.
- **Trampa Semántica (Hipótesis Descartadas):** Culpar al modelo o a la cuantizacion (el agente corrige calc.py en segundos con ambas), o relajar is_readonly_command para aceptar `;`. Tampoco fiarse de una unica ejecucion E2E en verde: con el prompt antiguo y el perfil de referencia 1 de cada 6 turnos sale limpio. Ni asumir que el python del PATH del usuario tiene pytest porque el .venv del backend si lo tiene: _clean_child_env lo elimina a proposito (EP-008).
- **Causa Raíz:** La regla 3 de build_system_prefix ("usa `;` y comprueba `$LASTEXITCODE`") inducia a encadenar con `;`, y is_readonly_command descarta cualquier comando con metacaracteres, asi que un pytest de solo lectura pasaba a requerir aprobacion humana. Sin humano, wait_for_command espera 600 s y lo registra como rechazado por el usuario. Ademas el test E2E dependia, sin declararlo, de pytest en el Python del sistema, y el comando del README apuntaba a una ruta inexistente (.\backend\tests combinado con --directory .\backend).
- **Solución Determinista:** Reescribir la regla 3 en agent_loop.py: un unico comando por llamada, el resultado de run_command ya incluye exit_code/stdout/stderr, no anadir `; echo $LASTEXITCODE`, encadenar con `;` solo si es imprescindible. La allowlist no cambia. En el test E2E: timeout de aprobacion de 15 s (functools.partial sobre approvals.wait_for_command) y pytest.skip con mensaje claro si python -m pytest --version falla en el entorno limpio del usuario. Corregir la ruta del comando E2E en README.md.
- **Evidencia de Verificación (Provenance):** A/B del turno 1 del E2E (regla antigua vs nueva, temperature 0.1), turnos que exigieron aprobacion manual: UD-IQ3_XXS con --n-cpu-moe 28 -> 5/6 vs 0/6; UD-IQ3_XXS todo en GPU -> 8/8 vs 0/8; UD-IQ4_XS todo en GPU -> 8/8 vs 0/8 (calc.py corregido en los 44 turnos). test_e2e_live_qwen4.py: 1 failed en 616.15 s antes (UD-IQ4_XS); despues 1 passed en 22.96 s con el perfil de referencia (UD-IQ3_XXS, --n-cpu-moe 28) y 1 passed en 16.87 s con UD-IQ4_XS, con python -m pytest autoaprobado y exit_code 0; 1 skipped en 0.70 s sin pytest en el PATH; suite 16 passed + 1 skipped.
