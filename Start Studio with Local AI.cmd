@echo off
setlocal
set "EVANS_LLM_PROVIDER=ollama"
if not defined EVANS_LLM_MODEL set "EVANS_LLM_MODEL=llama3.2:3b"
set "EVANS_LLM_BASE_URL=http://127.0.0.1:11434"
set "EVANS_LLM_ALLOW_REMOTE=false"
call "%~dp0Start Studio.cmd"
endlocal
