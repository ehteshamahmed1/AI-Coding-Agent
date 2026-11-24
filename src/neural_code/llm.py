import os
import json
import subprocess
from dotenv import load_dotenv
from openai import OpenAI

load_dotenv()

client = OpenAI(
    base_url="https://openrouter.ai/api/v1",
    api_key=os.environ["OPENROUTER_API_KEY"],
)

MODEL = "deepseek/deepseek-chat"  # use any model name from openrouter.ai/models

SYSTEM_PROMPT = """You are a coding assistant running on Windows (cmd.exe).
You have tools. When the user asks about their files or computer, ALWAYS use a
tool to find out. Never guess and never make up example output.
Use Windows commands (dir, type, cd), not Linux ones.
Never ask the user to paste a file or its contents. Use read_file or dir to find
and read it yourself. Relative paths start from the current working folder.
When asked to create or edit a file, call write_file directly. Do not ask for
confirmation first, because the program asks the user for permission itself."""
SKILLS_DIR = os.path.join(os.path.dirname(os.path.abspath(__file__)), "skills")


def load_skills():
    """Build a short list of the available skills for the system prompt."""
    if not os.path.isdir(SKILLS_DIR):
        return ""
    lines = []
    for folder in sorted(os.listdir(SKILLS_DIR)):
        path = os.path.join(SKILLS_DIR, folder, "SKILL.md")
        if not os.path.isfile(path):
            continue
        description = ""
        with open(path, "r", encoding="utf-8") as f:
            for line in f:
                if line.startswith("description:"):
                    description = line.split(":", 1)[1].strip()
                    break
        lines.append(f"- {folder}: {description} (full instructions: {path})")
    if not lines:
        return ""
    return (
        "\n\nYou have these skills. If a skill matches the task, FIRST read its "
        "SKILL.md file with the read_file tool, then follow it:\n" + "\n".join(lines)
    )


SYSTEM_PROMPT += load_skills()

tools = [
    {
        "type": "function",
        "function": {
            "name": "bash",
            "description": "Run a shell command and return its output.",
            "parameters": {
                "type": "object",
                "properties": {"command": {"type": "string"}},
                "required": ["command"],
            },
        },
    },
    {
        "type": "function",
        "function": {
            "name": "read_file",
            "description": "Read a text file and return its contents.",
            "parameters": {
                "type": "object",
                "properties": {"path": {"type": "string"}},
                "required": ["path"],
            },
        },
    },
        {
        "type": "function",
        "function": {
            "name": "write_file",
            "description": "Create or overwrite a text file with the given content.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "content": {"type": "string"},
                },
                "required": ["path", "content"],
            },
        },
    },
]


def run_bash(command):
    answer = input(f"Run this command? [y/n]: {command}\n> ").strip().lower()
    if answer != "y":
        return "The user denied permission to run this command."
    try:
        r = subprocess.run(
            command, shell=True, capture_output=True,
            text=True, errors="replace", timeout=30,
        )
    except subprocess.TimeoutExpired:
        return "Command timed out after 30 seconds."
    return (r.stdout + r.stderr) or "(no output)"


def read_file(path):
    try:
        with open(path, "r", encoding="utf-8", errors="replace") as f:
            return f.read()[:20000]  # cap the size so we don't flood the model
    except Exception as e:
        return f"Error reading file: {e}"

def write_file(path, content):
    answer = input(f"Write file '{path}' ({len(content)} characters)? [y/n]\n> ").strip().lower()
    if answer != "y":
        return "The user denied permission to write this file."
    try:
        with open(path, "w", encoding="utf-8") as f:
            f.write(content)
        return f"Wrote {len(content)} characters to {path}"
    except Exception as e:
        return f"Error writing file: {e}"

TOOL_FUNCTIONS = {
    "bash": lambda args: run_bash(args["command"]),
    "read_file": lambda args: read_file(args["path"]),
    "write_file": lambda args: write_file(args["path"], args["content"]),
}

messages = [{"role": "system", "content": SYSTEM_PROMPT}]

while True:
    user = input("Enter your prompt> ")
    if user.lower() in ("exit", "quit"):
        break
    messages.append({"role": "user", "content": user})

    # Agentic loop: repeat until the model stops asking for tools
    while True:
        reply = client.chat.completions.create(
            model=MODEL, messages=messages, tools=tools
        ).choices[0].message
        messages.append(reply)

        if not reply.tool_calls:
            print(reply.content)
            break

        for call in reply.tool_calls:
            args = json.loads(call.function.arguments)
            print(f"[tool] {call.function.name} {args}")
            result = TOOL_FUNCTIONS[call.function.name](args)
            messages.append({
                "role": "tool",
                "tool_call_id": call.id,
                "content": result,
            })