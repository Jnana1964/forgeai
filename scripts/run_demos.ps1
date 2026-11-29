# Runs both demo factories end to end on Windows PowerShell. Run from the repo root with the venv active.
# Every run uses a judge from a different model family than its agent, and roles are spread so no Groq free tier
# model goes past its daily token quota (about 200K tokens per model per day).
python -m forgeai check
python -m forgeai build --brief demos/ship_spares/brief.txt --docs demos/ship_spares/docs --out runs/ship_spares --agent-model groq:qwen/qwen3.8-27b --judge-model groq:openai/gpt-oss-20b
python -m forgeai build --brief demos/hr_policy/brief.txt --docs demos/hr_policy/docs --out runs/hr_policy --judge-model groq:openai/gpt-oss-120b
