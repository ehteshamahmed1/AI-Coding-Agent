import os
import json
import subprocess
import time
import datetime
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
confirmation first, because the program asks the user for permission itself.
For any task with 3 or more steps, first call todo_write with a plan, then call it
again to update the statuses as you finish each step."""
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
                "properties": {"path": {"type": "string"}, "offset": {"type": "integer"}},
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
        {
        "type": "function",
        "function": {
            "name": "todo_write",
            "description": "Create or update the task list for a multi-step job. Always send the FULL list. Each item has 'task' and 'status' (pending, in_progress, or done).",
            "parameters": {
                "type": "object",
                "properties": {
                    "todos": {
                        "type": "array",
                        "items": {
                            "type": "object",
                            "properties": {
                                "task": {"type": "string"},
                                "status": {
                                    "type": "string",
                                    "enum": ["pending", "in_progress", "done"],
                                },
                            },
                            "required": ["task", "status"],
                        },
                    }
                },
                "required": ["todos"],
            },
        },
    },
        {
        "type": "function",
        "function": {
            "name": "string_replace",
            "description": "Replace every occurrence of old_string with new_string in an existing file. Prefer this over write_file for small edits.",
            "parameters": {
                "type": "object",
                "properties": {
                    "path": {"type": "string"},
                    "old_string": {"type": "string"},
                    "new_string": {"type": "string"},
                },
                "required": ["path", "old_string", "new_string"],
            },
        },
    },
]

WORKSPACE = os.path.abspath(os.getcwd())


def safe_path(path):
    """Return the full path if it is inside the workspace, otherwise None."""
    full = os.path.abspath(os.path.join(WORKSPACE, path))
    try:
        inside = os.path.commonpath([WORKSPACE, full]) == WORKSPACE
    except ValueError:  # different drive, e.g. D:\
        inside = False
    return full if inside else None

OUTPUT_CAP = 10000
TMP_DIR = os.path.join(WORKSPACE, ".agent_tmp")


def cap_output(text, label="output"):
    """Keep tool results small. Long text is cut and the full text is saved to a file."""
    if len(text) <= OUTPUT_CAP:
        return text
    os.makedirs(TMP_DIR, exist_ok=True)
    full_path = os.path.join(TMP_DIR, f"{label}_{int(time.time() * 1000)}.txt")
    with open(full_path, "w", encoding="utf-8") as f:
        f.write(text)
    rel = os.path.relpath(full_path, WORKSPACE)
    return (
        text[:OUTPUT_CAP]
        + f"\n\n[Output cut: showing {OUTPUT_CAP} of {len(text)} characters. "
        + f"Full text saved in {rel}. Use read_file with an offset to read more.]"
    )


def trim_old_tool_results():
    """Shrink big tool results from earlier turns. Called at the start of each new turn."""
    for m in messages:
        if isinstance(m, dict) and m.get("role") == "tool" and len(m.get("content", "")) > 500:
            m["content"] = "[Old tool output removed to save space. Run the tool again if you need it.]"

SAFE_COMMANDS = {"dir", "cd", "type", "echo", "where", "whoami", "findstr", "tree", "ver", "hostname"}
SAFE_GIT = {"status", "log", "diff", "show"}


def is_safe(command):
    """True only for simple read-only commands that stay inside the project."""
    cmd = command.strip()
    for bad in ["&", "|", ">", "<", "^", "%", "`", ":", ".."]:
        if bad in cmd:
            return False
    parts = cmd.split()
    if not parts:
        return False
    first = parts[0].lower()
    if first == "git":
        return len(parts) > 1 and parts[1].lower() in SAFE_GIT
    return first in SAFE_COMMANDS

def run_bash(command):
    if is_safe(command):
        print(f"(auto-approved) {command}")
    else:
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


def read_file(path, offset=0):
    full = safe_path(path)
    if full is None:
        return "Blocked: that path is outside the project folder."
    try:
        with open(full, "r", encoding="utf-8", errors="replace") as f:
            content = f.read()
    except Exception as e:
        return f"Error reading file: {e}"
    chunk = content[offset:offset + OUTPUT_CAP]
    end = offset + len(chunk)
    if end < len(content):
        chunk += f"\n\n[Showing characters {offset} to {end} of {len(content)}. Call read_file again with offset={end} to continue.]"
    return chunk


def write_file(path, content):
    full = safe_path(path)
    if full is None:
        return "Blocked: that path is outside the project folder."
    answer = input(f"Write file '{path}' ({len(content)} characters)? [y/n]\n> ").strip().lower()
    if answer != "y":
        return "The user denied permission to write this file."
    try:
        os.makedirs(os.path.dirname(full), exist_ok=True)
        with open(full, "w", encoding="utf-8") as f:
            f.write(content)
        return f"Wrote {len(content)} characters to {path}"
    except Exception as e:
        return f"Error writing file: {e}"

todo_list = []


def todo_write(todos):
    """Save the agent's task list and print it so you can follow along."""
    global todo_list
    todo_list = todos
    icons = {"pending": "[ ]", "in_progress": "[~]", "done": "[x]"}
    print("\n--- TODO LIST ---")
    for item in todos:
        print(f"{icons.get(item.get('status'), '[ ]')} {item.get('task')}")
    print("-----------------\n")
    return "Todo list updated."

