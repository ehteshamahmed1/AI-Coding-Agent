# AI Coding Agent

A command-line coding agent built from scratch in Python, with no frameworks. An LLM (DeepSeek via OpenRouter) uses tools to inspect, create and edit files and run commands, inside an agentic loop with safety controls.

Built by following the tutorial "Let's build a Coding Agent Harness from Scratch" by Neural Breakdown with AVB, then adapting it for Windows.

## Features
- Chat with conversation memory
- Agentic loop: the model calls tools until the task is done (30-step limit per turn)
- Tools: bash, read_file, write_file, string_replace, todo_write
- Skills: instruction files (SKILL.md) that the agent reads when needed
- TODO checklist printed while the agent works
- Late injection: date, working folder, git branch and TODOs added at the end of each call, which keeps the prompt prefix stable for caching
- Permissions: y/n approval for writes and risky commands, with an allowlist for read-only commands
- Sandbox: file tools are limited to the project folder
- Output capping: long tool output is cut and saved to a temp file, and big files are read in chunks
- Automatic retries on API rate limits (429)

## Setup
1. Install Python 3.11+, uv and Git
2. Clone this repo
3. Create a `.env` file in the project root containing: OPENROUTER_API_KEY=your-key
4. Run: cd src/neural_code, then: uv run python llm.py

## Known limitations
- The bash tool is protected by approval prompts, not by the sandbox
- How well skills are followed depends on the model

## Not built yet
Browser control, compaction, subagents.