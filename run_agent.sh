cd "$(dirname "$0")"

output=$(pgrep ollama)

we_started_ollama=false

if [[ -n "$output" ]]; then
  echo "ollama is running baby, id: $output"
else
  echo 'Ollama is not running, i will start it for you'
  ollama serve > /dev/null 2>&1 &
  sleep 5
  we_started_ollama=true
fi

# clear log from previous run, then run the agent (unbuffered so logs appear live)
> agent_logs.txt
PYTHONUNBUFFERED=1 .venv/bin/python -u python/agent.py >> agent_logs.txt 2>&1
agent_exit=$?

# shut down ollama only if we started it
if [[ "$we_started_ollama" == true ]]; then
  echo 'Agent finished, stopping Ollama...'
  pkill ollama
fi

exit $agent_exit