def string_replace(path, old_string, new_string):
    full = safe_path(path)
    if full is None:
        return "Blocked: that path is outside the project folder."
    if not old_string:
        return "Error: old_string must not be empty."
    try:
        with open(full, "r", encoding="utf-8") as f:
            content = f.read()
    except Exception as e:
        return f"Error reading file: {e}"
    count = content.count(old_string)
    if count == 0:
        return "Error: old_string was not found in the file."
    answer = input(f"Replace {count} occurrence(s) in '{path}'? [y/n]\n> ").strip().lower()
    if answer != "y":
        return "The user denied permission to edit this file."
    try:
        with open(full, "w", encoding="utf-8") as f:
            f.write(content.replace(old_string, new_string))
        return f"Replaced {count} occurrence(s) in {path}"
    except Exception as e:
        return f"Error writing file: {e}"


TOOL_FUNCTIONS = {
    "bash": lambda args: cap_output(run_bash(args["command"]), "bash"),
    "read_file": lambda args: read_file(args["path"], int(args.get("offset", 0))),
    "write_file": lambda args: write_file(args["path"], args["content"]),
    "todo_write": lambda args: todo_write(args["todos"]),
    "string_replace": lambda args: string_replace(args["path"], args["old_string"], args["new_string"]),
}

def build_reminder():
    """Small facts that change often. Added at the END of each call, never saved."""
    lines = [
        f"Today's date: {datetime.date.today().isoformat()}",
        f"Working folder: {WORKSPACE}",
    ]
    try:
        branch = subprocess.run(
            ["git", "rev-parse", "--abbrev-ref", "HEAD"],
            capture_output=True, text=True, timeout=5,
        ).stdout.strip()
        if branch:
            lines.append(f"Git branch: {branch}")
    except Exception:
        pass
    if todo_list:
        lines.append("Current TODO list:")
        for item in todo_list:
            lines.append(f"- [{item.get('status')}] {item.get('task')}")
    return "<system-reminder>\n" + "\n".join(lines) + "\n</system-reminder>"

def ask_model():
    """Call the model, with the reminder added at the bottom for this call only."""
    call_messages = messages + [{"role": "user", "content": build_reminder()}]
    for attempt in range(5):
        try:
            return client.chat.completions.create(
                model=MODEL, messages=call_messages, tools=tools
            ).choices[0].message
        except Exception as e:
            if "429" in str(e) and attempt < 4:
                wait = 5 * (attempt + 1)
                print(f"Rate limited. Waiting {wait} seconds and retrying...")
                time.sleep(wait)
            else:
                raise

messages = [{"role": "system", "content": SYSTEM_PROMPT}]

while True:
    user = input("Enter your prompt> ")
    if user.lower() in ("exit", "quit"):
        break
    trim_old_tool_results()
    messages.append({"role": "user", "content": user})

        # Agentic loop: repeat until the model stops asking for tools
    steps = 0
    while True:
        steps += 1
        if steps > 30:
            print("Stopped: too many tool calls in one turn.")
            break
        reply = ask_model()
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